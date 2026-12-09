"""
ZUGFeRD 2.3.1 BASIC XML-Generator (EN 16931).

Erzeugt valides ZUGFeRD-XML fuer eine manuelle Ausgangsrechnung.
Profil: urn:cen.eu:en16931:2017#compliant#urn:factur-x.eu:1p0:basic

Bewusste Annahmen (Felder nicht im Schema gespeichert):
- Zahlungsziel:    Rechnungsdatum + 14 Tage (handelsrechtlicher §286-BGB-Default)
- Zahlungstext:    "Zahlbar innerhalb von 14 Tagen ohne Abzug"
- Mengeneinheit:   "C62" (Stueck/each, UN/ECE Rec. 20) - kein unit-Feld in belegtransaktion_position
- USt-Kategorie:   "S" (Standardsatz), "Z" (Nullsatz), "AE" (Reverse Charge)
                  nach EN 16931 Annex V.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import List, Optional
from xml.sax.saxutils import escape as _xml_escape


# ---------------------------------------------------------------------------
# Daten-Transfer-Objekte (intern; werden aus invoice_repo + company_profile befuellt)
# ---------------------------------------------------------------------------

@dataclass
class ZugferdSeller:
    name: str
    strasse: Optional[str]
    plz: Optional[str]
    ort: Optional[str]
    land: str                # ISO 3166-1 alpha-2, Default "DE"
    ust_idnr: Optional[str]  # schemeID="VA"
    st_nr_de: Optional[str]  # schemeID="FC"


@dataclass
class ZugferdBuyer:
    name: str
    strasse: Optional[str]
    plz: Optional[str]
    ort: Optional[str]
    land: Optional[str]
    ust_idnr: Optional[str]


@dataclass
class ZugferdLine:
    line_id: int
    description: str
    quantity: float
    unit_price_netto: float
    ust_rate: float    # Dezimalform: 0.19 = 19 %
    total_netto: float
    tax_category: Optional[str] = None


@dataclass
class ZugferdInvoice:
    invoice_number: str
    invoice_date: str      # YYYY-MM-DD
    currency: str          # z.B. "EUR"
    netto: float
    ust_amount: float
    brutto: float
    seller: ZugferdSeller
    buyer: ZugferdBuyer
    lines: List[ZugferdLine]
    notes: Optional[str] = None


# ---------------------------------------------------------------------------
# Hilfsfunktionen
# ---------------------------------------------------------------------------

def _e(text) -> str:
    """Wert als XML-sicheren String zurueckgeben."""
    return _xml_escape(str(text)) if text is not None else ''


def _amt(amount: float) -> str:
    return f'{amount:.2f}'


def _amt_el(tag: str, amount: float, currency: str, indent: int = 8) -> str:
    """Erzeugt ein XML-Element mit currencyID-Attribut fuer EN-16931-konforme Geldbetraege."""
    pad = ' ' * indent
    return f'{pad}<{tag} currencyID="{_e(currency)}">{amount:.2f}</{tag}>'


def _pct(rate: float) -> str:
    """Dezimal-Rate als Prozentzahl-String: 0.19 -> '19.00'."""
    return f'{rate * 100:.2f}'


def _yyyymmdd(date_str: str) -> str:
    """YYYY-MM-DD -> YYYYMMDD."""
    return date_str.replace('-', '')


def _due_date_str(invoice_date: str) -> str:
    """Zahlungsziel: Rechnungsdatum + 14 Tage."""
    d = date.fromisoformat(invoice_date)
    return (d + timedelta(days=14)).strftime('%Y%m%d')


def _vat_category(ust_rate: float, tax_category: str | None = None) -> str:
    if tax_category in {'S', 'Z', 'AE', 'E', 'G', 'K', 'O'}:
        return tax_category
    return 'Z' if ust_rate == 0.0 else 'S'


# ---------------------------------------------------------------------------
# XML-Bausteine
# ---------------------------------------------------------------------------

def _line_item_xml(line: ZugferdLine, currency: str) -> str:
    return (
        f'    <ram:IncludedSupplyChainTradeLineItem>\n'
        f'      <ram:AssociatedDocumentLineDocument>\n'
        f'        <ram:LineID>{line.line_id}</ram:LineID>\n'
        f'      </ram:AssociatedDocumentLineDocument>\n'
        f'      <ram:SpecifiedTradeProduct>\n'
        f'        <ram:Name>{_e(line.description)}</ram:Name>\n'
        f'      </ram:SpecifiedTradeProduct>\n'
        f'      <ram:SpecifiedLineTradeAgreement>\n'
        f'        <ram:NetPriceProductTradePrice>\n'
        f'          <ram:ChargeAmount currencyID="{_e(currency)}">{_amt(line.unit_price_netto)}</ram:ChargeAmount>\n'
        f'        </ram:NetPriceProductTradePrice>\n'
        f'      </ram:SpecifiedLineTradeAgreement>\n'
        f'      <ram:SpecifiedLineTradeDelivery>\n'
        f'        <ram:BilledQuantity unitCode="C62">{_amt(line.quantity)}</ram:BilledQuantity>\n'
        f'      </ram:SpecifiedLineTradeDelivery>\n'
        f'      <ram:SpecifiedLineTradeSettlement>\n'
        f'        <ram:ApplicableTradeTax>\n'
        f'          <ram:TypeCode>VAT</ram:TypeCode>\n'
        f'          <ram:CategoryCode>{_vat_category(line.ust_rate, line.tax_category)}</ram:CategoryCode>\n'
        f'          <ram:RateApplicablePercent>{_pct(line.ust_rate)}</ram:RateApplicablePercent>\n'
        f'        </ram:ApplicableTradeTax>\n'
        f'        <ram:SpecifiedTradeSettlementLineMonetarySummation>\n'
        f'          <ram:LineTotalAmount currencyID="{_e(currency)}">{_amt(line.total_netto)}</ram:LineTotalAmount>\n'
        f'        </ram:SpecifiedTradeSettlementLineMonetarySummation>\n'
        f'      </ram:SpecifiedLineTradeSettlement>\n'
        f'    </ram:IncludedSupplyChainTradeLineItem>'
    )


def _seller_xml(seller: ZugferdSeller) -> str:
    parts: List[str] = [f'      <ram:Name>{_e(seller.name)}</ram:Name>']

    addr: List[str] = []
    if seller.strasse:
        addr.append(f'        <ram:LineOne>{_e(seller.strasse)}</ram:LineOne>')
    if seller.plz:
        addr.append(f'        <ram:PostcodeCode>{_e(seller.plz)}</ram:PostcodeCode>')
    if seller.ort:
        addr.append(f'        <ram:CityName>{_e(seller.ort)}</ram:CityName>')
    addr.append(f'        <ram:CountryID>{_e(seller.land or "DE")}</ram:CountryID>')
    parts.append('      <ram:PostalTradeAddress>\n' + '\n'.join(addr) + '\n      </ram:PostalTradeAddress>')

    if seller.ust_idnr:
        parts.append(
            f'      <ram:SpecifiedTaxRegistration>\n'
            f'        <ram:ID schemeID="VA">{_e(seller.ust_idnr)}</ram:ID>\n'
            f'      </ram:SpecifiedTaxRegistration>'
        )
    if seller.st_nr_de:
        parts.append(
            f'      <ram:SpecifiedTaxRegistration>\n'
            f'        <ram:ID schemeID="FC">{_e(seller.st_nr_de)}</ram:ID>\n'
            f'      </ram:SpecifiedTaxRegistration>'
        )

    inner = '\n'.join(parts)
    return f'    <ram:SellerTradeParty>\n{inner}\n    </ram:SellerTradeParty>'


def _buyer_xml(buyer: ZugferdBuyer) -> str:
    parts: List[str] = [f'      <ram:Name>{_e(buyer.name)}</ram:Name>']

    addr: List[str] = []
    if buyer.strasse:
        addr.append(f'        <ram:LineOne>{_e(buyer.strasse)}</ram:LineOne>')
    if buyer.plz:
        addr.append(f'        <ram:PostcodeCode>{_e(buyer.plz)}</ram:PostcodeCode>')
    if buyer.ort:
        addr.append(f'        <ram:CityName>{_e(buyer.ort)}</ram:CityName>')
    if buyer.land:
        addr.append(f'        <ram:CountryID>{_e(buyer.land)}</ram:CountryID>')
    if addr:
        parts.append('      <ram:PostalTradeAddress>\n' + '\n'.join(addr) + '\n      </ram:PostalTradeAddress>')

    if buyer.ust_idnr:
        parts.append(
            f'      <ram:SpecifiedTaxRegistration>\n'
            f'        <ram:ID schemeID="VA">{_e(buyer.ust_idnr)}</ram:ID>\n'
            f'      </ram:SpecifiedTaxRegistration>'
        )

    inner = '\n'.join(parts)
    return f'    <ram:BuyerTradeParty>\n{inner}\n    </ram:BuyerTradeParty>'


def _vat_breakdown_xml(lines: List[ZugferdLine], currency: str) -> str:
    """USt-Aufschluesselung nach Steuersatz (BG-23). Round-each-then-sum."""
    groups: dict[tuple[float, str], List[ZugferdLine]] = defaultdict(list)
    for line in lines:
        groups[(line.ust_rate, _vat_category(line.ust_rate, line.tax_category))].append(line)

    blocks: List[str] = []
    for (rate, category), rate_lines in sorted(groups.items()):
        basis = round(sum(l.total_netto for l in rate_lines), 2)
        ust = round(sum(round(l.total_netto * l.ust_rate, 2) for l in rate_lines), 2)
        c = _e(currency)
        blocks.append(
            f'      <ram:ApplicableTradeTax>\n'
            f'        <ram:CalculatedAmount currencyID="{c}">{_amt(ust)}</ram:CalculatedAmount>\n'
            f'        <ram:TypeCode>VAT</ram:TypeCode>\n'
            f'        <ram:BasisAmount currencyID="{c}">{_amt(basis)}</ram:BasisAmount>\n'
            f'        <ram:CategoryCode>{category}</ram:CategoryCode>\n'
            f'        <ram:RateApplicablePercent>{_pct(rate)}</ram:RateApplicablePercent>\n'
            f'      </ram:ApplicableTradeTax>'
        )
    return '\n'.join(blocks)


# ---------------------------------------------------------------------------
# Haupt-Generator
# ---------------------------------------------------------------------------

def build_zugferd_xml(invoice: ZugferdInvoice) -> bytes:
    """
    Erzeugt ZUGFeRD 2.3.1 BASIC XML als UTF-8-Bytes.
    Wirft ValueError wenn invoice.lines leer ist (BASIC erfordert mind. 1 Zeile).
    """
    if not invoice.lines:
        raise ValueError('ZUGFeRD BASIC erfordert mindestens eine Rechnungsposition.')

    date_str = _yyyymmdd(invoice.invoice_date)
    due_str = _due_date_str(invoice.invoice_date)

    c = invoice.currency
    line_items = '\n'.join(_line_item_xml(l, c) for l in invoice.lines)
    seller_block = _seller_xml(invoice.seller)
    buyer_block = _buyer_xml(invoice.buyer)
    vat_block = _vat_breakdown_xml(invoice.lines, c)

    notes_block = ''
    if invoice.notes:
        notes_block = (
            f'\n    <ram:IncludedNote>\n'
            f'      <ram:Content>{_e(invoice.notes)}</ram:Content>\n'
            f'    </ram:IncludedNote>'
        )

    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rsm:CrossIndustryInvoice\n'
        '  xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100"\n'
        '  xmlns:qdt="urn:un:unece:uncefact:data:standard:QualifiedDataType:100"\n'
        '  xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100"\n'
        '  xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100">\n'
        '\n'
        '  <rsm:ExchangedDocumentContext>\n'
        '    <ram:GuidelineSpecifiedDocumentContextParameter>\n'
        '      <ram:ID>urn:cen.eu:en16931:2017#compliant#urn:factur-x.eu:1p0:basic</ram:ID>\n'
        '    </ram:GuidelineSpecifiedDocumentContextParameter>\n'
        '  </rsm:ExchangedDocumentContext>\n'
        '\n'
        '  <rsm:ExchangedDocument>\n'
        f'    <ram:ID>{_e(invoice.invoice_number)}</ram:ID>\n'
        '    <ram:TypeCode>380</ram:TypeCode>\n'
        '    <ram:IssueDateTime>\n'
        f'      <udt:DateTimeString format="102">{date_str}</udt:DateTimeString>\n'
        '    </ram:IssueDateTime>'
        f'{notes_block}\n'
        '  </rsm:ExchangedDocument>\n'
        '\n'
        '  <rsm:SupplyChainTradeTransaction>\n'
        f'{line_items}\n'
        '    <ram:ApplicableHeaderTradeAgreement>\n'
        f'{seller_block}\n'
        f'{buyer_block}\n'
        '    </ram:ApplicableHeaderTradeAgreement>\n'
        '    <ram:ApplicableHeaderTradeDelivery/>\n'
        '    <ram:ApplicableHeaderTradeSettlement>\n'
        f'      <ram:PaymentReference>{_e(invoice.invoice_number)}</ram:PaymentReference>\n'
        f'      <ram:InvoiceCurrencyCode>{_e(invoice.currency)}</ram:InvoiceCurrencyCode>\n'
        f'{vat_block}\n'
        '      <ram:SpecifiedTradePaymentTerms>\n'
        '        <ram:Description>Zahlbar innerhalb von 14 Tagen ohne Abzug</ram:Description>\n'
        '        <ram:DueDateDateTime>\n'
        f'          <udt:DateTimeString format="102">{due_str}</udt:DateTimeString>\n'
        '        </ram:DueDateDateTime>\n'
        '      </ram:SpecifiedTradePaymentTerms>\n'
        '      <ram:SpecifiedTradeSettlementHeaderMonetarySummation>\n'
        f'        <ram:LineTotalAmount currencyID="{_e(c)}">{_amt(invoice.netto)}</ram:LineTotalAmount>\n'
        f'        <ram:TaxBasisTotalAmount currencyID="{_e(c)}">{_amt(invoice.netto)}</ram:TaxBasisTotalAmount>\n'
        f'        <ram:TaxTotalAmount currencyID="{_e(c)}">{_amt(invoice.ust_amount)}</ram:TaxTotalAmount>\n'
        f'        <ram:GrandTotalAmount currencyID="{_e(c)}">{_amt(invoice.brutto)}</ram:GrandTotalAmount>\n'
        f'        <ram:DuePayableAmount currencyID="{_e(c)}">{_amt(invoice.brutto)}</ram:DuePayableAmount>\n'
        '      </ram:SpecifiedTradeSettlementHeaderMonetarySummation>\n'
        '    </ram:ApplicableHeaderTradeSettlement>\n'
        '  </rsm:SupplyChainTradeTransaction>\n'
        '\n'
        '</rsm:CrossIndustryInvoice>'
    )

    return xml.encode('utf-8')
