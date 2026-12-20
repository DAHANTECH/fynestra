"""PDF (Vorlage über RECHNUNG_PDF_SKRIPT) und E-Rechnung (Factur-X EN 16931 mit drafthorse) einer
eigenen Rechnung. Beides entsteht nur aus dem beim Finalisieren gespeicherten dokument_json.

Die PDF wird beim ersten Abruf einmal erzeugt, mit eingebetteter XML archiviert und danach nur noch
ausgeliefert (SHA-256 in eigene_rechnung_dokument). Ein Versand-Entwurf hängt genau diese Datei an
und protokolliert ihren Hash. Gesendet wird nie.

Stornorechnung: im PDF negative Beträge; in der XML eine Gutschrift (TypeCode 381) mit positiven
Beträgen und Verweis auf die Originalrechnung (BT-25), wie EN 16931 es für Korrekturen vorsieht.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import uuid
from datetime import date
from decimal import Decimal
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

import aiosqlite

from app.core.config import settings

_LOCK = asyncio.Lock()
_SKRIPT_ZEITGRENZE = 120

_KATEGORIE = {'inland': 'S', 'igl': 'K', 'ausfuhr': 'G', 'reverse_charge': 'AE'}
_BEFREIUNG = {
    'igl': ('Innergemeinschaftliche Lieferung', 'VATEX-EU-IC'),
    'ausfuhr': ('Ausfuhrlieferung in ein Drittland', 'VATEX-EU-G'),
    'reverse_charge': ('Steuerschuldnerschaft des Leistungsempfängers', 'VATEX-EU-AE'),
}
_EINHEIT = {'stk.': 'H87', 'stk': 'H87', 'stück': 'H87', 'std.': 'HUR', 'std': 'HUR',
            'stunde': 'HUR', 'stunden': 'HUR', 'tag': 'DAY', 'tage': 'DAY', 'monat': 'MON',
            'kg': 'KGM', 'm': 'MTR', 'l': 'LTR', 'pauschal': 'C62'}


class DokumentFehler(Exception):
    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(detail)


def _d(wert) -> Decimal:
    return Decimal(str(wert))


def _datum_de(iso: str) -> str:
    j, m, t = iso.split('-')
    return f'{t}.{m}.{j}'


def sha256(daten: bytes) -> str:
    return hashlib.sha256(daten).hexdigest()


def _betrag(wert) -> Decimal:
    """Betrag in der XML: eine Stornorechnung ist dort eine Gutschrift (381) mit positiven Werten."""
    return abs(_d(wert))


# ---------------------------------------------------------------------------
# E-Rechnung (drafthorse)
# ---------------------------------------------------------------------------

def baue_xml(dok: dict) -> bytes:
    """Factur-X / ZUGFeRD EN 16931 aus dem Rechnungsinhalt. Wirft ValueError bei Schemafehlern."""
    from drafthorse.models.accounting import ApplicableTradeTax
    from drafthorse.models.document import Document
    from drafthorse.models.note import IncludedNote
    from drafthorse.models.party import TaxRegistration
    from drafthorse.models.payment import PaymentMeans, PaymentTerms
    from drafthorse.models.tradelines import LineItem

    storno = dok['art'] == 'storno'
    kategorie = _KATEGORIE[dok['steuerfall']]
    befreiung = _BEFREIUNG.get(dok['steuerfall'])
    verkaeufer, kunde = dok['verkaeufer'], dok['kunde']

    doc = Document()
    doc.context.guideline_parameter.id = 'urn:cen.eu:en16931:2017'
    doc.header.id = dok['nummer']
    doc.header.type_code = '381' if storno else '380'
    doc.header.issue_date_time = date.fromisoformat(dok['rechnungsdatum'])
    hinweise = [t for t in (dok.get('hinweis'), dok.get('notiz')) if t]
    if storno:
        zu = dok['storno_zu']
        hinweise.insert(0, f'Storno zu Rechnung {zu["nummer"]} vom {_datum_de(zu["rechnungsdatum"])}.')
    for text in hinweise:
        note = IncludedNote()
        note.content = text
        doc.header.notes.add(note)

    seller = doc.trade.agreement.seller
    seller.name = verkaeufer['name']
    seller.address.line_one = verkaeufer['strasse']
    seller.address.postcode = verkaeufer['plz']
    seller.address.city_name = verkaeufer['ort']
    seller.address.country_id = verkaeufer['land']
    if verkaeufer.get('ust_idnr'):
        seller.tax_registrations.add(TaxRegistration(id=('VA', verkaeufer['ust_idnr'])))
    if verkaeufer.get('st_nr'):
        seller.tax_registrations.add(TaxRegistration(id=('FC', verkaeufer['st_nr'])))

    buyer = doc.trade.agreement.buyer
    buyer.name = kunde['name']
    buyer.address.line_one = kunde['strasse']
    buyer.address.postcode = kunde['plz']
    buyer.address.city_name = kunde['ort']
    buyer.address.country_id = kunde['land']
    if kunde.get('ust_idnr'):
        buyer.tax_registrations.add(TaxRegistration(id=('VA', kunde['ust_idnr'])))

    # Leistungsdatum (BT-72); bei igL zusätzlich das Lieferland (BT-80, BR-IC-12).
    doc.trade.delivery.event.occurrence = date.fromisoformat(dok['leistungsdatum'])
    if kategorie == 'K':
        doc.trade.delivery.ship_to.name = kunde['name']
        doc.trade.delivery.ship_to.address.country_id = kunde['land']

    settlement = doc.trade.settlement
    waehrung = dok.get('waehrung', 'EUR')
    settlement.currency_code = waehrung
    settlement.payment_reference = dok['nummer']
    if verkaeufer.get('iban') and not storno:
        mittel = PaymentMeans()
        mittel.type_code = '58'
        mittel.payee_account.iban = verkaeufer['iban']
        if verkaeufer.get('name'):
            mittel.payee_account.account_name = verkaeufer.get('inhaber') or verkaeufer['name']
        if verkaeufer.get('bic'):
            mittel.payee_institution.bic = verkaeufer['bic']
        settlement.payment_means.add(mittel)
    bedingung = PaymentTerms()
    if storno:
        bedingung.description = 'Erstattung des Betrags der stornierten Rechnung.'
    else:
        bedingung.description = (f'Zahlbar bis {_datum_de(dok["faellig_am"])} ohne Abzug.'
                                 if dok['zahlungsziel_tage'] else 'Zahlbar sofort ohne Abzug.')
        bedingung.due = date.fromisoformat(dok['faellig_am'])
    settlement.terms.add(bedingung)
    if storno:
        settlement.invoice_referenced_document.issuer_assigned_id = dok['storno_zu']['nummer']
        settlement.invoice_referenced_document.issue_date_time = date.fromisoformat(
            dok['storno_zu']['rechnungsdatum'])

    for pos in dok['positionen']:
        li = LineItem()
        li.document.line_id = str(pos['nr'])
        li.product.name = pos['beschreibung']
        li.agreement.net.amount = _betrag(pos['einzelpreis_netto'])
        einheit = _EINHEIT.get(pos['einheit'].strip().lower(), 'C62')
        li.delivery.billed_quantity = (_d(pos['menge']), einheit)
        li.settlement.trade_tax.type_code = 'VAT'
        li.settlement.trade_tax.category_code = kategorie
        li.settlement.trade_tax.rate_applicable_percent = _d(pos['ust_satz']) * 100
        li.settlement.monetary_summation.total_amount = _betrag(pos['netto'])
        doc.trade.items.add(li)

    for gruppe in dok['gruppen']:
        steuer = ApplicableTradeTax()
        steuer.calculated_amount = _betrag(gruppe['ust'])
        steuer.basis_amount = _betrag(gruppe['netto'])
        steuer.type_code = 'VAT'
        steuer.category_code = kategorie
        if befreiung:
            steuer.exemption_reason, steuer.exemption_reason_code = befreiung
        steuer.rate_applicable_percent = _d(gruppe['ust_satz']) * 100
        settlement.trade_tax.add(steuer)

    summen = dok['summen']
    netto, ust, brutto = (_betrag(summen['netto']), _betrag(summen['ust']), _betrag(summen['brutto']))
    ms = settlement.monetary_summation
    ms.line_total = netto
    ms.charge_total = Decimal('0.00')
    ms.allowance_total = Decimal('0.00')
    ms.tax_basis_total = netto
    ms.tax_total = (ust, waehrung)
    ms.grand_total = brutto
    ms.due_amount = brutto
    return doc.serialize(schema='FACTUR-X_EN16931')


# ---------------------------------------------------------------------------
# PDF über die Vorlage
# ---------------------------------------------------------------------------

def _zahl(wert: str):
    d = _d(wert)
    return int(d) if d == d.to_integral_value() else float(d)


def vorlagen_daten(dok: dict) -> dict:
    """daten.json für die PDF-Vorlage (Stil Precision, `erstelle_rechnung.py`)."""
    v, k = dok['verkaeufer'], dok['kunde']
    storno = dok['art'] == 'storno'
    zeile = v.get('inhaber') or ''
    adresse = f'{v["strasse"]} · {v["plz"]} {v["ort"]}'
    ids = ' · '.join(t for t in (f'USt-IdNr. {v["ust_idnr"]}' if v.get('ust_idnr') else '',
                                  f'St-Nr. {v["st_nr"]}' if v.get('st_nr') else '') if t)
    fuss = ' · '.join(t for t in (v['name'], v.get('inhaber'), f'{v["strasse"]}, {v["plz"]} {v["ort"]}', ids) if t)
    meta = [['Rechnungsdatum', _datum_de(dok['rechnungsdatum'])]]
    if storno:
        zu = dok['storno_zu']
        rechts = {'label': 'Storno zu', 'wert': zu['nummer']}
        meta.append(['Originalrechnung vom', _datum_de(zu['rechnungsdatum'])])
    else:
        rechts = {'label': 'Fällig am', 'wert': _datum_de(dok['faellig_am'])}
    if dok.get('titel'):
        meta.append(['Projektreferenz', dok['titel']])
    hinweise = [t for t in (dok.get('hinweis'), dok.get('notiz')) if t]
    if storno:
        zu = dok['storno_zu']
        hinweise.insert(0, f'Diese Stornorechnung hebt die Rechnung {zu["nummer"]} vom '
                           f'{_datum_de(zu["rechnungsdatum"])} vollständig auf.')
    bank = None
    if v.get('iban') and not storno:
        bank = {'inhaber': v.get('inhaber') or v['name'], 'bank': v.get('bank') or '',
                'iban': v['iban'], 'bic': v.get('bic') or ''}
    return {
        'art': 'storno' if storno else 'rechnung',
        'nummer': dok['nummer'],
        'datum': dok['rechnungsdatum'],
        'leistungsdatum': _datum_de(dok['leistungsdatum']),
        'absender': {'name': v['name'], 'zeile': zeile, 'adresse': adresse, 'mail': v.get('email') or '',
                     'fuss': fuss},
        'empfaenger': {'firma': k['name'], 'name': k.get('zusatz') or '', 'strasse': k['strasse'],
                       'plz_ort': f'{k["plz"]} {k["ort"]}', 'land': k['land'] if k['land'] != 'DE' else '',
                       'ust_id': k.get('ust_idnr') or ''},
        'rechts': rechts,
        'meta': meta,
        'positionen': [{'titel': p['beschreibung'], 'menge': _zahl(p['menge']), 'einheit': p['einheit'],
                        'einzel_netto': float(_d(p['einzelpreis_netto'])),
                        'ust_satz': _zahl(str(_d(p['ust_satz']) * 100))}
                       for p in dok['positionen']],
        'bank': bank,
        'verwendungszweck': dok['nummer'],
        'hinweis': ' '.join(hinweise),
        'summen_soll': {'netto': dok['summen']['netto'], 'steuer': dok['summen']['ust'],
                        'brutto': dok['summen']['brutto']},
    }


def _eur(wert) -> str:
    return f'{_d(wert):,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def _preis(wert) -> str:
    """Einzelpreis mit gespeicherter Genauigkeit (mind. 2, bis 4 Nachkommastellen), damit Menge x Preis
    die gedruckte Zeilensumme nachvollziehbar ergibt; Geldsummen bleiben bei `_eur` auf Cent."""
    d = _d(wert)
    stellen = max(2, min(4, -d.normalize().as_tuple().exponent))
    return f'{d:,.{stellen}f}'.replace(',', 'X').replace('.', ',').replace('X', '.')


def _zahl_de(wert) -> str:
    """Menge oder Steuersatz ohne Nullen am Ende: 100.0 -> 100, 1.50 -> 1,5."""
    d = _d(wert).normalize()
    return f'{d:f}'.replace('.', ',')


def _schriften_registrieren() -> None:
    """Bitstream Vera (mit reportlab ausgeliefert) statt der Standard-14-Schriften: PDF/A-3 verlangt
    eingebettete Schriften, sonst lehnt eine ZUGFeRD-Prüfung die Datei ab."""
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    if 'FyVera' not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont('FyVera', 'Vera.ttf'))
        pdfmetrics.registerFont(TTFont('FyVeraBd', 'VeraBd.ttf'))


def _mit_output_intent(pdf: bytes) -> bytes:
    """sRGB-OutputIntent (PDF/A-3) ergänzen, falls die Quelle keinen hat (eingebaute PDF und Vorlage
    über Chrome nutzen DeviceRGB/DeviceGray); `attach_xml` übernimmt vorhandene OutputIntents."""
    from io import BytesIO
    from PIL import ImageCms
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import (ArrayObject, DictionaryObject, NameObject, NumberObject, StreamObject,
                               TextStringObject)
    writer = PdfWriter(clone_from=PdfReader(BytesIO(pdf)))
    if '/OutputIntents' in writer._root_object:
        return pdf
    profil = StreamObject()
    profil.set_data(ImageCms.ImageCmsProfile(ImageCms.createProfile('sRGB')).tobytes())
    profil[NameObject('/N')] = NumberObject(3)
    intent = DictionaryObject({
        NameObject('/Type'): NameObject('/OutputIntent'), NameObject('/S'): NameObject('/GTS_PDFA1'),
        NameObject('/OutputConditionIdentifier'): TextStringObject('sRGB'),
        NameObject('/Info'): TextStringObject('sRGB IEC61966-2.1'),
        NameObject('/DestOutputProfile'): writer._add_object(profil)})
    writer._root_object[NameObject('/OutputIntents')] = ArrayObject([writer._add_object(intent)])
    aus = BytesIO()
    writer.write(aus)
    return aus.getvalue()


def _mit_dokument_id(pdf: bytes) -> bytes:
    """PDF/A verlangt /ID im Trailer; `attach_xml` (drafthorse mit pypdf) schreibt ihn nicht."""
    from io import BytesIO
    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter(clone_from=PdfReader(BytesIO(pdf)))
    writer.generate_file_identifiers()
    aus = BytesIO()
    writer.write(aus)
    return aus.getvalue()


def _rendere_pdf_eingebaut(dok: dict) -> bytes:
    """Schlichte Rechnung (reportlab) für Installationen ohne eigene Vorlage. Inhalt wie die Vorlage:
    Pflichtangaben § 14 Abs. 4 UStG, Positionen, Netto und USt je Satz, Hinweise. Texte werden
    vollständig umbrochen, bei Platzmangel folgt eine neue Seite (nie über die Fußzeile hinaus)."""
    from io import BytesIO
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfgen import canvas

    _schriften_registrieren()
    v, k = dok['verkaeufer'], dok['kunde']
    storno = dok['art'] == 'storno'
    titel = ('Stornorechnung ' if storno else 'Rechnung ') + dok['nummer']
    puffer = BytesIO()
    c = canvas.Canvas(puffer, pagesize=A4, initialFontName='FyVera')  # keine ungenutzte Helvetica-Ressource
    breite, hoehe = A4
    links, rechts_rand = 20 * mm, breite - 20 * mm
    unten = 25 * mm  # darunter steht nur die Fußzeile
    y = hoehe - 20 * mm
    ids = ' · '.join(t for t in (f'USt-IdNr. {v["ust_idnr"]}' if v.get('ust_idnr') else '',
                                  f'St-Nr. {v["st_nr"]}' if v.get('st_nr') else '') if t)
    fuss = f'{v["name"]} · {v["strasse"]}, {v["plz"]} {v["ort"]} · {ids}'

    def zeile(text, x=links, schrift='FyVera', groesse=9, rechts=False, hoehe_y=None):
        c.setFont(schrift, groesse)
        (c.drawRightString if rechts else c.drawString)(x, y if hoehe_y is None else hoehe_y, str(text))

    def umbruch(text, weite, schrift='FyVera', groesse=9):
        # simpleSplit trennt nur an Leerzeichen; überlange Wörter (URLs, Artikelcodes) zeichenweise teilen.
        zeilen = []
        for teil in simpleSplit(str(text), schrift, groesse, weite) or ['']:
            while len(teil) > 1 and pdfmetrics.stringWidth(teil, schrift, groesse) > weite:
                n = len(teil) - 1
                while n > 1 and pdfmetrics.stringWidth(teil[:n], schrift, groesse) > weite:
                    n -= 1
                zeilen.append(teil[:n])
                teil = teil[n:]
            zeilen.append(teil)
        return zeilen

    def seite_abschliessen():
        for i, teil in enumerate(reversed(umbruch(fuss, rechts_rand - links, groesse=7))):
            zeile(teil, groesse=7, hoehe_y=15 * mm + i * 3.5 * mm)
        c.showPage()

    def platz(benoetigt):
        nonlocal y
        if y - benoetigt >= unten:
            return
        seite_abschliessen()
        y = hoehe - 20 * mm
        zeile(f'{titel} (Fortsetzung)', schrift='FyVeraBd', groesse=10)
        y -= 10 * mm

    # Kopf: Rechnungsnummer rechts, Firmenname links in der Restbreite umbrochen (nie überlappend).
    zeile(titel, x=rechts_rand, schrift='FyVeraBd', groesse=12, rechts=True)
    titel_breite = pdfmetrics.stringWidth(titel, 'FyVeraBd', 12)
    for i, teil in enumerate(umbruch(v['name'], rechts_rand - links - titel_breite - 8 * mm, 'FyVeraBd', 12)):
        if i:
            y -= 5.5 * mm
        zeile(teil, schrift='FyVeraBd', groesse=12)
    for text in (v.get('inhaber'), f'{v["strasse"]}, {v["plz"]} {v["ort"]}', v.get('email')):
        for teil in umbruch(text, rechts_rand - links) if text else []:
            y -= 5 * mm
            zeile(teil)
    y -= 12 * mm
    for text in (k['name'], k.get('zusatz'), k['strasse'], f'{k["plz"]} {k["ort"]}',
                 k['land'] if k['land'] != 'DE' else None,
                 f'USt-IdNr. {k["ust_idnr"]}' if k.get('ust_idnr') else None):
        for teil in umbruch(text, rechts_rand - links) if text else []:
            zeile(teil)
            y -= 5 * mm
    y -= 4 * mm
    zeile(f'Rechnungsdatum {_datum_de(dok["rechnungsdatum"])} · Leistungsdatum {_datum_de(dok["leistungsdatum"])}'
          + ('' if storno else f' · fällig am {_datum_de(dok["faellig_am"])}'))
    for teil in umbruch(f'Projektreferenz: {dok["titel"]}', rechts_rand - links, 'FyVeraBd') if dok.get('titel') else []:
        y -= 5 * mm
        zeile(teil, schrift='FyVeraBd')
    y -= 10 * mm
    breite_von = lambda text, schrift='FyVera': pdfmetrics.stringWidth(text, schrift, 9)  # noqa: E731
    abstand = 4 * mm
    # Spalten aus den tatsächlichen Textbreiten: Betrag rechtsbündig am Rand, davor Menge x Preis,
    # Beschreibung in der Restbreite. Reicht sie nicht (lange Einheit), steht Menge x Preis darunter.
    for p in dok['positionen']:
        betrag = f'{_eur(p["netto"])} EUR'
        detail = (f'{_zahl_de(p["menge"])} {p["einheit"]} x {_preis(p["einzelpreis_netto"])}'
                  f' · USt {_zahl_de(_d(p["ust_satz"]) * 100)} %')
        betrag_links = rechts_rand - breite_von(betrag)
        detail_rechts = betrag_links - abstand
        rest = detail_rechts - breite_von(detail) - abstand - links
        eigene_zeile = rest < 60 * mm
        teile = umbruch(f'{p["nr"]}. {p["beschreibung"]}', (betrag_links - abstand - links) if eigene_zeile else rest)
        details = umbruch(detail, detail_rechts - links - 10 * mm) if eigene_zeile else []
        platz((len(teile) + len(details)) * 4.5 * mm + 1.5 * mm)
        zeile(betrag, x=rechts_rand, rechts=True)
        if not eigene_zeile:
            zeile(detail, x=detail_rechts, rechts=True)
        for teil in teile:
            zeile(teil)
            y -= 4.5 * mm
        for teil in details:
            zeile(teil, x=detail_rechts, rechts=True)
            y -= 4.5 * mm
        y -= 1.5 * mm
    y -= 4 * mm
    summen = [('Nettobetrag', f'{_eur(dok["summen"]["netto"])} EUR', 'FyVera', 5 * mm)]
    summen += [(f'USt {_zahl_de(_d(g["ust_satz"]) * 100)} % auf {_eur(g["netto"])}', f'{_eur(g["ust"])} EUR',
                'FyVera', 5 * mm) for g in dok['gruppen']]
    summen.append(('Gesamtbetrag', f'{_eur(dok["summen"]["brutto"])} EUR', 'FyVeraBd', 6 * mm))
    # Beschriftung startet bei 115 mm, rückt aber nach links, wenn der Betrag breiter ist (nie überlappend).
    label_x = min(115 * mm, *(rechts_rand - breite_von(b, f) - abstand - breite_von(t, f) for t, b, f, _ in summen))
    platz(sum(v for *_, v in summen) + 5 * mm)
    for i, (text, betrag, schrift, vorschub) in enumerate(summen):
        if i:
            y -= vorschub
        zeile(text, x=max(links, label_x), schrift=schrift)
        zeile(betrag, x=rechts_rand, schrift=schrift, rechts=True)
    y -= 12 * mm
    texte = [t for t in (dok.get('hinweis'), dok.get('notiz')) if t]
    if storno:
        zu = dok['storno_zu']
        texte.insert(0, f'Storno zu Rechnung {zu["nummer"]} vom {_datum_de(zu["rechnungsdatum"])}.')
    if v.get('iban') and not storno:
        texte.append(f'Bankverbindung: IBAN {v["iban"]}' + (f' · BIC {v["bic"]}' if v.get('bic') else ''))
    for text in texte:
        for absatz in str(text).splitlines() or ['']:
            for teil in umbruch(absatz, rechts_rand - links):
                platz(5 * mm)
                zeile(teil)
                y -= 5 * mm
    seite_abschliessen()
    c.save()
    return puffer.getvalue()


def _rendere_pdf(dok: dict) -> bytes:
    skript = settings.rechnung_pdf_skript
    if not skript:
        return _rendere_pdf_eingebaut(dok)
    if not Path(skript).is_file():
        raise DokumentFehler(503, 'PDF-Vorlage (RECHNUNG_PDF_SKRIPT) nicht gefunden.')
    with tempfile.TemporaryDirectory(prefix='fynestra-rechnung-') as tmp:
        daten = Path(tmp) / 'daten.json'
        daten.write_text(json.dumps(vorlagen_daten(dok), ensure_ascii=False), encoding='utf-8')
        aus = Path(tmp) / 'aus'
        try:
            lauf = subprocess.run([sys.executable, str(skript), '--daten', str(daten), '--out', str(aus)],
                                  capture_output=True, text=True, timeout=_SKRIPT_ZEITGRENZE)
        except subprocess.TimeoutExpired:
            raise DokumentFehler(503, 'PDF-Vorlage antwortet nicht.') from None
        pdfs = sorted(aus.glob('*.pdf')) if aus.is_dir() else []
        if lauf.returncode != 0 or len(pdfs) != 1:
            grund = (lauf.stderr or lauf.stdout or '').strip().splitlines()[-1:] or ['ohne Ausgabe']
            raise DokumentFehler(503, f'PDF-Vorlage fehlgeschlagen: {grund[0][:300]}')
        return pdfs[0].read_bytes()


def _factur_x(pdf: bytes, xml: bytes, dok: dict) -> bytes:
    from drafthorse.pdf import attach_xml
    titel = ('Stornorechnung' if dok['art'] == 'storno' else 'Rechnung') + f' {dok["nummer"]}'
    return _mit_dokument_id(attach_xml(_mit_output_intent(pdf), xml, level='EN 16931', lang='de-DE', metadata={
        'author': dok['verkaeufer']['name'], 'keywords': 'Factur-X, ZUGFeRD, Rechnung',
        'title': titel, 'subject': f'{titel} vom {_datum_de(dok["rechnungsdatum"])}',
        'creator': 'FYNESTRA', 'producer': 'FYNESTRA'}))


def archiv_ordner() -> Path:
    return settings.data_dir / settings.app_env / 'rechnungen'


async def _gespeichert(db: aiosqlite.Connection, bt_id: str):
    return await (await db.execute(
        'SELECT pdf_datei, pdf_sha256, xml_sha256 FROM eigene_rechnung_dokument WHERE belegtransaktion_id = ?',
        (bt_id,))).fetchone()


def _lies_archiv(row) -> bytes:
    pfad = archiv_ordner() / row['pdf_datei']
    try:
        daten = pfad.read_bytes()
    except OSError:
        raise DokumentFehler(500, 'Archivierte Rechnungs-PDF fehlt.') from None
    if sha256(daten) != row['pdf_sha256']:
        raise DokumentFehler(500, 'Archivierte Rechnungs-PDF weicht vom gespeicherten Hash ab.')
    return daten


async def archiv_pdf(db: aiosqlite.Connection, bt_id: str, dok: dict) -> tuple[bytes, str]:
    """Die archivierte Factur-X-PDF (beim ersten Abruf erzeugt). Rückgabe: (Bytes, SHA-256)."""
    row = await _gespeichert(db, bt_id)
    if row is not None:
        return _lies_archiv(row), row['pdf_sha256']
    async with _LOCK:
        row = await _gespeichert(db, bt_id)
        if row is not None:
            return _lies_archiv(row), row['pdf_sha256']
        try:
            xml = baue_xml(dok)
        except ValueError as exc:
            raise DokumentFehler(422, f'E-Rechnung ungültig: {exc}') from exc
        pdf = await asyncio.to_thread(_rendere_pdf, dok)
        pdf = await asyncio.to_thread(_factur_x, pdf, xml, dok)
        ordner = archiv_ordner()
        ordner.mkdir(parents=True, exist_ok=True)
        name = f'{dok["nummer"]}.pdf'
        tmp = ordner / f'.{name}.{os.getpid()}.{uuid.uuid4().hex}.tmp'
        tmp.write_bytes(pdf)
        hash_pdf = sha256(pdf)
        # Prozessübergreifend (mehrere API-Worker): die SQLite-Schreibsperre entscheidet, wer archiviert.
        # Erneuter Lookup, Veröffentlichen der Datei und Eintrag geschehen unter derselben Sperre; wer
        # verliert, verwirft seine PDF und liefert die archivierte.
        try:
            if db.in_transaction:
                await db.commit()
            await db.execute('BEGIN IMMEDIATE')
            try:
                row = await _gespeichert(db, bt_id)
                if row is None:
                    os.replace(tmp, ordner / name)
                    await db.execute(
                        'INSERT INTO eigene_rechnung_dokument (belegtransaktion_id, pdf_datei, pdf_sha256, xml_sha256)'
                        ' VALUES (?, ?, ?, ?)', (bt_id, name, hash_pdf, sha256(xml)))
                await db.commit()
            except BaseException:
                await db.rollback()
                raise
        finally:
            tmp.unlink(missing_ok=True)
        if row is not None:
            return _lies_archiv(row), row['pdf_sha256']
        return pdf, hash_pdf


# ---------------------------------------------------------------------------
# Versand-Entwurf (.eml), nie Versand
# ---------------------------------------------------------------------------

def _mail_werte(dok: dict) -> dict:
    """Platzhalter wie `invoice_delivery.render_mail_template`, damit die Profilvorlagen gleich wirken."""
    return {'invoice_number': dok['nummer'], 'invoice_date': _datum_de(dok['rechnungsdatum']),
            'company_name': dok['verkaeufer']['name'], 'amount': f'{_eur(dok["summen"]["brutto"])} EUR'}


def _fuelle(vorlage: str, dok: dict) -> str:
    for schluessel, wert in _mail_werte(dok).items():
        vorlage = vorlage.replace('{' + schluessel + '}', wert)
    return vorlage


def standard_betreff(dok: dict, profil: dict | None = None) -> str:
    """Betreff aus `invoice_mail_subject_template` des Profils; die Stornorechnung behält ihren eigenen
    Betreff, weil die Vorlagen für Rechnungen formuliert sind."""
    vorlage = (profil or {}).get('invoice_mail_subject_template')
    if vorlage and dok['art'] != 'storno':
        return _fuelle(vorlage, dok)
    art = 'Stornorechnung' if dok['art'] == 'storno' else 'Rechnung'
    return f'{art} {dok["nummer"]} von {dok["verkaeufer"]["name"]}'


def standard_text(dok: dict, profil: dict | None = None) -> str:
    """Text aus `invoice_mail_body_template` und Signatur aus `invoice_mail_signature` (wie der bisherige
    Rechnungsversand); ohne Vorlage der Standardtext mit Hinweis auf die eingebettete E-Rechnung."""
    profil = profil or {}
    signatur = profil.get('invoice_mail_signature') or dok['verkaeufer'].get('inhaber') or dok['verkaeufer']['name']
    vorlage = profil.get('invoice_mail_body_template')
    if vorlage and dok['art'] != 'storno':
        return _fuelle(vorlage, dok).rstrip() + '\n\n' + signatur
    art = 'Stornorechnung' if dok['art'] == 'storno' else 'Rechnung'
    return (f'Guten Tag,\n\nim Anhang finden Sie unsere {art} {dok["nummer"]} vom '
            f'{_datum_de(dok["rechnungsdatum"])} als PDF mit eingebetteter E-Rechnung (ZUGFeRD).\n\n'
            f'Mit freundlichen Grüßen\n{signatur}')


def dateiname(dok: dict) -> str:
    return f'{"Stornorechnung" if dok["art"] == "storno" else "Rechnung"}_{dok["nummer"]}.pdf'


def baue_eml(dok: dict, *, an: str, betreff: str, text: str, pdf: bytes) -> bytes:
    msg = EmailMessage()
    msg['To'] = an
    if dok['verkaeufer'].get('email'):
        msg['From'] = dok['verkaeufer']['email']
    msg['Subject'] = betreff
    msg['Date'] = formatdate(localtime=True)
    msg['Message-ID'] = make_msgid(domain='fynestra.local')
    msg['X-Unsent'] = '1'   # Mailprogramme öffnen die Datei als Entwurf
    msg.set_content(text)
    msg.add_attachment(pdf, maintype='application', subtype='pdf', filename=dateiname(dok))
    return msg.as_bytes()


async def protokolliere_versand(db: aiosqlite.Connection, bt_id: str, *, an: str, betreff: str,
                                pdf_hash: str, eml: bytes) -> None:
    if db.in_transaction:
        await db.commit()
    await db.execute(
        'INSERT INTO eigene_rechnung_versand (belegtransaktion_id, empfaenger, betreff, pdf_sha256, eml_sha256)'
        ' VALUES (?, ?, ?, ?, ?)', (bt_id, an, betreff, pdf_hash, sha256(eml)))
    await db.commit()
