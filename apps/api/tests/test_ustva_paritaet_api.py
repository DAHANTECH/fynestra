"""Paritätsprüfung ausschließlich mit erfundenen Daten und einem Fake-Generator."""
import ast
import asyncio
import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from httpx import ASGITransport, AsyncClient

from app.core.config import settings
from app.main import app
from app.services import ustva_paritaet

MONAT = '2031-04'
NAME = 'Fantasiekunde Wolkenkeks'
IST = {'81': 123, '66': 18.25, '46': None, '83': -777.123, '43': 0, '100': 5}
FAELLE = [
    {'bestellung': str(1001 + index), 'monat': MONAT, 'kz': kz,
     'netto': 0.1, 'ust': None, 'brutto': -0.2, 'land': None, 'zahltag': None,
     'quelle': 'automatik', 'zahltag_korrigiert': False, 'teilsendung': False, 'nachweis': None}
    for index, kz in enumerate(['81', '86', '41', '43', 'AT', 'OSS', 'unklar', 'ohne_satz', 'unbekannt'])
]
FAELLE[1].update(quelle='pruefstand', land='DE', zahltag='2031-04-02', teilsendung=True, nachweis='Testnachweis')
del FAELLE[1]['zahltag_korrigiert']
FAELLE[2]['zahltag_korrigiert'] = True
FAELLE[3].update(quelle='fynestra', bestellung='FYR-2031-0001', nachweis='Storno zu FYR-2031-0000')
SOLL = {'21': '12', '81': '123.00', '66': '19.25', '83': '-777.123', '100': '5'}


@pytest.fixture
async def umgebung(tmp_path, monkeypatch):
    daten = tmp_path / 'daten'
    daten.mkdir()
    generator = tmp_path / 'generator'
    (generator / 'scripts').mkdir(parents=True)
    (generator / 'venv/bin').mkdir(parents=True)
    (generator / 'venv/bin/python3').symlink_to(sys.executable)
    monkeypatch.setattr(settings, 'datev_data_root', daten)
    monkeypatch.setattr(settings, 'steuerpaket_generator_dir', generator)
    monkeypatch.setattr(ustva_paritaet, '_LAUF_LOCK', asyncio.Lock())
    soll_schreiben(daten, SOLL)
    fake_schreiben(generator)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as klient:
        yield klient, daten, generator


def soll_schreiben(daten, werte):
    eintrag = {'id': f'ustva-{MONAT}'}
    if werte is not None:
        eintrag['übermittelt'] = {'stand': '2031-05-08', 'ticket': 'Testticket', 'kennzahlen': werte}
    (daten / 'fristen.yaml').write_text(yaml.safe_dump({'fristen': [eintrag]}), encoding='utf-8')


def fake_schreiben(generator, *, zeile=None, exit_code=0, pause=0, steuerfallzeile=None):
    if zeile is None:
        zeile = '__UVA_GENERATOR__:' + json.dumps({'monat': MONAT, 'kennzahlen': IST})
    if steuerfallzeile is None:
        steuerfallzeile = '__STEUERFAELLE__:' + json.dumps({'monat': MONAT, 'faelle': FAELLE}, sort_keys=True)
    skript = f'''
import json, os, sys, time
from pathlib import Path
argumente = sys.argv[1:]
ziel = Path(argumente[argumente.index('--paket-ziel') + 1])
ziel.mkdir(parents=True)
Path('aufruf.json').write_text(json.dumps({{'argumente': argumente, 'daten': os.environ['DATEV_DATA_ROOT'], 'cwd': str(Path.cwd()), 'pid': os.getpid()}}))
for i in range(35):
    print({NAME!r} + str(i), flush=True)
print('__UVA__:' + json.dumps({{'monat': {MONAT!r}, 'kennzahlen': {{'83': 9999}}}}), flush=True)
print({zeile!r}, flush=True)
print({steuerfallzeile!r}, flush=True)
time.sleep({pause})
sys.exit({exit_code})
'''
    (generator / 'scripts/steuerpaket_de.py').write_text(skript, encoding='utf-8')


