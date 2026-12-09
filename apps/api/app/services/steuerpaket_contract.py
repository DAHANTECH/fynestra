from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
from pathlib import Path
from typing import Any


IGNORED_PACKAGE_FILES = {'.DS_Store'}

DE_PACKAGE_FOLDERS = (
    'Ausgangsbelege',
    'Eingangsbelege',
    'Kontoauszüge',
    'OSS',
    'Privat',
    'Sonstige',
)

SUMMARY_LABELS = (
    'Einnahmen (brutto)',
    'davon Ausgangs-USt',
    'Nettoumsatz',
    'Betriebliche Ausgaben (Kontoauszug)',
    'Privatentnahmen / Private Abflüsse',
    'Ausgaben gesamt (aus Geschäftskonto)',
    'Betriebsausgaben gesamt',
    'Vorsteuer (Kz66)',
    'USt-Zahllast',
    'ESt-Schätzung',
)

MAPPING_SHEETS = (
    'Übersicht',
    'Betriebsausgaben {period}',
    'Betriebseinnahmen {period}',
    'Klärungsbedarf',
    'KFZ & Fahrten',
    'Kostenstruktur {period}',
    'Alle Buchungen {period}',
    'OSS {period}',
    'Checks',
)

BELEG_ARBEITSBASIS_SHEETS = ('Belegnachweis',)
STRIPE_SHEETS = ('Stripe Übersicht', 'Einnahmen', 'Auszahlungen')


@dataclass(frozen=True)
class WorkbookExpectation:
    relative_path: str
    sheets: tuple[str, ...]
    key_labels: tuple[str, ...] = ()


@dataclass(frozen=True)
class PackageContract:
    period: str
    required_root_files: tuple[str, ...]
    required_folders: tuple[str, ...]
    workbooks: tuple[WorkbookExpectation, ...]


@dataclass(frozen=True)
class SheetProfile:
    name: str
    max_row: int
    max_column: int
    nonempty_cells: int
    formula_cells: int
    merged_ranges: int
    sample_rows: tuple[tuple[str, ...], ...]
    content_hash: str


@dataclass(frozen=True)
class WorkbookProfile:
    relative_path: str
    sheets: tuple[str, ...]
    sheet_profiles: tuple[SheetProfile, ...]
    key_values: dict[str, Any]
    content_hash: str


@dataclass(frozen=True)
class WorkbookComparison:
    expected_path: str
    status: str
    reference_path: str | None
    candidate_path: str | None
    misplaced_candidate_paths: tuple[str, ...]
    expected_sheets: tuple[str, ...]
    reference_sheets: tuple[str, ...]
    candidate_sheets: tuple[str, ...]
    missing_candidate_sheets: tuple[str, ...]
    extra_candidate_sheets: tuple[str, ...]
    sheet_order_matches: bool
    reference_key_values: dict[str, Any]
    candidate_key_values: dict[str, Any]
    key_value_mismatches: dict[str, dict[str, Any]]
    content_hash_matches: bool


@dataclass(frozen=True)
class PackageComparison:
    period: str
    reference_root: str
    candidate_root: str
    reference_file_count: int
    candidate_file_count: int
    missing_files: tuple[str, ...]
    extra_files: tuple[str, ...]
    missing_required_root_files: tuple[str, ...]
    misplaced_required_root_files: dict[str, tuple[str, ...]]
    missing_required_folders: tuple[str, ...]
    extra_top_level_entries: tuple[str, ...]
    folder_file_counts: dict[str, dict[str, int]]
    workbook_comparisons: tuple[WorkbookComparison, ...]

    @property
    def status(self) -> str:
        if (
            self.missing_files
            or self.extra_files
            or self.missing_required_root_files
            or self.missing_required_folders
            or self.extra_top_level_entries
            or any(item.status != 'ok' for item in self.workbook_comparisons)
        ):
            return 'abweichend'
        return 'grün'

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data['status'] = self.status
        return data


