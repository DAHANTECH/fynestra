from app.services.fahrten_abgleich import km_pauschale_monat


def test_rundung_nur_einmal_auf_monatsebene():
    fahrten = [dict(datum='2026-02-03', km='1042.875', betrieblich=1), dict(datum='2026-02-04', km='1042.875', betrieblich=1)]
    p = km_pauschale_monat(fahrten, '2026-02')
    # Referenzwert der synthetischen Gesamtzeile im Entwurf, unabhängig von Einzelrundung.
    assert p['km'] == '2085.750' and p['pauschale'] == '625.73' and p['satz'] == '0.30'


def test_nur_betrieblich_und_abfahrtstag():
    f = [dict(datum='2026-02-28', km='10', betrieblich=1), dict(datum='2026-02-28', km='10', betrieblich=0), dict(datum='2026-03-01', km='10', betrieblich=1)]
    p = km_pauschale_monat(f, '2026-02')
    assert p['anzahl'] == 1 and p['pauschale'] == '3.00'


def test_leerer_monat_null_private_fahrten_echte_null():
    p = km_pauschale_monat([], '2026-02')
    assert p['km'] is None and p['pauschale'] is None and p['hinweis']
    p = km_pauschale_monat([dict(datum='2026-02-03', km='10', betrieblich=0)], '2026-02')
    assert p['km'] == '0' and p['pauschale'] == '0.00'
