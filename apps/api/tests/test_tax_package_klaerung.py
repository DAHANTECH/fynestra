"""Nutzerentscheidungen im Steuerpaket (Migration 102, Teilauftrag 2 der Spezifikation
docs/steuerpaket/spec-übertragungsprotokoll-upload.md).

Geprüft wird: das Schema, der verlustfreie Import der Prüfstand-Blätter Klärungsbedarf und
Belegfakten (Zeilenvergleich, Idempotenz, keine Wiederbelebung), die Maske über die echte
ASGI-App mit Audit je Änderung, die Paketsperre bei OFFEN mit Versandhindernis. Nur synthetische Werte.
"""
from __future__ import annotations

import copy
import json
import sqlite3
from datetime import date
from pathlib import Path

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import _run_migrations, get_v2_db
from app.main import app
from app.repositories.tax_package_bundle_repo import prüfe_offene_punkte
from app.repositories.tax_package_klaerung_repo import (
    BELEGFAKT_KOPF,
    KLÄRUNG_KOPF,
    KlärungFehler,
    führe_import_aus,
    plane_import,
    status_lesen,
    status_text,
    zeilenvergleich,
)

DATEI = {
    'blaetter': [
        {'datei': 'STEUER_ZUSAMMENFASSUNG', 'blatt': 'Prüfstand', 'zeilen': [['Position', 'Wert']]},
        {'datei': 'STEUER_ZUSAMMENFASSUNG', 'blatt': 'Belegfakten', 'zeilen': [
            list(BELEGFAKT_KOPF),
            ['2030-05-13', 'Test GmbH', 'R-1', '119.00', 'EUR', '19.00', 'EUR', 'DE-Rechnung',
             'AAAA-0001', 'JA', 'JA, Inhaber 10.06.2030', 'Jahresabo, Netto 124,80 EUR.'],
            ['2030-05-10', 'Cloud Ltd.', 'R-2', '40.00', 'USD', None, 'USD',
             'Reverse Charge Drittland, Kz 84/85', 'AAAA-0002', 'JA', 'JA, Inhaber 10.06.2030',
             'RC-Hinweis auf der Rechnung.'],
        ]},
        {'datei': 'BELEGE_MAPPING', 'blatt': 'Klärungsbedarf', 'zeilen': [
            list(KLÄRUNG_KOPF),
            ['Ausfuhrnachweis Testkundin', 'OFFEN, KEIN VERSANDHINDERNIS',
             'Rechnung T-1 über 100,00 EUR (Kz 43).', 'Empfangsbestätigung nachreichen.'],
            ['Eigenbeleg T-2', 'ERLEDIGT 11.06.2030 (in DATEV, DATEV-ID erfasst)',
             'Korrekturbeleg zu T-1.', 'Zuordnung im DATEV-Lauf.'],
            ['Vorsteuer neu berechnet', 'ERLEDIGT 10.06.2030', 'Kz 66 neu.',
             'Absenden durch den Inhaber.'],
            ['OSS-Rechnungen', 'HINWEIS', 'Deutsche USt über OSS.', 'USt-ID hinterlegen.'],
        ]},
    ],
}
FENSTER_MAI = ('2030-05-01', '2030-06-01')


async def _db(pfad: Path) -> Path:
    async with aiosqlite.connect(pfad) as db:
        await _run_migrations(db)
    return pfad


async def _import(pfad: Path, daten: dict = DATEI) -> None:
    async with aiosqlite.connect(pfad) as db:
        plan = await plane_import(db, daten, period_year=2030, period_index=5,
                                  quelle='import:prüfstand_2030-05.json')
        await führe_import_aus(db, plan)
        await db.commit()


@pytest.fixture
async def client(tmp_path):
    pfad = await _db(tmp_path / 'v2.db')

    async def override_v2_db():
        async with aiosqlite.connect(pfad) as db:
            db.row_factory = aiosqlite.Row
            await db.execute('PRAGMA foreign_keys = ON')
            try:
                yield db
                await db.commit()
            except Exception:
                await db.rollback()
                raise

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as c:
            c.db_pfad = pfad
            yield c
    finally:
        app.dependency_overrides.clear()


