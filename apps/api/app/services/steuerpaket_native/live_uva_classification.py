"""Rule based live-UVA classification helpers.

The filed UStVA values are only a reconciliation oracle. This module derives
classification changes from record attributes: customer/vendor country, source,
amounts, invoice/date fields and existing DATEV export metadata. It never reads
``ustva_authority`` and it does not calculate replacement UVA totals.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import sqlite3
from typing import Iterable

from app.core.operator_rules import rule_list, rule_strings
from app.services.tax_13b import is_junk_name, treatment_for_land


RATE_TOL = 0.0005
EU27 = (
    'AT', 'BE', 'BG', 'HR', 'CY', 'CZ', 'DK', 'EE', 'FI', 'FR', 'GR', 'HU',
    'IE', 'IT', 'LV', 'LT', 'LU', 'MT', 'NL', 'PL', 'PT', 'RO', 'SK', 'SI',
    'ES', 'SE',
)
EU_NON_AT = tuple(code for code in EU27 if code != 'AT')

INLAND_19_ID = 'tr-de-19'
OSS_TREATMENT = 'oss'
AUSFUHR_ID = 'tr-de-ausfuhr'
IG_ID = 'tr-de-frei-ig'

@dataclass(frozen=True)
class ClassificationAction:
    action: str
    target_table: str
    target_id: str
    field: str
    new_value: str | int
    rule: str
    reason: str
    evidence: dict


def period_window(period: str) -> tuple[str, str]:
    year_text, suffix = period.split('-')
    year = int(year_text)
    if suffix.startswith('Q'):
        quarter = int(suffix[1:])
        start_month = (quarter - 1) * 3 + 1
        end_month = start_month + 3
    else:
        start_month = int(suffix)
        end_month = start_month + 1
    start = f'{year:04d}-{start_month:02d}-01'
    if end_month > 12:
        end = f'{year + 1:04d}-{end_month - 12:02d}-01'
    else:
        end = f'{year:04d}-{end_month:02d}-01'
    return start, end


def _table_exists(con: sqlite3.Connection, name: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def _period_clause(periods: Iterable[str]) -> tuple[str, list[str]]:
    params: list[str] = []
    clauses: list[str] = []
    for period in periods:
        start, end = period_window(period)
        clauses.append('(b.date >= ? AND b.date < ?)')
        params.extend([start, end])
    if not clauses:
        return '', []
    return ' AND (' + ' OR '.join(clauses) + ')', params


def _norm(value: str | None) -> str:
    return (value or '').strip().lower()


# Allgemeine Länderzuordnungen großer Plattformen. Weitere Lieferanten werden
# ausschließlich über die private Regeldatei konfiguriert. Die steuerliche
# Behandlung entscheidet weiterhin tax_report_repo anhand des Belegs.
CONFIDENT_VENDOR_LANDS: tuple[tuple[str, str, str], ...] = (
    ('google commerce limited', 'IE', 'supplier name is Google Commerce Limited'),
    ('apple international', 'IE', 'supplier name is Apple International Ltd'),
    ('apple distribution international', 'IE', 'supplier name is Apple Distribution International Ltd'),
    ('meta platforms ireland', 'IE', 'supplier name is Meta Platforms Ireland'),
    ('woocommerce ireland', 'IE', 'supplier name is WooCommerce Ireland'),
    ('dropbox international', 'IE', 'supplier name is Dropbox International'),
    ('anthropic', 'US', 'supplier name is Anthropic'),
    ('openai', 'US', 'supplier name is OpenAI'),
    ('xai', 'US', 'supplier name is xAI'),
    ('eleven labs', 'US', 'supplier name is Eleven Labs'),
    ('elevenlabs', 'US', 'supplier name is ElevenLabs'),
    ('upwork', 'US', 'supplier name is Upwork'),
    ('zoom communications', 'US', 'supplier name is Zoom Communications'),
    ('perplexity', 'US', 'supplier name is Perplexity'),
    ('udemy', 'US', 'supplier name is Udemy'),
    ('coursera', 'US', 'supplier name is Coursera'),
    ('canva', 'AU', 'supplier name is Canva'),
)

RC_SERVICE_HINTS = (
    'anthropic', 'openai', 'xai', 'eleven labs', 'elevenlabs',
    'upwork', 'zoom communications', 'perplexity',
    'udemy', 'coursera', 'canva', 'google commerce',
    'meta platforms', 'woocommerce ireland', 'dropbox international',
)


def confident_land_for_vendor(name: str | None) -> tuple[str, str] | None:
    if is_junk_name(name):
        return None
    lowered = _norm(name)
    if lowered.startswith('apple /'):
        return None
    configured = [tuple(row) for row in rule_list('vendor_countries')
                  if isinstance(row, list) and len(row) == 3
                  and all(isinstance(value, str) and value.strip() for value in row)]
    for needle, land, reason in (*configured, *CONFIDENT_VENDOR_LANDS):
        if needle.lower().strip() in lowered:
            return land.upper().strip(), reason
    return None


def _is_service_vendor(name: str | None) -> bool:
    lowered = _norm(name)
    return any(needle.lower() in lowered
               for needle in (*RC_SERVICE_HINTS, *rule_strings('rc_service_vendors')))


def _already_review_marked(row: sqlite3.Row, rule: str) -> bool:
    return int(row['needs_review'] or 0) == 1 and f'"rule": "{rule}"' in (row['notes'] or '')


def collect_income_actions(con: sqlite3.Connection, periods: Iterable[str]) -> list[ClassificationAction]:
    con.row_factory = sqlite3.Row
    period_sql, period_params = _period_clause(periods)
    actions: list[ClassificationAction] = []

    for row in con.execute(
        """
        SELECT b.id, b.date, b.ust_rate, c.land
        FROM belegtransaktion b
        JOIN customer c ON c.id = b.customer_id
        WHERE b.type = 'income'
          AND b.tax_rate_id IS NULL
          AND COALESCE(b.is_cancelled, 0) = 0
          AND ABS(COALESCE(b.ust_rate, -1) - 0.19) < ?
          AND UPPER(TRIM(COALESCE(c.land, ''))) = 'DE'
          -- Derselbe Guard wie in income_eu_b2c_oss und income_eu_b2b_physical_ig_lieferung:
          -- ein Beleg mit oesterreichischer Warenherkunft darf keine deutsche tax_rate_id
          -- bekommen, sonst traegt er zwei Steuerwahrheiten - der AT-Ledger-Fall (Kz.022
          -- oder Kz.81) UND die deutsche Inlandsklassifikation. fetch_belegliste prueft
          -- tax_rate_id vor der Ledger-Jurisdiktion, der Widerspruch waere in keinem Report
          -- sichtbar. Die Regel war die einzige Income-Regel ohne diesen Guard; erreichbar
          -- wurde die Luecke, seit shipment_origin aus der Warenbewegung statt aus dem
          -- Kundenland kommt (ein AT-Produkt mit deutschem Ziel wird mit 19 Prozent
          -- fakturiert).
          AND (b.shipment_origin IS NULL OR b.shipment_origin <> 'AT')
          -- ⛔ Zielland-Abweichung: die Income-Regeln klassifizieren nach dem Kundenstamm-Land,
          -- das Ledger nach COALESCE(billing_land, c.land). Solange beide gleich sind, ist das
          -- dasselbe. Weichen sie ab - Kunde in DE registriert, Lieferung nach PL -, koennte
          -- diese Regel eine Jurisdiktion vergeben, die zur Warenbewegung nicht passt, und bei
          -- gleichem Steuersatz sogar unbemerkt das falsche Land treffen (Codex-Review
          -- 21.08.2026, Runde 3, P1). Statt zu raten greift dann keine Regel: der Beleg bleibt
          -- in der Lueckenliste und wird fachlich geklaert. Ob die Regeln kuenftig ganz auf das
          -- Bestimmungsland umgestellt werden, ist ein eigener Slice mit eigener steuerlicher
          -- Prüfung.
          AND (b.billing_land IS NULL OR b.billing_land = UPPER(TRIM(COALESCE(c.land, ''))))
          -- ⛔ Ab 2026: ein WooCommerce-Warenumsatz ohne bekannte Herkunft wird nicht
          -- automatisch klassifiziert. NULL heisst seit dem Versandherkunft-Slice
          -- ausdruecklich "unaufgeloest", nicht "nachgewiesen deutsch" - eine automatische
          -- deutsche Behandlung waere daraus geraten. Der Beleg bleibt in der Lueckenliste
          -- und wird fachlich geklärt. Die Datumsgrenze erhält das Verhalten für ältere Belege.
          -- ⛔ Positivliste, nicht Negativliste: durchgelassen wird nur, wofür ein Zustand
          -- das leere Feld ausdrücklich BELEGT - `no_goods` (keine Warenbewegung, also
          -- keine Herkunft nötig) und `verified_none` (fachlich geprüft). Ein Beleg
          -- ohne Zustand bleibt gesperrt wie vor Migration 099. Eine Negativliste
          -- (`COALESCE(state,'') <> 'unresolved'`) haette NULL durchgelassen und damit aus
          -- einem leeren Zustandsfeld "niemand hat widersprochen" geschlossen - genau der
          -- Fehlschluss aus einem leeren Feld. Nur ein belegter Zustand gibt die Regel frei.
          AND (b.date < '2026-01-01' OR COALESCE(b.source, '') <> 'woocommerce' OR b.shipment_origin IS NOT NULL
               OR b.shipment_origin_state IN ('no_goods', 'verified_none'))
          AND b.date >= (SELECT valid_from FROM tax_rate WHERE id = ?)
          AND b.date <= COALESCE((SELECT valid_to FROM tax_rate WHERE id = ?), '9999-12-31')
        """ + period_sql,
        [RATE_TOL, INLAND_19_ID, INLAND_19_ID, *period_params],
    ):
        actions.append(ClassificationAction(
            action='set_tax_rate',
            target_table='belegtransaktion',
            target_id=row['id'],
            field='tax_rate_id',
            new_value=INLAND_19_ID,
            rule='income_de_19',
            reason='DE-Ausgangsumsatz mit praktisch exakt 19 Prozent USt',
            evidence={'date': row['date'], 'customer_land': row['land'], 'ust_rate': row['ust_rate']},
        ))

    eu_non_at_ph = ','.join('?' for _ in EU_NON_AT)
    for row in con.execute(
        f"""
        SELECT b.id, b.date, b.ust_rate, c.land, c.ust_idnr, t.id AS tax_rate_id
        FROM belegtransaktion b
        JOIN customer c ON c.id = b.customer_id
        JOIN tax_rate t
          ON t.treatment = ?
         AND t.country = c.land
         AND b.date >= t.valid_from
         AND b.date <= COALESCE(t.valid_to, '9999-12-31')
        WHERE b.type = 'income'
          AND b.source = 'woocommerce'
          AND b.tax_rate_id IS NULL
          AND COALESCE(b.is_cancelled, 0) = 0
          AND UPPER(TRIM(c.land)) IN ({eu_non_at_ph})
          AND (b.shipment_origin IS NULL OR b.shipment_origin <> 'AT')
          -- Zielland-Abweichung: siehe income_de_19 - weicht das Lieferland vom
          -- Kundenstamm-Land ab, klassifiziert keine Regel automatisch.
          AND (b.billing_land IS NULL OR b.billing_land = UPPER(TRIM(COALESCE(c.land, ''))))
          -- Wie in income_de_19: ab 2026 kein Automatismus ohne bekannte Warenherkunft.
          AND (b.date < '2026-01-01' OR COALESCE(b.source, '') <> 'woocommerce' OR b.shipment_origin IS NOT NULL
               OR b.shipment_origin_state IN ('no_goods', 'verified_none'))
          AND COALESCE(NULLIF(TRIM(c.ust_idnr), ''), NULL) IS NULL
          AND ABS(COALESCE(b.ust_rate, -1) - t.rate) < ?
        """ + period_sql,
        [OSS_TREATMENT, *EU_NON_AT, RATE_TOL, *period_params],
    ):
        actions.append(ClassificationAction(
            action='set_tax_rate',
            target_table='belegtransaktion',
            target_id=row['id'],
            field='tax_rate_id',
            new_value=row['tax_rate_id'],
            rule='income_eu_b2c_oss',
            reason='EU-B2C-WooCommerce-Umsatz mit Landessatz; AT bewusst ausgeschlossen',
            evidence={'date': row['date'], 'customer_land': row['land'], 'ust_rate': row['ust_rate']},
        ))

    if _table_exists(con, 'belegtransaktion_position') and _table_exists(con, 'product'):
        eu_ph = ','.join('?' for _ in EU27)
        ausfuhr = con.execute('SELECT valid_from, valid_to FROM tax_rate WHERE id=?', (AUSFUHR_ID,)).fetchone()
        if ausfuhr is not None:
            for row in con.execute(
                f"""
                SELECT b.id, b.date, c.land
                FROM belegtransaktion b
                JOIN customer c ON c.id = b.customer_id
                WHERE b.type = 'income'
                  AND b.tax_rate_id IS NULL
                  AND COALESCE(b.is_cancelled, 0) = 0
                  AND ABS(COALESCE(b.ust_rate, -1) - 0.0) < ?
                  AND NULLIF(TRIM(c.land), '') IS NOT NULL
                  AND UPPER(TRIM(c.land)) <> 'DE'
                  AND UPPER(TRIM(c.land)) NOT IN ({eu_ph})
                  -- Zweite Instanz derselben Klasse wie bei income_de_19: eine Ausfuhr aus
                  -- Oesterreich ist keine DEUTSCHE Ausfuhr nach Paragraf 4 Nr. 1a UStG. Ohne
                  -- diesen Guard bekaeme ein Beleg mit oesterreichischer Warenherkunft die
                  -- deutsche AUSFUHR_ID und traege damit zwei Steuerwahrheiten zugleich.
                  -- Betroffen ist real der Zweig `at-bei-at-ch` mit Lieferland CH.
                  AND (b.shipment_origin IS NULL OR b.shipment_origin <> 'AT')
                  -- Zielland-Abweichung: siehe income_de_19 - weicht das Lieferland vom
                  -- Kundenstamm-Land ab, klassifiziert keine Regel automatisch.
                  AND (b.billing_land IS NULL OR b.billing_land = UPPER(TRIM(COALESCE(c.land, ''))))
                  -- Wie in income_de_19: ab 2026 kein Automatismus ohne bekannte Warenherkunft.
                  -- ⛔ `no_goods` gilt hier NICHT als Freigabe: dieser Zustand sagt "diese
                  -- Bestellung bewegt keine Ware", und diese Regel setzt unten ausdrücklich
                  -- eine physische Position voraus. Beides zusammen ist ein Widerspruch
                  -- zwischen zwei Datenquellen, keine Grundlage für eine automatische
                  -- Klassifikation - der Beleg bleibt in der Lückenliste und wird geklärt
                  -- (Codex-Review 25.08.2026, Runde 8, P1). Offen bleibt nur
                  -- `verified_none`: dort ist die leere Herkunft dokumentiert geprüft.
                  AND (b.date < '2026-01-01' OR COALESCE(b.source, '') <> 'woocommerce' OR b.shipment_origin IS NOT NULL
               OR b.shipment_origin_state = 'verified_none')
                  AND b.date >= ?
                  AND b.date <= COALESCE(?, '9999-12-31')
                  AND EXISTS (
                      SELECT 1 FROM belegtransaktion_position pos
                      JOIN product p ON p.id = pos.product_id
                      WHERE pos.belegtransaktion_id = b.id AND p.type = 'physical'
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM belegtransaktion_position pos
                      JOIN product p ON p.id = pos.product_id
                      WHERE pos.belegtransaktion_id = b.id AND p.type = 'digital'
                  )
                """ + period_sql,
                [RATE_TOL, *EU27, ausfuhr['valid_from'], ausfuhr['valid_to'], *period_params],
            ):
                actions.append(ClassificationAction(
                    action='set_tax_rate',
                    target_table='belegtransaktion',
                    target_id=row['id'],
                    field='tax_rate_id',
                    new_value=AUSFUHR_ID,
                    rule='income_third_country_physical_export',
                    reason='Drittland, 0 Prozent, eindeutig physische Ware',
                    evidence={'date': row['date'], 'customer_land': row['land']},
                ))

        ig = con.execute('SELECT valid_from, valid_to FROM tax_rate WHERE id=?', (IG_ID,)).fetchone()
        if ig is not None:
            eu_non_at_ph_ig = ','.join('?' for _ in EU_NON_AT)
            for row in con.execute(
                f"""
                SELECT b.id, b.date, c.land, c.ust_idnr
                FROM belegtransaktion b
                JOIN customer c ON c.id = b.customer_id
                WHERE b.type = 'income'
                  AND b.source = 'woocommerce'
                  AND b.tax_rate_id IS NULL
                  AND COALESCE(b.is_cancelled, 0) = 0
                  AND ABS(COALESCE(b.ust_rate, -1) - 0.0) < ?
                  AND UPPER(TRIM(c.land)) IN ({eu_non_at_ph_ig})
                  AND NULLIF(TRIM(c.ust_idnr), '') IS NOT NULL
                  AND (b.shipment_origin IS NULL OR b.shipment_origin <> 'AT')
                  -- Zielland-Abweichung: siehe income_de_19 - weicht das Lieferland vom
                  -- Kundenstamm-Land ab, klassifiziert keine Regel automatisch.
                  AND (b.billing_land IS NULL OR b.billing_land = UPPER(TRIM(COALESCE(c.land, ''))))
                  -- Wie in income_de_19: ab 2026 kein Automatismus ohne bekannte Warenherkunft.
                  -- ⛔ `no_goods` gilt hier NICHT als Freigabe: dieser Zustand sagt "diese
                  -- Bestellung bewegt keine Ware", und diese Regel setzt unten ausdrücklich
                  -- eine physische Position voraus. Beides zusammen ist ein Widerspruch
                  -- zwischen zwei Datenquellen, keine Grundlage für eine automatische
                  -- Klassifikation - der Beleg bleibt in der Lückenliste und wird geklärt
                  -- (Codex-Review 25.08.2026, Runde 8, P1). Offen bleibt nur
                  -- `verified_none`: dort ist die leere Herkunft dokumentiert geprüft.
                  AND (b.date < '2026-01-01' OR COALESCE(b.source, '') <> 'woocommerce' OR b.shipment_origin IS NOT NULL
               OR b.shipment_origin_state = 'verified_none')
                  AND b.date >= ?
                  AND b.date <= COALESCE(?, '9999-12-31')
                  AND EXISTS (
                      SELECT 1 FROM belegtransaktion_position pos
                      JOIN product p ON p.id = pos.product_id
                      WHERE pos.belegtransaktion_id = b.id AND p.type = 'physical'
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM belegtransaktion_position pos
                      JOIN product p ON p.id = pos.product_id
                      WHERE pos.belegtransaktion_id = b.id AND p.type <> 'physical'
                  )
                """ + period_sql,
                [RATE_TOL, *EU_NON_AT, ig['valid_from'], ig['valid_to'], *period_params],
            ):
                actions.append(ClassificationAction(
                    action='set_tax_rate',
                    target_table='belegtransaktion',
                    target_id=row['id'],
                    field='tax_rate_id',
                    new_value=IG_ID,
                    rule='income_eu_b2b_physical_ig_lieferung',
                    reason='EU-B2B mit USt-IdNr, 0 Prozent, eindeutig physische Ware',
                    evidence={'date': row['date'], 'customer_land': row['land'], 'ust_idnr': row['ust_idnr']},
                ))

    return actions


def collect_vendor_land_actions(con: sqlite3.Connection, periods: Iterable[str]) -> list[ClassificationAction]:
    con.row_factory = sqlite3.Row
    period_sql, period_params = _period_clause(periods)
    rows = con.execute(
        """
        SELECT DISTINCT v.id, v.name, v.land
        FROM vendor v
        JOIN belegtransaktion b ON b.vendor_id = v.id
        WHERE COALESCE(b.is_cancelled, 0) = 0
          AND b.type = 'expense'
        """ + period_sql,
        period_params,
    ).fetchall()
    actions: list[ClassificationAction] = []
    for row in rows:
        resolved = confident_land_for_vendor(row['name'])
        if not resolved:
            continue
        land, reason = resolved
        if (row['land'] or '').strip().upper() == land:
            continue
        actions.append(ClassificationAction(
            action='set_vendor_land',
            target_table='vendor',
            target_id=row['id'],
            field='land',
            new_value=land,
            rule='confident_vendor_country',
            reason=reason,
            evidence={'vendor_name': row['name'], 'old_land': row['land'], 'new_land': land},
        ))
    return actions


def collect_reverse_charge_actions(
    con: sqlite3.Connection,
    periods: Iterable[str],
    vendor_land_overrides: dict[str, str] | None = None,
) -> list[ClassificationAction]:
    con.row_factory = sqlite3.Row
    overrides = vendor_land_overrides or {}
    period_sql, period_params = _period_clause(periods)
    rows = con.execute(
        """
        SELECT b.id, b.date, b.source, b.invoice_number, b.external_id, b.beleg_path,
               b.needs_review, b.notes,
               b.netto, b.ust_amount, b.ust_rate,
               v.id AS vendor_id, v.name AS vendor_name, v.land AS vendor_land
        FROM belegtransaktion b
        JOIN vendor v ON v.id = b.vendor_id
        WHERE b.type = 'expense'
          AND b.tax_rate_id IS NULL
          AND COALESCE(b.is_cancelled, 0) = 0
          AND b.source IN ('lexoffice', 'vision')
          AND COALESCE(b.netto, 0) > 0
          AND ABS(COALESCE(b.ust_amount, 0)) < 0.005
        """ + period_sql,
        period_params,
    ).fetchall()
    candidates: list[tuple[sqlite3.Row, str, str, str]] = []
    for row in rows:
        if is_junk_name(row['vendor_name']) or not _is_service_vendor(row['vendor_name']):
            continue
        land = overrides.get(row['vendor_id'])
        evidence_reason = 'vendor.land'
        if land is None:
            resolved = confident_land_for_vendor(row['vendor_name'])
            if resolved:
                land, evidence_reason = resolved[0], resolved[1]
            else:
                land = row['vendor_land']
        tax_rate_id = treatment_for_land(land)
        if tax_rate_id is None:
            continue
        candidates.append((row, land, evidence_reason, tax_rate_id))

    group_counts: dict[tuple, int] = {}
    for row, _, _, _ in candidates:
        key = (
            row['vendor_id'],
            row['date'],
            row['source'],
            round(float(row['netto'] or 0), 2),
            round(float(row['ust_amount'] or 0), 2),
        )
        group_counts[key] = group_counts.get(key, 0) + 1

    actions: list[ClassificationAction] = []
    for row, land, evidence_reason, tax_rate_id in candidates:
        key = (
            row['vendor_id'],
            row['date'],
            row['source'],
            round(float(row['netto'] or 0), 2),
            round(float(row['ust_amount'] or 0), 2),
        )
        evidence = {
            'date': row['date'],
            'source': row['source'],
            'vendor_name': row['vendor_name'],
            'land': land,
            'land_evidence': evidence_reason,
            'netto': row['netto'],
            'ust_amount': row['ust_amount'],
            'ust_rate': row['ust_rate'],
            'invoice_number': row['invoice_number'],
            'external_id': row['external_id'],
            'beleg_path': row['beleg_path'],
        }
        if group_counts[key] > 1:
            if _already_review_marked(row, 'ambiguous_reverse_charge_duplicate'):
                continue
            actions.append(ClassificationAction(
                action='mark_review',
                target_table='belegtransaktion',
                target_id=row['id'],
                field='needs_review',
                new_value=1,
                rule='ambiguous_reverse_charge_duplicate',
                reason='Mehrere §13b-Kandidaten mit gleichem Lieferant/Datum/Betrag; keine automatische Dubletten-Entscheidung',
                evidence={**evidence, 'duplicate_group_count': group_counts[key]},
            ))
            continue
        actions.append(ClassificationAction(
            action='set_tax_rate',
            target_table='belegtransaktion',
            target_id=row['id'],
            field='tax_rate_id',
            new_value=tax_rate_id,
            rule='expense_foreign_b2b_service_reverse_charge',
            reason='Auslaendischer B2B-Dienstleister, netto ohne deutsche USt; §13b konservativ ableitbar',
            evidence=evidence,
        ))
    return actions


def collect_review_actions(
    con: sqlite3.Connection,
    periods: Iterable[str],
    vendor_land_overrides: dict[str, str] | None = None,
) -> list[ClassificationAction]:
    con.row_factory = sqlite3.Row
    overrides = vendor_land_overrides or {}
    period_sql, period_params = _period_clause(periods)
    rows = con.execute(
        """
        SELECT b.id, b.date, b.source, b.invoice_number, b.needs_review, b.notes, b.netto, b.brutto,
               b.ust_amount, b.ust_rate, v.id AS vendor_id, v.name AS vendor_name, v.land AS vendor_land
        FROM belegtransaktion b
        JOIN vendor v ON v.id = b.vendor_id
        WHERE b.type = 'expense'
          AND COALESCE(b.is_cancelled, 0) = 0
          AND b.source = 'lexoffice'
          AND COALESCE(b.ust_amount, 0) <> 0
        """ + period_sql,
        period_params,
    ).fetchall()
    actions: list[ClassificationAction] = []
    for row in rows:
        land = overrides.get(row['vendor_id'], row['vendor_land'])
        if (land or '').strip().upper() in ('', 'DE'):
            continue
        if _already_review_marked(row, 'foreign_supplier_with_vat_amount'):
            continue
        actions.append(ClassificationAction(
            action='mark_review',
            target_table='belegtransaktion',
            target_id=row['id'],
            field='needs_review',
            new_value=1,
            rule='foreign_supplier_with_vat_amount',
            reason='Auslaendischer Lieferant mit ausgewiesener USt bleibt Klaerfall; keine deutsche KZ66-Autouebernahme',
            evidence={
                'date': row['date'],
                'invoice_number': row['invoice_number'],
                'vendor_name': row['vendor_name'],
                'land': land,
                'brutto': row['brutto'],
                'netto': row['netto'],
                'ust_amount': row['ust_amount'],
                'ust_rate': row['ust_rate'],
            },
        ))
    return actions


def collect_classification_actions(
    con: sqlite3.Connection,
    periods: Iterable[str] = (),
) -> list[ClassificationAction]:
    periods = tuple(periods)
    if not periods:
        return []
    vendor_actions = collect_vendor_land_actions(con, periods)
    land_overrides = {
        action.target_id: str(action.new_value)
        for action in vendor_actions
        if action.target_table == 'vendor' and action.field == 'land'
    }
    actions = [
        *vendor_actions,
        *collect_income_actions(con, periods),
        *collect_reverse_charge_actions(con, periods, land_overrides),
        *collect_review_actions(con, periods, land_overrides),
    ]
    seen: set[tuple[str, str, str]] = set()
    deduped: list[ClassificationAction] = []
    for action in actions:
        key = (action.target_table, action.target_id, action.field)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(action)
    return deduped


def action_to_dict(action: ClassificationAction) -> dict:
    return {
        'action': action.action,
        'target_table': action.target_table,
        'target_id': action.target_id,
        'field': action.field,
        'new_value': action.new_value,
        'rule': action.rule,
        'reason': action.reason,
        'evidence': action.evidence,
    }


def action_note(action: ClassificationAction) -> str:
    return 'steuerpaket-live-uva-classification: ' + json.dumps(
        {
            'rule': action.rule,
            'reason': action.reason,
            'evidence': action.evidence,
        },
        ensure_ascii=False,
        sort_keys=True,
    )
