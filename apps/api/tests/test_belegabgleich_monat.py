"""Belegabgleich eines Monats mit lokaler Korrekturmatrix (nur synthetische Werte).

Die Sollwerte dieses Bestands: KZ 66 = 1,90 + 9,50 + 38,00 = 49,40 EUR (die private
Zeile und die stillgelegte Zeile zählen nicht), KZ 67 = 80,00 x 0,19 = 15,20 EUR
(100,00 USD zu 1,25 als § 13b-EU-Leistung). Gemessen wird mit den App-Funktionen
fetch_vorsteuer_kz66 und prüfe_offene_punkte.
"""
import copy
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1]
SKRIPT = API_DIR / "scripts" / "belegabgleich_monat.py"

_SCHEMA = """
CREATE TABLE vendor (id TEXT PRIMARY KEY, name TEXT, biz_share REAL, land TEXT, category_id TEXT,
                     is_manual INTEGER DEFAULT 0, external_source TEXT, external_id TEXT);
CREATE TABLE category_account_map (id TEXT PRIMARY KEY, category_id TEXT, account_id TEXT,
                                   ustva_kz TEXT, is_default INTEGER);
CREATE TABLE tax_rate (id TEXT PRIMARY KEY, rate REAL, treatment TEXT, ustva_kz_vorsteuer TEXT,
                       ustva_kz_base TEXT, ustva_kz_tax TEXT, country TEXT, valid_from TEXT);
CREATE TABLE customer (id TEXT PRIMARY KEY, name TEXT, land TEXT, ust_idnr TEXT);
-- Für die Liste der Einnahmen-Klärung, an der die Sperre misst, ob ein Knopf dorthin passt.
CREATE TABLE vat_entry (id TEXT PRIMARY KEY, belegtransaktion_id TEXT, role TEXT);
CREATE TABLE belegtransaktion (
    id TEXT PRIMARY KEY, type TEXT, vendor_id TEXT REFERENCES vendor(id), customer_id TEXT,
    date TEXT, invoice_number TEXT, brutto REAL, netto REAL, ust_amount REAL, ust_rate REAL,
    currency TEXT DEFAULT 'EUR', tax_rate_id TEXT, source TEXT, external_id TEXT,
    needs_review INTEGER DEFAULT 0, notes TEXT, is_cancelled INTEGER DEFAULT 0,
    billing_land TEXT, shipment_origin TEXT, shipment_origin_state TEXT, month INTEGER,
    year INTEGER, beleg_classification TEXT, payment_status TEXT);
INSERT INTO tax_rate (id, rate, treatment, ustva_kz_vorsteuer, ustva_kz_base, ustva_kz_tax, country) VALUES
    ('tr-de-13b-sonst', 0.19, 'reverse_charge_13b', '67', '84', '85', NULL),
    ('tr-de-13b-eu', 0.19, 'reverse_charge_13b', '67', '46', '47', NULL),
    ('tr-de-frei-ig', 0.0, 'steuerfrei', NULL, '41', NULL, NULL),
    ('tr-de-19', 0.19, 'inland_regelsatz', NULL, '81', '81', 'DE');
INSERT INTO vendor (id, name, biz_share, land) VALUES
    ('v-artefakt', 'ARTEFAKT0', 1.0, NULL), ('v-echt', 'Beispiel Versand GmbH', 1.0, 'DE'),
    ('v-herrn', 'Herrn', 1.0, NULL), ('v-us', 'Example Cloud', 1.0, 'US');
"""

_ZEILEN = [
    # id, vendor, datum, nr, brutto, netto, ust, external_id, needs_review, notes
    ("tx_test_00000001", "v-artefakt", "2030-05-02", None, 11.90, 10.00, 1.90, "AAAA0001-TEST", 1,
     "alte Notiz"),
    ("tx_test_00000002", "v-herrn", "2030-05-05", None, 23.80, 20.00, 3.80, "AAAA0002-TEST", 1, None),
    ("tx_test_00000003", "v-us", "2030-05-10", None, 100.00, 100.00, 0.0, "AAAA0003-TEST", 0, None),
    ("tx_datev_00000004", "v-echt", "2030-05-12", "B-1", 59.50, 50.00, 9.50, "AAAA0004-TEST", 0, None),
    ("tx_datev_00000005", "v-echt", "2030-05-20", "RE-9", 238.00, 200.00, 38.00, None, 0, None),
    ("tx_test_00000006", "v-echt", "2030-05-21", None, 5.95, 5.00, 0.95, "AAAA0006-TEST", 0, None),
]

_FAKTEN = {"records": [
    {"beleg_id": "AAAA0001-TEST", "aussteller": "Beispiel Versand GmbH", "rechnungsnummer": "R-100",
     "bruttobetrag": "11.90", "waehrung": "EUR", "ausgewiesene_steuer": "1.90",
     "steuerwaehrung": "EUR", "behandlung": "DE-Rechnung"},
    {"beleg_id": "AAAA0002-TEST", "aussteller": "Privat GmbH", "rechnungsnummer": "P-1",
     "bruttobetrag": "23.80", "waehrung": "EUR", "ausgewiesene_steuer": "3.80",
     "steuerwaehrung": "EUR", "behandlung": "Privat"},
    {"beleg_id": "AAAA0003-TEST", "aussteller": "Example Cloud Ireland", "rechnungsnummer": "IE-1",
     "bruttobetrag": "100.00", "waehrung": "USD", "ausgewiesene_steuer": "0.00",
     "steuerwaehrung": "USD", "behandlung": "Reverse Charge (EU-Aussteller)"},
    {"beleg_id": "AAAA0004-TEST", "aussteller": "Beispiel Versand GmbH", "rechnungsnummer": "B-1",
     "bruttobetrag": "59.50", "waehrung": "EUR", "ausgewiesene_steuer": "9.50",
     "steuerwaehrung": "EUR", "behandlung": "Prüfung offen"},
    {"beleg_id": None, "aussteller": "Beispiel Versand GmbH", "rechnungsnummer": "RE-9",
     "bruttobetrag": "238.00", "waehrung": "EUR", "ausgewiesene_steuer": "38.00",
     "steuerwaehrung": "EUR", "behandlung": "DE-Rechnung"},
    {"beleg_id": "AAAA0006-TEST", "aussteller": "Beispiel Versand GmbH", "rechnungsnummer": "D-1",
     "bruttobetrag": "5.95", "waehrung": "EUR", "ausgewiesene_steuer": "0.95",
     "steuerwaehrung": "EUR", "behandlung": "DE-Rechnung"},
]}

