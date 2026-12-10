"""Steuerpaket-Slice 3: Rechner (native).

Treuer Port aus dem Datev-Modul `scripts/steuerpaket/de/rechner.py`.
Der Differential-Test gegen `golden_rechner.json` verriegelt das Ergebnis:
Zahlen, Rundungen und Feldnamen duerfen nicht abweichen.
"""
from __future__ import annotations

from typing import Dict, List, Tuple

import aiosqlite

from app.repositories.tax_report_repo import (
    _has_order_snapshot,
    fetch_ausgang_luecke,
    fetch_tax_classification,
    fetch_ustva_kennzahlen,
    fetch_vorsteuer_kz66,
    income_realisierungs_filter,
    period_window,
)
from app.services.steuerpaket_native.zeitraum import Zeitraum


ESt_SCHAETZSATZ = 0.44


def berechne_ust_zahllast(ausgangs_ust: float, vorsteuer: float) -> float:
    """USt-Zahllast = Ausgangs-USt minus Vorsteuer. Kann negativ sein (Erstattung)."""
    return round(ausgangs_ust - vorsteuer, 2)


def berechne_oss_anteil(eu_orders: List[Dict]) -> Dict:
    """OSS-Aufstellung aus EU-Orders (excl. DE, AT)."""
    nach_land: Dict[str, Dict] = {}
    for order in eu_orders:
        land = order.get("billing", {}).get("country", "??")
        brutto = float(order.get("total", 0))
        ust = float(order.get("total_tax", 0))
        netto = brutto - ust
        if land not in nach_land:
            nach_land[land] = {"brutto": 0.0, "ust": 0.0, "netto": 0.0, "anzahl": 0}
        nach_land[land]["brutto"] += brutto
        nach_land[land]["ust"] += ust
        nach_land[land]["netto"] += netto
        nach_land[land]["anzahl"] += 1

    gesamt_brutto = sum(l["brutto"] for l in nach_land.values())
    gesamt_ust = sum(l["ust"] for l in nach_land.values())
    gesamt_netto = sum(l["netto"] for l in nach_land.values())
    return {
        "nach_land": nach_land,
        "gesamt_brutto": round(gesamt_brutto, 2),
        "gesamt_ust": round(gesamt_ust, 2),
        "gesamt_netto": round(gesamt_netto, 2),
    }


def berechne_est_schaetzung(
    einnahmen_netto: float,
    betriebsausgaben: float,
    homeoffice_betrag: float,
) -> Dict:
    """EUeR-Gewinnberechnung und ESt-Schaetzung (42% ESt + 5,5% Soli = ~44%)."""
    gewinn = einnahmen_netto - betriebsausgaben - homeoffice_betrag
    est_betrag = max(0.0, round(gewinn * ESt_SCHAETZSATZ, 2))
    return {
        "gewinn": round(gewinn, 2),
        "est_betrag": est_betrag,
        "satz": ESt_SCHAETZSATZ,
    }


def steuer_zusammenfassung(
    einnahmen_brutto: float,
    ausgangs_ust: float,
    vorsteuer: float,
    oss_orders: List[Dict],
    betriebsausgaben: float,
    homeoffice_betrag: float,
    homeoffice_tage: int,
    bereits_bezahlt_ust: float,
    bereits_bezahlt_est: float,
    gewinn_einnahmen_netto: float = None,
    vorsteuer_kz66: float = None,
    vorsteuer_kz62: float = None,
) -> Dict:
    """Vollstaendige Steuer-Zusammenfassung.

    `einnahmen_brutto`/`ausgangs_ust` = deutsche Kz81-Basis (DE-Inland, IST).
    Die EUeR-Gewinnbasis kann getrennt ueber `gewinn_einnahmen_netto` kommen.
    """
    einnahmen_netto = einnahmen_brutto - ausgangs_ust
    ust_zahllast = berechne_ust_zahllast(ausgangs_ust, vorsteuer)
    oss = berechne_oss_anteil(oss_orders)
    _gewinn_basis = einnahmen_netto if gewinn_einnahmen_netto is None else gewinn_einnahmen_netto
    est_data = berechne_est_schaetzung(_gewinn_basis, betriebsausgaben, homeoffice_betrag)
    return {
        "einnahmen_brutto": round(einnahmen_brutto, 2),
        "einnahmen_netto": round(einnahmen_netto, 2),
        "ausgangs_ust": round(ausgangs_ust, 2),
        "vorsteuer": round(vorsteuer, 2),
        "vorsteuer_kz66": round(vorsteuer if vorsteuer_kz66 is None else vorsteuer_kz66, 2),
        "vorsteuer_kz62": round(0.0 if vorsteuer_kz62 is None else vorsteuer_kz62, 2),
        "ust_zahllast": ust_zahllast,
        "ust_bereits_bezahlt": round(bereits_bezahlt_ust, 2),
        "ust_noch_offen": round(ust_zahllast - bereits_bezahlt_ust, 2),
        "oss": oss,
        "betriebsausgaben": round(betriebsausgaben, 2),
        "homeoffice_betrag": round(homeoffice_betrag, 2),
        "homeoffice_tage": homeoffice_tage,
        "gewinn_euer": est_data["gewinn"],
        "est_schaetzung": est_data["est_betrag"],
        "est_satz": est_data["satz"],
        "est_bereits_bezahlt": round(bereits_bezahlt_est, 2),
        "est_noch_offen": round(est_data["est_betrag"] - bereits_bezahlt_est, 2),
    }


