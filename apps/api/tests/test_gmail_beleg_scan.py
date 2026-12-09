"""Tests fuer gmail_beleg_scan: reine Engine-Logik (MIME-Parse, Hit-Bau, Klassifikation).

IMAP-Netzwerk (scan_gmail_period) ist bewusst nicht hier - das ist Integration. Hier nur die
deterministische, testbare Kernlogik mit synthetischen MIME-Bytes + In-Memory-DB.
"""
import json
from email.message import EmailMessage
from pathlib import Path

import aiosqlite
import pytest

from app.repositories import gmail_scan_repo as scan_repo
from app.services import gmail_beleg_scan as scan
from app.services.gmail_beleg_naming import BelegTyp

_MIGRATION = Path(__file__).resolve().parents[1] / 'migrations' / '081_gmail_beleg_scan.sql'


async def _db():
    db = await aiosqlite.connect(':memory:')
    await db.executescript(_MIGRATION.read_text(encoding='utf-8'))
    await db.commit()
    return db


def _mail_mit_pdf(subject='Ihre Rechnung', frm='billing@absender01.example.com',
                  pdf_name='invoice.pdf', pdf_bytes=b'%PDF-1.4 fake', mit_logo=True) -> bytes:
    m = EmailMessage()
    m['Subject'] = subject
    m['From'] = frm
    m['Date'] = 'Fri, 10 Apr 2026 08:30:00 +0000'
    m['Message-ID'] = '<abc123@mail>'
    m.set_content('Rechnung im Anhang.')
    m.add_attachment(pdf_bytes, maintype='application', subtype='pdf', filename=pdf_name)
    if mit_logo:
        m.add_attachment(b'\x89PNG fake', maintype='image', subtype='png', filename='logo.png')
    return m.as_bytes()


def test_extract_pdf_attachments_nur_pdf():
    raw = _mail_mit_pdf()
    atts = scan.extract_pdf_attachments(raw)
    assert len(atts) == 1                      # Logo-PNG ignoriert
    assert atts[0][0] == 'invoice.pdf'
    assert atts[0][1].startswith(b'%PDF')


def test_message_meta():
    mid, subj, frm, mdate = scan.message_meta(_mail_mit_pdf())
    assert mid == '<abc123@mail>' and subj == 'Ihre Rechnung'
    assert 'absender01.example.com' in frm and mdate == '2026-04-10'


def test_extract_pdf_attachments_ignoriert_inline():
    # Inline-PDF (Content-Disposition: inline) wird NICHT als Anhang gewertet, nur der echte.
    raw = (
        b'From: x@y\r\nSubject: t\r\nMIME-Version: 1.0\r\n'
        b'Content-Type: multipart/mixed; boundary="B"\r\n\r\n'
        b'--B\r\nContent-Type: application/pdf\r\nContent-Disposition: inline; filename="inline.pdf"\r\n\r\n%PDF-inline\r\n'
        b'--B\r\nContent-Type: application/pdf\r\nContent-Disposition: attachment; filename="real.pdf"\r\n\r\n%PDF-real\r\n'
        b'--B--\r\n'
    )
    atts = scan.extract_pdf_attachments(raw)
    assert [a[0] for a in atts] == ['real.pdf']


def test_klassifiziere_aus_mail(monkeypatch, tmp_path):
    monkeypatch.delenv('FYNESTRA_RULES_FILE', raising=False)
    assert scan.klassifiziere_aus_mail('info@absender06.example.com', 'rechnung.pdf') is BelegTyp.EK
    rules = tmp_path / 'rules.json'
    rules.write_text(json.dumps({'own_domains': ['absender06.example.com', 'absender03.example.com']}))
    monkeypatch.setenv('FYNESTRA_RULES_FILE', str(rules))
    assert scan.klassifiziere_aus_mail('billing@absender01.example.com', 'invoice.pdf') is BelegTyp.EK
    assert scan.klassifiziere_aus_mail('info@absender06.example.com', 'rechnung.pdf') is BelegTyp.AR
    assert scan.klassifiziere_aus_mail('x@absender12.example.com', 'Eigenbeleg_Amazon_EB-2026-021.pdf') is BelegTyp.EB
    # Self-Billing/Gutschrift/Payout mehrdeutig -> None (manuell, kein EK-Raten)
    assert scan.klassifiziere_aus_mail('noreply@absender11.example.com', 'doc.pdf', 'Self-Billing Invoice') is None
    assert scan.klassifiziere_aus_mail('pay@absender08.example.com', 'payout.pdf', 'Your payout') is None
    # Eigene Domain im Display-Namen, aber externer Absender -> EK (kein AR-Fehlrouting)
    assert scan.klassifiziere_aus_mail('"Invoice for Beispiel" <billing@absender09.example.com>', 'inv.pdf') is BelegTyp.EK
    assert scan.klassifiziere_aus_mail('buchhaltung@absender03.example.com', 'ar.pdf') is BelegTyp.AR