def _audit(pfad: Path, entity_id: str) -> list[tuple]:
    con = sqlite3.connect(pfad)
    try:
        return con.execute(
            'SELECT action, before_json, after_json, reason FROM audit_log '
            'WHERE entity_id = ? ORDER BY rowid', (entity_id,)).fetchall()
    finally:
        con.close()


# --------------------------------------------------------------------------------------
# Schema und Statuszelle
# --------------------------------------------------------------------------------------

async def test_migration_102_legt_tabellen_mit_festem_statusvokabular_an(tmp_path):
    pfad = await _db(tmp_path / 'v2.db')
    con = sqlite3.connect(pfad)
    try:
        spalten = {r[1] for r in con.execute('PRAGMA table_info(tax_package_klaerung)')}
        assert {'punkt', 'status', 'versandhindernis', 'sachverhalt', 'nächster_schritt',
                'entschieden_am', 'quelle', 'deleted_at'} <= spalten
        spalten_b = {r[1] for r in con.execute('PRAGMA table_info(tax_package_belegfakt)')}
        assert {'beleg_id', 'einordnung', 'steuerfreigabe', 'prüfhinweis'} <= spalten_b
        with pytest.raises(sqlite3.IntegrityError):
            con.execute("INSERT INTO tax_package_klaerung (id, period_year, period_index, "
                        "position, punkt, status, quelle) VALUES ('x', 2030, 5, 1, 'P', "
                        "'GEKLÄRT', 'maske')")
        with pytest.raises(sqlite3.IntegrityError):
            con.execute("INSERT INTO tax_package_klaerung (id, period_year, period_index, "
                        "position, punkt, status, entschieden_am, quelle) VALUES ('y', 2030, 5, "
                        "1, 'P', 'ERLEDIGT', '10.06.2030', 'maske')")
    finally:
        con.close()


@pytest.mark.parametrize('zelle', [
    'OFFEN, KEIN VERSANDHINDERNIS',
    'OFFEN',
    'ERLEDIGT 11.09.2026 (in DATEV, DATEV-ID erfasst)',
    'ERLEDIGT 10.09.2026',
    'HINWEIS',
])
def test_statuszelle_wird_verlustfrei_gelesen_und_zurückgeschrieben(zelle):
    werte = status_lesen(zelle)
    assert status_text(**werte) == zelle


def test_statuszelle_setzt_versandhindernis_nur_bei_offen_ohne_gegenteil():
    assert status_lesen('OFFEN')['versandhindernis'] == 1
    assert status_lesen('OFFEN, KEIN VERSANDHINDERNIS')['versandhindernis'] == 0
    assert status_lesen('ERLEDIGT 10.09.2026')['entschieden_am'] == '2026-09-10'


@pytest.mark.parametrize('zelle', ['offen', 'ERLEDIGT am 10.09.2026', 'GEKLÄRT',
                                   'ERLEDIGT, KEIN VERSANDHINDERNIS', 'ERLEDIGT 31.02.2026', None])
def test_unlesbare_statuszelle_wird_nicht_geraten(zelle):
    with pytest.raises(KlärungFehler):
        status_lesen(zelle)


# --------------------------------------------------------------------------------------
# Import
# --------------------------------------------------------------------------------------

async def test_import_ist_zeilengleich_und_ein_zweiter_lauf_schreibt_nichts(tmp_path):
    pfad = await _db(tmp_path / 'v2.db')
    async with aiosqlite.connect(pfad) as db:
        plan = await plane_import(db, DATEI, period_year=2030, period_index=5,
                                  quelle='import:prüfstand_2030-05.json')
        assert (len(plan.klärungen_neu), len(plan.belegfakten_neu)) == (4, 2)
        assert await führe_import_aus(db, plan) == 6
        await db.commit()
        vergleich = await zeilenvergleich(db, plan)
        assert set(vergleich) == {'Klärungsbedarf', 'Belegfakten'}
        assert all(v.zeilengleich and not v.fehlend for v in vergleich.values())
        zweiter = await plane_import(db, DATEI, period_year=2030, period_index=5,
                                     quelle='import:prüfstand_2030-05.json')
    assert (zweiter.klärungen_neu, zweiter.belegfakten_neu, zweiter.abweichungen) == ([], [], [])
    assert zweiter.unverändert == 6
    con = sqlite3.connect(pfad)
    try:
        assert con.execute("SELECT COUNT(*) FROM audit_log WHERE action = 'create' AND reason = "
                           "'Import import:prüfstand_2030-05.json'").fetchone()[0] == 6
        # Die leere Steuerzelle bleibt leer statt zu einer Zeichenkette zu werden.
        assert con.execute("SELECT steuer_im_dokument FROM tax_package_belegfakt WHERE "
                           "beleg_id = 'AAAA-0002'").fetchone()[0] is None
    finally:
        con.close()


