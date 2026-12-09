"""Prüfvorbehalt auf § 13b-Zeilen zählt in der Sperre als offen, getrennt vom Inland.

Hintergrund: Belegabgleich August 2026. § 13b-Belege mit needs_review=1 tragen die
Steuerschuld in Kz 46/47 bzw. 84/85 (voll, auch bei privater Nutzung) und den Abzug in
Kz 67, die Sperre sah sie aber nicht: der Prüfvorbehalt zählte nur Inlandsbelege mit
gebuchter Steuer. Zeilen ohne jede Meldungswirkung (storniert, Steuer 0 ohne § 13b-Satz)
bleiben draussen. Nur synthetische Werte.
"""
import aiosqlite
import pytest

from app.repositories.tax_package_bundle_repo import prüfe_offene_punkte
from app.repositories.tax_report_repo import fetch_vorsteuer_kz66

FENSTER = ('2030-05-01', '2030-06-01')

_SPALTEN = ('id, type, vendor_id, date, netto, brutto, ust_amount, tax_rate_id, source, '
            'is_cancelled, needs_review')


async def _db(zeilen: list[tuple]) -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    await db.executescript(
        """
        CREATE TABLE vendor (id TEXT PRIMARY KEY, name TEXT, land TEXT,
                             biz_share REAL, category_id TEXT);
        CREATE TABLE category_account_map (id TEXT PRIMARY KEY, category_id TEXT,
                                           account_id TEXT, ustva_kz TEXT, is_default INTEGER);
        CREATE TABLE tax_rate (id TEXT PRIMARY KEY, rate REAL, treatment TEXT,
                               ustva_kz_vorsteuer TEXT, ustva_kz_base TEXT,
                               ustva_kz_tax TEXT, country TEXT);
        CREATE TABLE customer (id TEXT PRIMARY KEY, land TEXT, ust_idnr TEXT);
        CREATE TABLE vat_entry (id TEXT PRIMARY KEY, belegtransaktion_id TEXT, role TEXT);
        CREATE TABLE belegtransaktion (
            id TEXT PRIMARY KEY, type TEXT, vendor_id TEXT, customer_id TEXT, date TEXT,
            invoice_number TEXT, netto REAL, brutto REAL, ust_amount REAL, ust_rate REAL,
            tax_rate_id TEXT, source TEXT, external_id TEXT, is_cancelled INTEGER DEFAULT 0,
            billing_land TEXT, shipment_origin TEXT, needs_review INTEGER DEFAULT 0);
        INSERT INTO tax_rate VALUES
            ('tr-de-13b-sonst', 0.19, 'reverse_charge_13b', '67', '84', '85', NULL),
            ('tr-de-13b-eu', 0.19, 'reverse_charge_13b', '67', '46', '47', NULL);
        INSERT INTO vendor VALUES
            ('v-de', 'Inland GmbH', 'DE', 1.0, NULL), ('v-us', 'Cloud Inc.', 'US', 1.0, NULL),
            ('v-at', 'Kanzlei AT', 'AT', 1.0, NULL), ('v-privat', 'Privat Inc.', 'US', 0.0, NULL),
            ('v-halb', 'Halb Inc.', 'US', 0.5, NULL);
        """
    )
    await db.executemany(f'INSERT INTO belegtransaktion ({_SPALTEN}) VALUES '
                         '(?,?,?,?,?,?,?,?,?,?,?)', zeilen)
    return db


@pytest.mark.asyncio
async def test_13b_zeile_unter_vorbehalt_zählt_als_offen_mit_bemessung_und_vorsteuer():
    db = await _db([
        ('rc-offen', 'expense', 'v-us', '2030-05-10', 100.0, 100.0, 0.0, 'tr-de-13b-sonst',
         'datev_import', 0, 1),
        ('rc-belegt', 'expense', 'v-us', '2030-05-11', 50.0, 50.0, 0.0, 'tr-de-13b-eu',
         'datev_import', 0, 0),
    ])
    vst = await fetch_vorsteuer_kz66(db, FENSTER)
    befund = await prüfe_offene_punkte(db, FENSTER)
    await db.close()

    assert vst['prüfvorbehalt_13b'] == {'count': 1, 'bemessung': 100.0, 'steuer': 19.0,
                                        'vst_sum': 19.0}
    assert vst['prüfvorbehalt']['count'] == 0
    assert vst['kz67_total'] == 28.5          # beide Zeilen bleiben in KZ 67
    assert (befund.offen, befund.nicht_bestimmt) == (1, 0)
    assert any('§ 13b' in z and 'Bemessung' in z for z in befund.zeilen)


