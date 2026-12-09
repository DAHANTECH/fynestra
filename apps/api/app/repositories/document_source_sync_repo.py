"""Source sync status and payment-context persistence for the Belege-Zentrale."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional
import json
import uuid

import aiosqlite

_VALID_SOURCES = {'fyrst_csv', 'receipt_inbox', 'google_drive', 'paypal', 'stripe', 'woocommerce', 'gmail', 'hubspot'}
_VALID_STATUS = {'success', 'partial', 'error', 'noop'}


@dataclass(frozen=True)
class DocumentSourceSyncEventInput:
    source: str
    action: str
    status: str
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    item_count: int = 0
    imported_count: int = 0
    updated_count: int = 0
    duplicate_count: int = 0
    fee_count: int = 0
    error_count: int = 0
    message: Optional[str] = None


@dataclass(frozen=True)
class DocumentSourceSyncStatusResult:
    source: str
    action: str
    status: str
    last_synced_at: str
    period_start: Optional[str]
    period_end: Optional[str]
    item_count: int
    imported_count: int
    updated_count: int
    duplicate_count: int
    fee_count: int
    error_count: int
    message: Optional[str]


@dataclass(frozen=True)
class PaymentSourceItemInput:
    source: str
    external_id: str
    occurred_at: Optional[str]
    gross_amount: Optional[float]
    fee_amount: float
    net_amount: Optional[float]
    currency: Optional[str]
    status: Optional[str]
    raw_kind: Optional[str]
    counterparty: Optional[str]
    description: Optional[str]
    raw: dict


@dataclass(frozen=True)
class PaymentSourceUpsertResult:
    seen: int
    inserted: int
    updated: int
    duplicate: int
    fee_count: int


def _validate_non_negative(name: str, value: int) -> None:
    if value < 0:
        raise ValueError('{} darf nicht negativ sein'.format(name))


def _validate_optional_date(name: str, value: Optional[str]) -> None:
    if value is None:
        return
    if len(value) != 10 or value[4] != '-' or value[7] != '-':
        raise ValueError('{} ist kein gueltiges Datum.'.format(name))


async def record_document_source_sync_event(
    db: aiosqlite.Connection,
    data: DocumentSourceSyncEventInput,
) -> str:
    if data.source not in _VALID_SOURCES:
        raise ValueError('Sync-Quelle ist ungueltig.')
    if data.status not in _VALID_STATUS:
        raise ValueError('Sync-Status ist ungueltig.')
    _validate_optional_date('period_start', data.period_start)
    _validate_optional_date('period_end', data.period_end)
    for name in ('item_count', 'imported_count', 'updated_count', 'duplicate_count', 'fee_count', 'error_count'):
        _validate_non_negative(name, getattr(data, name))

    event_id = 'dsse-{}'.format(uuid.uuid4().hex[:12])
    await db.execute(
        """
        INSERT INTO document_source_sync_event (
            id, source, action, status, period_start, period_end, item_count,
            imported_count, updated_count, duplicate_count, fee_count, error_count, message
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            event_id,
            data.source,
            data.action,
            data.status,
            data.period_start,
            data.period_end,
            data.item_count,
            data.imported_count,
            data.updated_count,
            data.duplicate_count,
            data.fee_count,
            data.error_count,
            data.message,
        ),
    )
    return event_id


async def fetch_latest_document_source_sync_status(
    db: aiosqlite.Connection,
    year: Optional[int] = None,
) -> list[DocumentSourceSyncStatusResult]:
    db.row_factory = aiosqlite.Row
    period_start = f'{year}-01-01' if year is not None else ''
    period_end = f'{year}-12-31' if year is not None else ''
    rows = await (await db.execute(
        """
        WITH filtered AS (
            SELECT rowid AS event_rowid, *
            FROM document_source_sync_event
            WHERE ? IS NULL
               OR (
                    COALESCE(period_start, '0000-01-01') <= ?
                AND COALESCE(period_end, '9999-12-31') >= ?
               )
        )
        SELECT e.*
        FROM filtered e
        WHERE e.event_rowid = (
            SELECT e2.event_rowid
            FROM filtered e2
            WHERE e2.source = e.source
            ORDER BY e2.occurred_at DESC, e2.event_rowid DESC
            LIMIT 1
        )
        ORDER BY e.source
        """,
        (year, period_end, period_start),
    )).fetchall()
    return [
        DocumentSourceSyncStatusResult(
            source=str(row['source']),
            action=str(row['action']),
            status=str(row['status']),
            last_synced_at=str(row['occurred_at']),
            period_start=row['period_start'],
            period_end=row['period_end'],
            item_count=int(row['item_count']),
            imported_count=int(row['imported_count']),
            updated_count=int(row['updated_count']),
            duplicate_count=int(row['duplicate_count']),
            fee_count=int(row['fee_count']),
            error_count=int(row['error_count']),
            message=row['message'],
        )
        for row in rows
    ]


