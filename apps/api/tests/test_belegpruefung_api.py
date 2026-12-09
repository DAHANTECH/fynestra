"""Schnittstellen-Tests des Moduls Belegprüfung gegen eine Temp-Datenbank."""
import json
from pathlib import Path

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

from app.core.database import get_v2_db
from app.main import app

MIGRATION = Path(__file__).resolve().parents[1] / 'migrations' / '097_beleg_pruefung.sql'

GUID_A = 'AAAAAAAA-0000-0000-0000-000000000001'
GUID_B = 'BBBBBBBB-0000-0000-0000-000000000002'
GUID_FREMD = 'CCCCCCCC-0000-0000-0000-000000000003'
# Jeder Fall bekommt EIGENE Belege, ausser dort, wo die Ueberschneidung der
# Prueflingszweck ist (F-UEBER). Sonst loest die Rollenstreit-Pruefung in Tests
# aus, die etwas ganz anderes pruefen wollen.
GUID_C = 'DDDDDDDD-0000-0000-0000-000000000004'
GUID_D = 'EEEEEEEE-0000-0000-0000-000000000005'
GUID_E = 'FFFFFFFF-0000-0000-0000-000000000006'
GUID_F = '11111111-0000-0000-0000-000000000007'
GUID_G = '22222222-0000-0000-0000-000000000008'


async def _db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(MIGRATION.read_text(encoding='utf-8'))

    await db.execute(
        """INSERT INTO beleg_pruefung_fall
           (id, art, beleg_ids_json, dateien_json, frage, optionen_json,
            periode_von, periode_bis, status, vollziehbar)
           VALUES ('F-EINIG', 'dublette', ?, '[]', 'Dubletten?', '[]',
                   '2026-06', '2026-06', 'entschieden', 1)""",
        (json.dumps([GUID_A, GUID_B]),),
    )
    await db.execute(
        """INSERT INTO beleg_pruefung_entscheidung
           (fall_id, ergebnis, antwort_text, behalten_id, entfernen_ids_json, herkunft)
           VALUES ('F-EINIG', 'entfernen', 'Dublette(n) löschen (Empfehlung)', ?, ?, 'import')""",
        (GUID_B, json.dumps([GUID_A])),
    )
    # Ein Fall, dessen zwei Quellstände einander widersprechen: genau die Lage,
    # in der die Übernahme bewusst KEINE Entscheidung geschrieben hat.
    await db.execute(
        """INSERT INTO beleg_pruefung_fall
           (id, art, beleg_ids_json, dateien_json, frage, optionen_json,
            periode_von, periode_bis, status, vollziehbar)
           VALUES ('F-STREIT', 'dublette', ?, '[]', 'Dubletten?', '[]',
                   '2025-08', '2026-07', 'konflikt', 1)""",
        (json.dumps([GUID_C, GUID_D]),),
    )
    for datei, keeper, weg in (('a.json', GUID_D, GUID_C), ('b.json', GUID_C, GUID_D)):
        await db.execute(
            """INSERT INTO beleg_pruefung_quelle
               (fall_id, quelldatei, quell_gruppen_id, quell_antwort, ergebnis,
                behalten_id, entfernen_ids_json)
               VALUES ('F-STREIT', ?, 'D01', 'Dublette(n) löschen (Empfehlung)',
                       'entfernen', ?, ?)""",
            (datei, keeper, json.dumps([weg])),
        )
    await db.execute(
        """INSERT INTO beleg_pruefung_fall
           (id, art, beleg_ids_json, dateien_json, frage, optionen_json,
            periode_von, periode_bis, status, vollziehbar)
           VALUES ('F-FACH', 'fachlich', '[]', '[\"db.pdf\"]', 'Bahnticket oder andere Leistung?',
                   '[\"Bahnticket - 7%\"]', '2026-06', '2026-06', 'offen', 0)"""
    )
    await db.execute(
        """INSERT INTO beleg_pruefung_fall
           (id, art, beleg_ids_json, dateien_json, frage, optionen_json,
            periode_von, periode_bis, status, vollziehbar, gruppe_vollstaendig)
           VALUES ('F-TEIL', 'dublette', ?, '[]', 'Dubletten?', '[]',
                   '2026-05', '2026-05', 'offen', 1, 0)""",
        (json.dumps([GUID_E, GUID_F]),),
    )
    # Ueberlappt bewusst mit F-EINIG ueber GUID_A - Grundlage der Rollenstreit-Tests.
    await db.execute(
        """INSERT INTO beleg_pruefung_fall
           (id, art, beleg_ids_json, dateien_json, frage, optionen_json,
            periode_von, periode_bis, status, vollziehbar)
           VALUES ('F-UEBER', 'dublette', ?, '[]', 'Dubletten?', '[]',
                   '2026-04', '2026-04', 'offen', 1)""",
        (json.dumps([GUID_A, GUID_G]),),
    )
    # Gebuchter Beleg: die Quelle meldet ihn als nicht loeschbar (Freitext).
    await db.execute(
        """INSERT INTO beleg_pruefung_fall
           (id, art, beleg_ids_json, dateien_json, frage, optionen_json,
            periode_von, periode_bis, status, vollziehbar, hinweis)
           VALUES ('F-GEBUCHT', 'dublette', ?, '[]', 'Dubletten?', '[]',
                   '2026-03', '2026-03', 'offen', 1,
                   'gebucht - nicht löschbar, Partner prüfen')""",
        (json.dumps([GUID_C, GUID_D]),),
    )
    await db.commit()
    return db


@pytest.fixture
async def klient():
    db = await _db()
    app.dependency_overrides[get_v2_db] = lambda: db
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as c:
        yield c
    app.dependency_overrides.clear()
    await db.close()


class TestWarteschlange:
    async def test_konflikte_stehen_oben(self, klient):
        """Sie tragen das grösste Risiko und dürfen nicht untergehen."""
        antwort = await klient.get('/api/belegpruefung/faelle')
        assert antwort.status_code == 200
        assert [f['id'] for f in antwort.json()][0] == 'F-STREIT'

    async def test_konfliktfall_traegt_keine_entscheidung(self, klient):
        fall = (await klient.get('/api/belegpruefung/faelle/F-STREIT')).json()
        assert fall['status'] == 'konflikt'
        assert fall['ergebnis'] is None

    async def test_konfliktfall_zeigt_beide_quellstaende(self, klient):
        """Ohne sie wäre nicht erkennbar, worin der Widerspruch besteht."""
        fall = (await klient.get('/api/belegpruefung/faelle/F-STREIT')).json()
        keeper = {s['behalten_id'] for s in fall['quellstaende']}
        assert keeper == {GUID_C, GUID_D}

    async def test_mehrmonats_fall_wird_in_jedem_monat_gefunden(self, klient):
        """Ein Gleichheitstest auf den Anfangsmonat würde ihn unterschlagen."""
        antwort = await klient.get('/api/belegpruefung/faelle', params={'periode': '2026-02'})
        assert [f['id'] for f in antwort.json()] == ['F-STREIT']

    async def test_unbekannter_fall_ergibt_404(self, klient):
        assert (await klient.get('/api/belegpruefung/faelle/gibtsnicht')).status_code == 404

    async def test_fortschritt_zaehlt_offene_und_erledigte(self, klient):
        zahlen = (await klient.get('/api/belegpruefung/fortschritt')).json()
        # 6 statt 5: F-GEBUCHT ist als Fixture dazugekommen (offen, nicht loeschbar).
        assert zahlen == {'gesamt': 6, 'erledigt': 1, 'offen': 5, 'konflikt': 1, 'vertagt': 0}