def live_zeitraum_window(zeitraum: str) -> Tuple[Zeitraum, Tuple[str, str]]:
    parsed = Zeitraum.parse(zeitraum)
    if parsed.ist_quartal:
        quarter = (parsed.start.month - 1) // 3 + 1
        return parsed, period_window(parsed.start.year, quarter=quarter)
    return parsed, period_window(parsed.start.year, month=parsed.start.month)


def _profit_date_expression(*, nach_zahlung: bool = False) -> str:
    # realisiert_am markiert nur, dass bezahlt wurde (Zeitpunkt der Markierung), kein Zahlungstag.
    # Ohne erfasstes Zahlungsdatum gilt deshalb das Rechnungsdatum.
    datum = """CASE WHEN b.type = 'income' AND b.source = 'manual'
        THEN COALESCE(b.bezahlt_am, b.date) ELSE b.date END"""
    if nach_zahlung:
        return f"date(COALESCE(b.payment_date, b.bezahlt_am, {datum}))"
    return datum


async def _period_profit_inputs(
    db: aiosqlite.Connection, window: Tuple[str, str], *, nach_zahlung: bool = False,
) -> Dict[str, float]:
    # Manuelle Einnahmen zählen weiterhin nur bezahlt.
    # Ohne Zahlungsmodus bleibt die bisherige Datumszuordnung unverändert.
    realisiert = income_realisierungs_filter(await _has_order_snapshot(db))
    realisiert += " AND (COALESCE(b.source, '') <> 'manual' OR b.payment_status = 'paid')"
    zuflussdatum = _profit_date_expression(nach_zahlung=nach_zahlung)
    async with db.execute(
        f"""
        SELECT
          COALESCE(SUM(CASE WHEN b.type = 'income'{realisiert} THEN COALESCE(b.netto, 0) ELSE 0 END), 0) AS income_netto,
          COALESCE(SUM(CASE WHEN b.type = 'expense' THEN COALESCE(b.netto, 0) * COALESCE(v.biz_share, 1) ELSE 0 END), 0) AS expense_netto
        FROM belegtransaktion b
        LEFT JOIN vendor v ON v.id = b.vendor_id
        WHERE COALESCE(b.is_cancelled, 0) = 0
          AND ({zuflussdatum}) >= ?
          AND ({zuflussdatum}) < ?
        """,
        window,
    ) as cur:
        row = await cur.fetchone()
    return {
        "einnahmen_netto": round(float(row[0] or 0), 2),
        "betriebsausgaben": round(float(row[1] or 0), 2),
    }


async def _voided_summary(db: aiosqlite.Connection, window: Tuple[str, str]) -> Dict[str, float | int]:
    async with db.execute(
        """
        SELECT
          COUNT(*) AS count,
          COALESCE(SUM(COALESCE(ust_amount, 0)), 0) AS ust_amount,
          COALESCE(SUM(COALESCE(netto, 0)), 0) AS netto,
          COALESCE(SUM(COALESCE(brutto, 0)), 0) AS brutto
        FROM belegtransaktion
        WHERE COALESCE(is_cancelled, 0) = 1
          AND date >= ?
          AND date < ?
        """,
        window,
    ) as cur:
        row = await cur.fetchone()
    return {
        "count": int(row[0] or 0),
        "ust_amount": round(float(row[1] or 0), 2),
        "netto": round(float(row[2] or 0), 2),
        "brutto": round(float(row[3] or 0), 2),
    }