async def test_import_hält_bei_geänderter_oder_gelöschter_zeile_an(tmp_path):
    pfad = await _db(tmp_path / 'v2.db')
    await _import(pfad)
    con = sqlite3.connect(pfad)
    con.execute("UPDATE tax_package_klaerung SET sachverhalt = 'in der Maske geändert' "
                "WHERE punkt = 'OSS-Rechnungen'")
    con.execute("UPDATE tax_package_klaerung SET deleted_at = datetime('now') "
                "WHERE punkt = 'Eigenbeleg T-2'")
    con.commit()
    con.close()
    async with aiosqlite.connect(pfad) as db:
        plan = await plane_import(db, DATEI, period_year=2030, period_index=5,
                                  quelle='import:prüfstand_2030-05.json')
        assert any('OSS-Rechnungen' in a and 'sachverhalt' in a for a in plan.abweichungen)
        assert any('Eigenbeleg T-2' in a and 'nicht wiederbelebt' in a
                   for a in plan.abweichungen)
        with pytest.raises(KlärungFehler):
            await führe_import_aus(db, plan)


async def test_neuer_punkt_der_datei_kommt_nach_löschung_und_aufgerückten_zeilen_hinzu(tmp_path):
    """Die Position ist Blattlayout: rückt eine Zeile nach einer Löschung auf, ist das keine
    Abweichung, und ein neuer Punkt der Datei wird trotzdem übernommen."""
    pfad = await _db(tmp_path / 'v2.db')
    await _import(pfad)
    con = sqlite3.connect(pfad)
    con.execute("UPDATE tax_package_klaerung SET deleted_at = datetime('now') "
                "WHERE punkt = 'Eigenbeleg T-2'")
    con.commit()
    con.close()
    neu = copy.deepcopy(DATEI)
    zeilen = neu['blaetter'][2]['zeilen']
    del zeilen[2]
    zeilen.append(['Neuer Punkt', 'OFFEN', 'Neu.', 'Klären.'])
    async with aiosqlite.connect(pfad) as db:
        plan = await plane_import(db, neu, period_year=2030, period_index=5, quelle='import:x')
        assert plan.abweichungen == []
        assert [k['punkt'] for k in plan.klärungen_neu] == ['Neuer Punkt']
        await führe_import_aus(db, plan)
        await db.commit()
        vergleich = (await zeilenvergleich(db, plan))['Klärungsbedarf']
    assert vergleich.fehlend == [] and vergleich.zusätzlich == 0


async def test_zusätzliche_maskenzeilen_sind_kein_verlust_aber_nicht_zeilengleich(tmp_path):
    pfad = await _db(tmp_path / 'v2.db')
    await _import(pfad)
    async with aiosqlite.connect(pfad) as db:
        from app.repositories.tax_package_klaerung_repo import create_klärung
        await create_klärung(db, period_year=2030, period_index=5, punkt='Aus der Maske')
        await db.commit()
        plan = await plane_import(db, DATEI, period_year=2030, period_index=5, quelle='import:x')
        vergleich = (await zeilenvergleich(db, plan))['Klärungsbedarf']
    assert vergleich.fehlend == [] and vergleich.zusätzlich == 1 and not vergleich.zeilengleich