class TestEntscheiden:
    async def test_konflikt_wird_durch_entscheidung_aufgeloest(self, klient):
        antwort = await klient.put('/api/belegpruefung/faelle/F-STREIT/entscheidung', json={
            'ergebnis': 'entfernen', 'behalten_id': GUID_C, 'entfernen_ids': [GUID_D],
            'notiz': 'Original ist C.',
        })
        assert antwort.status_code == 200
        fall = antwort.json()
        assert fall['status'] == 'entschieden'
        assert fall['herkunft'] == 'fynestra'
        assert fall['behalten_id'] == GUID_C

    async def test_fremder_beleg_wird_abgewiesen(self, klient):
        """Sonst entstünde ein Auftrag über Belege, die nicht zum Fall gehören."""
        antwort = await klient.put('/api/belegpruefung/faelle/F-EINIG/entscheidung', json={
            'ergebnis': 'entfernen', 'behalten_id': GUID_A, 'entfernen_ids': [GUID_FREMD],
        })
        assert antwort.status_code == 422

    async def test_keeper_darf_nicht_gleichzeitig_weg_sollen(self, klient):
        antwort = await klient.put('/api/belegpruefung/faelle/F-EINIG/entscheidung', json={
            'ergebnis': 'entfernen', 'behalten_id': GUID_A, 'entfernen_ids': [GUID_A],
        })
        assert antwort.status_code == 422

    async def test_entfernen_ohne_keeper_wird_abgewiesen(self, klient):
        antwort = await klient.put('/api/belegpruefung/faelle/F-EINIG/entscheidung', json={
            'ergebnis': 'entfernen', 'entfernen_ids': [GUID_A],
        })
        assert antwort.status_code == 422

    async def test_alle_behalten_mit_entfernen_liste_wird_abgewiesen(self, klient):
        antwort = await klient.put('/api/belegpruefung/faelle/F-EINIG/entscheidung', json={
            'ergebnis': 'alle_behalten', 'entfernen_ids': [GUID_A],
        })
        assert antwort.status_code == 422

    async def test_sonstiges_ohne_wortlaut_wird_abgewiesen(self, klient):
        """Bei 'sonstiges' trägt allein der Wortlaut die Bedeutung."""
        antwort = await klient.put('/api/belegpruefung/faelle/F-EINIG/entscheidung', json={
            'ergebnis': 'sonstiges', 'antwort_text': '  ',
        })
        assert antwort.status_code == 422

    async def test_komplett_entfernen_verlangt_die_ganze_gruppe(self, klient):
        """Eine Teilmenge wäre ein stillschweigend engerer Auftrag."""
        antwort = await klient.put('/api/belegpruefung/faelle/F-EINIG/entscheidung', json={
            'ergebnis': 'komplett_entfernen', 'entfernen_ids': [GUID_A],
        })
        assert antwort.status_code == 422

    async def test_komplett_entfernen_bei_fall_ohne_belege_wird_abgewiesen(self, klient):
        """Bei einem fachlichen Fall sind beide Mengen leer - der Gleichheitstest
        allein bestuende trivial und es entstuende ein Auftrag ohne Zielbeleg."""
        antwort = await klient.put('/api/belegpruefung/faelle/F-FACH/entscheidung', json={
            'ergebnis': 'komplett_entfernen', 'entfernen_ids': [],
        })
        assert antwort.status_code == 422

    async def test_komplett_entfernen_mit_allen_belegen_geht_durch(self, klient):
        antwort = await klient.put('/api/belegpruefung/faelle/F-EINIG/entscheidung', json={
            'ergebnis': 'komplett_entfernen', 'entfernen_ids': [GUID_A, GUID_B],
        })
        assert antwort.status_code == 200

    async def test_vertagt_mit_zielbelegen_wird_abgewiesen(self, klient):
        """Sonst bliebe ein Auftrag zurück, den niemand getroffen hat."""
        antwort = await klient.put('/api/belegpruefung/faelle/F-EINIG/entscheidung', json={
            'ergebnis': 'vertagt', 'entfernen_ids': [GUID_A],
        })
        assert antwort.status_code == 422

    async def test_sonstiges_mit_zielbelegen_wird_abgewiesen(self, klient):
        antwort = await klient.put('/api/belegpruefung/faelle/F-EINIG/entscheidung', json={
            'ergebnis': 'sonstiges', 'antwort_text': 'Anderer Fall',
            'entfernen_ids': [GUID_A],
        })
        assert antwort.status_code == 422

    async def test_entscheiden_setzt_den_grabstein(self, klient):
        """Er schützt den Fall dauerhaft vor einem erneuten Übernahmelauf."""
        fall = (await klient.put('/api/belegpruefung/faelle/F-EINIG/entscheidung', json={
            'ergebnis': 'alle_behalten',
        })).json()
        assert fall['von_mensch'] is True

    async def test_unbekanntes_ergebnis_wird_abgewiesen(self, klient):
        antwort = await klient.put('/api/belegpruefung/faelle/F-EINIG/entscheidung', json={
            'ergebnis': 'irgendwas',
        })
        assert antwort.status_code == 422

    async def test_vertagen_setzt_eigenen_status(self, klient):
        """'weiss ich nicht' darf weder falsch entscheiden noch blockieren."""
        fall = (await klient.put('/api/belegpruefung/faelle/F-EINIG/entscheidung', json={
            'ergebnis': 'vertagt',
        })).json()
        assert fall['status'] == 'vertagt'
        assert fall['behalten_id'] is None


class TestRollenstreitBeimEntscheiden:
    """Zwei ueberlappende Faelle duerfen nicht gegensaetzlich entschieden werden.

    F-EINIG und F-STREIT teilen sich GUID_A und GUID_B. F-EINIG traegt bereits
    'entferne A, behalte B'.
    """

    async def test_gegenteilige_rolle_in_anderem_fall_wird_abgewiesen(self, klient):
        """F-EINIG entfernt GUID_A. F-UEBER darf ihn nicht behalten wollen."""
        antwort = await klient.put('/api/belegpruefung/faelle/F-UEBER/entscheidung', json={
            'ergebnis': 'entfernen', 'behalten_id': GUID_A, 'entfernen_ids': [GUID_G],
        })
        assert antwort.status_code == 422
        assert 'anderen Fall' in antwort.json()['detail']

    async def test_alle_behalten_kollidiert_mit_fremdem_entfernen(self, klient):
        """'alle behalten' schuetzt jeden Beleg der Gruppe, auch GUID_A."""
        antwort = await klient.put('/api/belegpruefung/faelle/F-UEBER/entscheidung', json={
            'ergebnis': 'alle_behalten',
        })
        assert antwort.status_code == 422

    async def test_gleichgerichtete_entscheidung_geht_durch(self, klient):
        """GUID_A auch hier entfernen ist kein Widerspruch."""
        antwort = await klient.put('/api/belegpruefung/faelle/F-UEBER/entscheidung', json={
            'ergebnis': 'entfernen', 'behalten_id': GUID_G, 'entfernen_ids': [GUID_A],
        })
        assert antwort.status_code == 200


class TestUnvollstaendigeGruppe:
    async def test_entfernen_auf_unvollstaendiger_gruppe_wird_abgewiesen(self, klient):
        """Der unbekannte Keeper bliebe stehen, obwohl nie ueber ihn entschieden wurde."""
        antwort = await klient.put('/api/belegpruefung/faelle/F-TEIL/entscheidung', json={
            'ergebnis': 'entfernen', 'behalten_id': GUID_E, 'entfernen_ids': [GUID_F],
        })
        assert antwort.status_code == 422

    async def test_alle_behalten_bleibt_erlaubt(self, klient):
        """Nicht destruktiv - das darf auch auf einer Teilmenge entschieden werden."""
        antwort = await klient.put('/api/belegpruefung/faelle/F-TEIL/entscheidung', json={
            'ergebnis': 'alle_behalten',
        })
        assert antwort.status_code == 200