def default_de_package_contract(period: str) -> PackageContract:
    mapping_sheets = tuple(sheet.format(period=period) for sheet in MAPPING_SHEETS)
    return PackageContract(
        period=period,
        required_root_files=(
            '00_EMAIL_AN_STEUERBERATERIN.txt',
            '00_PAKET_BESCHREIBUNG.txt',
            f'DE_00_STEUER_ZUSAMMENFASSUNG_{period}.xlsx',
            f'DE_00_BELEGE_MAPPING_Steuerberater-DE_{period}.xlsx',
            f'DE_00_BELEG_ARBEITSBASIS_{period}.xlsx',
        ),
        required_folders=DE_PACKAGE_FOLDERS,
        workbooks=(
            WorkbookExpectation(
                relative_path=f'DE_00_STEUER_ZUSAMMENFASSUNG_{period}.xlsx',
                sheets=('Uebersicht',),
                key_labels=SUMMARY_LABELS,
            ),
            WorkbookExpectation(
                relative_path=f'DE_00_BELEGE_MAPPING_Steuerberater-DE_{period}.xlsx',
                sheets=mapping_sheets,
            ),
            WorkbookExpectation(
                relative_path=f'DE_00_BELEG_ARBEITSBASIS_{period}.xlsx',
                sheets=BELEG_ARBEITSBASIS_SHEETS,
            ),
            WorkbookExpectation(
                relative_path=f'Kontoauszüge/DE_Stripe_{period}_Uebersicht.xlsx',
                sheets=STRIPE_SHEETS,
            ),
        ),
    )


def compare_tax_package_contract(reference_root: Path, candidate_root: Path, period: str) -> PackageComparison:
    contract = default_de_package_contract(period)
    reference_root = reference_root.expanduser().resolve()
    candidate_root = candidate_root.expanduser().resolve()
    if not reference_root.is_dir():
        raise FileNotFoundError(f'Referenzordner nicht gefunden: {reference_root}')
    if not candidate_root.is_dir():
        raise FileNotFoundError(f'Kandidatenordner nicht gefunden: {candidate_root}')

    reference_files = _relative_files(reference_root)
    candidate_files = _relative_files(candidate_root)
    reference_set = set(reference_files)
    candidate_set = set(candidate_files)

    candidate_top = _top_level_entries(candidate_root)
    required_root = set(contract.required_root_files)
    missing_required_root = tuple(sorted(item for item in required_root if item not in candidate_set))
    misplaced_required = {
        item: tuple(_find_by_basename(candidate_files, item))
        for item in missing_required_root
        if _find_by_basename(candidate_files, item)
    }

    workbook_comparisons = tuple(
        _compare_workbook(reference_root, candidate_root, candidate_files, expectation)
        for expectation in contract.workbooks
    )

    return PackageComparison(
        period=period,
        reference_root=str(reference_root),
        candidate_root=str(candidate_root),
        reference_file_count=len(reference_files),
        candidate_file_count=len(candidate_files),
        missing_files=tuple(sorted(reference_set - candidate_set)),
        extra_files=tuple(sorted(candidate_set - reference_set)),
        missing_required_root_files=missing_required_root,
        misplaced_required_root_files=misplaced_required,
        missing_required_folders=tuple(sorted(folder for folder in contract.required_folders if folder not in candidate_top)),
        extra_top_level_entries=tuple(sorted(item for item in candidate_top if item not in set(contract.required_folders) | required_root)),
        folder_file_counts=_folder_counts(reference_root, candidate_root, contract.required_folders),
        workbook_comparisons=workbook_comparisons,
    )


