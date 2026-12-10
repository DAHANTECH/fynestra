"""Deterministische Erstzuordnung von belegtransaktion.tax_rate_id für Einnahmen.

R1: deutsche Inlandsumsätze mit 19 Prozent. R3: EU-B2C-Umsätze zum OSS-Satz.
R4: steuerfreie Ausfuhr physischer Ware. R5: innergemeinschaftliche B2B-Warenlieferung.
Österreichische Umsätze bleiben dem AT-Ledger vorbehalten. Ausgaben und unklare
Fälle bleiben unverändert. Ungeklärte Versandherkunft bei Shop-Belegen wird
in jedem Jahr gesperrt.

Die optionale Betreiberregel tax_backfill_gesperrte_jahre sperrt die persistierte
year-Spalte beim Lesen und Schreiben. Ohne Regel sind keine Jahre vorbelegt.
Ein Probelauf mit --dry-run liest nur; Schreiben protokolliert die IDs neben der DB.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

API_DIR = Path(__file__).resolve().parents[1]
if str(API_DIR) not in sys.path:
    sys.path.insert(0, str(API_DIR))

from app.core.config import settings
from app.core.operator_rules import rule_list

DATA_DIR = settings.data_dir

def _gesperrte_jahre() -> tuple[int, ...]:
    jahre = rule_list("tax_backfill_gesperrte_jahre")
    if any(type(jahr) is not int or not 1 <= jahr <= 9999 for jahr in jahre):
        raise SystemExit("FEHLER: tax_backfill_gesperrte_jahre braucht ganze Jahre zwischen 1 und 9999")
    return tuple(sorted(set(jahre)))

RATE_TOL = 0.0005
INLAND_19_ID = 'tr-de-19'
AUSFUHR_ID = 'tr-de-ausfuhr'
IG_ID = 'tr-de-frei-ig'

EU27 = (
    'AT', 'BE', 'BG', 'HR', 'CY', 'CZ', 'DK', 'EE', 'FI', 'FR', 'GR', 'HU',
    'IE', 'IT', 'LV', 'LT', 'LU', 'MT', 'NL', 'PL', 'PT', 'RO', 'SK', 'SI',
    'ES', 'SE',
)
EU_NON_AT = tuple(c for c in EU27 if c != 'AT')


def _v2_path(env: str) -> Path:
    return DATA_DIR / env / 'fynestra_v2.db'


def collect_assignments(con: sqlite3.Connection) -> list[tuple[str, str, str]]:
    """Liefert (beleg_id, tax_rate_id, regel) für alle deterministisch zuordenbaren,
    noch nicht klassifizierten Belege. Reine Lese-Operation."""
    con.row_factory = sqlite3.Row
    gesperrte_jahre = _gesperrte_jahre()
    eu_placeholders = ','.join('?' for _ in EU27)
    jahres_sperre_named = ','.join(f':jahr{i}' for i in range(len(gesperrte_jahre)))
    jahres_sperre_qmark = ','.join('?' for _ in gesperrte_jahre)
    params_inland = {'tol': RATE_TOL, 'inland': INLAND_19_ID,
                      **{f'jahr{i}': j for i, j in enumerate(gesperrte_jahre)}}

    r1_ids = con.execute(
        f"""
        SELECT id FROM belegtransaktion
        WHERE type = 'income' AND tax_rate_id IS NULL AND is_cancelled = 0
          AND ABS(ust_rate - 0.19) < :tol
          AND year NOT IN ({jahres_sperre_named})
          AND (shipment_origin IS NULL OR shipment_origin <> 'AT')
          AND (billing_land IS NULL OR billing_land = (
                SELECT UPPER(TRIM(COALESCE(land, ''))) FROM customer
                 WHERE id = belegtransaktion.customer_id))
          AND (COALESCE(source, '') <> 'woocommerce' OR shipment_origin IS NOT NULL
               OR shipment_origin_state IN ('no_goods', 'verified_none'))
          AND customer_id IN (SELECT id FROM customer WHERE land = 'DE')
          AND date >= (SELECT valid_from FROM tax_rate WHERE id = :inland)
          AND date <= COALESCE((SELECT valid_to FROM tax_rate WHERE id = :inland), '9999-12-31')
        """,
        params_inland,
    ).fetchall()
    assignments = [(r['id'], INLAND_19_ID, 'R1') for r in r1_ids]

    eu_non_at_ph_r3 = ','.join('?' for _ in EU_NON_AT)
    r3_rows = con.execute(
        f"""
        SELECT b.id AS beleg_id, t.id AS tax_rate_id
        FROM belegtransaktion b
        JOIN customer c ON b.customer_id = c.id
        JOIN tax_rate t
          ON t.treatment = 'oss' AND t.country = c.land
         AND b.date >= t.valid_from
         AND b.date <= COALESCE(t.valid_to, '9999-12-31')
        WHERE b.type = 'income' AND b.source = 'woocommerce'
          AND b.tax_rate_id IS NULL AND b.is_cancelled = 0
          AND c.land IN ({eu_non_at_ph_r3})
          AND (b.shipment_origin IS NULL OR b.shipment_origin <> 'AT')
          AND (b.billing_land IS NULL OR b.billing_land = UPPER(TRIM(COALESCE(c.land, ''))))
          AND (COALESCE(b.source, '') <> 'woocommerce' OR b.shipment_origin IS NOT NULL
               OR b.shipment_origin_state IN ('no_goods', 'verified_none'))
          AND COALESCE(NULLIF(TRIM(c.ust_idnr), ''), NULL) IS NULL
          AND ABS(b.ust_rate - t.rate) < ?
          AND b.year NOT IN ({jahres_sperre_qmark})
        """,
        (*EU_NON_AT, RATE_TOL, *gesperrte_jahre),
    ).fetchall()
    assignments += [(r['beleg_id'], r['tax_rate_id'], 'R3') for r in r3_rows]

    ausfuhr = con.execute(
        "SELECT valid_from, valid_to FROM tax_rate WHERE id = ?", (AUSFUHR_ID,)
    ).fetchone()
    if ausfuhr is not None:
        r4_rows = con.execute(
            f"""
            SELECT b.id FROM belegtransaktion b
            JOIN customer c ON b.customer_id = c.id
            WHERE b.type = 'income' AND b.tax_rate_id IS NULL AND b.is_cancelled = 0
              AND ABS(b.ust_rate - 0.0) < ?
              AND NULLIF(TRIM(c.land), '') IS NOT NULL
              AND UPPER(TRIM(c.land)) <> 'DE'
              AND UPPER(TRIM(c.land)) NOT IN ({eu_placeholders})
              AND (b.shipment_origin IS NULL OR b.shipment_origin <> 'AT')
              AND (b.billing_land IS NULL OR b.billing_land = UPPER(TRIM(COALESCE(c.land, ''))))
              AND (COALESCE(b.source, '') <> 'woocommerce' OR b.shipment_origin IS NOT NULL
               OR b.shipment_origin_state = 'verified_none')
              AND b.date >= ?
              AND b.date <= COALESCE(?, '9999-12-31')
              AND EXISTS (SELECT 1 FROM belegtransaktion_position pos
                          JOIN product p ON pos.product_id = p.id
                          WHERE pos.belegtransaktion_id = b.id AND p.type = 'physical')
              AND NOT EXISTS (SELECT 1 FROM belegtransaktion_position pos
                          JOIN product p ON pos.product_id = p.id
                          WHERE pos.belegtransaktion_id = b.id AND p.type = 'digital')
              AND b.year NOT IN ({jahres_sperre_qmark})
            """,
            (RATE_TOL, *EU27, ausfuhr['valid_from'], ausfuhr['valid_to'], *gesperrte_jahre),
        ).fetchall()
        assignments += [(r['id'], AUSFUHR_ID, 'R4') for r in r4_rows]

    ig = con.execute("SELECT valid_from, valid_to FROM tax_rate WHERE id = ?", (IG_ID,)).fetchone()
    if ig is not None:
        eu_non_at_placeholders = ','.join('?' for _ in EU_NON_AT)
        r5_rows = con.execute(
            f"""
            SELECT b.id FROM belegtransaktion b
            JOIN customer c ON b.customer_id = c.id
            WHERE b.type = 'income' AND b.source = 'woocommerce'
              AND b.tax_rate_id IS NULL AND b.is_cancelled = 0
              AND ABS(b.ust_rate - 0.0) < ?
              AND UPPER(TRIM(c.land)) IN ({eu_non_at_placeholders})
              AND NULLIF(TRIM(c.ust_idnr), '') IS NOT NULL
              AND (b.shipment_origin IS NULL OR b.shipment_origin <> 'AT')
              AND (b.billing_land IS NULL OR b.billing_land = UPPER(TRIM(COALESCE(c.land, ''))))
              AND (COALESCE(b.source, '') <> 'woocommerce' OR b.shipment_origin IS NOT NULL
               OR b.shipment_origin_state = 'verified_none')
              AND b.date >= ?
              AND b.date <= COALESCE(?, '9999-12-31')
              AND EXISTS (SELECT 1 FROM belegtransaktion_position pos
                          JOIN product p ON pos.product_id = p.id
                          WHERE pos.belegtransaktion_id = b.id AND p.type = 'physical')
              AND NOT EXISTS (SELECT 1 FROM belegtransaktion_position pos
                          JOIN product p ON pos.product_id = p.id
                          WHERE pos.belegtransaktion_id = b.id AND p.type <> 'physical')
              AND b.year NOT IN ({jahres_sperre_qmark})
            """,
            (RATE_TOL, *EU_NON_AT, ig['valid_from'], ig['valid_to'], *gesperrte_jahre),
        ).fetchall()
        assignments += [(r['id'], IG_ID, 'R5') for r in r5_rows]
    return assignments


def backfill(env: str, dry_run: bool) -> int:
    v2_path = _v2_path(env)
    if not v2_path.exists():
        print(f'FEHLER: v2-DB fehlt: {v2_path}', file=sys.stderr)
        return 2
    ts = datetime.now().strftime('%Y%m%d-%H%M%S')
    audit_path = v2_path.parent / f'tax_backfill_audit_{ts}.csv'
    return run_backfill(v2_path, dry_run, label=f'env={env}', audit_path=audit_path)


def run_backfill(v2_path: Path, dry_run: bool, label: str = '',
                 audit_path: Path | None = None) -> int:
    """Pfadbasierter Kern (testbar auf Kopien). Gibt einen Exit-Code zurück."""
    con = sqlite3.connect(v2_path.resolve().as_uri() + ('?mode=ro' if dry_run else '?mode=rw'), uri=True)
    con.row_factory = sqlite3.Row
    try:
        con.execute('PRAGMA foreign_keys = ON')
        if con.execute("SELECT 1 FROM tax_rate WHERE id = ?", (INLAND_19_ID,)).fetchone() is None:
            print(f'FEHLER: tax_rate-Eintrag {INLAND_19_ID} fehlt - Migration 012 nötig.',
                  file=sys.stderr)
            return 2

        total = con.execute('SELECT COUNT(*) FROM belegtransaktion').fetchone()[0]
        before = con.execute(
            'SELECT COUNT(*) FROM belegtransaktion WHERE tax_rate_id IS NOT NULL'
        ).fetchone()[0]

        assignments = collect_assignments(con)

        ids = [a[0] for a in assignments]
        if len(set(ids)) != len(ids):
            print('FEHLER: Beleg mehrfach getroffen (mehrdeutige Zuordnung) - Abbruch.',
                  file=sys.stderr)
            return 3

        n_r1 = sum(1 for a in assignments if a[2] == 'R1')
        n_r3 = sum(1 for a in assignments if a[2] == 'R3')
        n_r4 = sum(1 for a in assignments if a[2] == 'R4')
        n_r5 = sum(1 for a in assignments if a[2] == 'R5')
        print(f'[{label}] Belege gesamt: {total}, bereits klassifiziert: {before}')
        print(f'  R1 income DE 19%       -> tr-de-19      : {n_r1}')
        print(f'  R3 income EU-B2C OSS   -> oss/land      : {n_r3}')
        print(f'  R4 income Drittl. Ware -> tr-de-ausfuhr : {n_r4}')
        print(f'  R5 income EU-B2B ig.L. -> tr-de-frei-ig : {n_r5}')
        print(f'  Summe deterministisch                  : {len(assignments)}')

        if dry_run:
            print('  (dry-run: nichts geschrieben)')
            return 0

        if not assignments:
            print('  nichts zu schreiben.')
            return 0

        con.isolation_level = None
        con.execute('BEGIN IMMEDIATE')
        jahre_literal = ','.join(str(j) for j in _gesperrte_jahre())
        cur = con.executemany(
            'UPDATE belegtransaktion SET tax_rate_id = ? '
            'WHERE id = ? AND tax_rate_id IS NULL AND is_cancelled = 0 '
            "AND (shipment_origin IS NULL OR shipment_origin <> 'AT') "
            "AND (billing_land IS NULL OR billing_land = (SELECT UPPER(TRIM(COALESCE(land, ''))) FROM customer WHERE id = belegtransaktion.customer_id)) "
            "AND (COALESCE(source, '') <> 'woocommerce' "
            "     OR shipment_origin IS NOT NULL "
            "     OR shipment_origin_state IN ('no_goods', 'verified_none')) "
            f"AND year NOT IN ({jahre_literal})",
            [(trid, bid) for bid, trid, _ in assignments],
        )
        changed = cur.rowcount
        if changed != len(assignments):
            con.rollback()
            print(f'FEHLER: erwartet {len(assignments)} Updates, tatsächlich {changed} - '
                  f'Rollback (Datenstand hat sich zwischen Lese- und Schreibphase geändert).',
                  file=sys.stderr)
            return 4
        con.commit()

        if audit_path is not None:
            with open(audit_path, 'w', encoding='utf-8') as fh:
                fh.write('beleg_id,tax_rate_id,regel\n')
                for bid, trid, regel in assignments:
                    fh.write(f'{bid},{trid},{regel}\n')
            print(f'  Audit-Spur: {audit_path} ({len(assignments)} IDs)')

        after = con.execute(
            'SELECT COUNT(*) FROM belegtransaktion WHERE tax_rate_id IS NOT NULL'
        ).fetchone()[0]
        print(f'  geschrieben: {after - before} neue Zuordnungen (jetzt {after}/{total} klassifiziert)')
        return 0
    finally:
        con.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--env', default='dev', choices=['live', 'dev', 'demo'],
                    help='Ziel-Umgebung (Default: dev)')
    ap.add_argument('--dry-run', action='store_true', help='nur berichten, nichts schreiben')
    args = ap.parse_args()
    return backfill(args.env, args.dry_run)


if __name__ == '__main__':
    raise SystemExit(main())