async def test_status_nur_mit_vollständiger_einrichtung(umgebung, monkeypatch):
    klient, _, generator = umgebung
    assert (await klient.get('/api/ustva-paritaet/status')).json() == {'generator_eingerichtet': True}
    monkeypatch.setattr(settings, 'steuerpaket_generator_dir', generator / 'fehlt')
    assert (await klient.get('/api/ustva-paritaet/status')).json() == {'generator_eingerichtet': False}
    monkeypatch.setattr(settings, 'steuerpaket_generator_dir', None)
    assert (await klient.get('/api/ustva-paritaet/status')).json() == {'generator_eingerichtet': False}
    assert (await klient.get(f'/api/ustva-paritaet/{MONAT}')).status_code == 503


@pytest.mark.parametrize('monat', ['2031-00', '2031-13', '2031-4', '31-04', '2031-Q1', '2031-04x'])
async def test_ungültiger_monat_ergibt_422(umgebung, monat):
    klient, _, generator = umgebung
    assert (await klient.get(f'/api/ustva-paritaet/{monat}')).status_code == 422
    assert not (generator / 'aufruf.json').exists()


async def test_nur_generatorwerte_ohne_wirtschaftliche_nachrechnung(umgebung):
    klient, daten, generator = umgebung
    vorher = (daten / 'fristen.yaml').read_bytes()
    antwort = await klient.get(f'/api/ustva-paritaet/{MONAT}')
    assert antwort.status_code == 200
    body = antwort.json()
    assert body['monat'] == MONAT and body['ergebnis'] == 'abweichend'
    assert body['soll_quelle'] == {'stand': '2031-05-08', 'ticket': 'Testticket'}
    zeilen = body['kennzahlen']
    assert [z['kz'] for z in zeilen] == ['21', '43', '46', '66', '81', '83', '100']
    assert {z['kz']: z['ist'] for z in zeilen} == {
        '21': None, '43': '0', '46': None, '66': '18.25', '81': '123', '83': '-777.123', '100': '5',
    }
    assert {z['kz']: z['status'] for z in zeilen} == {
        '21': 'nicht_geprueft', '43': 'gleich', '46': 'fehlt_im_generator',
        '66': 'abweichend', '81': 'gleich', '83': 'gleich', '100': 'gleich',
    }
    assert zeilen[0]['differenz'] is None and zeilen[2]['differenz'] is None
    assert zeilen[1]['soll'] == '0'
    assert zeilen[3]['differenz'] == '-1.00'
    assert NAME not in antwort.text and '__UVA' not in antwort.text
    aufruf = json.loads((generator / 'aufruf.json').read_text())
    assert aufruf['argumente'][:2] == ['--zeitraum', MONAT]
    assert aufruf['argumente'][2] == '--paket-ziel'
    ziel = Path(aufruf['argumente'][3])
    assert ziel.name == MONAT and not ziel.is_relative_to(daten)
    assert not ziel.parent.exists()
    assert aufruf['daten'] == str(daten.resolve())
    assert aufruf['cwd'] == str(generator.resolve())
    assert (daten / 'fristen.yaml').read_bytes() == vorher
    assert list(daten.iterdir()) == [daten / 'fristen.yaml']
    assert body['paket_gate_rot'] is False


async def test_rotes_paket_gate_mit_maschinenzeile_gilt_als_gerechnet(umgebung):
    # Exit 2: Paket nicht versandfertig, die Kennzahlen stehen aber schon in der Ausgabe.
    klient, _, generator = umgebung
    fake_schreiben(generator, exit_code=2)
    antwort = await klient.get(f'/api/ustva-paritaet/{MONAT}')
    assert antwort.status_code == 200
    body = antwort.json()
    assert body['paket_gate_rot'] is True
    assert {z['kz']: z['ist'] for z in body['kennzahlen']}['81'] == '123'


async def test_ohne_sollblock_ist_jede_kennzahl_kein_soll(umgebung):
    klient, daten, _ = umgebung
    soll_schreiben(daten, None)
    body = (await klient.get(f'/api/ustva-paritaet/{MONAT}')).json()
    assert body['ergebnis'] == 'kein_soll' and body['soll_quelle'] is None
    assert len(body['kennzahlen']) == len(IST)
    assert all(z['status'] == 'kein_soll' and z['soll'] is None and z['differenz'] is None
               for z in body['kennzahlen'])


