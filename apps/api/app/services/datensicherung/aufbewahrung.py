"""Aufbewahrung allein anhand gültiger UTC-Dateinamen, ohne Systemuhr."""
from __future__ import annotations

import re
from datetime import datetime

MUSTER = re.compile(r'fynestra-sicherung_(live|demo|dev)_(\d{4}-\d{2}-\d{2})_(\d{6})\.fbk', re.ASCII)


def zeitpunkt(name: str) -> datetime | None:
    treffer = MUSTER.fullmatch(name)
    if not treffer:
        return None
    try:
        return datetime.strptime(''.join(treffer.groups()[1:]), '%Y-%m-%d%H%M%S')
    except ValueError:
        return None


def zu_loeschen(namen, taeglich: int = 30, monatlich: int = 12) -> list[str]:
    if taeglich < 0 or monatlich < 0:
        raise ValueError('Aufbewahrungszahlen dürfen nicht negativ sein.')
    namen = set(namen)
    loeschen = set()
    for env in ('live', 'demo', 'dev'):
        staende = sorted({n for n in namen if zeitpunkt(n) is not None
                          and umgebung(n) == env}, reverse=True)
        tage, monate, behalten = set(), set(), set(staende[:1])
        for name in staende:
            datum = zeitpunkt(name)
            tag, monat = datum.date(), (datum.year, datum.month)
            if tag not in tage:
                if len(tage) < taeglich:
                    behalten.add(name)
                tage.add(tag)
            if monat not in monate:
                if len(monate) < monatlich:
                    behalten.add(name)
                monate.add(monat)
        loeschen.update(set(staende) - behalten)
    return sorted(loeschen)


def umgebung(name: str) -> str | None:
    treffer = MUSTER.fullmatch(name)
    return treffer[1] if treffer and zeitpunkt(name) else None