async def upsert_payment_source_items(
    db: aiosqlite.Connection,
    source: str,
    items: list[PaymentSourceItemInput],
) -> PaymentSourceUpsertResult:
    if source not in {'paypal', 'stripe'}:
        raise ValueError('Zahlungsquelle ist ungueltig.')
    if not items:
        return PaymentSourceUpsertResult(seen=0, inserted=0, updated=0, duplicate=0, fee_count=0)

    external_ids = [item.external_id for item in items]
    placeholders = ','.join('?' for _ in external_ids)
    existing_rows = await (await db.execute(
        f"SELECT external_id FROM document_payment_source_item WHERE source = ? AND external_id IN ({placeholders})",
        [source, *external_ids],
    )).fetchall()
    existing = {str(row['external_id']) for row in existing_rows}
    seen_once: set[str] = set()
    duplicate = 0
    rows: list[tuple] = []
    for item in items:
        if item.source != source:
            raise ValueError('Gemischte Zahlungsquellen sind nicht erlaubt.')
        if item.external_id in seen_once:
            duplicate += 1
            continue
        seen_once.add(item.external_id)
        rows.append((
            'dpsi-{}'.format(uuid.uuid4().hex[:12]),
            source,
            item.external_id,
            item.occurred_at,
            item.gross_amount,
            item.fee_amount,
            item.net_amount,
            item.currency,
            item.status,
            item.raw_kind,
            item.counterparty,
            item.description,
            json.dumps(item.raw, ensure_ascii=False, sort_keys=True),
        ))

    if rows:
        await db.executemany(
            """
            INSERT INTO document_payment_source_item (
                id, source, external_id, occurred_at, gross_amount, fee_amount, net_amount,
                currency, status, raw_kind, counterparty, description, raw_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source, external_id) DO UPDATE SET
                occurred_at = excluded.occurred_at,
                gross_amount = excluded.gross_amount,
                fee_amount = excluded.fee_amount,
                net_amount = excluded.net_amount,
                currency = excluded.currency,
                status = excluded.status,
                raw_kind = excluded.raw_kind,
                counterparty = excluded.counterparty,
                description = excluded.description,
                raw_json = excluded.raw_json,
                updated_at = datetime('now')
            """,
            rows,
        )

    inserted = sum(1 for item in seen_once if item not in existing)
    updated = len(seen_once) - inserted
    fee_count = sum(1 for item in items if abs(item.fee_amount or 0) > 0.000001)
    return PaymentSourceUpsertResult(
        seen=len(items),
        inserted=inserted,
        updated=updated,
        duplicate=duplicate,
        fee_count=fee_count,
    )


async def count_woocommerce_order_context(db: aiosqlite.Connection, year: Optional[int] = None) -> tuple[int, int]:
    params: list[object] = []
    where = "WHERE source = 'woocommerce'"
    if year is not None:
        where += " AND substr(COALESCE(date, ''), 1, 4) = ?"
        params.append(str(year))
    row = await (await db.execute(
        f"SELECT COUNT(*) AS total, COALESCE(SUM(CASE WHEN paid = 1 THEN 1 ELSE 0 END), 0) AS paid FROM customer_order_snapshot {where}",
        params,
    )).fetchone()
    if row is None:
        return 0, 0
    return int(row['total']), int(row['paid'])


@dataclass(frozen=True)
class WooCommerceKlaerungsbestand:
    """Wie viele WooCommerce-Belege JETZT offen sind - kein Ereigniszähler.

    ⛔ Der Unterschied ist der ganze Zweck dieser Klasse. Die Zähler der Sync-Antwort
    (`revenue_ohne_herkunft`, `revenue_steuerdrift`, `revenue_herkunft_konflikte`) melden,
    was EIN Lauf verändert hat. Ein zweiter Sync ohne Änderung im Shop meldet 0/0, obwohl
    dieselben Belege unverändert offen sind - die Revenue-Seite zeigte deshalb bewusst kein
    "alles geklärt" mehr (Codex-Review 26.08.2026, Runde 4, P1). Hier wird gezählt, was in
    der Datenbank steht.

    Jede Lage hat eine "unbestimmt"-Zwillingszahl, und das ist keine Verdopplung, sondern
    dieselbe Trennung, für die Migration 099 gebaut wurde: ein Beleg, über den niemand etwas
    festgestellt hat, ist weder geklärt noch offen. Fiele er unter "geklärt", meldete die
    Seite eine vollständige Klärung, obwohl Herkunftsfeststellungen fehlen.
    """

    gesamt: int
    herkunft_offen: int
    herkunft_fibu_gesperrt: int
    herkunft_unbestimmt: int
    zu_pruefen: int
    steuerdrift: int
    steuerdrift_unbestimmt: int


