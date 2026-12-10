"""Konverter Belegfakten -> datev-beleg-nachlauf-v1 mit lokaler Zuordnung.

Nur synthetische Werte: die echte Zuordnung liegt lokal unter data/imports/ und gehört
nicht ins Repo.
"""
import importlib.util
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
KONVERTER = SCRIPTS / "belegfakten_zu_nachlauf_monat.py"


def lade_modul(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


def _fakten() -> dict:
    return {"records": [
        {"beleg_id": "AAAA0001-TEST", "aussteller": "Beispiel Versand GmbH", "rechnungsnummer": "R-100",
         "rechnungsdatum": "2030-05-03", "bruttobetrag": "11.90", "waehrung": "EUR",
         "ausgewiesene_steuer": "1.90", "steuerwaehrung": "EUR", "behandlung": "DE-Rechnung"},
        {"beleg_id": "AAAA0002-TEST", "aussteller": "Example Cloud Inc.", "rechnungsnummer": "US-7",
         "rechnungsdatum": "2030-05-10", "bruttobetrag": "100.00", "waehrung": "USD",
         "ausgewiesene_steuer": None, "steuerwaehrung": None,
         "behandlung": "Reverse Charge (Drittland)"},
        {"beleg_id": "AAAA0003-TEST", "aussteller": "Eigene Firma", "rechnungsnummer": "A-1",
         "rechnungsdatum": "2030-05-11", "bruttobetrag": "119.00", "waehrung": "EUR",
         "ausgewiesene_steuer": "19.00", "steuerwaehrung": "EUR", "behandlung": "Ausgangsrechnung"},
        {"beleg_id": "AAAA0004-TEST", "aussteller": "Bestand GmbH", "rechnungsnummer": "B-1",
         "rechnungsdatum": "2030-05-12", "bruttobetrag": "5.95", "waehrung": "EUR",
         "ausgewiesene_steuer": "0.95", "steuerwaehrung": "EUR", "behandlung": "DE-Rechnung"},
        {"beleg_id": None, "aussteller": "Beispiel Studio", "rechnungsnummer": "RE-9",
         "rechnungsdatum": "2030-05-20", "bruttobetrag": "238.00", "waehrung": "EUR",
         "ausgewiesene_steuer": "38.00", "steuerwaehrung": "EUR", "behandlung": "DE-Rechnung"},
    ]}


def _zuordnung() -> dict:
    return {
        "schema": "belegfakten-zuordnung-v1",
        "fenster": {"start": "2030-05-01", "ende": "2030-05-31"},
        "kurse": {"USD": 1.25},
        "erwartet": {"import": 3, "ausgeschlossen": 1, "vorhanden": 1},
        "belege": {
            "AAAA0001-TEST": {"aktion": "import", "vendor_hint": "Beispiel Versand GmbH",
                              "satz": 0.19, "vorsteuer": 1.90, "grund": "DE-Rechnung."},
            "AAAA0002-TEST": {"aktion": "import", "vendor_hint": "Example Cloud Inc.", "satz": 0.0,
                              "vorsteuer": 0.0, "brutto_eur": 80.00,
                              "grund": "§ 13b Drittland, 100,00 USD zu 1,25."},
            "AAAA0003-TEST": {"aktion": "ausschließen", "grund": "Ausgangsrechnung."},
            "AAAA0004-TEST": {"aktion": "vorhanden", "grund": "GUID-Treffer im Bestand."},
            "nr:RE-9": {"aktion": "import", "vendor_hint": "Beispiel Studio", "satz": 0.19,
                        "vorsteuer": 38.00, "grund": "DE-Rechnung ohne Beleg-GUID."},
        },
    }


def _lauf(tmp_path: Path, fakten: dict, zuordnung: dict, *zusatz: str):
    f, z, aus = tmp_path / "fakten.json", tmp_path / "zuordnung.json", tmp_path / "nachlauf.json"
    f.write_text(json.dumps(fakten, ensure_ascii=False), encoding="utf-8")
    z.write_text(json.dumps(zuordnung, ensure_ascii=False), encoding="utf-8")
    lauf = subprocess.run([sys.executable, str(KONVERTER), "--belegfakten", str(f),
                           "--zuordnung", str(z), "--output", str(aus), *zusatz],
                          capture_output=True, text=True)
    return lauf, aus


def test_konverter_rechnet_fremdwährung_zum_bmf_kurs_und_liefert_das_importformat(tmp_path):
    """USD wird mit dem Kurs der Zuordnung in EUR geführt, ein Beleg ohne GUID läuft über die Nummer."""
    lauf, aus = _lauf(tmp_path, _fakten(), _zuordnung())
    assert lauf.returncode == 0, lauf.stderr
    doc = json.loads(aus.read_text(encoding="utf-8"))
    nach_nr = {b["nr"]: b for b in doc["belege"]}
    assert set(nach_nr) == {"R-100", "US-7", "RE-9"}
    assert nach_nr["US-7"]["brutto"] == 80.00 and nach_nr["US-7"]["vorsteuer"] == 0.0
    assert nach_nr["RE-9"]["beleg_guid"] == "" and nach_nr["R-100"]["beleg_guid"] == "AAAA0001-TEST"
    importer = lade_modul("import_datev_beleg_nachlauf")
    assert len(importer._validate(doc)) == 3


def test_konverter_bricht_ab_wenn_ein_beleg_keine_zuordnung_hat(tmp_path):
    """Kein stilles 'vorhanden': ein Beleg ohne Eintrag stoppt den Lauf, es entsteht keine Datei."""
    z = _zuordnung()
    del z["belege"]["AAAA0003-TEST"]
    lauf, aus = _lauf(tmp_path, _fakten(), z)
    assert lauf.returncode == 1
    assert "Belege ohne Zuordnung: AAAA0003-TEST" in lauf.stderr
    assert not aus.exists()


def test_konverter_bricht_bei_falschem_eur_gegenwert_ab(tmp_path):
    """Der EUR-Betrag eines Fremdwährungsbelegs muss zum Kurs passen, sonst Abbruch."""
    z = _zuordnung()
    z["belege"]["AAAA0002-TEST"]["brutto_eur"] = 79.99
    lauf, aus = _lauf(tmp_path, _fakten(), z)
    assert lauf.returncode == 1
    assert "passt nicht zu 100.00 USD" in lauf.stderr
    assert not aus.exists()


def test_konverter_verlangt_eine_begründung_für_abweichende_vorsteuer(tmp_path):
    """Weicht die Vorsteuer von der ausgewiesenen EUR-Steuer ab, braucht es einen Grund."""
    z = _zuordnung()
    z["belege"]["AAAA0001-TEST"].update({"satz": 0.0, "vorsteuer": 0.0})
    lauf, _ = _lauf(tmp_path, _fakten(), z)
    assert lauf.returncode == 1
    assert "vorsteuer_abweichung fehlt" in lauf.stderr

    z["belege"]["AAAA0001-TEST"]["vorsteuer_abweichung"] = "fremder Rechnungsempfänger"
    lauf, _ = _lauf(tmp_path, _fakten(), z)
    assert lauf.returncode == 0, lauf.stderr


def test_konverter_bricht_bei_abweichender_anzahl_ab(tmp_path):
    """Die erwartete Anzahl je Aktion ist ein Gegencheck gegen verrutschte Einträge."""
    z = _zuordnung()
    z["erwartet"]["import"] = 2
    lauf, aus = _lauf(tmp_path, _fakten(), z)
    assert lauf.returncode == 1
    assert "weicht von erwartet" in lauf.stderr
    assert not aus.exists()


def test_guid_abgleich_findet_widersprüche_in_beide_richtungen(tmp_path):
    """'import' darf nicht schon in der DB liegen, 'vorhanden' muss dort liegen."""
    db = tmp_path / "bestand.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE belegtransaktion (id TEXT PRIMARY KEY, type TEXT, date TEXT, "
                "brutto REAL, external_id TEXT, is_cancelled INTEGER DEFAULT 0)")
    con.execute("INSERT INTO belegtransaktion VALUES ('tx_1', 'expense', '2030-05-03', 11.9, "
                "'AAAA0001-TEST', 0)")
    con.commit()
    con.close()
    lauf, aus = _lauf(tmp_path, _fakten(), _zuordnung(), "--db", str(db))
    assert lauf.returncode == 1
    assert "AAAA0001-TEST soll importiert werden, liegt aber schon in der DB" in lauf.stderr
    assert "AAAA0004-TEST ist als vorhanden geführt, liegt aber nicht in der DB" in lauf.stderr
    assert not aus.exists()


@pytest.fixture(autouse=True)
def _isolierte_betreiberregeln(tmp_path, monkeypatch):
    pfad = tmp_path / "betreiberregeln.json"
    monkeypatch.setenv("FYNESTRA_RULES_FILE", str(pfad))
