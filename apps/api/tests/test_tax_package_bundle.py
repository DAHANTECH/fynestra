import csv
import io
import os
import re
import tempfile
import threading
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import aiosqlite
import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.api.routes import tax_package as tax_package_route
from app.core.database import get_v2_db
from app.main import app
from app.services import google_drive_oauth, payout_csv_source, tax_package_drive_sync_export, tax_package_receipt_linker
from app.services.google_drive_upload import GoogleDriveUploadError, GoogleDriveUploadResult, upload_zip_bundle
from app.services.tax_package_drive_sync_export import export_tax_package_zip_to_drive_sync
from app.scripts import backfill_tax_package_receipts
from app.repositories.credential_repo import set_credentials
from app.repositories.invoice_repo import cancel_invoice, update_payment_status
from app.repositories.tax_report_repo import (
    fetch_at_ledger_berichtigungen, fetch_at_uva_kennzahlen, fetch_belegliste, fetch_period_beleg_files,
)
from app.repositories.tax_package_bundle_repo import (
    tax_package_bundle_folder_name,
    _at_monolith_invoice_list_xlsx_bytes,
    _safe_zip_part,
    _prepare_beleg_embeds,
    _xlsx_workbook_bytes,
    _steuer_zusammenfassung_xlsx_bytes,
    _belege_mapping_xlsx_bytes,
    _fetch_bank_transactions,
    _fetch_monolith_income_values,
    _apply_ust_fa_to_euer,
    _fetch_bank_rows_for_period,
    _monolith_kz66_bank_supplement,
    _monolith_output_values,
    _monolith_summary_private_outflow,
    _monolith_summary_xlsx_bytes,
    _monolith_mapping_xlsx_bytes,
    _business_bank_outflow,
    _ust_finanzamt_inflow,
    _ust_finanzamt_outflow,
    _monolith_receipt_embeds,
    _monolith_paypal_xlsx_bytes,
    _monolith_xlsx_with_reference_layout,
    _monolith_text_from_reference,
    _included_monolith_beleg_rows,
    _monolith_monthly_description_text,
    _monolith_monthly_email_text,
    _monolith_monthly_special_flags,
)
from app.services.steuerpaket_contract import compare_tax_package_contract


def test_bundle_folder_name_matches_drive_convention():
    # Monats-Ordner tragen den Monatsnamen wie die bestehenden Drive-Pakete (Monolith-Konvention),
    # damit die App denselben Ordner anlegt statt einer Dublette.
    assert tax_package_bundle_folder_name('de_paket', 2026, 'monat', 1) == '2026-01_Januar_Steuerpaket_DE'
    assert tax_package_bundle_folder_name('de_paket', 2026, 'monat', 3) == '2026-03_März_Steuerpaket_DE'
    # Quartal/Jahr ohne Monatsname (unveraendert).
    assert tax_package_bundle_folder_name('at_uva', 2026, 'quartal', 2) == '2026-Q2_Steuerpaket_AT'
    assert tax_package_bundle_folder_name('oss', 2026, 'quartal', 1) == '2026-Q1_Steuerpaket_EU'


def test_bundle_folder_name_provenance_suffix():
    # Ohne Suffix unveraendert (Monolith-Konvention bleibt Default).
    assert tax_package_bundle_folder_name('de_paket', 2026, 'monat', 6) == '2026-06_Juni_Steuerpaket_DE'
    # Mit Provenienz-Suffix wird der Erzeuger-/Datums-Marker angehaengt -> eigener Ordner,
    # ueberschreibt das gleichnamige Monolith-Paket NICHT (Parallel-Testing).
    assert tax_package_bundle_folder_name('de_paket', 2026, 'monat', 6, 'FYNESTRA_20260626') == \
        '2026-06_Juni_Steuerpaket_DE_FYNESTRA_20260626'
    # Fuehrende/abschliessende Unterstriche/Leerzeichen im Suffix werden normalisiert (kein '__').
    assert tax_package_bundle_folder_name('de_paket', 2026, 'monat', 6, '_FYNESTRA_20260626_') == \
        '2026-06_Juni_Steuerpaket_DE_FYNESTRA_20260626'
    # Leerer Suffix == kein Suffix.
    assert tax_package_bundle_folder_name('de_paket', 2026, 'monat', 6, '') == '2026-06_Juni_Steuerpaket_DE'


def test_drive_sync_export_extracts_flat_package_and_archives_existing(tmp_path):
    folder = '2026-06_Juni_Steuerpaket_DE_FYNESTRA'
    existing = tmp_path / folder
    existing.mkdir()
    (existing / 'alt.txt').write_text('alt', encoding='utf-8')

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode='w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f'{folder}/00_EMAIL_AN_STEUERBERATERIN.txt', 'mail')
        archive.writestr(f'{folder}/Kontoauszüge/DE_FYRST_2026-06_Girokonto_Kontoauszug.csv', 'konto')

    result = export_tax_package_zip_to_drive_sync(
        zip_bytes=buffer.getvalue(),
        zip_root_folder=folder,
        final_folder_name=folder,
        drive_base=tmp_path,
    )

    assert result.folder_name == folder
    assert result.local_path == tmp_path / folder
    assert result.folder_url.startswith('file://')
    assert sorted(result.written_files) == [
        '00_EMAIL_AN_STEUERBERATERIN.txt',
        'Kontoauszüge/DE_FYRST_2026-06_Girokonto_Kontoauszug.csv',
    ]
    assert (tmp_path / folder / '00_EMAIL_AN_STEUERBERATERIN.txt').read_text(encoding='utf-8') == 'mail'
    assert not (tmp_path / folder / folder).exists()
    assert result.archived_path is not None
    assert result.archived_path.parent == tmp_path / '_Archiv'
    assert result.archived_path.name.endswith(f'_{folder}')
    assert (result.archived_path / 'alt.txt').read_text(encoding='utf-8') == 'alt'


def test_drive_sync_export_rejects_unstable_target_folder(tmp_path):
    with pytest.raises(ValueError, match='Ungueltiger FYNESTRA-Zielordner'):
        export_tax_package_zip_to_drive_sync(
            zip_bytes=b'not-used',
            zip_root_folder='root',
            final_folder_name='../2026-06_Juni_Steuerpaket_DE',
            drive_base=tmp_path,
        )


def test_drive_sync_export_uses_unique_tmp_folder_and_ignores_fresh_concurrent_tmp(tmp_path):
    # Gegencheck HOCH 6 (Doppel-Klick-Race): ein FRISCHER .tmp-*-Ordner (simuliert einen
    # gerade laufenden zweiten Export desselben Pakets) darf von einem weiteren Aufruf NICHT
    # angefasst werden - früher war der tmp-Pfad deterministisch, ein exists()+rmtree hätte
    # genau diesen mitten im Schreiben gelöscht.
    folder = '2026-06_Juni_Steuerpaket_DE_FYNESTRA'
    other_running_tmp = tmp_path / f'{folder}.tmp-other-request-in-flight'
    other_running_tmp.mkdir()
    (other_running_tmp / 'wird-gerade-geschrieben.txt').write_text('mitten im schreiben', encoding='utf-8')

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode='w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f'{folder}/00_EMAIL_AN_STEUERBERATERIN.txt', 'mail')

    result = export_tax_package_zip_to_drive_sync(
        zip_bytes=buffer.getvalue(),
        zip_root_folder=folder,
        final_folder_name=folder,
        drive_base=tmp_path,
    )

    assert result.local_path == tmp_path / folder
    assert (tmp_path / folder / '00_EMAIL_AN_STEUERBERATERIN.txt').is_file()
    # Der fremde, gerade laufende tmp-Ordner ist unberührt - nicht gelöscht, nicht verschoben.
    assert other_running_tmp.is_dir()
    assert (other_running_tmp / 'wird-gerade-geschrieben.txt').read_text(encoding='utf-8') == 'mitten im schreiben'


def test_drive_sync_export_cleans_up_stale_orphaned_tmp_folders(tmp_path):
    # Verwaiste tmp-Ordner (z.B. nach Prozessabsturz während eines früheren Exports) werden
    # nur aufgeräumt, wenn sie ÄLTER als 1 Tag sind - ein frischer tmp-Ordner (möglicher
    # gerade laufender Export) bleibt unangetastet.
    folder = '2026-06_Juni_Steuerpaket_DE_FYNESTRA'
    stale = tmp_path / f'{folder}.tmp-stale-orphan'
    stale.mkdir()
    old_timestamp = (datetime.now() - timedelta(days=2)).timestamp()
    os.utime(stale, (old_timestamp, old_timestamp))
    fresh = tmp_path / f'{folder}.tmp-fresh-orphan'
    fresh.mkdir()

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, mode='w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f'{folder}/00_EMAIL_AN_STEUERBERATERIN.txt', 'mail')

    export_tax_package_zip_to_drive_sync(
        zip_bytes=buffer.getvalue(),
        zip_root_folder=folder,
        final_folder_name=folder,
        drive_base=tmp_path,
    )

    assert not stale.exists()
    assert fresh.is_dir()


def test_drive_sync_export_serializes_concurrent_exports_of_same_target(tmp_path, monkeypatch):
    # P2-4 (Codex-Review, TOCTOU): archivieren+ersetzen ist jetzt ein kritischer Abschnitt pro
    # Zielordner - zwei ECHT gleichzeitige Exporte auf denselben Zielordner dürfen sich nicht
    # überlappen. Zählt, wie viele Threads gleichzeitig im kritischen Abschnitt sind (muss
    # immer <= 1 bleiben) statt sich auf Timing/sleep-Zufall zu verlassen.
    folder = '2026-06_Juni_Steuerpaket_DE_FYNESTRA'
    original_archive = tax_package_drive_sync_export._archive_existing_folder
    concurrent = {'active': 0, 'max_seen': 0}
    counter_guard = threading.Lock()

    def slow_archive(target_folder, archive_root):
        with counter_guard:
            concurrent['active'] += 1
            concurrent['max_seen'] = max(concurrent['max_seen'], concurrent['active'])
        try:
            threading.Event().wait(0.15)  # künstliche Verzögerung für echte Überlappung
            return original_archive(target_folder, archive_root)
        finally:
            with counter_guard:
                concurrent['active'] -= 1

    monkeypatch.setattr(tax_package_drive_sync_export, '_archive_existing_folder', slow_archive)

    def make_zip(text):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, mode='w', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(f'{folder}/00_EMAIL_AN_STEUERBERATERIN.txt', text)
        return buffer.getvalue()

    results: dict[str, object] = {}
    errors: list[Exception] = []

    def run_export(label, text):
        try:
            results[label] = export_tax_package_zip_to_drive_sync(
                zip_bytes=make_zip(text), zip_root_folder=folder, final_folder_name=folder, drive_base=tmp_path,
            )
        except Exception as exc:  # pragma: no cover - nur zur Diagnose bei Testfehlern
            errors.append(exc)

    t1 = threading.Thread(target=run_export, args=('first', 'inhalt-1'))
    t2 = threading.Thread(target=run_export, args=('second', 'inhalt-2'))
    t1.start()
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)

    assert not errors
    assert concurrent['max_seen'] == 1
    assert len(results) == 2
    assert (tmp_path / folder / '00_EMAIL_AN_STEUERBERATERIN.txt').is_file()
    # Genau einer der beiden hat den anderen archiviert (Reihenfolge nicht deterministisch,
    # aber exakt ein archived_path muss gesetzt sein).
    archived_flags = [bool(r.archived_path) for r in results.values()]
    assert archived_flags.count(True) == 1


def test_steuer_zusammenfassung_xlsx_values():
    # Die XLSX übernimmt die synthetischen Rechnerwerte unverändert ins bestehende Layout.
    import openpyxl
    out = {
        'einnahmen_brutto': 14280.00, 'einnahmen_netto': 12000.00, 'ausgangs_ust': 2280.00,
        'vorsteuer_kz66': 280.00, 'vorsteuer_kz62': 0.0, 'ust_zahllast': 2000.00,
        'ust_bereits_bezahlt': 0.0, 'ust_noch_offen': 2000.00, 'betriebsausgaben': 3500.00,
        'gewinn_euer': 15000.0, 'est_schaetzung': 6600.00, 'est_satz': 0.44,
        'est_bereits_bezahlt': 0.0, 'est_noch_offen': 6600.00,
        'oss': {'gesamt_netto': 800.00, 'gesamt_ust': 160.00, 'nach_land': {}, 'count': 4},
    }
    cov = {'record_count': 240, 'classified_records': 76, 'unclassified_records': 164,
           'cancelled_records': 2, 'coverage_pct': 31.7, 'status': 'partial', 'confidence': 'medium'}
    data = _steuer_zusammenfassung_xlsx_bytes('2026-01', '01/2026', out, cov)
    ws = openpyxl.load_workbook(io.BytesIO(data)).active
    rows = {str(ws.cell(r, 1).value): ws.cell(r, 2).value for r in range(1, ws.max_row + 1)}
    assert rows['Nettoumsatz'] == 12000.00
    assert rows['Ausgangs-USt'] == 2280.00
    assert rows['Vorsteuer (Kz66)'] == 280.00
    assert rows['USt-Zahllast'] == 2000.00
    assert rows['OSS Nettoumsatz gesamt'] == 800.00
    assert rows['Gewinn (EUeR)'] == 15000.0
    # Sektions-Ueberschriften im Monolith-Layout vorhanden
    labels = {str(ws.cell(r, 1).value) for r in range(1, ws.max_row + 1)}
    assert {'EINNAHMEN', 'UMSATZSTEUER', 'OSS (EU B2C excl. DE+AT)', 'EINKOMMENSTEUER (SCHAETZUNG)',
            'DATENQUALITAET (ABGLEICH-STATUS)'} <= labels


def test_xlsx_workbook_bytes_escapes_formula_like_text():
    import openpyxl

    data = _xlsx_workbook_bytes({
        'Daten': [
            ['Partner', 'Zweck', 'Betrag'],
            ['=cmd|A1', '+SUMME(A1:A2)', 12.34],
            ['@lookup', '-not-a-number', -5.0],
        ],
    })
    ws = openpyxl.load_workbook(io.BytesIO(data), data_only=False)['Daten']

    assert ws['A2'].value == "'=cmd|A1"
    assert ws['B2'].value == "'+SUMME(A1:A2)"
    assert ws['A3'].value == "'@lookup"
    assert ws['B3'].value == "'-not-a-number"
    assert ws['C2'].value == 12.34
    assert ws['C3'].value == -5.0


def test_belege_mapping_xlsx_values():
    # MAPPING uebernimmt EUeR-Werte aus dem rechner-output + Privatentnahmen separat;
    # ESt ist als Schaetzung gekennzeichnet, keine erfundene Kategorie-Aufschluesselung.
    import openpyxl
    out = {
        'einnahmen_netto': 12000.00, 'betriebsausgaben': 3500.00, 'gewinn_euer': 15000.0,
        'ust_zahllast': 2000.00, 'ust_noch_offen': 2000.00, 'est_schaetzung': 6600.00,
        'est_satz': 0.44, 'est_noch_offen': 6600.00,
    }
    # einnahmen_euer = EUeR-Basis (gewinn_einnahmen_netto), NICHT die Kz81-Bemessung 12000.00
    data = _belege_mapping_xlsx_bytes('2026-01', '01/2026', out, 2500.00, 18500.00)
    ws = openpyxl.load_workbook(io.BytesIO(data)).active
    rows = {str(ws.cell(r, 1).value): ws.cell(r, 2).value for r in range(1, ws.max_row + 1)}
    assert rows['Einnahmen netto (realisiert)'] == 18500.00
    assert rows['Gewinn vor Steuern (EUeR)'] == 15000.0
    # EUeR rechnet konsistent auf: Einnahmen - Betriebsausgaben = Gewinn
    assert round(rows['Einnahmen netto (realisiert)'] - rows['Betriebsausgaben (biz_share-gewichtet)'], 2) == rows['Gewinn vor Steuern (EUeR)']
    assert rows['Privatentnahmen gesamt'] == 2500.00
    assert rows['USt-Zahllast'] == 2000.00
    assert rows['ESt-Schaetzung (inkl. Soli)'] == 6600.00
    labels = {str(ws.cell(r, 1).value) for r in range(1, ws.max_row + 1)}
    assert {'EUeR (§4 Abs. 3 EStG)', 'PRIVATENTNAHMEN / PRIVATE ABFLUESSE',
            'STEUERRUECKLAGE (SCHAETZUNG - nicht verbindlich)'} <= labels


def test_safe_zip_part_preserves_umlauts():
    # Der Maerz-Ordnername darf im ZIP-Pfad NICHT zu 'M_rz' verstuemmelt werden (Codex-P2).
    assert _safe_zip_part('2026-03_März_Steuerpaket_DE') == '2026-03_März_Steuerpaket_DE'
    assert _safe_zip_part('Eingangsbelege/20260408_EK_Anthropic_60,00-EUR.pdf') == 'Eingangsbelege/20260408_EK_Anthropic_60,00-EUR.pdf'
    assert _safe_zip_part('Eingangsbelege/Beleg-für-Hotel.pdf') == 'Eingangsbelege/Beleg-für-Hotel.pdf'


def test_monolith_paypal_xlsx_uses_reference_sheet_shape():
    import openpyxl
    rows = [
        {
            'date': '2026-01-12',
            'counterparty': 'PayPal Europe S.a.r.l. et Cie S.C.A',
            'purpose': 'PP.TEST1001.PP/ABBUCHUNG VOM PAYPAL-KONTO',
            'amount': 1500.50,
            'direction': 'inflow',
            'status': 'unmatched',
        },
        {
            'date': '2026-01-13',
            'counterparty': 'ABRECHNUNG KARTE',
            'purpose': 'PAYPAL .PAYPAL//TEST-1001',
            'amount': 23.8,
            'direction': 'outflow',
            'status': 'matched',
        },
    ]
    wb = openpyxl.load_workbook(io.BytesIO(_monolith_paypal_xlsx_bytes('2026-01', rows)), read_only=True)
    try:
        assert wb.sheetnames == ['PayPal Übersicht', 'Einnahmen', 'Auszahlungen', 'Rückerstattungen']
    finally:
        wb.close()


def test_monolith_xlsx_with_reference_layout_preserves_styles_and_dimensions(tmp_path):
    import openpyxl
    ref = tmp_path / 'template.xlsx'
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Uebersicht'
    ws['A1'] = 'ALT'
    ws['B1'] = 1
    ws['A10'] = 'bleibt-layout'
    ws.merge_cells('A2:B2')
    ws['A1'].fill = openpyxl.styles.PatternFill(fill_type='solid', fgColor='FF112233')
    ws['A1'].font = openpyxl.styles.Font(bold=True, color='FFFFFFFF')
    ws.column_dimensions['A'].width = 44
    ws.freeze_panes = 'A3'
    wb.save(ref)
    wb.close()

    generated = _xlsx_workbook_bytes({'Uebersicht': [['NEU', 42], ['merged-left', 'merged-right']]})
    out = _monolith_xlsx_with_reference_layout(generated, ref)
    got = openpyxl.load_workbook(io.BytesIO(out))
    try:
        ws = got['Uebersicht']
        assert ws.max_row == 10
        assert ws.max_column == 2
        assert ws['A1'].value == 'NEU'
        assert ws['B1'].value == 42
        assert ws['A2'].value == 'merged-left'
        assert ws['B2'].value == 'merged-right'
        assert ws['A10'].value is None
        assert 'A2:B2' not in {str(rng) for rng in ws.merged_cells.ranges}
        assert ws['A1'].fill.fgColor.rgb == 'FF112233'
        assert ws['A1'].font.bold is True
        assert ws.column_dimensions['A'].width == 44
        assert ws.freeze_panes == 'A3'
    finally:
        got.close()


def test_monolith_xlsx_with_reference_layout_grows_before_footer(tmp_path):
    import openpyxl
    ref = tmp_path / 'template.xlsx'
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Daten'
    ws.append(['Datum', 'Partner'])
    ws.append(['alt-1', 'partner-1'])
    ws.append(['bitte ausfuellen', None])
    ws.merge_cells('A3:B3')
    ws.append(['Hinweis bleibt unten', None])
    ws.merge_cells('A4:B4')
    ws['A2'].fill = openpyxl.styles.PatternFill(fill_type='solid', fgColor='FFECEFF1')
    ws['A2'].font = openpyxl.styles.Font(color='FF111111')
    wb.save(ref)
    wb.close()

    generated = _xlsx_workbook_bytes({
        'Daten': [
            ['Datum', 'Partner'],
            ['neu-1', 'partner-1'],
            ['neu-2', 'partner-2'],
            ['neu-3', 'partner-3'],
            ['neu-4', 'partner-4'],
        ],
    })
    out = _monolith_xlsx_with_reference_layout(generated, ref)
    got = openpyxl.load_workbook(io.BytesIO(out))
    try:
        ws = got['Daten']
        assert ws.max_row == 6
        assert [ws.cell(row, 1).value for row in range(2, 6)] == ['neu-1', 'neu-2', 'neu-3', 'neu-4']
        assert ws['B3'].value == 'partner-2'
        assert ws['A6'].value == 'Hinweis bleibt unten'
        assert 'A6:B6' in {str(rng) for rng in ws.merged_cells.ranges}
        assert ws['A4'].fill.fgColor.rgb == 'FFECEFF1'
    finally:
        got.close()


def test_monolith_text_from_reference_keeps_mail_shape_and_replaces_values(tmp_path):
    ref = tmp_path / 'mail.txt'
    ref.write_text(
        'An: musterkanzlei@example.test\n'
        'Betreff: Steuerpaket DE - Juni 2026\n'
        '\n'
        'FINANZKENNZAHLEN\n'
        '  Einnahmen netto (19 %):        250.00 EUR\n'
        '  Ausgangs-USt:                   47.50 EUR\n'
        '  Vorsteuer (Kz. 66):             30.00 EUR\n'
        '  USt-Zahllast:                   17.50 EUR\n',
        encoding='utf-8',
    )
    text = _monolith_text_from_reference(
        ref,
        'fallback',
        {'einnahmen_netto': 100.0, 'ausgangs_ust': 19.0, 'vorsteuer_kz66': 3.8, 'ust_zahllast': 15.2},
        [],
        0.0,
    )

    assert text.startswith('An: musterkanzlei@example.test\r\nBetreff: Steuerpaket DE - Juni 2026')
    assert '  Einnahmen netto (19 %):        100.00 EUR' in text
    assert '  Ausgangs-USt:                   19.00 EUR' in text
    assert '  Vorsteuer (Kz. 66):              3.80 EUR' in text
    assert '  USt-Zahllast:                   15.20 EUR' in text