class TestZuruecknehmen:
    async def test_widerspruch_lebt_beim_zuruecknehmen_wieder_auf(self, klient):
        """Sonst sähe der Fall nach einmaligem Zurücknehmen harmlos aus."""
        gesetzt = await klient.put('/api/belegpruefung/faelle/F-STREIT/entscheidung', json={
            'ergebnis': 'entfernen', 'behalten_id': GUID_C, 'entfernen_ids': [GUID_D],
        })
        # Der PUT MUSS durchgehen - sonst prueft der DELETE unten nur, dass ein
        # ohnehin schon strittiger Fall strittig bleibt, und waere falsch gruen.
        assert gesetzt.status_code == 200
        assert gesetzt.json()['status'] == 'entschieden'
        fall = (await klient.delete('/api/belegpruefung/faelle/F-STREIT/entscheidung')).json()
        assert fall['status'] == 'konflikt'
        assert fall['ergebnis'] is None

    async def test_einiger_fall_wird_wieder_offen(self, klient):
        fall = (await klient.delete('/api/belegpruefung/faelle/F-EINIG/entscheidung')).json()
        assert fall['status'] == 'offen'
        assert fall['ergebnis'] is None

    async def test_direktes_zuruecknehmen_setzt_den_grabstein(self, klient):
        """F-EINIG trägt eine ÜBERNOMMENE Entscheidung; hier lief nie ein PUT.

        Ohne diesen Grabstein hielte der nächste Übernahmelauf den Fall für
        unberührt und schriebe genau die Entscheidung zurück, die der Mensch
        gerade verworfen hat.
        """
        fall = (await klient.delete('/api/belegpruefung/faelle/F-EINIG/entscheidung')).json()
        assert fall['von_mensch'] is True

    async def test_grabstein_ueberlebt_das_zuruecknehmen(self, klient):
        """Sonst könnte ein erneuter Übernahmelauf die verworfene Entscheidung
        wiederbeleben - die Entscheidungszeile ist dann ja weg."""
        await klient.put('/api/belegpruefung/faelle/F-EINIG/entscheidung',
                         json={'ergebnis': 'alle_behalten'})
        fall = (await klient.delete('/api/belegpruefung/faelle/F-EINIG/entscheidung')).json()
        assert fall['ergebnis'] is None
        assert fall['von_mensch'] is True

    async def test_zuruecknehmen_bei_unbekanntem_fall_ergibt_404(self, klient):
        antwort = await klient.delete('/api/belegpruefung/faelle/gibtsnicht/entscheidung')
        assert antwort.status_code == 404


MIGRATION_DATEV_BACKUP = Path(__file__).resolve().parents[1] / 'migrations' / '078_datev_backup_truth_layer.sql'


async def _db_mit_anzeige() -> aiosqlite.Connection:
    """Wie `_db()`, aber zusätzlich mit `datev_document_export_row` befüllt -
    für die Anreicherungs-Tests. Getrennt von `_db()`, damit die übrigen
    Tests (Migration 097 allein) weiterhin genau den Stand prüfen, den eine
    DB OHNE die DATEV-Backup-Importkette hat (siehe
    test_anreicherung_bleibt_leer_ohne_tabelle unten)."""
    db = await _db()
    await db.executescript(MIGRATION_DATEV_BACKUP.read_text(encoding='utf-8'))
    await db.execute(
        """INSERT INTO datev_import_source
           (id, source_path, source_name, source_kind, file_sha256, confidence, import_status)
           VALUES ('S-1', '/tmp/export.csv', 'Test-Export', 'belegexport_csv', 'x', 'high', 'imported')"""
    )
    await db.execute(
        """INSERT INTO datev_document_export_row (id, source_id, row_no, beleg_id, partner_name, amount)
           VALUES ('R-1', 'S-1', 1, ?, 'DHL', 30.00)""",
        (GUID_A,),
    )
    await db.commit()
    return db


class TestBelegAnzeige:
    """Fälle mit gleichem Status brauchen unterscheidbare Beleginformationen.
    `beleg_anzeige` reichert
    jeden Fall mit Name+Betrag aus der bereits vorhandenen DATEV-Backup-
    Importkette an (datev_document_export_row), OHNE eine externe Datei zur
    Laufzeit zu lesen."""

    async def test_bekannte_guid_traegt_name_und_betrag(self):
        db = await _db_mit_anzeige()
        app.dependency_overrides[get_v2_db] = lambda: db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
                fall = (await klient.get('/api/belegpruefung/faelle/F-EINIG')).json()
        finally:
            app.dependency_overrides.clear()
            await db.close()
        eintrag = next(e for e in fall['beleg_anzeige'] if e['guid'] == GUID_A)
        assert eintrag == {'guid': GUID_A, 'name': 'DHL', 'betrag': 30.00}

    async def test_unbekannte_guid_bleibt_ehrlich_leer(self):
        """GUID_B ist real (Teil von F-EINIG), aber nicht in
        datev_document_export_row - None heisst "nicht gefunden", nicht
        "Beleg existiert nicht"."""
        db = await _db_mit_anzeige()
        app.dependency_overrides[get_v2_db] = lambda: db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
                fall = (await klient.get('/api/belegpruefung/faelle/F-EINIG')).json()
        finally:
            app.dependency_overrides.clear()
            await db.close()
        eintrag = next(e for e in fall['beleg_anzeige'] if e['guid'] == GUID_B)
        assert eintrag == {'guid': GUID_B, 'name': None, 'betrag': None}

    async def test_gleiche_guid_mit_zwei_daten_liefert_das_erste_datum(self):
        """Das Datum bestimmt seit Fachregel D5 den Fall-Monat - gewänne
        hier stattdessen die zuletzt gelesene Zeile, entschiede die
        Zeilenreihenfolge von SQLite über den Monat statt die fachliche Regel
        'frühestes gewinnt'. Das spätere Datum steht bewusst ZUERST in der
        Tabelle, damit "letzter gewinnt" ein anderes Ergebnis liefern würde."""
        from app.services.beleg_pruefung_anreicherung import lade_beleg_anzeige

        guid = '99999999-0000-0000-0000-000000000015'
        db = await _db()
        await db.executescript(MIGRATION_DATEV_BACKUP.read_text(encoding='utf-8'))
        await db.execute(
            """INSERT INTO datev_import_source
               (id, source_path, source_name, source_kind, file_sha256, confidence, import_status)
               VALUES ('S-DUB', '/tmp/dub-export.csv', 'Dub-Export', 'belegexport_csv', 'x', 'high', 'imported')"""
        )
        for row_no, datum in ((1, '2025-09-20'), (2, '2025-06-10')):
            await db.execute(
                """INSERT INTO datev_document_export_row (id, source_id, row_no, beleg_id, invoice_date)
                   VALUES (?, 'S-DUB', ?, ?, ?)""",
                (f'R-DUB-{row_no}', row_no, guid, datum),
            )
        await db.commit()
        try:
            anzeige = await lade_beleg_anzeige(db)
        finally:
            await db.close()
        assert anzeige[guid].datum == '2025-06-10'

    async def test_gleiche_guid_liefert_dasselbe_datum_bei_vertauschter_reihenfolge(self):
        """Zweiter Lauf mit vertauschter Einfügereihenfolge und demselben
        erwarteten Ergebnis wie im vorigen Test - erst das belegt, dass das
        Datum wirklich deterministisch ist und nicht zufällig von der
        Lesereihenfolge der Zeilen abhängt."""
        from app.services.beleg_pruefung_anreicherung import lade_beleg_anzeige

        guid = 'AAAAAAAA-1111-0000-0000-000000000016'
        db = await _db()
        await db.executescript(MIGRATION_DATEV_BACKUP.read_text(encoding='utf-8'))
        await db.execute(
            """INSERT INTO datev_import_source
               (id, source_path, source_name, source_kind, file_sha256, confidence, import_status)
               VALUES ('S-DUB2', '/tmp/dub2-export.csv', 'Dub2-Export', 'belegexport_csv', 'x', 'high', 'imported')"""
        )
        for row_no, datum in ((1, '2025-06-10'), (2, '2025-09-20')):
            await db.execute(
                """INSERT INTO datev_document_export_row (id, source_id, row_no, beleg_id, invoice_date)
                   VALUES (?, 'S-DUB2', ?, ?, ?)""",
                (f'R-DUB2-{row_no}', row_no, guid, datum),
            )
        await db.commit()
        try:
            anzeige = await lade_beleg_anzeige(db)
        finally:
            await db.close()
        assert anzeige[guid].datum == '2025-06-10'

    async def test_anreicherung_bleibt_leer_ohne_tabelle(self, klient):
        """`klient` nutzt `_db()` OHNE Migration 078 - dieselbe Lage wie eine
        Demo-/Test-DB, die nur bis 097 reicht. Die Route darf dabei NICHT mit
        500 abbrechen, sondern liefert `beleg_anzeige` mit leeren Einträgen."""
        fall = (await klient.get('/api/belegpruefung/faelle/F-EINIG')).json()
        assert fall['beleg_anzeige'] == [
            {'guid': GUID_A, 'name': None, 'betrag': None},
            {'guid': GUID_B, 'name': None, 'betrag': None},
        ]


