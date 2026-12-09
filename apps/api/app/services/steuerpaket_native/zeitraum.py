"""Steuerpaket-Slice 1: Zeitraum (native).

Native, getypte Reimplementierung der Golden-Logik aus dem Datev-Paket
(`scripts/steuerpaket/zeitraum.py`). Wird per Differential-Test gegen die eingefrorene
Golden-Fixture `tests/steuerpaket/fixtures/golden_zeitraum.json` verifiziert - native Ergebnis
MUSS deckungsgleich sein (Faktentreue). Schablone fuer alle weiteren Steuerpaket-Slices.
"""
from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date

_QUARTAL_MONATE = {1: (1, 3), 2: (4, 6), 3: (7, 9), 4: (10, 12)}
_MONAT_RE = re.compile(r"(\d{4})-(\d{2})")
_QUARTAL_RE = re.compile(r"(\d{4})-Q([1-4])")


@dataclass(frozen=True)
class Zeitraum:
    """Ein Abrechnungszeitraum: Monat (YYYY-MM) oder Quartal (YYYY-QN)."""

    label: str
    start: date
    end: date
    ist_quartal: bool

    @classmethod
    def parse(cls, raw: str) -> "Zeitraum":
        m = _MONAT_RE.fullmatch(raw)
        if m:
            jahr, monat = int(m.group(1)), int(m.group(2))
            if not 1 <= monat <= 12:
                raise ValueError(f"Ungueltiger Monat: {raw}")
            start = date(jahr, monat, 1)
            end = date(jahr, monat, calendar.monthrange(jahr, monat)[1])
            return cls(raw, start, end, ist_quartal=False)

        q = _QUARTAL_RE.fullmatch(raw)
        if q:
            jahr, quartal = int(q.group(1)), int(q.group(2))
            m_start, m_end = _QUARTAL_MONATE[quartal]
            start = date(jahr, m_start, 1)
            end = date(jahr, m_end, calendar.monthrange(jahr, m_end)[1])
            return cls(raw, start, end, ist_quartal=True)

        raise ValueError(
            f"Ungueltiges Zeitraum-Format: '{raw}'. Erlaubt: YYYY-MM oder YYYY-QN."
        )

    def as_dict(self) -> dict:
        return {
            "label": self.label,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "ist_quartal": self.ist_quartal,
        }