async def test_import_lehnt_falschen_kopf_zahlenzellen_und_doppelte_belege_ab(tmp_path):
    pfad = await _db(tmp_path / 'v2.db')
    kaputt_kopf = copy.deepcopy(DATEI)
    kaputt_kopf['blaetter'][2]['zeilen'][0][3] = 'Nächste Schritte'
    zahl = copy.deepcopy(DATEI)
    zahl['blaetter'][1]['zeilen'][1][3] = 119.00
    doppelt = copy.deepcopy(DATEI)
    doppelt['blaetter'][1]['zeilen'][2][8] = 'AAAA-0001'
    leer = {'blaetter': [{'blatt': 'Prüfstand', 'zeilen': []}]}
    async with aiosqlite.connect(pfad) as db:
        for daten in (kaputt_kopf, zahl, doppelt, leer):
            with pytest.raises(KlärungFehler):
                await plane_import(db, daten, period_year=2030, period_index=5, quelle='import:x')


# --------------------------------------------------------------------------------------
# Paketsperre
# --------------------------------------------------------------------------------------

async def test_sperre_zählt_nur_offen_mit_versandhindernis_im_fenster(tmp_path):
    pfad = await _db(tmp_path / 'v2.db')
    await _import(pfad)
    async with aiosqlite.connect(pfad) as db:
        befund = await prüfe_offene_punkte(db, FENSTER_MAI)
        # Import: ein OFFEN ohne Versandhindernis, zwei ERLEDIGT, ein HINWEIS - nichts sperrt.
        assert not befund.gesperrt
        await db.execute("UPDATE tax_package_klaerung SET status = 'OFFEN', "
                         "versandhindernis = 1 WHERE punkt = 'OSS-Rechnungen'")
        await db.commit()
        befund = await prüfe_offene_punkte(db, FENSTER_MAI)
        assert (befund.offen, befund.nicht_bestimmt) == (1, 0)
        assert any('05/2030' in z and 'OSS-Rechnungen' in z for z in befund.zeilen)
        # Der Grund trägt Art und Monat, damit die Oberfläche zur Maske dieses Monats führt.
        assert [(g.art, g.periode) for g in befund.gruende] == [('klärungspunkt', '2030-05')]
        # Das Quartalsfenster enthält den Mai, der Juni nicht.
        assert (await prüfe_offene_punkte(db, ('2030-04-01', '2030-07-01'))).offen == 1
        assert not (await prüfe_offene_punkte(db, ('2030-06-01', '2030-07-01'))).gesperrt
        await db.execute("UPDATE tax_package_klaerung SET deleted_at = datetime('now') "
                         "WHERE punkt = 'OSS-Rechnungen'")
        await db.commit()
        assert not (await prüfe_offene_punkte(db, FENSTER_MAI)).gesperrt


async def test_sperre_ohne_tabelle_bleibt_bei_den_bisherigen_befunden():
    db = await aiosqlite.connect(':memory:')
    try:
        from app.repositories.tax_package_klaerung_repo import sperrende_klärungen
        assert await sperrende_klärungen(db, FENSTER_MAI) == []
    finally:
        await db.close()


async def test_paketbau_antwortet_409_solange_ein_punkt_den_versand_sperrt(client):
    neu = await client.post('/api/tax-package/klaerungen', json={
        'period_year': 2030, 'period_index': 5, 'punkt': 'Nachweis fehlt'})
    assert neu.status_code == 201
    assert neu.json()['sperrt_versand'] is True
    bau = {'package_type': 'de_paket', 'period_year': 2030, 'period_kind': 'monat',
           'period_index': 5, 'confirmed': True}
    antwort = await client.post('/api/tax-package/bundle', json=bau)
    assert antwort.status_code == 409
    assert 'Nachweis fehlt' in antwort.json()['detail']
    # Auch das Quartalspaket, das den Mai enthält, ist gesperrt.
    quartal = await client.post('/api/tax-package/bundle', json={**bau, 'period_kind': 'quartal',
                                                                 'period_index': 2})
    assert quartal.status_code == 409
    erledigt = await client.patch(f'/api/tax-package/klaerungen/{neu.json()["id"]}',
                                  json={'versandhindernis': False})
    assert erledigt.json()['sperrt_versand'] is False
    async with aiosqlite.connect(client.db_pfad) as db:
        assert not (await prüfe_offene_punkte(db, FENSTER_MAI)).gesperrt


