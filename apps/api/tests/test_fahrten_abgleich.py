import pytest
from app.services.fahrten_abgleich import abgleich_tankungen_fahrten


def fahrt(**werte):
    return dict(dict(id='fahrt-a', datum='2026-02-03', abfahrt='08:00', ankunft='10:00', start='Funkelquell', ziel='Wolkensteg', km=10, betrieblich=1, updated_at='2026-02-04 00:00:00'), **werte)


def tank(**werte):
    return dict(dict(id='tank-a', datum='2026-02-03', uhrzeit='09:00', ort='Wolkensteg', plz='', anbieter='Funkeltankstelle', klassifikation='privat', erledigt=0), **werte)


def abgleich(t=None, f=None):
    return abgleich_tankungen_fahrten([t or tank()], [f or fahrt()])['zeilen'][0]


@pytest.mark.parametrize('zeit,status', [('07:00', 'OK'), ('11:00', 'OK'), ('06:59', 'WIDERSPRUCH'), ('11:01', 'WIDERSPRUCH')])
def test_toleranz_einschliesslich_grenzen(zeit, status):
    assert abgleich(tank(uhrzeit=zeit))['status'] == status


@pytest.mark.parametrize('datum,ende', [('2026-02-03', '01:00'), ('2026-02-03', '23:50'), ('2026-01-31', '01:00')])
def test_nachtfahrt_und_monatsgrenze(datum, ende):
    tanktag = '2026-02-01' if datum == '2026-01-31' else '2026-02-04'
    assert abgleich(tank(datum=tanktag, uhrzeit='00:30'), fahrt(datum=datum, abfahrt='22:00', ankunft=ende))['status'] == 'OK'


def test_zwei_fahrten_einzeln_und_kilometer_seit():
    fahrten = [fahrt(), fahrt(id='fahrt-b', abfahrt='16:00', ankunft='18:00', km=20)]
    zeilen = abgleich_tankungen_fahrten([tank(id='tank-b', uhrzeit='17:00'), tank()], fahrten)['zeilen']
    assert [z['fahrt']['id'] for z in zeilen] == ['fahrt-a', 'fahrt-b']
    assert zeilen[0]['km_seit'] is None and zeilen[1]['km_seit'] == '20'


def test_ueberlappende_fenster_bevorzugen_einschliessende_fahrt():
    f = [fahrt(id='frueh', abfahrt='07:00', ankunft='08:30'), fahrt(id='passend')]
    assert abgleich_tankungen_fahrten([tank()], f)['zeilen'][0]['fahrt']['id'] == 'passend'


def test_fehlende_uhrzeit_bleibt_offen():
    z = abgleich(tank(uhrzeit=None))
    assert z['status'] == 'OFFEN' and 'Uhrzeit nicht ermittelbar' == z['grund']


def test_monat_vorhanden_aber_keine_fahrt_am_tag():
    assert abgleich(tank(datum='2026-02-04'))['status'] == 'WIDERSPRUCH'


def test_fehlender_monat_ist_offen_auch_im_quartal():
    assert abgleich(tank(datum='2026-03-04'))['status'] == 'OFFEN'


def test_zweite_tankung_selber_fahrt_keine_erfundene_null():
    z = abgleich_tankungen_fahrten([tank(), tank(id='tank-b', uhrzeit='09:30')], [fahrt()])['zeilen']
    assert z[1]['km_seit'] is None


def test_fehlende_ankunft_ist_offen():
    z = abgleich(f=fahrt(ankunft=None))
    assert z['status'] == 'OFFEN' and 'nicht ermittelbar' in z['grund']


def test_ort_fehlt_bestaetigung_und_veralteter_stand():
    t = tank(ort='Zimtwiese')
    assert abgleich(t)['status'] == 'OFFEN'
    t.update(bestaetigte_fahrt_id='fahrt-a', bestaetigte_fahrt_updated_at='2026-02-04 00:00:00')
    assert abgleich(t)['status'] == 'OK'
    assert abgleich(t, fahrt(updated_at='2026-02-05 00:00:00'))['status'] == 'OFFEN'
    # Bestätigung ersetzt weder fehlende Uhrzeit noch ein passendes Zeitfenster.
    assert abgleich({**t, 'uhrzeit': None})['status'] == 'OFFEN'
    assert abgleich({**t, 'uhrzeit': '15:00'})['status'] == 'WIDERSPRUCH'


def test_ortstoken_nicht_teilwort_oder_kurz():
    assert abgleich(tank(ort='steg'))['status'] == 'OFFEN'
    assert abgleich(tank(ort='Funk'))['status'] == 'OFFEN'
    assert abgleich(tank(ort='', plz='00000'), fahrt(ziel='00000 Wolkensteg'))['status'] == 'OK'


def test_mehrdeutige_tankorte():
    z = abgleich_tankungen_fahrten([tank(uhrzeit=None), tank(id='tank-b', uhrzeit=None, ort='Zimtwiese')], [fahrt()])['zeilen']
    assert all(r['status'] == 'WIDERSPRUCH' for r in z)


def test_betrieblich_ohne_bestaetigung_bleibt_ungeklaert():
    z = abgleich(tank(klassifikation='betrieblich'))
    assert z['status'] == 'OK' and z['ungeklaert']
    assert not abgleich()['ungeklaert']


def test_ortsnachweis_der_passenden_fahrt_wird_angezeigt():
    f = [fahrt(id='a', ziel='Zimtwiese'), fahrt(id='b')]
    z = abgleich_tankungen_fahrten([tank()], f)['zeilen'][0]
    assert z['status'] == 'OK' and z['fahrt']['id'] == 'b'


def test_vortag_mit_fehlender_ankunft_ist_kein_belegter_widerspruch():
    z = abgleich(tank(datum='2026-02-04', uhrzeit='00:30'), fahrt(ankunft=None))
    assert z['status'] == 'OFFEN' and 'nicht ermittelbar' in z['grund']


def test_kilometer_seit_brauchen_zwei_belegte_zuordnungen():
    fahrten = [fahrt(), fahrt(id='fahrt-b', abfahrt='16:00', ankunft='18:00')]
    zeilen = abgleich_tankungen_fahrten([tank(ort='Zimtwiese'), tank(id='tank-b', uhrzeit='17:00')], fahrten)['zeilen']
    assert zeilen[0]['status'] == 'OFFEN' and zeilen[1]['km_seit'] is None