async def fetch_woocommerce_klaerungsbestand(
    db: aiosqlite.Connection, year: Optional[int] = None,
) -> WooCommerceKlaerungsbestand:
    """Zählt den offenen Klärungsbestand der WooCommerce-Belege aus der Datenbank.

    Stornierte Belege tragen keinen Umsatz und benötigen keine steuerliche Klärung.
    Sie zählen deshalb nicht zum offenen Klärungsbestand.
    """
    params: list[object] = []
    where = "WHERE source = 'woocommerce' AND COALESCE(is_cancelled, 0) = 0"
    if year is not None:
        where += ' AND year = ?'
        params.append(int(year))
    # ⛔ Die "eingeordnet"-Definition ist wörtlich die des Ereigniszählers in
    # upsert_woocommerce_order_transactions (Rate ODER Herkunft), ebenso das COALESCE auf 0
    # für ein fehlendes ust_amount. Weichen die beiden voneinander ab, melden Lauf und
    # Bestand verschiedene Mengen unter demselben Namen; ein Test hält das fest.
    #
    # ⛔ Der Betragsvergleich rundet hier bewusst NICHT. Der Ereigniszähler muss runden, weil
    # er einen frisch aus der Shop-Antwort geparsten Wert gegen den gespeicherten stellt.
    # Hier stehen zwei Werte derselben Spalte gegenüber: `tax_basis_netto` ist eine Kopie
    # von `netto` aus dem Moment der Vergabe, gesetzt vom Trigger aus Migration 100. Dazwischen
    # liegt kein Rundungsschritt, ein erneutes ROUND wäre also nicht nur überflüssig, sondern
    # eine zweite Rundungssemantik: SQLites ROUND rundet die Cent-Hälfte vom Null weg,
    # Pythons round() zur geraden Ziffer, und bei einem Betrag wie 0.125 melden Lauf und
    # Bestand dann gegenteilige Ergebnisse (Codex-Review 26.08.2026, Runde 2, P2).
    row = await (await db.execute(
        f"""
        SELECT COUNT(*) AS gesamt,
               COALESCE(SUM(CASE WHEN shipment_origin_state = 'unresolved'
                                 THEN 1 ELSE 0 END), 0) AS herkunft_offen,
               -- ⛔ `fibu_protected` gehört auf die offene Seite, so unscheinbar der Zustand
               -- aussieht. Der Sync zählt genau diese Belege in `revenue_ohne_herkunft`,
               -- meldet den Lauf deswegen als `partial` und gibt ihnen einen eigenen
               -- Befundtext. Sie hier als geklärt zu führen hiesse, dass Lauf und Bestand
               -- denselben Beleg verschieden bewerten und die Seite später "nichts offen"
               -- meldet, während der Beleg auf einen geprüften Korrekturlauf wartet
               -- (Codex-Review 26.08.2026, P1). `no_goods` und `verified_none` sind etwas
               -- anderes: dort IST die leere Herkunft die fachlich richtige Antwort.
               COALESCE(SUM(CASE WHEN shipment_origin_state = 'fibu_protected'
                                 THEN 1 ELSE 0 END), 0) AS herkunft_fibu_gesperrt,
               COALESCE(SUM(CASE WHEN shipment_origin_state IS NULL
                                 THEN 1 ELSE 0 END), 0) AS herkunft_unbestimmt,
               COALESCE(SUM(CASE WHEN needs_review = 1 THEN 1 ELSE 0 END), 0) AS zu_pruefen,
               COALESCE(SUM(CASE WHEN (tax_rate_id IS NOT NULL OR shipment_origin IS NOT NULL)
                                  AND tax_basis_netto IS NOT NULL
                                  AND (COALESCE(netto, 0) <> COALESCE(tax_basis_netto, 0)
                                    OR COALESCE(ust_amount, 0)
                                         <> COALESCE(tax_basis_ust, 0))
                                 THEN 1 ELSE 0 END), 0) AS steuerdrift,
               COALESCE(SUM(CASE WHEN (tax_rate_id IS NOT NULL OR shipment_origin IS NOT NULL)
                                  AND tax_basis_netto IS NULL
                                 THEN 1 ELSE 0 END), 0) AS steuerdrift_unbestimmt
          FROM belegtransaktion
        {where}
        """,
        params,
    )).fetchone()
    if row is None:
        return WooCommerceKlaerungsbestand(0, 0, 0, 0, 0, 0, 0)
    return WooCommerceKlaerungsbestand(
        gesamt=int(row['gesamt']),
        herkunft_offen=int(row['herkunft_offen']),
        herkunft_fibu_gesperrt=int(row['herkunft_fibu_gesperrt']),
        herkunft_unbestimmt=int(row['herkunft_unbestimmt']),
        zu_pruefen=int(row['zu_pruefen']),
        steuerdrift=int(row['steuerdrift']),
        steuerdrift_unbestimmt=int(row['steuerdrift_unbestimmt']),
    )
