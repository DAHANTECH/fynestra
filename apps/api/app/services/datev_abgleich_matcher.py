"""Pure matching core fuer den DATEV-Soll-Ist-Abgleich (read-only Report).

Fachliche Achse (NICHT zu verwechseln mit datev_assignment_matcher = Bank<->Receipt):
Diese Funktion gleicht die belegpflichtigen App-Vorfaelle (belegtransaktion, Klassifikation
rechnungseingang/rechnungsausgang) gegen die importierte DATEV-Belegliste
(datev_document_export_row) ab und beantwortet EINE Frage:

    "Welche App-Belege sind in DATEV NICHT nachweisbar (= muessen evtl. noch hochgeladen werden)?"

Drei Eimer (Framing bewusst - 'wahrscheinlich' ist KEIN Handlungsbedarf):
- in_datev:      eindeutig in DATEV (Rechnungsnummer ODER genau 1 Betrag+Datum-Treffer)
- wahrscheinlich: Betrag in DATEV belegt, aber Zeile mehrdeutig -> hoechstwahrscheinlich vorhanden
- fehlt:         kein Nummern- UND kein Betrags-Treffer -> die einzige Aktionsliste (Kandidaten!)

Bewusste Grenzen (im UI ehrlich genannt):
- Der 'fehlt'-Eimer sind KANDIDATEN, kein Urteil (Beleg-Luecke != Buchungs-Luecke).
- DATEV-Zeilen ohne Betrag (amount NULL) koennen nicht ueber Betrag gematcht werden.
- Betrags-Probe nutzt brutto UND netto, weil DATEV amount teils netto speichert (Netto-Falle).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class AppBeleg:
    """Ein belegpflichtiger App-Vorfall (belegtransaktion, rechnungseingang/-ausgang)."""
    id: str
    invoice_number: Optional[str]
    brutto: Optional[float]
    netto: Optional[float]
    date: Optional[str]
    classification: str
    source: Optional[str]
    description: Optional[str]
    has_beleg: bool  # beleg_path gesetzt -> Datei vorhanden = sofort hochladbar


@dataclass(frozen=True)
class DatevRow:
    """Eine Zeile der DATEV-Belegliste (datev_document_export_row)."""
    invoice_number: Optional[str]
    amount: Optional[float]
    invoice_date: Optional[str]


@dataclass(frozen=True)
class AbgleichItem:
    id: str
    status: str  # 'in_datev' | 'wahrscheinlich' | 'fehlt'
    invoice_number: Optional[str]
    brutto: Optional[float]
    date: Optional[str]
    classification: str
    source: Optional[str]
    description: Optional[str]
    has_beleg: bool


@dataclass
class AbgleichSummary:
    in_datev: int = 0
    wahrscheinlich: int = 0
    fehlt: int = 0
    total: int = 0


@dataclass
class AbgleichResult:
    summary: AbgleichSummary = field(default_factory=AbgleichSummary)
    fehlt_items: list[AbgleichItem] = field(default_factory=list)
    # DATEV-Diagnose (Datenrealitaet ehrlich machen)
    datev_rows_total: int = 0
    datev_rows_ohne_betrag: int = 0


def _norm_invnr(value: Optional[str]) -> Optional[str]:
    """Normalisiert eine Rechnungsnummer fuer den Vergleich: UPPER, ohne Leerzeichen/Bindestrich.
    Leeres Ergebnis -> None (matcht dann nie)."""
    if value is None:
        return None
    compact = ''.join(ch for ch in value.upper() if ch not in (' ', '-'))
    return compact or None


def _amount_key(value: Optional[float]) -> Optional[int]:
    """Betrag als Cent-Integer (gerundet, Betrag = abs). None bei fehlendem Wert.
    Integer-Cent vermeidet Float-Rundungsdrift beim Vergleich."""
    if value is None:
        return None
    return int(round(abs(value) * 100))


def build_datev_abgleich(app_belege: list[AppBeleg], datev_rows: list[DatevRow]) -> AbgleichResult:
    """Reiner Match-Kern. Keine DB, kein I/O - voll testbar."""
    # --- DATEV-Index aufbauen ---
    datev_invnr: set[str] = set()
    amount_count: Counter[int] = Counter()           # Betrag -> Anzahl DATEV-Zeilen
    amount_date_count: Counter[tuple[int, str]] = Counter()  # (Betrag, Datum) -> Anzahl
    rows_ohne_betrag = 0

    for row in datev_rows:
        inv = _norm_invnr(row.invoice_number)
        if inv is not None:
            datev_invnr.add(inv)
        akey = _amount_key(row.amount)
        if akey is None:
            rows_ohne_betrag += 1
            continue
        amount_count[akey] += 1
        if row.invoice_date:
            amount_date_count[(akey, row.invoice_date)] += 1

    result = AbgleichResult()
    result.datev_rows_total = len(datev_rows)
    result.datev_rows_ohne_betrag = rows_ohne_betrag

    for beleg in app_belege:
        inv = _norm_invnr(beleg.invoice_number)
        inv_match = inv is not None and inv in datev_invnr

        # Betrags-Schluessel: brutto UND netto (Netto-Falle). Bei 0%-Beleg ist netto==brutto
        # -> nur einmal zaehlen, sonst doppelte Treffer fuer denselben DATEV-Stand.
        keys: list[int] = []
        bk = _amount_key(beleg.brutto)
        nk = _amount_key(beleg.netto)
        if bk is not None:
            keys.append(bk)
        if nk is not None and nk != bk:
            keys.append(nk)

        betr_cnt = sum(amount_count.get(k, 0) for k in keys)
        bd_cnt = (
            sum(amount_date_count.get((k, beleg.date), 0) for k in keys)
            if beleg.date else 0
        )

        if inv_match or bd_cnt == 1:
            status = 'in_datev'
        elif betr_cnt >= 1:
            status = 'wahrscheinlich'
        else:
            status = 'fehlt'

        result.summary.total += 1
        if status == 'in_datev':
            result.summary.in_datev += 1
        elif status == 'wahrscheinlich':
            result.summary.wahrscheinlich += 1
        else:
            result.summary.fehlt += 1
            result.fehlt_items.append(AbgleichItem(
                id=beleg.id,
                status=status,
                invoice_number=beleg.invoice_number,
                brutto=beleg.brutto,
                date=beleg.date,
                classification=beleg.classification,
                source=beleg.source,
                description=beleg.description,
                has_beleg=beleg.has_beleg,
            ))

    return result