def test_monolith_text_from_reference_keeps_financial_template_spacing_and_profit(tmp_path):
    ref = tmp_path / 'beschreibung.txt'
    ref.write_text(
        'FINANZÜBERSICHT\n'
        '  Einnahmen (netto):             250.00 EUR\n'
        '  Betriebsausgaben:            7,200.00 EUR\n'
        '  Privatausgaben:              3,300.00 EUR  (kein Betriebsaufwand, nicht EÜR-wirksam)\n'
        '  Ausgaben gesamt:            10,500.00 EUR\n'
        '  Gewinn (netto ./. Betriebsausgaben):  -6,950.00 EUR\n',
        encoding='utf-8',
    )
    text = _monolith_text_from_reference(
        ref,
        'fallback',
        {'einnahmen_netto': 250.00},
        [{'direction': 'outflow', 'counterparty': 'Software GmbH', 'purpose': 'Abo', 'amount': 7200.00}],
        3500.00,
    )

    assert '  Einnahmen (netto):             250.00 EUR' in text
    assert '  Betriebsausgaben:            7,200.00 EUR' in text
    assert '  Privatausgaben:              3,500.00 EUR  (kein Betriebsaufwand, nicht EÜR-wirksam)' in text
    assert '  Ausgaben gesamt:            10,700.00 EUR' in text
    assert '  Gewinn (netto ./. Betriebsausgaben):  -6,950.00 EUR' in text


def test_monolith_monthly_text_templates_keep_monolith_shape_with_fynestra_values():
    output = {
        'einnahmen_netto': 250.00,
        'ausgangs_ust': 47.50,
        'vorsteuer_kz66': 31.50,
        'ust_zahllast': 16.00,
        'oss': {'count': 1, 'gesamt_netto': 100.0},
    }
    bank_rows = [
        {'direction': 'outflow', 'counterparty': 'Software GmbH', 'purpose': 'Abo', 'amount': 7200.00},
    ]
    beleg_rows = [
        {'beleg_classification': 'rechnungsausgang'},
        {'beleg_classification': 'rechnungsausgang'},
        {'beleg_classification': 'rechnungseingang'},
        {'beleg_classification': 'rechnungseingang'},
        {'beleg_classification': 'rechnungseingang'},
    ]

    special_flags = _monolith_monthly_special_flags(
        output,
        {'belege': [{'status': 'at_ledger', 'customer_land': 'AT'}]},
        bank_rows,
    )
    email = _monolith_monthly_email_text(
        2026, 6, output, bank_rows, 3500.00, beleg_rows, ['FYRST', 'Stripe'], special_flags,
        profile={'inhaber': 'Max Mustermann'},
    )
    description = _monolith_monthly_description_text(
        '2026-06', 2026, 6, output, bank_rows, 3500.00, beleg_rows, ['FYRST', 'Stripe'],
        special_flags,
    )

    assert email.startswith('An: (Steuerberatung DE, Adresse beim Versand eintragen)\r\nBetreff: Steuerpaket DE - Juni 2026')
    assert 'Sehr geehrte Damen und Herren,' in email
    assert 'musterkanzlei' not in email.lower()
    assert '  - 2 Ausgangsrechnungen (WooCommerce/FYNESTRA, Ausgangsbelege/)' in email
    assert '  - 3 Eingangsbelege (Gmail-/Drive-PDFs, Eingangsbelege/)' in email
    assert '  Einnahmen netto (19 %):        250.00 EUR' in email
    assert '  Vorsteuer (Kz. 66):             31.50 EUR' in email
    assert '  Privatausgaben:              3,500.00 EUR  (kein Betriebsaufwand, nicht EÜR-wirksam)' in email
    assert '  Gewinn (netto ./. Betriebsausgaben ./. USt-Zahlungen):  -6,950.00 EUR' in email
    assert '  OSS-Rechnungen (EU-Ausland):    Ja' in email
    assert '  Verkauefe Oesterreich (AT):     Ja' in email
    assert '  DriversNote-Fahrtenbericht:     Nein' in email
    assert 'Mit freundlichen Gruessen\r\nMax Mustermann' in email
    assert re.search(r'\(Erstellt am \d{2}\.\d{2}\.\d{4}\)$', email)

    assert description.startswith('============================================================\r\n  STEUERPAKET DEUTSCHLAND - 2026-06')
    assert '  Zeitraum:         01.06.2026 bis 30.06.2026' in description
    assert 'FINANZUEBERSICHT' in description
    assert '  Betriebsausgaben:            7,200.00 EUR' in description
    assert '  Privatausgaben:              3,500.00 EUR  (kein Betriebsaufwand, nicht EÜR-wirksam)' in description
    assert '  Ausgaben gesamt:            10,700.00 EUR' in description
    assert '  Gewinn (netto ./. Betriebsausgaben ./. USt-Zahlungen):  -6,950.00 EUR' in description
    assert '  Ausgangsbelege/                       2 Ausgangsrechnungen (WooCommerce/FYNESTRA)' in description
    assert '  Eingangsbelege/                       3 Eingangsbelege (Gmail-/Drive-PDFs)' in description
    assert '  OSS-Rechnungen (EU-Ausland):    Ja' in description
    assert '  Verkäufe Österreich (AT):       Ja' in description
    assert 'Kontoauszüge/DE_FYRST_2026-06_Girokonto_Kontoauszug.csv' in description


def _bankzeile(counterparty: str, purpose: str, amount: float, direction: str = 'outflow') -> dict:
    return {'direction': direction, 'counterparty': counterparty, 'purpose': purpose, 'amount': amount}


# Synthetische Verwendungszwecke mit unterschiedlichen Steuerarten und Schreibweisen.
@pytest.mark.parametrize('counterparty, purpose, betrag', [
    ('Finanzamt Musterstadt', 'StNr 12/345/67890 QI 2026 Umsatzsteuer-Vorauszahlung', 1200.00),
    ('Finanzamt Musterstadt', 'UVA 05/26', 1200.0),
    ('Musterstädter FinanzCumter', 'Steuernummer 12/345/67890, USt-Vorauszahlung IV/2025', 1480.00),
    ('Finanzamt Musterstadt', 'Kaution Umsatzsteuer-Sondervorauszahlung in Höhe von 1/11', 2100.0),
    ('Bundeskasse Musterstadt', 'DE/DE111222333/Q1.2026 Kassenzeichen 900000000001', 145.00),
    ('Finanzamt Musterstadt', 'StNr 12/345/67890 USt 2024 Nachzahlung', 2200.00),
    ('Finanzamt Österreich Musterstadt', '12 345 6789', 430.00),
])
def test_ust_zahlung_ans_finanzamt_ist_euer_betriebsausgabe(counterparty, purpose, betrag):
    """§11 EStG Abflussprinzip: gezahlte USt mindert den EÜR-Gewinn im Abflussmonat.
    Die Zeile gehört in den eigenen USt-Topf, nicht in die normalen Betriebsausgaben."""
    row = _bankzeile(counterparty, purpose, betrag)
    profile = {'ust_idnr': 'DE111222333', 'oss_kassenzeichen': '900000000001'}
    assert _ust_finanzamt_outflow(row, profile=profile) is True
    assert _business_bank_outflow(row, profile=profile) is False


# ESt/Soli sind privat, GewSt ist nach §4 Abs. 5b EStG nicht abziehbar; gemischte
# FA-Sammelzahlungen bleiben konservativ draußen und werden manuell aufgeteilt.
@pytest.mark.parametrize('purpose', [
    'StNr 12/345/67890 Gewerbesteuer-Nachzahlung 2024',
    'StNr 12/345/67890 GewSt 2024 freiwillige Vorauszahlung',
    'StNr 12/345/67890 Einkommensteuer-Nachzahlung 2024',
    'StNr 12/345/67890 ESt 2024 freiwillige Vorauszahlung',
    'ESt 2024 und USt 2024 Sammelzahlung',
    'Solidaritätszuschlag 2024',
])
def test_ertragsteuern_und_gemischte_sammelzahlungen_bleiben_ohne_ust_ansatz(purpose):
    row = _bankzeile('Finanzamt Musterstadt', purpose, 240.0)
    assert _ust_finanzamt_outflow(row) is False


def test_zahlung_august_loest_keinen_ust_treffer_aus():
    """Wortgrenzen-Falle: ohne \\b würde 'August' über die Teilzeichenkette 'ust' matchen."""
    row = _bankzeile('Max Mustermann', 'Zahlung August', 1500.0)
    assert _ust_finanzamt_outflow(row) is False
    assert _business_bank_outflow(row) is True


def test_ust_erstattung_vom_finanzamt_ist_betriebseinnahme():
    """Synthetischer Eingang: 'ERSTATT... UMS.ST' kommt ohne Wort 'Umsatzsteuer'."""
    row = _bankzeile(
        'ZAHLUNGSVERKEHR MUSTERSTÄDTER FINANZAEMTER',
        'ERSTATT.012/345/67890 UMS.ST 3VJ.25 125,00 EUR', 125.00, direction='inflow',
    )
    assert _ust_finanzamt_inflow(row) is True


def test_sammelerstattung_ohne_steuerart_bleibt_ausserhalb_der_euer():
    """Ein Eingang ohne Steuerart darf nicht als USt-Erstattung
    angesetzt werden, solange die Erstattungsmitteilung nicht ausgewertet ist."""
    row = _bankzeile(
        'ZAHLUNGSVERKEHRMUSTERSTÄDTER FINANZAEMTER',
        'ERSTATT.012/345/67890 DIE AUFLISTUNG DER EINZELNEN ERSTATTUNGSPOSTEN IST '
        'AUS DER ERSTATTUNGSMITTEILUNG ZU ENTNEHMEN.', 4500.00, direction='inflow',
    )
    assert _ust_finanzamt_inflow(row) is False


def test_kundeneingang_mit_umsatzsteuer_im_zweck_ist_keine_ust_erstattung():
    """Ohne Zahlstellen-Prüfung würde ein Kundeneingang mit 'inkl. Umsatzsteuer' im
    Verwendungszweck als Erstattung gelten und den EÜR-Gewinn doppelt erhöhen."""
    row = _bankzeile('Erika Musterfrau', 'Rechnung 2026/118 inkl. Umsatzsteuer 19%', 1190.0,
                     direction='inflow')
    assert _ust_finanzamt_inflow(row) is False


def test_euer_gewinn_beruecksichtigt_ust_zahlung_und_ust_erstattung():
    """Ende-zu-Ende über den Mailentwurf: USt-Zahlung mindert, USt-Erstattung erhöht den
    Gewinn; die USt-Zahlung erscheint als eigene Zeile statt still in den Betriebsausgaben."""
    output = {'einnahmen_netto': 250.00, 'ausgangs_ust': 47.50, 'vorsteuer_kz66': 31.50,
              'ust_zahllast': 16.00}
    bank_rows = [
        _bankzeile('Software GmbH', 'Abo', 7200.00),
        _bankzeile('Finanzamt Musterstadt',
                   'StNr 12/345/67890 QI 2026 Umsatzsteuer-Vorauszahlung', 1200.00),
        _bankzeile('ZAHLUNGSVERKEHR MUSTERSTÄDTER FINANZAEMTER',
                   'ERSTATT.012/345/67890 UMS.ST 3VJ.25', 125.00, direction='inflow'),
    ]

    email = _monolith_monthly_email_text(
        2026, 6, output, bank_rows, 3500.00, [], ['FYRST'], {},
    )

    # 250.00 + 125.00 - 7,200.00 - 1,200.00
    assert '  Gewinn (netto ./. Betriebsausgaben ./. USt-Zahlungen):  -8,025.00 EUR' in email
    assert '  Betriebsausgaben:            7,200.00 EUR' in email
    assert '  USt-Zahlungen Finanzamt:     1,200.00 EUR  (Betriebsausgabe EÜR, §11 EStG Abflussprinzip)' in email
    assert '  USt-Erstattung Finanzamt:      125.00 EUR  (Betriebseinnahme EÜR, §11 EStG Zuflussprinzip)' in email
    # Ausgaben gesamt bleibt vollständig: 7,200.00 + 1,200.00 + 3,500.00
    assert '  Ausgaben gesamt:            11,900.00 EUR' in email


def test_privatabfluss_mit_mwst_im_zweck_bleibt_privat(monkeypatch):
    """Sonst zählte derselbe Betrag zugleich als Privatentnahme und als USt-Betriebsausgabe
    und würde in 'Ausgaben gesamt' doppelt erscheinen (Codex-P1)."""
    monkeypatch.setattr('app.repositories.tax_package_bundle_repo.rule_strings',
                        lambda key: ['booking.com'] if key == 'private_bank_markers' else [])
    row = _bankzeile('Booking.com', 'Hotelbuchung inkl. MwSt', 420.0)
    assert _ust_finanzamt_outflow(row) is False
    assert _business_bank_outflow(row) is False


def test_ustva_abkuerzung_wird_als_ust_zahlung_erkannt():
    row = _bankzeile('Finanzamt Musterstadt', 'StNr 12/345/67890 UStVA 06/2026', 1200.0)
    assert _ust_finanzamt_outflow(row) is True


def test_monatsgewinn_laesst_fiskus_erstattung_ohne_steuerart_draussen():
    """Der Bankeingang enthält alle Eingänge; eine Sammelerstattung ohne erkennbare Steuerart
    darf den EÜR-Monatsgewinn nicht erhöhen."""
    import openpyxl
    bank_rows = [
        _bankzeile('Kunde GmbH', 'Rechnung 2026/07', 5000.0, direction='inflow'),
        _bankzeile('ZAHLUNGSVERKEHRMUSTERSTÄDTER FINANZAEMTER',
                   'ERSTATT.012/345/67890 DIE AUFLISTUNG DER EINZELNEN ERSTATTUNGSPOSTEN IST '
                   'AUS DER ERSTATTUNGSMITTEILUNG ZU ENTNEHMEN.', 4500.00, direction='inflow'),
        _bankzeile('Software GmbH', 'Abo', 1000.0),
    ]

    data = _monolith_mapping_xlsx_bytes(
        '2025-11', '11/2025', bank_rows, {'ust_zahllast': 0.0, 'est_schaetzung': 0.0},
        {'belege': []}, 0.0, 0.0,
    )
    ws = openpyxl.load_workbook(io.BytesIO(data))['Übersicht']
    rows = {str(ws.cell(r, 1).value): ws.cell(r, 2).value for r in range(1, ws.max_row + 1)}

    assert rows['Bankeingang gesamt (Kontoauszug)'] == 9500.00
    assert rows['./. Fiskus-Erstattung ohne geklärte Steuerart'] == -4500.00
    # Der Formel-Schutz stellt Labels mit fuehrendem '=' ein Apostroph voran.
    # 9,500.00 - 4,500.00 - 1,000.00
    assert rows["' = Monatsgewinn vor Steuern"] == 4000.0


def test_steuer_zusammenfassung_weist_ust_zahlung_als_eigene_position_aus():
    import openpyxl
    bank_rows = [
        _bankzeile('Software GmbH', 'Abo', 7200.00),
        _bankzeile('Bundeskasse Musterstadt', 'DE/DE111222333/Q1.2026 Kassenzeichen 900000000001', 145.00),
    ]

    data = _monolith_summary_xlsx_bytes('2026-05', bank_rows, {'einnahmen_netto': 250.00}, 3500.00,
                                       profile={'ust_idnr': 'DE111222333', 'oss_kassenzeichen': '900000000001'})
    ws = openpyxl.load_workbook(io.BytesIO(data)).active
    rows = {str(ws.cell(r, 1).value): ws.cell(r, 2).value for r in range(1, ws.max_row + 1)}

    assert rows['Betriebliche Ausgaben (Kontoauszug)'] == 7200.00
    assert rows['USt-Zahlungen Finanzamt (Betriebsausgabe EÜR, §11 EStG)'] == 145.00
    assert rows['Betriebsausgaben gesamt'] == 7345.00
    assert rows['Ausgaben gesamt (aus Geschäftskonto)'] == 10845.00


def test_monolith_monthly_special_flags_detect_driversnote_from_embedded_receipts():
    special_flags = _monolith_monthly_special_flags(
        {'oss': {'count': 0, 'gesamt_netto': 0.0}},
        {'belege': []},
        [{'direction': 'outflow', 'counterparty': 'Bank', 'purpose': 'Auszahlung', 'amount': 1.0}],
        [{
            'beleg_classification': 'rechnungseingang',
            'beleg_path': '2026/01_Rechnungseingang/20260601_Eigenbeleg_DriversNote_Fahrtenbericht.pdf',
            'invoice_number': 'DN-2026-06',
            'partner_name': 'Beispiel',
            'description': '',
        }],
    )

    assert special_flags['driversnote'] is True


@pytest.mark.asyncio
async def test_period_beleg_files_feed_description_into_driversnote_flag():
    db = await _setup_db()
    await db.execute(
        """
        UPDATE belegtransaktion
        SET beleg_classification = 'rechnungseingang',
            beleg_path = '/receipts/dn.pdf',
            invoice_number = 'DN-2026-06',
            description = 'Monatlicher Fahrtenbericht Juni 2026'
        WHERE id = 'er-1'
        """
    )
    await db.commit()

    rows = await fetch_period_beleg_files(db, ('2026-01-01', '2026-02-01'))
    special_flags = _monolith_monthly_special_flags(
        {'oss': {'count': 0, 'gesamt_netto': 0.0}},
        {'belege': []},
        [],
        rows,
    )

    assert any(row.get('description') == 'Monatlicher Fahrtenbericht Juni 2026' for row in rows)
    assert special_flags['driversnote'] is True
    await db.close()


def test_monolith_kz66_bank_supplement_is_narrow(monkeypatch):
    monkeypatch.setattr('app.repositories.tax_package_bundle_repo.rule_strings',
                        lambda key: ['haufe', 'lexware', 'telefonica'] if key == 'de_vat_bank_markers' else [])
    rows = [
        {'direction': 'outflow', 'counterparty': 'Haufe Service Center GmbH via Mollie', 'purpose': 'Lexware Office', 'amount': 119.00, 'status': 'matched'},
        {'direction': 'outflow', 'counterparty': 'Telefonica Germany GmbH + Co. OHG', 'purpose': 'Tarifrechnung', 'amount': 238.00},
        {'direction': 'outflow', 'counterparty': 'Lexware Office', 'purpose': 'Abo', 'amount': 119.00, 'expense_id': 'exp-lexware'},
        {'direction': 'outflow', 'counterparty': 'ABRECHNUNG KARTE', 'purpose': 'ANTHROPIC//SAN FRANCISCO/US', 'amount': 100.00},
        {'direction': 'outflow', 'counterparty': 'MUSTERKRANKENKASSE', 'purpose': 'Beitrag', 'amount': 500.00},
    ]

    assert _monolith_kz66_bank_supplement(rows) == 38.00


def test_monolith_summary_private_outflow_reuses_private_classifier():
    rows = [
        {'direction': 'outflow', 'counterparty': 'Booking.com', 'purpose': 'Privatreise', 'amount': 200.0},
        {'direction': 'outflow', 'counterparty': 'Shell Tankstelle', 'purpose': 'Karte', 'amount': 50.0},
        {'direction': 'outflow', 'counterparty': 'MUSTERKRANKENKASSE', 'purpose': 'Beitrag', 'amount': 100.0},
        {'direction': 'outflow', 'counterparty': 'OpenAI', 'purpose': 'API', 'amount': 30.0},
        {'direction': 'inflow', 'counterparty': 'Booking.com', 'purpose': 'Erstattung', 'amount': 10.0},
    ]

    assert _monolith_summary_private_outflow(rows) == 350.0


@pytest.mark.asyncio
async def test_monolith_income_values_do_not_drop_non_woo_unknown_payment_status():
    db = await _setup_db()
    await db.executemany(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, customer_id, invoice_number,
           netto, brutto, ust_amount, ust_rate, source, external_id, payment_status)
        VALUES (?, ?, 'income', 0, 'tr-de-19', 'cust-de', ?, ?, ?, ?, 0.19, ?, ?, ?)
        """,
        [
            ('manual-open', '2026-01-05', 'M-1', 100.0, 119.0, 19.0, 'manual', 'm-1', 'open'),
            ('stripe-unknown', '2026-01-06', 'S-1', 200.0, 238.0, 38.0, 'stripe', 's-1', 'unknown'),
        ],
    )
    await db.commit()

    values = await _fetch_monolith_income_values(db, ('2026-01-01', '2026-02-01'))

    assert values == {'count': 1, 'brutto': 238.0, 'netto': 200.0, 'ust': 38.0}
    await db.close()


@pytest.mark.asyncio
async def test_monolith_income_values_reuse_shared_realization_filter_exclusions():
    db = await _setup_db()
    await db.execute(
        """
        CREATE TABLE customer_order_snapshot (
            id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'woocommerce',
            external_order_id TEXT,
            status TEXT,
            paid INTEGER NOT NULL DEFAULT 0,
            products_json TEXT NOT NULL DEFAULT '[]',
            total_brutto REAL NOT NULL DEFAULT 0,
            currency TEXT NOT NULL DEFAULT 'EUR'
        )
        """
    )
    await db.execute(
        """
        CREATE TABLE belegtransaktion_position (
            id TEXT PRIMARY KEY,
            belegtransaktion_id TEXT NOT NULL,
            product_id TEXT,
            description TEXT
        )
        """
    )
    await db.executemany(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, customer_id, invoice_number,
           netto, brutto, ust_amount, ust_rate, source, external_id)
        VALUES (?, ?, 'income', 0, 'tr-de-19', 'cust-de', ?, ?, ?, ?, 0.19, ?, ?)
        """,
        [
            ('vision-ek', '2026-01-05', 'V-1', 100.0, 119.0, 19.0, 'vision', 'Drive/Eingangsrechnungen/EK.pdf'),
            ('woo-member', '2026-01-06', 'W-1', 50.0, 59.5, 9.5, 'woocommerce', '1001'),
            ('stripe-sale', '2026-01-07', 'S-1', 200.0, 238.0, 38.0, 'stripe', 'pi_1'),
        ],
    )
    await db.execute(
        """
        INSERT INTO customer_order_snapshot
          (id, customer_id, source, external_order_id, status, paid, total_brutto)
        VALUES ('order-1001', 'cust-de', 'woocommerce', '1001', 'completed', 1, 59.5)
        """
    )
    await db.execute(
        """
        INSERT INTO belegtransaktion_position
          (id, belegtransaktion_id, product_id, description)
        VALUES ('pos-member', 'woo-member', 'prod-member', 'Fördermitgliedschaft')
        """
    )
    await db.commit()

    values = await _fetch_monolith_income_values(db, ('2026-01-01', '2026-02-01'))

    assert values == {'count': 1, 'brutto': 238.0, 'netto': 200.0, 'ust': 38.0}
    await db.close()


