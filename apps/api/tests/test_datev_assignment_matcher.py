from app.services.datev_assignment_matcher import build_datev_assignment_match_preview_from_parsed
from app.services.datev_assignment_parser import parse_datev_assignment_csv_bytes


def _parsed_bank(text: str):
    return parse_datev_assignment_csv_bytes(text.encode('utf-8'), filename='kontobewegungen.csv')


def _parsed_receipts(text: str):
    return parse_datev_assignment_csv_bytes(text.encode('utf-8'), filename='belege.csv')


def test_datev_assignment_matcher_builds_confident_manual_assignment():
    bank = _parsed_bank(
        'Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR;Geprüft\n'
        '10.06.2026;Anthropic;Rechnung INV-100 Claude;-119,00;Nein\n'
    )
    receipts = _parsed_receipts(
        'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer;Dokument-ID\n'
        '08.06.2026;Anthropic;Eingangsrechnung;119,00;INV-100;doc-100\n'
    )

    preview = build_datev_assignment_match_preview_from_parsed(bank, receipts)

    assert preview.summary.work_item_count == 1
    assert preview.summary.matched_count == 1
    item = preview.items[0]
    assert item.status == 'zuordnen'
    assert item.confidence >= 80
    assert item.datev_search_term == 'INV-100'
    assert item.receipt_row_key == receipts.receipt_rows[0].row_key
    assert 'keine Buchungen' in preview.note


def test_datev_assignment_matcher_marks_fee_delta_as_review_candidate():
    bank = _parsed_bank(
        'Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR;Geprüft\n'
        '10.06.2026;Stripe Payments;Stripe Auszahlung INV-200;114,70;Nein\n'
    )
    receipts = _parsed_receipts(
        'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer;Dokument-ID\n'
        '09.06.2026;Stripe Payments;Ausgangsrechnung;119,00;INV-200;doc-200\n'
    )

    preview = build_datev_assignment_match_preview_from_parsed(bank, receipts)
    item = preview.items[0]

    assert item.status in {'zuordnen', 'beleg_da'}
    assert item.amount_delta == 4.3
    assert 'Zahlungsgebuehr' in ' '.join(item.reasons)


def test_datev_assignment_matcher_rejects_cross_currency_candidates():
    bank = _parsed_bank(
        'Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR;Währung;Geprüft\n'
        '10.06.2026;Vendor;Rechnung INV-100;-100,00;EUR;Nein\n'
    )
    receipts = _parsed_receipts(
        'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Währung;Belegnummer;Dokument-ID\n'
        '09.06.2026;Vendor;Eingangsrechnung;100,00;USD;INV-100;doc-100\n'
    )

    preview = build_datev_assignment_match_preview_from_parsed(bank, receipts)

    assert preview.items[0].status == 'fehlt'
    assert preview.items[0].receipt_row_key is None


def test_datev_assignment_matcher_demotes_opposite_direction_receipts():
    bank = _parsed_bank(
        'Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR;Geprüft\n'
        '10.06.2026;Anthropic;Rechnung INV-100 Claude;119,00;Nein\n'
    )
    receipts = _parsed_receipts(
        'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer;Dokument-ID\n'
        '08.06.2026;Anthropic;Eingangsrechnung;119,00;INV-100;doc-100\n'
    )

    preview = build_datev_assignment_match_preview_from_parsed(bank, receipts)
    item = preview.items[0]

    assert item.status == 'pruefen'
    assert item.confidence < 60
    assert item.candidates[0].direction_mismatch is True
    assert 'Bankrichtung' in item.note


def test_datev_assignment_matcher_demotes_opposite_direction_receipts_with_app_aliases():
    bank = _parsed_bank(
        'Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR;Geprüft\n'
        '10.06.2026;Anthropic;Rechnung INV-100 Claude;119,00;Nein\n'
    )
    receipts = _parsed_receipts(
        'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer;Dokument-ID\n'
        '08.06.2026;Anthropic;rechnungseingang;119,00;INV-100;doc-100\n'
    )

    preview = build_datev_assignment_match_preview_from_parsed(bank, receipts)
    item = preview.items[0]

    assert item.status == 'pruefen'
    assert item.confidence < 60
    assert item.candidates[0].direction_mismatch is True


