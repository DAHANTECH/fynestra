"""Slice 3 - Differential-Test: nativer Rechner == Datev-Golden."""
import json
from pathlib import Path

from app.services.steuerpaket_native.rechner import steuer_zusammenfassung


FIXTURE = Path(__file__).parent / "fixtures" / "golden_rechner.json"


def test_native_rechner_gleich_golden():
    golden = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert golden, "Golden-Fixture leer"
    for idx, fall in enumerate(golden):
        eingabe = dict(fall["input"])
        eingabe["oss_orders"] = fall["input"].get("oss_orders", [])
        assert steuer_zusammenfassung(**eingabe) == fall["output"], f"Abweichung bei Fall {idx}"