@pytest.mark.parametrize('ist,ergebnis', [({'81': 123}, 'gleich'), ({'81': 123, '46': None}, 'abweichend')])
async def test_ungeprüfte_zählen_nicht_fehlende_generatorwerte_schon(umgebung, ist, ergebnis):
    klient, daten, generator = umgebung
    soll_schreiben(daten, {'81': '123.00', '21': '456'})
    fake_schreiben(generator, zeile='__UVA_GENERATOR__:' + json.dumps({'monat': MONAT, 'kennzahlen': ist}))
    body = (await klient.get(f'/api/ustva-paritaet/{MONAT}')).json()
    assert body['ergebnis'] == ergebnis


@pytest.mark.parametrize('zeile,exit_code', [
    ('keine Maschinenzeile', 0), ('__UVA_GENERATOR__:{kaputt', 0),
    ('__UVA_GENERATOR__:{"monat":"2031-05","kennzahlen":{}}', 0),
    ('__UVA_GENERATOR__:{"monat":"2031-04","kennzahlen":{"81":true}}', 0),
    ('__UVA_GENERATOR__:{"monat":"2031-04","kennzahlen":{"81":NaN}}', 0),
    (None, 1), (None, 3), ('keine Maschinenzeile', 2),
])
async def test_generatorfehler_502_ohne_ausgabe(umgebung, zeile, exit_code):
    klient, _, generator = umgebung
    fake_schreiben(generator, zeile=zeile, exit_code=exit_code)
    antwort = await klient.get(f'/api/ustva-paritaet/{MONAT}')
    assert antwort.status_code == 502
    assert NAME not in antwort.text and '__UVA' not in antwort.text
    if exit_code in (1, 3):
        assert f'Exit-Code {exit_code}' in antwort.text
    ziel = Path(json.loads((generator / 'aufruf.json').read_text())['argumente'][3])
    assert not ziel.parent.exists()


async def test_zeitgrenze_504_beendet_prozess_und_entfernt_paket(umgebung, monkeypatch):
    import os
    klient, _, generator = umgebung
    monkeypatch.setattr(ustva_paritaet, 'ZEITGRENZE', 1.5)
    fake_schreiben(generator, pause=20)
    antwort = await klient.get(f'/api/ustva-paritaet/{MONAT}')
    assert antwort.status_code == 504 and NAME not in antwort.text
    aufruf = json.loads((generator / 'aufruf.json').read_text())
    assert not Path(aufruf['argumente'][3]).parent.exists()
    with pytest.raises(ProcessLookupError):
        os.kill(aufruf['pid'], 0)


async def test_decimal_bleibt_ohne_rundung(umgebung):
    klient, daten, generator = umgebung
    soll_schreiben(daten, {'81': '123456789012345678901234567890.000000000001'})
    fake_schreiben(generator, zeile='__UVA_GENERATOR__:{"monat":"2031-04","kennzahlen":{"81":123456789012345678901234567890.000000000003}}')
    zeile = (await klient.get(f'/api/ustva-paritaet/{MONAT}')).json()['kennzahlen'][0]
    assert zeile['ist'] == '123456789012345678901234567890.000000000003'
    assert Decimal(zeile['differenz']) == Decimal('0.000000000002')


async def test_läufe_sind_serialisiert(umgebung, monkeypatch):
    klient, _, _ = umgebung
    aktiv = 0
    maximum = 0

    async def generator(monat, ziel):
        nonlocal aktiv, maximum
        aktiv += 1
        maximum = max(maximum, aktiv)
        await asyncio.sleep(0.02)
        aktiv -= 1
        return {'81': Decimal('123')}, 0, None, 'Generator liefert keine Steuerfälle'

    monkeypatch.setattr(ustva_paritaet, '_generator', generator)
    antworten = await asyncio.gather(*(klient.get(f'/api/ustva-paritaet/{MONAT}') for _ in range(3)))
    assert all(a.status_code == 200 for a in antworten)
    assert maximum == 1


