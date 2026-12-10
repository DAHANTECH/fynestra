#!/usr/bin/env python3
"""Belegfakten anhand lokaler Betreiberregeln in datev-beleg-nachlauf-v1 überführen.

Die optionale Regel belegnachlauf_zuordnungen enthält die Zuordnung je Beleg-GUID.
Nicht aufgeführte Belege bleiben unverändert. Der Zeitraum wird explizit übergeben.
"""

import argparse
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1]
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.core.operator_rules import rule_list


def lade_zuordnung() -> dict:
    """Belegbezogene Betreiberregeln lesen; ohne Regeln keine Importe."""
    zuordnung = {}
    for eintrag in rule_list("belegnachlauf_zuordnungen"):
        if not isinstance(eintrag, dict) or not isinstance(eintrag.get("beleg_guid"), str):
            raise SystemExit("FEHLER: Zuordnung braucht eine beleg_guid")
        guid = eintrag["beleg_guid"].strip()
        if not guid or guid in zuordnung:
            raise SystemExit("FEHLER: leere oder doppelte beleg_guid in der Zuordnung")
        zuordnung[guid] = eintrag
    return zuordnung


def main():
    parser = argparse.ArgumentParser(
        description="Belegfakten in datev-beleg-nachlauf-v1 überführen"
    )
    parser.add_argument("--input", required=True, help="Pfad zur Belegfakten-JSON")
    parser.add_argument("--output", required=True, help="Pfad der Ausgabedatei")
    parser.add_argument("--start", required=True, type=date.fromisoformat, help="Fensterbeginn (ISO-Datum)")
    parser.add_argument("--ende", required=True, type=date.fromisoformat, help="Fensterende inklusive (ISO-Datum)")
    args = parser.parse_args()
    if args.start > args.ende:
        parser.error("Fensterbeginn liegt nach dem Ende")
    zuordnung = lade_zuordnung()

    with open(args.input, "r", encoding="utf-8") as f:
        doc = json.load(f)

    records = doc["records"]

    vorhanden = 0
    ausgeschlossen = 0
    import_anzahl = 0
    belege = []

    for record in records:
        guid = record["beleg_id"]
        aussteller = record["aussteller"]
        nr = record.get("rechnungsnummer") or ""

        if guid not in zuordnung:
            vorhanden += 1
            print(f"  vorhanden   {aussteller[:30]:30} {nr}")
        elif not zuordnung[guid]["import"]:
            ausgeschlossen += 1
            print(f"  AUSGESCHL.  {aussteller[:30]:30} {nr}: {zuordnung[guid]['grund']}")
        else:
            z = zuordnung[guid]
            if not args.start.isoformat() <= record["rechnungsdatum"] <= args.ende.isoformat():
                raise SystemExit("FEHLER: Rechnungsdatum außerhalb des Fensters")
            betrag = float(record["bruttobetrag"])
            belege.append({
                "datum": record["rechnungsdatum"],
                "vendor_hint": z["vendor_hint"],
                "brutto": round(abs(betrag), 2),
                "vorzeichen": 1 if betrag >= 0 else -1,
                "satz": z["satz"],
                "vorsteuer": z["vorsteuer"],
                "privat": z["privat"],
                "nr": nr,
                "grund": z["grund"],
                "beleg_guid": guid,
            })
            import_anzahl += 1
            print(f"  import      {aussteller[:30]:30} {nr} brutto={round(abs(betrag), 2)} vorsteuer={z['vorsteuer']}")

    belege.sort(key=lambda b: (b["datum"], b["nr"]))

    input_filename = os.path.basename(args.input)
    ausgabe = {
        "schema": "datev-beleg-nachlauf-v1",
        "fenster": {"start": args.start.isoformat(), "ende": args.ende.isoformat()},
        "quelle": input_filename,
        "erzeugt_am": datetime.now().isoformat(timespec="seconds"),
        "belege": belege,
    }

    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(ausgabe, f, ensure_ascii=False, indent=2)

    vorsteuer_summe = round(sum(b["vorsteuer"] for b in belege), 2)
    print(f"\nZusammenfassung:")
    print(f"  vorhanden:    {vorhanden}")
    print(f"  ausgeschlossen: {ausgeschlossen}")
    print(f"  import:       {import_anzahl}")
    print(f"  vorsteuer:    {vorsteuer_summe}")

    return 0


if __name__ == "__main__":
    main()
