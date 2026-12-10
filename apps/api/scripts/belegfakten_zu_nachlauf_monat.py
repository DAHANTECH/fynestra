#!/usr/bin/env python3
"""Belegfakten eines Monats in datev-beleg-nachlauf-v1 überführen (monatsunabhängig).

Die Zuordnung je Beleg kommt aus einer lokalen JSON-Datei (Pflichtargument
--zuordnung). Das Skript berechnet keine Steuersemantik;
es prüft die Zuordnung gegen die Faktenliste und überträgt sie.

Zuordnungs-JSON (Schema belegfakten-zuordnung-v1):
  {"schema": "belegfakten-zuordnung-v1",
   "fenster": {"start": "YYYY-MM-DD", "ende": "YYYY-MM-DD"},   inklusive, wie der Importer
   "kurse": {"USD": 1.25},                                   Fremdwährung je EUR (BMF)
   "erwartet": {"import": n, "ausgeschlossen": n, "vorhanden": n},
   "belege": {"<beleg_id>" oder "nr:<rechnungsnummer>": {
       "aktion": "import" | "ausschließen" | "vorhanden",
       "grund": "...",                    Pflicht; bei import die Notiz der neuen Zeile
       nur bei import:
       "vendor_hint": "...", "satz": 0.19 | 0.0 | null, "vorsteuer": 0.0,
       "brutto_eur": 40.00,               Pflicht bei Fremdwährung
       "vorsteuer_abweichung": "..."}}}  Pflicht, wenn der Beleg Steuer ausweist und
                                          vorsteuer nicht genau diese EUR-Steuer ist

Guards (Abbruch statt Raten, ohne erfüllte Guards keine Ausgabedatei):
  - jeder Beleg der Faktenliste hat genau einen Eintrag, jeder Eintrag genau einen Beleg;
  - Fremdwährung: brutto_eur == round(Belegbetrag / Kurs, 2);
  - EUR-Beleg: brutto_eur, falls angegeben, == Belegbetrag;
  - Rechnungsdatum der Importe im Fenster;
  - Anzahl je Aktion == erwartet;
  - mit --db (nur lesend): Abgleich über die Beleg-GUID in beide Richtungen - 'vorhanden'
    muss als external_id in belegtransaktion liegen, 'import' darf dort nicht liegen;
    aktive Ausgabezeilen im Fenster ohne Faktenbeleg werden gemeldet.

Aufruf:
    .venv/bin/python scripts/belegfakten_zu_nachlauf_monat.py \
        --belegfakten /pfad/Belegfakten_<Monat>.json \
        --zuordnung /pfad/data/imports/<monat>_zuordnung.json \
        --output /pfad/nachlauf.json [--db /pfad/kopie.db]
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

SCHEMA_ZUORDNUNG = "belegfakten-zuordnung-v1"
AKTIONEN = ("import", "ausschließen", "vorhanden")


class Abbruch(SystemExit):
    """Klartext-Abbruch; SystemExit, damit der Aufruf mit Exit-Code 1 endet."""

    def __init__(self, text: str) -> None:
        print(f"FEHLER: {text}", file=sys.stderr)
        super().__init__(1)


def beleg_schlüssel(record: dict) -> str:
    """Beleg-GUID, sonst 'nr:<Rechnungsnummer>' für Belege ohne DATEV-Beleg-ID."""
    guid = (record.get("beleg_id") or "").strip()
    if guid:
        return guid
    nr = (record.get("rechnungsnummer") or "").strip()
    if not nr:
        raise Abbruch(f"Beleg ohne beleg_id und ohne Rechnungsnummer: {record.get('aussteller')!r}")
    return "nr:" + nr


def _betrag(wert) -> float:
    return float(wert) if wert not in (None, "") else 0.0


def prüfe_und_plane(fakten: dict, zuordnung: dict) -> tuple[list[dict], dict]:
    """Prüft die Zuordnung gegen die Faktenliste. Liefert (belege, zähler)."""
    if zuordnung.get("schema") != SCHEMA_ZUORDNUNG:
        raise Abbruch(f"Zuordnung: Schema {zuordnung.get('schema')!r}, erwartet {SCHEMA_ZUORDNUNG!r}")
    fenster = zuordnung.get("fenster") or {}
    start, ende = fenster.get("start"), fenster.get("ende")
    if not (isinstance(start, str) and isinstance(ende, str) and start <= ende):
        raise Abbruch("Zuordnung: fenster.start/ende fehlen")
    kurse = zuordnung.get("kurse") or {}
    eintraege = zuordnung.get("belege") or {}

    records = {}
    for r in fakten.get("records") or []:
        key = beleg_schlüssel(r)
        if key in records:
            raise Abbruch(f"Faktenliste: Beleg {key} doppelt")
        records[key] = r
    if not records:
        raise Abbruch("Faktenliste ohne records")
    ohne_eintrag = sorted(set(records) - set(eintraege))
    ohne_beleg = sorted(set(eintraege) - set(records))
    if ohne_eintrag:
        raise Abbruch(f"Belege ohne Zuordnung: {', '.join(ohne_eintrag)}")
    if ohne_beleg:
        raise Abbruch(f"Zuordnung ohne Beleg in der Faktenliste: {', '.join(ohne_beleg)}")

    belege: list[dict] = []
    zähler = {a: 0 for a in AKTIONEN}
    for key, r in records.items():
        z = eintraege[key]
        aktion = z.get("aktion")
        if aktion not in AKTIONEN:
            raise Abbruch(f"{key}: aktion {aktion!r} unbekannt")
        if not (z.get("grund") or "").strip():
            raise Abbruch(f"{key}: grund fehlt")
        zähler[aktion] += 1
        aussteller = (r.get("aussteller") or "")[:34]
        nr = (r.get("rechnungsnummer") or "").strip()
        if aktion != "import":
            print(f"  {aktion:13s} {aussteller:34s} {nr}: {z['grund'][:90]}")
            continue

        datum = r.get("rechnungsdatum") or ""
        if not (start <= datum <= ende):
            raise Abbruch(f"{key}: Rechnungsdatum {datum!r} außerhalb des Fensters {start}..{ende}")
        betrag = _betrag(r.get("bruttobetrag"))
        währung = (r.get("waehrung") or "EUR").upper()
        if währung == "EUR":
            brutto_eur = round(abs(betrag), 2)
            if "brutto_eur" in z and abs(float(z["brutto_eur"]) - brutto_eur) > 0.005:
                raise Abbruch(f"{key}: brutto_eur {z['brutto_eur']} weicht vom Beleg {brutto_eur} ab")
        else:
            if währung not in kurse:
                raise Abbruch(f"{key}: kein Kurs für {währung}")
            erwartet = round(abs(betrag) / float(kurse[währung]), 2)
            if "brutto_eur" not in z or abs(float(z["brutto_eur"]) - erwartet) > 0.005:
                raise Abbruch(f"{key}: brutto_eur {z.get('brutto_eur')!r} passt nicht zu "
                              f"{abs(betrag):.2f} {währung} / {kurse[währung]} = {erwartet:.2f}")
            brutto_eur = erwartet

        vorsteuer = z.get("vorsteuer")
        if not isinstance(vorsteuer, (int, float)):
            raise Abbruch(f"{key}: vorsteuer fehlt")
        steuer = _betrag(r.get("ausgewiesene_steuer"))
        steuer_eur = (r.get("steuerwaehrung") or "EUR").upper() == "EUR"
        if steuer and not (steuer_eur and abs(steuer - vorsteuer) <= 0.005) \
                and not (z.get("vorsteuer_abweichung") or "").strip():
            raise Abbruch(f"{key}: vorsteuer {vorsteuer} weicht von der ausgewiesenen Steuer "
                          f"{steuer} {r.get('steuerwaehrung')} ab, vorsteuer_abweichung fehlt")
        if not (z.get("vendor_hint") or "").strip():
            raise Abbruch(f"{key}: vendor_hint fehlt")

        belege.append({
            "datum": datum,
            "vendor_hint": z["vendor_hint"],
            "brutto": brutto_eur,
            "vorzeichen": 1 if betrag >= 0 else -1,
            "satz": z.get("satz"),
            "vorsteuer": vorsteuer,
            "privat": False,
            "nr": nr,
            "grund": z["grund"],
            "beleg_guid": key if not key.startswith("nr:") else "",
        })
        print(f"  import        {aussteller:34s} {nr} brutto={brutto_eur:.2f} EUR "
              f"vorsteuer={vorsteuer:.2f}")

    erwartet = zuordnung.get("erwartet") or {}
    soll = {"import": erwartet.get("import"), "ausschließen": erwartet.get("ausgeschlossen"),
            "vorhanden": erwartet.get("vorhanden")}
    if soll != zähler:
        raise Abbruch(f"Anzahl je Aktion {zähler} weicht von erwartet {soll} ab")
    belege.sort(key=lambda b: (b["datum"], b["nr"]))
    return belege, zähler


def guid_abgleich(db: Path, zuordnung: dict, fakten_guids: set[str]) -> None:
    """Abgleich über die Beleg-GUID in beide Richtungen (nur lesend)."""
    con = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        in_db = {r[0] for r in con.execute(
            "SELECT external_id FROM belegtransaktion WHERE external_id IS NOT NULL")}
        fenster = zuordnung["fenster"]
        ende_exkl = (date.fromisoformat(fenster["ende"]) + timedelta(days=1)).isoformat()
        fensterzeilen = con.execute(
            "SELECT id, external_id, brutto FROM belegtransaktion WHERE type = 'expense' "
            "AND COALESCE(is_cancelled, 0) = 0 AND date >= ? AND date < ?",
            (fenster["start"], ende_exkl)).fetchall()
    finally:
        con.close()
    fehler = []
    for key, z in zuordnung["belege"].items():
        if key.startswith("nr:"):
            continue
        if z["aktion"] == "vorhanden" and key not in in_db:
            fehler.append(f"{key} ist als vorhanden geführt, liegt aber nicht in der DB")
        if z["aktion"] == "import" and key in in_db:
            fehler.append(f"{key} soll importiert werden, liegt aber schon in der DB")
    if fehler:
        raise Abbruch("GUID-Abgleich: " + "; ".join(fehler))
    ohne = [(bid, ext, brutto) for bid, ext, brutto in fensterzeilen if ext not in fakten_guids]
    print(f"\nGUID-Abgleich gegen {db.name}: {len(fensterzeilen)} aktive Ausgabezeilen im Fenster, "
          f"davon ohne Faktenbeleg: {len(ohne)}")
    for bid, ext, brutto in ohne:
        print(f"  ohne Faktenbeleg: {bid[-8:]} external_id={ext} brutto={brutto}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--belegfakten", required=True, help="Belegfakten-JSON des Prüfstands")
    ap.add_argument("--zuordnung", required=True, help="lokale Zuordnungs-JSON (nicht im Repo)")
    ap.add_argument("--output", required=True, help="Ausgabedatei datev-beleg-nachlauf-v1")
    ap.add_argument("--db", default=None, help="optional: DB für den GUID-Abgleich (nur lesend)")
    args = ap.parse_args()

    fakten = json.loads(Path(args.belegfakten).read_text(encoding="utf-8"))
    zuordnung = json.loads(Path(args.zuordnung).read_text(encoding="utf-8"))
    belege, zähler = prüfe_und_plane(fakten, zuordnung)
    if args.db:
        guid_abgleich(Path(args.db), zuordnung,
                      {k for k in (beleg_schlüssel(r) for r in fakten["records"])
                       if not k.startswith("nr:")})

    ausgabe = {
        "schema": "datev-beleg-nachlauf-v1",
        "fenster": {"start": zuordnung["fenster"]["start"], "ende": zuordnung["fenster"]["ende"]},
        "quelle": os.path.basename(args.belegfakten),
        "erzeugt_am": datetime.now().isoformat(timespec="seconds"),
        "belege": belege,
    }
    ziel = Path(args.output)
    ziel.parent.mkdir(parents=True, exist_ok=True)
    ziel.write_text(json.dumps(ausgabe, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\nZusammenfassung: import {zähler['import']}, ausgeschlossen "
          f"{zähler['ausschließen']}, vorhanden {zähler['vorhanden']}")
    print(f"  Vorsteuer der Importe: {round(sum(b['vorsteuer'] for b in belege), 2):.2f} EUR")
    print(f"  Ausgabe: {ziel}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