def test_keine_importe_der_fynestra_steuerlogik():
    app_ordner = Path(__file__).resolve().parents[1] / 'app'
    erlaubt = {'app.core.config', 'app.services.ustva_paritaet'}
    for relativ in ['services/ustva_paritaet.py', 'api/routes/ustva_paritaet.py']:
        baum = ast.parse((app_ordner / relativ).read_text(encoding='utf-8'))
        for knoten in ast.walk(baum):
            module = []
            if isinstance(knoten, ast.Import):
                module = [alias.name for alias in knoten.names]
            elif isinstance(knoten, ast.ImportFrom):
                assert knoten.level == 0, 'Relative Importe dürfen die Prüfung nicht umgehen'
                module = [knoten.module]
                if knoten.module == 'app.services':
                    module = [f'{knoten.module}.{alias.name}' for alias in knoten.names]
            for modul in module:
                if modul == 'app' or modul.startswith('app.'):
                    assert modul in erlaubt, f'Nicht erlaubter FYNESTRA-Import: {modul}'


async def test_protokoll_enthält_nur_die_letzten_20_zeilen(umgebung, caplog):
    klient, _, _ = umgebung
    with caplog.at_level('INFO', logger=ustva_paritaet.__name__):
        antwort = await klient.get(f'/api/ustva-paritaet/{MONAT}')
    protokoll = [r.getMessage() for r in caplog.records if r.name == ustva_paritaet.__name__]
    assert len(protokoll) == 1
    assert len(protokoll[0].splitlines()) == 21  # Überschrift und 20 Ausgabezeilen
    # Maschinenzeilen mit Beträgen zählen nicht mit und erscheinen nicht im Protokoll.
    assert NAME + '34' in protokoll[0] and NAME + '15' in protokoll[0]
    assert NAME + '14' not in protokoll[0] and '__' not in protokoll[0]
    assert all(r.levelname == 'INFO' for r in caplog.records if r.name == ustva_paritaet.__name__)
    assert NAME not in antwort.text


async def test_abbruch_entfernt_paket_und_gibt_lock_frei(umgebung):
    import os
    klient, _, generator = umgebung
    fake_schreiben(generator, pause=20)
    lauf = asyncio.create_task(klient.get(f'/api/ustva-paritaet/{MONAT}'))
    try:
        async with asyncio.timeout(3):
            while not (generator / 'aufruf.json').exists():
                await asyncio.sleep(0.01)
    finally:
        lauf.cancel()
        with pytest.raises(asyncio.CancelledError):
            await lauf
    aufruf = json.loads((generator / 'aufruf.json').read_text())
    assert not Path(aufruf['argumente'][3]).parent.exists()
    # Das Ernten des getöteten Prozesses läuft abgeschirmt weiter; kurz darauf ist er weg.
    with pytest.raises(ProcessLookupError):
        for _ in range(300):
            os.kill(aufruf['pid'], 0)
            await asyncio.sleep(0.01)
    assert not ustva_paritaet._LAUF_LOCK.locked()


@pytest.mark.parametrize('inhalt', [None, 'fristen: [kaputt', 'fristen:\n  - id: ustva-2031-04\n  - id: " ustva-2031-04 "\n'])
async def test_fristenquelle_fehlt_unlesbar_oder_doppelt_ergibt_502(umgebung, inhalt):
    klient, daten, generator = umgebung
    if inhalt is None:
        (daten / 'fristen.yaml').unlink()
    else:
        (daten / 'fristen.yaml').write_text(inhalt, encoding='utf-8')
    antwort = await klient.get(f'/api/ustva-paritaet/{MONAT}')
    assert antwort.status_code == 502
    assert not (generator / 'aufruf.json').exists()


async def test_lange_rauschzeile_verwirft_den_lauf_nicht(umgebung):
    klient, _, generator = umgebung
    fake_schreiben(generator)
    skript = generator / 'scripts/steuerpaket_de.py'
    skript.write_text("print('x' * 200000, flush=True)\n" + skript.read_text(encoding='utf-8'), encoding='utf-8')
    antwort = await klient.get(f'/api/ustva-paritaet/{MONAT}')
    assert antwort.status_code == 200


async def test_steuerfälle_aller_kennzahlarten_unverändert(umgebung):
    klient, _, _ = umgebung
    antwort = await klient.get(f'/api/ustva-paritaet/{MONAT}')
    assert antwort.status_code == 200
    assert antwort.json()['steuerfaelle_hinweis'] is None
    assert antwort.json()['steuerfaelle'] == [
        {**fall, 'netto': '0.1', 'brutto': '-0.2'} for fall in FAELLE
    ]


