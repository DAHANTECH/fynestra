"""Konfigurierte Jahressperren wirken beim Sammeln und beim Schreiben."""
from __future__ import annotations

import importlib.util
import sqlite3
import sys
from pathlib import Path

import json
import pytest

TESTJAHRE = frozenset({2033, 2034, 2035})


@pytest.fixture(autouse=True)
def _betreiberregeln(tmp_path, monkeypatch):
    pfad = tmp_path / "regeln.json"
    pfad.write_text(json.dumps({"tax_backfill_gesperrte_jahre": sorted(TESTJAHRE)}), encoding="utf-8")
    monkeypatch.setenv("FYNESTRA_RULES_FILE", str(pfad))

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'backfill_tax_rate_id.py'


def _load_module():
    spec = importlib.util.spec_from_file_location('backfill_tax_rate_id_jahres_sperre', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[str(spec.name)] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


_SCHEMA = """
CREATE TABLE customer (
  id TEXT PRIMARY KEY,
  name TEXT,
  land TEXT,
  ust_idnr TEXT
);
CREATE TABLE tax_rate (
  id TEXT PRIMARY KEY,
  label TEXT,
  rate REAL,
  treatment TEXT,
  country TEXT,
  valid_from TEXT,
  valid_to TEXT
);
CREATE TABLE belegtransaktion (
  id TEXT PRIMARY KEY,
  type TEXT NOT NULL,
  customer_id TEXT,
  date TEXT NOT NULL,
  year INTEGER NOT NULL,
  ust_rate REAL,
  source TEXT,
  tax_rate_id TEXT,
  is_cancelled INTEGER NOT NULL DEFAULT 0,
  shipment_origin TEXT,
  shipment_origin_state TEXT,
  billing_land TEXT
);
CREATE TABLE belegtransaktion_position (
  id TEXT PRIMARY KEY,
  belegtransaktion_id TEXT NOT NULL,
  product_id TEXT
);
CREATE TABLE product (
  id TEXT PRIMARY KEY,
  type TEXT
);
INSERT INTO tax_rate (id, label, rate, treatment, country, valid_from) VALUES
  ('tr-de-19', 'Inland 19 %', 0.19, 'inland_regelsatz', NULL, '2031-01-01');
INSERT INTO customer (id, name, land, ust_idnr) VALUES
  ('c-de', 'DE Kunde', 'DE', NULL);
"""


def _db_mit_r1_belegen(*daten: str, jahre: dict[int, int] | None = None) -> sqlite3.Connection:
    """Ein R1-fähiger Beleg (DE, 19 %, nicht storniert, kein Herkunfts-Sperrgrund) je Datum.
    `year` folgt standardmäßig dem Datumspräfix; `jahre` überschreibt es für einzelne
    Belege per Index - so lässt sich eine Divergenz zwischen `date` und `year` simulieren."""
    jahre = jahre or {}
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    db.executescript(_SCHEMA)
    for i, datum in enumerate(daten):
        jahr = jahre.get(i, int(datum[:4]))
        db.execute(
            "INSERT INTO belegtransaktion (id, type, customer_id, date, year, ust_rate, source) "
            "VALUES (?, 'income', 'c-de', ?, ?, 0.19, 'lexoffice')",
            (f'b{i}', datum, jahr),
        )
    db.commit()
    return db


def test_abgestimmte_jahre_kommen_aus_den_betreiberregeln():
    module = _load_module()
    assert set(module._gesperrte_jahre()) == TESTJAHRE


def test_r1_sperrt_alle_abgestimmten_jahre():
    module = _load_module()
    daten = [f'{jahr}-06-15' for jahr in sorted(TESTJAHRE)]
    db = _db_mit_r1_belegen(*daten)

    assignments = module.collect_assignments(db)

    assert assignments == []


def test_r1_laesst_jahre_ausserhalb_der_sperre_unberuehrt():
    module = _load_module()
    db = _db_mit_r1_belegen('2032-12-19', '2036-03-01')

    assignments = module.collect_assignments(db)

    assert {a[0] for a in assignments} == {'b0', 'b1'}
    assert all(a[1] == 'tr-de-19' and a[2] == 'R1' for a in assignments)


def test_r1_sperrt_nach_der_year_spalte_nicht_nach_dem_datumspraefix():
    """Der Guard muss die persistierte `year`-Spalte prüfen,
    nicht `substr(date, 1, 4)` - die beiden können laut Schema auseinanderlaufen (kein
    CHECK erzwingt Gleichheit). b0 hat ein 2032er Datum, aber year=2033 (muss GESPERRT
    sein); b1 hat ein 2033er Datum, aber year=2032 (darf NICHT gesperrt sein)."""
    module = _load_module()
    db = _db_mit_r1_belegen('2032-06-15', '2033-06-15', jahre={0: 2033, 1: 2032})

    assignments = module.collect_assignments(db)

    assert {a[0] for a in assignments} == {'b1'}


def test_echter_schreiblauf_laesst_abgestimmtes_jahr_unangetastet(tmp_path):
    """End-to-End über run_backfill (dry_run=False): der 2033er-Beleg darf am Ende der
    echten Schreib-Pipeline weiterhin tax_rate_id IS NULL haben, der 2032er nicht."""
    module = _load_module()
    v2_path = tmp_path / 'fynestra_v2.db'
    setup = sqlite3.connect(v2_path)
    setup.executescript(_SCHEMA)
    setup.executemany(
        "INSERT INTO belegtransaktion (id, type, customer_id, date, year, ust_rate, source) "
        "VALUES (?, 'income', 'c-de', ?, ?, 0.19, 'lexoffice')",
        [('b-2033', '2033-05-01', 2033), ('b-2032', '2032-05-01', 2032)],
    )
    setup.commit()
    setup.close()

    exit_code = module.run_backfill(v2_path, dry_run=False)

    assert exit_code == 0
    check = sqlite3.connect(v2_path)
    rows = dict(check.execute('SELECT id, tax_rate_id FROM belegtransaktion').fetchall())
    check.close()
    assert rows == {'b-2033': None, 'b-2032': 'tr-de-19'}


def test_write_praedikat_enthaelt_die_jahres_sperre_als_sql_text():
    """Regressionsnetz: die Sperre muss im UPDATE-Prädikat selbst stehen, nicht nur beim
    Sammeln - prüft den tatsächlichen SQL-Text zwischen `cur = con.executemany(` und
    `changed = cur.rowcount`, nicht nur das Verhalten."""
    quelltext = SCRIPT.read_text(encoding='utf-8')
    start = quelltext.index('cur = con.executemany(')
    ende = quelltext.index('changed = cur.rowcount', start)
    update_block = quelltext[start:ende]
    assert 'year NOT IN' in update_block
    assert 'jahre_literal' in update_block
    # jahre_literal selbst muss aus der konfigurierten Jahressperre gebaut sein, keine eigene Liste.
    vorbereitung = quelltext[quelltext.index('jahre_literal ='):start]
    assert '_gesperrte_jahre()' in vorbereitung


def test_ohne_regeldatei_sind_keine_jahre_gesperrt(tmp_path, monkeypatch):
    monkeypatch.setenv("FYNESTRA_RULES_FILE", str(tmp_path / "fehlt.json"))
    module = _load_module()
    assert module._gesperrte_jahre() == ()
    db = _db_mit_r1_belegen("2033-06-15")
    assert len(module.collect_assignments(db)) == 1
    db.close()


def test_ungueltige_jahresregel_bricht_ab(tmp_path, monkeypatch):
    pfad = tmp_path / "ungueltig.json"
    pfad.write_text(json.dumps({"tax_backfill_gesperrte_jahre": ["2033"]}), encoding="utf-8")
    monkeypatch.setenv("FYNESTRA_RULES_FILE", str(pfad))
    with pytest.raises(SystemExit):
        _load_module()._gesperrte_jahre()


@pytest.mark.parametrize("datum", ["2032-05-01", "2036-05-01"])
def test_ungeklärte_shopherkunft_hat_keine_jahresausnahme(datum):
    module = _load_module()
    db = _db_mit_r1_belegen(datum)
    db.execute("UPDATE belegtransaktion SET source = 'woocommerce'")
    assert module.collect_assignments(db) == []
    db.execute("UPDATE belegtransaktion SET shipment_origin = 'DE'")
    assert len(module.collect_assignments(db)) == 1
    db.close()