_MATRIX = {
    "schema": "belegabgleich-korrekturmatrix-v1",
    "zeitraum": "2030-05",
    "fenster": {"start": "2030-05-01", "ende_exklusiv": "2030-06-01"},
    "kurse": {"USD": 1.25},
    "sollwert": {
        "kz66": {"wert": 49.40, "herleitung": [
            {"beleg": "AAAA0001-TEST", "ausgewiesen": 1.90, "ansatz": 1.90},
            {"beleg": "AAAA0002-TEST", "ausgewiesen": 3.80, "ansatz": 0.0, "grund": "privat"},
            {"beleg": "AAAA0004-TEST", "ausgewiesen": 9.50, "ansatz": 9.50},
            {"beleg": "nr:RE-9", "ausgewiesen": 38.00, "ansatz": 38.00},
            {"beleg": "AAAA0006-TEST", "ausgewiesen": 0.95, "ansatz": 0.0,
             "grund": "Doppelansatz, stillgelegt"},
        ]},
        "kz67": {"wert": 15.20, "satz": 0.19, "herleitung": [
            {"beleg": "AAAA0003-TEST", "kz": "46/47", "bemessung": 80.00}]},
    },
    "stilllegen": [{"id_suffix": "00000006", "notiz": "Stillgelegt: Doppelansatz."}],
    "aktualisieren": [
        {"id_suffix": "00000001", "vendor": {"repoint": {"id": "v-echt"}},
         "invoice_number": "R-100", "needs_review": 0, "notiz": "Lieferant laut Beleg."},
        {"guid": "AAAA0002", "vendor": {"rename": {"name": "Privat GmbH", "land": "DE",
                                                    "biz_share": 0.0}},
         "needs_review": 0, "notiz": "privat, keine Vorsteuer."},
        {"guid": "AAAA0003-TEST", "vendor": {"new": {"name": "Example Cloud Ireland", "land": "IE",
                                                      "biz_share": 1.0}},
         "brutto": 80.00, "ust_amount": 0.0, "currency": "EUR", "tax_rate_id": "tr-de-13b-eu",
         "needs_review": 0, "notiz": "§ 13b EU, 100,00 USD zu 1,25."},
    ],
    "importe_nachbearbeiten": [
        {"guid": "AAAA0004-TEST", "needs_review": 1},
        {"rechnungsnummer": "RE-9", "needs_review": 0},
    ],
    "ausgang": [
        {"id": "wc_test_1", "shipment_origin": "DE", "notiz": "Herkunft DE laut Produktattribut."},
        {"id": "wc_test_2", "tax_rate_id": "tr-de-frei-ig", "notiz": "ig. Lieferung, Nachweis offen."},
    ],
    "vendor_loeschen_wenn_verwaist": ["v-artefakt"],
}


def _bestand(tmp_path: Path, matrix: dict | None = None, zusatz_sql: str = "",
             fakten: dict | None = None) -> tuple[Path, Path, Path]:
    db = tmp_path / "test.db"
    con = sqlite3.connect(db)
    con.executescript(_SCHEMA)
    con.executemany(
        "INSERT INTO belegtransaktion (id, type, vendor_id, date, invoice_number, brutto, netto, "
        "ust_amount, ust_rate, source, external_id, needs_review, notes) "
        "VALUES (?, 'expense', ?, ?, ?, ?, ?, ?, 0.19, 'datev_import', ?, ?, ?)", _ZEILEN)
    con.executescript(
        "INSERT INTO belegtransaktion (id, type, date, brutto, netto, ust_amount, ust_rate, source, "
        "billing_land) VALUES ('wc_test_1', 'income', '2030-05-15', 119.0, 100.0, 19.0, 0.19, "
        "'woocommerce', 'DE'), ('wc_test_2', 'income', '2030-05-16', 500.0, 500.0, 0.0, 0.0, "
        "'woocommerce', 'PL');" + zusatz_sql)
    con.commit()
    con.close()
    m, f = tmp_path / "matrix.json", tmp_path / "fakten.json"
    m.write_text(json.dumps(matrix or _MATRIX, ensure_ascii=False), encoding="utf-8")
    f.write_text(json.dumps(fakten or _FAKTEN, ensure_ascii=False), encoding="utf-8")
    return db, m, f


def _lauf(db: Path, m: Path, f: Path, *zusatz: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SKRIPT), "--env", "dev", "--db", str(db),
                           "--matrix", str(m), "--belegfakten", str(f), *zusatz],
                          capture_output=True, text=True, cwd=str(API_DIR))


def _zeile(db: Path, bid: str) -> dict:
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    try:
        return dict(con.execute("SELECT * FROM belegtransaktion WHERE id = ?", (bid,)).fetchone())
    finally:
        con.close()


def test_trockenlauf_misst_auf_einer_kopie_und_schreibt_nichts(tmp_path):
    """Der Dry-Run zeigt die Kennzahlen nach dem Plan, die DB und der Ordner bleiben unberührt."""
    db, m, f = _bestand(tmp_path)
    lauf = _lauf(db, m, f)
    assert lauf.returncode == 0, lauf.stdout + lauf.stderr
    assert "49.40 ok" in lauf.stdout and "15.20 ok" in lauf.stdout
    assert "nichts geschrieben" in lauf.stdout
    assert _zeile(db, "tx_test_00000001")["vendor_id"] == "v-artefakt"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["fakten.json", "matrix.json", "test.db"]