@pytest.mark.parametrize('fehler', [
    'fehlt', 'kz', 'monat', 'fallmonat', 'doppelt', 'NaN', 'Infinity', '-Infinity',
    'betrag_text', 'betrag_bool', 'quelle', 'text', 'bestellung', 'teilsendung',
    'korrektur', 'korrektur_fehlt', 'liste', 'objekt', 'json', 'feld_fehlt', 'zusatzfeld',
])
async def test_steuerfallfehler_lässt_abgleich_gleich(umgebung, fehler):
    klient, daten, generator = umgebung
    soll_schreiben(daten, {'81': '123'})
    fall = dict(FAELLE[0])
    block = {'monat': MONAT, 'faelle': [fall]}
    if fehler == 'kz':
        fall['kz'] = '99'
    elif fehler == 'monat':
        block['monat'] = '2031-05'
    elif fehler == 'fallmonat':
        fall['monat'] = '2031-05'
    elif fehler in ('NaN', 'Infinity', '-Infinity'):
        fall['netto'] = float(fehler)
    elif fehler == 'betrag_text':
        fall['netto'] = '0.1'
    elif fehler == 'betrag_bool':
        fall['netto'] = True
    elif fehler == 'quelle':
        fall['quelle'] = 'andere'
    elif fehler == 'text':
        fall['land'] = 1
    elif fehler == 'bestellung':
        fall['bestellung'] = None
    elif fehler == 'teilsendung':
        fall['teilsendung'] = 1
    elif fehler == 'korrektur':
        fall['zahltag_korrigiert'] = 'ja'
    elif fehler == 'korrektur_fehlt':
        del fall['zahltag_korrigiert']
    elif fehler == 'liste':
        block['faelle'] = {}
    elif fehler == 'objekt':
        block['faelle'] = [None]
    elif fehler == 'feld_fehlt':
        del fall['nachweis']
    elif fehler == 'zusatzfeld':
        fall['zusatz'] = 'Test'
    zeile = '__STEUERFAELLE__:' + json.dumps(block)
    if fehler == 'doppelt':
        zeile += '\n' + zeile
    elif fehler == 'fehlt':
        zeile = ''
    elif fehler == 'json':
        zeile = '__STEUERFAELLE__:{kaputt'
    fake_schreiben(generator, steuerfallzeile=zeile,
                   zeile='__UVA_GENERATOR__:' + json.dumps({'monat': MONAT, 'kennzahlen': {'81': 123}}))
    antwort = await klient.get(f'/api/ustva-paritaet/{MONAT}')
    assert antwort.status_code == 200
    body = antwort.json()
    assert body['ergebnis'] == 'gleich'
    assert body['kennzahlen'] == [{'kz': '81', 'soll': '123', 'ist': '123', 'differenz': '0', 'status': 'gleich'}]
    assert body['steuerfaelle'] is None
    assert body['steuerfaelle_hinweis'] == (
        'Generator liefert keine Steuerfälle' if fehler == 'fehlt' else 'Steuerfälle unlesbar')


async def test_steuerfälle_dezimalpräzision_und_leere_liste(umgebung):
    klient, _, generator = umgebung
    zeile = '__STEUERFAELLE__:' + json.dumps({'monat': MONAT, 'faelle': [FAELLE[0]]})
    zeile = zeile.replace('0.1', '123456789012345.0000000003')
    fake_schreiben(generator, steuerfallzeile=zeile)
    body = (await klient.get(f'/api/ustva-paritaet/{MONAT}')).json()
    assert body['steuerfaelle'][0]['netto'] == '123456789012345.0000000003'
    fake_schreiben(generator, steuerfallzeile='__STEUERFAELLE__:' + json.dumps({'monat': MONAT, 'faelle': []}))
    body = (await klient.get(f'/api/ustva-paritaet/{MONAT}')).json()
    assert body['steuerfaelle'] == [] and body['steuerfaelle_hinweis'] is None