def test_monolith_output_values_preserve_live_tax_and_profit_truth():
    live_summary = {
        'output': {
            'einnahmen_brutto': 999.0,
            'einnahmen_netto': 900.0,
            'ausgangs_ust': 100.0,
            'vorsteuer': 15.0,
            'vorsteuer_kz66': 10.0,
            'vorsteuer_kz62': 2.0,
            'ust_zahllast': 85.0,
            'ust_bereits_bezahlt': 1.0,
            'ust_noch_offen': 84.0,
            'betriebsausgaben': 40.0,
            'gewinn_euer': 860.0,
            'est_schaetzung': 378.4,
            'est_noch_offen': 378.4,
        },
        'tax_report': {
            'summen': {
                'vorsteuer_kz66': 10.0,
                'vorsteuer_kz67': 3.0,
                'igerwerb_vorsteuer_kz61': 2.0,
                'vorsteuer_total': 15.0,
                'zahllast': 85.0,
            },
        },
    }
    output = _monolith_output_values(
        live_summary,
        {'count': 1, 'brutto': 119.0, 'netto': 100.0, 'ust': 19.0},
    )

    assert output['einnahmen_brutto'] == 119.0
    assert output['einnahmen_netto'] == 100.0
    assert output['ausgangs_ust'] == 19.0
    assert output['vorsteuer'] == 15.0
    assert output['vorsteuer_kz66'] == 10.0
    assert output['vorsteuer_kz61'] == 2.0
    assert output['ust_zahllast'] == 85.0
    assert output['ust_noch_offen'] == 84.0
    assert output['gewinn_euer'] == 860.0
    assert output['est_schaetzung'] == 378.4


def test_apply_ust_fa_to_euer_mindert_gewinn_und_zieht_est_nach():
    # output['gewinn_euer']/['betriebsausgaben'] kommen beleg-basiert (steuerpaket_native.rechner,
    # ausschließlich belegtransaktion) und enthalten keine USt-Vorauszahlungen. Diese werden
    # aus den Bankbewegungen ergänzt. Synthetisches Delta =
    # 1200.00 (USt-VZ) - 125.00 (Erstattung) = 1075.00.
    output = {
        'betriebsausgaben': 100.0, 'gewinn_euer': 900.0, 'est_satz': 0.44,
        'est_bereits_bezahlt': 50.0,
    }
    bank_rows = [
        _bankzeile('Finanzamt Musterstadt', 'StNr 12/345/67890 QI 2026 Umsatzsteuer-Vorauszahlung', 1200.00),
        _bankzeile('ZAHLUNGSVERKEHR MUSTERSTÄDTER FINANZAEMTER',
                   'ERSTATT.012/345/67890 UMS.ST 3VJ.25', 125.00, direction='inflow'),
        _bankzeile('Software GmbH', 'Abo', 200.0),  # normale Betriebsausgabe, nicht USt-FA
    ]

    corrected = _apply_ust_fa_to_euer(output, bank_rows)

    assert corrected['betriebsausgaben'] == 1175.00  # 100.0 + 1075.00
    assert corrected['gewinn_euer'] == -175.00  # 900.0 - 1075.00
    assert corrected['est_schaetzung'] == 0.0  # max(0, negativer Gewinn * 0.44) geclamped
    assert corrected['est_noch_offen'] == -50.0  # 0.0 - 50.0
    # Original unverändert (surprise-freie Funktion, kein In-Place-Mutieren des Inputs).
    assert output['gewinn_euer'] == 900.0


def test_apply_ust_fa_to_euer_ohne_delta_gibt_dasselbe_objekt_zurueck():
    output = {'betriebsausgaben': 100.0, 'gewinn_euer': 900.0, 'est_satz': 0.44}
    bank_rows = [_bankzeile('Software GmbH', 'Abo', 200.0)]  # keine USt-FA-Zeile

    assert _apply_ust_fa_to_euer(output, bank_rows) is output


async def _setup_db() -> aiosqlite.Connection:
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await db.executescript(
        """
        CREATE TABLE company_profile (
          inhaber TEXT, company_name TEXT, ust_idnr TEXT, oss_kassenzeichen TEXT,
          steuerberater_at_email TEXT, steuerberater_at_cc TEXT, steuerberater_at_anrede TEXT
        );
        INSERT INTO company_profile VALUES (
          'Max Mustermann', 'Beispiel', 'DE111222333', '900000000001',
          'beratung@example.com', 'assistenz@example.com',
          'Sehr geehrte Frau Musterfrau,'
        );
        CREATE TABLE tax_rate (
          id TEXT PRIMARY KEY,
          valid_from TEXT NOT NULL,
          treatment TEXT,
          label TEXT,
          rate REAL,
          -- Bestimmungsland des OSS-Satzes, wie in Migration 012. Ohne diese Spalte
          -- kann die OSS-Aufschlüsselung je Land nicht gelesen werden.
          country TEXT,
          ustva_kz_base TEXT,
          ustva_kz_tax TEXT,
          ustva_kz_vorsteuer TEXT
        );
        CREATE TABLE category (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          cost_type TEXT NOT NULL
        );
        CREATE TABLE account (
          id TEXT PRIMARY KEY,
          account_number TEXT NOT NULL,
          name TEXT NOT NULL,
          type TEXT NOT NULL,
          skr_variant TEXT NOT NULL,
          is_active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE category_account_map (
          id TEXT PRIMARY KEY,
          category_id TEXT NOT NULL,
          account_id TEXT NOT NULL,
          ustva_kz TEXT,
          is_default INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE vendor (
          id TEXT PRIMARY KEY,
          name TEXT,
          land TEXT,
          biz_share REAL,
          category_id TEXT
        );
        CREATE TABLE customer (
          id TEXT PRIMARY KEY,
          name TEXT,
          land TEXT,
          ust_idnr TEXT
        );
        CREATE TABLE belegtransaktion (
          id TEXT PRIMARY KEY,
          date TEXT NOT NULL,
          type TEXT NOT NULL,
          is_cancelled INTEGER NOT NULL DEFAULT 0,
          tax_rate_id TEXT,
          vendor_id TEXT,
          customer_id TEXT,
          invoice_number TEXT,
          netto REAL,
          brutto REAL,
          ust_amount REAL,
          ust_rate REAL,
          beleg_path TEXT,
          beleg_classification TEXT,
          external_id TEXT,
          source TEXT,
          shipment_origin TEXT,
          shipment_origin_state TEXT,
          teil TEXT,
          billing_land TEXT,
          payment_status TEXT NOT NULL DEFAULT 'unknown',
          realisiert_am TEXT,
          bezahlt_am TEXT,
          description TEXT,
          notes TEXT,
          -- Migration 100: der Sync liest und schreibt die Bemessungsbasis in jedem
          -- Upsert. Ohne die Spalten bricht upsert_woocommerce_order_transactions hier
          -- mit "no such column" ab - dieses Schema ist handgeschrieben und zieht mit
          -- dem echten nicht automatisch mit.
          tax_basis_netto REAL,
          tax_basis_ust REAL,
          needs_review INTEGER DEFAULT 0
        );
        CREATE TABLE vat_entry (
          id TEXT PRIMARY KEY,
          belegtransaktion_id TEXT NOT NULL,
          role TEXT NOT NULL,
          jurisdiction TEXT NOT NULL,
          kennzahl TEXT,
          bemessung REAL NOT NULL DEFAULT 0,
          steuer REAL NOT NULL DEFAULT 0
        );
        CREATE TABLE service_credential (
          service TEXT PRIMARY KEY,
          encrypted_key TEXT NOT NULL,
          status TEXT,
          last_tested_at TEXT,
          last_message TEXT,
          updated_at TEXT
        );
        CREATE TABLE datev_account_period_balance (
          period_year INTEGER,
          period_month INTEGER
        );
        CREATE TABLE datev_document_export_row (
          id TEXT PRIMARY KEY,
          beleg_id TEXT NOT NULL DEFAULT '',
          invoice_date TEXT
        );
        CREATE TABLE tax_package_run (
          id TEXT PRIMARY KEY,
          package_key TEXT NOT NULL UNIQUE,
          package_type TEXT NOT NULL,
          country TEXT NOT NULL,
          period_year INTEGER NOT NULL,
          period_kind TEXT NOT NULL,
          period_index INTEGER NOT NULL,
          status TEXT NOT NULL,
          prepared_at TEXT,
          submitted_at TEXT,
          paid_at TEXT,
          package_ref TEXT,
          protocol_ref TEXT,
          note TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now')),
          updated_at TEXT
        );
        CREATE TABLE audit_log (
          id TEXT PRIMARY KEY,
          entity_type TEXT NOT NULL,
          entity_id TEXT NOT NULL,
          action TEXT NOT NULL,
          changed_at TEXT NOT NULL DEFAULT (datetime('now')),
          actor TEXT,
          before_json TEXT,
          after_json TEXT,
          reason TEXT,
          reversal_of TEXT
        );
        CREATE TABLE ustva_authority (
          id TEXT PRIMARY KEY DEFAULT (lower(hex(randomblob(16)))),
          period_label TEXT NOT NULL,
          period_year INTEGER NOT NULL,
          period_kind TEXT NOT NULL,
          period_month INTEGER,
          period_quarter INTEGER,
          period_start TEXT NOT NULL,
          period_end TEXT NOT NULL,
          source_kind TEXT NOT NULL DEFAULT 'ustva_filed',
          finality TEXT NOT NULL DEFAULT 'final',
          source_label TEXT NOT NULL,
          source_file TEXT NOT NULL,
          source_sha256 TEXT NOT NULL,
          filed_at TEXT,
          confidence TEXT NOT NULL DEFAULT 'medium',
          owner_verified INTEGER NOT NULL DEFAULT 0,
          kz81_base REAL,
          kz81_tax REAL,
          kz37_summe_ust REAL,
          kz66_vorsteuer REAL,
          kz61 REAL,
          kz67 REAL,
          kz83_zahllast REAL,
          kz43_base REAL,
          kz89_base REAL,
          kz89_tax REAL,
          kz84_base REAL,
          kz84_tax REAL,
          kz45_base REAL,
          kz60_base REAL,
          kz62_vorsteuer REAL,
          provenance_json TEXT NOT NULL DEFAULT '{}',
          imported_at TEXT NOT NULL DEFAULT (datetime('now')),
          UNIQUE(period_label, source_kind, source_file)
        );
        """
    )
    await db.executemany(
        """
        INSERT INTO tax_rate
          (id, valid_from, treatment, label, rate, ustva_kz_base, ustva_kz_tax, ustva_kz_vorsteuer)
        VALUES (?, '2021-01-01', ?, ?, ?, ?, ?, ?)
        """,
        [
            ('tr-de-19', 'inland_regelsatz', 'Inland 19%', 0.19, '81', None, None),
            ('tr-oss', 'oss', 'OSS', 0.20, '45', None, None),
        ],
    )
    await db.execute("INSERT INTO customer (id, name, land, ust_idnr) VALUES ('cust-de', '=DE Kunde', 'DE', NULL)")
    await db.execute("INSERT INTO customer (id, name, land, ust_idnr) VALUES ('cust-fr', 'Client FR', 'FR', NULL)")
    await db.execute("INSERT INTO category (id, name, cost_type) VALUES ('cat-hosting', 'Hosting', 'BETRIEBSAUSG')")
    await db.execute("INSERT INTO account (id, account_number, name, type, skr_variant, is_active) VALUES ('acc-6815', '6815', 'Hosting', 'aufwand', 'SKR04', 1)")
    await db.execute("INSERT INTO category_account_map (id, category_id, account_id, ustva_kz, is_default) VALUES ('cam-hosting', 'cat-hosting', 'acc-6815', '66', 1)")
    await db.execute("INSERT INTO vendor (id, name, land, biz_share, category_id) VALUES ('ven-acme', 'ACME GmbH', 'DE', 1.0, 'cat-hosting')")
    await db.executemany(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, vendor_id, customer_id, invoice_number,
           netto, brutto, ust_amount, ust_rate, beleg_path, external_id, source, shipment_origin, description)
        VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ('ar-1', '2026-01-12', 'income', 'tr-de-19', None, 'cust-de', 'AR-1', 100.0, 119.0, 19.0, 0.19, '/receipts/ar-1.pdf', 'woo-1', 'woocommerce', 'DE', 'Ausgangsrechnung Januar'),
            ('oss-1', '2026-02-12', 'income', 'tr-oss', None, 'cust-fr', 'OSS-1', 50.0, 60.0, 10.0, 0.20, '/receipts/oss-1.pdf', 'woo-2', 'woocommerce', 'DE', 'OSS Rechnung'),
            ('er-1', '2026-01-15', 'expense', None, 'ven-acme', None, 'ER-1', 20.0, 23.8, 3.8, 0.19, '/receipts/er-1.pdf', 'lex-1', 'datev_import', None, 'Hosting Januar'),
        ],
    )
    await db.commit()
    return db


