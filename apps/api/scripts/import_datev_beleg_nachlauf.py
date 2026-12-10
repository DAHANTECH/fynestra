"""DATEV-Beleg-Nachlauf: klassifizierte Eingangsbelege aus dem Export-JSON in die DB holen.

Die Steuerklassifikation wird als JSON übergeben. Dieses Skript übernimmt sie:

    netto = brutto_signiert - vorsteuer_signiert   (je Beleg aus dem JSON)

Sicherheit/Idempotenz:
  1. Dry-Run ist Default, --write schreibt.
  2. external_id = DATEV-Beleg-GUID, source='datev_import' (CHECK aus Migration 008,
     bisher ungenutzt) - Re-Run desselben JSON: 0 Inserts.
  3. Cross-Source-Inhalts-Signatur gegen ALLE Quellen:
     mit Rechnungsnummer ('NR', nr, brutto_signiert) name-unabhängig, sonst
     ('NM', name, datum, brutto_signiert). Lieber Klärfall überspringen als doppeln.
  4. WAL-sicheres DB-Backup + Audit-CSV vor dem Write, EINE Transaktion
     (BEGIN IMMEDIATE) mit Re-Check, Rollback bei Fehler. Das Backup entsteht
     UNTER dem Schreib-Lock (kein fremder Commit zwischen Backup und Import).
  Vendor-Matching erfolgt vor dem Schreib-Lock; Importläufe deshalb einzeln starten.

Vendor-Zuordnung (konservativ, kein Raten):
  - exakter normalisierter Namens-Match -> bestehender Vendor (biz_share greift).
  - eindeutiger vendor_alias-Treffer (gepflegte Namenszuordnung) -> bestehender Vendor.
  - Token-Set-Gleichheit (gleiche Namens-Tokens, andere Reihenfolge, z.B.
    'Beispiel, Handel' = 'Handel Beispiel') -> bestehender Vendor, needs_review=1.
  - Containment-Match NUR bei genau einem Kandidaten (enthaltene Seite >= 5
    Zeichen und kein Generikum wie 'Refund') -> bestehender Vendor, needs_review=1.
  - Tie-Break (nur exakt/tokenset): der einzige Vendor MIT Belegen gewinnt
    (leere vendor_seed_-Altlasten verlieren); bleibt es mehrdeutig -> Neuanlage.
  - sonst Neuanlage (biz_share 1.0, konfigurierte Privatmuster 0.0) + needs_review=1.
  Die Inhalts-Signatur wird nach dem Match mit dem KANONISCHEN Vendor-Namen
  gebildet; stornierte Bestandszeilen (is_cancelled=1) maskieren keinen Import.

Aufruf:
    .venv/bin/python scripts/import_datev_beleg_nachlauf.py --env live \
        --input /pfad/belege_fenster.json [--write]
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
import sys
import uuid
from datetime import datetime
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1]
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.core.config import Settings  # noqa: E402
from app.core.operator_rules import rule_strings  # noqa: E402

SCHEMA = "datev-beleg-nachlauf-v1"

# Ohne Betreiberregeln wird kein Lieferant automatisch als privat eingestuft.
def _privater_lieferant(name: str) -> bool:
    """Reguläre Ausdrücke aus der Regeldatei, ohne Beachtung der Großschreibung."""
    for muster in rule_strings("belegnachlauf_private_lieferanten"):
        try:
            if re.search(muster, name, re.IGNORECASE):
                return True
        except re.error as exc:
            raise SystemExit(f"FEHLER: ungültiges Muster in belegnachlauf_private_lieferanten {muster!r}: {exc}")
    return False


_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _norm(name: str) -> str:
    return " ".join((name or "").strip().lower().split())


def _norm_alnum(name: str) -> str:
    return "".join(re.findall(r"[a-z0-9]+", (name or "").lower()))


def _sig(name: str, invoice_number, date10: str, brutto_signed: float) -> tuple:
    """Inhalts-Signatur, identisch zum LexOffice-Import:
    Rechnungsnummer vorhanden -> ('NR', nr, brutto_signiert) name- und datums-unabhängig
    (cross-source liegt derselbe Beleg oft unter abweichendem Namen/1 Tag Versatz vor);
    sonst ('NM', name, datum, brutto_signiert)."""
    nr = str(invoice_number or "").strip()
    b = round(float(brutto_signed or 0), 2)
    if nr:
        return ("NR", nr, b)
    return ("NM", _norm(name), date10, b)


def _validate(doc: dict) -> list[dict]:
    """Strenge Schema-Validierung. Bricht mit SystemExit ab statt still zu raten."""
    if doc.get("schema") != SCHEMA:
        raise SystemExit(f"FEHLER: unbekanntes Schema {doc.get('schema')!r}, erwartet {SCHEMA!r}")
    fenster = doc.get("fenster") or {}
    start, ende = fenster.get("start"), fenster.get("ende")
    if not (isinstance(start, str) and isinstance(ende, str)
            and _ISO_DATE.match(start) and _ISO_DATE.match(ende) and start <= ende):
        raise SystemExit("FEHLER: fenster.start/ende fehlen oder sind kein ISO-Datum")
    belege = doc.get("belege")
    if not isinstance(belege, list) or not belege:
        raise SystemExit("FEHLER: belege fehlt oder ist leer")
    for i, b in enumerate(belege):
        ctx = f"Beleg[{i}] ({b.get('vendor_hint')!r} {b.get('datum')!r})"
        if not (isinstance(b.get("datum"), str) and _ISO_DATE.match(b["datum"])):
            raise SystemExit(f"FEHLER: {ctx}: datum fehlt/kein ISO")
        if not (start <= b["datum"] <= ende):
            raise SystemExit(f"FEHLER: {ctx}: datum außerhalb des Fensters {start}..{ende}")
        if not isinstance(b.get("brutto"), (int, float)) or b["brutto"] <= 0:
            raise SystemExit(f"FEHLER: {ctx}: brutto fehlt oder <= 0 (immer positiv, Vorzeichen separat)")
        if b.get("vorzeichen") not in (1, 1.0, -1, -1.0):
            raise SystemExit(f"FEHLER: {ctx}: vorzeichen muss +1/-1 sein")
        satz = b.get("satz")
        if satz is not None and (not isinstance(satz, (int, float)) or not 0 <= satz <= 0.25):
            raise SystemExit(f"FEHLER: {ctx}: satz {satz!r} unplausibel (erwartet None oder 0..0.25)")
        vst = b.get("vorsteuer")
        if not isinstance(vst, (int, float)):
            raise SystemExit(f"FEHLER: {ctx}: vorsteuer fehlt")
        brutto_signed = b["vorzeichen"] * b["brutto"]
        if satz is not None:
            erwartet = round(brutto_signed / (1 + satz) * satz, 2) if satz > 0 else 0.0
            if abs(round(vst, 2) - erwartet) > 0.02:
                raise SystemExit(f"FEHLER: {ctx}: vorsteuer {vst} passt nicht zu satz {satz} "
                                 f"(erwartet {erwartet})")
        else:
            # EUSt-Fall: Vorsteuer ist kuratierter Betrag - betragsmäßig unter brutto
            # und mit gleichem Vorzeichen wie der signierte Belegbetrag (oder 0)
            if abs(vst) > abs(brutto_signed):
                raise SystemExit(f"FEHLER: {ctx}: EUSt-vorsteuer {vst} > brutto {brutto_signed}")
            if vst != 0 and (vst > 0) != (brutto_signed > 0):
                raise SystemExit(f"FEHLER: {ctx}: EUSt-vorsteuer {vst} hat anderes Vorzeichen "
                                 f"als brutto_signiert {brutto_signed}")
        if not isinstance(b.get("vendor_hint"), str) or not b["vendor_hint"].strip():
            raise SystemExit(f"FEHLER: {ctx}: vendor_hint fehlt")
        if not isinstance(b.get("beleg_guid"), str):
            raise SystemExit(f"FEHLER: {ctx}: beleg_guid fehlt (leerer String ist erlaubt)")
        if b.get("privat") not in (True, False):
            raise SystemExit(f"FEHLER: {ctx}: privat-Flag fehlt")
    return belege


# Generika, die nie allein einen Containment-Match tragen (Belegarten- und Füllwörter).
_GENERIKA = {"refund", "invoice", "voucher", "payment", "rechnung", "unbekannt",
             "order", "kosten", "kostenuebersicht", "herr", "herrn", "gmbh"}


def _tokens(name: str) -> frozenset:
    return frozenset(re.findall(r"[a-z0-9]+", (name or "").lower()))


def _eindeutig(kandidaten: list) -> sqlite3.Row | None:
    """Genau 1 Kandidat gewinnt direkt; bei mehreren gewinnt der EINZIGE mit
    Belegen (n_belege > 0) - leere Seed-Altlasten verlieren. Sonst None."""
    if len(kandidaten) == 1:
        return kandidaten[0]
    mit_belegen = [v for v in kandidaten if v["n_belege"] > 0]
    if len(mit_belegen) == 1:
        return mit_belegen[0]
    return None


def _match_vendor(hint: str, vendors: list[sqlite3.Row],
                  aliase: dict) -> tuple[sqlite3.Row | None, str]:
    """(vendor_row | None, art) - art: 'exakt' | 'alias' | 'tokenset' | 'containment' | 'neu'.
    Die Row wird zurückgegeben (nicht nur die id), damit der Aufrufer die
    Inhalts-Signatur mit dem KANONISCHEN Vendor-Namen bilden kann."""
    n = _norm(hint)
    a = _norm_alnum(hint)
    exakt = [v for v in vendors if _norm(v["name"]) == n or _norm_alnum(v["name"]) == a]
    treffer = _eindeutig(exakt)
    if treffer is not None:
        return treffer, "exakt"
    if exakt:
        return None, "neu"  # mehrdeutig trotz Tie-Break -> nicht raten
    # vendor_alias: gepflegte Namenszuordnungen - nur wenn alle
    # passenden Aliase auf DENSELBEN Vendor zeigen.
    alias_ids = {vid for key, vid in aliase.items() if key in (n, a)}
    if len(alias_ids) == 1:
        vid = next(iter(alias_ids))
        row = next((v for v in vendors if v["id"] == vid), None)
        if row is not None:
            return row, "alias"
    toks = _tokens(hint)
    if toks:
        gleiche = [v for v in vendors if _tokens(v["name"]) == toks]
        treffer = _eindeutig(gleiche)
        if treffer is not None:
            return treffer, "tokenset"
        if gleiche:
            return None, "neu"
    cont = []
    for v in vendors:
        va = _norm_alnum(v["name"])
        if not va or va == a:
            continue
        enthaltene = va if va in a else (a if a in va else None)
        if enthaltene is None or len(enthaltene) < 5 or enthaltene in _GENERIKA:
            continue
        cont.append(v)
    # Containment OHNE Tie-Break: mehrere Kandidaten heißt mehrdeutig
    # ('Alpha' mit Belegen darf den spezifischeren leeren 'Alpha Consulting'
    # nicht schlagen) -> Neuanlage statt raten.
    if len(cont) == 1:
        return cont[0], "containment"
    return None, "neu"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", required=True, choices=["live", "demo", "dev"])
    ap.add_argument("--input", required=True, help="Export-JSON (datev-beleg-nachlauf-v1)")
    ap.add_argument("--write", action="store_true", help="SCHREIBT. OHNE Flag: nur Vorschau.")
    ap.add_argument("--db", default=None,
                    help="DB-Pfad-Override (nur für Tests gegen eine Kopie; Default: Settings)")
    args = ap.parse_args()

    doc = json.loads(Path(args.input).read_text(encoding="utf-8"))
    belege = _validate(doc)

    settings = Settings(app_env=args.env)
    db = Path(args.db) if args.db else settings.db_path
    if not db.exists():
        print(f"FEHLER: DB nicht gefunden: {db}", file=sys.stderr)
        return 2
    con = sqlite3.connect(db.resolve().as_uri() + ("?mode=rw" if args.write else "?mode=ro"), uri=True)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")

    existing_ext = {r[0] for r in con.execute(
        "SELECT external_id FROM belegtransaktion "
        "WHERE source='datev_import' AND external_id IS NOT NULL")}
    vendors = list(con.execute(
        "SELECT v.id, v.name, COUNT(b.id) AS n_belege FROM vendor v "
        "LEFT JOIN belegtransaktion b ON b.vendor_id = v.id GROUP BY v.id, v.name"))
    aliase = {}
    for r in con.execute("SELECT vendor_id, alias_name FROM vendor_alias"):
        for key in (_norm(r["alias_name"]), _norm_alnum(r["alias_name"])):
            if key:
                # kollidierende Aliase verschiedener Vendor -> Key entwerten
                aliase[key] = None if aliase.get(key, r["vendor_id"]) != r["vendor_id"] \
                    else r["vendor_id"]
    aliase = {k: v for k, v in aliase.items() if v is not None}
    # Stornierte Belege (is_cancelled=1) zählen in keiner EÜR-Auswertung - sie dürfen
    # einen aktiven DATEV-Beleg nicht als "schon vorhanden" maskieren.
    existing_sigs = set()
    for r in con.execute(
            "SELECT COALESCE(v.name,'') AS name, b.invoice_number, b.date, b.brutto "
            "FROM belegtransaktion b LEFT JOIN vendor v ON v.id=b.vendor_id "
            "WHERE b.type='expense' AND COALESCE(b.is_cancelled, 0) = 0"):
        existing_sigs.add(_sig(r["name"], r["invoice_number"], r["date"], r["brutto"] or 0))

    plan = []           # (aktion, grund, beleg, vendor_row|None, match_art, needs_review)
    seen_ext = set()
    seen_sigs = set()
    for b in belege:
        brutto_signed = round(b["vorzeichen"] * b["brutto"], 2)
        guid = b["beleg_guid"].strip()
        if b["privat"]:
            plan.append(("skip", "privat (Generator-Klassifikation) - keine Betriebsausgabe", b, None, "", 0))
            continue
        if guid and (guid in existing_ext or guid in seen_ext):
            plan.append(("skip", "external_id (GUID) bereits importiert", b, None, "", 0))
            continue
        # Vendor-Match VOR der Signatur: die NM-Signatur muss den KANONISCHEN
        # DB-Namen tragen, sonst erkennt ein späterer Lauf den Beleg nicht.
        vendor_row, art = _match_vendor(b["vendor_hint"], vendors, aliase)
        sig_name = vendor_row["name"] if vendor_row is not None else b["vendor_hint"]
        sig = _sig(sig_name, b.get("nr"), b["datum"], brutto_signed)
        if sig in existing_sigs:
            plan.append(("skip", f"Inhalts-Signatur existiert bereits (cross-source): {sig}", b, None, "", 0))
            continue
        if sig in seen_sigs:
            plan.append(("skip", f"Inhalts-Signatur doppelt im Input: {sig}", b, None, "", 0))
            continue
        needs_review = 1 if (art not in ("exakt", "alias") or b.get("satz") is None
                             or "bereits abgezogen" in str(b.get("grund", ""))) else 0
        plan.append(("insert", art, b, vendor_row, art, needs_review))
        seen_sigs.add(sig)
        if guid:
            seen_ext.add(guid)

    inserts = [p for p in plan if p[0] == "insert"]
    skips = [p for p in plan if p[0] == "skip"]
    neu_vendor = [p for p in inserts if p[3] is None]
    sum_netto = round(sum(
        round(p[2]["vorzeichen"] * p[2]["brutto"] - p[2]["vorsteuer"], 2) for p in inserts), 2)
    print(f"Input: {len(belege)} Belege | Import geplant: {len(inserts)} "
          f"(davon neue Vendor: {len(neu_vendor)}, needs_review: {sum(p[5] for p in inserts)}) "
          f"| übersprungen: {len(skips)}")
    print(f"Netto-Summe der geplanten Importe (signiert): {sum_netto:,.2f} EUR")
    for aktion, grund, b, vendor_row, art, nr_flag in plan:
        tag = "IMPORT" if aktion == "insert" else "SKIP  "
        extra = f" vendor={'NEU' if vendor_row is None else art}" if aktion == "insert" else f" ({grund})"
        print(f"  {tag} {b['datum']} {b['vendor_hint'][:36]:36s} "
              f"{b['vorzeichen'] * b['brutto']:9.2f}{extra}")

    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    # Backup und Audit immer neben der DB, die geändert wird, nie im Repo-Ordner.
    ablage = db.parent
    audit = ablage / f"audit_datev-beleg-nachlauf_{ts}.csv"
    audit.parent.mkdir(parents=True, exist_ok=True)
    with open(audit, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["aktion", "grund_oder_matchart", "datum", "vendor_hint", "vendor_id",
                    "brutto_signiert", "netto_signiert", "ust_signiert", "satz", "nr",
                    "beleg_guid", "needs_review", "klassifikations_grund"])
        for aktion, grund, b, vendor_row, art, nr_flag in plan:
            brutto_signed = round(b["vorzeichen"] * b["brutto"], 2)
            w.writerow([aktion, grund if aktion == "skip" else art, b["datum"], b["vendor_hint"],
                        vendor_row["id"] if vendor_row is not None else "", brutto_signed,
                        round(brutto_signed - b["vorsteuer"], 2), b["vorsteuer"],
                        b.get("satz"), b.get("nr") or "", b["beleg_guid"], nr_flag,
                        b.get("grund") or ""])
    print(f"\n  Audit: {audit}")

    if not args.write:
        con.close()
        print("\nDry-Run (kein --write): nichts geschrieben.")
        return 0
    if not inserts:
        con.close()
        print("\nNichts zu importieren.")
        return 0

    inserted = 0
    vendors_created = 0
    skipped_inflight = 0
    new_vendor_ids: dict[str, str] = {}
    # Schreib-Lock ZUERST, Backup danach: so kann zwischen Backup und Import kein
    # fremder Commit liegen, den eine Rücknahme via Backup mit wegwerfen würde
    #. Das Backup läuft über eine SEPARATE Lese-Verbindung - die
    # Backup-API auf der eigenen Verbindung blockiert sich mit der offenen
    # IMMEDIATE-Transaktion selbst; die Lese-Verbindung sieht den letzten
    # committeten Stand, und unser RESERVED-Lock hält fremde Writer fern.
    con.execute("BEGIN IMMEDIATE")
    backup = ablage / f"fynestra_v2_pre-datev-beleg-nachlauf_{ts}.db"
    try:
        src = sqlite3.connect(db)
        dst = sqlite3.connect(backup)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        print(f"  Backup (WAL-sicher): {backup}")
        # Re-Check innerhalb der Transaktion (parallel laufende Prozesse)
        fresh_ext = {r[0] for r in con.execute(
            "SELECT external_id FROM belegtransaktion "
            "WHERE source='datev_import' AND external_id IS NOT NULL")}
        fresh_sigs = set()
        for r in con.execute(
                "SELECT COALESCE(v.name,'') AS name, b.invoice_number, b.date, b.brutto "
                "FROM belegtransaktion b LEFT JOIN vendor v ON v.id=b.vendor_id "
                "WHERE b.type='expense' AND COALESCE(b.is_cancelled, 0) = 0"):
            fresh_sigs.add(_sig(r["name"], r["invoice_number"], r["date"], r["brutto"] or 0))
        for aktion, grund, b, vendor_row, art, needs_review in inserts:
            brutto_signed = round(b["vorzeichen"] * b["brutto"], 2)
            sig_name = vendor_row["name"] if vendor_row is not None else b["vendor_hint"]
            sig = _sig(sig_name, b.get("nr"), b["datum"], brutto_signed)
            guid = b["beleg_guid"].strip()
            if (guid and guid in fresh_ext) or sig in fresh_sigs:
                skipped_inflight += 1
                continue
            fresh_sigs.add(sig)
            if vendor_row is not None:
                vendor_id = vendor_row["id"]
            else:
                key = _norm(b["vendor_hint"])
                vendor_id = new_vendor_ids.get(key)
                if vendor_id is None:
                    vendor_id = "vend_" + uuid.uuid4().hex[:24]
                    bshare = 0.0 if _privater_lieferant(b["vendor_hint"]) else 1.0
                    con.execute(
                        "INSERT INTO vendor (id, name, biz_share, land, is_manual, "
                        "external_source, external_id) VALUES (?,?,?,?,0,'datev_import',?)",
                        (vendor_id, b["vendor_hint"], bshare, None, guid or None))
                    new_vendor_ids[key] = vendor_id
                    vendors_created += 1
            d = datetime.fromisoformat(b["datum"])
            netto_signed = round(brutto_signed - b["vorsteuer"], 2)
            ust_signed = round(float(b["vorsteuer"]), 2)
            rate = None if b.get("satz") is None else float(b["satz"])
            bid = "tx_datev_" + uuid.uuid4().hex[:24]
            con.execute(
                "INSERT INTO belegtransaktion (id, type, vendor_id, date, month, year, "
                "invoice_number, brutto, netto, ust_amount, ust_rate, currency, source, "
                "external_id, beleg_classification, needs_review, payment_status, notes) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (bid, "expense", vendor_id, b["datum"], d.month, d.year,
                 (b.get("nr") or "").strip() or None, brutto_signed, netto_signed,
                 ust_signed, rate, "EUR", "datev_import", guid or None,
                 "rechnungseingang", needs_review, "unknown",
                 (b.get("grund") or None)))
            inserted += 1
        con.commit()
    except Exception as e:  # noqa: BLE001 - Rollback + Klartext-Abbruch
        con.rollback()
        con.close()
        print(f"\n  ABBRUCH bei INSERT: {e}\n  Backup: {backup} (Transaktion zurückgerollt).",
              file=sys.stderr)
        return 3
    con.close()

    print(f"\n  Importiert: {inserted} Belege, neue Vendor: {vendors_created}, "
          f"in-flight übersprungen: {skipped_inflight}")
    print(f"  Rücknahme: Backup {backup.name} zurückspielen.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
