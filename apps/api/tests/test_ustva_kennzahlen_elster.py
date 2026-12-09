"""Kennzahl-Aufschlüsselung für den ELSTER-Export: § 13b, 7 % und i.g. Erwerb getrennt von Kz81.

Synthetische Belege prüfen die getrennten Bemessungsgrundlagen, Steuerbeträge und
Rundungsregeln. Die Datei enthält ausschließlich erfundene Geschäftsvorgänge.
"""
import aiosqlite
import pytest

from app.repositories.tax_report_repo import fetch_ustva_kennzahlen, fetch_vorsteuer_kz66
from app.services.steuerpaket_native.rechner import ustva_kennzahlen_aus_ausgang

FENSTER = ('2026-07-01', '2026-08-01')

STEUERSAETZE = [
    # id, rate, treatment, kz_vorsteuer, kz_base, kz_tax
    ('tr-de-19', 0.19, 'inland_regelsatz', None, '81', None),
    ('tr-de-07', 0.07, 'inland_ermaessigt', None, '86', None),
    ('tr-de-13b-eu', 0.19, 'reverse_charge_13b', '67', '46', '47'),
    ('tr-de-13b-sonst', 0.19, 'reverse_charge_13b', '67', '84', '85'),
    ('tr-de-igerwerb', 0.19, 'innergem_erwerb', '61', '89', None),
    ('tr-de-ausfuhr', 0.0, 'steuerfrei', None, '43', None),
]

# Synthetische Beträge mit Nachkommastellen prüfen auch die Rundung.
JULI_BELEGE = [
    ('e-19', 'income', None, '2026-07-06', 2400.30, 'tr-de-19'),
    ('e-ausfuhr', 'income', None, '2026-07-06', 800.24, 'tr-de-ausfuhr'),
    ('rc-eu-1', 'expense', 'v-eu', '2026-07-09', 200.00, 'tr-de-13b-eu'),
    ('rc-eu-2', 'expense', 'v-eu', '2026-07-21', 50.25, 'tr-de-13b-eu'),
    ('rc-dl-1', 'expense', 'v-dl', '2026-07-09', 300.00, 'tr-de-13b-sonst'),
    ('rc-dl-2', 'expense', 'v-dl', '2026-07-21', 150.75, 'tr-de-13b-sonst'),
]


async def _db(belege: list[tuple]) -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    await db.executescript(
        """
        CREATE TABLE vendor (id TEXT PRIMARY KEY, name TEXT, land TEXT,
                             biz_share REAL, category_id TEXT);
        CREATE TABLE category (id TEXT PRIMARY KEY, name TEXT, cost_type TEXT);
        CREATE TABLE category_account_map (id TEXT PRIMARY KEY, category_id TEXT,
                                           account_id TEXT, ustva_kz TEXT, is_default INTEGER);
        CREATE TABLE account (id TEXT PRIMARY KEY, account_number TEXT, name TEXT,
                              skr_variant TEXT);
        CREATE TABLE tax_rate (id TEXT PRIMARY KEY, rate REAL, treatment TEXT,
                               ustva_kz_vorsteuer TEXT, ustva_kz_base TEXT,
                               ustva_kz_tax TEXT, country TEXT);
        CREATE TABLE customer (id TEXT PRIMARY KEY, land TEXT, ust_idnr TEXT);
        CREATE TABLE vat_entry (id TEXT PRIMARY KEY, belegtransaktion_id TEXT, role TEXT);
        CREATE TABLE belegtransaktion (
            id TEXT PRIMARY KEY, type TEXT, vendor_id TEXT, customer_id TEXT, date TEXT,
            invoice_number TEXT, netto REAL, brutto REAL, ust_amount REAL, ust_rate REAL,
            tax_rate_id TEXT, source TEXT, beleg_path TEXT, external_id TEXT,
            description TEXT, is_cancelled INTEGER DEFAULT 0,
            billing_land TEXT, shipment_origin TEXT, needs_review INTEGER DEFAULT 0);
        """
    )
    await db.executemany(
        'INSERT INTO vendor (id, name, land, biz_share, category_id) VALUES (?,?,?,?,NULL)',
        [('v-eu', 'EU-Anbieter', 'FR', 1.0), ('v-dl', 'Drittland-Anbieter', 'US', 1.0),
         ('v-privat', 'Privat genutzt', 'US', 0.0), ('v-teil', 'Teilweise genutzt', 'US', 0.7)],
    )
    await db.executemany(
        'INSERT INTO tax_rate (id, rate, treatment, ustva_kz_vorsteuer, ustva_kz_base, '
        "ustva_kz_tax, country) VALUES (?,?,?,?,?,?,'DE')",
        STEUERSAETZE,
    )
    await db.executemany(
        'INSERT INTO belegtransaktion (id, type, vendor_id, date, netto, brutto, ust_amount, '
        "tax_rate_id, source) VALUES (?,?,?,?,?,?,0,?,'datev_import')",
        [(i, typ, v, d, netto, netto, tr) for i, typ, v, d, netto, tr in belege],
    )
    return db