def render_markdown_report(comparison: PackageComparison) -> str:
    lines = [
        f'# Steuerpaket-Paritätsreport {comparison.period}',
        '',
        f'Status: **{comparison.status}**',
        '',
        '| Bereich | Referenz | Kandidat |',
        '|---|---:|---:|',
        f'| Dateien gesamt | {comparison.reference_file_count} | {comparison.candidate_file_count} |',
    ]
    for folder, counts in comparison.folder_file_counts.items():
        lines.append(f'| {folder} | {counts["reference"]} | {counts["candidate"]} |')

    lines.extend([
        '',
        '## Fehlende Pflichtstruktur',
        '',
        _bullet_list('Root-Dateien', comparison.missing_required_root_files),
        _bullet_list('Ordner', comparison.missing_required_folders),
        _bullet_list('Unerwartete Top-Level-Einträge', comparison.extra_top_level_entries),
    ])

    if comparison.misplaced_required_root_files:
        lines.extend(['', '## Falsch abgelegte Pflichtdateien', ''])
        for expected, found in comparison.misplaced_required_root_files.items():
            lines.append(f'- `{expected}` gefunden unter: {", ".join(f"`{item}`" for item in found)}')

    lines.extend(['', '## Dateibaum-Abweichungen', ''])
    lines.append(_bullet_list('Fehlt gegenüber Referenz', comparison.missing_files))
    lines.append(_bullet_list('Zusätzlich im Kandidaten', comparison.extra_files))

    lines.extend(['', '## Excel-Abgleich', ''])
    for item in comparison.workbook_comparisons:
        lines.append(f'### {item.expected_path}')
        lines.append(f'- Status: `{item.status}`')
        if item.candidate_path:
            lines.append(f'- Kandidat: `{item.candidate_path}`')
        if item.misplaced_candidate_paths:
            lines.append(f'- Gleicher Dateiname an anderer Stelle: {", ".join(f"`{path}`" for path in item.misplaced_candidate_paths)}')
        lines.append(f'- Erwartete Sheets: {", ".join(f"`{sheet}`" for sheet in item.expected_sheets)}')
        lines.append(f'- Kandidaten-Sheets: {", ".join(f"`{sheet}`" for sheet in item.candidate_sheets) or "-"}')
        if item.missing_candidate_sheets:
            lines.append(f'- Fehlende Sheets: {", ".join(f"`{sheet}`" for sheet in item.missing_candidate_sheets)}')
        if item.extra_candidate_sheets:
            lines.append(f'- Zusätzliche Sheets: {", ".join(f"`{sheet}`" for sheet in item.extra_candidate_sheets)}')
        if item.key_value_mismatches:
            lines.append(f'- Abweichende Kennzahlen: {len(item.key_value_mismatches)}')
        if item.status == 'content_mismatch':
            lines.append('- Zellinhalte/Formeln weichen von der Referenz ab')
        if item.reference_key_values or item.candidate_key_values:
            lines.append('- Kennzahlen:')
            labels = sorted(set(item.reference_key_values) | set(item.candidate_key_values))
            for label in labels:
                lines.append(
                    f'  - `{label}`: Referenz `{item.reference_key_values.get(label, "")}` | '
                    f'Kandidat `{item.candidate_key_values.get(label, "")}`'
                )
        lines.append('')

    return '\n'.join(lines).rstrip() + '\n'


def _bullet_list(title: str, values: tuple[str, ...]) -> str:
    if not values:
        return f'**{title}:** keine'
    lines = [f'**{title}:**']
    lines.extend(f'- `{value}`' for value in values)
    return '\n'.join(lines)


def _relative_files(root: Path) -> tuple[str, ...]:
    files = []
    for path in root.rglob('*'):
        if path.is_file() and path.name not in IGNORED_PACKAGE_FILES:
            files.append(path.relative_to(root).as_posix())
    return tuple(sorted(files))


def _top_level_entries(root: Path) -> set[str]:
    return {path.name for path in root.iterdir() if path.name not in IGNORED_PACKAGE_FILES}


def _find_by_basename(files: tuple[str, ...], basename: str) -> list[str]:
    return [path for path in files if Path(path).name == basename]


def _folder_counts(reference_root: Path, candidate_root: Path, folders: tuple[str, ...]) -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {}
    for folder in folders:
        counts[folder] = {
            'reference': _count_files(reference_root / folder),
            'candidate': _count_files(candidate_root / folder),
        }
    return counts


def _count_files(path: Path) -> int:
    if not path.is_dir():
        return 0
    return sum(1 for item in path.rglob('*') if item.is_file() and item.name not in IGNORED_PACKAGE_FILES)


def _compare_workbook(
    reference_root: Path,
    candidate_root: Path,
    candidate_files: tuple[str, ...],
    expectation: WorkbookExpectation,
) -> WorkbookComparison:
    reference_profile = _inspect_workbook_if_exists(reference_root, expectation.relative_path, expectation.key_labels)
    candidate_profile = _inspect_workbook_if_exists(candidate_root, expectation.relative_path, expectation.key_labels)
    misplaced = tuple(
        path for path in _find_by_basename(candidate_files, Path(expectation.relative_path).name)
        if path != expectation.relative_path
    )
    if candidate_profile is None and misplaced:
        candidate_profile = _inspect_workbook_if_exists(candidate_root, misplaced[0], expectation.key_labels)

    candidate_sheets = candidate_profile.sheets if candidate_profile else ()
    missing_sheets = tuple(sheet for sheet in expectation.sheets if sheet not in candidate_sheets)
    extra_sheets = tuple(sheet for sheet in candidate_sheets if sheet not in set(expectation.sheets))
    exact_exists = (candidate_root / expectation.relative_path).is_file()
    sheet_order_matches = candidate_sheets == expectation.sheets
    key_value_mismatches = _key_value_mismatches(
        reference_profile.key_values if reference_profile else {},
        candidate_profile.key_values if candidate_profile else {},
    )
    content_hash_matches = (
        reference_profile is not None
        and candidate_profile is not None
        and reference_profile.content_hash == candidate_profile.content_hash
    )
    if not exact_exists:
        status = 'missing'
    elif missing_sheets or extra_sheets or not sheet_order_matches:
        status = 'sheet_mismatch'
    elif key_value_mismatches:
        status = 'value_mismatch'
    elif not content_hash_matches:
        status = 'content_mismatch'
    else:
        status = 'ok'

    return WorkbookComparison(
        expected_path=expectation.relative_path,
        status=status,
        reference_path=reference_profile.relative_path if reference_profile else None,
        candidate_path=candidate_profile.relative_path if candidate_profile else None,
        misplaced_candidate_paths=misplaced,
        expected_sheets=expectation.sheets,
        reference_sheets=reference_profile.sheets if reference_profile else (),
        candidate_sheets=candidate_sheets,
        missing_candidate_sheets=missing_sheets,
        extra_candidate_sheets=extra_sheets,
        sheet_order_matches=sheet_order_matches,
        reference_key_values=reference_profile.key_values if reference_profile else {},
        candidate_key_values=candidate_profile.key_values if candidate_profile else {},
        key_value_mismatches=key_value_mismatches,
        content_hash_matches=content_hash_matches,
    )