def test_schreiblauf_erreicht_den_zielzustand_und_der_zweite_lauf_ist_leer(tmp_path):
    """--write setzt die Matrix um, hängt Notizen an und ist beim zweiten Lauf ohne Änderung."""
    db, m, f = _bestand(tmp_path)
    lauf = _lauf(db, m, f, "--write")
    assert lauf.returncode == 0, lauf.stdout + lauf.stderr

    z1 = _zeile(db, "tx_test_00000001")
    assert (z1["vendor_id"], z1["invoice_number"], z1["needs_review"]) == ("v-echt", "R-100", 0)
    assert z1["notes"] == "alte Notiz\nLieferant laut Beleg."
    z3 = _zeile(db, "tx_test_00000003")
    assert (z3["brutto"], z3["netto"], z3["tax_rate_id"]) == (80.00, 80.00, "tr-de-13b-eu")
    assert _zeile(db, "tx_test_00000006")["is_cancelled"] == 1
    assert _zeile(db, "tx_datev_00000004")["needs_review"] == 1
    w1, w2 = _zeile(db, "wc_test_1"), _zeile(db, "wc_test_2")
    assert (w1["shipment_origin"], w1["shipment_origin_state"]) == ("DE", "resolved")
    assert w2["tax_rate_id"] == "tr-de-frei-ig"
    con = sqlite3.connect(db)
    assert con.execute("SELECT name, land, biz_share FROM vendor WHERE id = 'v-herrn'").fetchone() \
        == ("Privat GmbH", "DE", 0.0)
    assert con.execute("SELECT COUNT(*) FROM vendor WHERE id = 'v-artefakt'").fetchone()[0] == 0
    assert con.execute("SELECT land FROM vendor WHERE name = 'Example Cloud Ireland'").fetchone() \
        == ("IE",)
    con.close()
    namen = {p.name.split("_")[0] for p in tmp_path.iterdir()}
    assert {"audit", "fynestra"} <= namen   # Audit und Backup neben der Test-DB

    zweiter = _lauf(db, m, f)
    assert zweiter.returncode == 0, zweiter.stdout + zweiter.stderr
    assert "Geplante Änderungen: 0" in zweiter.stdout
    assert "0 Änderungen, Zielzustand bereits erreicht" in zweiter.stdout


def test_mehrdeutiges_id_suffix_bricht_ab(tmp_path):
    """Trifft ein id-Suffix zwei Zeilen, wird nicht geraten."""
    db, m, f = _bestand(tmp_path, zusatz_sql=(
        "INSERT INTO belegtransaktion (id, type, vendor_id, date, brutto, netto, ust_amount, "
        "source) VALUES ('tx_zwei_00000001', 'expense', 'v-echt', '2029-01-01', 1, 1, 0, "
        "'datev_import');"))
    lauf = _lauf(db, m, f, "--write")
    assert lauf.returncode != 0
    assert "trifft 2 Zeilen" in lauf.stdout + lauf.stderr
    assert _zeile(db, "tx_test_00000006")["is_cancelled"] == 0


def test_fensterzeile_ohne_matrixeintrag_bricht_ab(tmp_path):
    """Eine aktive Ausgabezeile im Fenster, die die Matrix nicht adressiert, stoppt den Lauf."""
    db, m, f = _bestand(tmp_path, zusatz_sql=(
        "INSERT INTO belegtransaktion (id, type, vendor_id, date, brutto, netto, ust_amount, "
        "source, external_id) VALUES ('tx_spaet_00000099', 'expense', 'v-echt', '2030-05-30', "
        "11.9, 10, 1.9, 'datev_import', 'NEU-TEST');"))
    lauf = _lauf(db, m, f)
    assert lauf.returncode == 1
    assert "ohne Matrix-Eintrag: 00000099" in lauf.stderr


def test_sollwertabweichung_verhindert_jeden_schreibvorgang(tmp_path):
    """Trägt die DB einen anderen Steuerbetrag als der Beleg, bleibt KZ 66 unter dem Soll:
    der Schreiblauf bricht ab, nichts wird geschrieben, kein Audit entsteht."""
    db, m, f = _bestand(tmp_path, zusatz_sql=(
        "UPDATE belegtransaktion SET ust_amount = 9.00, netto = 50.50 "
        "WHERE id = 'tx_datev_00000004';"))
    lauf = _lauf(db, m, f, "--write")
    assert lauf.returncode != 0
    assert "48.90" in lauf.stdout and "ABWEICHUNG" in lauf.stdout
    assert "Sollwert oder Prüfvorbehalt verfehlt" in lauf.stderr
    assert _zeile(db, "tx_test_00000006")["is_cancelled"] == 0
    assert _zeile(db, "tx_test_00000001")["vendor_id"] == "v-artefakt"
    assert not list(tmp_path.glob("audit_*"))


def test_unbegründete_abweichung_in_der_herleitung_bricht_ab(tmp_path):
    """Ein Ansatz, der vom ausgewiesenen Steuerbetrag abweicht, braucht einen Grund."""
    matrix = copy.deepcopy(_MATRIX)
    del matrix["sollwert"]["kz66"]["herleitung"][1]["grund"]
    db, m, f = _bestand(tmp_path, matrix=matrix)
    lauf = _lauf(db, m, f)
    assert lauf.returncode == 1
    assert "AAAA0002-TEST Ansatz 0.0 weicht von der ausgewiesenen Steuer 3.8 ab" in lauf.stderr


def test_reverse_charge_beleg_ohne_herleitung_bricht_ab(tmp_path):
    """Jeder Reverse-Charge-Beleg steht in der KZ-67-Herleitung oder als begründete Abweichung."""
    fakten = copy.deepcopy(_FAKTEN)
    fakten["records"].append({
        "beleg_id": "AAAA0007-TEST", "aussteller": "Beratung AT", "rechnungsnummer": "H-1",
        "bruttobetrag": "300.00", "waehrung": "EUR", "ausgewiesene_steuer": "0.00",
        "steuerwaehrung": "EUR", "behandlung": "Reverse Charge (EU-Aussteller), Vorperiode"})
    db, m, f = _bestand(tmp_path, fakten=fakten)
    lauf = _lauf(db, m, f)
    assert lauf.returncode == 1
    assert "Reverse-Charge-Belege ohne Herleitung" in lauf.stderr

    matrix = copy.deepcopy(_MATRIX)
    matrix["sollwert"]["kz67"]["abweichungen"] = [{"beleg": "AAAA0007-TEST",
                                                   "grund": "Leistung Vorperiode"}]
    m.write_text(json.dumps(matrix, ensure_ascii=False), encoding="utf-8")
    assert _lauf(db, m, f).returncode == 0


def test_ausgang_überschreibt_keine_bestehende_klassifizierung(tmp_path):
    """Eine vorhandene tax_rate_id wird nicht still ersetzt."""
    db, m, f = _bestand(tmp_path, zusatz_sql=(
        "UPDATE belegtransaktion SET tax_rate_id = 'tr-de-19' WHERE id = 'wc_test_2';"))
    lauf = _lauf(db, m, f)
    assert lauf.returncode == 1
    assert "trägt schon die Klassifizierung 'tr-de-19'" in lauf.stderr


