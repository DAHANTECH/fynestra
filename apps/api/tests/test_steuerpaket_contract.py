from pathlib import Path

import openpyxl

from app.services.steuerpaket_contract import compare_tax_package_contract, render_markdown_report


PERIOD = '2026-06'


def test_contract_report_marks_nested_fynestra_bundle_as_not_monolith_parity(tmp_path: Path):
    reference = tmp_path / 'monolith' / '2026-06_Juni_Steuerpaket_DE'
    candidate = tmp_path / 'fynestra' / '2026-06_Juni_Steuerpaket_DE'
    _build_reference_package(reference)
    _build_nested_candidate_package(candidate)

    comparison = compare_tax_package_contract(reference, candidate, PERIOD)

    assert comparison.status == 'abweichend'
    assert comparison.reference_file_count == 8
    assert comparison.candidate_file_count == 4
    assert 'DE_00_BELEGE_MAPPING_Steuerberater-DE_2026-06.xlsx' in comparison.missing_required_root_files
    assert comparison.misplaced_required_root_files['00_EMAIL_AN_STEUERBERATERIN.txt'] == (
        '00_Manifest/00_EMAIL_AN_STEUERBERATERIN.txt',
    )
    assert 'Ausgangsbelege' in comparison.missing_required_folders
    assert comparison.folder_file_counts['Eingangsbelege'] == {'reference': 1, 'candidate': 0}

    summary = _workbook(comparison, 'DE_00_STEUER_ZUSAMMENFASSUNG_2026-06.xlsx')
    assert summary.status == 'missing'
    assert summary.candidate_path == '03_Steuerdaten/DE_00_STEUER_ZUSAMMENFASSUNG_2026-06.xlsx'
    assert summary.reference_key_values['Einnahmen (brutto)'] == 297.50
    assert summary.candidate_key_values['Einnahmen (brutto)'] == 1234.56

    mapping = _workbook(comparison, 'DE_00_BELEGE_MAPPING_Steuerberater-DE_2026-06.xlsx')
    assert mapping.status == 'missing'
    assert mapping.candidate_sheets == ()

    markdown = render_markdown_report(comparison)
    assert 'Status: **abweichend**' in markdown
    assert '`00_Manifest/00_EMAIL_AN_STEUERBERATERIN.txt`' in markdown
    assert '`Betriebsausgaben 2026-06`' in markdown


def test_reference_package_satisfies_golden_contract(tmp_path: Path):
    reference = tmp_path / 'monolith' / '2026-06_Juni_Steuerpaket_DE'
    _build_reference_package(reference)

    comparison = compare_tax_package_contract(reference, reference, PERIOD)

    assert comparison.status == 'grün'
    assert comparison.missing_required_root_files == ()
    assert comparison.missing_required_folders == ()
    assert comparison.missing_files == ()
    assert comparison.extra_files == ()
    assert _workbook(comparison, 'DE_00_BELEGE_MAPPING_Steuerberater-DE_2026-06.xlsx').candidate_sheets == (
        'Übersicht',
        'Betriebsausgaben 2026-06',
        'Betriebseinnahmen 2026-06',
        'Klärungsbedarf',
        'KFZ & Fahrten',
        'Kostenstruktur 2026-06',
        'Alle Buchungen 2026-06',
        'OSS 2026-06',
        'Checks',
    )


def test_matching_structure_with_different_key_values_is_not_green(tmp_path: Path):
    reference = tmp_path / 'monolith' / '2026-06_Juni_Steuerpaket_DE'
    candidate = tmp_path / 'fynestra' / '2026-06_Juni_Steuerpaket_DE'
    _build_reference_package(reference)
    _build_reference_package(candidate, summary_gross=999.0)

    comparison = compare_tax_package_contract(reference, candidate, PERIOD)
    summary = _workbook(comparison, 'DE_00_STEUER_ZUSAMMENFASSUNG_2026-06.xlsx')

    assert comparison.status == 'abweichend'
    assert summary.status == 'value_mismatch'
    assert summary.key_value_mismatches['Einnahmen (brutto)'] == {
        'reference': 297.50,
        'candidate': 999,
    }