class TestFallMonat:
    """`monat` ist der einzige belastbare Zeitbezug eines Falls: `periode_von`
    trägt nur den Prüfzeitraum des Laufs, nicht das tatsächliche Belegdatum. Geprüft wird
    hier ausschließlich über den echten Endpunkt `GET /api/belegpruefung/faelle`,
    nicht über `fall_monat` direkt."""

    async def test_ein_datiertes_beleg_liefert_seinen_monat(self):
        """Grundfall: eine einzelne GUID mit bekanntem Rechnungsdatum muss
        genau dessen Monat als `monat` zeigen."""
        guid = '33333333-0000-0000-0000-000000000020'
        db = await _db_mit_anzeige()
        await db.execute(
            """INSERT INTO beleg_pruefung_fall
               (id, art, beleg_ids_json, dateien_json, frage, optionen_json,
                periode_von, periode_bis, status, vollziehbar)
               VALUES ('F-MONAT-EIN', 'dublette', ?, '[]', 'Dubletten?', '[]',
                       '2025-08', '2025-08', 'offen', 1)""",
            (json.dumps([guid]),),
        )
        await db.execute(
            """INSERT INTO datev_import_source
               (id, source_path, source_name, source_kind, file_sha256, confidence, import_status)
               VALUES ('S-MONAT-EIN', '/tmp/monat-ein.csv', 'Monat-Ein-Export', 'belegexport_csv', 'x', 'high', 'imported')"""
        )
        await db.execute(
            """INSERT INTO datev_document_export_row (id, source_id, row_no, beleg_id, invoice_date)
               VALUES ('R-MONAT-EIN', 'S-MONAT-EIN', 1, ?, '2025-03-15')""",
            (guid,),
        )
        await db.commit()
        app.dependency_overrides[get_v2_db] = lambda: db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
                faelle = (await klient.get('/api/belegpruefung/faelle')).json()
        finally:
            app.dependency_overrides.clear()
            await db.close()
        fall = next(f for f in faelle if f['id'] == 'F-MONAT-EIN')
        assert fall['monat'] == '2025-03'

    async def test_fall_mit_zwei_monaten_zeigt_den_frueheren(self):
        """Fachregel D5: bei einem Widerspruchsfall gibt es keinen
        behaltenen Beleg, dessen Datum man nehmen könnte - deshalb gewinnt das
        FRÜHESTE Datum der Gruppe, nicht ein beliebiger Beleg."""
        guid_neu = '44444444-0000-0000-0000-000000000021'
        guid_alt = '55555555-0000-0000-0000-000000000022'
        db = await _db_mit_anzeige()
        await db.execute(
            """INSERT INTO beleg_pruefung_fall
               (id, art, beleg_ids_json, dateien_json, frage, optionen_json,
                periode_von, periode_bis, status, vollziehbar)
               VALUES ('F-MONAT-ZWEI', 'dublette', ?, '[]', 'Dubletten?', '[]',
                       '2025-08', '2025-08', 'offen', 1)""",
            (json.dumps([guid_neu, guid_alt]),),
        )
        await db.execute(
            """INSERT INTO datev_import_source
               (id, source_path, source_name, source_kind, file_sha256, confidence, import_status)
               VALUES ('S-MONAT-ZWEI', '/tmp/monat-zwei.csv', 'Monat-Zwei-Export', 'belegexport_csv', 'x', 'high', 'imported')"""
        )
        for row_no, guid, datum in ((1, guid_neu, '2025-05-10'), (2, guid_alt, '2025-02-20')):
            await db.execute(
                """INSERT INTO datev_document_export_row (id, source_id, row_no, beleg_id, invoice_date)
                   VALUES (?, 'S-MONAT-ZWEI', ?, ?, ?)""",
                (f'R-MONAT-ZWEI-{row_no}', row_no, guid, datum),
            )
        await db.commit()
        app.dependency_overrides[get_v2_db] = lambda: db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
                faelle = (await klient.get('/api/belegpruefung/faelle')).json()
        finally:
            app.dependency_overrides.clear()
            await db.close()
        fall = next(f for f in faelle if f['id'] == 'F-MONAT-ZWEI')
        assert fall['monat'] == '2025-02'

    async def test_fall_ohne_bekannte_belegzeile_liefert_monat_null(self):
        """Fehlt jede GUID des Falls in `datev_document_export_row`, darf
        `monat` weder ein leerer String noch ein geratener Wert sein - nur
        `null` ist ehrlich."""
        guid = '66666666-0000-0000-0000-000000000023'
        db = await _db_mit_anzeige()
        await db.execute(
            """INSERT INTO beleg_pruefung_fall
               (id, art, beleg_ids_json, dateien_json, frage, optionen_json,
                periode_von, periode_bis, status, vollziehbar)
               VALUES ('F-MONAT-FEHLT', 'dublette', ?, '[]', 'Dubletten?', '[]',
                       '2025-08', '2025-08', 'offen', 1)""",
            (json.dumps([guid]),),
        )
        await db.commit()
        app.dependency_overrides[get_v2_db] = lambda: db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
                faelle = (await klient.get('/api/belegpruefung/faelle')).json()
        finally:
            app.dependency_overrides.clear()
            await db.close()
        fall = next(f for f in faelle if f['id'] == 'F-MONAT-FEHLT')
        assert fall['monat'] is None

    async def test_monat_folgt_dem_belegdatum_nicht_der_periode_von(self):
        """⛔ Wichtigster Fall: `periode_von` trägt nur den Prüfzeitraum des
        Laufs, nicht den
        Zeitbezug des Belegs. Weicht das Rechnungsdatum vom Lauf-Zeitraum ab,
        muss `monat` dem BELEGDATUM folgen, nicht `periode_von` - sonst zeigt
        die Oberfläche einen Monat, in dem gar kein Beleg liegt."""
        guid = '77777777-0000-0000-0000-000000000024'
        db = await _db_mit_anzeige()
        await db.execute(
            """INSERT INTO beleg_pruefung_fall
               (id, art, beleg_ids_json, dateien_json, frage, optionen_json,
                periode_von, periode_bis, status, vollziehbar)
               VALUES ('F-MONAT-WIDER', 'dublette', ?, '[]', 'Dubletten?', '[]',
                       '2025-08', '2025-08', 'offen', 1)""",
            (json.dumps([guid]),),
        )
        await db.execute(
            """INSERT INTO datev_import_source
               (id, source_path, source_name, source_kind, file_sha256, confidence, import_status)
               VALUES ('S-MONAT-WIDER', '/tmp/monat-wider.csv', 'Monat-Wider-Export', 'belegexport_csv', 'x', 'high', 'imported')"""
        )
        await db.execute(
            """INSERT INTO datev_document_export_row (id, source_id, row_no, beleg_id, invoice_date)
               VALUES ('R-MONAT-WIDER', 'S-MONAT-WIDER', 1, ?, '2024-11-05')""",
            (guid,),
        )
        await db.commit()
        app.dependency_overrides[get_v2_db] = lambda: db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
                faelle = (await klient.get('/api/belegpruefung/faelle')).json()
        finally:
            app.dependency_overrides.clear()
            await db.close()
        fall = next(f for f in faelle if f['id'] == 'F-MONAT-WIDER')
        assert fall['periode_von'] == '2025-08'
        assert fall['monat'] == '2024-11'

    async def test_fachlicher_fall_ohne_belege_liefert_monat_null(self):
        """Fachliche Fälle haben leere `beleg_ids` - `fall_monat` muss damit
        sauber `null` liefern statt bei einer leeren Sequenz abzustürzen."""
        db = await _db_mit_anzeige()
        app.dependency_overrides[get_v2_db] = lambda: db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
                faelle = (await klient.get('/api/belegpruefung/faelle')).json()
        finally:
            app.dependency_overrides.clear()
            await db.close()
        fall = next(f for f in faelle if f['id'] == 'F-FACH')
        assert fall['art'] == 'fachlich'
        assert fall['monat'] is None


