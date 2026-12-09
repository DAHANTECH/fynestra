"""Erzeugt ausschließlich synthetische, deterministische Matcher-Fixtures.

Aufruf aus apps/api: .venv/bin/python tests/steuerpaket/fixtures/erzeuge_fixtures.py
Die Spalten und UTF-8-BOM entsprechen den Bank- und DATEV-Exportformaten.
Die Golden-Datei entsteht mit dem produktiven Matcher und leeren Betreiberregeln.
"""
import csv
import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

FIXTURES = Path(__file__).resolve().parent
sys.path.insert(0, str(FIXTURES.parents[2]))
from app.services.steuerpaket_native.beleg_matcher import build_matcher_rows

BANK_SPALTEN = ['Buchungstag', 'Wert', 'Umsatzart', 'Begünstigter / Auftraggeber', 'Verwendungszweck', 'IBAN / Kontonummer', 'BIC', 'Kundenreferenz', 'Mandatsreferenz', 'Gläubiger ID', 'Fremde Gebühren', 'Betrag', 'Abweichender Empfänger', 'Anzahl der Aufträge', 'Anzahl der Schecks', 'Soll', 'Haben', 'Währung']
DATEV_SPALTEN = ['Belegart', 'Geschäftspartner-Name', 'Geschäftspartner-Konto', 'Rechnungsbetrag', 'WKZ', 'Rechnungs-Nr.', 'Interne Re.-Nr.', 'Rechnungsdatum', 'BU', 'Konto', 'Konto-Bezeichnung', 'Ware/Leistung', 'Zahlungszuordnung', 'Kontoumsatzzuordnung', 'Gebucht', 'Festgeschrieben', 'Kopie', 'Eingangsdatum', 'Bezahlt', 'BezahltAm', 'Geschäftspartner-Ort', 'Skonto-Betrag 1', 'Fällig mit Skonto 1', 'Skonto 1 in %', 'Skonto-Betrag 2', 'Fällig mit Skonto 2', 'Skonto 2 in %', 'Fällig ohne Skonto', 'Steuer in %', 'USt-IdNr.', 'Kunden-Nr.', 'KOST 1', 'KOST 2', 'KOST-Menge', 'Kurs', 'Nachricht', 'Freier Text', 'IBAN', 'BIC', 'Bankkonto-Nr.', 'BLZ', 'Notiz', 'Land', 'Personalnummer', 'Nachname', 'Vorname', 'Belegkategorie', 'Bezeichnung', 'Abrechnungsmonat', 'Gültig bis', 'Prüfungsrelevant', 'Ablageort', 'Belegtyp', 'Herkunft', 'Leistungsdatum', 'Buchungstext', 'Beleg-ID', 'Zahlungsbedingung', 'Geheftet', 'Gegenkonto', 'keine Überweisung/Lastschrift erstellen', 'Aufgeteilt', 'Bereitgestellt', 'Freigegeben', 'FreigegebenAm', 'Erweiterte Belegdaten fehlen', 'Periode fehlt', 'Rechnungsdaten beim Import fehlen', '']

# Partner, Zahlungsdatum, Zahlung, Rechnungsbetrag, Rechnungsdatum, gebucht.
# Identische Partner bei der Dublette prüfen den einmaligen Verbrauch des Belegs.
FÄLLE = [
    ("Beispiel GmbH", "03.06.2026", "-119,00", "119,00", "03.06.2026", "ja"),
    ("Musterhandel", "08.06.2026", "-238,00", "238,00", "05.06.2026", "ja"),
    ("Wolkenbedarf", "09.06.2026", "-57,00", "56,00", "09.06.2026", "ja"),
    ("Sternbedarf", "10.06.2026", "-321,00", "", "", ""),
    ("Kontoabrechnung", "11.06.2026", "-6,50", "", "", ""),
    ("Doppelbedarf", "12.06.2026", "-83,30", "83,30", "12.06.2026", "ja"),
    ("Doppelbedarf", "12.06.2026", "-83,30", "", "", ""),
    ("Zeitbedarf", "13.06.2026", "-142,80", "142,80", "01.01.2026", "ja"),
    ("Ungebuchter Musterbedarf", "14.06.2026", "-47,60", "47,60", "14.06.2026", "nein"),
    ("Stripe", "15.06.2026", "450,00", "", "", ""),
    ("Rückerstattung Musterbedarf", "16.06.2026", "23,80", "", "", ""),
    ("Beispiel Storno", "17.06.2026", "-35,70", "", "", ""),
    ("Google", "18.06.2026", "-18,50", "", "", ""),
    ("Postfachbedarf", "19.06.2026", "-123,00", "", "", ""),
    ("Postfachbedarf", "20.06.2026", "-246,00", "", "", ""),
]


def erzeuge():
    konto = FIXTURES / "fyrst_konto_2026-06.csv"
    export = FIXTURES / "datev_export_2026-06.csv"
    with konto.open("w", encoding="utf-8-sig", newline="") as bank, export.open(
        "w", encoding="utf-8-sig", newline=""
    ) as datev:
        bank.write("Umsätze\nKonto;Filial-/Kontonummer;IBAN;Währung\n"
                   "Musterkonto;000 0000000 00;DE89370400440532013000;EUR\n\n"
                   "1.6.2026 - 30.6.2026\nLetzter Kontostand;;;;1.000,00;EUR\n"
                   "Vorgemerkte und noch nicht gebuchte Umsätze sind nicht Bestandteil dieser Übersicht.\n")
        bw = csv.DictWriter(bank, BANK_SPALTEN, delimiter=";", lineterminator="\n")
        dw = csv.DictWriter(datev, DATEV_SPALTEN, delimiter=";")
        bw.writeheader()
        dw.writeheader()
        for i, (partner, datum, zahlung, betrag, rechnungsdatum, gebucht) in enumerate(FÄLLE, 1):
            bw.writerow({"Buchungstag": datum, "Wert": datum, "Umsatzart": "Überweisung",
                         "Begünstigter / Auftraggeber": partner,
                         "Verwendungszweck": "Storno" if i == 12 else f"Musterrechnung R-{i:05d}",
                         "IBAN / Kontonummer": "DE89370400440532013000",
                         "Betrag": zahlung, "Währung": "EUR"})
            if betrag:
                dw.writerow({"Geschäftspartner-Name": partner, "Rechnungsbetrag": betrag,
                             "Rechnungs-Nr.": f"R-{i:05d}", "Rechnungsdatum": rechnungsdatum,
                             "Gebucht": gebucht, "Belegtyp": "Rechnungseingang", "WKZ": "EUR",
                             "Herkunft": f"Musterbeleg-{i:02d}.pdf", "Beleg-ID": f"muster-{i:02d}"})
        # Zwei unbezifferte Belege decken zwei Zahlungen desselben Monats ab.
        for i in (1, 2):
            dw.writerow({"Geschäftspartner-Name": "Postfachbedarf", "Ablageort": "Posteingang",
                         "Herkunft": f"20260601_Postfachbedarf_{i}.pdf", "Beleg-ID": f"post-{i}"})
    # Weder lokale Konfiguration noch private Betreiberregeln beeinflussen das Golden.
    with patch.dict(os.environ, {"FYNESTRA_RULES_FILE": ""}):
        rows = build_matcher_rows("2026-06", konto, export)
    golden = {"zeitraum": "2026-06", "konto": konto.name, "export": export.name, "zeilen": rows}
    (FIXTURES / "golden_matcher_2026-06.json").write_text(
        json.dumps(golden, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    erzeuge()