# --------------------------------------------------------------------------------------
# Zusätzliche Schutzprüfungen
# --------------------------------------------------------------------------------------

sys.path.insert(0, str(API_DIR / "scripts"))
import belegabgleich_monat as skript  # noqa: E402

import pytest  # noqa: E402


def test_zwei_einträge_mit_demselben_neuen_lieferanten_legen_ihn_einmal_an(tmp_path):
    """Zwei Zeilen auf denselben neuen Lieferanten: ein INSERT, eine ID, zweiter Lauf leer."""
    matrix = copy.deepcopy(_MATRIX)
    neu = {"new": {"name": "Neu Versand GmbH", "land": "DE", "biz_share": 1.0}}
    matrix["aktualisieren"][0]["vendor"] = copy.deepcopy(neu)
    matrix["importe_nachbearbeiten"][0]["vendor"] = copy.deepcopy(neu)
    db, m, f = _bestand(tmp_path, matrix=matrix)
    lauf = _lauf(db, m, f, "--write")
    assert lauf.returncode == 0, lauf.stdout + lauf.stderr
    con = sqlite3.connect(db)
    ids = con.execute("SELECT id FROM vendor WHERE name = 'Neu Versand GmbH'").fetchall()
    con.close()
    assert len(ids) == 1
    assert _zeile(db, "tx_test_00000001")["vendor_id"] == ids[0][0]
    assert _zeile(db, "tx_datev_00000004")["vendor_id"] == ids[0][0]
    assert "Geplante Änderungen: 0" in _lauf(db, m, f).stdout


def _herleitung_rc(bemessung: float, betrag: str) -> tuple[dict, dict]:
    fakten = {"records": [{"beleg_id": "GUTSCHRIFT-TEST", "aussteller": "Beispiel Cloud Inc.",
                           "rechnungsnummer": "CN-1", "bruttobetrag": betrag, "waehrung": "USD",
                           "ausgewiesene_steuer": "0.00", "steuerwaehrung": "USD",
                           "behandlung": "Reverse Charge (Drittland)"}]}
    matrix = {"kurse": {"USD": 1.25}, "sollwert": {
        "kz66": {"wert": 0.0, "herleitung": []},
        "kz67": {"wert": round(bemessung * 0.19, 2), "satz": 0.19, "herleitung": [
            {"beleg": "GUTSCHRIFT-TEST", "kz": "84/85", "bemessung": bemessung}]}}}
    return matrix, fakten


def test_negative_13b_gutschrift_behält_ihr_vorzeichen():
    """-100 USD sind -80,00 EUR Bemessung, nicht +80,00."""
    soll = skript.prüfe_herleitung(*_herleitung_rc(-80.00, "-100.00"))
    assert soll["kz67"] == -15.20
    assert (soll["aufteilung"]["84"], soll["aufteilung"]["85"]) == (-80.00, -15.20)
    with pytest.raises(SystemExit):
        skript.prüfe_herleitung(*_herleitung_rc(80.00, "-100.00"))


def test_doppelter_beleg_in_der_herleitung_wird_abgelehnt(capsys):
    """Ein doppelter Schlüssel würde aufsummiert und einen falschen Sollwert decken."""
    matrix = copy.deepcopy(_MATRIX)
    matrix["sollwert"]["kz66"]["herleitung"].append(
        {"beleg": "AAAA0001-TEST", "ausgewiesen": 1.90, "ansatz": 1.90})
    matrix["sollwert"]["kz66"]["wert"] = 51.30
    with pytest.raises(SystemExit):
        skript.prüfe_herleitung(matrix, _FAKTEN)
    assert "AAAA0001-TEST steht doppelt in der Herleitung" in capsys.readouterr().err

    matrix = copy.deepcopy(_MATRIX)
    matrix["sollwert"]["kz67"]["herleitung"].append(
        {"beleg": "AAAA0003-TEST", "kz": "46/47", "bemessung": 80.00})
    matrix["sollwert"]["kz67"]["wert"] = 30.40
    with pytest.raises(SystemExit):
        skript.prüfe_herleitung(matrix, _FAKTEN)
    assert "AAAA0003-TEST steht doppelt in der Herleitung" in capsys.readouterr().err


def test_verwechslung_von_kz_46_und_84_bricht_den_schreiblauf_ab(tmp_path):
    """KZ 67 bleibt bei vertauschtem Satz gleich; die Aufteilung aus der App fällt auf."""
    matrix = copy.deepcopy(_MATRIX)
    matrix["aktualisieren"][2]["tax_rate_id"] = "tr-de-13b-sonst"   # Herleitung sagt 46/47
    db, m, f = _bestand(tmp_path, matrix=matrix)
    lauf = _lauf(db, m, f, "--write")
    assert lauf.returncode != 0
    assert "15.20 ok" in lauf.stdout and "ABWEICHUNG" in lauf.stdout
    assert _zeile(db, "tx_test_00000003")["tax_rate_id"] is None
    assert not list(tmp_path.glob("audit_*"))


def test_schreiblauf_ohne_änderungen_prüft_trotzdem_den_sollwert(tmp_path):
    """Ist nichts mehr zu tun, der Bestand verfehlt aber das Soll, endet --write mit Fehler."""
    db, m, f = _bestand(tmp_path)
    assert _lauf(db, m, f, "--write").returncode == 0
    con = sqlite3.connect(db)
    con.execute("UPDATE vendor SET land = 'US' WHERE id = 'v-echt'")   # nicht Teil der Matrix
    con.commit()
    con.close()
    lauf = _lauf(db, m, f, "--write")
    assert "Geplante Änderungen: 0" in lauf.stdout
    assert lauf.returncode == 1
    assert "ABWEICHUNG" in lauf.stdout


# --------------------------------------------------------------------------------------
# Zusätzliche Schutzprüfungen
# --------------------------------------------------------------------------------------

def _vendor_land(db: Path, vid: str) -> str | None:
    con = sqlite3.connect(db)
    try:
        return con.execute("SELECT land FROM vendor WHERE id = ?", (vid,)).fetchone()[0]
    finally:
        con.close()