@pytest.mark.parametrize('betrag', ['1e99999999', '1e-99999999', '1234567890123456789.5', '0.00000000001'])
async def test_steuerfälle_extreme_beträge_nur_hinweis(umgebung, betrag):
    klient, _, generator = umgebung
    zeile = '__STEUERFAELLE__:' + json.dumps({'monat': MONAT, 'faelle': [FAELLE[0]]})
    zeile = zeile.replace('0.1', betrag)
    fake_schreiben(generator, steuerfallzeile=zeile)
    antwort = await klient.get(f'/api/ustva-paritaet/{MONAT}')
    assert antwort.status_code == 200
    body = antwort.json()
    assert body['steuerfaelle'] is None
    assert body['steuerfaelle_hinweis'] == 'Steuerfälle unlesbar'


async def test_exit_code_1_schreibt_ausgabe_als_warnung_ins_protokoll(umgebung, caplog):
    klient, _, generator = umgebung
    skript = '\n'.join([
        'import sys',
        *[f'print({NAME!r} + "-{i}", flush=True)' for i in range(50)],
        "print('__UVA_GENERATOR__:{\"monat\": \"2031-04\", \"kennzahlen\": {\"81\": 4711}}', flush=True)",
        "print('__STEUERFAELLE__:{\"betrag\": 4712}', flush=True)",
        "print('Traceback (most recent call last):', file=sys.stderr, flush=True)",
        "print('OSError: Testfehler beim Lesen', file=sys.stderr, flush=True)",
        'sys.exit(1)',
    ])
    (generator / 'scripts/steuerpaket_de.py').write_text(skript, encoding='utf-8')
    with caplog.at_level('INFO', logger=ustva_paritaet.__name__):
        antwort = await klient.get(f'/api/ustva-paritaet/{MONAT}')
    assert antwort.status_code == 502
    assert antwort.json() == {'detail': 'Generator beendet mit Exit-Code 1'}
    protokoll = [r for r in caplog.records if r.name == ustva_paritaet.__name__]
    assert len(protokoll) == 1 and protokoll[0].levelname == 'WARNING'
    text = protokoll[0].getMessage()
    zeilen = text.splitlines()
    assert MONAT in zeilen[0] and 'Exit-Code 1' in zeilen[0]
    # Die letzten 40 Zeilen aus stdout und stderr, ohne Maschinenzeilen und deren Beträge.
    assert zeilen[1:] == [f'{NAME}-{i}' for i in range(12, 50)] + [
        'Traceback (most recent call last):', 'OSError: Testfehler beim Lesen']
    assert '4711' not in text and '4712' not in text and '__' not in text
    assert 'Traceback' not in antwort.text and NAME not in antwort.text


async def test_zeitgrenze_schreibt_warnung_ins_protokoll(umgebung, monkeypatch, caplog):
    klient, _, generator = umgebung
    monkeypatch.setattr(ustva_paritaet, 'ZEITGRENZE', 1.5)
    fake_schreiben(generator, pause=20)
    with caplog.at_level('INFO', logger=ustva_paritaet.__name__):
        antwort = await klient.get(f'/api/ustva-paritaet/{MONAT}')
    assert antwort.status_code == 504
    protokoll = [r for r in caplog.records if r.name == ustva_paritaet.__name__]
    assert [r.levelname for r in protokoll] == ['WARNING']
    assert 'Zeitgrenze' in protokoll[0].getMessage() and NAME + '34' in protokoll[0].getMessage()


def test_unter_uvicorn_erscheint_warnung_aber_nicht_info():
    # Belegt, warum das Protokoll bisher fehlte: uvicorn richtet nur seine eigenen Logger ein;
    # für den App-Logger bleibt logging.lastResort (stderr, erst ab WARNING).
    import subprocess
    probe = '\n'.join([
        'import uvicorn',
        "uvicorn.Config('app.main:app')  # richtet das Logging wie beim Start der API ein",
        'from app.services import ustva_paritaet',
        "ustva_paritaet._LOG.info('INFO-PROBE')",
        "ustva_paritaet._LOG.warning('WARNUNG-PROBE')",
    ])
    lauf = subprocess.run([sys.executable, '-c', probe], cwd=Path(__file__).resolve().parents[1],
                          capture_output=True, text=True, timeout=60)
    assert lauf.returncode == 0, lauf.stderr
    assert 'WARNUNG-PROBE' in lauf.stderr
    assert 'INFO-PROBE' not in lauf.stderr + lauf.stdout