class TestDokumente:
    """Dokumentauflösung GUID -> Herkunft-Dateiname -> Manifest -> lokale Datei
    zur sicheren Anzeige. Die Auslieferung läuft ausschließlich über interne Indizes; der Client sendet
    nie einen Pfad."""

    async def _db_mit_manifest(self, tmp_path, monkeypatch):
        from app.core.config import settings
        from app.services import beleg_dokumente

        pdf = tmp_path / 'beleg_a.pdf'
        pdf.write_bytes(b'%PDF-1.4 test')
        manifest = tmp_path / 'belege_manifest.js'
        manifest.write_text(
            'window.BELEGE_MANIFEST = '
            + json.dumps({'entries': [{'fileName': 'beleg_a.pdf', 'path': str(pdf)}]}),
            encoding='utf-8',
        )
        monkeypatch.setattr(settings, 'datev_manifest_pfad', manifest)
        beleg_dokumente._manifest_cache.clear()

        db = await _db_mit_anzeige()
        await db.execute(
            "UPDATE datev_document_export_row SET raw_json = ? WHERE id = 'R-1'",
            (json.dumps({'Herkunft': 'beleg_a.pdf'}),),
        )
        await db.commit()
        return db

    async def test_bekannter_beleg_wird_aufgeloest_und_gestreamt(self, tmp_path, monkeypatch):
        db = await self._db_mit_manifest(tmp_path, monkeypatch)
        app.dependency_overrides[get_v2_db] = lambda: db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
                doks = (await klient.get('/api/belegpruefung/faelle/F-EINIG/dokumente')).json()
                # GUID_A hat eine Herkunft im Export UND die Datei existiert;
                # GUID_B ist im Export unbekannt -> ehrlich nicht vorhanden.
                assert doks[0] == {'nr': 0, 'datei': 'beleg_a.pdf', 'guid': GUID_A, 'vorhanden': True}
                assert doks[1]['guid'] == GUID_B and doks[1]['vorhanden'] is False
                datei = await klient.get('/api/belegpruefung/faelle/F-EINIG/dokumente/0')
                assert datei.status_code == 200
                assert datei.headers['content-type'].startswith('application/pdf')
                assert datei.content.startswith(b'%PDF')
        finally:
            app.dependency_overrides.clear()
            await db.close()

    async def test_unaufloesbare_nummern_ergeben_404(self, tmp_path, monkeypatch):
        db = await self._db_mit_manifest(tmp_path, monkeypatch)
        app.dependency_overrides[get_v2_db] = lambda: db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
                # nr 1 existiert als Eintrag, ist aber nicht vorhanden -> 404;
                # nr 99 liegt ausserhalb der Liste -> 404; fremder Fall -> 404.
                assert (await klient.get('/api/belegpruefung/faelle/F-EINIG/dokumente/1')).status_code == 404
                assert (await klient.get('/api/belegpruefung/faelle/F-EINIG/dokumente/99')).status_code == 404
                assert (await klient.get('/api/belegpruefung/faelle/gibtsnicht/dokumente')).status_code == 404
        finally:
            app.dependency_overrides.clear()
            await db.close()

    async def test_fehlendes_manifest_bleibt_ehrlich_leer(self, tmp_path, monkeypatch, klient):
        """Ohne Manifest (anderes System) sind alle Dokumente unauffindbar -
        kein 500, keine vorgetäuschte Verfügbarkeit."""
        from app.core.config import settings
        from app.services import beleg_dokumente
        monkeypatch.setattr(settings, 'datev_manifest_pfad', tmp_path / 'gibtsnicht.js')
        beleg_dokumente._manifest_cache.clear()
        doks = (await klient.get('/api/belegpruefung/faelle/F-EINIG/dokumente')).json()
        assert [d['vorhanden'] for d in doks] == [False, False]

    async def test_gleich_grosse_kopien_werden_aufgeloest(self, tmp_path, monkeypatch):
        """Die Belegdatenbank führt denselben Beleg legitim als viele KOPIEN
        (Backup-/Upload-Ordner, real bis zu 11x derselbe Name). Gleiche
        Dateigrösse = identische Kopien -> deterministisch auflösbar, sonst
        wäre fast kein realer Beleg mehr anzeigbar."""
        from app.core.config import settings
        from app.services import beleg_dokumente

        a = tmp_path / 'a' / 'beleg_a.pdf'
        b = tmp_path / 'b' / 'beleg_a.pdf'
        a.parent.mkdir()
        b.parent.mkdir()
        a.write_bytes(b'%PDF-1.4 test')
        b.write_bytes(b'%PDF-1.4 test')
        manifest = tmp_path / 'belege_manifest.js'
        manifest.write_text('window.BELEGE_MANIFEST = ' + json.dumps({'entries': [
            {'fileName': 'beleg_a.pdf', 'path': str(a)},
            {'fileName': 'beleg_a.pdf', 'path': str(b)},
        ]}), encoding='utf-8')
        monkeypatch.setattr(settings, 'datev_manifest_pfad', manifest)
        beleg_dokumente._manifest_cache.clear()

        db = await _db_mit_anzeige()
        await db.execute(
            "UPDATE datev_document_export_row SET raw_json = ? WHERE id = 'R-1'",
            (json.dumps({'Herkunft': 'beleg_a.pdf'}),),
        )
        await db.commit()
        app.dependency_overrides[get_v2_db] = lambda: db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
                doks = (await klient.get('/api/belegpruefung/faelle/F-EINIG/dokumente')).json()
                assert doks[0]['vorhanden'] is True
                assert (await klient.get('/api/belegpruefung/faelle/F-EINIG/dokumente/0')).status_code == 200
        finally:
            app.dependency_overrides.clear()
            await db.close()

    async def test_mehrdeutiger_dateiname_wird_nicht_aufgeloest(self, tmp_path, monkeypatch):
        """Zwei existierende, INHALTLICH VERSCHIEDENE Dateien (unterschiedliche
        Grösse) mit demselben Manifest-Namen: die GUID-Auflösung kennt nur den
        Namen - welcher Beleg gemeint ist, ist nicht entscheidbar. Lieber
        ehrlich unauffindbar als der falsche Beleg unter einer GUID (darauf
        würde eine Löschentscheidung fussen)."""
        from app.core.config import settings
        from app.services import beleg_dokumente

        a = tmp_path / 'a' / 'beleg.pdf'
        b = tmp_path / 'b' / 'beleg.pdf'
        a.parent.mkdir()
        b.parent.mkdir()
        a.write_bytes(b'%PDF-A')
        b.write_bytes(b'%PDF-B-ANDERER-INHALT')
        manifest = tmp_path / 'belege_manifest.js'
        manifest.write_text('window.BELEGE_MANIFEST = ' + json.dumps({'entries': [
            {'fileName': 'beleg.pdf', 'path': str(a)},
            {'fileName': 'beleg.pdf', 'path': str(b)},
        ]}), encoding='utf-8')
        monkeypatch.setattr(settings, 'datev_manifest_pfad', manifest)
        beleg_dokumente._manifest_cache.clear()

        db = await _db_mit_anzeige()
        await db.execute(
            "UPDATE datev_document_export_row SET raw_json = ? WHERE id = 'R-1'",
            (json.dumps({'Herkunft': 'beleg.pdf'}),),
        )
        await db.commit()
        app.dependency_overrides[get_v2_db] = lambda: db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
                doks = (await klient.get('/api/belegpruefung/faelle/F-EINIG/dokumente')).json()
                assert doks[0]['datei'] == 'beleg.pdf'
                assert doks[0]['vorhanden'] is False
                assert (await klient.get('/api/belegpruefung/faelle/F-EINIG/dokumente/0')).status_code == 404
        finally:
            app.dependency_overrides.clear()
            await db.close()

    async def test_strukturell_kaputte_daten_ergeben_kein_500(self, tmp_path, monkeypatch):
        """Syntaktisch gültiges, aber nicht-objektförmiges JSON (Manifest-Wurzel
        `[]`, raw_json `[]`) darf die Routen nicht abbrechen - nur die
        betroffene Auflösung bleibt leer."""
        from app.core.config import settings
        from app.services import beleg_dokumente

        manifest = tmp_path / 'belege_manifest.js'
        manifest.write_text('window.BELEGE_MANIFEST = []', encoding='utf-8')
        monkeypatch.setattr(settings, 'datev_manifest_pfad', manifest)
        beleg_dokumente._manifest_cache.clear()

        db = await _db_mit_anzeige()
        await db.execute("UPDATE datev_document_export_row SET raw_json = '[]' WHERE id = 'R-1'")
        await db.commit()
        app.dependency_overrides[get_v2_db] = lambda: db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
                antwort = await klient.get('/api/belegpruefung/faelle/F-EINIG/dokumente')
                assert antwort.status_code == 200
                assert [d['vorhanden'] for d in antwort.json()] == [False, False]
        finally:
            app.dependency_overrides.clear()
            await db.close()


