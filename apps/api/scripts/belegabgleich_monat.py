"""Belegabgleich eines Monats: eine lokale Korrekturmatrix auf die DB anwenden.

Die Matrix enthält lokale Belegdaten und steht außerhalb des Repositorys in einer
JSON (Pflichtargument --matrix, z.B. data/imports/<monat>_korrekturmatrix.json,
gitignored). Das Skript RECHNET KEINE Steuersemantik: es überträgt die Matrix und misst
das Ergebnis mit den Funktionen der App (fetch_vorsteuer_kz66, prüfe_offene_punkte).

Matrix (Schema belegabgleich-korrekturmatrix-v1):
  zeitraum                "2030-05" (nur für Datei- und Berichtsnamen)
  fenster                 {"start": "2030-05-01", "ende_exklusiv": "2030-06-01"}
  kurse                   {"USD": 1.25}  Fremdwährung je EUR, für die KZ-67-Herleitung
  sollwert.kz66           {"wert", "herleitung": [{"beleg", "ausgewiesen", "ansatz",
                           "grund"}]}  grund ist Pflicht, wenn ansatz != ausgewiesen
  sollwert.kz67           {"wert", "satz", "herleitung": [{"beleg", "kz", "bemessung",
                           "biz_share"?}],  KZ 67 = abziehbarer Anteil, Kz 46/84 voll
                           "abweichungen": [{"beleg", "grund"}]}
  stilllegen              [{Adresse, "notiz"}]                        -> is_cancelled=1
  aktualisieren           [{Adresse, Felder, "needs_review", "notiz"}]
  importe_nachbearbeiten  [{Adresse, Felder, "needs_review", "notiz"?}]
  ausgang                 [{"id", "shipment_origin"?, "tax_rate_id"?, "notiz"}]
  vendor_loeschen_wenn_verwaist  [vendor_id, ...]
  "beleg" ist die Beleg-GUID der Faktenliste oder "nr:<Rechnungsnummer>".
  Adresse: "id_suffix" (letzte 8 Zeichen der id) | "guid" (Präfix der external_id) |
           "rechnungsnummer" (datev_import, für Belege ohne Beleg-GUID).
  Felder: invoice_number, brutto, netto, ust_amount, ust_rate, currency, tax_rate_id,
          vendor {"repoint": {"id", "set"?, "trotz_fremdbelegen"?}} | {"rename": {"name"?,
          "land"?, "biz_share"?, "trotz_fremdbelegen"?}} | {"new": {"name", "land",
          "biz_share"}}, vendor_land (+ "trotz_fremdbelegen"). Stammdaten eines Lieferanten
          mit weiteren Belegen gelten für alle Monate und ändern sich nur mit
          trotz_fremdbelegen; "new" nutzt einen bestehenden Namen nur bei gleichen Stammdaten.
          date (ISO, mit notiz): setzt date, month und year. Das Zieldatum liegt immer im
          Fenster; liegt die Zeile vorher außerhalb, ist das eine Verschiebung in diesen Monat
          (z. B. § 13b in den Leistungsmonat) und braucht verschiebung_aus "JJJJ-MM" (der
          bisherige Monat der Zeile). Verschoben wird nur vom Zielmonat aus.
  umfang                  "voll" (Default): Faktenliste Pflicht, jede aktive Ausgabezeile im
                          Fenster steht in der Matrix. "teil": ohne Faktenliste, nur die
                          adressierten Zeilen; jede Herleitungszeile nennt ihre "quelle",
                          KZ 66 darf ohne Herleitung als gemessener Wert stehen.
  anlegen                 [{"id", "vendor_id", "date", "invoice_number"?, "brutto", "netto",
                           "ust_amount", "ust_rate"?, "tax_rate_id"?, "needs_review", "notiz"}]
                          neue Ausgabezeile (z. B. der Anteil ausländischer Steuer einer
                          § 13b-Rechnung, oder eine Rechnung ohne DATEV-GUID); besteht die id,
                          wird sie wie "aktualisieren" abgeglichen.
  ausgang                 zusätzlich "netto"/"ust_amount" (netto + ust_amount = brutto), gesetzt
                          vor tax_rate_id. Der WooCommerce-Sync schreibt sie beim nächsten Lauf
                          zurück (Driftzähler meldet es); ein erneuter Lauf stellt sie wieder her.
  sollwert.kennzahlen     optional {"81": wert, "43": wert}: Bemessung je Kennzahl nach dem Lauf.

Sicherungen:
  1. Dry-Run ist Default. Er wendet den Plan auf eine Kopie an und misst dort; die DB
     bleibt unberührt, es entstehen weder Backup noch Audit.
  2. Adressierung über id-Suffix, GUID-Präfix oder Rechnungsnummer; trifft ein Schlüssel
     nicht GENAU eine Zeile, bricht der Lauf ab. Eine aktive Ausgabezeile im Fenster ohne
     Matrix-Eintrag bricht ebenfalls ab (umfang voll).
  3. Die Sollwert-Herleitung wird vor jedem Lauf gegen die Faktenliste geprüft: jeder
     Beleg mit ausgewiesener Steuer steht in der KZ-66-Herleitung, jeder
     Reverse-Charge-Beleg in der KZ-67-Herleitung oder als begründete Abweichung, jede
     Abweichung vom Beleg trägt einen Grund, die Summen ergeben den Sollwert.
  4. --write: Schreib-Lock (BEGIN IMMEDIATE), darunter WAL-sicheres Backup, Plan neu
     gebaut (Re-Check), Plan auf eine Kopie des Backups angewendet und dort mit den
     App-Funktionen gemessen. Weicht KZ 66 oder KZ 67 vom Sollwert ab oder trägt eine
     andere Zeilenmenge needs_review=1 als die Matrix vorgibt, wird nichts geschrieben.
     Sonst Audit-CSV, dieselben Schritte in EINER Transaktion auf die DB, Commit.
     Die Kopie entsteht unter demselben Lock und bekommt dieselben Anweisungen; sie hat
     damit denselben Endzustand wie die DB.
  5. Idempotent: der Plan enthält nur echte Abweichungen vom Zielzustand.
  6. Nichts wird gelöscht außer eigenen verwaisten Lieferanten, und das nur, wenn zur
     Ausführungszeit keine Tabelle mehr auf sie verweist. Stillgelegte Zeilen behalten
     ihre Daten. Notizen werden angehängt, nie überschrieben.
  7. tax_rate_id wird NACH den Beträgen gesetzt: der Trigger belegtransaktion_tax_basis_update
     kopiert beim Setzen netto und ust_amount nach tax_basis_*.
  8. Jede adressierte Zeile (stilllegen, aktualisieren, importe_nachbearbeiten, ausgang)
     liegt im Fenster und hat den zulässigen Typ. Der Probelauf prüft zusätzlich: Belege
     außerhalb des Fensters unverändert (Prüfsumme), Monate mit Belegen von Lieferanten
     mit geänderten Stammdaten unverändert (KZ 66, KZ 67, Aufteilung, Sperre), und die
     Nachplanung auf dem Ergebnis ergibt 0 Änderungen (Idempotenz vor dem Commit).

Aufruf:
    .venv/bin/python scripts/belegabgleich_monat.py --env live \
        --matrix /pfad/data/imports/<monat>_korrekturmatrix.json \
        [--belegfakten /pfad/Belegfakten_<Monat>.json (nur umfang voll)] [--write] \
        [--db /pfad/kopie.db]
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sqlite3
import sys
import tempfile
import uuid
from datetime import date, datetime
from pathlib import Path

import aiosqlite

API_DIR = Path(__file__).resolve().parents[1]
for _pfad in (str(API_DIR), str(Path(__file__).resolve().parent)):
    if _pfad not in sys.path:
        sys.path.insert(0, _pfad)

from app.core.config import Settings  # noqa: E402
from app.repositories.tax_package_bundle_repo import prüfe_offene_punkte  # noqa: E402
from app.repositories.tax_report_repo import (  # noqa: E402
    fetch_ustva_kennzahlen, fetch_vorsteuer_kz66)
from app.services.steuerpaket_native.rechner import ustva_kennzahlen_aus_ausgang  # noqa: E402
from belegabgleich_hilfen import (  # noqa: E402
    _BELEG_SPALTEN, Plan, _audit_schreiben, _vendor, _zeile_nach_guid, _zeile_nach_suffix)
from belegfakten_zu_nachlauf_monat import Abbruch, _betrag, beleg_schlüssel  # noqa: E402

SCHEMA = "belegabgleich-korrekturmatrix-v1"
_ADRESSEN = ("id_suffix", "guid", "rechnungsnummer")
_DOKU = ("was", "zustand")
_BETRAGSFELDER = ("invoice_number", "brutto", "ust_amount", "ust_rate", "currency")
_VENDOR_FELDER = ("name", "land", "biz_share")
_ZEILEN_SCHLÜSSEL = set(_ADRESSEN + _DOKU + _BETRAGSFELDER) | {
    "netto", "tax_rate_id", "vendor", "vendor_land", "needs_review", "notiz",
    "trotz_fremdbelegen", "date", "verschiebung_aus"}
_ANLEGEN_FELDER = ("invoice_number", "brutto", "netto", "ust_amount", "ust_rate", "tax_rate_id",
                   "needs_review", "notiz")
_TOLERANZ = 0.005


def _iso_datum(wert, wo: str) -> date:
    try:
        if not (isinstance(wert, str) and len(wert) == 10):
            raise ValueError
        return date.fromisoformat(wert)
    except ValueError:
        raise Abbruch(f"{wo}: Datum {wert!r} ist kein ISO-Datum JJJJ-MM-TT") from None


# --------------------------------------------------------------------------------------
# Sollwert-Herleitung gegen die Faktenliste
# --------------------------------------------------------------------------------------

def prüfe_herleitung(matrix: dict, fakten: dict | None) -> dict:
    """Prüft die Herleitung beider Sollwerte gegen die Faktenliste. Liefert die Sollwerte.

    Ohne Faktenliste (umfang teil) bleibt die Arithmetik: jede Herleitungszeile nennt ihre
    Quelle, die Summen ergeben den Sollwert; die Vollständigkeit prüft nur die Faktenliste."""
    ohne_fakten = fakten is None
    records: dict = {}
    for r in (fakten or {}).get("records") or []:
        schlüssel = beleg_schlüssel(r)
        if schlüssel in records:
            raise Abbruch(f"Faktenliste: Beleg {schlüssel} doppelt")
        records[schlüssel] = r
    kurse = matrix.get("kurse") or {}
    soll = matrix.get("sollwert") or {}
    s66, s67 = soll.get("kz66") or {}, soll.get("kz67") or {}
    fehler: list[str] = []
    for name, s in (("KZ 66", s66), ("KZ 67", s67)):
        if not isinstance(s.get("wert"), (int, float)):
            fehler.append(f"{name}: wert fehlt")

    summe66, genannt66 = 0.0, set()
    for h in s66.get("herleitung") or []:
        if not h.get("beleg"):
            fehler.append(f"KZ 66: Herleitungszeile ohne beleg: {h}")
            continue
        r = records.get(h["beleg"])
        if r is None and not ohne_fakten:
            fehler.append(f"KZ 66: {h.get('beleg')} steht nicht in der Faktenliste")
            continue
        if h["beleg"] in genannt66:
            fehler.append(f"KZ 66: {h['beleg']} steht doppelt in der Herleitung")
            continue
        genannt66.add(h["beleg"])
        if r is None:
            if not (h.get("quelle") or "").strip():
                fehler.append(f"KZ 66: {h['beleg']} ohne Faktenliste braucht eine quelle")
            summe66 += float(h["ansatz"])
            continue
        ausgewiesen = _betrag(r.get("ausgewiesene_steuer"))
        if abs(float(h["ausgewiesen"]) - ausgewiesen) > _TOLERANZ:
            fehler.append(f"KZ 66: {h['beleg']} ausgewiesen {h['ausgewiesen']}, laut "
                          f"Faktenliste {ausgewiesen}")
        in_eur = (r.get("steuerwaehrung") or "EUR").upper() == "EUR"
        if (not in_eur or abs(float(h["ansatz"]) - ausgewiesen) > _TOLERANZ) \
                and not (h.get("grund") or "").strip():
            fehler.append(f"KZ 66: {h['beleg']} Ansatz {h['ansatz']} weicht von der "
                          f"ausgewiesenen Steuer {ausgewiesen} ab, Begründung fehlt")
        summe66 += float(h["ansatz"])
    ohne66 = sorted(k for k, r in records.items()
                    if _betrag(r.get("ausgewiesene_steuer")) and k not in genannt66)
    if ohne66:
        fehler.append("KZ 66: Belege mit ausgewiesener Steuer ohne Herleitung: " + ", ".join(ohne66))
    if (s66.get("herleitung") is not None or not ohne_fakten) \
            and abs(round(summe66, 2) - float(s66.get("wert", -1))) > _TOLERANZ:
        fehler.append(f"KZ 66: Summe der Ansätze {summe66:.2f} ergibt nicht den Sollwert "
                      f"{s66.get('wert')}")

    satz = float(s67.get("satz") or 0)
    basis67, genannt67 = 0.0, set()
    basis_kz = {"46/47": 0.0, "84/85": 0.0}
    for h in s67.get("herleitung") or []:
        if not h.get("beleg"):
            fehler.append(f"KZ 67: Herleitungszeile ohne beleg: {h}")
            continue
        r = records.get(h["beleg"])
        if r is None and not ohne_fakten:
            fehler.append(f"KZ 67: {h.get('beleg')} steht nicht in der Faktenliste")
            continue
        if h["beleg"] in genannt67:
            fehler.append(f"KZ 67: {h['beleg']} steht doppelt in der Herleitung")
            continue
        genannt67.add(h["beleg"])
        if h.get("kz") not in ("46/47", "84/85"):
            fehler.append(f"KZ 67: {h['beleg']} kz {h.get('kz')!r}, erwartet 46/47 oder 84/85")
        if r is None:
            if not (h.get("quelle") or "").strip():
                fehler.append(f"KZ 67: {h['beleg']} ohne Faktenliste braucht eine quelle")
        else:
            betrag = _betrag(r.get("bruttobetrag"))   # Vorzeichen bleibt: Gutschrift mindert
            währung = (r.get("waehrung") or "EUR").upper()
            if währung != "EUR" and währung not in kurse:
                fehler.append(f"KZ 67: {h['beleg']} kein Kurs für {währung}")
                continue
            erwartet = betrag if währung == "EUR" else round(betrag / float(kurse[währung]), 2)
            if abs(float(h["bemessung"]) - erwartet) > _TOLERANZ \
                    and not (h.get("grund") or "").strip():
                fehler.append(f"KZ 67: {h['beleg']} Bemessung {h['bemessung']} statt "
                              f"{erwartet:.2f} ({betrag:.2f} {währung}), Begründung fehlt")
        anteil = float(h.get("biz_share", 1.0))
        if not 0.0 <= anteil <= 1.0:
            fehler.append(f"KZ 67: {h['beleg']} biz_share {anteil} außerhalb 0..1")
        # KZ 67 ist der Abzug (biz_share-gewichtet), Kz 46/84 und 47/85 die volle Schuld.
        basis67 += float(h["bemessung"]) * anteil
        if h.get("kz") in basis_kz:
            basis_kz[h["kz"]] += float(h["bemessung"])
    for a in s67.get("abweichungen") or []:
        if (not ohne_fakten and a.get("beleg") not in records) \
                or not (a.get("grund") or "").strip():
            fehler.append(f"KZ 67: Abweichung {a.get('beleg')} ohne Beleg oder ohne Grund")
        if a.get("beleg") in genannt67:
            fehler.append(f"KZ 67: {a.get('beleg')} steht doppelt (Herleitung oder Abweichung)")
        genannt67.add(a.get("beleg"))
    ohne67 = sorted(k for k, r in records.items()
                    if "reverse charge" in (r.get("behandlung") or "").lower()
                    and k not in genannt67)
    if ohne67:
        fehler.append("KZ 67: Reverse-Charge-Belege ohne Herleitung oder begründete "
                      "Abweichung: " + ", ".join(ohne67))
    # So rechnet fetch_vorsteuer_kz66: Summe netto x Satz, am Ende gerundet.
    if abs(round(basis67 * satz, 2) - float(s67.get("wert", -1))) > _TOLERANZ:
        fehler.append(f"KZ 67: abziehbare Bemessung {basis67:.2f} x {satz} = {basis67 * satz:.2f} ergibt "
                      f"nicht den Sollwert {s67.get('wert')}")
    # Aufteilung auf die Kennzahlenpaare, gerundet wie fetch_ustva_kennzahlen je Steuersatz.
    aufteilung = {"46": round(basis_kz["46/47"], 2), "47": round(basis_kz["46/47"] * satz, 2),
                  "84": round(basis_kz["84/85"], 2), "85": round(basis_kz["84/85"] * satz, 2)}
    for kz, wert in (s67.get("aufteilung") or {}).items():
        if kz not in aufteilung or abs(float(wert) - aufteilung[kz]) > _TOLERANZ:
            fehler.append(f"KZ 67: Aufteilung Kz {kz} {wert} passt nicht zur Herleitung "
                          f"{aufteilung.get(kz)}")

    if fehler:
        raise Abbruch("Sollwert-Herleitung:\n  " + "\n  ".join(fehler))
    return {"kz66": float(s66["wert"]), "kz67": float(s67["wert"]), "aufteilung": aufteilung,
            "kennzahlen": {str(k): float(v) for k, v in (soll.get("kennzahlen") or {}).items()}}


# --------------------------------------------------------------------------------------
# Plan
# --------------------------------------------------------------------------------------

def _zeile_nach_nr(con: sqlite3.Connection, nr: str) -> sqlite3.Row:
    treffer = con.execute(
        f"SELECT {_BELEG_SPALTEN} FROM belegtransaktion "
        "WHERE source = 'datev_import' AND invoice_number = ?", (nr,)).fetchall()
    if len(treffer) != 1:
        raise Abbruch(f"Rechnungsnummer {nr!r} trifft {len(treffer)} Zeilen, erwartet 1")
    return treffer[0]


def _adresse(con: sqlite3.Connection, e: dict) -> sqlite3.Row:
    arten = [a for a in _ADRESSEN if a in e]
    if len(arten) != 1:
        raise Abbruch(f"Eintrag braucht genau eine Adresse ({', '.join(_ADRESSEN)}): {e}")
    wert = e[arten[0]]
    if arten[0] == "id_suffix":
        return _zeile_nach_suffix(con, wert)
    if arten[0] == "guid":
        return _zeile_nach_guid(con, wert)
    return _zeile_nach_nr(con, wert)


def _schlüssel_prüfen(e: dict, erlaubt: set, abschnitt: str) -> None:
    fremd = sorted(set(e) - erlaubt)
    if fremd:
        raise Abbruch(f"{abschnitt}: unbekannte Felder {fremd} in {e}")


def _vendor_referenzen(con: sqlite3.Connection) -> list[tuple[str, str]]:
    """(tabelle, spalte) aller Fremdschlüssel auf vendor, belegtransaktion immer dabei."""
    refs = {("belegtransaktion", "vendor_id")}
    for (tabelle,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'"):
        for fk in con.execute(f"PRAGMA foreign_key_list('{tabelle}')"):
            if fk[2] == "vendor":
                refs.add((tabelle, fk[3]))
    return sorted(refs)


def _gleich(a, b) -> bool:
    """Stammdatenvergleich: Zahlen numerisch, Texte mit leer = NULL."""
    if isinstance(a, (int, float)) or isinstance(b, (int, float)):
        try:
            return abs(float(a or 0.0) - float(b or 0.0)) <= 1e-9
        except (TypeError, ValueError):
            return False
    return (a or "") == (b or "")


def _v(con: sqlite3.Connection, vstand: dict, vid: str | None) -> dict | None:
    """Stammdaten eines Lieferanten, wie sie nach den bisher geplanten Schritten aussehen.

    Jeder Lieferanten-Zweig liest und schreibt nur über diese Projektion. So sieht ein
    späterer Eintrag, was ein früherer desselben Plans schon ändert oder anlegt, und die
    Nachplanung nach dem Commit findet denselben Stand wie der Plan davor."""
    if vid is None:
        return None
    if vid not in vstand:
        r = _vendor(con, vid)
        if r is None:
            return None
        vstand[vid] = {"id": r["id"], "name": r["name"], "land": r["land"],
                       "biz_share": r["biz_share"], "neu": False, "geändert": False,
                       "name_geändert": False}
    return vstand[vid]


def _namens_treffer(con: sqlite3.Connection, vstand: dict, name: str) -> list[str]:
    """IDs der Lieferanten, die nach dem bisherigen Plan diesen Namen tragen."""
    ids = [r[0] for r in con.execute("SELECT id FROM vendor WHERE name = ?", (name,))
           if r[0] not in vstand]
    return ids + [vid for vid, v in vstand.items() if v["name"] == name]


def _fremdbelege(con: sqlite3.Connection, vid: str, row_id: str) -> int:
    return con.execute("SELECT COUNT(*) FROM belegtransaktion WHERE vendor_id = ? AND id <> ?",
                       (vid, row_id)).fetchone()[0]


def _geteilt_prüfen(con: sqlite3.Connection, v: dict, row: sqlite3.Row, felder: dict,
                    erlaubt: bool, was: str) -> None:
    """Stammdaten eines Lieferanten mit weiteren Belegen gelten für alle Monate: eine
    Änderung braucht trotz_fremdbelegen. Keine Änderung, keine Freigabe nötig."""
    änderung = [f for f, w in felder.items() if not _gleich(v[f], w)]
    if not änderung or erlaubt or v["neu"]:
        return
    n = _fremdbelege(con, v["id"], row["id"])
    if n:
        raise Abbruch(f"{row['id'][-8:]}: Vendor {v['name']!r} trägt {n} weitere Belege; {was} "
                      f"{', '.join(änderung)} gilt für alle Monate und braucht trotz_fremdbelegen")


def _vsetzen(con: sqlite3.Connection, plan: Plan, vstand: dict, v: dict, feld: str, wert,
             aktion: str, row: sqlite3.Row) -> bool:
    if feld not in _VENDOR_FELDER:
        raise Abbruch(f"{row['id'][-8:]}: Vendor-Feld {feld!r} nicht erlaubt")
    if _gleich(v[feld], wert):
        return False
    if v["neu"]:
        raise Abbruch(f"{row['id'][-8:]}: Vendor {v['name']!r} wird in diesem Plan angelegt, "
                      f"{feld} gehört in den new-Eintrag")
    if feld == "name":
        andere = [vid for vid in _namens_treffer(con, vstand, wert) if vid != v["id"]]
        if andere:
            raise Abbruch(f"{row['id'][-8:]}: Name {wert!r} gehört schon Lieferant {andere[0]}")
        v["name_geändert"] = True
    plan.feld(aktion, "vendor", v["id"], feld, v[feld], wert)
    v[feld] = wert
    v["geändert"] = True
    return True


def _zeile_anwenden(con: sqlite3.Connection, plan: Plan, e: dict, row: sqlite3.Row,
                    aktion: str, steuersätze: set, umgehängt: dict, vstand: dict,
                    neue_einträge: list) -> None:
    vendor_id = row["vendor_id"]
    vend = _v(con, vstand, vendor_id)
    lieferant = vend["name"] if vend else "?"
    aktionen: list[str] = []

    va = e.get("vendor") or {}
    if va and (len(va) != 1 or next(iter(va)) not in ("repoint", "rename", "new")):
        raise Abbruch(f"{row['id'][-8:]}: vendor braucht genau eines von repoint/rename/new")
    if "repoint" in va:
        ziel = _v(con, vstand, va["repoint"]["id"])
        if ziel is None:
            raise Abbruch(f"{row['id'][-8:]}: Ziel-Vendor {va['repoint']['id']!r} existiert nicht")
        setz = va["repoint"].get("set") or {}
        _geteilt_prüfen(con, ziel, row, setz, bool(va["repoint"].get("trotz_fremdbelegen")), "set")
        for feld, wert in setz.items():
            if _vsetzen(con, plan, vstand, ziel, feld, wert, "vendor_set", row):
                aktionen.append(f"Lieferant-{feld} -> {wert}")
        lieferant = ziel["name"]
        if plan.feld("vendor_repoint", "belegtransaktion", row["id"], "vendor_id",
                     vendor_id, ziel["id"]):
            aktionen.append(f"Lieferant -> {lieferant}")
            umgehängt.setdefault(vendor_id, set()).add(row["id"])
        vendor_id = ziel["id"]
    elif "rename" in va:
        r = va["rename"]
        if vend is None:
            raise Abbruch(f"{row['id'][-8:]}: kein Vendor zum Umbenennen")
        felder = {f: r[f] for f in _VENDOR_FELDER if f in r}
        _geteilt_prüfen(con, vend, row, felder, bool(r.get("trotz_fremdbelegen")), "rename")
        for feld, wert in felder.items():
            if _vsetzen(con, plan, vstand, vend, feld, wert, "vendor_rename", row):
                aktionen.append(f"Lieferant-{feld} -> {wert}")
        lieferant = vend["name"]
    elif "new" in va:
        neu = va["new"]
        # Gesucht wird im geplanten Stand: ein im selben Plan angelegter oder umbenannter
        # Lieferant wird gefunden, ein im Plan wegbenannter nicht mehr.
        treffer = _namens_treffer(con, vstand, neu["name"])
        if len(treffer) > 1:
            raise Abbruch(f"{row['id'][-8:]}: Vendor-Name {neu['name']!r} existiert mehrfach")
        if treffer:
            # Wiederverwendet wird nur ein Lieferant, dessen Stammdaten schon stimmen:
            # land und biz_share gelten für alle Monate, "new" schreibt sie nie um.
            v0 = _v(con, vstand, treffer[0])
            if not (_gleich(v0["land"], neu["land"]) and _gleich(v0["biz_share"], neu["biz_share"])):
                raise Abbruch(f"{row['id'][-8:]}: Vendor {neu['name']!r} besteht mit land "
                              f"{v0['land']!r} und biz_share {v0['biz_share']}, die Matrix will "
                              f"{neu['land']!r} und {neu['biz_share']}; einen geteilten Lieferanten "
                              "nur über repoint mit set und trotz_fremdbelegen ändern")
            ziel_id = v0["id"]
        else:
            ziel_id = "vend_" + uuid.uuid4().hex[:24]
            plan.korrekturen.append({"aktion": "vendor_neu", "id": ziel_id,
                                     "feld": "vendor.name", "alt": "", "neu": neu["name"]})
            plan.schritte.append((
                "INSERT INTO vendor (id, name, biz_share, land, is_manual, external_source, "
                "external_id) VALUES (?,?,?,?,0,'datev_import',NULL)",
                (ziel_id, neu["name"], neu["biz_share"], neu["land"])))
            vstand[ziel_id] = {"id": ziel_id, "name": neu["name"], "land": neu["land"],
                               "biz_share": neu["biz_share"], "neu": True, "geändert": False,
                               "name_geändert": False}
            aktionen.append(f"Lieferant neu: {neu['name']}")
        neue_einträge.append((row["id"], ziel_id, neu))
        if plan.feld("vendor_repoint", "belegtransaktion", row["id"], "vendor_id",
                     vendor_id, ziel_id):
            umgehängt.setdefault(vendor_id, set()).add(row["id"])
        vendor_id, lieferant = ziel_id, neu["name"]

    if "vendor_land" in e:
        v = _v(con, vstand, vendor_id)
        if v is None:
            raise Abbruch(f"{row['id'][-8:]}: vendor_land nur für einen bestehenden Lieferanten")
        _geteilt_prüfen(con, v, row, {"land": e["vendor_land"]}, bool(e.get("trotz_fremdbelegen")),
                        "vendor_land")
        if _vsetzen(con, plan, vstand, v, "land", e["vendor_land"], "vendor_land", row):
            aktionen.append(f"Land -> {e['vendor_land']}")

    for feld in _BETRAGSFELDER:
        if feld in e and plan.feld(aktion, "belegtransaktion", row["id"], feld, row[feld], e[feld]):
            aktionen.append(feld)
    brutto = e.get("brutto", row["brutto"])
    ust = e.get("ust_amount", row["ust_amount"])
    netto_soll = e.get("netto")
    if netto_soll is None and ("brutto" in e or "ust_amount" in e):
        netto_soll = round((brutto or 0.0) - (ust or 0.0), 2)
    if netto_soll is not None and plan.feld(aktion, "belegtransaktion", row["id"], "netto",
                                            row["netto"], netto_soll):
        aktionen.append("netto")
    if "date" in e:
        ziel = _iso_datum(e["date"], row["id"][-8:])
        if not (e.get("notiz") or "").strip():
            raise Abbruch(f"{row['id'][-8:]}: date braucht eine notiz (Rechnungsdatum, Grund)")
        if plan.feld(aktion, "belegtransaktion", row["id"], "date", row["date"], e["date"]):
            aktionen.append(f"Datum {row['date']} -> {e['date']}")
        mj = con.execute("SELECT month, year FROM belegtransaktion WHERE id = ?",
                         (row["id"],)).fetchone()
        plan.feld(aktion, "belegtransaktion", row["id"], "month", mj[0], ziel.month)
        plan.feld(aktion, "belegtransaktion", row["id"], "year", mj[1], ziel.year)
    if "tax_rate_id" in e:
        if e["tax_rate_id"] not in steuersätze:
            raise Abbruch(f"{row['id'][-8:]}: tax_rate_id {e['tax_rate_id']!r} existiert nicht")
        if plan.feld(aktion, "belegtransaktion", row["id"], "tax_rate_id", row["tax_rate_id"],
                     e["tax_rate_id"]):
            aktionen.append(e["tax_rate_id"])
    if e.get("needs_review") not in (0, 1):
        raise Abbruch(f"{row['id'][-8:]}: needs_review 0 oder 1 fehlt")
    if plan.feld(aktion, "belegtransaktion", row["id"], "needs_review", row["needs_review"],
                 e["needs_review"]):
        aktionen.append(f"needs_review {e['needs_review']}")
    if "notiz" in e:
        if plan.notiz(aktion, row, e["notiz"]):
            aktionen.append("Notiz")
    elif aktion == "aktualisieren":
        raise Abbruch(f"{row['id'][-8:]}: notiz fehlt")
    plan.bericht.append({"suffix": row["id"][-8:], "lieferant": lieferant,
                         "ust_vorher": row["ust_amount"] or 0.0, "ust_nachher": ust or 0.0,
                         "aktion": ", ".join(aktionen) or "unverändert"})


def plane(con: sqlite3.Connection, matrix: dict) -> tuple[Plan, set]:
    """Baut den Änderungsplan. Liefert (plan, ids mit needs_review=1 laut Matrix).

    plan.fremde_monate nennt die Monate außerhalb des Fensters, in denen Lieferanten mit
    geänderten Stammdaten Belege tragen; der Probelauf misst sie vorher und nachher."""
    start, ende = matrix["fenster"]["start"], matrix["fenster"]["ende_exklusiv"]
    plan = Plan()
    adressiert: set[str] = set()
    review_soll: set[str] = set()
    umgehängt: dict[str, set] = {}
    vstand: dict[str, dict] = {}
    neue_einträge: list = []
    steuersätze = {r[0] for r in con.execute("SELECT id FROM tax_rate")}

    verschoben: dict[str, str] = {}   # id -> Herkunftsmonat einer Verschiebung ins Fenster

    def _merke(row: sqlite3.Row, abschnitt: str, ziel_datum: str | None = None,
               herkunft: str | None = None) -> None:
        # Jede adressierte Zeile muss eine Ausgabezeile im geprüften Fenster sein: nur dort
        # misst der Sollwertvergleich, eine Änderung anderer Perioden liefe ungeprüft durch.
        # Mit "date" zählt das Zieldatum: die Zeile wird in dieses Fenster verschoben, nie hinaus.
        if ziel_datum is not None:
            _iso_datum(ziel_datum, f"{abschnitt} {row['id'][-8:]}")
        datum = ziel_datum or row["date"] or ""
        if row["type"] != "expense" or not (start <= datum < ende):
            raise Abbruch(f"{abschnitt} {row['id'][-8:]}: keine Ausgabezeile im Fenster "
                          f"{start}..{ende} ({row['type']}, {datum})")
        if row["id"] in adressiert:
            raise Abbruch(f"Zeile {row['id'][-8:]} ist in der Matrix doppelt adressiert")
        adressiert.add(row["id"])
        if not (start <= (row["date"] or "") < ende):
            # Die Matrix nennt den Herkunftsmonat ausdrücklich: ein falsch adressierter Beleg
            # aus einem anderen Monat wird so nicht still in dieses Fenster gezogen.
            monat = (row["date"] or "")[:7]
            if herkunft != monat:
                raise Abbruch(f"{abschnitt} {row['id'][-8:]}: Verschiebung aus {monat} braucht "
                              f"verschiebung_aus \"{monat}\" (Matrix: {herkunft!r})")
            verschoben[row["id"]] = monat

    for e in matrix.get("stilllegen") or []:
        _schlüssel_prüfen(e, set(_ADRESSEN + _DOKU) | {"notiz"}, "stilllegen")
        row = _adresse(con, e)
        _merke(row, "stilllegen")
        if not (e.get("notiz") or "").strip():
            raise Abbruch(f"stilllegen {row['id'][-8:]}: notiz fehlt")
        plan.feld("stilllegen", "belegtransaktion", row["id"], "is_cancelled",
                  row["is_cancelled"], 1)
        plan.notiz("stilllegen", row, e["notiz"])
        plan.bericht.append({"suffix": row["id"][-8:], "lieferant": "", "aktion": "stillgelegt",
                             "ust_vorher": row["ust_amount"] or 0.0, "ust_nachher": None})

    for abschnitt in ("aktualisieren", "importe_nachbearbeiten"):
        for e in matrix.get(abschnitt) or []:
            _schlüssel_prüfen(e, _ZEILEN_SCHLÜSSEL, abschnitt)
            row = _adresse(con, e)
            _merke(row, abschnitt, e.get("date"), e.get("verschiebung_aus"))
            _zeile_anwenden(con, plan, e, row, abschnitt, steuersätze, umgehängt, vstand,
                            neue_einträge)
            if e["needs_review"] == 1:
                review_soll.add(row["id"])

    for e in matrix.get("anlegen") or []:
        _schlüssel_prüfen(e, set(_DOKU + _ANLEGEN_FELDER) | {"id", "vendor_id", "date"}, "anlegen")
        fehlt = [k for k in ("id", "vendor_id", "date", "brutto", "netto", "ust_amount",
                             "needs_review", "notiz") if e.get(k) in (None, "")]
        if fehlt:
            raise Abbruch(f"anlegen {e.get('id')}: Pflichtfelder fehlen: {', '.join(fehlt)}")
        wo = f"anlegen {e['id']}"
        ziel = _iso_datum(e["date"], wo)
        if abs(float(e["brutto"]) - float(e["netto"]) - float(e["ust_amount"])) > _TOLERANZ:
            raise Abbruch(f"{wo}: netto {e['netto']} + ust_amount {e['ust_amount']} ergibt nicht "
                          f"brutto {e['brutto']}")
        lieferant = _vendor(con, e["vendor_id"])
        if lieferant is None:
            raise Abbruch(f"{wo}: Lieferant {e['vendor_id']!r} existiert nicht")
        row = con.execute(f"SELECT {_BELEG_SPALTEN} FROM belegtransaktion WHERE id = ?",
                          (e["id"],)).fetchone()
        if row is not None:
            # Besteht die Zeile (zweiter Lauf), wird sie wie "aktualisieren" abgeglichen;
            # Lieferant und Datum einer bestehenden Zeile ändert dieser Abschnitt nie.
            if row["vendor_id"] != e["vendor_id"] or row["date"] != e["date"] \
                    or row["is_cancelled"]:
                raise Abbruch(f"{wo}: besteht mit anderem Lieferanten oder Datum oder storniert")
            _merke(row, "anlegen")
            _zeile_anwenden(con, plan, {k: e[k] for k in _ANLEGEN_FELDER if k in e}, row,
                            "anlegen", steuersätze, umgehängt, vstand, neue_einträge)
        else:
            if not (start <= e["date"] < ende):
                raise Abbruch(f"{wo}: Datum {e['date']} außerhalb des Fensters {start}..{ende}")
            if e["needs_review"] not in (0, 1):
                raise Abbruch(f"{wo}: needs_review 0 oder 1 fehlt")
            if "tax_rate_id" in e and e["tax_rate_id"] not in steuersätze:
                raise Abbruch(f"{wo}: tax_rate_id {e['tax_rate_id']!r} existiert nicht")
            if e["id"] in adressiert:
                raise Abbruch(f"Zeile {e['id'][-8:]} ist in der Matrix doppelt adressiert")
            adressiert.add(e["id"])
            plan.korrekturen.append({"aktion": "anlegen", "id": e["id"], "feld": "belegtransaktion",
                                     "alt": "", "neu": f"{float(e['brutto']):.2f} EUR"})
            # tax_rate_id im INSERT: der Trigger belegtransaktion_tax_basis_insert übernimmt
            # netto und ust_amount als Vergabebasis.
            plan.schritte.append((
                "INSERT INTO belegtransaktion (id, type, vendor_id, date, month, year, "
                "invoice_number, brutto, netto, ust_amount, ust_rate, currency, source, "
                "beleg_classification, needs_review, payment_status, notes, tax_rate_id) "
                "VALUES (?, 'expense', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'EUR', 'datev_import', "
                "'rechnungseingang', ?, 'unknown', ?, ?)",
                (e["id"], e["vendor_id"], e["date"], ziel.month, ziel.year,
                 e.get("invoice_number"), e["brutto"], e["netto"], e["ust_amount"],
                 e.get("ust_rate"), e["needs_review"], e["notiz"], e.get("tax_rate_id"))))
            plan.bericht.append({"suffix": e["id"][-8:], "lieferant": lieferant["name"],
                                 "ust_vorher": 0.0, "ust_nachher": float(e["ust_amount"]),
                                 "aktion": "angelegt"})
        if e["needs_review"] == 1:
            review_soll.add(e["id"])

    if matrix.get("umfang", "voll") == "voll":
        ohne = sorted(r[0][-8:] for r in con.execute(
            "SELECT id FROM belegtransaktion WHERE type = 'expense' "
            "AND COALESCE(is_cancelled, 0) = 0 AND date >= ? AND date < ?", (start, ende))
            if r[0] not in adressiert)
        if ohne:
            raise Abbruch("aktive Ausgabezeilen im Fenster ohne Matrix-Eintrag: " + ", ".join(ohne)
                          + " - erst in die Matrix aufnehmen")
    else:
        # umfang teil: nicht adressierte Zeilen bleiben unberührt, ihr Prüfvorbehalt auch.
        review_soll |= {r[0] for r in con.execute(
            "SELECT id FROM belegtransaktion WHERE type = 'expense' AND needs_review = 1 "
            "AND COALESCE(is_cancelled, 0) = 0 AND date >= ? AND date < ?", (start, ende))
            if r[0] not in adressiert}

    # Lieferanten nach dem Plan: jeder new-Eintrag muss seinen Lieferanten so vorfinden, wie er
    # ihn verlangt (eine spätere Änderung desselben Lieferanten widerspräche der Nachplanung),
    # und kein im Plan vergebener Name darf es danach zweimal geben.
    for rid, vid, neu in neue_einträge:
        v = vstand[vid]
        if not (v["name"] == neu["name"] and _gleich(v["land"], neu["land"])
                and _gleich(v["biz_share"], neu["biz_share"])):
            raise Abbruch(f"{rid[-8:]}: new {neu['name']!r} widerspricht einer späteren Änderung "
                          "desselben Lieferanten im Plan")
    for name in {v["name"] for v in vstand.values() if v["neu"] or v["name_geändert"]}:
        if len(_namens_treffer(con, vstand, name)) > 1:
            raise Abbruch(f"Lieferantenname {name!r} gäbe es nach dem Plan mehrfach")

    for e in matrix.get("ausgang") or []:
        _schlüssel_prüfen(e, set(_DOKU) | {"id", "shipment_origin", "tax_rate_id", "notiz",
                                           "netto", "ust_amount"}, "ausgang")
        treffer = con.execute(
            "SELECT id, type, date, COALESCE(is_cancelled, 0) AS is_cancelled, shipment_origin, "
            "shipment_origin_state, tax_rate_id, notes, brutto, netto, ust_amount "
            "FROM belegtransaktion WHERE id = ?",
            (e.get("id"),)).fetchall()
        if len(treffer) != 1 or treffer[0]["type"] != "income":
            raise Abbruch(f"Ausgangsbeleg {e.get('id')!r} trifft {len(treffer)} Ausgangszeilen, "
                          "erwartet 1")
        z = treffer[0]
        if z["is_cancelled"] or not (start <= (z["date"] or "") < ende):
            raise Abbruch(f"Ausgangsbeleg {z['id']}: nicht im Fenster {start}..{ende} oder "
                          f"storniert ({z['date']})")
        if "shipment_origin" in e:
            if z["shipment_origin"] not in (None, e["shipment_origin"]):
                raise Abbruch(f"{z['id']}: trägt schon Versandherkunft {z['shipment_origin']!r}")
            if z["shipment_origin"] is None:
                # Herkunft zuerst, Zustand danach: sonst setzt der Trigger
                # belegtransaktion_shipment_origin_state_verfaellt den Zustand zurück.
                plan.feld("ausgang", "belegtransaktion", z["id"], "shipment_origin", None,
                          e["shipment_origin"])
                plan.feld("ausgang", "belegtransaktion", z["id"], "shipment_origin_state",
                          z["shipment_origin_state"], "resolved")
        if "netto" in e or "ust_amount" in e:
            if "tax_rate_id" not in e:
                # Beträge nur zusammen mit der Klassifizierung: sonst bliebe die Vergabebasis
                # einer schon klassifizierten Zeile auf dem alten Betrag stehen.
                raise Abbruch(f"{z['id']}: netto/ust_amount nur zusammen mit tax_rate_id")
            netto = float(e.get("netto", z["netto"] or 0.0))
            ust = float(e.get("ust_amount", z["ust_amount"] or 0.0))
            if abs(float(z["brutto"] or 0.0) - netto - ust) > _TOLERANZ:
                raise Abbruch(f"{z['id']}: netto {netto} + ust_amount {ust} ergibt nicht "
                              f"brutto {z['brutto']}")
            # Vor der Klassifizierung: der Trigger belegtransaktion_tax_basis_update übernimmt
            # beim Setzen der tax_rate_id genau diese Beträge als Vergabebasis.
            plan.feld("ausgang", "belegtransaktion", z["id"], "netto", z["netto"], netto)
            plan.feld("ausgang", "belegtransaktion", z["id"], "ust_amount", z["ust_amount"], ust)
        if "tax_rate_id" in e:
            if e["tax_rate_id"] not in steuersätze:
                raise Abbruch(f"{z['id']}: tax_rate_id {e['tax_rate_id']!r} existiert nicht")
            if z["tax_rate_id"] not in (None, e["tax_rate_id"]):
                raise Abbruch(f"{z['id']}: trägt schon die Klassifizierung {z['tax_rate_id']!r}")
            plan.feld("ausgang", "belegtransaktion", z["id"], "tax_rate_id", z["tax_rate_id"],
                      e["tax_rate_id"])
        if not (e.get("notiz") or "").strip():
            raise Abbruch(f"{z['id']}: notiz fehlt")
        plan.notiz("ausgang", z, e["notiz"])

    refs = _vendor_referenzen(con)
    for vid in matrix.get("vendor_loeschen_wenn_verwaist") or []:
        if con.execute("SELECT 1 FROM vendor WHERE id = ?", (vid,)).fetchone() is None:
            continue
        rest = sum(con.execute(f"SELECT COUNT(*) FROM {t} WHERE {s} = ?", (vid,)).fetchone()[0]
                   for t, s in refs) - len(umgehängt.get(vid, ()))
        if rest > 0:
            print(f"  Hinweis: Lieferant {vid} trägt noch {rest} Verweise, bleibt stehen.")
            continue
        bedingung = " AND ".join(f"NOT EXISTS (SELECT 1 FROM {t} WHERE {s} = ?)" for t, s in refs)
        plan.korrekturen.append({"aktion": "vendor_geloescht", "id": vid, "feld": "vendor",
                                 "alt": "verwaist", "neu": ""})
        plan.schritte.append((f"DELETE FROM vendor WHERE id = ? AND {bedingung}",
                              (vid,) + (vid,) * len(refs)))

    monate: set[str] = set()
    for vid in (vid for vid, v in vstand.items() if v["geändert"]):
        monate.update(r[0] for r in con.execute(
            "SELECT DISTINCT substr(date, 1, 7) FROM belegtransaktion WHERE vendor_id = ? "
            "AND NOT (date >= ? AND date < ?)", (vid, start, ende)))
    plan.fremde_monate = sorted(m for m in monate if m)
    plan.verschoben = verschoben
    return plan, review_soll


# --------------------------------------------------------------------------------------
# Messen mit den Funktionen der App
# --------------------------------------------------------------------------------------

def _kopieren(quelle: Path, ziel: Path) -> None:
    src = sqlite3.connect(quelle.resolve().as_uri() + "?mode=ro", uri=True)
    dst = sqlite3.connect(ziel)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def _anwenden(pfad: Path, schritte: list) -> None:
    con = sqlite3.connect(pfad)
    try:
        con.execute("PRAGMA foreign_keys = ON")
        for sql, params in schritte:
            con.execute(sql, params)
        con.commit()
    finally:
        con.close()


def _review_ids(con: sqlite3.Connection, fenster: tuple[str, str]) -> set[str]:
    return {r[0] for r in con.execute(
        "SELECT id FROM belegtransaktion WHERE type = 'expense' AND needs_review = 1 "
        "AND COALESCE(is_cancelled, 0) = 0 AND date >= ? AND date < ?", fenster)}


def messen(pfad: Path, fenster: tuple[str, str]) -> dict:
    async def _lauf():
        async with aiosqlite.connect(pfad) as db:
            vst = await fetch_vorsteuer_kz66(db, fenster)
            befund = await prüfe_offene_punkte(db, fenster)
            ustva = await fetch_ustva_kennzahlen(db, vst["kz66_total"], fenster,
                                                 kz67_total=vst["kz67_total"])
            return vst, befund, ustva
    vst, befund, ustva = asyncio.run(_lauf())
    # Dieselbe Ableitung wie der ELSTER-Export: Bemessung Kz 46/84, Steuer Kz 47/85.
    kz = ustva_kennzahlen_aus_ausgang(ustva["ausgang"])
    aufteilung = {k: float(kz["bemessung"].get(k, 0.0)) for k in ("46", "84")}
    aufteilung.update({k: float(kz["steuer"].get(k, 0.0)) for k in ("47", "85")})
    con = sqlite3.connect(pfad)
    try:
        review = _review_ids(con, fenster)
    finally:
        con.close()
    return {"kz66": vst["kz66_total"], "kz67": vst["kz67_total"], "befund": befund,
            "review": review, "aufteilung": aufteilung,
            "bemessung": {str(k): float(v) for k, v in kz["bemessung"].items()}}


def _monatsfenster(monat: str) -> tuple[str, str]:
    jahr, mon = int(monat[:4]), int(monat[5:7])
    return f"{jahr}-{mon:02d}-01", f"{jahr + (mon == 12)}-{mon % 12 + 1:02d}-01"


def _kennzahlen_kurz(mess: dict) -> tuple:
    return (mess["kz66"], mess["kz67"], tuple(sorted(mess["aufteilung"].items())),
            mess["befund"].offen, mess["befund"].nicht_bestimmt)


def _prüfsumme_außerhalb(pfad: Path, fenster: tuple[str, str],
                         ohne: frozenset = frozenset()) -> str:
    """Prüfsumme aller Belegzeilen außerhalb des Fensters (jede Spalte), ohne die Zeilen,
    die der Plan ausdrücklich in das Fenster verschiebt."""
    h = hashlib.sha256()
    con = sqlite3.connect(pfad)
    try:
        for r in con.execute("SELECT id, * FROM belegtransaktion WHERE NOT (date >= ? AND "
                             "date < ?) OR date IS NULL ORDER BY id", fenster):
            if r[0] in ohne:
                continue
            h.update(repr(r).encode("utf-8"))
    finally:
        con.close()
    return h.hexdigest()


def _probelauf(quelle: Path, ablage: Path, plan: Plan, fenster: tuple[str, str],
               matrix: dict) -> tuple[dict, dict]:
    """Plan auf eine Kopie anwenden und dort prüfen, bevor die DB etwas sieht:
    Kennzahlen des Fensters vorher und nachher (App-Funktionen), Belege außerhalb des
    Fensters unverändert, Monate der Lieferanten mit geänderten Stammdaten unverändert, und
    die Nachplanung auf dem Ergebnis findet nichts mehr zu tun."""
    ablage.mkdir(parents=True, exist_ok=True)
    monate = getattr(plan, "fremde_monate", [])
    # Verschiebungen ins Fenster: die Zeilen selbst fehlen in der Prüfsumme außerhalb, ihr
    # Herkunftsmonat wird vorher und nachher gemessen und ausgewiesen. Dass sich dort sonst
    # nichts ändert, sichert die Prüfsumme über alle übrigen Zeilen.
    verschoben = getattr(plan, "verschoben", {})
    herkunft = sorted(set(verschoben.values()))
    ohne = frozenset(verschoben)
    with tempfile.TemporaryDirectory(dir=ablage) as tmp:
        kopie = Path(tmp) / "probelauf.db"
        _kopieren(quelle, kopie)
        vorher = messen(kopie, fenster)
        monate_vorher = {m: _kennzahlen_kurz(messen(kopie, _monatsfenster(m))) for m in monate}
        herkunft_vorher = {m: _kennzahlen_kurz(messen(kopie, _monatsfenster(m))) for m in herkunft}
        außen_vorher = _prüfsumme_außerhalb(kopie, fenster, ohne)
        _anwenden(kopie, plan.schritte)
        nachher = messen(kopie, fenster)
        monate_nachher = {m: _kennzahlen_kurz(messen(kopie, _monatsfenster(m))) for m in monate}
        herkunft_nachher = {m: _kennzahlen_kurz(messen(kopie, _monatsfenster(m)))
                            for m in herkunft}
        außen_nachher = _prüfsumme_außerhalb(kopie, fenster, ohne)
        con = sqlite3.connect(kopie)
        con.row_factory = sqlite3.Row
        try:
            nachplan, _ = plane(con, matrix)
            nachplanung = len(nachplan.korrekturen)
        except SystemExit:
            nachplanung = None
        finally:
            con.close()
    nachher["außerhalb_unverändert"] = außen_vorher == außen_nachher
    nachher["geprüfte_monate"] = list(monate)
    nachher["veränderte_monate"] = [m for m in monate if monate_vorher[m] != monate_nachher[m]]
    nachher["herkunft"] = {m: (herkunft_vorher[m], herkunft_nachher[m]) for m in herkunft}
    nachher["nachplanung"] = nachplanung
    return vorher, nachher


def _befund_text(befund) -> str:
    kopf = f"offen {befund.offen}, nicht bestimmt {befund.nicht_bestimmt}"
    return kopf + "".join(f"\n      - {z}" for z in befund.zeilen)


def _vergleich(vorher: dict, nachher: dict, soll: dict, review_soll: set) -> bool:
    ok66 = abs(nachher["kz66"] - soll["kz66"]) <= _TOLERANZ
    ok67 = abs(nachher["kz67"] - soll["kz67"]) <= _TOLERANZ
    ok_review = nachher["review"] == review_soll
    ok_aufteilung = all(abs(nachher["aufteilung"][k] - soll["aufteilung"][k]) <= _TOLERANZ
                        for k in soll["aufteilung"])
    ok_außen = nachher["außerhalb_unverändert"]
    ok_monate = not nachher["veränderte_monate"]
    ok_nachplanung = nachher["nachplanung"] == 0
    kennzahlen = soll.get("kennzahlen") or {}
    ok_kennzahlen = all(abs(nachher["bemessung"].get(k, 0.0) - w) <= _TOLERANZ
                        for k, w in kennzahlen.items())
    print("\nKennzahlen (fetch_vorsteuer_kz66 auf der Kopie)")
    for kz, ok in (("kz66", ok66), ("kz67", ok67)):
        print(f"  {kz.upper()}: vorher {vorher[kz]:10.2f} | nachher {nachher[kz]:10.2f} | "
              f"Soll {soll[kz]:10.2f} {'ok' if ok else '⛔ ABWEICHUNG'}")
    ist, sa = nachher["aufteilung"], soll["aufteilung"]
    print("  § 13b nachher (fetch_ustva_kennzahlen): " + ", ".join(
        f"Kz {k} {ist[k]:.2f}/{sa[k]:.2f}" for k in ("46", "47", "84", "85"))
        + (" ok" if ok_aufteilung else " ⛔ ABWEICHUNG"))
    if kennzahlen:
        print("  Bemessung nachher (fetch_ustva_kennzahlen): " + ", ".join(
            f"Kz {k} {nachher['bemessung'].get(k, 0.0):.2f}/{w:.2f}"
            for k, w in sorted(kennzahlen.items()))
            + (" ok" if ok_kennzahlen else " ⛔ ABWEICHUNG"))
    for m, (v, n) in sorted(nachher.get("herkunft", {}).items()):
        print(f"  Herkunftsmonat {m} (Verschiebung ins Fenster): KZ 66 {v[0]:.2f} -> {n[0]:.2f}, "
              f"KZ 67 {v[1]:.2f} -> {n[1]:.2f}, Sperre {v[3]}/{v[4]} -> {n[3]}/{n[4]}")
    print(f"  Sperrbefund vorher : {_befund_text(vorher['befund'])}")
    print(f"  Sperrbefund nachher: {_befund_text(nachher['befund'])}")
    print(f"  needs_review=1 nachher: {len(nachher['review'])} Zeilen, laut Matrix "
          f"{len(review_soll)} {'ok' if ok_review else '⛔ ABWEICHUNG'}")
    for bid in sorted(nachher["review"] ^ review_soll):
        print(f"    abweichend: {bid[-8:]}")
    print(f"  Belege außerhalb des Fensters: "
          f"{'unverändert ok' if ok_außen else '⛔ ABWEICHUNG: verändert'}")
    print(f"  Monate mit Belegen geänderter Lieferanten: "
          f"{', '.join(nachher['geprüfte_monate']) or 'keine'} "
          + ("unverändert ok" if ok_monate
             else "⛔ ABWEICHUNG in " + ", ".join(nachher["veränderte_monate"])))
    print(f"  Nachplanung auf der Kopie: "
          f"{'Abbruch' if nachher['nachplanung'] is None else nachher['nachplanung']} Änderungen "
          + ("ok" if ok_nachplanung else "⛔ ABWEICHUNG"))
    return (ok66 and ok67 and ok_review and ok_aufteilung and ok_außen and ok_monate
            and ok_nachplanung and ok_kennzahlen)

# --------------------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--env", required=True, choices=["live", "demo", "dev"])
    ap.add_argument("--matrix", required=True, help="lokale Korrekturmatrix (nicht im Repo)")
    ap.add_argument("--belegfakten", default=None,
                    help="Belegfakten-JSON des Prüfstands (Pflicht bei umfang voll, bei teil "
                         "nicht zulässig)")
    ap.add_argument("--write", action="store_true", help="SCHREIBT. OHNE Flag: nur Vorschau.")
    ap.add_argument("--db", default=None, help="DB-Pfad-Override (Tests, Kopien)")
    args = ap.parse_args()

    matrix = json.loads(Path(args.matrix).read_text(encoding="utf-8"))
    if matrix.get("schema") != SCHEMA:
        raise Abbruch(f"Matrix: Schema {matrix.get('schema')!r}, erwartet {SCHEMA!r}")
    umfang = matrix.get("umfang", "voll")
    if umfang not in ("voll", "teil"):
        raise Abbruch(f"Matrix: umfang {umfang!r}, erwartet voll oder teil")
    if umfang == "voll" and not args.belegfakten:
        raise Abbruch("umfang voll prüft gegen die Faktenliste: --belegfakten fehlt")
    if umfang == "teil" and args.belegfakten:
        raise Abbruch("umfang teil prüft ohne Faktenliste: --belegfakten weglassen")
    fakten = (json.loads(Path(args.belegfakten).read_text(encoding="utf-8"))
              if args.belegfakten else None)
    soll = prüfe_herleitung(matrix, fakten)
    fenster = (matrix["fenster"]["start"], matrix["fenster"]["ende_exklusiv"])
    zeitraum = matrix.get("zeitraum") or fenster[0][:7]

    settings = Settings(app_env=args.env)
    db = Path(args.db) if args.db else settings.db_path
    if not db.exists():
        print(f"FEHLER: DB nicht gefunden: {db}", file=sys.stderr)
        return 2
    # Backup, Audit und Probelauf immer neben der DB, die geändert wird, nie im Repo-Ordner.
    ablage = db.parent
    con = sqlite3.connect(db.resolve().as_uri() + ("?mode=rw" if args.write else "?mode=ro"), uri=True)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")

    plan, review_soll = plane(con, matrix)
    print(f"Belegabgleich {zeitraum} | umfang {umfang} | DB: {db}")
    print(f"Geplante Änderungen: {len(plan.korrekturen)}\n")
    print(f"{'Suffix':8s} | {'Lieferant':34s} | {'ust vorher':>10s} -> {'nachher':>9s} | Aktion")
    for z in plan.bericht:
        nach = "storniert" if z["ust_nachher"] is None else f"{z['ust_nachher']:9.2f}"
        print(f"{z['suffix']:8s} | {z['lieferant'][:34]:34s} | {z['ust_vorher']:10.2f} -> "
              f"{nach:>9s} | {z['aktion']}")

    if not args.write:
        vorher, nachher = _probelauf(db, ablage, plan, fenster, matrix)
        con.close()
        ok = _vergleich(vorher, nachher, soll, review_soll)
        print("\nDry-Run: 0 Änderungen, Zielzustand bereits erreicht." if not plan.korrekturen
              else "\nDry-Run (kein --write): nichts geschrieben.")
        return 0 if ok else 1
    if not plan.korrekturen:
        # Auch ohne Änderung wird gemessen: ein Erfolg ohne Sollwertvergleich wäre eine
        # unbelegte Freigabe.
        vorher, nachher = _probelauf(db, ablage, plan, fenster, matrix)
        con.close()
        if not _vergleich(vorher, nachher, soll, review_soll):
            print("\nNichts zu ändern, aber Sollwert oder Prüfvorbehalt verfehlt.",
                  file=sys.stderr)
            return 1
        print("\nNichts zu ändern.")
        return 0

    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    ablage.mkdir(parents=True, exist_ok=True)
    backup = ablage / f"fynestra_v2_pre-belegabgleich-{zeitraum}_{ts}.db"
    # Schreib-Lock zuerst, Backup darunter über eine separate Lese-Verbindung: zwischen
    # Backup und Änderung liegt so kein fremder Commit (Muster import_datev_beleg_nachlauf).
    con.execute("BEGIN IMMEDIATE")
    try:
        _kopieren(db, backup)
        print(f"\n  Backup (WAL-sicher): {backup}")
        frisch, review_soll = plane(con, matrix)   # Re-Check innerhalb der Transaktion
        vorher, nachher = _probelauf(backup, ablage, frisch, fenster, matrix)
        if not _vergleich(vorher, nachher, soll, review_soll):
            raise RuntimeError("Sollwert oder Prüfvorbehalt verfehlt, nichts geschrieben")
        audit = ablage / f"audit_belegabgleich-{zeitraum}_{ts}.csv"
        _audit_schreiben(frisch.korrekturen, audit)
        print(f"  Audit: {audit}")
        for sql, params in frisch.schritte:
            con.execute(sql, params)
        if _review_ids(con, fenster) != review_soll:
            raise RuntimeError("needs_review in der DB weicht vom Probelauf ab")
        con.commit()
    except BaseException as e:  # noqa: BLE001 - auch SystemExit muss zurückrollen
        con.rollback()
        con.close()
        print(f"\n  ABBRUCH: {e}\n  Backup: {backup} (Transaktion zurückgerollt).",
              file=sys.stderr)
        raise

    plan2, _ = plane(con, matrix)
    con.close()
    print(f"\n  Geschrieben: {len(frisch.schritte)} Schritte.")
    print(f"  Offene Änderungen nach dem Lauf: {len(plan2.korrekturen)}")
    print(f"  Rücknahme: Backup {backup.name} zurückspielen.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