def test_build_hit_offline_neu_mit_pdf_text():
    text = 'Anthropic\nRechnungsdatum: 10.04.2026\nRechnungsbetrag: 50,00 EUR\n'
    hit = scan.build_hit_offline(
        gmail_message_id='<m1@x>', attachment_idx=0, attachment_name='invoice.pdf',
        betreff='Rechnung', absender='billing@absender01.example.com', mail_datum='2026-04-10',
        pdf_bytes=b'x', pdf_text_fn=lambda _: text,
    )
    assert hit.status == 'neu' and hit.beleg_typ == 'EK'
    assert hit.rechnungsdatum == '2026-04-10' and hit.betrag == 50.00
    assert hit.vorschlag_dateiname == '20260410_EK_Anthropic_50,00EUR.pdf'


def test_build_hit_offline_manuell_ohne_datum():
    hit = scan.build_hit_offline(
        gmail_message_id='<m2@x>', attachment_idx=0, attachment_name='beleg.pdf',
        betreff='Beleg', absender='shop@example.com', mail_datum='2026-04-10',
        pdf_bytes=b'x', pdf_text_fn=lambda _: 'kein datum, kein betrag',
    )
    assert hit.status == 'manuell' and hit.vorschlag_dateiname is None


def test_build_hit_offline_self_billing_trotz_datum_manuell():
    hit = scan.build_hit_offline(
        gmail_message_id='<m4@x>', attachment_idx=0, attachment_name='doc.pdf',
        betreff='WooCommerce Self-Billing Invoice', absender='noreply@absender11.example.com',
        mail_datum='2026-04-10', pdf_bytes=b'x',
        pdf_text_fn=lambda _: 'Rechnungsdatum: 10.04.2026\nGesamt: 100,00 EUR',
    )
    # Datum vorhanden, aber Richtung mehrdeutig -> manuell, kein EK-Vorschlag,
    # ABER Rechnungsdatum bleibt erhalten (fuer den Perioden-Post-Filter).
    assert hit.status == 'manuell' and hit.beleg_typ is None and hit.vorschlag_dateiname is None
    assert hit.rechnungsdatum == '2026-04-10'


@pytest.mark.asyncio
async def test_mark_dubletten_setzt_status():
    db = await _db()
    await scan_repo.record_processed(db, gmail_message_id='<m3@x>', attachment_idx=0, status='verarbeitet')
    neu = scan.build_hit_offline(
        gmail_message_id='<m3@x>', attachment_idx=0, attachment_name='invoice.pdf',
        betreff='Rechnung', absender='billing@absender01.example.com', mail_datum='2026-04-10',
        pdf_bytes=b'x', pdf_text_fn=lambda _: 'Rechnungsdatum: 10.04.2026\nGesamt: 50,00 EUR',
    )
    frisch = scan.build_hit_offline(
        gmail_message_id='<m9@x>', attachment_idx=0, attachment_name='invoice.pdf',
        betreff='Rechnung', absender='billing@absender01.example.com', mail_datum='2026-04-10',
        pdf_bytes=b'x', pdf_text_fn=lambda _: 'Rechnungsdatum: 10.04.2026\nGesamt: 50,00 EUR',
    )
    # Bereits verarbeiteter Beleg, der jetzt 'manuell' klassifiziert -> trotzdem Dublette.
    await scan_repo.record_processed(db, gmail_message_id='<mman@x>', attachment_idx=0, status='verarbeitet')
    manuell_proc = scan.build_hit_offline(
        gmail_message_id='<mman@x>', attachment_idx=0, attachment_name='beleg.pdf',
        betreff='Beleg', absender='shop@example.com', mail_datum='2026-04-10',
        pdf_bytes=b'x', pdf_text_fn=lambda _: 'kein datum',
    )
    assert manuell_proc.status == 'manuell'
    await scan.mark_dubletten(db, [neu, frisch, manuell_proc])
    assert neu.status == 'dublette' and neu.vorschlag_dateiname is None
    assert frisch.status == 'neu' and frisch.vorschlag_dateiname is not None
    assert manuell_proc.status == 'dublette'   # processed schlaegt manuell
    await db.close()