class TestNichtLoeschbareBelege:
    """Gebuchte Belege duerfen ueber die Schnittstelle nicht zum Loeschen freigegeben werden.

    Die Sperre gehoert in den Server: im Frontend sperrt sie nur einen Knopf,
    ein direkter oder veralteter Client kaeme daran vorbei.
    """

    async def test_entfernen_wird_abgelehnt(self, klient):
        antwort = await klient.put(
            '/api/belegpruefung/faelle/F-GEBUCHT/entscheidung',
            json={'ergebnis': 'entfernen', 'behalten_id': GUID_C, 'entfernen_ids': [GUID_D]},
        )
        assert antwort.status_code == 422
        assert 'nicht löschbar' in antwort.text

    async def test_komplett_entfernen_wird_abgelehnt(self, klient):
        antwort = await klient.put(
            '/api/belegpruefung/faelle/F-GEBUCHT/entscheidung',
            json={'ergebnis': 'komplett_entfernen', 'entfernen_ids': [GUID_C, GUID_D]},
        )
        assert antwort.status_code == 422

    async def test_behalten_bleibt_erlaubt(self, klient):
        """Der Fall ist zu klaeren - nur eben nicht durch Loeschen."""
        antwort = await klient.put(
            '/api/belegpruefung/faelle/F-GEBUCHT/entscheidung',
            json={'ergebnis': 'alle_behalten'},
        )
        assert antwort.status_code == 200


MIGRATION_BANK_TRANSACTION = Path(__file__).resolve().parents[1] / 'migrations' / '010_bank_transaction.sql'

GUID_MB_A = '33333333-0000-0000-0000-000000000009'
GUID_MB_B = '44444444-0000-0000-0000-000000000010'
GUID_MB_C = '55555555-0000-0000-0000-000000000011'
GUID_MB_D = '66666666-0000-0000-0000-000000000012'


async def _db_fuer_monatsbilanz() -> aiosqlite.Connection:
    """Eigene, isolierte Temp-DB für die Monatsbilanz-Route - bewusst NICHT auf
    `_db()` aufgesetzt, weil dessen sieben Fixture-Fälle sonst ungewollt in
    jede Monats-/Jahressumme dieses Tests einfließen würden.

    Migration 041 fügt `bank_transaction.direction` nur im Rahmen größerer
    ALTER-Anweisungen auf `tax_package_import_draft(_row)` hinzu - Tabellen,
    die es in dieser isolierten DB (nur 097 + 078 + 010) nicht gibt. Deshalb
    wird die Spalte hier direkt per ALTER TABLE nachgerüstet statt die ganze
    Migration einzuspielen (siehe Fachregel im Auftrag).
    """
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(MIGRATION.read_text(encoding='utf-8'))
    await db.executescript(MIGRATION_DATEV_BACKUP.read_text(encoding='utf-8'))
    await db.executescript(MIGRATION_BANK_TRANSACTION.read_text(encoding='utf-8'))
    await db.execute(
        "ALTER TABLE bank_transaction ADD COLUMN direction TEXT "
        "CHECK (direction IS NULL OR direction IN ('inflow', 'outflow'))"
    )

    await db.execute(
        """INSERT INTO datev_import_source
           (id, source_path, source_name, source_kind, file_sha256, confidence, import_status)
           VALUES ('S-MB', '/tmp/mb-export.csv', 'MB-Export', 'belegexport_csv', 'x', 'high', 'imported')"""
    )
    # F-MB-3 (GUID_MB_C) bekommt bewusst KEINE Zeile hier - der Fall bleibt ohne Datum.
    for row_no, beleg_id, datum in (
        (1, GUID_MB_A, '2025-06-15'),
        (2, GUID_MB_B, '2025-07-20'),
        (3, GUID_MB_D, '2025-08-05'),
    ):
        await db.execute(
            """INSERT INTO datev_document_export_row (id, source_id, row_no, beleg_id, invoice_date)
               VALUES (?, 'S-MB', ?, ?, ?)""",
            (f'R-MB-{row_no}', row_no, beleg_id, datum),
        )

    for fall_id, beleg_id, periode in (
        ('F-MB-1', GUID_MB_A, '2025-06'),
        ('F-MB-2', GUID_MB_B, '2025-07'),
        ('F-MB-3', GUID_MB_C, '2025-09'),
        ('F-MB-4', GUID_MB_D, '2025-08'),
    ):
        await db.execute(
            """INSERT INTO beleg_pruefung_fall
               (id, art, beleg_ids_json, dateien_json, frage, optionen_json,
                periode_von, periode_bis, status, vollziehbar)
               VALUES (?, 'dublette', ?, '[]', 'Dubletten?', '[]', ?, ?, 'offen', 1)""",
            (fall_id, json.dumps([beleg_id]), periode, periode),
        )

    # Juni: zwei gerichtete Buchungen + eine OHNE Richtung. Juli: zwei gerichtete
    # Buchungen, deren spätere (31.) zum über alle Jahre spätesten Buchungstag
    # wird. August (F-MB-4) bleibt bewusst ohne jede bank_transaction-Zeile.
    for id_, datum, monat, betrag, richtung in (
        ('BT-1', '2025-06-10', 6, 500.00, 'inflow'),
        ('BT-2', '2025-06-12', 6, 200.00, 'outflow'),
        ('BT-3', '2025-06-18', 6, 50.00, None),
        ('BT-4', '2025-07-05', 7, 300.00, 'inflow'),
        ('BT-5', '2025-07-31', 7, 100.00, 'outflow'),
    ):
        await db.execute(
            """INSERT INTO bank_transaction (id, date, month, year, amount, direction)
               VALUES (?, ?, ?, 2025, ?, ?)""",
            (id_, datum, monat, betrag, richtung),
        )

    await db.commit()
    return db


GUID_MBU_A = '77777777-0000-0000-0000-000000000013'
GUID_MBU_B = '88888888-0000-0000-0000-000000000014'


async def _db_monatsbilanz_letzter_monat_nur_ungerichtet() -> aiosqlite.Connection:
    """Eigene, isolierte Temp-DB für den Randfall: der zeitlich letzte Monat
    trägt AUSSCHLIESSLICH Zeilen ohne `direction`, ein früherer Monat hat eine
    gerichtete Buchung. Getrennt von `_db_fuer_monatsbilanz()`, weil dessen
    fixe Monate (Juni bis August) keinen Monat ohne jede gerichtete Zeile
    kennen und genau daran hängt dieser Randfall."""
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(MIGRATION.read_text(encoding='utf-8'))
    await db.executescript(MIGRATION_DATEV_BACKUP.read_text(encoding='utf-8'))
    await db.executescript(MIGRATION_BANK_TRANSACTION.read_text(encoding='utf-8'))
    await db.execute(
        "ALTER TABLE bank_transaction ADD COLUMN direction TEXT "
        "CHECK (direction IS NULL OR direction IN ('inflow', 'outflow'))"
    )

    await db.execute(
        """INSERT INTO datev_import_source
           (id, source_path, source_name, source_kind, file_sha256, confidence, import_status)
           VALUES ('S-MBU', '/tmp/mbu-export.csv', 'MBU-Export', 'belegexport_csv', 'x', 'high', 'imported')"""
    )
    for row_no, beleg_id, datum in (
        (1, GUID_MBU_A, '2025-06-10'),
        (2, GUID_MBU_B, '2025-08-20'),
    ):
        await db.execute(
            """INSERT INTO datev_document_export_row (id, source_id, row_no, beleg_id, invoice_date)
               VALUES (?, 'S-MBU', ?, ?, ?)""",
            (f'R-MBU-{row_no}', row_no, beleg_id, datum),
        )

    for fall_id, beleg_id, periode in (
        ('F-MBU-1', GUID_MBU_A, '2025-06'),
        ('F-MBU-2', GUID_MBU_B, '2025-08'),
    ):
        await db.execute(
            """INSERT INTO beleg_pruefung_fall
               (id, art, beleg_ids_json, dateien_json, frage, optionen_json,
                periode_von, periode_bis, status, vollziehbar)
               VALUES (?, 'dublette', ?, '[]', 'Dubletten?', '[]', ?, ?, 'offen', 1)""",
            (fall_id, json.dumps([beleg_id]), periode, periode),
        )

    # Juni trägt eine gerichtete Buchung. August - der zeitlich letzte Monat -
    # trägt ausschliesslich eine Zeile OHNE Richtung; ihr Datum ist trotzdem
    # das späteste im gesamten Datensatz und muss den Anker setzen.
    for id_, datum, monat, betrag, richtung in (
        ('BTU-1', '2025-06-10', 6, 300.00, 'inflow'),
        ('BTU-2', '2025-08-20', 8, 75.00, None),
    ):
        await db.execute(
            """INSERT INTO bank_transaction (id, date, month, year, amount, direction)
               VALUES (?, ?, ?, 2025, ?, ?)""",
            (id_, datum, monat, betrag, richtung),
        )

    await db.commit()
    return db