def test_neuer_lieferant_mit_bestehendem_namen_und_anderen_stammdaten_bricht_ab(tmp_path):
    """'new' auf einen bestehenden Namen schreibt dessen land/biz_share nie um."""
    matrix = copy.deepcopy(_MATRIX)
    matrix["aktualisieren"][2]["vendor"] = {"new": {"name": "Example Cloud", "land": "IE",
                                                    "biz_share": 1.0}}
    db, m, f = _bestand(tmp_path, matrix=matrix)
    lauf = _lauf(db, m, f, "--write")
    assert lauf.returncode != 0
    assert "besteht mit land 'US'" in lauf.stderr
    assert _vendor_land(db, "v-us") == "US"


_GETEILT = ("INSERT INTO vendor (id, name, biz_share, land) VALUES "
            "('v-geteilt', 'Geteilt GmbH', 1.0, 'DE');"
            "INSERT INTO belegtransaktion (id, type, vendor_id, date, brutto, netto, ust_amount, "
            "source) VALUES ('tx_alt_00000077', 'expense', 'v-geteilt', '2029-12-01', 50, 50, 0, "
            "'datev_import');")


def test_stammdaten_eines_geteilten_lieferanten_ändern_sich_nur_ausdrücklich(tmp_path):
    """repoint mit set auf einen Lieferanten mit Belegen anderer Monate braucht trotz_fremdbelegen."""
    matrix = copy.deepcopy(_MATRIX)
    matrix["aktualisieren"][2]["vendor"] = {"repoint": {"id": "v-geteilt", "set": {"land": "AT"}}}
    db, m, f = _bestand(tmp_path, matrix=matrix, zusatz_sql=_GETEILT)
    lauf = _lauf(db, m, f, "--write")
    assert lauf.returncode != 0
    assert "trägt 1 weitere Belege" in lauf.stderr and "trotz_fremdbelegen" in lauf.stderr
    assert _vendor_land(db, "v-geteilt") == "DE"

    matrix["aktualisieren"][2]["vendor"]["repoint"]["trotz_fremdbelegen"] = True
    m.write_text(json.dumps(matrix, ensure_ascii=False), encoding="utf-8")
    lauf = _lauf(db, m, f, "--write")
    assert lauf.returncode == 0, lauf.stdout + lauf.stderr
    assert _vendor_land(db, "v-geteilt") == "AT"
    assert _zeile(db, "tx_alt_00000077")["vendor_id"] == "v-geteilt"


def test_herleitung_trennt_abziehbare_und_volle_bemessung():
    """Bei halber Nutzung ist KZ 67 halb, Kz 84/85 bleiben voll."""
    fakten = {"records": [{"beleg_id": "HALB-TEST", "aussteller": "Beispiel Cloud Inc.",
                           "rechnungsnummer": "H-1", "bruttobetrag": "100.00", "waehrung": "EUR",
                           "ausgewiesene_steuer": "0.00", "steuerwaehrung": "EUR",
                           "behandlung": "Reverse Charge (Drittland)"}]}
    matrix = {"sollwert": {
        "kz66": {"wert": 0.0, "herleitung": []},
        "kz67": {"wert": 9.50, "satz": 0.19, "herleitung": [
            {"beleg": "HALB-TEST", "kz": "84/85", "bemessung": 100.0, "biz_share": 0.5}]}}}
    soll = skript.prüfe_herleitung(matrix, fakten)
    assert soll["kz67"] == 9.50
    assert (soll["aufteilung"]["84"], soll["aufteilung"]["85"]) == (100.0, 19.0)


def test_doppelter_faktenschlüssel_wird_abgelehnt(capsys):
    """Zwei Belege mit derselben GUID dürfen nicht still zu einem zusammenfallen."""
    fakten = copy.deepcopy(_FAKTEN)
    fakten["records"].append(copy.deepcopy(fakten["records"][0]))
    with pytest.raises(SystemExit):
        skript.prüfe_herleitung(copy.deepcopy(_MATRIX), fakten)
    assert "Faktenliste: Beleg AAAA0001-TEST doppelt" in capsys.readouterr().err


# --------------------------------------------------------------------------------------
# Zusätzliche Schutzprüfungen
# --------------------------------------------------------------------------------------

_ALT_AUSGABE = ("INSERT INTO belegtransaktion (id, type, vendor_id, date, brutto, netto, ust_amount, "
                "source) VALUES ('tx_alt_00000055', 'expense', 'v-echt', '2029-12-01', 11.9, 10, "
                "1.9, 'datev_import');")


def test_stilllegen_außerhalb_des_fensters_bricht_ab(tmp_path):
    """Eine Zeile einer anderen Periode wird nicht stillgelegt: dort misst kein Sollwert."""
    matrix = copy.deepcopy(_MATRIX)
    matrix["stilllegen"].append({"id_suffix": "00000055", "notiz": "falsche Periode"})
    db, m, f = _bestand(tmp_path, matrix=matrix, zusatz_sql=_ALT_AUSGABE)
    lauf = _lauf(db, m, f, "--write")
    assert lauf.returncode != 0
    assert "stilllegen 00000055: keine Ausgabezeile im Fenster" in lauf.stderr
    assert _zeile(db, "tx_alt_00000055")["is_cancelled"] == 0


def test_ausgang_außerhalb_des_fensters_bricht_ab(tmp_path):
    """Auch die Ausgangsseite bleibt im Fenster."""
    matrix = copy.deepcopy(_MATRIX)
    matrix["ausgang"].append({"id": "wc_alt_1", "shipment_origin": "DE", "notiz": "falsche Periode"})
    db, m, f = _bestand(tmp_path, matrix=matrix, zusatz_sql=(
        "INSERT INTO belegtransaktion (id, type, date, brutto, netto, ust_amount, ust_rate, source, "
        "billing_land) VALUES ('wc_alt_1', 'income', '2029-12-15', 119.0, 100.0, 19.0, 0.19, "
        "'woocommerce', 'DE');"))
    lauf = _lauf(db, m, f, "--write")
    assert lauf.returncode != 0
    assert "Ausgangsbeleg wc_alt_1: nicht im Fenster" in lauf.stderr
    assert _zeile(db, "wc_alt_1")["shipment_origin"] is None