@pytest.mark.asyncio
async def test_backfill_tax_package_receipts_imports_monolith_old_idempotently(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    data_dir = tmp_path / 'data'
    monkeypatch.setattr(backfill_tax_package_receipts.settings, 'fynestra_data_dir', data_dir)
    monkeypatch.setattr(backfill_tax_package_receipts.settings, 'app_env', 'dev')
    db_path = backfill_tax_package_receipts.settings.db_path
    db_path.parent.mkdir(parents=True)
    async with aiosqlite.connect(db_path) as db:
        await db.executescript(
            """
            CREATE TABLE service_credential (
              service TEXT PRIMARY KEY,
              encrypted_key TEXT NOT NULL,
              status TEXT,
              last_tested_at TEXT,
              last_message TEXT,
              updated_at TEXT
            );
            CREATE TABLE belegtransaktion (
              id TEXT PRIMARY KEY,
              date TEXT NOT NULL,
              is_cancelled INTEGER NOT NULL DEFAULT 0,
              beleg_path TEXT
            );
            """
        )
        await db.execute(
            "INSERT INTO belegtransaktion (id, date, is_cancelled, beleg_path) VALUES ('er-1', '2026-06-10', 0, '/old/EK-1.pdf')"
        )
        await db.commit()

    source = tmp_path / 'old' / '2026-06_Juni_Steuerpaket_DE'
    (source / 'Eingangsbelege').mkdir(parents=True)
    (source / 'Eingangsbelege' / 'EK-1.pdf').write_bytes(b'%PDF-1.4 ek-1')
    monkeypatch.setattr(backfill_tax_package_receipts, '_monolith_old_period_root', lambda year, period: source)

    first = await backfill_tax_package_receipts.run_backfill(year=2026, period='2026-06', source='monolith_old')
    second = await backfill_tax_package_receipts.run_backfill(year=2026, period='2026-06', source='monolith_old')

    assert first['copied_count'] == 1
    assert first['db_path_update_count'] == 1
    assert second['copied_count'] == 0
    assert second['existing_duplicate_count'] == 1
    async with aiosqlite.connect(db_path) as db:
        db.row_factory = aiosqlite.Row
        row = await (await db.execute("SELECT beleg_path FROM belegtransaktion WHERE id = 'er-1'")).fetchone()
    assert row['beleg_path'].endswith('/2026-06/Eingangsbelege/EK-1.pdf')
    assert (db_path.parent / row['beleg_path']).is_file()


@pytest.mark.asyncio
async def test_tax_package_bundle_requires_explicit_confirmation():
    db = await _setup_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'quartal',
                'period_index': 1,
                'confirmed': False,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert 'explizit bestaetigt' in response.json()['detail']
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_bundle_uses_filed_ustva_authority_for_uva_rows():
    db = await _setup_db()
    await db.execute(
        """
        INSERT INTO ustva_authority (
          period_label, period_year, period_kind, period_quarter, period_start, period_end,
          source_kind, finality, source_label, source_file, source_sha256, filed_at,
          confidence, owner_verified, kz81_base, kz81_tax, kz37_summe_ust,
          kz66_vorsteuer, kz61, kz67, kz83_zahllast, provenance_json
        )
        VALUES (
          '2026-Q1', 2026, 'quarter', 1, '2026-01-01', '2026-04-01',
          'ustva_filed', 'final', 'eingereichte UStVA', 'UStVA_2026-Q1.pdf',
          'sha256-q1', '2026-04-10', 'high', 1, 12000.0, 2280.00, 2850.00,
          800.00, 190.00, 380.00, 1480.00, '{"owner_verified": true}'
        )
        """
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'quartal',
                'period_index': 1,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    # FYNESTRA-Provenienz-Suffix: der Ordner traegt jetzt 'FYNESTRA_<JJJJMMTT>', damit der
    # App-Bau nicht den gleichnamigen Monolith-Ordner ueberschreibt. Echten Namen aus dem Header.
    folder = response.headers['X-Fynestra-Tax-Package-Folder']
    assert folder.startswith('2026-Q1_Steuerpaket_DE_FYNESTRA_')
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    ustva_csv = archive.read(f'{folder}/03_Steuerdaten/2026-Q1_03_UStVA-Zusammenfassung.csv').decode('utf-8')
    assert 'eingereicht/final' in ustva_csv
    assert 'UStVA_2026-Q1.pdf' in ustva_csv
    assert '12000.00' in ustva_csv
    assert '2280.00' in ustva_csv
    assert '800.00' in ustva_csv
    assert '1480.00' in ustva_csv
    assert 'Eingereichte UStVA aus ustva_authority' in ustva_csv
    # Monolith-aequivalente XLSX-Steuerzusammenfassung ist im Bundle (eigener Datendatei-Slice).
    assert f'{folder}/03_Steuerdaten/DE_00_STEUER_ZUSAMMENFASSUNG_2026-Q1.xlsx' in archive.namelist()
    assert f'{folder}/03_Steuerdaten/DE_00_BELEGE_MAPPING_2026-Q1.xlsx' in archive.namelist()
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_drive_upload_requires_explicit_confirmation(monkeypatch: pytest.MonkeyPatch):
    db = await _setup_db()

    async def override_v2_db():
        yield db

    async def fake_get_credentials(_db, service: str):
        assert service == 'google_drive'
        return {'client_id': 'client', 'client_secret': 'secret', 'refresh_token': 'refresh', 'oauth_scopes': [google_drive_oauth.SCOPE_FILE]}

    monkeypatch.setattr(tax_package_route, 'get_credentials', fake_get_credentials)
    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle/drive-upload', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'quartal',
                'period_index': 1,
                'confirmed': True,
                'drive_upload_confirmed': False,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert 'Drive-Upload muss explizit bestaetigt' in response.json()['detail']
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_drive_upload_requires_configured_google_drive(monkeypatch: pytest.MonkeyPatch):
    db = await _setup_db()

    async def override_v2_db():
        yield db

    async def fake_get_credentials(_db, service: str):
        assert service == 'google_drive'
        return None

    monkeypatch.setattr(tax_package_route, 'get_credentials', fake_get_credentials)
    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle/drive-upload', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'quartal',
                'period_index': 1,
                'confirmed': True,
                'drive_upload_confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert 'Google Drive ist nicht konfiguriert' in response.json()['detail']
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_drive_upload_requires_drive_file_scope(monkeypatch: pytest.MonkeyPatch):
    db = await _setup_db()

    async def override_v2_db():
        yield db

    async def fake_get_credentials(_db, service: str):
        assert service == 'google_drive'
        return {
            'client_id': 'client',
            'client_secret': 'secret',
            'refresh_token': 'refresh',
            'oauth_scopes': [google_drive_oauth.SCOPE_READONLY],
        }

    monkeypatch.setattr(tax_package_route, 'get_credentials', fake_get_credentials)
    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle/drive-upload', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'quartal',
                'period_index': 1,
                'confirmed': True,
                'drive_upload_confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert 'Schreibscope drive.file fehlt' in response.json()['detail']
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_drive_upload_builds_existing_bundle_and_persists_ref_after_success(monkeypatch: pytest.MonkeyPatch):
    db = await _setup_db()
    captured: dict[str, object] = {}

    async def override_v2_db():
        yield db

    async def fake_get_credentials(_db, service: str):
        assert service == 'google_drive'
        return {'client_id': 'client', 'client_secret': 'secret', 'refresh_token': 'refresh', 'oauth_scopes': [google_drive_oauth.SCOPE_FILE]}

    async def fake_upload_zip_bundle(credentials: dict, *, folder_name: str, filename: str, zip_bytes: bytes, parent_folder_ref: str | None = None):
        captured['credentials'] = credentials
        captured['folder_name'] = folder_name
        captured['filename'] = filename
        captured['parent_folder_ref'] = parent_folder_ref
        archive = zipfile.ZipFile(io.BytesIO(zip_bytes))
        assert f'{folder_name}/00_Manifest/' in set(archive.namelist())
        with tempfile.TemporaryDirectory() as temp_dir:
            archive.extractall(temp_dir)
            assert (Path(temp_dir) / folder_name / '00_Manifest').is_dir()
        return GoogleDriveUploadResult(
            folder_id='drive-folder-1',
            folder_name=folder_name,
            folder_url='https://drive.google.com/drive/folders/drive-folder-1',
            file_id='drive-file-1',
            file_name=filename,
            file_url='https://drive.google.com/file/d/drive-file-1/view',
            created=False,
        )

    monkeypatch.setattr(tax_package_route, 'get_credentials', fake_get_credentials)
    monkeypatch.setattr(tax_package_route, 'upload_zip_bundle', fake_upload_zip_bundle)
    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle/drive-upload', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'quartal',
                'period_index': 1,
                'confirmed': True,
                'drive_upload_confirmed': True,
                'drive_parent_ref': 'https://drive.google.com/drive/folders/root-folder',
                'persist_package_ref': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload['mode'] == 'drive-write-confirmed'
    assert payload['file_url'] == 'https://drive.google.com/file/d/drive-file-1/view'
    assert payload['created'] is False
    assert payload['package_ref_saved'] is True
    assert captured['folder_name'].startswith('2026-Q1_Steuerpaket_DE_FYNESTRA_')  # Provenienz-Suffix
    assert captured['filename'].startswith('2026-Q1_Steuerpaket_DE_FYNESTRA_')
    assert captured['filename'].endswith('.zip')
    assert captured['parent_folder_ref'] == 'https://drive.google.com/drive/folders/root-folder'

    run = await (await db.execute(
        "SELECT package_ref, status FROM tax_package_run WHERE package_key = 'de_paket:2026:Q1'"
    )).fetchone()
    # package_ref = folder_url (kanonische Paket-Referenz; "Drive oeffnen" oeffnet den Ordner),
    # nicht die einzelne ZIP-Datei - konsistent mit tax_package.py (drive-upload-Route).
    assert run['package_ref'] == 'https://drive.google.com/drive/folders/drive-folder-1'
    assert run['status'] == 'prepared'
    audit = await (await db.execute(
        "SELECT COUNT(*) AS n FROM audit_log WHERE entity_type = 'tax_package_run'"
    )).fetchone()
    assert audit['n'] == 1
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_drive_upload_default_root_sets_manifest_target(monkeypatch: pytest.MonkeyPatch):
    db = await _setup_db()
    captured: dict[str, object] = {}

    async def override_v2_db():
        yield db

    async def fake_get_credentials(_db, service: str):
        assert service == 'google_drive'
        return {'client_id': 'client', 'client_secret': 'secret', 'refresh_token': 'refresh', 'oauth_scopes': [google_drive_oauth.SCOPE_FILE]}

    async def fake_upload_zip_bundle(credentials: dict, *, folder_name: str, filename: str, zip_bytes: bytes, parent_folder_ref: str | None = None):
        captured['parent_folder_ref'] = parent_folder_ref
        archive = zipfile.ZipFile(io.BytesIO(zip_bytes))
        manifest = archive.read(f'{folder_name}/00_Manifest/2026-Q1_00_Steuerberater-Uebergabe_Manifest.csv').decode('utf-8')
        plan = archive.read(f'{folder_name}/00_Manifest/2026-Q1_00_Steuerpaket-Bundle-Plan.csv').decode('utf-8')
        assert 'Google Drive: Meine Ablage/2026-Q1_Steuerpaket_DE' in manifest
        assert 'Google Drive: Meine Ablage/2026-Q1_Steuerpaket_DE' in plan
        assert 'ZIP lokal herunterladen und in Drive ablegen' not in plan
        return GoogleDriveUploadResult(
            folder_id='drive-folder-root',
            folder_name=folder_name,
            folder_url='https://drive.google.com/drive/folders/drive-folder-root',
            file_id='drive-file-root',
            file_name=filename,
            file_url='https://drive.google.com/file/d/drive-file-root/view',
            created=True,
        )

    monkeypatch.setattr(tax_package_route, 'get_credentials', fake_get_credentials)
    monkeypatch.setattr(tax_package_route, 'upload_zip_bundle', fake_upload_zip_bundle)
    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle/drive-upload', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'quartal',
                'period_index': 1,
                'confirmed': True,
                'drive_upload_confirmed': True,
                'persist_package_ref': False,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert captured['parent_folder_ref'] is None
    assert response.json()['folder_url'] == 'https://drive.google.com/drive/folders/drive-folder-root'
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_drive_upload_failure_does_not_persist_package_ref(monkeypatch: pytest.MonkeyPatch):
    db = await _setup_db()

    async def override_v2_db():
        yield db

    async def fake_get_credentials(_db, service: str):
        assert service == 'google_drive'
        return {'client_id': 'client', 'client_secret': 'secret', 'refresh_token': 'refresh', 'oauth_scopes': [google_drive_oauth.SCOPE_FILE]}

    async def fake_upload_zip_bundle(*_args, **_kwargs):
        raise GoogleDriveUploadError('Google Drive verweigert den Schreibzugriff.')

    monkeypatch.setattr(tax_package_route, 'get_credentials', fake_get_credentials)
    monkeypatch.setattr(tax_package_route, 'upload_zip_bundle', fake_upload_zip_bundle)
    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle/drive-upload', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'quartal',
                'period_index': 1,
                'confirmed': True,
                'drive_upload_confirmed': True,
                'persist_package_ref': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert 'verweigert den Schreibzugriff' in response.json()['detail']
    run_count = await (await db.execute('SELECT COUNT(*) AS n FROM tax_package_run')).fetchone()
    audit_count = await (await db.execute('SELECT COUNT(*) AS n FROM audit_log')).fetchone()
    assert run_count['n'] == 0
    assert audit_count['n'] == 0
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_drive_sync_export_blocks_demo_env(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    db = await _setup_db()
    monkeypatch.setattr(tax_package_route.settings, 'app_env', 'demo')
    monkeypatch.setattr(tax_package_route, 'fynestra_final_drive_base', lambda period_year, country='DE': tmp_path)

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle/drive-sync-export', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'monat',
                'period_index': 1,
                'confirmed': True,
                'drive_upload_confirmed': True,
                'persist_package_ref': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert 'nur im Live-Modus aktiv' in response.json()['detail']
    assert not any(tmp_path.iterdir())
    run = await (await db.execute('SELECT COUNT(*) AS n FROM tax_package_run')).fetchone()
    assert run['n'] == 0
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_drive_sync_export_writes_unpacked_month_and_persists_ref(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    monkeypatch.setattr(tax_package_route.settings, 'app_env', 'live')
    db = await _setup_db()
    await db.execute("UPDATE belegtransaktion SET beleg_classification = 'rechnungsausgang' WHERE id = 'ar-1'")
    await db.execute("UPDATE belegtransaktion SET beleg_classification = 'rechnungseingang' WHERE id = 'er-1'")
    await db.commit()
    target = tmp_path / '2026-01_Januar_Steuerpaket_DE_FYNESTRA'
    target.mkdir()
    (target / 'alt.txt').write_text('alt', encoding='utf-8')
    monkeypatch.setattr(tax_package_route, 'fynestra_final_drive_base', lambda period_year, country='DE': tmp_path)

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle/drive-sync-export', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'monat',
                'period_index': 1,
                'confirmed': True,
                'drive_upload_confirmed': True,
                'persist_package_ref': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload['mode'] == 'local-drive-sync-export'
    assert payload['folder_name'] == '2026-01_Januar_Steuerpaket_DE_FYNESTRA'
    assert payload['folder_url'] == (
        '/api/tax-package/bundle/open-drive-sync-folder'
        '?package_type=de_paket&period_year=2026&period_kind=monat&period_index=1'
    )
    assert payload['archived_path'] is not None
    assert payload['written_file_count'] > 0
    assert payload['receipt_coverage_status'] == 'unvollstaendig'
    assert payload['missing_receipt_count'] == 2
    assert payload['coverage_manifest_path'].endswith('Sonstige/2026-01_FYNESTRA_Belegablage_Manifest.csv')
    assert (tmp_path / '2026-01_Januar_Steuerpaket_DE_FYNESTRA' / '00_EMAIL_AN_STEUERBERATERIN.txt').is_file()
    assert (tmp_path / '2026-01_Januar_Steuerpaket_DE_FYNESTRA' / 'Sonstige' / '2026-01_FYNESTRA_Belegablage_Manifest.csv').is_file()
    assert not (tmp_path / '2026-01_Januar_Steuerpaket_DE_FYNESTRA' / '2026-01_Januar_Steuerpaket_DE_FYNESTRA').exists()
    assert (Path(payload['archived_path']) / 'alt.txt').read_text(encoding='utf-8') == 'alt'

    run = await (await db.execute(
        "SELECT package_ref, status, note FROM tax_package_run WHERE package_key = 'de_paket:2026:M1'"
    )).fetchone()
    assert run['package_ref'] == payload['folder_url']
    assert run['status'] == 'prepared'
    assert run['note'] == 'FYNESTRA Drive-Sync-Export erstellt: 2026-01_Januar_Steuerpaket_DE_FYNESTRA'
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_drive_sync_export_writes_quarter_as_three_month_folders(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    monkeypatch.setattr(tax_package_route.settings, 'app_env', 'live')
    db = await _setup_db()
    old_may = tmp_path / '2026-05_Mai_Steuerpaket_DE_FYNESTRA'
    old_may.mkdir()
    (old_may / 'alt.txt').write_text('alt-mai', encoding='utf-8')
    monkeypatch.setattr(tax_package_route, 'fynestra_final_drive_base', lambda period_year, country='DE': tmp_path)

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle/drive-sync-export', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'quartal',
                'period_index': 2,
                'confirmed': True,
                'drive_upload_confirmed': True,
                'persist_package_ref': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    payload = response.json()
    assert payload['folder_name'] == '2026-Q2_Steuerpaket_DE_FYNESTRA'
    assert payload['folder_url'] == (
        '/api/tax-package/bundle/open-drive-sync-folder'
        '?package_type=de_paket&period_year=2026&period_kind=quartal&period_index=2'
    )
    assert [folder['folder_name'] for folder in payload['exported_folders']] == [
        '2026-04_April_Steuerpaket_DE_FYNESTRA',
        '2026-05_Mai_Steuerpaket_DE_FYNESTRA',
        '2026-06_Juni_Steuerpaket_DE_FYNESTRA',
    ]
    assert payload['receipt_coverage_status'] == 'vollstaendig'
    assert payload['missing_receipt_count'] == 0
    assert payload['coverage_manifest_path'] is None
    assert all(folder['coverage_manifest_path'] for folder in payload['exported_folders'])
    for folder_name in [
        '2026-04_April_Steuerpaket_DE_FYNESTRA',
        '2026-05_Mai_Steuerpaket_DE_FYNESTRA',
        '2026-06_Juni_Steuerpaket_DE_FYNESTRA',
    ]:
        assert (tmp_path / folder_name / '00_EMAIL_AN_STEUERBERATERIN.txt').is_file()
        assert not (tmp_path / folder_name / folder_name).exists()
    assert payload['archived_path'] is not None
    assert (Path(payload['archived_path']) / 'alt.txt').read_text(encoding='utf-8') == 'alt-mai'

    run = await (await db.execute(
        "SELECT package_ref, status FROM tax_package_run WHERE package_key = 'de_paket:2026:Q2'"
    )).fetchone()
    assert run['package_ref'] == payload['folder_url']
    assert run['status'] == 'prepared'
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_drive_sync_export_rejects_unsupported_package_type(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # Nur DE (Monat/Quartal) und AT (Quartal) sind Drive-Sync-Export-fähig; OSS bleibt
    # abgelehnt, wie zuvor at_uva es war (seit dieser Änderung ist at_uva+quartal erlaubt,
    # s. test_tax_package_drive_sync_export_writes_at_monolith_quarter_and_persists_ref).
    monkeypatch.setattr(tax_package_route.settings, 'app_env', 'live')
    db = await _setup_db()
    monkeypatch.setattr(tax_package_route, 'fynestra_final_drive_base', lambda period_year, country='DE': tmp_path)

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle/drive-sync-export', json={
                'package_type': 'oss',
                'period_year': 2026,
                'period_kind': 'quartal',
                'period_index': 1,
                'confirmed': True,
                'drive_upload_confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 422
    assert 'nur für DE-Monats-, DE-Quartals- und AT-Quartalspakete' in response.json()['detail']
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_drive_sync_export_writes_at_monolith_quarter_and_persists_ref(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    # Route+Builder-Zusammenspiel-Invariante: das Gate der Route UND der Monolith-Branch in
    # build_tax_package_bundle müssen synchron denselben Fall (at_uva+quartal) abdecken -
    # dieser Test durchläuft beide Schichten zusammen (Route -> Monolith-Dateiset im Ergebnis).
    monkeypatch.setattr(tax_package_route.settings, 'app_env', 'live')
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-at', 'AT Kunde', 'AT')")
    await db.execute(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, vendor_id, customer_id, invoice_number,
           netto, brutto, ust_amount, ust_rate, beleg_path, external_id, source, shipment_origin,
           beleg_classification, description)
        VALUES ('at-1', '2026-05-05', 'income', 0, NULL, NULL, 'cust-at', '910000003',
                120.00, 144.00, 24.00, 0.20, NULL, 'woo-at-1', 'woocommerce', 'AT',
                'rechnungsausgang', 'AT Rechnung')
        """
    )
    await db.execute(
        "INSERT INTO vat_entry (id, belegtransaktion_id, role, jurisdiction, kennzahl, bemessung, steuer)"
        " VALUES ('ve-1', 'at-1', 'output', 'AT', '022', 120.00, 24.00)"
    )
    await db.commit()
    monkeypatch.setattr(tax_package_route, 'fynestra_final_drive_base', lambda period_year, country='DE': tmp_path / country)

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            first = await client.post('/api/tax-package/bundle/drive-sync-export', json={
                'package_type': 'at_uva',
                'period_year': 2026,
                'period_kind': 'quartal',
                'period_index': 2,
                'confirmed': True,
                'drive_upload_confirmed': True,
                'persist_package_ref': True,
            })
            assert first.status_code == 200
            payload = first.json()
            assert payload['mode'] == 'local-drive-sync-export'
            assert payload['folder_name'] == '2026-Q2_Steuerpaket_AT_FYNESTRA'
            assert payload['archived_path'] is None
            assert payload['written_file_count'] > 0
            folder = tmp_path / 'AT' / '2026-Q2_Steuerpaket_AT_FYNESTRA'
            assert (folder / 'AT_00_STEUER_ZUSAMMENFASSUNG_2026-Q2.xlsx').is_file()
            assert (folder / 'AT_01_RECHNUNGSLISTE_2026-Q2.xlsx').is_file()
            assert not (tmp_path / 'DE').exists()

            # Doppelter Export archiviert den bestehenden Ordner nach _Archiv statt zu
            # duplizieren (bestehende Mechanik, s. export_tax_package_zip_to_drive_sync).
            second = await client.post('/api/tax-package/bundle/drive-sync-export', json={
                'package_type': 'at_uva',
                'period_year': 2026,
                'period_kind': 'quartal',
                'period_index': 2,
                'confirmed': True,
                'drive_upload_confirmed': True,
                'persist_package_ref': True,
            })
            assert second.status_code == 200
            second_payload = second.json()
            assert second_payload['archived_path'] is not None
            assert Path(second_payload['archived_path']).parent == tmp_path / 'AT' / '_Archiv'
            assert (folder / 'AT_00_STEUER_ZUSAMMENFASSUNG_2026-Q2.xlsx').is_file()
    finally:
        app.dependency_overrides.clear()

    run = await (await db.execute(
        "SELECT package_ref, status FROM tax_package_run WHERE package_key = 'at_uva:2026:Q2'"
    )).fetchone()
    assert run['status'] == 'prepared'
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_open_drive_sync_folder_opens_derived_month_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    target = tmp_path / '2026-01_Januar_Steuerpaket_DE_FYNESTRA'
    target.mkdir()
    opened: list[str] = []

    class FakePopen:
        def __init__(self, args):
            opened.extend(args)

    monkeypatch.setattr(tax_package_route, 'fynestra_final_drive_base', lambda period_year, country='DE': tmp_path)
    monkeypatch.setattr(tax_package_route.subprocess, 'Popen', FakePopen)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url='http://test') as client:
        response = await client.get(
            '/api/tax-package/bundle/open-drive-sync-folder'
            '?package_type=de_paket&period_year=2026&period_kind=monat&period_index=1'
        )

    assert response.status_code == 200
    assert opened == ['open', str(target)]
    assert str(target) in response.text


@pytest.mark.asyncio
async def test_tax_package_open_drive_sync_folder_opens_base_for_existing_quarter_months(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    for folder_name in [
        '2026-04_April_Steuerpaket_DE_FYNESTRA',
        '2026-05_Mai_Steuerpaket_DE_FYNESTRA',
        '2026-06_Juni_Steuerpaket_DE_FYNESTRA',
    ]:
        (tmp_path / folder_name).mkdir()
    opened: list[str] = []

    class FakePopen:
        def __init__(self, args):
            opened.extend(args)

    monkeypatch.setattr(tax_package_route, 'fynestra_final_drive_base', lambda period_year, country='DE': tmp_path)
    monkeypatch.setattr(tax_package_route.subprocess, 'Popen', FakePopen)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url='http://test') as client:
        response = await client.get(
            '/api/tax-package/bundle/open-drive-sync-folder'
            '?package_type=de_paket&period_year=2026&period_kind=quartal&period_index=2'
        )

    assert response.status_code == 200
    assert opened == ['open', str(tmp_path)]
    assert str(tmp_path) in response.text


@pytest.mark.asyncio
async def test_google_drive_oauth_refresh_network_error_returns_scopes(monkeypatch: pytest.MonkeyPatch):
    class FailingAsyncClient:
        def __init__(self, *_args, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, *_args, **_kwargs):
            raise httpx.ConnectError('offline')

    monkeypatch.setattr(google_drive_oauth.httpx, 'AsyncClient', FailingAsyncClient)

    access, message, scopes = await google_drive_oauth.refresh_access_token_details('client', 'secret', 'refresh')

    assert access is None
    assert 'Google nicht erreichbar' in message
    assert scopes == set()


@pytest.mark.asyncio
async def test_google_drive_upload_rejects_readonly_scope_before_upload(monkeypatch: pytest.MonkeyPatch):
    async def fake_refresh_access_token_details(_client_id: str, _client_secret: str, _refresh_token: str):
        return 'access-token', 'ok', {'https://www.googleapis.com/auth/drive.readonly'}

    monkeypatch.setattr(google_drive_oauth, 'refresh_access_token_details', fake_refresh_access_token_details)
    with pytest.raises(GoogleDriveUploadError, match='keinen Schreibscope'):
        await upload_zip_bundle(
            {'client_id': 'client', 'client_secret': 'secret', 'refresh_token': 'refresh'},
            folder_name='2026-Q1_Steuerpaket_DE',
            filename='2026-Q1_Steuerpaket_DE.zip',
            zip_bytes=b'zip',
        )


@pytest.mark.asyncio
async def test_google_drive_upload_rejects_non_folder_parent_reference(monkeypatch: pytest.MonkeyPatch):
    async def fake_refresh_access_token_details(_client_id: str, _client_secret: str, _refresh_token: str):
        return 'access-token', 'ok', {'https://www.googleapis.com/auth/drive.file'}

    monkeypatch.setattr(google_drive_oauth, 'refresh_access_token_details', fake_refresh_access_token_details)
    with pytest.raises(GoogleDriveUploadError, match='Ordner-ID'):
        await upload_zip_bundle(
            {'client_id': 'client', 'client_secret': 'secret', 'refresh_token': 'refresh'},
            folder_name='2026-Q1_Steuerpaket_DE',
            filename='2026-Q1_Steuerpaket_DE.zip',
            zip_bytes=b'zip',
            parent_folder_ref='https://drive.google.com/file/d/not-a-folder/view',
        )


@pytest.mark.asyncio
async def test_tax_package_bundle_exports_zip_with_manifest_and_existing_report_data():
    db = await _setup_db()
    await db.execute("UPDATE belegtransaktion SET beleg_classification = 'rechnungsausgang' WHERE id = 'ar-1'")
    await db.execute("UPDATE belegtransaktion SET beleg_classification = 'rechnungseingang' WHERE id = 'er-1'")
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'quartal',
                'period_index': 1,
                'confirmed': True,
                'drive_folder_ref': 'drive://Steuerberater/2026-Q1',
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.headers['content-type'] == 'application/zip'
    assert response.headers['x-fynestra-tax-package-mode'] == 'zip-only-no-drive-write'
    assert response.headers['x-fynestra-receipt-coverage-status'] == 'unvollstaendig'
    assert response.headers['x-fynestra-missing-receipts'] == '2'
    assert response.headers['x-fynestra-coverage-manifest'] == '06_Datev-Upload/2026-Q1_06_Belegablage_Manifest.csv'
    # FYNESTRA-Provenienz-Suffix: Ordner/ZIP-Root tragen 'FYNESTRA_<JJJJMMTT>'. Echten Namen
    # aus dem Header lesen statt hart kodieren (kein Ueberschreiben des Monolith-Pakets).
    folder = response.headers['x-fynestra-tax-package-folder']
    assert folder.startswith('2026-Q1_Steuerpaket_DE_FYNESTRA_')

    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = set(archive.namelist())
    assert f'{folder}/00_Manifest/' in names
    assert f'{folder}/00_Manifest' not in names
    assert f'{folder}/00_Manifest/2026-Q1_00_Steuerberater-Uebergabe_Manifest.csv' in names
    assert f'{folder}/00_Manifest/2026-Q1_00_Steuerpaket-Bundle-Plan.csv' in names
    assert f'{folder}/00_Manifest/00_EMAIL_AN_STEUERBERATERIN.txt' in names
    assert f'{folder}/01_Ausgangsrechnungen/2026-Q1_01_Ausgangsrechnungen_Belegliste.csv' in names
    assert f'{folder}/02_Eingangsrechnungen/2026-Q1_02_Eingangsrechnungen_Vorsteuer.csv' in names
    assert f'{folder}/03_Steuerdaten/2026-Q1_03_UStVA-Zusammenfassung.csv' in names
    assert f'{folder}/04_OSS_AT/OSS-Arbeitsliste_2026-Q1.csv' in names

    manifest = archive.read(f'{folder}/00_Manifest/2026-Q1_00_Steuerberater-Uebergabe_Manifest.csv').decode('utf-8')
    assert manifest.startswith('\ufeff')
    assert 'drive://Steuerberater/2026-Q1' in manifest
    assert 'zip-only' not in manifest
    assert 'Ausgangsrechnung' in archive.read(f'{folder}/01_Ausgangsrechnungen/2026-Q1_01_Ausgangsrechnungen_Belegliste.csv').decode('utf-8')
    assert "'=DE" in archive.read(f'{folder}/01_Ausgangsrechnungen/2026-Q1_01_Ausgangsrechnungen_Belegliste.csv').decode('utf-8')
    vorsteuer_csv = archive.read(f'{folder}/02_Eingangsrechnungen/2026-Q1_02_Eingangsrechnungen_Vorsteuer.csv').decode('utf-8')
    assert 'Eingangsrechnung' in vorsteuer_csv
    assert '6815' in vorsteuer_csv
    assert 'Steuer-KZ' not in archive.read(f'{folder}/00_Manifest/00_EMAIL_AN_STEUERBERATERIN.txt').decode('utf-8')

    with tempfile.TemporaryDirectory() as temp_dir:
        archive.extractall(temp_dir)
        extracted_root = Path(temp_dir) / folder
        assert (extracted_root / '00_Manifest').is_dir()
        assert (extracted_root / '00_Manifest' / '2026-Q1_00_Steuerberater-Uebergabe_Manifest.csv').is_file()

    await db.close()


@pytest.mark.asyncio
async def test_fetch_bank_transactions_excludes_ignored_rows():
    db = await _setup_db()
    await db.execute(
        """
        CREATE TABLE bank_transaction (
            id TEXT PRIMARY KEY,
            date TEXT NOT NULL,
            month INTEGER NOT NULL,
            year INTEGER NOT NULL,
            counterparty TEXT NOT NULL DEFAULT '',
            purpose TEXT NOT NULL DEFAULT '',
            amount REAL NOT NULL,
            vendor_id TEXT,
            expense_id TEXT,
            status TEXT,
            direction TEXT
        )
        """
    )
    await db.executemany(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, direction)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ('included-in', '2026-01-10', 1, 2026, 'Kunde', 'Zahlung', 119.0, 'matched', 'inflow'),
            ('ignored-in', '2026-01-11', 1, 2026, 'Doppelt', 'Importduplikat', 238.0, 'ignored', 'inflow'),
            ('included-out', '2026-01-12', 1, 2026, 'Lieferant', 'Hosting', 23.8, None, 'outflow'),
        ],
    )
    await db.commit()

    rows = await _fetch_bank_transactions(db, 2026, 1)

    assert [row['counterparty'] for row in rows] == ['Kunde', 'Lieferant']
    assert sum(row['amount'] for row in rows) == 142.8
    await db.close()


@pytest.mark.asyncio
async def test_fetch_bank_rows_for_period_summiert_quartal_ueber_drei_monate():
    db = await _setup_db()
    await db.execute(
        """
        CREATE TABLE bank_transaction (
            id TEXT PRIMARY KEY,
            date TEXT NOT NULL,
            month INTEGER NOT NULL,
            year INTEGER NOT NULL,
            counterparty TEXT NOT NULL DEFAULT '',
            purpose TEXT NOT NULL DEFAULT '',
            amount REAL NOT NULL,
            vendor_id TEXT,
            expense_id TEXT,
            status TEXT,
            direction TEXT
        )
        """
    )
    await db.executemany(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, direction)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ('m4', '2026-04-05', 4, 2026, 'Finanzamt', 'USt-VZ April', 100.0, None, 'outflow'),
            ('m5', '2026-05-05', 5, 2026, 'Finanzamt', 'USt-VZ Mai', 200.0, None, 'outflow'),
            ('m6', '2026-06-05', 6, 2026, 'Finanzamt', 'USt-VZ Juni', 300.0, None, 'outflow'),
            ('m7', '2026-07-05', 7, 2026, 'Finanzamt', 'USt-VZ Juli', 999.0, None, 'outflow'),
        ],
    )
    await db.commit()

    quartal_rows = await _fetch_bank_rows_for_period(db, 2026, 'quartal', 2)  # Q2 = Apr-Jun
    monat_rows = await _fetch_bank_rows_for_period(db, 2026, 'monat', 5)

    assert sum(row['amount'] for row in quartal_rows) == 600.0  # 100+200+300, Juli bleibt draußen
    assert len(quartal_rows) == 3
    assert sum(row['amount'] for row in monat_rows) == 200.0
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_monthly_de_bundle_uses_monolith_contract_shape():
    db = await _setup_db()
    await db.execute("UPDATE belegtransaktion SET beleg_classification = 'rechnungsausgang' WHERE id = 'ar-1'")
    await db.execute("UPDATE belegtransaktion SET beleg_classification = 'rechnungseingang' WHERE id = 'er-1'")
    await db.execute(
        """
        CREATE TABLE bank_transaction (
            id TEXT PRIMARY KEY,
            date TEXT NOT NULL,
            month INTEGER NOT NULL,
            year INTEGER NOT NULL,
            counterparty TEXT NOT NULL DEFAULT '',
            purpose TEXT NOT NULL DEFAULT '',
            amount REAL NOT NULL,
            vendor_id TEXT,
            expense_id TEXT,
            status TEXT NOT NULL DEFAULT 'unmatched',
            source_file TEXT NOT NULL DEFAULT '',
            import_key TEXT UNIQUE,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            direction TEXT
        )
        """
    )
    await db.executemany(
        """
        INSERT INTO bank_transaction
          (id, date, month, year, counterparty, purpose, amount, status, direction)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ('bt-in-1', '2026-01-20', 1, 2026, 'STRIPE TECHNOLOGY EUROPE, LIMITED', 'STRIPE PAYOUT', 119.0, 'matched', 'inflow'),
            ('bt-out-1', '2026-01-21', 1, 2026, 'ACME GmbH', 'Hosting Januar', 23.8, 'matched', 'outflow'),
        ],
    )
    await db.execute(
        """
        INSERT INTO ustva_authority (
          period_label, period_year, period_kind, period_month, period_start, period_end,
          source_kind, finality, source_label, source_file, source_sha256, filed_at,
          confidence, owner_verified, kz81_base, kz81_tax, kz37_summe_ust, kz66_vorsteuer, kz61, kz83_zahllast,
          provenance_json
        )
        VALUES (
          '2026-01', 2026, 'month', 1, '2026-01-01', '2026-02-01',
          'ustva_filed', 'final', 'eingereichte Monats-UStVA', 'UStVA_2026-01.pdf',
          'sha256-jan', '2026-02-10', 'high', 1, 250.00, 47.50, 50.00, 12.34, 2.22, 35.44, '{}'
        )
        """
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'monat',
                'period_index': 1,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    folder = response.headers['x-fynestra-tax-package-folder']
    assert folder.startswith('2026-01_Januar_Steuerpaket_DE_FYNESTRA_')
    assert response.headers['x-fynestra-receipt-coverage-status'] == 'unvollstaendig'
    assert response.headers['x-fynestra-missing-receipts'] == '2'
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = set(archive.namelist())

    assert f'{folder}/00_EMAIL_AN_STEUERBERATERIN.txt' in names
    assert f'{folder}/00_PAKET_BESCHREIBUNG.txt' in names
    assert f'{folder}/DE_00_STEUER_ZUSAMMENFASSUNG_2026-01.xlsx' in names
    assert f'{folder}/DE_00_BELEGE_MAPPING_Steuerberater-DE_2026-01.xlsx' in names
    assert f'{folder}/DE_00_BELEG_ARBEITSBASIS_2026-01.xlsx' in names
    assert f'{folder}/Sonstige/2026-01_FYNESTRA_Belegablage_Manifest.csv' in names
    for expected in ('Ausgangsbelege', 'Eingangsbelege', 'Kontoauszüge', 'OSS', 'Privat', 'Sonstige'):
        assert f'{folder}/{expected}/' in names
    assert not any('/00_Manifest/' in name for name in names)
    assert f'{folder}/Kontoauszüge/DE_Stripe_2026-01_Uebersicht.xlsx' in names
    import openpyxl
    summary = openpyxl.load_workbook(
        io.BytesIO(archive.read(f'{folder}/DE_00_STEUER_ZUSAMMENFASSUNG_2026-01.xlsx')),
        data_only=True,
    )['Uebersicht']
    values = {str(summary.cell(r, 1).value): summary.cell(r, 2).value for r in range(1, summary.max_row + 1)}
    assert values['Einnahmen (brutto)'] == 297.50
    assert values['Nettoumsatz'] == 250.00
    assert values['davon Ausgangs-USt'] == 50.0
    assert values['Vorsteuer (Kz66)'] == 12.34
    assert values['Innergem. Erwerb Vorsteuer (Kz61)'] == 2.22
    assert values['USt-Zahllast'] == 35.44
    assert 'ESt-Schätzung' in values

    with tempfile.TemporaryDirectory() as temp_dir:
        archive.extractall(temp_dir)
        root = Path(temp_dir) / folder
        comparison = compare_tax_package_contract(root, root, '2026-01')
        assert comparison.status == 'grün'

    await db.close()


@pytest.mark.asyncio
async def test_tax_package_quarterly_at_bundle_uses_monolith_contract_shape():
    # Fixture-Ledger mit 3 synthetischen Orders (Q2/2026) - Abnahmekriterium der AT-Steuerpaket-Paritaet:
    # Kz.022 Bemessung 1.520,00 / USt 304,00 / 3 Belege, Rechnungsliste 3 Zeilen.
    db = await _setup_db()
    await db.executemany(
        "INSERT INTO customer (id, name, land) VALUES (?, ?, 'AT')",
        [('cust-musterkundea', 'MusterkundeA'), ('cust-musterkundeb', 'MusterkundeB'), ('cust-musterkundec', 'MusterkundeC')],
    )
    await db.executemany(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, vendor_id, customer_id, invoice_number,
           netto, brutto, ust_amount, ust_rate, beleg_path, external_id, source, shipment_origin,
           beleg_classification, description)
        VALUES (?, ?, 'income', 0, NULL, NULL, ?, ?, ?, ?, ?, 0.20, NULL, ?, 'woocommerce', 'AT',
                'rechnungsausgang', ?)
        """,
        [
            ('at-musterkundea', '2026-05-05', 'cust-musterkundea', '910000003', 120.00, 144.00, 24.00, 'woo-at-1', 'AT Rechnung MusterkundeA'),
            ('at-musterkundeb', '2026-05-10', 'cust-musterkundeb', '910000004', 600.00, 720.00, 120.00, 'woo-at-2', 'AT Rechnung MusterkundeB'),
            ('at-musterkundec', '2026-06-15', 'cust-musterkundec', '910000024', 800.00, 960.00, 160.00, 'woo-at-3', 'AT Rechnung MusterkundeC'),
        ],
    )
    await db.executemany(
        """
        INSERT INTO vat_entry (id, belegtransaktion_id, role, jurisdiction, kennzahl, bemessung, steuer)
        VALUES (?, ?, 'output', 'AT', '022', ?, ?)
        """,
        [
            ('ve-musterkundea', 'at-musterkundea', 120.00, 24.00),
            ('ve-musterkundeb', 'at-musterkundeb', 600.00, 120.00),
            ('ve-musterkundec', 'at-musterkundec', 800.00, 160.00),
        ],
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'at_uva',
                'period_year': 2026,
                'period_kind': 'quartal',
                'period_index': 2,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    folder = response.headers['x-fynestra-tax-package-folder']
    assert folder.startswith('2026-Q2_Steuerpaket_AT')
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = set(archive.namelist())

    assert f'{folder}/00_EMAIL_AN_STEUERBERATERIN.txt' in names
    assert f'{folder}/00_PAKET_BESCHREIBUNG.txt' in names
    assert f'{folder}/AT_00_STEUER_ZUSAMMENFASSUNG_2026-Q2.xlsx' in names
    assert f'{folder}/AT_01_RECHNUNGSLISTE_2026-Q2.xlsx' in names
    for expected in ('Ausgangsbelege', 'Eingangsbelege', 'Sonstige'):
        assert f'{folder}/{expected}/' in names
    assert f'{folder}/Kontoauszüge/' not in names
    assert f'{folder}/OSS/' not in names

    email_text = archive.read(f'{folder}/00_EMAIL_AN_STEUERBERATERIN.txt').decode('utf-8-sig')
    assert 'An: beratung@example.com' in email_text
    assert 'CC: assistenz@example.com\r\n' in email_text
    assert 'musterkanzlei' not in email_text.lower() and 'musterkanzlei-zwei' not in email_text.lower()
    assert 'Sehr geehrte Frau Musterfrau,' in email_text
    assert 'Kz 022: 1.520,00 EUR, USt 304,00 EUR' in email_text
    # Ohne Nachweisordner (Test-Isolation) steht der Hinweis vor der Anrede.
    assert email_text.startswith('VOR DEM VERSAND ERGÄNZEN')

    import openpyxl
    summary = openpyxl.load_workbook(
        io.BytesIO(archive.read(f'{folder}/AT_00_STEUER_ZUSAMMENFASSUNG_2026-Q2.xlsx')),
        data_only=True,
    )['Übersicht']
    rows = {str(summary.cell(r, 1).value): [summary.cell(r, c).value for c in range(1, 6)] for r in range(1, summary.max_row + 1)}
    assert rows['Kz.022'][2:5] == [1520.00, 304.00, 3]
    # Kz.017/011 haben (noch) keinen Klassifikationspfad - "offen" statt einer 0,00-Scheinzahl.
    assert rows['Kz.017'][2:5] == ['offen (kein Klassifikationspfad)', 'offen (kein Klassifikationspfad)', '-']
    assert rows['Kz.011'][2:5] == ['offen (kein Klassifikationspfad)', 'offen (kein Klassifikationspfad)', '-']
    assert rows['Kz.060'][2] == 'offen'
    kz060_row = next(r for r in range(1, summary.max_row + 1) if summary.cell(r, 1).value == 'Kz.060')
    zahllast_row = summary.cell(kz060_row + 1, 2).value
    assert zahllast_row == 'USt-Zahllast'
    assert summary.cell(kz060_row + 1, 4).value == 'offen'

    invoices = openpyxl.load_workbook(
        io.BytesIO(archive.read(f'{folder}/AT_01_RECHNUNGSLISTE_2026-Q2.xlsx')),
        data_only=True,
    )['Rechnungsliste']
    invoice_numbers = [invoices.cell(r, 3).value for r in range(1, invoices.max_row + 1)]
    assert set(['910000003', '910000004', '910000024']) <= set(invoice_numbers)
    row_by_nr = {invoices.cell(r, 3).value: r for r in range(1, invoices.max_row + 1)}
    r = row_by_nr['910000024']
    assert invoices.cell(r, 4).value == 'MusterkundeC'
    assert invoices.cell(r, 6).value == 800.00
    assert invoices.cell(r, 7).value == 160.00
    all_text = '\n'.join(str(invoices.cell(r, 1).value) for r in range(1, invoices.max_row + 1))
    assert 'BERICHTIGUNGEN' in all_text
    berichtigt_zeile = next(
        invoices.cell(r, 1).value for r in range(1, invoices.max_row + 1)
        if invoices.cell(r, 1).value and 'Berichtigungen' in str(invoices.cell(r, 1).value)
    )
    assert berichtigt_zeile == 'Berichtigungen: keine im Zeitraum'

    await db.close()


@pytest.mark.asyncio
async def test_fetch_at_ledger_berichtigungen_lists_cancelled_at_belege_as_own_section():
    # belegtransaktion.is_cancelled ist das bestehende Storno-/Korrektur-Konzept - stornierte
    # AT-Belege müssen als eigene, gekennzeichnete Zeilen erscheinen statt still zu verschwinden.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-storno', 'Storno Kunde', 'AT')")
    await db.execute(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, vendor_id, customer_id, invoice_number,
           netto, brutto, ust_amount, ust_rate, beleg_path, external_id, source, shipment_origin,
           beleg_classification, description, payment_status, realisiert_am)
        VALUES ('at-storno', '2026-05-20', 'income', 1, NULL, NULL, 'cust-storno', '910000005',
                50.0, 60.0, 10.0, 0.20, NULL, 'woo-at-storno', 'woocommerce', 'AT',
                'rechnungsausgang', 'Stornierte AT Rechnung', 'paid', '2026-05-20 10:00:00')
        """
    )
    await db.commit()

    window = ('2026-04-01', '2026-07-01')
    berichtigungen = await fetch_at_ledger_berichtigungen(db, window)

    assert len(berichtigungen) == 1
    assert berichtigungen[0]['invoice_number'] == '910000005'
    assert berichtigungen[0]['netto'] == 50.0

    xlsx = _at_monolith_invoice_list_xlsx_bytes('2026-Q2', [], berichtigungen)
    import openpyxl
    ws = openpyxl.load_workbook(io.BytesIO(xlsx))['Rechnungsliste']
    rows = [[ws.cell(r, c).value for c in range(1, 10)] for r in range(1, ws.max_row + 1)]
    berichtigt_row = next(row for row in rows if row[2] == '910000005')
    assert berichtigt_row[1] == 'Ausgangsrechnung (storniert)'
    assert berichtigt_row[3] == 'Storno Kunde'
    assert berichtigt_row[5] == 50.0
    assert berichtigt_row[6] == 10.0
    assert not any(row[0] and 'keine im Zeitraum' in str(row[0]) for row in rows)

    await db.close()


@pytest.mark.asyncio
async def test_fetch_at_ledger_berichtigungen_excludes_cancelled_fall_3_beleg():
    # Gegencheck HOCH 5: ein stornierter Beleg mit shipment_origin='AT' aber Kundenland DE
    # (Fall 3, wäre Kz.81 gewesen) darf NICHT als AT-Berichtigung erscheinen - dieselbe
    # Fall-2-Abgrenzung wie in der Rechnungsliste (KRITISCH 4), nur direkt auf belegtransaktion
    # nachgebildet, weil stornierte Belege keinen vat_entry-Eintrag haben.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-fall3-storno', 'DE Kunde storniert', 'DE')")
    await db.execute(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, vendor_id, customer_id, invoice_number,
           netto, brutto, ust_amount, ust_rate, beleg_path, external_id, source, shipment_origin,
           beleg_classification, description)
        VALUES ('at-fall3-storno', '2026-05-20', 'income', 1, NULL, NULL, 'cust-fall3-storno', '910000009',
                80.0, 95.2, 15.2, 0.19, NULL, 'woo-fall3-storno', 'woocommerce', 'AT',
                'rechnungsausgang', 'Stornierter Fall-3-Beleg')
        """
    )
    await db.commit()

    window = ('2026-04-01', '2026-07-01')
    berichtigungen = await fetch_at_ledger_berichtigungen(db, window)
    await db.close()

    assert berichtigungen == []


@pytest.mark.asyncio
async def test_fetch_at_ledger_berichtigungen_uses_billing_land_over_customer_land():
    # P2-a (Codex-Re-Review): dieselbe COALESCE(billing_land, c.land)-Präzedenz wie beim
    # Rebuild (P1-1) - ein Kundenstamm-Land DE mit AT-Order-Billing muss auch bei einer
    # Stornierung als AT-Berichtigung erscheinen (customer_land in der Ausgabe = 'AT').
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-billing-conflict', 'DE Kunde AT-Order', 'DE')")
    await db.execute(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, vendor_id, customer_id, invoice_number,
           netto, brutto, ust_amount, ust_rate, beleg_path, external_id, source, shipment_origin,
           billing_land, beleg_classification, description, payment_status, realisiert_am)
        VALUES ('at-billing-conflict-storno', '2026-05-20', 'income', 1, NULL, NULL,
                'cust-billing-conflict', '910000010', 70.0, 84.0, 14.0, 0.20, NULL,
                'woo-billing-conflict', 'woocommerce', 'AT', 'AT', 'rechnungsausgang',
                'Stornierter Konfliktfall-Beleg', 'paid', '2026-05-20 10:00:00')
        """
    )
    await db.commit()

    window = ('2026-04-01', '2026-07-01')
    berichtigungen = await fetch_at_ledger_berichtigungen(db, window)

    assert len(berichtigungen) == 1
    assert berichtigungen[0]['invoice_number'] == '910000010'
    assert berichtigungen[0]['customer_land'] == 'AT'

    await db.close()


@pytest.mark.asyncio
async def test_fetch_at_ledger_berichtigungen_excludes_never_realized_cancellation():
    # P2-b (Codex-Re-Review): processing->cancelled OHNE je bezahlt zu sein war nie in Kz.022
    # realisiert und ist daher KEINE Berichtigung. Der customer_order_snapshot-Status ist für
    # stornierte Belege nicht verwendbar (spiegelt nur den aktuellen, nicht den historischen
    # Realisierungsstand) - deshalb belegtransaktion.realisiert_am (P1 Runde 4): bleibt NULL,
    # weil der Beleg nie über payment_status='paid' lief, s. Migration 095.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-nie-bezahlt', 'AT Kunde nie bezahlt', 'AT')")
    await db.execute(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, vendor_id, customer_id, invoice_number,
           netto, brutto, ust_amount, ust_rate, beleg_path, external_id, source, shipment_origin,
           beleg_classification, description, payment_status)
        VALUES ('at-nie-realisiert', '2026-05-21', 'income', 1, NULL, NULL, 'cust-nie-bezahlt',
                '910000011', 40.0, 48.0, 8.0, 0.20, NULL, 'woo-nie-realisiert', 'woocommerce', 'AT',
                'rechnungsausgang', 'Processing dann storniert, nie bezahlt', 'unknown')
        """
    )
    await db.commit()

    window = ('2026-04-01', '2026-07-01')
    berichtigungen = await fetch_at_ledger_berichtigungen(db, window)

    assert berichtigungen == []

    await db.close()

    await db.close()


@pytest.mark.asyncio
async def test_manual_invoice_paid_then_cancelled_appears_as_berichtigung():
    # P1-b (Codex-Review Runde 5): update_payment_status muss realisiert_am mitsetzen, sonst
    # verliert fetch_at_ledger_berichtigungen (realisiert_am-Filter seit Runde 4) genau die
    # manuellen Rechnungen, die vor der Stornierung bezahlt waren - der alte payment_status-
    # Filter zeigte sie noch korrekt, weil cancel_invoice payment_status unverändert lässt.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-manuell-at', 'AT Kunde manuell', 'AT')")
    await db.execute(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, vendor_id, customer_id, invoice_number,
           netto, brutto, ust_amount, ust_rate, beleg_path, external_id, source, shipment_origin,
           beleg_classification, description, payment_status)
        VALUES ('at-manuell', '2026-05-22', 'income', 0, NULL, NULL, 'cust-manuell-at', '910000012',
                90.0, 108.0, 18.0, 0.20, NULL, NULL, 'manual', 'AT',
                'rechnungsausgang', 'Manuelle AT Rechnung', 'open')
        """
    )
    await db.commit()

    updated = await update_payment_status(db, 'at-manuell', 'paid')
    assert updated is True
    marker = (await (await db.execute(
        "SELECT realisiert_am FROM belegtransaktion WHERE id = 'at-manuell'"
    )).fetchone())['realisiert_am']
    assert marker is not None

    cancelled = await cancel_invoice(db, 'at-manuell')
    assert cancelled is True

    window = ('2026-04-01', '2026-07-01')
    berichtigungen = await fetch_at_ledger_berichtigungen(db, window)
    assert len(berichtigungen) == 1
    assert berichtigungen[0]['invoice_number'] == '910000012'

    await db.close()


@pytest.mark.asyncio
async def test_migration_096_backfills_realisiert_am_for_already_realized_bestand():
    # P2 (Codex-Review Runde 5): eine Bestandszeile, die schon vor Migration 095 completed/paid
    # war, bekommt realisiert_am rückwirkend gesetzt - sonst zeigt ein KÜNFTIGES Storno dieser
    # Bestandszeile fälschlich KEINE Berichtigung. Migration 096 wird hier direkt als SQL-Datei
    # gegen den Testfixture-Stand ausgeführt (dieselbe Backfill-Logik wie in der echten DB).
    #
    # Runde 6 (Codex-Repro): das SQL-Prädikat muss BEIDE Zweige exakt wie income_realisierungs_
    # filter/_is_realisiert/update_payment_status abbilden - Vierer-Matrix aus completed x paid
    # (mit Snapshot) und mit/ohne payment_status='paid' (ohne Snapshot) statt nur des einen
    # positiven Falls.
    db = await _setup_db()
    await db.execute(
        """
        CREATE TABLE customer_order_snapshot (
            id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'woocommerce',
            external_order_id TEXT,
            status TEXT,
            paid INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-bestand-at', 'AT Bestandskunde', 'AT')")
    await db.executemany(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, vendor_id, customer_id, invoice_number,
           netto, brutto, ust_amount, ust_rate, beleg_path, external_id, source, shipment_origin,
           beleg_classification, description, payment_status)
        VALUES (?, '2026-05-04', 'income', 0, NULL, NULL, 'cust-bestand-at', ?,
                120.00, 144.00, 24.00, 0.20, NULL, ?, 'woocommerce', 'AT',
                'rechnungsausgang', ?, ?)
        """,
        [
            # Zweig A positiv: Snapshot completed + paid=1 -> muss markiert werden.
            ('at-bestand', '910000014', '9600', 'Bestandsbeleg completed+paid1', 'paid'),
            # Codex-Repro 1: Snapshot completed, aber paid=0 -> darf NICHT markiert werden.
            ('at-bestand-c0', '910000015', '9601', 'Bestandsbeleg completed+paid0', 'unknown'),
            # Codex-Repro 2: KEIN Snapshot, aber payment_status='paid' -> muss markiert werden
            # (WooCommerce-Beleg ohne Snapshot-Zeile, deckt denselben Fallback wie manuelle
            # Rechnungen ab, da für die ebenfalls nie eine Snapshot-Zeile existiert).
            ('at-bestand-nosnap-paid', '910000016', '9602', 'Bestandsbeleg ohne Snapshot, paid', 'paid'),
            # Gegencheck: KEIN Snapshot UND nicht bezahlt -> darf NICHT markiert werden.
            ('at-bestand-nosnap-unpaid', '910000017', '9603', 'Bestandsbeleg ohne Snapshot, unpaid', 'unknown'),
        ],
    )
    await db.executemany(
        """
        INSERT INTO customer_order_snapshot (id, customer_id, source, external_order_id, status, paid)
        VALUES (?, 'cust-bestand-at', 'woocommerce', ?, ?, ?)
        """,
        [
            ('cos-9600', '9600', 'completed', 1),
            ('cos-9601', '9601', 'completed', 0),
        ],
    )
    await db.commit()

    ids = ['at-bestand', 'at-bestand-c0', 'at-bestand-nosnap-paid', 'at-bestand-nosnap-unpaid']
    before = {
        row['id']: row['realisiert_am']
        for row in await (await db.execute(
            f"SELECT id, realisiert_am FROM belegtransaktion WHERE id IN ({','.join('?' * len(ids))})", ids
        )).fetchall()
    }
    assert all(v is None for v in before.values())

    migration_sql = (Path(__file__).parent.parent / 'migrations' / '096_belegtransaktion_realisiert_am_backfill.sql').read_text(encoding='utf-8')
    await db.executescript(migration_sql)
    await db.commit()

    after = {
        row['id']: row['realisiert_am']
        for row in await (await db.execute(
            f"SELECT id, realisiert_am FROM belegtransaktion WHERE id IN ({','.join('?' * len(ids))})", ids
        )).fetchall()
    }
    assert after['at-bestand'] is not None
    assert after['at-bestand-c0'] is None
    assert after['at-bestand-nosnap-paid'] is not None
    assert after['at-bestand-nosnap-unpaid'] is None

    from app.services.woocommerce_customer_sync import upsert_woocommerce_order_transactions
    cancelled_order = {
        'id': 9600,
        'number': '9600',
        'status': 'cancelled',
        'date_created': '2026-05-04T09:00:00',
        'total': '144.00',
        'total_tax': '24.00',
        'currency': 'EUR',
        'billing': {'email': 'kunde9600@example.com', 'country': 'AT'},
        'line_items': [{'name': 'AT Produkt', 'quantity': 1, 'total': '120.00', 'total_tax': '24.00'}],
    }
    await upsert_woocommerce_order_transactions(db, [cancelled_order], {'kunde9600@example.com': 'cust-bestand-at'})
    await db.commit()

    berichtigungen = await fetch_at_ledger_berichtigungen(db, ('2026-04-01', '2026-07-01'))
    assert len(berichtigungen) == 1
    assert berichtigungen[0]['invoice_number'] == '910000014'

    await db.close()


@pytest.mark.asyncio
async def test_fetch_at_uva_kennzahlen_zero_fills_missing_kz():
    # Kz.017/011 haben (noch) keinen Klassifikationspfad - müssen als ehrlicher Nullwert
    # erscheinen, nicht fehlen (Datenwahrheit, keine erfundene Zahl).
    db = await _setup_db()
    result = await fetch_at_uva_kennzahlen(db, ('2026-04-01', '2026-07-01'))
    by_kz = {item['kennzahl']: item for item in result['kennzahlen']}
    assert set(by_kz) == {'022', '017', '011'}
    for item in by_kz.values():
        assert item['count'] == 0
        assert item['bemessung'] == 0.0
        assert item['steuer'] == 0.0

    await db.close()


@pytest.mark.asyncio
async def test_fetch_at_uva_kennzahlen_kz022_steuer_matches_fakturierte_ust_nicht_neuberechnung():
    # Synthetischer Rundungsfall: 800,03 × 20 % ergibt gerundet 160,01.
    # Die Rechnung weist wegen einzelner Positionsrundungen nur 160,00 aus.
    # Zusammenfassung und Rechnungsliste müssen den fakturierten Betrag verwenden.
    db = await _setup_db()
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-q2-at', 'AT Q2 Kunde', 'AT')")
    await db.executemany(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, vendor_id, customer_id, invoice_number,
           netto, brutto, ust_amount, ust_rate, beleg_path, external_id, source, shipment_origin,
           beleg_classification, description, payment_status)
        VALUES (?, ?, 'income', 0, NULL, NULL, 'cust-q2-at', ?, ?, ?, ?, 0.20, NULL, ?,
                'woocommerce', 'AT', 'rechnungsausgang', ?, 'paid')
        """,
        [
            ('bt-musterkundea', '2026-05-01', '910000003', 120.00, 144.00, 24.00, 'woo-910000003', 'MusterkundeA'),
            ('bt-musterkundeb', '2026-05-01', '910000004', 600.00, 720.00, 120.00, 'woo-910000004', 'MusterkundeB'),
            ('bt-musterkundec', '2026-06-01', '910000024', 800.03, 960.03, 160.00, 'woo-910000024', 'MusterkundeC'),
        ],
    )
    # Die Ledger-Zeile enthält bewusst die um einen Cent höhere Neuberechnung.
    await db.executemany(
        """
        INSERT INTO vat_entry (id, belegtransaktion_id, role, jurisdiction, kennzahl, bemessung, steuer)
        VALUES (?, ?, 'output', 'AT', '022', ?, ?)
        """,
        [
            ('ve-musterkundea', 'bt-musterkundea', 120.00, 24.00),
            ('ve-musterkundeb', 'bt-musterkundeb', 600.00, 120.00),
            ('ve-musterkundec', 'bt-musterkundec', 800.03, 160.01),
        ],
    )
    await db.commit()

    result = await fetch_at_uva_kennzahlen(db, ('2026-04-01', '2026-07-01'))
    kz022 = next(item for item in result['kennzahlen'] if item['kennzahl'] == '022')
    assert kz022['count'] == 3
    assert kz022['bemessung'] == 1520.03
    assert kz022['steuer'] == 304.00  # NICHT 304.01 (netto x 20 % neu berechnet)

    belegliste = await fetch_belegliste(db, ('2026-04-01', '2026-07-01'))
    at_status = next(s for s in belegliste['summary']['by_status'] if s['status'] == 'at_ledger')
    assert at_status['ust'] == kz022['steuer']  # Zusammenfassung und Rechnungsliste dürfen NIE auseinanderlaufen

    await db.close()


@pytest.mark.asyncio
async def test_at_invoice_list_excludes_fall_3_and_fall_1_ledger_entries():
    # Gegencheck KRITISCH 4: status=='at_ledger' allein deckt auch Fall 3 (AT->DE, jurisdiction=
    # 'DE', Kz.81) und Fall 1 (AT->EU-B2C, jurisdiction='OSS') ab - beide dürfen NICHT in der
    # AT-Rechnungsliste erscheinen, nur die echten Kz.022-Belege (jurisdiction='AT').
    db = await _setup_db()
    await db.executemany(
        "INSERT INTO customer (id, name, land) VALUES (?, ?, ?)",
        # cust-at-echt bewusst mit veraltetem Kundenstamm-Land DE - P2-c prüft, dass die
        # Rechnungsliste trotzdem billing_land ('AT', s.u.) zeigt, nicht das Kundenstamm-Land.
        [('cust-at-echt', 'AT Kunde mit veraltetem Kundenstamm-Land', 'DE'), ('cust-fall3', 'DE Kunde ab AT-Versand', 'DE')],
    )
    await db.executemany(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, vendor_id, customer_id, invoice_number,
           netto, brutto, ust_amount, ust_rate, beleg_path, external_id, source, shipment_origin,
           billing_land, beleg_classification, description)
        VALUES (?, ?, 'income', 0, NULL, NULL, ?, ?, ?, ?, ?, 0.20, NULL, ?, 'woocommerce', 'AT',
                ?, 'rechnungsausgang', ?)
        """,
        [
            ('at-echt', '2026-05-05', 'cust-at-echt', '910000007', 100.0, 120.0, 20.0, 'woo-echt', 'AT', 'Echte AT Rechnung'),
            ('at-fall3', '2026-05-06', 'cust-fall3', '910000008', 200.0, 238.0, 38.0, 'woo-fall3', None, 'AT-Versand nach DE'),
        ],
    )
    await db.executemany(
        "INSERT INTO vat_entry (id, belegtransaktion_id, role, jurisdiction, kennzahl, bemessung, steuer) VALUES (?, ?, 'output', ?, ?, ?, ?)",
        [
            ('ve-echt', 'at-echt', 'AT', '022', 100.0, 20.0),
            ('ve-fall3', 'at-fall3', 'DE', '81', 200.0, 38.0),
        ],
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'at_uva',
                'period_year': 2026,
                'period_kind': 'quartal',
                'period_index': 2,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    folder = response.headers['x-fynestra-tax-package-folder']
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    import openpyxl
    invoices = openpyxl.load_workbook(
        io.BytesIO(archive.read(f'{folder}/AT_01_RECHNUNGSLISTE_2026-Q2.xlsx')),
        data_only=True,
    )['Rechnungsliste']
    invoice_numbers = {invoices.cell(r, 3).value for r in range(1, invoices.max_row + 1)}
    assert '910000007' in invoice_numbers
    assert '910000008' not in invoice_numbers
    # P2-c: Land-Spalte (5) zeigt billing_land ('AT'), NICHT das veraltete Kundenstamm-Land (DE).
    echt_row = next(r for r in range(1, invoices.max_row + 1) if invoices.cell(r, 3).value == '910000007')
    assert invoices.cell(echt_row, 5).value == 'AT'

    summary = openpyxl.load_workbook(
        io.BytesIO(archive.read(f'{folder}/AT_00_STEUER_ZUSAMMENFASSUNG_2026-Q2.xlsx')),
        data_only=True,
    )['Übersicht']
    rows = {str(summary.cell(r, 1).value): [summary.cell(r, c).value for c in range(1, 6)] for r in range(1, summary.max_row + 1)}
    assert rows['Kz.022'][2:5] == [100.0, 20.0, 1]

    await db.close()


def test_prepare_beleg_embeds_path_safety(tmp_path):
    # Pfad-Sicherheit der klassifizierten Beleg-Ablage (F1): nur erlaubte Belegtypen werden
    # gelesen/eingebettet; secret.key/fehlende/leere Pfade landen ehrlich im Manifest, nie im ZIP.
    pdf = tmp_path / 'RE-1.pdf'; pdf.write_bytes(b'%PDF-1.4 echte-rechnung')
    img = tmp_path / 'beleg foto.png'; img.write_bytes(b'\x89PNG echtes-bild')
    secret = tmp_path / 'secret.key'; secret.write_bytes(b'TOPSECRET-MASTER-KEY')
    sub = tmp_path / 'sub'; sub.mkdir()
    pdf_collision = sub / 'RE-1.pdf'; pdf_collision.write_bytes(b'%PDF zweite-mit-gleichem-namen')

    rows = [
        {'beleg_classification': 'rechnungseingang', 'beleg_path': str(pdf), 'date': '2026-01-05', 'invoice_number': 'RE-1', 'brutto': 119.0, 'partner_name': 'Acme'},
        {'beleg_classification': 'sonstige', 'beleg_path': str(img), 'date': '2026-01-06', 'invoice_number': None, 'brutto': None, 'partner_name': None},
        {'beleg_classification': 'rechnungseingang', 'beleg_path': None, 'date': '2026-01-07', 'invoice_number': 'RE-2', 'brutto': 10.0, 'partner_name': 'B'},
        {'beleg_classification': 'rechnungsausgang', 'beleg_path': str(tmp_path / 'gibt-es-nicht.pdf'), 'date': '2026-01-08', 'invoice_number': 'RA-1', 'brutto': 50.0, 'partner_name': 'C'},
        {'beleg_classification': 'rechnungseingang', 'beleg_path': str(secret), 'date': '2026-01-09', 'invoice_number': 'X', 'brutto': 1.0, 'partner_name': 'D'},
        {'beleg_classification': 'rechnungseingang', 'beleg_path': str(pdf_collision), 'date': '2026-01-10', 'invoice_number': 'RE-1b', 'brutto': 5.0, 'partner_name': 'E'},
    ]
    manifest, embeds = _prepare_beleg_embeds('PAKET', rows)
    arcs = {e.arcname for e in embeds}

    # 3 echte Dateien eingebettet (pdf, png, collision-pdf), in die korrekten Klassen-Ordner.
    assert len(embeds) == 3
    assert any(a.startswith('PAKET/06_Datev-Upload/01_Rechnungseingang/') and a.endswith('RE-1.pdf') for a in arcs)
    assert any(a.startswith('PAKET/06_Datev-Upload/03_Sonstige/') for a in arcs)
    # Kollisions-Suffix: gleicher Basename in derselben Klasse -> eigener Zielname, kein Overwrite.
    assert any(a.endswith('RE-1_2.pdf') for a in arcs)
    # SICHERHEITSGRENZE: secret.key wird NICHT gelesen/eingebettet.
    assert all(b'TOPSECRET' not in e.data for e in embeds)

    flat = '\n'.join(';'.join(str(c) for c in r) for r in manifest)
    assert 'Kein Beleg-Pfad hinterlegt' in flat   # NULL-Pfad -> fehlt
    assert 'nicht_gefunden' in flat               # gibt-es-nicht.pdf
    assert 'uebersprungen' in flat                # secret.key (Dateityp nicht zugelassen)
    assert 'enthalten' in flat


def test_monolith_receipt_embeds_keep_source_class_after_missing_path(tmp_path):
    pdf = tmp_path / 'EK-1.pdf'
    pdf.write_bytes(b'%PDF-1.4 eingang')
    rows = [
        {
            'id': 'ausgang-fehlt',
            'beleg_classification': 'rechnungsausgang',
            'beleg_path': str(tmp_path / 'fehlt.pdf'),
            'date': '2026-01-01',
            'invoice_number': 'AR-1',
            'brutto': 119.0,
            'partner_name': 'Kunde',
        },
        {
            'id': 'eingang-da',
            'beleg_classification': 'rechnungseingang',
            'beleg_path': str(pdf),
            'date': '2026-01-02',
            'invoice_number': 'EK-1',
            'brutto': 23.8,
            'partner_name': 'Lieferant',
        },
    ]

    _manifest, embeds = _monolith_receipt_embeds('PAKET', rows, ())

    assert len(embeds) == 1
    assert embeds[0].arcname == 'PAKET/Eingangsbelege/EK-1.pdf'


def test_monolith_monthly_text_counts_only_embedded_receipts(tmp_path):
    pdf = tmp_path / 'EK-1.pdf'
    pdf.write_bytes(b'%PDF-1.4 eingang')
    rows = [
        {
            'id': 'ausgang-fehlt',
            'beleg_classification': 'rechnungsausgang',
            'beleg_path': str(tmp_path / 'fehlt.pdf'),
            'date': '2026-01-01',
            'invoice_number': 'AR-1',
            'brutto': 119.0,
            'partner_name': 'Kunde',
        },
        {
            'id': 'eingang-da',
            'beleg_classification': 'rechnungseingang',
            'beleg_path': str(pdf),
            'date': '2026-01-02',
            'invoice_number': 'EK-1',
            'brutto': 23.8,
            'partner_name': 'Lieferant',
        },
    ]

    _manifest, embeds = _monolith_receipt_embeds('PAKET', rows, ())
    included_rows = _included_monolith_beleg_rows(rows, embeds)
    email = _monolith_monthly_email_text(
        2026,
        1,
        {'einnahmen_netto': 0.0, 'ausgangs_ust': 0.0, 'vorsteuer_kz66': 0.0, 'ust_zahllast': 0.0},
        [],
        0.0,
        included_rows,
        ['FYRST'],
    )

    assert '  - 0 Ausgangsrechnungen (WooCommerce/FYNESTRA, Ausgangsbelege/)' in email
    assert '  - 1 Eingangsbelege (Gmail-/Drive-PDFs, Eingangsbelege/)' in email


def test_monolith_receipt_manifest_uses_final_folder_paths(tmp_path):
    pdf = tmp_path / 'EK-1.pdf'
    pdf.write_bytes(b'%PDF-1.4 eingang')
    rows = [{
        'id': 'eingang-da',
        'beleg_classification': 'rechnungseingang',
        'beleg_path': str(pdf),
        'date': '2026-01-02',
        'invoice_number': 'EK-1',
        'brutto': 23.8,
        'partner_name': 'Lieferant',
    }]

    manifest, embeds = _monolith_receipt_embeds('PAKET', rows, ())

    assert embeds[0].arcname == 'PAKET/Eingangsbelege/EK-1.pdf'
    assert manifest[1][6] == 'enthalten'
    assert manifest[1][7] == 'Eingangsbelege/EK-1.pdf'
    assert '06_Datev-Upload' not in manifest[1][7]


def test_prepare_beleg_embeds_blocks_symlink_extension_bypass(tmp_path):
    # Symlink 'rechnung.pdf' -> 'secret.key': die .pdf-Endung des Links allein darf NICHT genuegen;
    # der aufgeloeste Pfad ist kein zugelassener Typ -> nicht eingebettet (Allowlist auf realpath).
    secret = tmp_path / 'secret.key'; secret.write_bytes(b'TOPSECRET-VIA-SYMLINK')
    link = tmp_path / 'rechnung.pdf'
    try:
        link.symlink_to(secret)
    except (OSError, NotImplementedError):
        pytest.skip('Symlinks auf dieser Plattform nicht verfuegbar')
    rows = [{'beleg_classification': 'rechnungseingang', 'beleg_path': str(link), 'date': '2026-01-01', 'invoice_number': 'S', 'brutto': 1.0, 'partner_name': 'S'}]
    manifest, embeds = _prepare_beleg_embeds('PAKET', rows)
    assert embeds == []
    assert all(b'TOPSECRET' not in e.data for e in embeds)
    flat = '\n'.join(';'.join(str(c) for c in r) for r in manifest)
    assert 'kein zugelassener Belegtyp' in flat


def test_teilbelege_mit_derselben_pdf_kommen_einmal_ins_paket(tmp_path):
    # Teilbelege einer Rechnung (Migration 104) tragen dieselbe PDF. Sie gehört einmal ins Paket,
    # sonst stünde dieselbe Rechnung doppelt in DATEV; beide Buchungen gelten als belegt
    # (Code-Review Teilbelege 11.09.2026).
    pdf = tmp_path / 'RE-9.pdf'
    pdf.write_bytes(b'%PDF-1.4 rechnung 9')
    rows = [
        {'id': 'wc_order_9', 'beleg_classification': 'rechnungsausgang', 'beleg_path': str(pdf),
         'date': '2026-08-14', 'invoice_number': 'RE-9', 'brutto': 6300.00, 'partner_name': 'K'},
        {'id': 'wc_order_9_teil_de', 'beleg_classification': 'rechnungsausgang',
         'beleg_path': str(pdf), 'date': '2026-08-14', 'invoice_number': 'RE-9', 'brutto': 120.00,
         'partner_name': 'K'},
    ]
    manifest, embeds = _prepare_beleg_embeds('PAKET', rows)
    assert len(embeds) == 1
    status = [zeile[6] for zeile in manifest[1:]]
    assert status == ['enthalten', 'enthalten']
    assert 'dieselbe Datei wie ein anderer Beleg' in str(manifest[2][7])


def test_monolith_export_zieht_den_verweis_des_zweiten_teilbelegs_mit(tmp_path):
    # Der Monatsexport verschiebt die eingebettete PDF nach `Ausgangsbelege/`. Der Eintrag des
    # zweiten Teilbelegs verweist auf dieselbe Datei und muss mitziehen, sonst zeigt er auf einen
    # Pfad, den es im Paket nicht gibt (Codex-Review Teilbelege 11.09.2026, P2).
    from app.repositories.tax_package_bundle_repo import _monolith_receipt_embeds
    pdf = tmp_path / 'RE-9.pdf'
    pdf.write_bytes(b'%PDF-1.4 rechnung 9')
    rows = [
        {'id': 'wc_order_9', 'beleg_classification': 'rechnungsausgang', 'beleg_path': str(pdf),
         'date': '2026-08-14', 'invoice_number': 'RE-9', 'brutto': 6300.00, 'partner_name': 'K'},
        {'id': 'wc_order_9_teil_de', 'beleg_classification': 'rechnungsausgang',
         'beleg_path': str(pdf), 'date': '2026-08-14', 'invoice_number': 'RE-9', 'brutto': 120.00,
         'partner_name': 'K'},
    ]
    manifest, embeds = _monolith_receipt_embeds('PAKET', rows, ())
    assert [e.arcname for e in embeds] == ['PAKET/Ausgangsbelege/RE-9.pdf']
    assert [zeile[7] for zeile in manifest[1:]] == [
        'Ausgangsbelege/RE-9.pdf', 'Ausgangsbelege/RE-9.pdf (dieselbe Datei wie ein anderer Beleg)']


def test_prepare_beleg_embeds_relative_resolution_and_confinement(tmp_path):
    # Relative beleg_path werden gegen die konfigurierte Basis aufgeloest; ein '..'-Ausbruch
    # bleibt confined (Traversal-Schutz) und wird NICHT eingebettet.
    base = tmp_path / 'belegdatenbank'; (base / '2025').mkdir(parents=True)
    pdf = base / '2025' / 'EK-9.pdf'; pdf.write_bytes(b'%PDF-1.4 relativ-aufgeloest')
    outside = tmp_path / 'geheim.pdf'; outside.write_bytes(b'AUSSERHALB-DER-BASIS')
    rows = [
        {'beleg_classification': 'rechnungseingang', 'beleg_path': '2025/EK-9.pdf', 'date': '2026-01-01', 'invoice_number': 'EK-9', 'brutto': 1.0, 'partner_name': 'A'},
        {'beleg_classification': 'rechnungseingang', 'beleg_path': '../geheim.pdf', 'date': '2026-01-02', 'invoice_number': 'X', 'brutto': 1.0, 'partner_name': 'B'},
    ]
    manifest, embeds = _prepare_beleg_embeds('PAKET', rows, (str(base),))
    assert len(embeds) == 1
    assert embeds[0].arcname.endswith('EK-9.pdf')
    assert all(b'AUSSERHALB' not in e.data for e in embeds)
    flat = '\n'.join(';'.join(str(c) for c in r) for r in manifest)
    assert 'nicht gefunden' in flat   # '..'-Ausbruch -> confined out


def test_prepare_beleg_embeds_total_size_cap(tmp_path, monkeypatch):
    # Gesamt-Groessenlimit: ab Ueberschreiten werden weitere Belege uebersprungen (Manifest),
    # statt unbegrenzt Speicher zu ziehen.
    import app.repositories.tax_package_bundle_repo as repo
    monkeypatch.setattr(repo, '_BELEG_MAX_TOTAL_BYTES', 10)
    a = tmp_path / 'a.pdf'; a.write_bytes(b'1234567890')   # 10 Bytes -> passt exakt
    b = tmp_path / 'b.pdf'; b.write_bytes(b'X')            # wuerde Limit ueberschreiten
    rows = [
        {'beleg_classification': 'rechnungseingang', 'beleg_path': str(a), 'date': '2026-01-01', 'invoice_number': 'A', 'brutto': 1.0, 'partner_name': 'A'},
        {'beleg_classification': 'rechnungseingang', 'beleg_path': str(b), 'date': '2026-01-02', 'invoice_number': 'B', 'brutto': 1.0, 'partner_name': 'B'},
    ]
    manifest, embeds = repo._prepare_beleg_embeds('PAKET', rows)
    assert len(embeds) == 1
    assert any('Gesamt-Groessenlimit' in str(c) for r in manifest for c in r)


async def test_tax_package_bundle_embeds_classified_receipts(tmp_path):
    db = await _setup_db()
    pdf = tmp_path / 'EK_Acme.pdf'; pdf.write_bytes(b'%PDF-1.4 receipt-bytes')
    secret = tmp_path / 'secret.key'; secret.write_bytes(b'TOPSECRET')
    await db.executemany(
        "INSERT INTO belegtransaktion (id, date, type, is_cancelled, beleg_classification, beleg_path, invoice_number, brutto)"
        " VALUES (?, ?, ?, 0, ?, ?, ?, ?)",
        [
            ('bt-r1', '2026-02-10', 'expense', 'rechnungseingang', str(pdf), 'EK-1', 119.0),
            ('bt-r2', '2026-02-11', 'expense', 'rechnungseingang', str(secret), 'EK-2', 10.0),
            ('bt-r3', '2026-02-12', 'expense', 'rechnungseingang', None, 'EK-3', 5.0),
        ],
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket', 'period_year': 2026, 'period_kind': 'quartal',
                'period_index': 1, 'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()
        await db.close()

    assert response.status_code == 200
    folder = response.headers['x-fynestra-tax-package-folder']
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = archive.namelist()
    # echte Belegdatei klassifiziert eingebettet
    assert any(n.startswith(f'{folder}/06_Datev-Upload/01_Rechnungseingang/') and n.endswith('EK_Acme.pdf') for n in names)
    # secret.key NICHT eingebettet - Inhalt nirgends im ZIP (Sicherheitsgrenze end-to-end)
    assert b'TOPSECRET' not in response.content
    # Manifest dokumentiert alle drei Belege ehrlich
    man = [n for n in names if n.endswith('_06_Belegablage_Manifest.csv')]
    assert man, names
    man_txt = archive.read(man[0]).decode('utf-8')
    assert 'enthalten' in man_txt and 'uebersprungen' in man_txt and 'fehlt' in man_txt
    # P3 #2: das Master-Uebergabe-Manifest ist ein VOLLSTAENDIGER ZIP-Index - die eingebettete
    # Beleg-PDF steht jetzt auch dort (nicht nur im separaten 06_Belegablage_Manifest.csv).
    master = [n for n in names if n.endswith('_00_Steuerberater-Uebergabe_Manifest.csv')]
    assert master, names
    master_txt = archive.read(master[0]).decode('utf-8')
    assert 'EK_Acme.pdf' in master_txt
    assert 'Eingebetteter Beleg' in master_txt
    assert '06_Datev-Upload/01_Rechnungseingang' in master_txt


@pytest.mark.asyncio
async def test_tax_package_bundle_links_receipt_from_fynestra_database_before_export(tmp_path):
    db = await _setup_db()
    receipt_root = tmp_path / 'Belegarchiv'
    receipt_file = receipt_root / '2026' / '20260115_EK_ACME_ER-1_23,80EUR.pdf'
    receipt_file.parent.mkdir(parents=True)
    receipt_file.write_bytes(b'%PDF-1.4\nfynestra database receipt\n')
    await set_credentials(db, 'receipt_upload', {'local_receipt_database_path': str(receipt_root)})
    await db.execute(
        """
        UPDATE belegtransaktion
        SET beleg_classification = 'rechnungseingang', beleg_path = NULL
        WHERE id = 'er-1'
        """
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'monat',
                'period_index': 1,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.headers['x-fynestra-receipt-coverage-status'] == 'vollstaendig'
    assert response.headers['x-fynestra-missing-receipts'] == '0'

    row = await (await db.execute("SELECT beleg_path FROM belegtransaktion WHERE id = 'er-1'")).fetchone()
    assert row['beleg_path'] == '2026/20260115_EK_ACME_ER-1_23,80EUR.pdf'

    folder = response.headers['x-fynestra-tax-package-folder']
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = archive.namelist()
    expected_arc = f'{folder}/Eingangsbelege/{receipt_file.name}'
    assert expected_arc in names
    assert archive.read(expected_arc) == b'%PDF-1.4\nfynestra database receipt\n'
    manifest_name = f'{folder}/Sonstige/2026-01_FYNESTRA_Belegablage_Manifest.csv'
    assert manifest_name in names
    manifest = archive.read(manifest_name).decode('utf-8-sig')
    assert 'enthalten' in manifest
    assert 'nicht_gefunden' not in manifest
    assert 'Kein Beleg-Pfad hinterlegt' not in manifest
    await db.close()


@pytest.mark.asyncio
async def test_receipt_linker_uses_realized_income_filter_for_expected_rows():
    db = await _setup_db()
    await db.executescript(
        """
        CREATE TABLE customer_order_snapshot (
            id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'woocommerce',
            external_order_id TEXT,
            status TEXT,
            paid INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE belegtransaktion_position (
            id TEXT PRIMARY KEY,
            belegtransaktion_id TEXT NOT NULL,
            product_id TEXT,
            description TEXT
        );
        """
    )
    await db.execute(
        """
        UPDATE belegtransaktion
        SET beleg_classification = 'rechnungsausgang'
        WHERE id = 'ar-1'
        """
    )
    await db.execute(
        """
        UPDATE belegtransaktion
        SET beleg_classification = 'rechnungseingang'
        WHERE id = 'er-1'
        """
    )
    await db.executemany(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, customer_id, invoice_number,
           netto, brutto, ust_amount, ust_rate, beleg_classification, external_id, source)
        VALUES (?, ?, 'income', 0, 'tr-de-19', 'cust-de', ?, ?, ?, ?, 0.19, 'rechnungsausgang', ?, 'woocommerce')
        """,
        [
            ('wc-processing', '2026-01-13', 'AR-PROCESSING', 0.0, 0.0, 0.0, 'woo-processing'),
            ('wc-member-only', '2026-01-14', 'AR-MEMBER', 50.0, 59.5, 9.5, 'woo-member'),
        ],
    )
    await db.executemany(
        """
        INSERT INTO customer_order_snapshot (id, customer_id, source, external_order_id, status, paid)
        VALUES (?, 'cust-de', 'woocommerce', ?, ?, ?)
        """,
        [
            ('order-woo-1', 'woo-1', 'completed', 1),
            ('order-processing', 'woo-processing', 'processing', 1),
            ('order-member', 'woo-member', 'completed', 1),
        ],
    )
    await db.execute(
        """
        INSERT INTO belegtransaktion_position (id, belegtransaktion_id, product_id, description)
        VALUES ('pos-member', 'wc-member-only', 'prod-member', 'Fördermitgliedschaft')
        """
    )
    await db.commit()

    rows = await tax_package_receipt_linker._fetch_receipt_rows(db, ('2026-01-01', '2026-02-01'))

    assert [row['id'] for row in rows] == ['ar-1', 'er-1']
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_bundle_links_receipt_from_default_backfill_before_export(monkeypatch, tmp_path):
    db = await _setup_db()
    monkeypatch.setattr(tax_package_receipt_linker.settings, 'fynestra_data_dir', tmp_path / 'data')
    monkeypatch.setattr(tax_package_receipt_linker.settings, 'app_env', 'dev')
    fallback_root = tax_package_receipt_linker.settings.db_path.parent / 'belege' / 'tax_package_backfill'
    receipt_file = fallback_root / '2026-01' / 'Eingangsbelege' / '20260115_EK_ACME_ER-1_23,80EUR.pdf'
    receipt_file.parent.mkdir(parents=True)
    receipt_file.write_bytes(b'%PDF-1.4\nfynestra default backfill receipt\n')
    await db.execute(
        """
        UPDATE belegtransaktion
        SET beleg_classification = 'rechnungseingang', beleg_path = NULL
        WHERE id = 'er-1'
        """
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'monat',
                'period_index': 1,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.headers['x-fynestra-receipt-coverage-status'] == 'vollstaendig'
    row = await (await db.execute("SELECT beleg_path FROM belegtransaktion WHERE id = 'er-1'")).fetchone()
    assert row['beleg_path'] == 'belege/tax_package_backfill/2026-01/Eingangsbelege/20260115_EK_ACME_ER-1_23,80EUR.pdf'
    folder = response.headers['x-fynestra-tax-package-folder']
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert f'{folder}/Eingangsbelege/{receipt_file.name}' in archive.namelist()
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_bundle_replaces_stale_monolith_beleg_path_before_export(tmp_path):
    db = await _setup_db()
    old_monolith = tmp_path / 'Buchhaltung' / '2026' / 'Steuerpaket' / 'DE' / 'Fynestra HTML Monolith old' / '2026-01_Januar_Steuerpaket_DE' / 'Eingangsbelege' / 'ER-1.pdf'
    old_monolith.parent.mkdir(parents=True)
    old_monolith.write_bytes(b'%PDF-1.4\nold monolith receipt\n')
    receipt_root = tmp_path / 'Belegarchiv'
    receipt_file = receipt_root / '2026' / '20260115_EK_ACME_ER-1_23,80EUR.pdf'
    receipt_file.parent.mkdir(parents=True)
    receipt_file.write_bytes(b'%PDF-1.4\nfynestra replacement receipt\n')
    await set_credentials(db, 'receipt_upload', {'local_receipt_database_path': str(receipt_root)})
    await db.execute(
        """
        UPDATE belegtransaktion
        SET beleg_classification = 'rechnungseingang', beleg_path = ?
        WHERE id = 'er-1'
        """,
        (str(old_monolith),),
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'monat',
                'period_index': 1,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    row = await (await db.execute("SELECT beleg_path FROM belegtransaktion WHERE id = 'er-1'")).fetchone()
    assert row['beleg_path'] == '2026/20260115_EK_ACME_ER-1_23,80EUR.pdf'
    folder = response.headers['x-fynestra-tax-package-folder']
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert f'{folder}/Eingangsbelege/{receipt_file.name}' in archive.namelist()
    assert all(old_monolith.name not in name for name in archive.namelist())
    assert b'old monolith receipt' not in response.content
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_bundle_clears_stale_monolith_beleg_path_without_replacement(tmp_path):
    db = await _setup_db()
    old_monolith = tmp_path / 'Buchhaltung' / '2026' / 'Steuerpaket' / 'DE' / 'Fynestra HTML Monolith old' / '2026-01_Januar_Steuerpaket_DE' / 'Eingangsbelege' / 'ER-1.pdf'
    old_monolith.parent.mkdir(parents=True)
    old_monolith.write_bytes(b'%PDF-1.4\nold monolith receipt\n')
    await db.execute(
        """
        UPDATE belegtransaktion
        SET beleg_classification = 'rechnungseingang', beleg_path = ?
        WHERE id = 'er-1'
        """,
        (str(old_monolith),),
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'monat',
                'period_index': 1,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.headers['x-fynestra-receipt-coverage-status'] == 'unvollstaendig'
    row = await (await db.execute("SELECT beleg_path FROM belegtransaktion WHERE id = 'er-1'")).fetchone()
    assert row['beleg_path'] is None
    assert b'old monolith receipt' not in response.content
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    manifest_name = next(name for name in archive.namelist() if name.endswith('FYNESTRA_Belegablage_Manifest.csv'))
    manifest = archive.read(manifest_name).decode('utf-8-sig')
    assert 'Kein Beleg-Pfad hinterlegt' in manifest
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_bundle_ignores_stale_monolith_receipt_table_candidate(tmp_path):
    db = await _setup_db()
    old_monolith = tmp_path / 'Buchhaltung' / '2026' / 'Steuerpaket' / 'DE' / 'Fynestra HTML Monolith old' / '2026-01_Januar_Steuerpaket_DE' / 'Eingangsbelege' / 'ER-1.pdf'
    old_monolith.parent.mkdir(parents=True)
    old_monolith.write_bytes(b'%PDF-1.4\nold monolith receipt\n')
    await db.executescript(
        """
        CREATE TABLE receipt (
          id TEXT PRIMARY KEY,
          document_type TEXT,
          file_path TEXT,
          mime_type TEXT,
          invoice_number TEXT,
          document_date TEXT,
          gross_amount REAL,
          status TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )
    await db.execute(
        """
        INSERT INTO receipt
          (id, document_type, file_path, mime_type, invoice_number, document_date, gross_amount, status)
        VALUES ('rec-old-er-1', 'rechnungseingang', ?, 'application/pdf', 'ER-1', '2026-01-15', 23.8, 'pending')
        """,
        (str(old_monolith),),
    )
    await db.execute(
        """
        UPDATE belegtransaktion
        SET beleg_classification = 'rechnungseingang', beleg_path = ?
        WHERE id = 'er-1'
        """,
        (str(old_monolith),),
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'monat',
                'period_index': 1,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    row = await (await db.execute("SELECT beleg_path FROM belegtransaktion WHERE id = 'er-1'")).fetchone()
    assert row['beleg_path'] is None
    assert b'old monolith receipt' not in response.content
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_bundle_keeps_valid_existing_de_receipt_path(tmp_path):
    db = await _setup_db()
    valid_receipt = tmp_path / 'DE' / '2026-01_valid_receipts' / 'ER-1.pdf'
    valid_receipt.parent.mkdir(parents=True)
    valid_receipt.write_bytes(b'%PDF-1.4\nvalid fynestra receipt\n')
    await db.execute(
        """
        UPDATE belegtransaktion
        SET beleg_classification = 'rechnungseingang', beleg_path = ?
        WHERE id = 'er-1'
        """,
        (str(valid_receipt),),
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'monat',
                'period_index': 1,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.headers['x-fynestra-receipt-coverage-status'] == 'vollstaendig'
    row = await (await db.execute("SELECT beleg_path FROM belegtransaktion WHERE id = 'er-1'")).fetchone()
    assert row['beleg_path'] == str(valid_receipt)
    folder = response.headers['x-fynestra-tax-package-folder']
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert archive.read(f'{folder}/Eingangsbelege/{valid_receipt.name}') == b'%PDF-1.4\nvalid fynestra receipt\n'
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_bundle_links_imported_receipt_before_export(tmp_path):
    db = await _setup_db()
    receipt_file = tmp_path / 'receipt-inbox' / 'upload-acme.pdf'
    receipt_file.parent.mkdir(parents=True)
    receipt_file.write_bytes(b'%PDF-1.4\nimported receipt\n')
    await db.executescript(
        """
        CREATE TABLE receipt (
          id TEXT PRIMARY KEY,
          document_type TEXT,
          file_path TEXT,
          mime_type TEXT,
          invoice_number TEXT,
          document_date TEXT,
          gross_amount REAL,
          status TEXT,
          created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        """
    )
    await db.execute(
        """
        INSERT INTO receipt
          (id, document_type, file_path, mime_type, invoice_number, document_date, gross_amount, status)
        VALUES ('rec-er-1', 'rechnungseingang', ?, 'application/pdf', 'ER-1', '2026-01-15', 23.8, 'pending')
        """,
        (str(receipt_file),),
    )
    await db.execute(
        """
        UPDATE belegtransaktion
        SET beleg_classification = 'rechnungseingang', beleg_path = NULL
        WHERE id = 'er-1'
        """
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'monat',
                'period_index': 1,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.headers['x-fynestra-receipt-coverage-status'] == 'vollstaendig'
    row = await (await db.execute("SELECT beleg_path FROM belegtransaktion WHERE id = 'er-1'")).fetchone()
    assert row['beleg_path'] == str(receipt_file)
    folder = response.headers['x-fynestra-tax-package-folder']
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert f'{folder}/Eingangsbelege/{receipt_file.name}' in archive.namelist()
    await db.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('rest_teil_hat_beleg', [False, True])
async def test_teilbelege_einer_rechnung_bekommen_dieselbe_pdf(tmp_path, monkeypatch, rest_teil_hat_beleg):
    # Teilbelege einer Bestellung (Migration 104) tragen dieselbe Rechnungsnummer. Die eine
    # Rechnungs-PDF gehört zu beiden; sie ist weder mehrdeutig noch fremd vergeben, auch wenn der
    # umgebaute Teil sie schon trägt (Code-Review Teilbelege 11.09.2026).
    monkeypatch.setattr(tax_package_receipt_linker, '_default_backfill_root', lambda: tmp_path / 'leer')
    db = await _setup_db()
    receipt_root = tmp_path / 'Belegarchiv'
    pdf = receipt_root / '2026' / '20260814_RE-9.pdf'
    pdf.parent.mkdir(parents=True)
    pdf.write_bytes(b'%PDF-1.4\nrechnung 9\n')
    await set_credentials(db, 'receipt_upload', {'local_receipt_database_path': str(receipt_root)})
    await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-teil', 'Kunde CH', 'CH')")
    await db.executemany(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, vendor_id, customer_id, invoice_number,
           netto, brutto, ust_amount, ust_rate, beleg_path, external_id, source, shipment_origin,
           beleg_classification, description, payment_status, teil)
        VALUES (?, '2026-08-14', 'income', 0, NULL, NULL, 'cust-teil', 'RE-9', ?, ?, 0, 0, ?,
                '9', 'woocommerce', ?, 'rechnungsausgang', 'WooCommerce Bestellung 9', 'paid', ?)
        """,
        [('wc_order_9', 6300.00, 6300.00, str(pdf) if rest_teil_hat_beleg else None, 'AT', 'AT'),
         ('wc_order_9_teil_de', 120.00, 120.00, None, 'DE', 'DE')],
    )
    await db.commit()
    ergebnis = await tax_package_receipt_linker.link_tax_package_receipts(
        db, window=('2026-08-01', '2026-09-01'))
    pfade = {r['id']: r['beleg_path'] for r in await (await db.execute(
        "SELECT id, beleg_path FROM belegtransaktion WHERE external_id = '9'")).fetchall()}
    await db.close()
    assert ergebnis.ambiguous_count == 0
    assert ergebnis.linked_count == (1 if rest_teil_hat_beleg else 2)
    assert all(str(pfad or '').endswith('20260814_RE-9.pdf') for pfad in pfade.values()), pfade


@pytest.mark.asyncio
async def test_bundle_zaehlt_teilbelege_mit_gemeinsamer_pdf_nicht_als_fehlend(tmp_path):
    # Zwei Teilbelege einer Rechnung mit einer gemeinsamen PDF zählen genauso als enthalten wie
    # zwei Belege mit je eigener Datei. Die Zahl der eingebetteten Dateien ist nach der Dedupe
    # kleiner und darf keinen enthaltenen Teil als fehlend melden (adversarischer Review, P2).
    async def fehlend(eigene_dateien: bool) -> dict:
        db = await _setup_db()
        ordner = tmp_path / ('eigene' if eigene_dateien else 'gemeinsam')
        ordner.mkdir()
        erste = ordner / 'RE-9.pdf'
        erste.write_bytes(b'%PDF-1.4\nrechnung 9\n')
        zweite = ordner / 'RE-9-kopie.pdf' if eigene_dateien else erste
        zweite.write_bytes(b'%PDF-1.4\nrechnung 9\n')
        await db.execute("INSERT INTO customer (id, name, land) VALUES ('cust-teil', 'Kunde CH', 'CH')")
        # Das Testschema ist handgebaut; Einnahmen durchlaufen Abfragen mit Jahr und Monat.
        spalten = {r[1] for r in await (await db.execute('PRAGMA table_info(belegtransaktion)')).fetchall()}
        for spalte in ('year', 'month'):
            if spalte not in spalten:
                await db.execute(f'ALTER TABLE belegtransaktion ADD COLUMN {spalte} INTEGER')
        await db.executemany(
            """
            INSERT INTO belegtransaktion
              (id, date, year, month, type, is_cancelled, tax_rate_id, vendor_id, customer_id,
               invoice_number, netto, brutto, ust_amount, ust_rate, beleg_path, external_id, source,
               shipment_origin, beleg_classification, description, payment_status, teil)
            VALUES (?, '2026-01-20', 2026, 1, 'income', 0, NULL, NULL, 'cust-teil', 'RE-9', ?, ?, 0,
                    0, ?, '9', 'woocommerce', ?, 'rechnungsausgang', 'WooCommerce Bestellung 9',
                    'paid', ?)
            """,
            [('wc_order_9', 6300.00, 6300.00, str(erste), 'AT', 'AT'),
             ('wc_order_9_teil_de', 120.00, 120.00, str(zweite), 'DE', 'DE')],
        )
        await db.commit()

        # Direkt über den Paketmusterfrau: die zwei Einnahmen in die Schweiz sind nicht eingeordnet, die
        # Paketsperre würde die Übergabe sonst vor dem Zählen anhalten. Berechnet wird sie trotzdem.
        from app.repositories.tax_package_bundle_repo import build_tax_package_bundle
        try:
            paket = await build_tax_package_bundle(
                db, package_type='de_paket', period_year=2026, period_kind='monat',
                period_index=1, confirmed=True, sperre_uebergehen=True)
        finally:
            await db.close()
        return {'fehlend': paket.missing_count, 'enthalten': paket.included_count,
                'belege_fehlend': paket.missing_receipt_count,
                'abdeckung': paket.receipt_coverage_status}

    gemeinsam, eigene = await fehlend(False), await fehlend(True)
    assert gemeinsam and gemeinsam == eigene


@pytest.mark.asyncio
async def test_tax_package_bundle_does_not_link_ambiguous_receipt_candidates(tmp_path):
    db = await _setup_db()
    receipt_root = tmp_path / 'Belegarchiv'
    first = receipt_root / '2026' / '20260115_EK_ACME_ER-1_23,80EUR.pdf'
    second = receipt_root / '2026' / 'copy' / '20260115_EK_ACME_ER-1_23,80EUR.pdf'
    first.parent.mkdir(parents=True)
    second.parent.mkdir(parents=True)
    first.write_bytes(b'%PDF-1.4\nfirst\n')
    second.write_bytes(b'%PDF-1.4\nsecond\n')
    await set_credentials(db, 'receipt_upload', {'local_receipt_database_path': str(receipt_root)})
    await db.execute(
        """
        UPDATE belegtransaktion
        SET beleg_classification = 'rechnungseingang', beleg_path = NULL
        WHERE id = 'er-1'
        """
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'monat',
                'period_index': 1,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.headers['x-fynestra-receipt-coverage-status'] == 'unvollstaendig'
    assert response.headers['x-fynestra-missing-receipts'] == '1'
    row = await (await db.execute("SELECT beleg_path FROM belegtransaktion WHERE id = 'er-1'")).fetchone()
    assert row['beleg_path'] is None
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    manifest_name = next(name for name in archive.namelist() if name.endswith('FYNESTRA_Belegablage_Manifest.csv'))
    manifest = archive.read(manifest_name).decode('utf-8-sig')
    assert 'Kein Beleg-Pfad hinterlegt' in manifest
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_bundle_does_not_prefix_match_receipt_identifiers(tmp_path):
    db = await _setup_db()
    receipt_root = tmp_path / 'Belegarchiv'
    wrong_file = receipt_root / '2026' / '20260115_EK_ACME_ER-10_23,80EUR.pdf'
    wrong_file.parent.mkdir(parents=True)
    wrong_file.write_bytes(b'%PDF-1.4\nwrong prefix candidate\n')
    await set_credentials(db, 'receipt_upload', {'local_receipt_database_path': str(receipt_root)})
    await db.execute(
        """
        UPDATE belegtransaktion
        SET beleg_classification = 'rechnungseingang', beleg_path = NULL
        WHERE id = 'er-1'
        """
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'monat',
                'period_index': 1,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.headers['x-fynestra-receipt-coverage-status'] == 'unvollstaendig'
    row = await (await db.execute("SELECT beleg_path FROM belegtransaktion WHERE id = 'er-1'")).fetchone()
    assert row['beleg_path'] is None
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert all(not name.endswith(wrong_file.name) for name in archive.namelist())
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_bundle_does_not_assign_one_receipt_to_two_transactions(tmp_path):
    db = await _setup_db()
    receipt_root = tmp_path / 'Belegarchiv'
    receipt_file = receipt_root / '2026' / '20260115_EK_ACME_ER-1_23,80EUR.pdf'
    receipt_file.parent.mkdir(parents=True)
    receipt_file.write_bytes(b'%PDF-1.4\nsingle contested receipt\n')
    await set_credentials(db, 'receipt_upload', {'local_receipt_database_path': str(receipt_root)})
    await db.execute(
        """
        UPDATE belegtransaktion
        SET beleg_classification = 'rechnungseingang', beleg_path = NULL
        WHERE id = 'er-1'
        """
    )
    await db.execute(
        """
        INSERT INTO belegtransaktion
          (id, date, type, is_cancelled, tax_rate_id, vendor_id, customer_id, invoice_number,
           netto, brutto, ust_amount, ust_rate, beleg_path, beleg_classification, external_id, source, shipment_origin, description)
        VALUES ('er-dup', '2026-01-15', 'expense', 0, NULL, 'ven-acme', NULL, 'ER-1',
                20.0, 23.8, 3.8, 0.19, NULL, 'rechnungseingang', 'lex-dup', 'datev_import', NULL, 'Duplicate Hosting')
        """
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'monat',
                'period_index': 1,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.headers['x-fynestra-receipt-coverage-status'] == 'unvollstaendig'
    rows = await (await db.execute(
        "SELECT id, beleg_path FROM belegtransaktion WHERE id IN ('er-1', 'er-dup') ORDER BY id"
    )).fetchall()
    assert [(row['id'], row['beleg_path']) for row in rows] == [('er-1', None), ('er-dup', None)]
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_quarter_csvs_use_linked_receipt_path(tmp_path):
    db = await _setup_db()
    receipt_root = tmp_path / 'Belegarchiv'
    receipt_file = receipt_root / '2026' / '20260115_EK_ACME_ER-1_23,80EUR.pdf'
    receipt_file.parent.mkdir(parents=True)
    receipt_file.write_bytes(b'%PDF-1.4\nquarter receipt\n')
    await set_credentials(db, 'receipt_upload', {'local_receipt_database_path': str(receipt_root)})
    await db.execute(
        """
        UPDATE belegtransaktion
        SET beleg_classification = 'rechnungseingang', beleg_path = NULL
        WHERE id = 'er-1'
        """
    )
    await db.commit()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'quartal',
                'period_index': 1,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    row = await (await db.execute("SELECT beleg_path FROM belegtransaktion WHERE id = 'er-1'")).fetchone()
    assert row['beleg_path'] == '2026/20260115_EK_ACME_ER-1_23,80EUR.pdf'
    folder = response.headers['x-fynestra-tax-package-folder']
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    csv_name = f'{folder}/02_Eingangsrechnungen/2026-Q1_02_Eingangsrechnungen_Vorsteuer.csv'
    assert csv_name in archive.namelist()
    csv_text = archive.read(csv_name).decode('utf-8-sig')
    assert '2026/20260115_EK_ACME_ER-1_23,80EUR.pdf' in csv_text
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_de_bundle_embeds_payout_csv_byte_identisch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    # Steuerpaket-Roadmap Slice 4: Stripe-/PayPal-Rohdaten-CSV werden roh (byte-identisch)
    # ins DE-Monatspaket eingebettet - keine Formel-Sanitisierung/BOM wie bei FYNESTRA-CSVs.
    monkeypatch.setattr(payout_csv_source, 'PAYOUT_CSV_DIR', tmp_path)
    stripe_bytes = 'Datum;Betrag;Beschreibung\r\n2026-01-05;100,00;Auszahlung Mustermann\r\n'.encode('utf-8')
    paypal_bytes = 'Datum;Betrag\r\n2026-01-10;42,50\r\n'.encode('utf-8')
    (tmp_path / 'stripe_2026-01.csv').write_bytes(stripe_bytes)
    (tmp_path / 'paypal_2026-01.csv').write_bytes(paypal_bytes)

    db = await _setup_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'monat',
                'period_index': 1,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    folder = response.headers['x-fynestra-tax-package-folder']
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = set(archive.namelist())

    stripe_arc = f'{folder}/Kontoauszüge/DE_Stripe_2026-01_Kontobewegungen.csv'
    paypal_arc = f'{folder}/Kontoauszüge/DE_PayPal_2026-01_Kontobewegungen.csv'
    assert stripe_arc in names
    assert paypal_arc in names
    assert archive.read(stripe_arc) == stripe_bytes
    assert archive.read(paypal_arc) == paypal_bytes

    manifest_name = f'{folder}/Sonstige/2026-01_FYNESTRA_Zahlungskanal_CSV_Manifest.csv'
    assert manifest_name in names
    manifest_rows = list(csv.reader(io.StringIO(archive.read(manifest_name).decode('utf-8-sig')), delimiter=';'))
    assert ['Stripe', '2026-01', 'stripe_2026-01.csv', 'enthalten', ''] in manifest_rows
    assert ['PayPal', '2026-01', 'paypal_2026-01.csv', 'enthalten', ''] in manifest_rows
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_de_bundle_reports_missing_payout_csv_without_blocking(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    # Ordner ist gemountet, enthält aber keine CSV für den Zielmonat - Paketbau darf NICHT
    # blockieren, die Lücke darf aber auch NIE verschwiegen werden (Fachregel Slice 4).
    monkeypatch.setattr(payout_csv_source, 'PAYOUT_CSV_DIR', tmp_path)
    db = await _setup_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'monat',
                'period_index': 2,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    folder = response.headers['x-fynestra-tax-package-folder']
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = set(archive.namelist())
    assert not any(name.startswith(f'{folder}/Kontoauszüge/DE_Stripe_2026-02_Kontobewegungen') for name in names)
    manifest_name = f'{folder}/Sonstige/2026-02_FYNESTRA_Zahlungskanal_CSV_Manifest.csv'
    assert manifest_name in names
    manifest_text = archive.read(manifest_name).decode('utf-8-sig')
    assert 'Stripe-CSV für 2026-02 fehlt - prüfen: Kanal bewegungslos oder Export vergessen.' in manifest_text
    assert 'PayPal-CSV für 2026-02 fehlt - prüfen: Kanal bewegungslos oder Export vergessen.' in manifest_text
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_de_bundle_reports_collective_issue_when_mount_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    # Kompletter Google-Drive-Mount fehlt - definierter Fehlerzustand statt 500/Crash, Sammel-
    # Hinweis für beide Kanäle.
    monkeypatch.setattr(payout_csv_source, 'PAYOUT_CSV_DIR', tmp_path / 'nicht-gemountet')
    db = await _setup_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'monat',
                'period_index': 3,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    folder = response.headers['x-fynestra-tax-package-folder']
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    manifest_name = f'{folder}/Sonstige/2026-03_FYNESTRA_Zahlungskanal_CSV_Manifest.csv'
    manifest_text = archive.read(manifest_name).decode('utf-8-sig')
    assert 'nicht prüfbar' in manifest_text
    assert 'Rohdaten-Ordner nicht gefunden' in manifest_text
    manifest_rows = list(csv.reader(io.StringIO(manifest_text), delimiter=';'))
    # Status-Spalte differenziert 'nicht_pruefbar' vom normalen 'fehlt' - nichts maskiert.
    assert all(row[3] == 'nicht_pruefbar' for row in manifest_rows[1:])
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_de_bundle_handles_payout_csv_read_error_without_500(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    # Lesefehler NACH erfolgreichem Open (z.B. Cloud-Sync-I/O-Fehler) darf den Bundle-Endpoint
    # nie mit 500 ohne Manifest enden lassen - Codex-Review-Fix.
    monkeypatch.setattr(payout_csv_source, 'PAYOUT_CSV_DIR', tmp_path)
    (tmp_path / 'stripe_2026-04.csv').write_text('a;b\r\n1;2\r\n', encoding='utf-8')
    original_regular_reader = payout_csv_source.regular_reader

    class _BoomFile:
        def __init__(self, real_fh):
            self._real = real_fh

        def read(self):
            raise OSError('Simulierter Cloud-I/O-Fehler')

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            self._real.close()
            return False

    def boom_regular_reader(fd):
        fh, st = original_regular_reader(fd)
        return _BoomFile(fh), st

    monkeypatch.setattr(payout_csv_source, 'regular_reader', boom_regular_reader)
    db = await _setup_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'monat',
                'period_index': 4,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    folder = response.headers['x-fynestra-tax-package-folder']
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = set(archive.namelist())
    assert not any(name.startswith(f'{folder}/Kontoauszüge/DE_Stripe_2026-04_Kontobewegungen') for name in names)
    manifest_name = f'{folder}/Sonstige/2026-04_FYNESTRA_Zahlungskanal_CSV_Manifest.csv'
    manifest_rows = list(csv.reader(io.StringIO(archive.read(manifest_name).decode('utf-8-sig')), delimiter=';'))
    stripe_row = next(row for row in manifest_rows if row and row[0] == 'Stripe' and row[1] == '2026-04')
    assert stripe_row[3] == 'nicht_pruefbar'
    assert 'I/O-Fehler' in stripe_row[4]
    await db.close()


@pytest.mark.asyncio
async def test_tax_package_at_bundle_embeds_available_quarter_months_and_flags_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
):
    # AT-Teilverfügbarkeit (Fachregel Slice 4): 2 von 3 Quartalsmonaten vorhanden für
    # Stripe -> beide eingebettet, der fehlende Monat als eigener Manifest-Eintrag. PayPal komplett
    # ohne Datei in diesem Quartal -> alle drei Monate als eigene Einträge 'fehlt'.
    monkeypatch.setattr(payout_csv_source, 'PAYOUT_CSV_DIR', tmp_path)
    stripe_04 = b'x;y\r\n1;2\r\n'
    stripe_05 = b'x;y\r\n3;4\r\n'
    (tmp_path / 'stripe_2026-04.csv').write_bytes(stripe_04)
    (tmp_path / 'stripe_2026-05.csv').write_bytes(stripe_05)

    db = await _setup_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle', json={
                'package_type': 'at_uva',
                'period_year': 2026,
                'period_kind': 'quartal',
                'period_index': 2,
                'confirmed': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    folder = response.headers['x-fynestra-tax-package-folder']
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = set(archive.namelist())

    assert f'{folder}/Kontoauszüge/AT_Stripe_2026-04_Kontobewegungen.csv' in names
    assert f'{folder}/Kontoauszüge/AT_Stripe_2026-05_Kontobewegungen.csv' in names
    assert f'{folder}/Kontoauszüge/AT_Stripe_2026-06_Kontobewegungen.csv' not in names
    assert archive.read(f'{folder}/Kontoauszüge/AT_Stripe_2026-04_Kontobewegungen.csv') == stripe_04
    assert archive.read(f'{folder}/Kontoauszüge/AT_Stripe_2026-05_Kontobewegungen.csv') == stripe_05

    manifest_name = f'{folder}/Sonstige/2026-Q2_FYNESTRA_Zahlungskanal_CSV_Manifest.csv'
    assert manifest_name in names
    manifest_rows = list(csv.reader(io.StringIO(archive.read(manifest_name).decode('utf-8-sig')), delimiter=';'))
    assert ['Stripe', '2026-04', 'stripe_2026-04.csv', 'enthalten', ''] in manifest_rows
    assert ['Stripe', '2026-05', 'stripe_2026-05.csv', 'enthalten', ''] in manifest_rows
    missing_row = next(row for row in manifest_rows if row[:2] == ['Stripe', '2026-06'])
    assert missing_row[3] == 'fehlt'
    assert 'Kanal bewegungslos oder Export vergessen' in missing_row[4]
    paypal_rows = [row for row in manifest_rows if row and row[0] == 'PayPal']
    assert len(paypal_rows) == 3
    assert all(row[3] == 'fehlt' for row in paypal_rows)
    await db.close()


async def _ausgabe_aus_fremdquelle(db: aiosqlite.Connection, beleg_id: str, datum: str) -> None:
    """USt-tragende Ausgabe ohne Belegautorität (source 'vision') - sperrt die Periode als nicht bestimmt."""
    await db.execute(
        "INSERT INTO belegtransaktion (id, date, type, is_cancelled, vendor_id, netto, brutto, "
        "ust_amount, ust_rate, source) VALUES (?, ?, 'expense', 0, 'ven-acme', 100.0, 119.0, 19.0, 0.19, 'vision')",
        (beleg_id, datum),
    )
    await db.commit()


@pytest.mark.asyncio
async def test_classification_liefert_sperrbefund():
    """Das Cockpit liest /tax-report/classification. Die Antwort muss denselben Sperrbefund
    tragen wie die Paketsperre, sonst zeigt das Cockpit "einreichbar", während das Paket
    wegen Fremdquellen-USt gesperrt ist."""
    db = await _setup_db()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            vorher = await client.get('/api/tax-report/classification?year=2026&month=1')
            await _ausgabe_aus_fremdquelle(db, 'er-vision', '2026-01-20')
            nachher = await client.get('/api/tax-report/classification?year=2026&month=1')
            quartal = await client.get('/api/tax-report/classification?year=2026&quarter=1')
            ohne_fenster = await client.get('/api/tax-report/classification')
    finally:
        app.dependency_overrides.clear()
        await db.close()

    assert vorher.status_code == 200, vorher.text[:300]
    assert vorher.json()['sperrbefund']['gesperrt'] is False
    assert vorher.json()['sperrbefund']['zeilen'] == []

    assert nachher.status_code == 200, nachher.text[:300]
    befund = nachher.json()['sperrbefund']
    assert befund['gesperrt'] is True
    assert befund['nicht_bestimmt'] == 1
    assert befund['offen'] == 0
    assert len(befund['zeilen']) == 1
    assert 'Belegautorität' in befund['zeilen'][0]
    # Dieselben Sätze mit fester Art: an ihr, nie am Text, hängt die Behebung im UVA-Tab.
    assert befund['gruende'] == [
        {'art': 'fremdquelle', 'text': befund['zeilen'][0], 'periode': None,
         'in_einnahmen_klaerung': None}]
    assert vorher.json()['sperrbefund']['gruende'] == []
    # Die Vorsteuer-Felder, auf denen die Sperre beruht, gehen in der Antwort nicht mehr verloren.
    vorsteuer = nachher.json()['vorsteuer']
    assert vorsteuer['fremdquelle_ust'] == {'count': 1, 'ust_sum': 19.0}
    assert vorsteuer['quellen_dublette'] == {'count': 0}
    assert vorsteuer['prüfvorbehalt']['count'] == 0
    assert vorsteuer['land_unbekannt']['count'] == 0

    # Quartal: eigenes Fenster [von, bis), dieselbe Sperrregel.
    assert quartal.status_code == 200, quartal.text[:300]
    assert quartal.json()['sperrbefund']['gesperrt'] is True

    # Ohne Fenster (all-time) gibt es keine Periode, für die ein Paket gebaut würde.
    assert ohne_fenster.status_code == 200, ohne_fenster.text[:300]
    assert ohne_fenster.json()['sperrbefund'] is None


@pytest.mark.asyncio
async def test_quartalsexport_schreibt_nichts_wenn_ein_monat_gesperrt(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    """April ist sauber, Juni gesperrt: der Export darf April nicht schon ersetzt haben,
    bevor Juni mit 409 scheitert. Vorhandene Monatsordner bleiben unberührt, und kein
    Monat wird gebaut - der Bau verknüpft Belege und schreibt beleg_path mit Commit."""
    monkeypatch.setattr(tax_package_route.settings, 'app_env', 'live')
    db = await _setup_db()
    await _ausgabe_aus_fremdquelle(db, 'er-vision-juni', '2026-06-18')
    alter_april = tmp_path / '2026-04_April_Steuerpaket_DE_FYNESTRA'
    alter_april.mkdir()
    (alter_april / 'alt.txt').write_text('alt-april', encoding='utf-8')
    monkeypatch.setattr(tax_package_route, 'fynestra_final_drive_base', lambda period_year, country='DE': tmp_path)
    import app.repositories.tax_package_bundle_repo as bundle_repo
    echte_verknüpfung = bundle_repo.link_tax_package_receipts
    verknüpfte_fenster: list = []

    async def verknüpfung_mitschreiben(*args, **kwargs):
        verknüpfte_fenster.append(kwargs.get('window'))
        return await echte_verknüpfung(*args, **kwargs)

    monkeypatch.setattr(bundle_repo, 'link_tax_package_receipts', verknüpfung_mitschreiben)
    beleg_pfade_vorher = await (await db.execute(
        'SELECT id, beleg_path FROM belegtransaktion ORDER BY id')).fetchall()

    async def override_v2_db():
        yield db

    app.dependency_overrides[get_v2_db] = override_v2_db
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url='http://test') as client:
            response = await client.post('/api/tax-package/bundle/drive-sync-export', json={
                'package_type': 'de_paket',
                'period_year': 2026,
                'period_kind': 'quartal',
                'period_index': 2,
                'confirmed': True,
                'drive_upload_confirmed': True,
                'persist_package_ref': True,
            })
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 409, response.text[:300]
    # Nichts archiviert, nichts neu geschrieben: nur der alte April-Ordner liegt da, unverändert.
    assert sorted(p.name for p in tmp_path.iterdir()) == ['2026-04_April_Steuerpaket_DE_FYNESTRA']
    assert sorted(p.name for p in alter_april.iterdir()) == ['alt.txt']
    assert (alter_april / 'alt.txt').read_text(encoding='utf-8') == 'alt-april'
    run = await (await db.execute(
        "SELECT package_ref FROM tax_package_run WHERE package_key = 'de_paket:2026:Q2'"
    )).fetchone()
    assert run is None
    assert verknüpfte_fenster == []
    beleg_pfade_nachher = await (await db.execute(
        'SELECT id, beleg_path FROM belegtransaktion ORDER BY id')).fetchall()
    assert [tuple(r) for r in beleg_pfade_nachher] == [tuple(r) for r in beleg_pfade_vorher]
    await db.close()


def test_oss_kennung_ohne_profil_bleibt_unbestimmt():
    row = _bankzeile('Bundeskasse Musterstadt', 'DE/DE111222333/Q1.2026 Kassenzeichen 900000000001', 145.00)
    assert _ust_finanzamt_outflow(row) is False
    assert _ust_finanzamt_outflow(row, profile={'ust_idnr': '', 'oss_kassenzeichen': None}) is False
    assert _ust_finanzamt_outflow(row, profile={'oss_kassenzeichen': '900000000001'}) is True


def test_mail_ohne_stammdaten_verwendet_neutrale_platzhalter():
    text = _monolith_monthly_email_text(2026, 6, {}, [], 0.0, [], [])
    assert 'USt-ID: nicht hinterlegt' in text
    assert 'Steuernr. nicht hinterlegt' in text
    assert 'Max Mustermann' not in text
    assert 'Beispiel' not in text


@pytest.mark.asyncio
async def test_vorschau_und_bundle_rechnen_mit_demselben_firmenprofil(monkeypatch):
    from app.api.routes import steuerpaket
    from app.repositories import tax_package_bundle_repo as bundle
    from app.repositories.company_profile_repo import fetch_company_profile
    from app.core.database import _run_migrations
    from app.repositories.company_profile_repo import update_company_profile
    db = await aiosqlite.connect(':memory:')
    db.row_factory = aiosqlite.Row
    await _run_migrations(db)
    await update_company_profile(db, {'company_name': 'Musterbetrieb', 'oss_kassenzeichen': '900000000001'})
    await db.executescript("""
        INSERT INTO customer (id, name, land) VALUES ('musterkunde', 'Musterkunde', 'DE');
        INSERT INTO belegtransaktion (id, type, customer_id, date, month, year, netto, brutto, ust_amount, ust_rate)
            VALUES ('beleg-test', 'income', 'musterkunde', '2026-01-15', 1, 2026, 100, 119, 19, 0.19);
        INSERT INTO bank_transaction (id, date, month, year, counterparty, purpose, amount, direction)
            VALUES ('oss-test', '2026-01-20', 1, 2026, 'Bundeskasse', '900000000001', 75.0, 'outflow');
    """)
    profile = await fetch_company_profile(db)
    observed = {}
    original = bundle._apply_ust_fa_to_euer
    def observe(weg):
        def apply(output, rows, profile=None):
            result = original(output, rows, profile=profile)
            observed[weg] = (profile, result['betriebsausgaben'] - output['betriebsausgaben'],
                             result['gewinn_euer'] - output['gewinn_euer'])
            return result
        return apply
    monkeypatch.setattr(steuerpaket, '_apply_ust_fa_to_euer', observe('vorschau'))
    monkeypatch.setattr(bundle, '_apply_ust_fa_to_euer', observe('export'))
    async def override():
        yield db
    app.dependency_overrides[get_v2_db] = override
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
            response = await client.get('/api/steuerpaket/preview?zeitraum=2026-01')
            assert response.status_code == 200, response.text
        await bundle.build_tax_package_bundle(db, package_type='de_paket', period_year=2026,
            period_kind='monat', period_index=1, confirmed=True, sperre_uebergehen=True)
        assert observed['vorschau'] == observed['export'] == (profile, 75.0, -75.0)
    finally:
        app.dependency_overrides.pop(get_v2_db, None)
        await db.close()
