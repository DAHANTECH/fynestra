"""Slice 1 - Differential-Test: native Zeitraum == Datev-Golden (eingefrorene Fixture).

DAS ist die Schablone fuer alle Steuerpaket-Slices: das native Ergebnis MUSS deckungsgleich zur
Golden Reference sein. Golden-Fixtures werden einmalig aus dem Datev-Paket erzeugt (siehe
docs/steuerpaket-build-playbook.md) und hier eingefroren. Solange dieser Test rot ist, ist der
Slice NICHT fertig und darf den Golden-Pfad nicht ersetzen.
"""
import json
from pathlib import Path

from app.services.steuerpaket_native.zeitraum import Zeitraum

FIXTURE = Path(__file__).parent / "fixtures" / "golden_zeitraum.json"


def test_native_zeitraum_gleich_golden():
    golden = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert golden, "Golden-Fixture leer"
    for label, erwartet in golden.items():
        assert Zeitraum.parse(label).as_dict() == erwartet, f"Abweichung bei {label}"


def test_native_zeitraum_lehnt_unsinn_ab():
    import pytest
    for ungueltig in ("2026-13", "2026-Q5", "Juni", "2026/06", ""):
        with pytest.raises(ValueError):
            Zeitraum.parse(ungueltig)