GUID_MBK_A = '99999999-0000-0000-0000-000000000015'
GUID_MBK_B = 'A0A0A0A0-0000-0000-0000-000000000016'


async def _db_monatsbilanz_mit_kaputtem_anker_datum() -> aiosqlite.Connection:
    """Eigene, isolierte Temp-DB für den Anker-Regressionsfall: eine
    `bank_transaction`-Zeile trägt das syntaktisch unmögliche Datum
    '9999-99-99'. `date` ist TEXT ohne CHECK - ein roher `MAX(date)` liesse
    diesen Wert lexikografisch gegen jedes echte Datum gewinnen. Getrennt von
    `_db_fuer_monatsbilanz()`, weil deren fixe Monate keine kaputte Zeile
    kennen und genau daran hängt dieser Regressionsfall."""
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(MIGRATION.read_text(encoding='utf-8'))
    await db.executescript(MIGRATION_DATEV_BACKUP.read_text(encoding='utf-8'))
    await db.executescript(MIGRATION_BANK_TRANSACTION.read_text(encoding='utf-8'))
    await db.execute(
        "ALTER TABLE bank_transaction ADD COLUMN direction TEXT "
        "CHECK (direction IS NULL OR direction IN ('inflow', 'outflow'))"
    )

    await db.execute(
        """INSERT INTO datev_import_source
           (id, source_path, source_name, source_kind, file_sha256, confidence, import_status)
           VALUES ('S-MBK', '/tmp/mbk-export.csv', 'MBK-Export', 'belegexport_csv', 'x', 'high', 'imported')"""
    )
    for row_no, beleg_id, datum in (
        (1, GUID_MBK_A, '2025-06-15'),
        (2, GUID_MBK_B, '2025-08-05'),
    ):
        await db.execute(
            """INSERT INTO datev_document_export_row (id, source_id, row_no, beleg_id, invoice_date)
               VALUES (?, 'S-MBK', ?, ?, ?)""",
            (f'R-MBK-{row_no}', row_no, beleg_id, datum),
        )

    for fall_id, beleg_id, periode in (
        ('F-MBK-1', GUID_MBK_A, '2025-06'),
        ('F-MBK-2', GUID_MBK_B, '2025-08'),
    ):
        await db.execute(
            """INSERT INTO beleg_pruefung_fall
               (id, art, beleg_ids_json, dateien_json, frage, optionen_json,
                periode_von, periode_bis, status, vollziehbar)
               VALUES (?, 'dublette', ?, '[]', 'Dubletten?', '[]', ?, ?, 'offen', 1)""",
            (fall_id, json.dumps([beleg_id]), periode, periode),
        )

    # Juni und August tragen je eine gerichtete Buchung mit echtem Datum.
    for id_, datum, monat, betrag, richtung in (
        ('BTK-1', '2025-06-10', 6, 400.00, 'inflow'),
        ('BTK-2', '2025-08-05', 8, 250.00, 'inflow'),
    ):
        await db.execute(
            """INSERT INTO bank_transaction (id, date, month, year, amount, direction)
               VALUES (?, ?, ?, 2025, ?, ?)""",
            (id_, datum, monat, betrag, richtung),
        )

    # Die kaputte Zeile: '9999-99-99' ist kein Kalenderdatum, gewänne aber in
    # einem rohen MAX(date) lexikografisch gegen jedes echte Datum. year/month
    # müssen für die CHECKs gültig sein, zeigen aber auf Januar, wo kein Fall
    # liegt - die Zeile darf im Ergebnis nirgends als eigene Zeile auftauchen.
    await db.execute(
        """INSERT INTO bank_transaction (id, date, month, year, amount, direction)
           VALUES ('BTK-KAPUTT', '9999-99-99', 1, 2025, 10.00, 'inflow')"""
    )

    await db.commit()
    return db


GUID_MBW_A = 'B1B1B1B1-0000-0000-0000-000000000017'
GUID_MBW_B = 'C2C2C2C2-0000-0000-0000-000000000018'


async def _db_monatsbilanz_mit_widerspruch_zu_jahr_monat() -> aiosqlite.Connection:
    """Eigene, isolierte Temp-DB für den Anker-Regressionsfall: eine
    `bank_transaction`-Zeile trägt ein syntaktisch gültiges Datum
    ('2026-12-31'), das aber nicht zu ihren eigenen Spalten `year`/`month`
    passt (2025/6). Die Monatssummen laufen über `year`/`month`, der Anker
    muss aus derselben, in sich stimmigen Menge kommen - sonst zeigte er auf
    einen Monat (Dezember 2026), den die Aggregation gar nicht so sieht."""
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(MIGRATION.read_text(encoding='utf-8'))
    await db.executescript(MIGRATION_DATEV_BACKUP.read_text(encoding='utf-8'))
    await db.executescript(MIGRATION_BANK_TRANSACTION.read_text(encoding='utf-8'))
    await db.execute(
        "ALTER TABLE bank_transaction ADD COLUMN direction TEXT "
        "CHECK (direction IS NULL OR direction IN ('inflow', 'outflow'))"
    )

    await db.execute(
        """INSERT INTO datev_import_source
           (id, source_path, source_name, source_kind, file_sha256, confidence, import_status)
           VALUES ('S-MBW', '/tmp/mbw-export.csv', 'MBW-Export', 'belegexport_csv', 'x', 'high', 'imported')"""
    )
    for row_no, beleg_id, datum in (
        (1, GUID_MBW_A, '2025-06-15'),
        (2, GUID_MBW_B, '2025-08-05'),
    ):
        await db.execute(
            """INSERT INTO datev_document_export_row (id, source_id, row_no, beleg_id, invoice_date)
               VALUES (?, 'S-MBW', ?, ?, ?)""",
            (f'R-MBW-{row_no}', row_no, beleg_id, datum),
        )

    for fall_id, beleg_id, periode in (
        ('F-MBW-1', GUID_MBW_A, '2025-06'),
        ('F-MBW-2', GUID_MBW_B, '2025-08'),
    ):
        await db.execute(
            """INSERT INTO beleg_pruefung_fall
               (id, art, beleg_ids_json, dateien_json, frage, optionen_json,
                periode_von, periode_bis, status, vollziehbar)
               VALUES (?, 'dublette', ?, '[]', 'Dubletten?', '[]', ?, ?, 'offen', 1)""",
            (fall_id, json.dumps([beleg_id]), periode, periode),
        )

    # Juni und August tragen je eine gerichtete Buchung mit echtem Datum.
    for id_, datum, monat, betrag, richtung in (
        ('BTW-1', '2025-06-10', 6, 400.00, 'inflow'),
        ('BTW-2', '2025-08-05', 8, 250.00, 'inflow'),
    ):
        await db.execute(
            """INSERT INTO bank_transaction (id, date, month, year, amount, direction)
               VALUES (?, ?, ?, 2025, ?, ?)""",
            (id_, datum, monat, betrag, richtung),
        )

    # Die Widerspruchszeile: '2026-12-31' ist ein echtes Kalenderdatum, passt
    # aber nicht zu ihren eigenen Spalten year=2025/month=6. Ungerichtet
    # (direction NULL) und Betrag 0, damit sie in Junis Ein/Aus-Summe nicht
    # sichtbar wird - sie soll ausschliesslich den Anker testen.
    await db.execute(
        """INSERT INTO bank_transaction (id, date, month, year, amount, direction)
           VALUES ('BTW-WIDERSPRUCH', '2026-12-31', 6, 2025, 0.00, NULL)"""
    )

    await db.commit()
    return db


