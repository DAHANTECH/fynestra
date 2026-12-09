import pytest

from app.services.datev_assignment_parser import (
    DatevAssignmentCsvValidationError,
    parse_datev_assignment_csv_bytes,
)


def test_datev_assignment_parser_reads_bank_csv_with_bom_and_german_formats():
    data = (
        '\ufeffBuchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR;Anzahl Belege;Geprüft\n'
        '26.10.25;SHOPIFY PAYMENT;Payout 123;-49,00;0;Nein\n'
        '27.10.2025;Kunde GmbH;Rechnung 2025-7;1.234,56;1;Ja\n'
    ).encode('utf-8')

    parsed = parse_datev_assignment_csv_bytes(data, filename='kontobewegungen_2025.csv')

    assert parsed.kind == 'bank'
    assert parsed.file_sha256
    assert parsed.row_count == 2
    assert parsed.valid_count == 2
    assert parsed.bank_rows[0].booking_date == '2025-10-26'
    assert parsed.bank_rows[0].amount == -49.0
    assert parsed.bank_rows[0].datev_document_count == 0
    assert parsed.bank_rows[0].datev_checked is False
    assert parsed.bank_rows[1].amount == 1234.56
    assert parsed.bank_rows[1].datev_checked is True


def test_datev_assignment_parser_reads_utf16_bom_and_trailing_minus_amounts():
    data = (
        'Buchungsdatum;Verwendungszweck;Betrag in EUR\n'
        '26.10.2025;DATEV-Ausgabe;12,34-\n'
        '27.10.2025;DATEV-Ausgabe;1.234,56-\n'
    ).encode('utf-16')

    parsed = parse_datev_assignment_csv_bytes(data, filename='kontobewegungen_utf16.csv')

    assert parsed.kind == 'bank'
    assert parsed.valid_count == 2
    assert parsed.bank_rows[0].amount == -12.34
    assert parsed.bank_rows[1].amount == -1234.56


def test_datev_assignment_parser_reads_receipt_export_csv():
    data = (
        'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer;Dokument-ID\n'
        '01.06.2026;Anthropic;Eingangsrechnung;20,00;INV-001;doc-1\n'
        '02.06.2026;Kunde GmbH;Ausgangsrechnung;119,00;AR-77;doc-2\n'
    ).encode('cp1252')

    parsed = parse_datev_assignment_csv_bytes(data, filename='belege_2026.csv')

    assert parsed.kind == 'receipts'
    assert parsed.row_count == 2
    assert parsed.valid_count == 2
    assert parsed.receipt_rows[0].document_date == '2026-06-01'
    assert parsed.receipt_rows[0].gross_amount == 20.00
    assert parsed.receipt_rows[0].document_type == 'Eingangsrechnung'
    assert parsed.receipt_rows[0].vendor_name == 'Anthropic'
    assert parsed.receipt_rows[0].invoice_number == 'INV-001'


def test_datev_assignment_parser_prefers_cp1252_for_windows_exports_without_bom():
    text = (
        'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer;Dokument-ID\n'
        '01.06.2026;Beispielbüro GmbH;Eingangsrechnung;20,00;INV-001;doc-1\n'
        'x'
    )
    data = text.encode('cp1252')
    assert len(data) % 2 == 0

    parsed = parse_datev_assignment_csv_bytes(data, filename='belege_windows.csv')

    assert parsed.kind == 'receipts'
    assert parsed.valid_count == 1
    assert parsed.receipt_rows[0].vendor_name == 'Beispielbüro GmbH'


def test_datev_assignment_parser_marks_invalid_rows_without_faking_matches():
    data = (
        'Buchungsdatum;Verwendungszweck;Betrag in EUR\n'
        '32.10.2025;Kaputt;abc\n'
    ).encode('utf-8')

    parsed = parse_datev_assignment_csv_bytes(data, filename='kontoumsaetze.csv')

    assert parsed.kind == 'bank'
    assert parsed.row_count == 1
    assert parsed.valid_count == 0
    assert parsed.error_count == 1
    assert 'Datum ungueltig' in parsed.bank_rows[0].error_message
    assert 'Betrag nicht lesbar' in parsed.bank_rows[0].error_message


def test_datev_assignment_parser_rejects_unknown_csv():
    with pytest.raises(DatevAssignmentCsvValidationError, match='nicht erkannt'):
        parse_datev_assignment_csv_bytes(b'a;b;c\n1;2;3\n', filename='export.csv')


def test_datev_assignment_parser_rejects_missing_required_receipt_columns():
    with pytest.raises(DatevAssignmentCsvValidationError, match='Belegdatum'):
        parse_datev_assignment_csv_bytes(
            b'Belegtyp;Gesch\xc3\xa4ftspartner\nEingangsrechnung;Anthropic\n',
            filename='belege.csv',
        )
