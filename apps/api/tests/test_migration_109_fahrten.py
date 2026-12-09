import sqlite3
from pathlib import Path

import pytest
from app.core.database import _parse_sql_statements

MIGRATION = Path(__file__).parents[1] / 'migrations' / '109_fahrten_tankbuchungen.sql'


@pytest.fixture
def db():
    with sqlite3.connect(':memory:') as conn:
        conn.execute('PRAGMA foreign_keys = ON')
        conn.execute('CREATE TABLE bank_transaction (id TEXT PRIMARY KEY)')
        for statement in _parse_sql_statements(MIGRATION.read_text()):
            conn.execute(statement)
        yield conn


def test_frische_datenbank_und_wiederholung(db):
    db.executescript(MIGRATION.read_text())
    tabellen = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert tabellen == {'fahrt', 'tankbuchung', 'bank_transaction'}


@pytest.mark.parametrize('feld,wert', [('km', -1), ('km', 5000), ('betrieblich', 2), ('datum', 'kein Datum'), ('abfahrt', '12:78'), ('quelle', 'extern')])
def test_fahrt_checks(db, feld, wert):
    daten = dict(id='f', datum='2026-02-03', km=10, betrieblich=1, **{})
    daten[feld] = wert
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(f'INSERT INTO fahrt ({", ".join(daten)}) VALUES ({", ".join("?" for _ in daten)})', tuple(daten.values()))


@pytest.mark.parametrize('zusatz', ["betrag=-1", "klassifikation='unbekannt'", 'erledigt=2', "quelle='extern'", "klassifikation='betrieblich', erledigt=1"])
def test_tank_checks(db, zusatz):
    db.execute("INSERT INTO tankbuchung (id,datum,betrag,quelle) VALUES ('t','2026-02-03',42,'csv')")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(f"UPDATE tankbuchung SET {zusatz} WHERE id='t'")


def test_bank_unique_und_fremdschluessel(db):
    db.execute("INSERT INTO bank_transaction VALUES ('b')")
    db.execute("INSERT INTO tankbuchung (id,datum,betrag,quelle,bank_transaction_id) VALUES ('t','2026-02-03',42,'bank','b')")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO tankbuchung (id,datum,betrag,quelle,bank_transaction_id) VALUES ('u','2026-02-03',42,'bank','b')")
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("UPDATE tankbuchung SET bestaetigte_fahrt_id='fehlt'")


def test_delete_set_null_und_aenderung_verwirft_bestaetigung(db):
    db.execute("INSERT INTO fahrt (id,datum,km,betrieblich) VALUES ('f','2026-02-03',10,1)")
    db.execute("INSERT INTO tankbuchung (id,datum,betrag,quelle,bestaetigte_fahrt_id) VALUES ('t','2026-02-03',42,'csv','f')")
    db.execute("DELETE FROM fahrt WHERE id='f'")
    assert db.execute('SELECT bestaetigte_fahrt_id FROM tankbuchung').fetchone()[0] is None
    db.execute("INSERT INTO fahrt (id,datum,km,betrieblich) VALUES ('f','2026-02-03',10,1)")
    db.execute("UPDATE tankbuchung SET bestaetigte_fahrt_id='f', klassifikation='betrieblich', erledigt=1")
    db.execute("UPDATE fahrt SET km=20 WHERE id='f'")
    assert db.execute('SELECT bestaetigte_fahrt_id, erledigt FROM tankbuchung').fetchone() == (None, 0)