class TestMonatsbilanz:
    """Kontobewegungen je Fall-Monat und Jahr, gruppiert nach dem Belegdatum der
    Fälle (Fachregel: Kontext neben der Warteschlange, keine Fallzahlen)."""

    async def test_monatsbilanz_liefert_jahres_und_monatsstruktur_auf_den_cent(self):
        """Deckt die Route end-to-end ab: Migration, Anreicherung über
        `fall_monat` und die Aggregation aus `bank_transaction` müssen
        zusammen die richtige Struktur ergeben - kein Baustein davon ist mit
        den reinen Unit-Tests von `baue_monatsbilanz` allein abgedeckt."""
        db = await _db_fuer_monatsbilanz()
        app.dependency_overrides[get_v2_db] = lambda: db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
                antwort = await klient.get('/api/belegpruefung/monatsbilanz')
        finally:
            app.dependency_overrides.clear()
            await db.close()

        assert antwort.status_code == 200
        bilanz = antwort.json()
        # GUID_MB_C traegt kein Rechnungsdatum -> F-MB-3 zaehlt zu 'ohne_datum'.
        assert bilanz['ohne_datum'] == 1
        assert len(bilanz['jahre']) == 1

        jahr = bilanz['jahre'][0]
        assert jahr['jahr'] == '2025'
        assert jahr['ein'] == 800.00
        assert jahr['aus'] == 300.00
        assert jahr['saldo'] == 500.00
        # 3 Fall-Monate (Juni/Juli/August), nicht 12 - August zaehlt als
        # 'mit Daten' NICHT mit, weil er ohne Kontobewegung ist.
        assert jahr['monate_gesamt'] == 3
        assert jahr['monate_mit_daten'] == 2
        assert jahr['ohne_richtung_anzahl'] == 1
        assert jahr['ohne_richtung_summe'] == 50.00

        monate = {m['monat']: m for m in jahr['monate']}
        assert monate['2025-06']['ein'] == 500.00
        assert monate['2025-06']['aus'] == 200.00
        assert monate['2025-06']['saldo'] == 300.00
        assert monate['2025-06']['status'] == 'voll'
        assert monate['2025-06']['ohne_richtung_anzahl'] == 1
        assert monate['2025-06']['ohne_richtung_summe'] == 50.00

        # Juli traegt den spaetesten bekannten Buchungstag ueber alle Jahre.
        assert monate['2025-07']['status'] == 'teil'
        assert monate['2025-07']['bis'] == '2025-07-31'

        # August hat einen Fall, aber keine einzige bank_transaction-Zeile.
        assert monate['2025-08']['status'] == 'keine'
        assert monate['2025-08']['ein'] == 0.0
        assert monate['2025-08']['aus'] == 0.0

    async def test_beleg_ids_json_null_bricht_den_endpunkt_nicht_mit_500_ab(self):
        """Regression: 'null' parst fehlerfrei zu None, `list(None)` liess den Endpunkt vorher mit 500 abbrechen - der Fall muss stattdessen ehrlich als 'ohne Datum' zaehlen."""
        db = await _db_fuer_monatsbilanz()
        await db.execute(
            """INSERT INTO beleg_pruefung_fall
               (id, art, beleg_ids_json, dateien_json, frage, optionen_json,
                periode_von, periode_bis, status, vollziehbar)
               VALUES ('F-MB-NULL', 'dublette', 'null', '[]', 'Dubletten?', '[]', '2025-09', '2025-09', 'offen', 1)"""
        )
        await db.commit()
        app.dependency_overrides[get_v2_db] = lambda: db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
                antwort = await klient.get('/api/belegpruefung/monatsbilanz')
        finally:
            app.dependency_overrides.clear()
            await db.close()

        assert antwort.status_code == 200
        # F-MB-3 (kein Rechnungsdatum) + F-MB-NULL (beleg_ids_json='null') = 2.
        assert antwort.json()['ohne_datum'] == 2

    async def test_letzter_monat_nur_ungerichtete_zeilen_wird_teil_nicht_voll(self):
        """Ein Anker, der ungerichtete Zeilen ausklammert, widerspräche dem
        Monatsstatus selbst: der zählt sie als vorhandene Kontobewegung (ein
        Monat mit nur ungerichteten Zeilen ist nicht 'keine'), also muss auch
        ihr Datum als letzter Buchungstag zählen - sonst zeigte der zeitlich
        letzte Monat fälschlich 'voll' und ein früherer Monat trüge statt
        seiner das 'teil'."""
        db = await _db_monatsbilanz_letzter_monat_nur_ungerichtet()
        app.dependency_overrides[get_v2_db] = lambda: db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
                antwort = await klient.get('/api/belegpruefung/monatsbilanz')
        finally:
            app.dependency_overrides.clear()
            await db.close()

        assert antwort.status_code == 200
        monate = {m['monat']: m for m in antwort.json()['jahre'][0]['monate']}

        # August trägt ausschliesslich eine ungerichtete Zeile - trotzdem der
        # Anker, weil ihr Datum das späteste im Datensatz ist.
        assert monate['2025-08']['status'] == 'teil'
        assert monate['2025-08']['bis'] == '2025-08-20'
        assert monate['2025-08']['ein'] == 0.0
        assert monate['2025-08']['aus'] == 0.0
        assert monate['2025-08']['ohne_richtung_anzahl'] == 1

        # Juni liegt vor dem Anker und hat eine gerichtete Buchung -> 'voll'.
        assert monate['2025-06']['status'] == 'voll'
        assert monate['2025-06']['bis'] is None

    async def test_kaputtes_datum_verschiebt_anker_nicht(self):
        """`bank_transaction.date` ist TEXT ohne CHECK: ein einzelner kaputter
        Wert wie '9999-99-99' gewinnt in einem rohen MAX(date) rein
        lexikografisch gegen jedes echte Datum. Zeigte der Anker auf einen
        Monat, den es in der Aggregation gar nicht gibt, trüge KEIN Monat
        mehr 'teil' und der tatsächlich letzte Datenmonat sähe fälschlich
        vollständig aus."""
        db = await _db_monatsbilanz_mit_kaputtem_anker_datum()
        app.dependency_overrides[get_v2_db] = lambda: db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
                antwort = await klient.get('/api/belegpruefung/monatsbilanz')
        finally:
            app.dependency_overrides.clear()
            await db.close()

        assert antwort.status_code == 200
        monate = {m['monat']: m for m in antwort.json()['jahre'][0]['monate']}

        # August ist der jüngste ECHTE Monat - der Anker muss dessen echtes
        # Datum tragen, nicht die kaputte Zeile.
        assert monate['2025-08']['status'] == 'teil'
        assert monate['2025-08']['bis'] == '2025-08-05'

        # Juni liegt vor dem Anker -> 'voll'.
        assert monate['2025-06']['status'] == 'voll'
        assert monate['2025-06']['bis'] is None

        # Die kaputte Zeile zeigt auf einen Monat ohne Fall - sie darf nirgends
        # als eigene Zeile auftauchen.
        assert '2025-01' not in monate

    async def test_datum_ohne_passendes_jahr_monat_zieht_anker_nicht_vor(self):
        """Die Monatssummen laufen über `year`/`month`, der Anker muss aus
        derselben, in sich stimmigen Menge kommen: eine Zeile mit einem
        syntaktisch gültigen, aber zu ihren eigenen Spalten `year`/`month`
        widersprüchlichen Datum darf den Anker nicht auf einen Monat ziehen,
        den die Aggregation gar nicht so sieht."""
        db = await _db_monatsbilanz_mit_widerspruch_zu_jahr_monat()
        app.dependency_overrides[get_v2_db] = lambda: db
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
                antwort = await klient.get('/api/belegpruefung/monatsbilanz')
        finally:
            app.dependency_overrides.clear()
            await db.close()

        assert antwort.status_code == 200
        monate = {m['monat']: m for m in antwort.json()['jahre'][0]['monate']}

        # Der Anker bleibt beim jüngsten STIMMIGEN Monat (August) - die
        # Widerspruchszeile (date='2026-12-31', aber year=2025/month=6) zieht
        # ihn nicht auf Dezember 2026 vor.
        assert monate['2025-08']['status'] == 'teil'
        assert monate['2025-08']['bis'] == '2025-08-05'

        # Juni liegt vor dem Anker -> 'voll', trotz der angehängten
        # Widerspruchszeile in seiner eigenen Gruppe.
        assert monate['2025-06']['status'] == 'voll'
        assert monate['2025-06']['bis'] is None
