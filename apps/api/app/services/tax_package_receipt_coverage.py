from __future__ import annotations

from dataclasses import dataclass


ReceiptCoverageStatus = str


@dataclass(frozen=True)
class TaxPackageReceiptCoverage:
    expected_count: int
    included_count: int
    missing_count: int
    warning_count: int
    status: ReceiptCoverageStatus
    manifest_path: str | None


def tax_package_receipt_coverage(
    *,
    manifest_rows: list[list[object]],
    manifest_path: str | None,
) -> TaxPackageReceiptCoverage:
    """Ermittelt die Beleg-Coverage aus dem tatsaechlich geschriebenen Paketmanifest.

    Das Manifest bleibt die eine Wahrheit fuer "enthalten" vs. "fehlt", damit Export,
    ZIP-Inhalt und API-Antwort nicht auseinanderlaufen.
    """
    rows = manifest_rows[1:] if manifest_rows else []
    included_count = sum(1 for row in rows if len(row) > 6 and row[6] == 'enthalten')
    missing_count = len(rows) - included_count
    warning_count = 1 if missing_count else 0
    if missing_count:
        status = 'unvollstaendig'
    elif warning_count:
        status = 'vollstaendig_mit_warnungen'
    else:
        status = 'vollstaendig'
    return TaxPackageReceiptCoverage(
        expected_count=len(rows),
        included_count=included_count,
        missing_count=missing_count,
        warning_count=warning_count,
        status=status,
        manifest_path=manifest_path,
    )