_NEUE_ZEILE = ("INSERT INTO belegtransaktion (id, type, vendor_id, date, brutto, netto, ust_amount, "
               "source) VALUES ('tx_test_00000008', 'expense', 'v-echt', '2030-05-25', 5, 5, 0, "
               "'datev_import');")


def test_new_findet_eine_im_selben_plan_geplante_umbenennung(tmp_path):
    """Die Matrix benennt v-herrn in 'Privat GmbH' um; ein new mit diesem Namen nutzt ihn,
    statt einen zweiten gleichnamigen Lieferanten anzulegen."""
    matrix = copy.deepcopy(_MATRIX)
    matrix["importe_nachbearbeiten"].append({
        "id_suffix": "00000008", "needs_review": 0,
        "vendor": {"new": {"name": "Privat GmbH", "land": "DE", "biz_share": 0.0}}})
    db, m, f = _bestand(tmp_path, matrix=matrix, zusatz_sql=_NEUE_ZEILE)
    lauf = _lauf(db, m, f, "--write")
    assert lauf.returncode == 0, lauf.stdout + lauf.stderr
    con = sqlite3.connect(db)
    assert con.execute("SELECT COUNT(*) FROM vendor WHERE name = 'Privat GmbH'").fetchone()[0] == 1
    con.close()
    assert _zeile(db, "tx_test_00000008")["vendor_id"] == "v-herrn"
    assert "Geplante Änderungen: 0" in _lauf(db, m, f).stdout


def test_umbenennung_auf_einen_im_plan_angelegten_namen_bricht_ab(tmp_path):
    """Zwei Lieferanten gleichen Namens nach dem Commit ließen die Nachplanung scheitern."""
    matrix = copy.deepcopy(_MATRIX)
    matrix["aktualisieren"][0]["vendor"] = {"new": {"name": "Neu GmbH", "land": "DE",
                                                    "biz_share": 1.0}}
    matrix["importe_nachbearbeiten"][0]["vendor"] = {"rename": {"name": "Neu GmbH",
                                                                "trotz_fremdbelegen": True}}
    db, m, f = _bestand(tmp_path, matrix=matrix)
    lauf = _lauf(db, m, f, "--write")
    assert lauf.returncode != 0
    assert "Name 'Neu GmbH' gehört schon Lieferant" in lauf.stderr
    assert _zeile(db, "tx_test_00000001")["vendor_id"] == "v-artefakt"
    con = sqlite3.connect(db)
    assert con.execute("SELECT COUNT(*) FROM vendor WHERE name = 'Neu GmbH'").fetchone()[0] == 0
    con.close()


def test_unveränderte_stammdaten_eines_geteilten_lieferanten_brauchen_keine_freigabe(tmp_path):
    """Stimmt der Lieferant schon, verlangt ein Wiederholungslauf kein trotz_fremdbelegen."""
    db, m, f = _bestand(tmp_path, zusatz_sql=(
        "UPDATE vendor SET name = 'Privat GmbH', land = 'DE', biz_share = 0.0 WHERE id = 'v-herrn';"
        "INSERT INTO belegtransaktion (id, type, vendor_id, date, brutto, netto, ust_amount, "
        "source) VALUES ('tx_alt_00000066', 'expense', 'v-herrn', '2029-11-01', 20, 20, 0, "
        "'datev_import');"))
    lauf = _lauf(db, m, f, "--write")
    assert lauf.returncode == 0, lauf.stdout + lauf.stderr
    assert "Geplante Änderungen: 0" in _lauf(db, m, f).stdout


# --------------------------------------------------------------------------------------
# umfang teil, Verschiebung, anlegen, Ausgangsbeträge (synthetische Werte)
# --------------------------------------------------------------------------------------

# Honorarnote aus dem Folgemonat (300,00 ohne Steuer), Leistung im Mai: § 13b EU im Mai.
# KZ 66 Mai im Rohbestand = 1,90 + 3,80 + 9,50 + 38,00 + 0,95 = 54,15 (die volle Matrix
# läuft hier nicht), KZ 67 = 300,00 x 0,19 = 57,00.
_FOLGEMONAT = (
    "INSERT INTO vendor (id, name, biz_share, land) VALUES ('v-at', 'Kanzlei AT', 1.0, 'AT');"
    "INSERT INTO belegtransaktion (id, type, vendor_id, date, month, year, invoice_number, "
    "brutto, netto, ust_amount, source, external_id) VALUES ('tx_datev_00000007', 'expense', "
    "'v-at', '2030-06-20', 6, 2030, 'H-7', 300.0, 300.0, 0.0, 'datev_import', 'AAAA0007-TEST');")

# Bestellung 121,00 brutto, der Shop weist 19,00 USt aus und lässt eine Gebühr 2,00 unversteuert.
_KARTENGEBÜHR = (
    "INSERT INTO belegtransaktion (id, type, date, brutto, netto, ust_amount, ust_rate, source, "
    "billing_land) VALUES ('wc_test_3', 'income', '2030-05-17', 121.0, 102.0, 19.0, 0.19, "
    "'woocommerce', 'DE');")


def _teilmatrix(**abschnitte) -> dict:
    matrix = {
        "schema": "belegabgleich-korrekturmatrix-v1", "zeitraum": "2030-05", "umfang": "teil",
        "fenster": {"start": "2030-05-01", "ende_exklusiv": "2030-06-01"},
        "sollwert": {"kz66": {"wert": 54.15}, "kz67": {"wert": 57.00, "satz": 0.19, "herleitung": [
            {"beleg": "nr:H-7", "kz": "46/47", "bemessung": 300.0,
             "quelle": "Honorarnote H-7 vom 20.06.2030, Leistung bis 12.05.2030"}],
            "aufteilung": {"46": 300.0, "47": 57.0}}},
        "aktualisieren": [{"id_suffix": "00000007", "date": "2030-05-12",
                           "verschiebung_aus": "2030-06", "tax_rate_id": "tr-de-13b-eu",
                           "needs_review": 0,
                           "notiz": "§ 13b im Leistungsmonat, Rechnungsdatum 20.06.2030."}],
    }
    matrix.update(abschnitte)
    return matrix


def _teillauf(db: Path, m: Path, *zusatz: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SKRIPT), "--env", "dev", "--db", str(db),
                           "--matrix", str(m), *zusatz],
                          capture_output=True, text=True, cwd=str(API_DIR))