def _inspect_workbook_if_exists(root: Path, relative_path: str, key_labels: tuple[str, ...]) -> WorkbookProfile | None:
    path = root / relative_path
    if not path.is_file():
        return None
    return inspect_workbook(path, root, key_labels)


def inspect_workbook(path: Path, root: Path, key_labels: tuple[str, ...] = ()) -> WorkbookProfile:
    import openpyxl

    wb = openpyxl.load_workbook(path, data_only=False)
    profiles = []
    key_values: dict[str, Any] = {}
    workbook_hasher = hashlib.sha256()
    for ws in wb.worksheets:
        nonempty = 0
        formulas = 0
        sample_rows: list[tuple[str, ...]] = []
        sheet_hasher = hashlib.sha256()
        _hash_update(sheet_hasher, ws.title)
        _hash_update(sheet_hasher, ws.max_row)
        _hash_update(sheet_hasher, ws.max_column)
        for merged_range in ws.merged_cells.ranges:
            _hash_update(sheet_hasher, str(merged_range))
        for row in ws.iter_rows():
            values = []
            has_value = False
            for cell in row:
                value = cell.value
                _hash_update(sheet_hasher, cell.coordinate)
                _hash_update(sheet_hasher, _stable_cell_value(value))
                if value is not None:
                    nonempty += 1
                    has_value = True
                    if isinstance(value, str) and value.startswith('='):
                        formulas += 1
                    if isinstance(value, str) and value.strip() in key_labels and cell.column < ws.max_column:
                        key_values[value.strip()] = ws.cell(row=cell.row, column=cell.column + 1).value
                values.append('' if value is None else str(value))
            if has_value and len(sample_rows) < 5:
                while values and values[-1] == '':
                    values.pop()
                sample_rows.append(tuple(values))
        sheet_hash = sheet_hasher.hexdigest()
        _hash_update(workbook_hasher, ws.title)
        _hash_update(workbook_hasher, sheet_hash)
        profiles.append(SheetProfile(
            name=ws.title,
            max_row=ws.max_row,
            max_column=ws.max_column,
            nonempty_cells=nonempty,
            formula_cells=formulas,
            merged_ranges=len(ws.merged_cells.ranges),
            sample_rows=tuple(sample_rows),
            content_hash=sheet_hash,
        ))
    return WorkbookProfile(
        relative_path=path.relative_to(root).as_posix(),
        sheets=tuple(wb.sheetnames),
        sheet_profiles=tuple(profiles),
        key_values=key_values,
        content_hash=workbook_hasher.hexdigest(),
    )


def _key_value_mismatches(reference: dict[str, Any], candidate: dict[str, Any]) -> dict[str, dict[str, Any]]:
    mismatches = {}
    for label in sorted(set(reference) | set(candidate)):
        ref_value = reference.get(label)
        cand_value = candidate.get(label)
        if not _values_equal(ref_value, cand_value):
            mismatches[label] = {'reference': ref_value, 'candidate': cand_value}
    return mismatches


def _values_equal(left: Any, right: Any) -> bool:
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return round(float(left), 2) == round(float(right), 2)
    return left == right


def _hash_update(hasher: Any, value: Any) -> None:
    hasher.update(repr(value).encode('utf-8'))
    hasher.update(b'\x1f')


def _stable_cell_value(value: Any) -> Any:
    if isinstance(value, float):
        return round(value, 10)
    return value
