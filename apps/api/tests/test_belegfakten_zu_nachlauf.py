"""Konverter mit ausschließlich erfundenen Belegdaten und lokalen Betreiberregeln."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
BELEG_GUID = "BELEG-TEST-001"


def lade_modul(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    modul = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modul)
    return modul


@pytest.fixture
def regeln(tmp_path, monkeypatch):
    einträge = [
        {"beleg_guid": BELEG_GUID, "import": True, "vendor_hint": "Beispiel GmbH",
         "satz": 0.19, "vorsteuer": 7.60, "privat": False, "grund": "Testrechnung."},
        {"beleg_guid": "BELEG-TEST-002", "import": False, "grund": "Testausschluss."},
    ]
    pfad = tmp_path / "regeln.json"
    pfad.write_text(json.dumps({"belegnachlauf_zuordnungen": einträge}), encoding="utf-8")
    monkeypatch.setenv("FYNESTRA_RULES_FILE", str(pfad))
    return einträge


def test_zuordnung_enthaelt_konfigurierte_importe_und_ausschluesse(regeln):
    z = lade_modul("belegfakten_zu_nachlauf").lade_zuordnung()
    assert len(z) == 2
    importe = [v for v in z.values() if v["import"]]
    assert len(importe) == 1
    assert round(sum(v["vorsteuer"] for v in importe), 2) == 7.60
    assert all(v["privat"] is False for v in importe)


def test_konverter_schreibt_gueltiges_nachlauf_dokument(tmp_path, regeln):
    eingabe = tmp_path / "belegfakten.json"
    ausgabe = tmp_path / "nachlauf.json"
    eingabe.write_text(json.dumps({"records": [
        {"beleg_id": BELEG_GUID, "aussteller": "Beispiel GmbH", "rechnungsnummer": "TEST-001",
         "rechnungsdatum": "2030-05-13", "bruttobetrag": "47.60"},
        {"beleg_id": "BELEG-TEST-002", "aussteller": "Beispiel Ausschluss GmbH"},
        {"beleg_id": "BELEG-TEST-003", "aussteller": "Beispiel Bestand GmbH"},
    ]}, ensure_ascii=False), encoding="utf-8")
    lauf = subprocess.run([sys.executable, str(SCRIPTS / "belegfakten_zu_nachlauf.py"),
                           "--input", str(eingabe), "--output", str(ausgabe),
                           "--start", "2030-05-01", "--ende", "2030-05-31"],
                          capture_output=True, text=True)
    assert lauf.returncode == 0, lauf.stderr
    doc = json.loads(ausgabe.read_text(encoding="utf-8"))
    assert doc["schema"] == "datev-beleg-nachlauf-v1"
    assert doc["fenster"] == {"start": "2030-05-01", "ende": "2030-05-31"}
    assert len(doc["belege"]) == 1
    b = doc["belege"][0]
    assert (b["vorsteuer"], b["satz"], b["brutto"]) == (7.60, 0.19, 47.60)
    assert b["beleg_guid"] == BELEG_GUID and b["nr"] == "TEST-001"
    assert "ausgeschlossen: 1" in lauf.stdout and "vorhanden:    1" in lauf.stdout
    importer = lade_modul("import_datev_beleg_nachlauf")
    assert len(importer._validate(doc)) == 1


def test_ohne_regeln_keine_zuordnung_oder_privatmuster(tmp_path, monkeypatch):
    monkeypatch.setenv("FYNESTRA_RULES_FILE", str(tmp_path / "fehlt.json"))
    assert lade_modul("belegfakten_zu_nachlauf").lade_zuordnung() == {}
    importer = lade_modul("import_datev_beleg_nachlauf")
    assert not importer._privater_lieferant("Beispiel Tankstelle")


def test_privatmuster_kommen_aus_betreiberregeln(tmp_path, monkeypatch):
    pfad = tmp_path / "regeln.json"
    pfad.write_text(json.dumps({"belegnachlauf_private_lieferanten": ["Beispiel Privat", ""]}),
                    encoding="utf-8")
    monkeypatch.setenv("FYNESTRA_RULES_FILE", str(pfad))
    importer = lade_modul("import_datev_beleg_nachlauf")
    assert importer._privater_lieferant("BEISPIEL PRIVAT GmbH")
    assert not importer._privater_lieferant("Beispiel Handel GmbH")


def test_privatmuster_mit_wortgrenze_und_ungueltigem_ausdruck(tmp_path, monkeypatch):
    pfad = tmp_path / "regeln.json"
    pfad.write_text(json.dumps({"belegnachlauf_private_lieferanten": [r"\bmuster\b"]}), encoding="utf-8")
    monkeypatch.setenv("FYNESTRA_RULES_FILE", str(pfad))
    importer = lade_modul("import_datev_beleg_nachlauf")
    assert importer._privater_lieferant("Muster Laden")
    assert not importer._privater_lieferant("Mustermann Handel")
    pfad.write_text(json.dumps({"belegnachlauf_private_lieferanten": ["(kaputt"]}), encoding="utf-8")
    with pytest.raises(SystemExit):
        importer._privater_lieferant("Beispiel")