# --------------------------------------------------------------------------------------
# Maske
# --------------------------------------------------------------------------------------

async def test_maske_legt_an_schaltet_status_um_und_protokolliert_jede_änderung(client):
    await _import(client.db_pfad)
    liste = (await client.get('/api/tax-package/klaerungen', params={'period_year': 2030})).json()
    assert [k['punkt'] for k in liste['klärungen']] == [
        'Ausfuhrnachweis Testkundin', 'Eigenbeleg T-2', 'Vorsteuer neu berechnet',
        'OSS-Rechnungen']
    assert liste['klärungen'][1]['status_text'] == \
        'ERLEDIGT 11.06.2030 (in DATEV, DATEV-ID erfasst)'
    assert len(liste['belegfakten']) == 2

    neu = (await client.post('/api/tax-package/klaerungen', json={
        'period_year': 2030, 'period_index': 5, 'punkt': 'Neuer Punkt',
        'versandhindernis': False, 'sachverhalt': 'S'})).json()
    assert neu['position'] == 5 and neu['quelle'] == 'maske'

    erledigt = (await client.patch(f'/api/tax-package/klaerungen/{neu["id"]}',
                                   json={'status': 'ERLEDIGT'})).json()
    assert erledigt['entschieden_am'] == date.today().isoformat()
    wieder_offen = (await client.patch(f'/api/tax-package/klaerungen/{neu["id"]}',
                                       json={'status': 'OFFEN'})).json()
    assert wieder_offen['entschieden_am'] is None
    # Das Hindernis-Merkmal überlebt den Statuswechsel.
    assert wieder_offen['versandhindernis'] is False

    eigenbeleg = liste['klärungen'][1]
    geöffnet = (await client.patch(f'/api/tax-package/klaerungen/{eigenbeleg["id"]}',
                                   json={'status': 'OFFEN'})).json()
    assert geöffnet['status_zusatz'] == '' and geöffnet['status_text'] == \
        'OFFEN, KEIN VERSANDHINDERNIS'

    text = (await client.patch(f'/api/tax-package/klaerungen/{neu["id"]}', json={
        'nächster_schritt': 'Nachweis anfordern', 'entschieden_am': '2030-06-01'})).json()
    assert text['nächster_schritt'] == 'Nachweis anfordern'
    assert text['entschieden_am'] == '2030-06-01'

    einträge = _audit(client.db_pfad, neu['id'])
    assert [e[0] for e in einträge] == ['create', 'update', 'update', 'update']
    vorher, nachher = json.loads(einträge[1][1]), json.loads(einträge[1][2])
    assert (vorher['status'], nachher['status']) == ('OFFEN', 'ERLEDIGT')

    # Ohne echte Änderung entsteht kein Audit-Eintrag.
    await client.patch(f'/api/tax-package/klaerungen/{neu["id"]}',
                       json={'nächster_schritt': 'Nachweis anfordern'})
    assert len(_audit(client.db_pfad, neu['id'])) == 4


async def test_maske_lehnt_ungültige_eingaben_ab(client):
    neu = (await client.post('/api/tax-package/klaerungen', json={
        'period_year': 2030, 'period_index': 5, 'punkt': 'Punkt A'})).json()
    url = f'/api/tax-package/klaerungen/{neu["id"]}'
    assert (await client.patch(url, json={'quelle': 'x'})).status_code == 422
    assert (await client.patch(url, json={'punkt': None})).status_code == 422
    assert (await client.patch(url, json={'punkt': '   '})).status_code == 422
    assert (await client.patch(url, json={'status': 'GEKLÄRT'})).status_code == 422
    assert (await client.patch(url, json={'versandhindernis': None})).status_code == 422
    assert (await client.patch(url, json={'status_zusatz': 'zwei\nZeilen'})).status_code == 422
    assert (await client.post('/api/tax-package/klaerungen', json={
        'period_year': 2030, 'period_index': 13, 'punkt': 'X'})).status_code == 422
    doppelt = await client.post('/api/tax-package/klaerungen', json={
        'period_year': 2030, 'period_index': 5, 'punkt': 'Punkt A'})
    assert doppelt.status_code == 409
    zweiter = (await client.post('/api/tax-package/klaerungen', json={
        'period_year': 2030, 'period_index': 5, 'punkt': 'Punkt B'})).json()
    umbenannt = await client.patch(f'/api/tax-package/klaerungen/{zweiter["id"]}',
                                   json={'punkt': 'Punkt A'})
    assert umbenannt.status_code == 409
    assert (await client.patch('/api/tax-package/klaerungen/tpk-unbekannt',
                               json={'punkt': 'X'})).status_code == 404