def test_teilmatrix_verschiebt_eine_zeile_in_den_leistungsmonat_und_ist_idempotent(tmp_path):
    """umfang teil ohne Faktenliste: Datum, Monat und Jahr wandern ins Fenster, KZ 67 trifft
    den Sollwert, nicht adressierte Zeilen behalten ihren Prüfvorbehalt, der zweite Lauf ist leer."""
    db, m, _ = _bestand(tmp_path, matrix=_teilmatrix(), zusatz_sql=_FOLGEMONAT)
    lauf = _teillauf(db, m, "--write")
    assert lauf.returncode == 0, lauf.stdout + lauf.stderr
    assert "Herkunftsmonat 2030-06" in lauf.stdout
    z = _zeile(db, "tx_datev_00000007")
    assert (z["date"], z["month"], z["year"], z["tax_rate_id"]) == \
        ("2030-05-12", 5, 2030, "tr-de-13b-eu")
    assert "Rechnungsdatum 20.06.2030" in z["notes"]
    assert _zeile(db, "tx_test_00000001")["needs_review"] == 1
    zweiter = _teillauf(db, m)
    assert zweiter.returncode == 0, zweiter.stdout + zweiter.stderr
    assert "Geplante Änderungen: 0" in zweiter.stdout


def test_zieldatum_außerhalb_des_fensters_bricht_ab(tmp_path):
    """Verschoben wird nur vom Zielmonat aus: ein Zieldatum außerhalb des Fensters wird nicht
    geschrieben, sonst misst niemand den Monat, der die Zeile bekommt."""
    matrix = _teilmatrix()
    matrix["aktualisieren"][0]["date"] = "2030-07-01"
    db, m, _ = _bestand(tmp_path, matrix=matrix, zusatz_sql=_FOLGEMONAT)
    lauf = _teillauf(db, m, "--write")
    assert lauf.returncode != 0 and "keine Ausgabezeile im Fenster" in lauf.stderr
    assert _zeile(db, "tx_datev_00000007")["date"] == "2030-06-20"


def test_verschiebung_ohne_passenden_herkunftsmonat_bricht_ab(tmp_path):
    """Die Matrix nennt den bisherigen Monat der Zeile; ein anderer Monat heißt, dass ein
    falscher Beleg adressiert ist, und es wird nichts verschoben."""
    matrix = _teilmatrix()
    matrix["aktualisieren"][0]["verschiebung_aus"] = "2030-04"
    db, m, _ = _bestand(tmp_path, matrix=matrix, zusatz_sql=_FOLGEMONAT)
    lauf = _teillauf(db, m, "--write")
    assert lauf.returncode != 0 and "braucht verschiebung_aus" in lauf.stderr
    assert _zeile(db, "tx_datev_00000007")["date"] == "2030-06-20"


def test_anlegen_trennt_die_auslandssteuer_ab_und_die_ausgabe_bleibt_gleich(tmp_path):
    """§ 13b-Bemessung ohne die ausländische Steuer, die Steuer als eigene Zeile ohne Vorsteuer:
    Kz 84 = 84,03, KZ 67 = 84,03 x 0,19 = 15,97, der Beleg bleibt in Summe bei 100,00."""
    matrix = _teilmatrix(
        sollwert={"kz66": {"wert": 54.15}, "kz67": {"wert": 15.97, "satz": 0.19, "herleitung": [
            {"beleg": "nr:US-1", "kz": "84/85", "bemessung": 84.03,
             "quelle": "Rechnung US-1, netto ohne ausländische Steuer"}],
            "aufteilung": {"84": 84.03, "85": 15.97}}},
        aktualisieren=[{"id_suffix": "00000003", "brutto": 84.03, "tax_rate_id": "tr-de-13b-sonst",
                        "needs_review": 0, "notiz": "Bemessung ohne ausländische Steuer."}],
        anlegen=[{"id": "tx_test_auslandssteuer_st", "vendor_id": "v-us", "date": "2030-05-10",
                  "invoice_number": "US-1", "brutto": 15.97, "netto": 15.97, "ust_amount": 0.0,
                  "needs_review": 0, "notiz": "Ausländische Steuer zu US-1, ohne Vorsteuer."}])
    db, m, _ = _bestand(tmp_path, matrix=matrix)
    lauf = _teillauf(db, m, "--write")
    assert lauf.returncode == 0, lauf.stdout + lauf.stderr
    con = sqlite3.connect(db)
    assert con.execute("SELECT ROUND(SUM(netto), 2) FROM belegtransaktion "
                       "WHERE vendor_id = 'v-us'").fetchone()[0] == 100.0
    con.close()
    neu = _zeile(db, "tx_test_auslandssteuer_st")
    assert (neu["type"], neu["month"], neu["year"], neu["tax_rate_id"], neu["needs_review"]) == \
        ("expense", 5, 2030, None, 0)
    zweiter = _teillauf(db, m)
    assert zweiter.returncode == 0, zweiter.stdout + zweiter.stderr
    assert "Geplante Änderungen: 0" in zweiter.stdout


def test_anlegen_mit_unstimmigen_beträgen_bricht_ab(tmp_path):
    """brutto muss netto + ust_amount sein, sonst entsteht keine Zeile."""
    matrix = _teilmatrix(anlegen=[{"id": "tx_test_neu_st", "vendor_id": "v-us",
                                   "date": "2030-05-10", "brutto": 20.0, "netto": 15.0,
                                   "ust_amount": 0.0, "needs_review": 0, "notiz": "Test."}])
    db, m, _ = _bestand(tmp_path, matrix=matrix, zusatz_sql=_FOLGEMONAT)
    lauf = _teillauf(db, m, "--write")
    assert lauf.returncode != 0 and "ergibt nicht brutto" in lauf.stderr


