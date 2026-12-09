import pytest

from app.services import payout_csv_source


@pytest.fixture(autouse=True)
def _isolate_payout_csv_dir(monkeypatch: pytest.MonkeyPatch, tmp_path):
    """Kein Test darf den echten Rohdaten-Ordner (Google-Drive-Mount) lesen - sonst hängt das
    Ergebnis vom lokalen Datenstand der Entwicklungsmaschine ab (Steuerpaket-Roadmap Slice 4,
    Zahlungskanal-CSV: Stripe-/PayPal-Monats-CSV-Embed + Source-Readiness). Default: ein NICHT
    existierender Ordner unter tmp_path (= 'nicht_pruefbar'), symmetrisch zum Produktivverhalten bei
    nicht gemountetem Drive. Tests, die das Finden/Fehlen einzelner CSVs gezielt prüfen,
    überschreiben PAYOUT_CSV_DIR selbst (letzter monkeypatch-Aufruf in einem Test gewinnt)."""
    monkeypatch.setattr(payout_csv_source, 'PAYOUT_CSV_DIR', tmp_path / '_kein_payout_csv_mount')


@pytest.fixture(autouse=True)
def _isolate_at_nachweisordner(monkeypatch: pytest.MonkeyPatch):
    """Gleiches Prinzip für den AT-Nachweisordner auf Drive: kein Test liest den echten
    Quartalsordner. Ohne Ordner meldet das AT-Paket 'nicht_pruefbar'; Tests, die Nachweise
    prüfen, setzen `_drive_root` selbst auf einen Ordner unter tmp_path."""
    from app.services import at_nachweise
    monkeypatch.setattr(at_nachweise, '_drive_root', lambda: None)
