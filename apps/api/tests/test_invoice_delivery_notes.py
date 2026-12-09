from app.services.invoice_delivery import _split_invoice_note_sections


def test_split_invoice_note_sections_handles_leading_tax_notice():
    payment_term, tax_note, custom_note = _split_invoice_note_sections(
        'Steuerhinweis: Reverse-Charge; Steuerschuldnerschaft des Leistungsempfaengers.\n\nDanke.'
    )

    assert payment_term == 'Zahlbar sofort, rein netto'
    assert tax_note == 'Steuerhinweis: Reverse-Charge; Steuerschuldnerschaft des Leistungsempfaengers.'
    assert custom_note == 'Danke.'


def test_split_invoice_note_sections_keeps_payment_term_tax_notice_and_custom_note():
    payment_term, tax_note, custom_note = _split_invoice_note_sections(
        'Zahlbar innerhalb von 14 Tagen\n\nSteuerhinweis: Drittlands-/Exportvorgang.\n\nVielen Dank.'
    )

    assert payment_term == 'Zahlbar innerhalb von 14 Tagen'
    assert tax_note == 'Steuerhinweis: Drittlands-/Exportvorgang.'
    assert custom_note == 'Vielen Dank.'