def test_datev_assignment_matcher_keeps_ambiguous_candidates_for_review():
    bank = _parsed_bank(
        'Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR;Geprüft\n'
        '10.06.2026;Adobe;Creative Cloud;-50,00;Nein\n'
    )
    receipts = _parsed_receipts(
        'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer;Dokument-ID\n'
        '08.06.2026;Adobe;Eingangsrechnung;50,00;AD-1;doc-1\n'
        '09.06.2026;Adobe;Eingangsrechnung;50,00;AD-2;doc-2\n'
    )

    preview = build_datev_assignment_match_preview_from_parsed(bank, receipts)
    item = preview.items[0]

    assert item.status == 'pruefen'
    assert len(item.candidates) == 2
    assert preview.summary.review_count == 1


def test_datev_assignment_matcher_demotes_all_rows_when_top_receipt_is_reused():
    bank = _parsed_bank(
        'Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR;Geprüft\n'
        '08.06.2026;Anthropic;Claude payment;-119,00;Nein\n'
        '10.06.2026;Anthropic;Rechnung 2026100 Claude;-119,00;Nein\n'
    )
    receipts = _parsed_receipts(
        'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer;Dokument-ID\n'
        '08.06.2026;Anthropic;Eingangsrechnung;119,00;2026100;doc-100\n'
    )

    preview = build_datev_assignment_match_preview_from_parsed(bank, receipts)

    assert [item.status for item in preview.items] == ['pruefen', 'pruefen']
    assert [item.receipt_row_key for item in preview.items] == [receipts.receipt_rows[0].row_key] * 2
    assert preview.summary.review_count == 2


def test_datev_assignment_matcher_ignores_direction_mismatch_for_duplicate_claims():
    bank = _parsed_bank(
        'Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR;Geprüft\n'
        '10.06.2026;Anthropic;Rechnung INV-100 Claude;119,00;Nein\n'
        '10.06.2026;Anthropic;Rechnung INV-100 Claude;-119,00;Nein\n'
    )
    receipts = _parsed_receipts(
        'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer;Dokument-ID\n'
        '08.06.2026;Anthropic;Eingangsrechnung;119,00;INV-100;doc-100\n'
    )

    preview = build_datev_assignment_match_preview_from_parsed(bank, receipts)

    assert [item.status for item in preview.items] == ['pruefen', 'zuordnen']
    assert preview.items[0].candidates[0].direction_mismatch is True
    assert preview.items[1].candidates[0].direction_mismatch is False


def test_datev_assignment_matcher_ignores_direction_mismatch_for_ambiguity():
    bank = _parsed_bank(
        'Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR;Geprüft\n'
        '10.06.2026;Stripe Payments;Payout;-119,00;Nein\n'
    )
    receipts = _parsed_receipts(
        'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer;Dokument-ID\n'
        '10.06.2026;Other Vendor;Eingangsrechnung;119,00;A;doc-a\n'
        '10.06.2026;Stripe Payments;Ausgangsrechnung;119,00;B;doc-b\n'
    )

    preview = build_datev_assignment_match_preview_from_parsed(bank, receipts)
    item = preview.items[0]

    assert item.status == 'beleg_da'
    assert item.receipt_row_key == receipts.receipt_rows[0].row_key
    assert item.candidates[0].direction_mismatch is False
    assert item.candidates[1].direction_mismatch is True


def test_datev_assignment_matcher_preserves_token_candidates_with_common_amounts():
    bank = _parsed_bank(
        'Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR;Geprüft\n'
        '10.06.2026;Target Vendor;Subscription;-10,00;Nein\n'
    )
    distractors = [
        '10.06.2026;Other {0};Eingangsrechnung;10,00;O-{0};doc-o-{0}'.format(index)
        for index in range(200)
    ]
    receipts = _parsed_receipts(
        'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer;Dokument-ID\n'
        + '\n'.join(distractors)
        + '\n'
        + '10.06.2026;Target Vendor;Eingangsrechnung;10,00;T-1;doc-target\n'
    )

    preview = build_datev_assignment_match_preview_from_parsed(bank, receipts)
    item = preview.items[0]

    assert item.status == 'zuordnen'
    assert item.provider_name == 'Target Vendor'
    assert item.receipt_row_key == receipts.receipt_rows[-1].row_key


