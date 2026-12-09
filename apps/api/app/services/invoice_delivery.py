from __future__ import annotations

import base64
import io
import re
from dataclasses import dataclass
from email.message import EmailMessage
from typing import Optional

from app.repositories.customer_repo import CustomerResult
from app.repositories.invoice_repo import InvoiceDetail


@dataclass
class PaymentOption:
    kind: str
    label: str
    subtitle: str
    payload: Optional[str]
    url: Optional[str]
    enabled: bool
    warning: Optional[str] = None


def invoice_number(invoice: InvoiceDetail) -> str:
    return invoice.invoice_number or invoice.id


def safe_invoice_filename(invoice: InvoiceDetail, suffix: str) -> str:
    safe_nr = re.sub(r'[^\w.\-]', '_', invoice_number(invoice))
    safe_date = re.sub(r'[^\w.\-]', '_', invoice.date or 'ohne-datum')
    return f'Rechnung_{safe_nr}_{safe_date}.{suffix}'


def safe_einvoice_filename(invoice: InvoiceDetail) -> str:
    safe_nr = re.sub(r'[^\w.\-]', '_', invoice_number(invoice))
    return f'E-Rechnung_{safe_nr}.xml'


def _seller_name(profile: dict | None) -> str:
    if not profile:
        return 'FYNESTRA'
    return (
        profile.get('company_name')
        or profile.get('inhaber')
        or profile.get('email')
        or 'FYNESTRA'
    )


def _clean_paypal_handle(raw: str | None) -> str | None:
    if not raw:
        return None
    value = raw.strip()
    if not value:
        return None
    value = value.replace('https://paypal.me/', '').replace('http://paypal.me/', '')
    value = value.replace('paypal.me/', '').lstrip('@').strip('/')
    return value or None


def paypal_url(profile: dict | None, invoice: InvoiceDetail) -> str | None:
    handle = _clean_paypal_handle((profile or {}).get('paypal_me_handle'))
    if not handle:
        return None
    amount = f'{invoice.brutto:.2f}'
    return f'https://paypal.me/{handle}/{amount}eur'


def epc_qr_payload(profile: dict | None, invoice: InvoiceDetail) -> str | None:
    profile = profile or {}
    iban = (profile.get('iban') or '').replace(' ', '').upper()
    if not iban:
        return None
    bic = (profile.get('bic') or '').replace(' ', '').upper()
    seller = _seller_name(profile)[:70]
    remittance = f'Rechnung {invoice_number(invoice)}'[:140]
    # EPC069-12: Service Tag, Version, Character Set, SCT, BIC, Name, IBAN, Amount,
    # Purpose, Remittance Reference, Remittance Text, Information.
    return '\n'.join([
        'BCD',
        '002',
        '1',
        'SCT',
        bic,
        seller,
        iban,
        f'EUR{invoice.brutto:.2f}',
        '',
        '',
        remittance,
        '',
    ])


def build_payment_options(profile: dict | None, invoice: InvoiceDetail) -> list[PaymentOption]:
    sepa_payload = epc_qr_payload(profile, invoice)
    pp_url = paypal_url(profile, invoice)
    return [
        PaymentOption(
            kind='sepa',
            label='Überweisen per Code',
            subtitle='Ganz bequem Code mit der Banking-App scannen.',
            payload=sepa_payload,
            url=None,
            enabled=sepa_payload is not None,
            warning=None if sepa_payload else 'IBAN fehlt im Firmenprofil.',
        ),
        PaymentOption(
            kind='paypal',
            label='Bezahlen per PayPal',
            subtitle='Ganz bequem Code scannen oder Link verwenden.',
            payload=pp_url,
            url=pp_url,
            enabled=pp_url is not None,
            warning=None if pp_url else 'PayPal.Me-Name fehlt im Firmenprofil.',
        ),
    ]


def _fmt_eur(value: float) -> str:
    return f'{value:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.') + ' EUR'


def _fmt_date(iso: str) -> str:
    try:
        year, month, day = iso.split('-')
        return f'{day}.{month}.{year}'
    except ValueError:
        return iso