def test_ausgang_setzt_beträge_vor_der_klassifizierung_und_misst_kz_81(tmp_path):
    """USt aus dem Gesamtbetrag 121,00: Bemessung 101,68, USt 19,32, Kz 81 trifft den Sollwert."""
    matrix = copy.deepcopy(_MATRIX)
    matrix["ausgang"].append({"id": "wc_test_3", "netto": 101.68, "ust_amount": 19.32,
                              "tax_rate_id": "tr-de-19", "notiz": "USt aus dem Gesamtbetrag."})
    matrix["sollwert"]["kennzahlen"] = {"81": 101.68}
    db, m, f = _bestand(tmp_path, matrix=matrix, zusatz_sql=_KARTENGEBÜHR)
    lauf = _lauf(db, m, f, "--write")
    assert lauf.returncode == 0, lauf.stdout + lauf.stderr
    assert "Kz 81 101.68/101.68 ok" in lauf.stdout
    w3 = _zeile(db, "wc_test_3")
    assert (w3["brutto"], w3["netto"], w3["ust_amount"], w3["tax_rate_id"]) == \
        (121.0, 101.68, 19.32, "tr-de-19")


def test_falsche_kennzahl_oder_unstimmige_ausgangsbeträge_schreiben_nichts(tmp_path):
    """Verfehlt Kz 81 den Sollwert oder ergeben netto und USt nicht brutto, bleibt die Zeile."""
    matrix = copy.deepcopy(_MATRIX)
    matrix["ausgang"].append({"id": "wc_test_3", "netto": 101.68, "ust_amount": 19.32,
                              "tax_rate_id": "tr-de-19", "notiz": "USt aus dem Gesamtbetrag."})
    matrix["sollwert"]["kennzahlen"] = {"81": 102.0}
    db, m, f = _bestand(tmp_path, matrix=matrix, zusatz_sql=_KARTENGEBÜHR)
    lauf = _lauf(db, m, f, "--write")
    assert lauf.returncode != 0 and "ABWEICHUNG" in lauf.stdout
    assert _zeile(db, "wc_test_3")["netto"] == 102.0

    matrix["sollwert"]["kennzahlen"] = {"81": 101.68}
    matrix["ausgang"][-1]["ust_amount"] = 19.0
    m.write_text(json.dumps(matrix, ensure_ascii=False), encoding="utf-8")
    lauf = _lauf(db, m, f, "--write")
    assert lauf.returncode != 0 and "ergibt nicht brutto" in lauf.stderr
    assert _zeile(db, "wc_test_3")["tax_rate_id"] is None


def test_umfang_bestimmt_ob_eine_faktenliste_gilt(tmp_path):
    """teil prüft ohne Faktenliste, voll nur mit ihr: die falsche Kombination bricht ab."""
    db, m, f = _bestand(tmp_path, matrix=_teilmatrix(), zusatz_sql=_FOLGEMONAT)
    mit = _teillauf(db, m, "--belegfakten", str(f))
    assert mit.returncode != 0 and "--belegfakten weglassen" in mit.stderr
    m.write_text(json.dumps(_MATRIX, ensure_ascii=False), encoding="utf-8")
    ohne = _teillauf(db, m)
    assert ohne.returncode != 0 and "--belegfakten fehlt" in ohne.stderr


def test_teilherleitung_ohne_quelle_wird_abgelehnt(capsys):
    """Ohne Faktenliste trägt jede Herleitungszeile ihre Quelle, sonst ist sie unbelegt."""
    matrix = _teilmatrix()
    del matrix["sollwert"]["kz67"]["herleitung"][0]["quelle"]
    with pytest.raises(SystemExit):
        skript.prüfe_herleitung(matrix, None)
    assert "braucht eine quelle" in capsys.readouterr().err


def test_geteilter_lieferant_der_einen_anderen_monat_verändert_bricht_ab(tmp_path):
    """Mit trotz_fremdbelegen ist die Änderung erlaubt, aber sie darf die Kennzahlen der
    anderen Monate nicht verschieben: der Probelauf misst diese Monate mit."""
    matrix = copy.deepcopy(_MATRIX)
    matrix["aktualisieren"][2]["vendor"] = {"repoint": {"id": "v-geteilt", "set": {"land": "AT"},
                                                        "trotz_fremdbelegen": True}}
    db, m, f = _bestand(tmp_path, matrix=matrix, zusatz_sql=(
        "INSERT INTO vendor (id, name, biz_share, land) VALUES ('v-geteilt', 'Geteilt GmbH', 1.0, "
        "'DE');"
        "INSERT INTO belegtransaktion (id, type, vendor_id, date, brutto, netto, ust_amount, "
        "source) VALUES ('tx_alt_00000077', 'expense', 'v-geteilt', '2029-12-01', 11.9, 10, 1.9, "
        "'datev_import');"))
    lauf = _lauf(db, m, f, "--write")
    assert lauf.returncode != 0
    assert "ABWEICHUNG in 2029-12" in lauf.stdout
    assert _vendor_land(db, "v-geteilt") == "DE"


def test_schreiblauf_ohne_db_angabe_legt_backup_und_audit_neben_die_datenbank(tmp_path):
    """Ohne --db schreibt das Skript in die DB des Datenordners; Backup und Audit gehören daneben,
    nicht nach <Repo>/data/backups, das mit dem Arbeitsverzeichnis verschwinden kann."""
    (tmp_path / "dev").mkdir()
    db, m, f = _bestand(tmp_path / "dev")
    live = db.rename(tmp_path / "dev" / "fynestra_v2.db")
    repo_backups = API_DIR.parent.parent / "data" / "backups"
    vorher = set(repo_backups.glob("*belegabgleich-*")) if repo_backups.exists() else set()

    lauf = subprocess.run([sys.executable, str(SKRIPT), "--env", "dev", "--matrix", str(m),
                           "--belegfakten", str(f), "--write"],
                          capture_output=True, text=True, cwd=str(API_DIR),
                          env={**os.environ, "FYNESTRA_DATA_DIR": str(tmp_path)})
    assert lauf.returncode == 0, lauf.stdout + lauf.stderr
    assert _zeile(live, "tx_test_00000001")["vendor_id"] == "v-echt"
    namen = sorted(p.name for p in (tmp_path / "dev").iterdir())
    assert any(n.startswith("fynestra_v2_pre-belegabgleich-") for n in namen), namen
    assert any(n.startswith("audit_belegabgleich-") for n in namen), namen
    nachher = set(repo_backups.glob("*belegabgleich-*")) if repo_backups.exists() else set()
    assert nachher == vorher


@pytest.fixture(autouse=True)
def _isolierte_betreiberregeln(tmp_path, monkeypatch):
    pfad = tmp_path / "betreiberregeln.json"
    monkeypatch.setenv("FYNESTRA_RULES_FILE", str(pfad))