def test_datev_assignment_matcher_classifies_missing_and_no_receipt_needed_without_faking_matches():
    bank = _parsed_bank(
        'Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR;Geprüft\n'
        '10.06.2026;Unbekannter Anbieter;Keine Rechnung;-49,00;Nein\n'
        '11.06.2026;Kunde GmbH;Zahlungseingang Rechnung 2026-7;119,00;Nein\n'
        '12.06.2026;Privat;Privatentnahme;-20,00;Nein\n'
        '13.06.2026;Bank;Umbuchung Sparkonto;-100,00;Nein\n'
        '14.06.2026;DATEV;Schon geprüft;-10,00;Ja\n'
    )
    receipts = _parsed_receipts(
        'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer;Dokument-ID\n'
        '01.06.2026;Andere GmbH;Eingangsrechnung;9,99;OTHER;doc-other\n'
    )

    preview = build_datev_assignment_match_preview_from_parsed(bank, receipts)

    assert [item.status for item in preview.items] == ['fehlt', 'einnahme', 'privat', 'intern', 'erledigt']
    assert all(item.receipt_row_key is None for item in preview.items)
    assert preview.summary.missing_count == 1
    assert preview.summary.no_receipt_needed_count == 3


def test_datev_assignment_matcher_detects_compound_private_and_internal_keywords():
    bank = _parsed_bank(
        'Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR;Geprüft\n'
        '12.06.2026;Bank;Privatentnahme;-20,00;Nein\n'
        '13.06.2026;Bank;Rückbuchung Kartenzahlung;-10,00;Nein\n'
        '14.06.2026;Bank;Eigenübertrag Sparkonto;-30,00;Nein\n'
    )
    receipts = _parsed_receipts(
        'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer;Dokument-ID\n'
        '12.06.2026;Andere GmbH;Eingangsrechnung;20,00;OTHER-1;doc-other-1\n'
        '13.06.2026;Andere GmbH;Eingangsrechnung;10,00;OTHER-2;doc-other-2\n'
        '14.06.2026;Andere GmbH;Eingangsrechnung;30,00;OTHER-3;doc-other-3\n'
    )

    preview = build_datev_assignment_match_preview_from_parsed(bank, receipts)

    assert [item.status for item in preview.items] == ['privat', 'intern', 'intern']
    assert all(item.receipt_row_key is None for item in preview.items)


def test_datev_assignment_matcher_invalid_bank_rows_become_review_items():
    bank = _parsed_bank(
        'Buchungsdatum;Verwendungszweck;Betrag in EUR\n'
        '32.06.2026;Kaputt;abc\n'
    )
    receipts = _parsed_receipts(
        'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer;Dokument-ID\n'
        '01.06.2026;Andere GmbH;Eingangsrechnung;9,99;OTHER;doc-other\n'
    )

    preview = build_datev_assignment_match_preview_from_parsed(bank, receipts)

    assert preview.items[0].status == 'pruefen'
    assert preview.items[0].receipt_row_key is None
    assert preview.summary.invalid_bank_row_count == 1


def test_datev_assignment_matcher_caps_large_preview_inputs():
    bank_rows = [
        '10.06.2026;Vendor {0};Rechnung INV-{0};-10,00;Nein'.format(index)
        for index in range(501)
    ]
    receipt_rows = [
        '08.06.2026;Vendor {0};Eingangsrechnung;10,00;INV-{0};doc-{0}'.format(index)
        for index in range(1501)
    ]
    bank = _parsed_bank(
        'Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR;Geprüft\n'
        + '\n'.join(bank_rows)
        + '\n'
    )
    receipts = _parsed_receipts(
        'Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer;Dokument-ID\n'
        + '\n'.join(receipt_rows)
        + '\n'
    )

    preview = build_datev_assignment_match_preview_from_parsed(bank, receipts)

    assert preview.summary.total_bank_rows == 501
    assert preview.summary.work_item_count == 500
    assert 'Preview auf die ersten 500 von 501 Zeilen begrenzt' in preview.note
    assert 'ersten 1500 von 1501 gueltigen Belegzeilen' in preview.note


def test_firmenname_und_inhaber_erzeugen_keine_scheintreffer():
    bank = _parsed_bank('Buchungsdatum;Empfängername/Auftraggeber;Verwendungszweck;Betrag in EUR\n'
                        '10.06.2028;Musterwerk Max Mustermann;Dienstleistung;-119,00\n')
    receipts = _parsed_receipts('Belegdatum;Geschäftspartner;Belegtyp;Rechnungsbetrag;Belegnummer\n'
                                '08.06.2028;Musterwerk Max Mustermann;Eingangsrechnung;119,00;X-1\n')
    ohne = build_datev_assignment_match_preview_from_parsed(bank, receipts)
    mit = build_datev_assignment_match_preview_from_parsed(bank, receipts, profile={
        'company_name': 'Musterwerk', 'inhaber': 'Max Mustermann'})
    assert 'Name/Anbieter passt' in ohne.items[0].reasons
    assert 'Name/Anbieter passt' not in mit.items[0].reasons
    assert mit.items[0].confidence < ohne.items[0].confidence
