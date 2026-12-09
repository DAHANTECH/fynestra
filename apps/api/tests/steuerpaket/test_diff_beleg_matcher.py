"""Differential-Test mit synthetischen Bank- und DATEV-Exporten."""
import json
from pathlib import Path

from app.services.steuerpaket_native.beleg_matcher import (
    build_matcher_rows, ST_ZUGEORDNET, ST_ZUORDNUNG, ST_KLAEREN, ST_KEIN_BELEG, ST_STORNO,
    ST_HOCHLADEN, ST_POSTEINGANG,
)

FIXTURES = Path(__file__).parent / "fixtures"


def test_native_beleg_matcher_2026_06_gleich_golden():
    golden = json.loads((FIXTURES / "golden_matcher_2026-06.json").read_text(encoding="utf-8"))
    rows = build_matcher_rows(golden["zeitraum"], FIXTURES / golden["konto"], FIXTURES / golden["export"], profile={})
    assert rows == golden["zeilen"]
    # Exakt, drei Tage Differenz, kleiner Betragsunterschied, fehlender Beleg,
    # Gebühren, einmaliger Belegverbrauch bei Dublette, unpassendes Datum,
    # ungebuchter Beleg, Auszahlung, Erstattung, Storno, Upload und Posteingang.
    assert [r["status"] for r in rows] == [
        ST_ZUGEORDNET, ST_ZUGEORDNET, ST_ZUORDNUNG, ST_KLAEREN, ST_KEIN_BELEG,
        ST_ZUGEORDNET, ST_KLAEREN, ST_KLAEREN, ST_ZUORDNUNG, ST_KEIN_BELEG,
        ST_KEIN_BELEG, ST_STORNO, ST_HOCHLADEN, ST_POSTEINGANG, ST_POSTEINGANG,
    ]
    assert [r["beleg_id"] for r in rows] == [
        "muster-01", "muster-02", "muster-03", "", "", "muster-06", "", "",
        "muster-09", "", "", "", "", "", "",
    ]