@pytest.mark.asyncio
async def test_privat_genutzte_13b_zeile_unter_vorbehalt_zählt_mit_ihrer_steuerschuld():
    """biz_share 0 heisst: kein Abzug, aber die Schuld steht voll in Kz 84/85 und der Zahllast."""
    db = await _db([
        ('rc-privat', 'expense', 'v-privat', '2030-05-05', 80.0, 80.0, 0.0, 'tr-de-13b-sonst',
         'datev_import', 0, 1),
        ('rc-halb', 'expense', 'v-halb', '2030-05-06', 100.0, 100.0, 0.0, 'tr-de-13b-sonst',
         'datev_import', 0, 1),
    ])
    vst = await fetch_vorsteuer_kz66(db, FENSTER)
    befund = await prüfe_offene_punkte(db, FENSTER)
    await db.close()

    assert vst['prüfvorbehalt_13b'] == {'count': 2, 'bemessung': 180.0, 'steuer': 34.2,
                                        'vst_sum': 9.5}
    assert vst['kz67_total'] == 9.5
    assert befund.offen == 2
    assert any('Steuerschuld 34,20' in z and 'abziehbare Vorsteuer KZ 67 9,50' in z
               for z in befund.zeilen)


@pytest.mark.asyncio
async def test_inlands_und_13b_vorbehalt_zählen_je_einmal():
    """Eine § 13b-Zeile mit gebuchter Steuer und Land DE zählt nur im § 13b-Vorbehalt."""
    db = await _db([
        ('inland-offen', 'expense', 'v-de', '2030-05-03', 100.0, 119.0, 19.0, None,
         'datev_import', 0, 1),
        ('rc-mit-steuer', 'expense', 'v-de', '2030-05-04', 200.0, 238.0, 38.0, 'tr-de-13b-eu',
         'datev_import', 0, 1),
    ])
    vst = await fetch_vorsteuer_kz66(db, FENSTER)
    befund = await prüfe_offene_punkte(db, FENSTER)
    await db.close()

    assert vst['prüfvorbehalt']['count'] == 1
    assert vst['prüfvorbehalt_13b']['count'] == 1
    assert befund.offen == 2


@pytest.mark.asyncio
async def test_zeilen_ohne_meldungswirkung_bleiben_aus_dem_vorbehalt():
    """Storniert, Steuer 0 ohne § 13b-Satz, 13b ohne Vorbehalt und Vormonat sperren nicht."""
    db = await _db([
        ('rc-storniert', 'expense', 'v-us', '2030-05-06', 80.0, 80.0, 0.0, 'tr-de-13b-sonst',
         'datev_import', 1, 1),
        ('at-ohne-satz', 'expense', 'v-at', '2030-05-07', 300.0, 300.0, 0.0, None,
         'datev_import', 0, 1),
        ('rc-belegt', 'expense', 'v-us', '2030-05-08', 50.0, 50.0, 0.0, 'tr-de-13b-sonst',
         'datev_import', 0, 0),
        ('rc-vormonat', 'expense', 'v-us', '2030-04-30', 50.0, 50.0, 0.0, 'tr-de-13b-sonst',
         'datev_import', 0, 1),
    ])
    vst = await fetch_vorsteuer_kz66(db, FENSTER)
    befund = await prüfe_offene_punkte(db, FENSTER)
    await db.close()

    assert vst['prüfvorbehalt_13b'] == {'count': 0, 'bemessung': 0.0, 'steuer': 0.0,
                                        'vst_sum': 0.0}
    assert (befund.offen, befund.nicht_bestimmt) == (0, 0)
