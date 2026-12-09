import pytest
from fastapi import HTTPException

from app.api.routes.invoices import _validate_zugferd_tax_context
from app.services.zugferd import (
    ZugferdBuyer,
    ZugferdInvoice,
    ZugferdLine,
    ZugferdSeller,
    build_zugferd_xml,
)


def _invoice(line: ZugferdLine, notes: str | None = None) -> ZugferdInvoice:
    return ZugferdInvoice(
        invoice_number='2026-001',
        invoice_date='2026-06-26',
        currency='EUR',
        netto=line.total_netto,
        ust_amount=0,
        brutto=line.total_netto,
        seller=ZugferdSeller(
            name='Beispiel',
            strasse='Musterstr. 1',
            plz='10115',
            ort='Berlin',
            land='DE',
            ust_idnr='DE111222333',
            st_nr_de=None,
        ),
        buyer=ZugferdBuyer(
            name='EU Business',
            strasse='Street 1',
            plz='1000',
            ort='Wien',
            land='AT',
            ust_idnr='ATU12345678',
        ),
        lines=[line],
        notes=notes,
    )


def test_zugferd_exports_reverse_charge_category_ae():
    xml = build_zugferd_xml(_invoice(
        ZugferdLine(
            line_id=1,
            description='Beratung',
            quantity=1,
            unit_price_netto=100,
            ust_rate=0,
            total_netto=100,
            tax_category='AE',
        ),
        notes='Steuerhinweis: Reverse-Charge; Steuerschuldnerschaft des Leistungsempfaengers.',
    )).decode('utf-8')

    assert '<ram:CategoryCode>AE</ram:CategoryCode>' in xml
    assert '<ram:RateApplicablePercent>0.00</ram:RateApplicablePercent>' in xml


def test_zugferd_keeps_plain_zero_rate_category_z():
    xml = build_zugferd_xml(_invoice(
        ZugferdLine(
            line_id=1,
            description='Steuerfrei',
            quantity=1,
            unit_price_netto=100,
            ust_rate=0,
            total_netto=100,
        ),
    )).decode('utf-8')

    assert '<ram:CategoryCode>Z</ram:CategoryCode>' in xml


def test_zugferd_reverse_charge_requires_buyer_vat_id():
    with pytest.raises(HTTPException) as exc:
        _validate_zugferd_tax_context('AE', None)

    assert exc.value.status_code == 422