async def _datev_crosscheck(db: aiosqlite.Connection, window: Tuple[str, str]) -> Dict[str, int]:
    async with db.execute(
        """
        SELECT COUNT(*)
        FROM datev_account_period_balance
        WHERE printf('%04d-%02d-01', period_year, period_month) >= ?
          AND printf('%04d-%02d-01', period_year, period_month) < ?
        """,
        window,
    ) as cur:
        account_row = await cur.fetchone()
    # Je DATEV-Beleg EINMAL zählen: dieselbe Belegzeile steht in jedem importierten
    # Schnappschuss (Drive-Teilexporte und der rollierende belege_LATEST) - wie in
    # datev_abgleich_repo über beleg_id, leere beleg_id nach Zeilen-id.
    async with db.execute(
        """
        SELECT COUNT(DISTINCT CASE WHEN beleg_id IS NULL OR beleg_id = '' THEN id ELSE beleg_id END)
        FROM datev_document_export_row
        WHERE invoice_date IS NOT NULL
          AND invoice_date != ''
          AND invoice_date >= ?
          AND invoice_date < ?
        """,
        window,
    ) as cur:
        document_row = await cur.fetchone()
    return {
        "account_period_balance_rows": int(account_row[0] or 0),
        "document_export_rows": int(document_row[0] or 0),
    }


def _coverage_status(classification: Dict, ausgang_luecke: Dict, review_foreign_vat: Dict) -> Dict[str, str]:
    if classification["total"] == 0:
        return {"status": "empty", "confidence": "none"}
    has_open_items = (
        classification["unclassified"] > 0
        or ausgang_luecke.get("aktuell", {}).get("count", 0) > 0
        or review_foreign_vat.get("count", 0) > 0
    )
    if has_open_items:
        return {"status": "partial", "confidence": "medium"}
    return {"status": "complete", "confidence": "high"}


def ustva_kennzahlen_aus_ausgang(ausgang: List[Dict]) -> Dict[str, Dict[str, float]]:
    """Bemessung je Basis-Kz (81, 86, 46, 84, 89, 43, 41) und Steuer je Steuer-Kz (47, 85).

    Aus denselben ausgang-Zeilen wie die Summen, keine zweite Rechnung. Für den ELSTER-Export,
    der die Sammel-Bemessung (einnahmen_netto) nicht als Kz81 schreiben darf. Eine Zeile ohne
    Basis-Kz steht unter "ohne_kz", damit der Export sie sieht, statt sie still zu verlieren.
    "abziehbar" ist je Steuer-Kz die biz_share-gewichtete Bemessung: daraus rechnet der Export Kz67
    je Topf, ein privat genutzter Anteil bleibt so ohne Vorsteuer.
    """
    bemessung: Dict[str, float] = {}
    steuer: Dict[str, float] = {}
    abziehbar: Dict[str, float] = {}
    for row in ausgang:
        kz = row.get("kz_base") or "ohne_kz"
        bemessung[kz] = bemessung.get(kz, 0.0) + float(row.get("bemessung", 0))
        if row.get("kz_tax"):
            steuer[row["kz_tax"]] = steuer.get(row["kz_tax"], 0.0) + float(row.get("steuer", 0))
            abziehbar[row["kz_tax"]] = abziehbar.get(row["kz_tax"], 0.0) + float(row.get("bemessung_abziehbar", 0))
    return {
        "bemessung": {kz: round(wert, 2) for kz, wert in bemessung.items()},
        "steuer": {kz: round(wert, 2) for kz, wert in steuer.items()},
        # Ungerundet (6 Stellen): die Steuer daraus rundet erst der Export, je Topf.
        "abziehbar": {kz: round(wert, 6) for kz, wert in abziehbar.items()},
    }