def test_matching_structure_with_mapping_content_drift_is_not_green(tmp_path: Path):
    reference = tmp_path / 'monolith' / '2026-06_Juni_Steuerpaket_DE'
    candidate = tmp_path / 'fynestra' / '2026-06_Juni_Steuerpaket_DE'
    _build_reference_package(reference)
    _build_reference_package(candidate)
    workbook_path = candidate / 'DE_00_BELEGE_MAPPING_Steuerberater-DE_2026-06.xlsx'
    wb = openpyxl.load_workbook(workbook_path)
    wb['Übersicht']['B1'] = 'anderer Wert'
    wb.save(workbook_path)

    comparison = compare_tax_package_contract(reference, candidate, PERIOD)
    mapping = _workbook(comparison, 'DE_00_BELEGE_MAPPING_Steuerberater-DE_2026-06.xlsx')

    assert comparison.status == 'abweichend'
    assert mapping.status == 'content_mismatch'
    assert mapping.content_hash_matches is False


def test_extra_empty_top_level_folder_is_not_green(tmp_path: Path):
    reference = tmp_path / 'monolith' / '2026-06_Juni_Steuerpaket_DE'
    candidate = tmp_path / 'fynestra' / '2026-06_Juni_Steuerpaket_DE'
    _build_reference_package(reference)
    _build_reference_package(candidate)
    (candidate / '00_Manifest').mkdir()

    comparison = compare_tax_package_contract(reference, candidate, PERIOD)

    assert comparison.status == 'abweichend'
    assert comparison.extra_top_level_entries == ('00_Manifest',)


def _workbook(comparison, expected_path: str):
    for item in comparison.workbook_comparisons:
        if item.expected_path == expected_path:
            return item
    raise AssertionError(expected_path)


def _build_reference_package(root: Path, summary_gross: float = 297.50) -> None:
    for folder in ('Ausgangsbelege', 'Eingangsbelege', 'Kontoauszüge', 'OSS', 'Privat', 'Sonstige'):
        (root / folder).mkdir(parents=True, exist_ok=True)
    (root / '00_EMAIL_AN_STEUERBERATERIN.txt').write_text('Hallo', encoding='utf-8')
    (root / '00_PAKET_BESCHREIBUNG.txt').write_text('Beschreibung', encoding='utf-8')
    (root / 'Ausgangsbelege' / 'ausgang.pdf').write_bytes(b'%PDF-out')
    (root / 'Eingangsbelege' / 'eingang.pdf').write_bytes(b'%PDF-in')

    _write_summary(root / 'DE_00_STEUER_ZUSAMMENFASSUNG_2026-06.xlsx', summary_gross)
    _write_workbook(
        root / 'DE_00_BELEGE_MAPPING_Steuerberater-DE_2026-06.xlsx',
        (
            'Übersicht',
            'Betriebsausgaben 2026-06',
            'Betriebseinnahmen 2026-06',
            'Klärungsbedarf',
            'KFZ & Fahrten',
            'Kostenstruktur 2026-06',
            'Alle Buchungen 2026-06',
            'OSS 2026-06',
            'Checks',
        ),
    )
    _write_workbook(root / 'DE_00_BELEG_ARBEITSBASIS_2026-06.xlsx', ('Belegnachweis',))
    _write_workbook(root / 'Kontoauszüge' / 'DE_Stripe_2026-06_Uebersicht.xlsx', ('Stripe Übersicht', 'Einnahmen', 'Auszahlungen'))


def _build_nested_candidate_package(root: Path) -> None:
    (root / '00_Manifest').mkdir(parents=True)
    (root / '03_Steuerdaten').mkdir(parents=True)
    (root / '06_Datev-Upload' / '01_Rechnungseingang').mkdir(parents=True)
    (root / '00_Manifest' / '00_EMAIL_AN_STEUERBERATERIN.txt').write_text('Hallo', encoding='utf-8')
    (root / '00_Manifest' / '00_PAKET_BESCHREIBUNG.txt').write_text('Beschreibung', encoding='utf-8')
    _write_summary(root / '03_Steuerdaten' / 'DE_00_STEUER_ZUSAMMENFASSUNG_2026-06.xlsx', 1234.56)
    _write_workbook(root / '03_Steuerdaten' / 'DE_00_BELEGE_MAPPING_2026-06.xlsx', ('Kennzahlen',))


def _write_summary(path: Path, einnahmen_brutto: float) -> None:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Uebersicht'
    ws.append(['Einnahmen (brutto)', einnahmen_brutto])
    ws.append(['davon Ausgangs-USt', round(einnahmen_brutto * 0.19 / 1.19, 2)])
    ws.append(['Nettoumsatz', round(einnahmen_brutto / 1.19, 2)])
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


def _write_workbook(path: Path, sheets: tuple[str, ...]) -> None:
    wb = openpyxl.Workbook()
    wb.active.title = sheets[0]
    wb.active.append(['Spalte A', 'Spalte B'])
    for sheet in sheets[1:]:
        ws = wb.create_sheet(sheet)
        ws.append(['Spalte A', 'Spalte B'])
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