def _split_payment_note(notes: str | None) -> tuple[str, str | None]:
    lines = [line.strip() for line in (notes or '').splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        return 'Zahlbar sofort, rein netto', None
    payment_term = lines[0]
    rest = ' '.join(lines[1:]).strip() or None
    return payment_term, rest


def _split_invoice_note_sections(notes: str | None) -> tuple[str, str | None, str | None]:
    lines = [line.strip() for line in (notes or '').splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        return 'Zahlbar sofort, rein netto', None, None
    if lines[0].startswith('Steuerhinweis:'):
        custom_note = ' '.join(lines[1:]).strip() or None
        return 'Zahlbar sofort, rein netto', lines[0], custom_note
    payment_term = lines[0]
    rest = lines[1:]
    tax_note: str | None = None
    if rest and rest[0].startswith('Steuerhinweis:'):
        tax_note = rest[0]
        rest = rest[1:]
    custom_note = ' '.join(rest).strip() or None
    return payment_term, tax_note, custom_note


def _qr_png_bytes(payload: str) -> bytes:
    import qrcode

    img = qrcode.make(payload, border=1)
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    return buf.getvalue()


def _draw_qr_box(canvas, x: float, y: float, width: float, option: PaymentOption) -> None:
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader

    canvas.roundRect(x, y, width, 26 * mm, 3, stroke=1, fill=0)
    canvas.setFont('Helvetica-Bold', 10)
    canvas.drawString(x + 5 * mm, y + 18 * mm, option.label)
    canvas.setFont('Helvetica', 8.5)
    short_hint = 'Mit PayPal-App scannen.' if option.kind == 'paypal' else 'Mit Banking-App scannen.'
    canvas.drawString(x + 5 * mm, y + 12 * mm, short_hint)
    if option.url:
        canvas.setFont('Helvetica', 7)
        canvas.drawString(x + 5 * mm, y + 5 * mm, option.url[:42])
    if option.payload:
        qr = ImageReader(io.BytesIO(_qr_png_bytes(option.payload)))
        canvas.drawImage(qr, x + width - 22 * mm, y + 4 * mm, 18 * mm, 18 * mm, mask='auto')


def build_invoice_pdf(
    invoice: InvoiceDetail,
    profile: dict | None,
    customer: CustomerResult | None,
) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from calendar import monthrange
    from datetime import date, timedelta

    def money(value: float) -> str:
        return _fmt_eur(value).replace(' EUR', '')

    def wrap(text: str, chars: int) -> list[str]:
        words = str(text or '').split()
        lines: list[str] = []
        current: list[str] = []
        for word in words:
            candidate = ' '.join([*current, word])
            if len(candidate) > chars and current:
                lines.append(' '.join(current))
                current = [word]
            else:
                current.append(word)
        if current:
            lines.append(' '.join(current))
        return lines or ['']

    def draw_top(x: float, top: float, text: str, font: str = 'Helvetica', size: float = 9, color='text') -> None:
        if not text:
            return
        if color == 'muted':
            c.setFillColorRGB(0.58, 0.58, 0.58)
        elif color == 'green':
            c.setFillColorRGB(0.12, 0.36, 0.08)
        else:
            c.setFillColorRGB(0.12, 0.13, 0.13)
        c.setFont(font, size)
        c.drawString(x, page_h - top - size, text)

    def draw_right_top(x: float, top: float, text: str, font: str = 'Helvetica', size: float = 9, color='text') -> None:
        if not text:
            return
        if color == 'muted':
            c.setFillColorRGB(0.58, 0.58, 0.58)
        elif color == 'green':
            c.setFillColorRGB(0.12, 0.36, 0.08)
        else:
            c.setFillColorRGB(0.12, 0.13, 0.13)
        c.setFont(font, size)
        c.drawRightString(x, page_h - top - size, text)

    def draw_label_value(x: float, label_top: float, label: str, value: str) -> None:
        draw_top(x, label_top, label.upper(), 'Helvetica', 7.5, 'muted')
        draw_top(x, label_top + 14, value, 'Helvetica-Bold', 9, 'text')

    def vat_percent_label(rate: float) -> str:
        percent = round(rate * 100, 3)
        if percent == 0:
            return '0'
        return str(percent).rstrip('0').rstrip('.').replace('.', ',')

    def date_from_iso(raw: str) -> date | None:
        try:
            return date.fromisoformat((raw or '')[:10])
        except ValueError:
            return None

    def due_date_label(raw: str, payment_term: str) -> str:
        base = date_from_iso(raw)
        if not base:
            return payment_term
        match = re.search(r'(\d+)\s*(?:tage|tag)', payment_term.lower())
        days = int(match.group(1)) if match else (0 if 'sofort' in payment_term.lower() else 14)
        return _fmt_date((base + timedelta(days=days)).isoformat())

    def payment_goal_label(payment_term: str) -> str:
        match = re.search(r'(\d+)\s*(?:tage|tag)', payment_term.lower())
        if match:
            return f'{match.group(1)} Tage netto'
        if 'sofort' in payment_term.lower():
            return 'sofort netto'
        return payment_term.replace('Zahlbar ', '').replace('rein netto', 'netto').strip(' ,')

    def service_period_label() -> str:
        year = int(getattr(invoice, 'year', 0) or 0)
        month = int(getattr(invoice, 'month', 0) or 0)
        if 1 <= month <= 12 and year >= 2000:
            last_day = monthrange(year, month)[1]
            return f'01.{month:02d}. - {last_day:02d}.{month:02d}.{year}'
        return _fmt_date(invoice.date)

    def quantity_label(value: float) -> str:
        return f'{value:g}'

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    page_w, page_h = A4
    left = 36.0
    right = page_w - 36.0

    def wrap_pdf_width(text: str, max_width: float, font: str, size: float) -> list[str]:
        words = str(text or '').split()
        lines: list[str] = []
        current: list[str] = []
        for word in words:
            candidate = ' '.join([*current, word])
            if current and c.stringWidth(candidate, font, size) > max_width:
                lines.append(' '.join(current))
                current = [word]
            else:
                current.append(word)
        if current:
            lines.append(' '.join(current))
        return lines or ['']

    profile = profile or {}
    seller = _seller_name(profile)
    invoice_no = invoice_number(invoice)
    payment_reference = invoice_no if re.match(r'(?i)^R(?:E|G)?(?:\s|[-/])', invoice_no) else f'RE {invoice_no}'
    payment_term, tax_note, custom_note = _split_invoice_note_sections(invoice.notes)
    due_label = due_date_label(invoice.date, payment_term)
    payment_label = payment_goal_label(payment_term)
    contact_line = ' · '.join(
        value for value in [
            profile.get('telefon') and f"Tel. {profile.get('telefon')}",
            profile.get('email'),
        ]
        if value
    )

    c.setTitle(f'{seller} Rechnung {invoice_no}')
    c.setAuthor(seller)

    c.setStrokeColorRGB(0.88, 0.88, 0.88)
    c.setLineWidth(0.6)

    draw_top(left, 28, seller, 'Helvetica-Bold', 12)
    draw_top(left, 46, (profile.get('inhaber') or '')[:80], 'Helvetica', 8.5, 'muted')
    draw_top(left, 66, ' · '.join(
        value for value in [
            profile.get('strasse'),
            f"{profile.get('plz') or ''} {profile.get('ort') or ''}".strip(),
        ]
        if value
    )[:95], 'Helvetica', 8.5, 'muted')
    if contact_line:
        draw_top(left, 80, contact_line[:110], 'Helvetica', 8.5, 'muted')

    draw_right_top(right, 26, 'RECHNUNG', 'Helvetica', 7.5, 'muted')
    draw_right_top(right, 39, invoice_no, 'Helvetica-Bold', 21)
    draw_right_top(right, 65, f'Datum: {_fmt_date(invoice.date)}', 'Helvetica', 8.5, 'muted')
    draw_right_top(right, 79, f'Fällig: {due_label}', 'Helvetica-Bold', 8.5, 'green')

    c.line(left, page_h - 112, right, page_h - 112)

    draw_top(left, 135, 'RECHNUNGSEMPFÄNGER', 'Helvetica', 7.5, 'muted')
    draw_right_top(right, 135, 'LEISTUNGSZEITRAUM', 'Helvetica', 7.5, 'muted')

    addr_top = 153
    customer_lines = [
        customer.display_name or customer.name if customer else invoice.customer_name,
        customer.contact_person if customer and customer.contact_person else None,
        customer.strasse if customer else None,
        f'{customer.plz or ""} {customer.ort or ""}'.strip() if customer else None,
        customer.land if customer and customer.land and customer.land.upper() != 'DE' else None,
    ]
    for idx, line in enumerate([v for v in customer_lines if v]):
        draw_top(left, addr_top + idx * 14, str(line)[:80], 'Helvetica-Bold' if idx == 0 else 'Helvetica', 9.8 if idx == 0 else 9)

    draw_right_top(right, 153, service_period_label(), 'Helvetica-Bold', 9.8)
    if customer and customer.ust_idnr:
        draw_right_top(right, 171, f'USt-IdNr. {customer.ust_idnr}', 'Helvetica', 9)
    if profile.get('st_nr_de'):
        draw_right_top(right, 186, f"Steuer-Nr. {profile.get('st_nr_de')}", 'Helvetica', 9)

    meta_top = 226
    meta_height = 48
    c.setFillColorRGB(0.96, 0.98, 0.97)
    c.setStrokeColorRGB(0.89, 0.92, 0.90)
    c.setLineWidth(0.65)
    c.roundRect(left, page_h - meta_top - meta_height, right - left, meta_height, 8, stroke=1, fill=1)
    meta_cols = [left + 16, left + 138, left + 286, left + 420]
    draw_label_value(meta_cols[0], meta_top + 13, 'Rechnungs-Nr.', invoice_no)
    draw_label_value(meta_cols[1], meta_top + 13, 'Datum', _fmt_date(invoice.date))
    draw_label_value(meta_cols[2], meta_top + 13, 'Zahlungsziel', payment_label)
    draw_label_value(meta_cols[3], meta_top + 13, 'Projektreferenz', invoice.description or '-')

    table_top = 293
    draw_top(left, table_top, '#', 'Helvetica', 7.5, 'muted')
    draw_top(57, table_top, 'LEISTUNG / BESCHREIBUNG', 'Helvetica', 7.5, 'muted')
    draw_right_top(431, table_top, 'MENGE', 'Helvetica', 7.5, 'muted')
    draw_right_top(492, table_top, 'EINZEL EUR', 'Helvetica', 7.5, 'muted')
    draw_right_top(right, table_top, 'GESAMT EUR', 'Helvetica', 7.5, 'muted')
    c.line(left, page_h - 309, right, page_h - 309)

    row_top = 318
    for pos in invoice.positions:
        lines = wrap(pos.description, 70)
        row_height = 34 + max(0, len(lines) - 2) * 10
        if row_top + row_height > 610:
            c.showPage()
            row_top = 72
        draw_top(left, row_top, f'{pos.position_nr:02d}', 'Helvetica', 9)
        draw_top(57, row_top, lines[0][:82], 'Helvetica-Bold', 9)
        for idx, line in enumerate(lines[1:3], start=1):
            draw_top(57, row_top + idx * 15, line[:94], 'Helvetica', 8.25, 'muted')
        draw_right_top(431, row_top, quantity_label(pos.quantity), 'Helvetica', 9)
        draw_right_top(492, row_top, money(pos.unit_price_netto), 'Helvetica', 9)
        draw_right_top(right, row_top, money(pos.total_netto), 'Helvetica-Bold', 9)
        c.line(left, page_h - (row_top + row_height - 6), right, page_h - (row_top + row_height - 6))
        row_top += row_height

    totals_top = row_top + 14
    if totals_top + 96 > 728:
        c.showPage()
        totals_top = 92
    totals_left = 364
    c.line(totals_left, page_h - (totals_top - 12), right, page_h - (totals_top - 12))
    draw_top(totals_left, totals_top, 'Nettobetrag', 'Helvetica', 9, 'muted')
    draw_right_top(right, totals_top, f'{money(invoice.netto)} EUR', 'Helvetica-Bold', 9)
    tax_label = 'Umsatzsteuer'
    if invoice.positions:
        rates = sorted({round(pos.ust_rate * 100, 3) for pos in invoice.positions})
        if len(rates) == 1:
            tax_label = f"zzgl. {vat_percent_label(rates[0] / 100)}% MwSt."
    c.line(totals_left, page_h - (totals_top + 22), right, page_h - (totals_top + 22))
    draw_top(totals_left, totals_top + 22, tax_label, 'Helvetica', 9, 'muted')
    draw_right_top(right, totals_top + 22, f'{money(invoice.ust_amount)} EUR', 'Helvetica-Bold', 9)
    c.line(totals_left, page_h - (totals_top + 48), right, page_h - (totals_top + 48))
    draw_top(totals_left, totals_top + 54, 'Gesamtbetrag', 'Helvetica-Bold', 12)
    draw_right_top(right, totals_top + 54, _fmt_eur(invoice.brutto), 'Helvetica-Bold', 12)

    footer_top = 706
    c.line(left, page_h - (footer_top - 14), right, page_h - (footer_top - 14))
    draw_top(left, footer_top, 'BANKVERBINDUNG', 'Helvetica', 7.5, 'muted')
    draw_top(298, footer_top, 'VERWENDUNGSZWECK', 'Helvetica', 7.5, 'muted')
    draw_top(left, footer_top + 15, f"{seller} · {profile.get('bank_name') or 'FYRST Bank'}", 'Helvetica-Bold', 9)
    if profile.get('iban'):
        draw_top(left, footer_top + 29, f"IBAN {profile.get('iban')}", 'Helvetica', 9)
    if profile.get('bic'):
        draw_top(left, footer_top + 43, f"BIC {profile.get('bic')}", 'Helvetica', 9)
    elif profile.get('account_number'):
        draw_top(left, footer_top + 43, f"Konto {profile.get('account_number')}", 'Helvetica', 9)
    draw_top(298, footer_top + 15, f'{payment_reference} · {invoice.customer_name}'[:70], 'Helvetica-Bold', 9)
    draw_top(298, footer_top + 29, 'Bitte bei Überweisung angeben.', 'Helvetica', 9)
    draw_top(298, footer_top + 43, 'Vielen Dank für Ihr Vertrauen.', 'Helvetica', 9)

    note_top = footer_top + 64
    note_width = right - left
    if tax_note:
        for line in wrap_pdf_width(tax_note, note_width, 'Helvetica', 7.6)[:2]:
            draw_top(left, note_top, line, 'Helvetica', 7.6, 'muted')
            note_top += 11
    if custom_note:
        for line in wrap_pdf_width(custom_note, note_width, 'Helvetica', 7.6)[:1]:
            draw_top(left, note_top, line, 'Helvetica', 7.6, 'muted')
            note_top += 11

    footer = ' · '.join(
        value for value in [
            seller,
            profile.get('inhaber'),
            profile.get('strasse') and f"{profile.get('strasse')}, {profile.get('plz') or ''} {profile.get('ort') or ''}".strip(),
            profile.get('st_nr_de') and f"St-Nr. {profile.get('st_nr_de')}",
        ]
        if value
    )
    company_rule_top = max(812, note_top + 6)
    c.line(left, page_h - company_rule_top, right, page_h - company_rule_top)
    draw_top(left, company_rule_top + 12, footer[:150], 'Helvetica', 7.2, 'muted')
    c.save()
    return buf.getvalue()


def render_mail_template(template: str, invoice: InvoiceDetail, profile: dict | None) -> str:
    values = {
        'invoice_number': invoice_number(invoice),
        'invoice_date': _fmt_date(invoice.date),
        'company_name': _seller_name(profile),
        'amount': _fmt_eur(invoice.brutto),
    }
    result = template
    for key, value in values.items():
        result = result.replace('{' + key + '}', value)
    return result


def default_mail_subject(invoice: InvoiceDetail, profile: dict | None) -> str:
    template = (profile or {}).get('invoice_mail_subject_template') or 'Rechnung {invoice_number} von {company_name}'
    return render_mail_template(template, invoice, profile)


def default_mail_body(invoice: InvoiceDetail, profile: dict | None) -> str:
    template = (profile or {}).get('invoice_mail_body_template') or (
        'Sehr geehrte Damen und Herren,\n\n'
        'im Anhang finden Sie Ihre Rechnung {invoice_number} vom {invoice_date}.\n\n'
        'Bei Fragen stehen wir Ihnen gerne zur Verfügung.\n\n'
        'Mit freundlichen Grüßen'
    )
    signature = (profile or {}).get('invoice_mail_signature') or (profile or {}).get('inhaber') or _seller_name(profile)
    return render_mail_template(template, invoice, profile).rstrip() + '\n\n' + signature


def build_email_draft(
    invoice: InvoiceDetail,
    profile: dict | None,
    customer: CustomerResult | None,
    to_email: str,
    subject: str,
    body: str,
    pdf_bytes: bytes,
    e_invoice_xml_bytes: bytes | None = None,
    e_invoice_filename: str | None = None,
) -> bytes:
    msg = EmailMessage()
    msg['To'] = to_email
    sender = (profile or {}).get('email')
    if sender:
        msg['From'] = sender
    msg['Subject'] = subject
    msg.set_content(body)
    filename = safe_invoice_filename(invoice, 'pdf')
    msg.add_attachment(pdf_bytes, maintype='application', subtype='pdf', filename=filename)
    if e_invoice_xml_bytes:
        msg.add_attachment(
            e_invoice_xml_bytes,
            maintype='application',
            subtype='xml',
            filename=e_invoice_filename or safe_einvoice_filename(invoice),
        )
    return msg.as_bytes()


def pdf_data_url(pdf_bytes: bytes) -> str:
    return 'data:application/pdf;base64,' + base64.b64encode(pdf_bytes).decode('ascii')