async def _kennzahlen(belege: list[tuple], kz66_total: float = 0.0) -> tuple[dict, dict, dict]:
    db = await _db(belege)
    try:
        vorsteuer = await fetch_vorsteuer_kz66(db, FENSTER)
        ustva = await fetch_ustva_kennzahlen(db, kz66_total, FENSTER,
                                             kz67_total=vorsteuer['kz67_total'])
    finally:
        await db.close()
    return ustva_kennzahlen_aus_ausgang(ustva['ausgang']), ustva['summen'], vorsteuer


@pytest.mark.asyncio
async def test_synthetische_belege_ergeben_getrennte_kennzahlen():
    kennzahlen, summen, vorsteuer = await _kennzahlen(JULI_BELEGE, kz66_total=600.50)

    assert kennzahlen == {
        'bemessung': {'43': 800.24, '46': 250.25, '81': 2400.30, '84': 450.75},
        'steuer': {'47': 47.55, '85': 85.64},
        'abziehbar': {'47': 250.25, '85': 450.75},
    }
    assert vorsteuer['kz67_total'] == 133.19
    # Die Live-Berechnung nutzt Centbeträge; ELSTER rundet die Bemessung auf volle Euro.
    assert summen['ausgangs_ust'] == 589.25
    assert summen['zahllast'] == -144.44


@pytest.mark.asyncio
async def test_kz67_rundet_beide_13b_töpfe_gemeinsam():
    """Kz47 und Kz85 runden je Topf, Kz67 die Summe: 100,02 je Topf ergibt 19,00 + 19,00, aber
    38,01. Der Export rechnet Kz67 je Topf aus der abziehbaren Bemessung (uvaExport.test.ts)."""
    kennzahlen, summen, vorsteuer = await _kennzahlen([
        ('rc-eu', 'expense', 'v-eu', '2026-07-09', 100.02, 'tr-de-13b-eu'),
        ('rc-dl', 'expense', 'v-dl', '2026-07-09', 100.02, 'tr-de-13b-sonst'),
    ])

    assert kennzahlen['steuer'] == {'47': 19.0, '85': 19.0}
    assert kennzahlen['abziehbar'] == {'47': 100.02, '85': 100.02}
    assert vorsteuer['kz67_total'] == 38.01
    assert summen['zahllast'] == 0.0


@pytest.mark.asyncio
async def test_privat_genutzte_13b_leistung_hat_keine_abziehbare_bemessung():
    # 0,03 EUR mit biz_share 0: 1 Cent Steuer, kein Vorsteuerabzug (Codex Runde 4).
    kennzahlen, summen, vorsteuer = await _kennzahlen([
        ('rc-privat', 'expense', 'v-privat', '2026-07-09', 0.03, 'tr-de-13b-sonst'),
    ])

    assert kennzahlen == {'bemessung': {'84': 0.03}, 'steuer': {'85': 0.01}, 'abziehbar': {'85': 0.0}}
    assert vorsteuer['kz67_total'] == 0.0
    assert summen['zahllast'] == 0.01


@pytest.mark.asyncio
async def test_gemischt_genutzte_13b_leistung_behält_die_abziehbare_bemessung_ungerundet():
    # 100,11 EUR zu 70 %: 70,077 EUR abziehbar, auf Cent gerundet wären es 70,08 (Codex Runde 5).
    kennzahlen, _, vorsteuer = await _kennzahlen([
        ('rc-teil', 'expense', 'v-teil', '2026-07-09', 100.11, 'tr-de-13b-sonst'),
    ])

    assert kennzahlen['abziehbar'] == {'85': 70.077}
    assert vorsteuer['kz67_total'] == 13.31


@pytest.mark.asyncio
async def test_sieben_prozent_und_ig_erwerb_stehen_nicht_in_kz81():
    kennzahlen, summen, _ = await _kennzahlen([
        ('e-19', 'income', None, '2026-07-03', 1000.00, 'tr-de-19'),
        ('e-07', 'income', None, '2026-07-04', 100.00, 'tr-de-07'),
        ('ige', 'expense', 'v-eu', '2026-07-05', 500.00, 'tr-de-igerwerb'),
    ])

    assert kennzahlen == {'bemessung': {'81': 1000.0, '86': 100.0, '89': 500.0}, 'steuer': {}, 'abziehbar': {}}
    # 190 + 7 + 95 Umsatzsteuer, 95 Vorsteuer aus i.g. Erwerb (Kz61).
    assert summen['igerwerb_vorsteuer_kz61'] == 95.0
    assert summen['zahllast'] == 197.0


def test_zeile_ohne_basis_kennzahl_bleibt_sichtbar():
    kennzahlen = ustva_kennzahlen_aus_ausgang([
        {'kz_base': '81', 'kz_tax': None, 'bemessung': 100.10, 'steuer': 19.02},
        {'kz_base': '81', 'kz_tax': None, 'bemessung': 0.20, 'steuer': 0.04},
        {'kz_base': None, 'kz_tax': None, 'bemessung': 50.0, 'steuer': 9.5},
    ])

    assert kennzahlen == {'bemessung': {'81': 100.3, 'ohne_kz': 50.0}, 'steuer': {}, 'abziehbar': {}}
