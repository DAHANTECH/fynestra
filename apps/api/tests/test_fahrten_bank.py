from app.services.fahrten_bank import tankung_aus_bank


def bank(**werte):
    return dict(dict(id='bank-synthetisch', date='2026-03-03', amount=42.5, direction='outflow', counterparty='Tankstelle', purpose='EREF+NICHT_UEBERNEHMEN SVWZ+Tankstelle//Wolkensteg/DE 28-02-2026T09:30:00'), **werte)


def test_kartendatum_ort_zeit_sepa():
    t = tankung_aus_bank(bank())
    assert (t['datum'], t['buchungstag'], t['uhrzeit']) == ('2026-02-28', '2026-03-03', '09:30')
    assert t['ort'] == 'Wolkensteg' and t['anbieter'] == 'Tankstelle'
    assert 'NICHT_UEBERNEHMEN' not in str(t)


def test_total_nur_mit_kartenmuster():
    assert tankung_aus_bank(bank(counterparty='Total', purpose='Total aller Einkäufe')) is None
    assert tankung_aus_bank(bank(counterparty='Total', purpose='Total//Wolkensteg/DE'))
    assert tankung_aus_bank(bank(counterparty='', purpose='EREF+Tankstelle SVWZ+Lebensmittel')) is None


def test_nur_abfluesse_kein_ungueltiger_betrag():
    assert tankung_aus_bank(bank(direction='inflow')) is None
    assert tankung_aus_bank(bank(direction=None))
    assert tankung_aus_bank(bank(amount='NaN')) is None
    assert tankung_aus_bank(bank(amount=-1)) is None
    assert tankung_aus_bank(bank(amount=0)) is None


def test_fallback_ohne_zeit_und_ungueltiges_kartendatum():
    t = tankung_aus_bank(bank(purpose='Tankstelle'))
    assert t['datum'] == '2026-03-03' and t['uhrzeit'] is None and t['ort'] == ''
    assert tankung_aus_bank(bank(purpose='Tankstelle 31-02-2026T12:00')) is None