async def test_gleicher_punkt_in_zerlegter_schreibweise_ist_derselbe_punkt(client):
    import unicodedata
    zerlegt = unicodedata.normalize('NFD', 'Prüfung nötig')
    assert zerlegt != 'Prüfung nötig'
    erst = await client.post('/api/tax-package/klaerungen', json={
        'period_year': 2030, 'period_index': 5, 'punkt': zerlegt})
    assert erst.status_code == 201 and erst.json()['punkt'] == 'Prüfung nötig'
    zweit = await client.post('/api/tax-package/klaerungen', json={
        'period_year': 2030, 'period_index': 5, 'punkt': 'Prüfung nötig'})
    assert zweit.status_code == 409


async def test_neuer_punkt_als_erledigt_bekommt_das_heutige_datum(client):
    antwort = (await client.post('/api/tax-package/klaerungen', json={
        'period_year': 2030, 'period_index': 5, 'punkt': 'Schon erledigt',
        'status': 'ERLEDIGT'})).json()
    assert antwort['entschieden_am'] == date.today().isoformat()
    assert antwort['sperrt_versand'] is False


async def test_weiche_löschung_blendet_aus_protokolliert_und_gibt_den_namen_frei(client):
    neu = (await client.post('/api/tax-package/klaerungen', json={
        'period_year': 2030, 'period_index': 5, 'punkt': 'Punkt A'})).json()
    url = f'/api/tax-package/klaerungen/{neu["id"]}'
    assert (await client.delete(url)).status_code == 204
    liste = (await client.get('/api/tax-package/klaerungen', params={'period_year': 2030})).json()
    assert liste['klärungen'] == []
    assert (await client.patch(url, json={'punkt': 'X'})).status_code == 404
    assert (await client.delete(url)).status_code == 404
    assert [e[0] for e in _audit(client.db_pfad, neu['id'])] == ['create', 'tombstone']
    con = sqlite3.connect(client.db_pfad)
    try:
        assert con.execute('SELECT deleted_at IS NOT NULL FROM tax_package_klaerung WHERE id = ?',
                           (neu['id'],)).fetchone()[0] == 1
    finally:
        con.close()
    wieder = await client.post('/api/tax-package/klaerungen', json={
        'period_year': 2030, 'period_index': 5, 'punkt': 'Punkt A'})
    assert wieder.status_code == 201


async def test_belegfakt_nur_die_owner_felder_sind_bearbeitbar(client):
    await _import(client.db_pfad)
    liste = (await client.get('/api/tax-package/klaerungen', params={'period_year': 2030})).json()
    fakt = liste['belegfakten'][0]
    url = f'/api/tax-package/belegfakten/{fakt["id"]}'
    assert (await client.patch(url, json={'brutto': '1.00'})).status_code == 422
    assert (await client.patch(url, json={'einordnung': None})).status_code == 422
    antwort = await client.patch(url, json={'prüfhinweis': 'Neu geprüft.'})
    assert antwort.status_code == 200 and antwort.json()['prüfhinweis'] == 'Neu geprüft.'
    einträge = _audit(client.db_pfad, fakt['id'])
    assert [e[0] for e in einträge] == ['create', 'update']
    assert json.loads(einträge[1][2])['prüfhinweis'] == 'Neu geprüft.'
    assert (await client.patch('/api/tax-package/belegfakten/tpb-x',
                               json={'einordnung': 'X'})).status_code == 404