async def build_live_steuer_zusammenfassung(db: aiosqlite.Connection, zeitraum: str) -> Dict:
    """Build the read-only DE-UVA preview from the existing tax-report truth layer."""
    parsed, window = live_zeitraum_window(zeitraum)
    classification = await fetch_tax_classification(db, window)
    vorsteuer = await fetch_vorsteuer_kz66(db, window)
    ustva = await fetch_ustva_kennzahlen(db, vorsteuer["kz66_total"], window,
                                         kz67_total=vorsteuer.get("kz67_total", 0.0))
    ausgang_luecke = await fetch_ausgang_luecke(db, window)
    profit_inputs = await _period_profit_inputs(db, window)
    voided = await _voided_summary(db, window)
    datev_crosscheck = await _datev_crosscheck(db, window)

    summen = ustva["summen"]
    ausgangs_ust = float(summen["ausgangs_ust"])
    vorsteuer_total = float(summen["vorsteuer_total"])
    steuerpflichtige_bemessung = round(
        sum(float(row.get("bemessung", 0)) for row in ustva["ausgang"] if row.get("in_zahllast")),
        2,
    )
    rechner_input = {
        "einnahmen_brutto": round(steuerpflichtige_bemessung + ausgangs_ust, 2),
        "ausgangs_ust": round(ausgangs_ust, 2),
        "vorsteuer": round(vorsteuer_total, 2),
        "oss_orders": [],
        "betriebsausgaben": profit_inputs["betriebsausgaben"],
        "homeoffice_betrag": 0.0,
        "homeoffice_tage": 0,
        "bereits_bezahlt_ust": 0.0,
        "bereits_bezahlt_est": 0.0,
        "gewinn_einnahmen_netto": profit_inputs["einnahmen_netto"],
        "vorsteuer_kz66": round(float(summen["vorsteuer_kz66"]), 2),
        "vorsteuer_kz62": round(float(summen["igerwerb_vorsteuer_kz61"]), 2),
    }
    output = steuer_zusammenfassung(**rechner_input)
    # KZ 67 (Vorsteuer aus § 13b) aus derselben Aggregation wie vorsteuer_total
    # (fetch_vorsteuer_kz66 -> kz67_total); steckt bereits in output["vorsteuer"].
    output["vorsteuer_kz67"] = round(float(summen["vorsteuer_kz67"]), 2)
    # einnahmen_netto bleibt die Sammel-Bemessung (weitere Leser); ELSTER braucht sie je Kz.
    output["ustva_kennzahlen"] = ustva_kennzahlen_aus_ausgang(ustva["ausgang"])

    oss = ustva["oss"]
    oss_bemessung = float(oss["bemessung"])
    oss_ust = float(oss["ust_bestimmungsland"])
    output["oss"] = {
        # Je Bestimmungsland und Steuersatz - so wird OSS gemeldet. Kommt aus derselben
        # Aggregation wie die Summen, keine zweite Wahrheit.
        "nach_land": oss.get("nach_land", []),
        "nicht_bestimmt": oss.get("nicht_bestimmt"),
        "gesamt_brutto": round(oss_bemessung + oss_ust, 2),
        "gesamt_ust": round(oss_ust, 2),
        "gesamt_netto": round(oss_bemessung, 2),
        "count": int(oss["count"]),
        "source": "tax_report_repo.fetch_ustva_kennzahlen",
    }

    state = _coverage_status(classification, ausgang_luecke, vorsteuer["review_auslands_ust"])
    coverage = {
        "zeitraum": zeitraum,
        "kind": "quarter" if parsed.ist_quartal else "month",
        "record_count": int(classification["total"]),
        "classified_records": int(classification["classified"]),
        "unclassified_records": int(classification["unclassified"]),
        "cancelled_records": int(classification["cancelled"]),
        "coverage_pct": round(float(classification["coverage_pct"]), 1),
        "status": state["status"],
        "confidence": state["confidence"],
        "output_gap_count": int(ausgang_luecke["aktuell"]["count"]),
        "output_gap_netto": round(float(ausgang_luecke["aktuell"]["netto"]), 2),
        "output_gap_ust": round(float(ausgang_luecke["aktuell"]["ust"]), 2),
        "foreign_vat_review_count": int(vorsteuer["review_auslands_ust"]["count"]),
        "voided_excluded": voided,
        "datev_crosscheck": datev_crosscheck,
        "source": "tax_report_repo",
        "notes": [
            "UVA-Kennzahlen kommen aus tax_report_repo; DATEV dient nur als Quervergleich.",
            "Stornierte Belege sind durch den gemeinsamen is_cancelled-Filter ausgeschlossen.",
            "Nicht aus Live-Records ableitbare Zahlungs-/Homeoffice-Werte bleiben im Legacy-Rechner bei 0 und sind nicht Teil der UVA-Wahrheit.",
        ],
    }
    return {
        "input": rechner_input,
        "output": output,
        "coverage": coverage,
        "tax_report": {
            "summen": summen,
            "oss": oss,
            "vorsteuer": vorsteuer,
            "ausgang_luecke": ausgang_luecke,
            "classification": classification,
        },
    }
