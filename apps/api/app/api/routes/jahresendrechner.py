"""Jahresendpläne speichern; Ist-Daten ausschließlich aus bestehenden Quellen lesen."""
from __future__ import annotations

import calendar
import datetime
import json
import math
import re
from decimal import Decimal
from typing import Annotated, Any

import yaml
import aiosqlite
from fastapi import APIRouter, Body, Depends, HTTPException, Path
from fastapi.responses import JSONResponse

from app.api.routes import fristen_quelle
from app.core.database import get_v2_db
from app.repositories import finance_cockpit_repo, tax_payment_repo
from app.repositories.company_profile_repo import fetch_company_profile
from app.services.euer_zufluss import euer_monate, kanzleiwert
from app.services.steuerpaket_native.rechner import _period_profit_inputs, _profit_date_expression
from app.repositories.tax_report_repo import _has_order_snapshot, income_realisierungs_filter

router = APIRouter(prefix='/jahresendrechner', tags=['jahresendrechner'])
Jahr = Annotated[int, Path(ge=2000, le=2100)]

_BETRÄGE = {
    'kontostand', 'gewinnOhneEntscheidungen', 'vorauszahlungenEst', 'vorauszahlungenGewst',
    'krankenkasseJahr', 'abzugsanteilKrankenkasse', 'sonderausgabenPauschale', 'hebesatz',
    'weitereOffeneSteuern', 'zusatzAbschreibung', 'investitionsabzug', 'material', 'puffer',
    'entnahmeMonat', 'krankenkasseMonat', 'fixkostenMonat', 'lizenzMonat', 'vorsorgeMonat',
    'etfMonat', 'ueberschussPlanMonat', 'ueberschussRuhigMonat',
}
_NEGATIV_ERLAUBT = {'kontostand', 'gewinnOhneEntscheidungen', 'ueberschussPlanMonat', 'ueberschussRuhigMonat'}
_SCHALTER = {
    'gewstRuecklage', 'estRuecklage', 'vzLueckeRuecklage', 'materialAktiv',
    'lizenzAktiv', 'investitionsabzugAktiv', 'zusatzAbschreibungAktiv',
}
_OBJEKTE = {
    'familienLizenz': {'betragJahr', 'empfaengerUebrigesZvE'},
    'vorauszahlungenFolgejahr': {'gewstQuartal', 'estQuartal', 'ustSondervorauszahlung'},
}


def _fehler():
    raise HTTPException(422, 'Ungültiger Plan: Objekt, gültige Positionen und endliche Beträge erforderlich; negative Werte nur für Kontostand, Gewinn und Überschüsse')


def _betrag(wert, negativ_erlaubt=False):
    if type(wert) not in (int, float):
        _fehler()
    try:
        gültig = math.isfinite(wert) and (negativ_erlaubt or wert >= 0)
    except OverflowError:
        gültig = False
    if not gültig:
        _fehler()


def _validiere(daten: Any, jahr: int, vergleich: bool = False):
    # Teilpläne sind speicherbar, aber vorhandene Felder müssen ihrem Typ entsprechen.
    # Ein Vergleich ist ein gemerkter Eingabestand: alles außer einem weiteren Vergleich.
    zusatz = set() if vergleich else {'vergleich', 'revision'}
    if not isinstance(daten, dict) or set(daten) - (_BETRÄGE | _SCHALTER | set(_OBJEKTE) | {'jahr', 'positionen'} | zusatz):
        _fehler()
    if 'revision' in daten and (type(daten['revision']) is not int or daten['revision'] < 0):
        _fehler()
    if daten.get('vergleich') is not None:
        _validiere(daten['vergleich'], jahr, vergleich=True)
    if 'jahr' in daten and (type(daten['jahr']) is not int or daten['jahr'] != jahr):
        _fehler()
    for key in _BETRÄGE & daten.keys():
        _betrag(daten[key], key in _NEGATIV_ERLAUBT)
    if daten.get('abzugsanteilKrankenkasse', 0) > 1:
        _fehler()
    for key in _SCHALTER & daten.keys():
        if type(daten[key]) is not bool:
            _fehler()
    for key, felder in _OBJEKTE.items():
        if key in daten:
            if not isinstance(daten[key], dict) or set(daten[key]) != felder:
                _fehler()
            for wert in daten[key].values():
                _betrag(wert)
    positionen = daten.get('positionen', [])
    if not isinstance(positionen, list) or len(positionen) > 200:
        _fehler()
    ids = set()
    for p in positionen:
        if not isinstance(p, dict) or set(p) != {'id', 'name', 'betrag', 'art', 'pflicht', 'an', 'wann'}:
            _fehler()
        if not isinstance(p['id'], str) or not p['id'].strip() or p['id'] in ids or not isinstance(p['name'], str):
            _fehler()
        ids.add(p['id'])
        if p['art'] not in ('ware', 'ausgabe', 'vorsorge', 'privat') or p['wann'] not in ('jetzt', 'folgejahr'):
            _fehler()
        if type(p['pflicht']) is not bool or type(p['an']) is not bool:
            _fehler()
        _betrag(p['betrag'])


@router.get('/{jahr}')
async def get_plan(jahr: Jahr, db: aiosqlite.Connection = Depends(get_v2_db)):
    row = await (await db.execute('SELECT daten FROM jahresendrechner_plan WHERE jahr = ?', (jahr,))).fetchone()
    return {'revision': 0, **json.loads(row[0])} if row else None


@router.put('/{jahr}')
async def put_plan(jahr: Jahr, daten: Any = Body(...), db: aiosqlite.Connection = Depends(get_v2_db)):
    _validiere(daten, jahr)
    await db.execute('BEGIN IMMEDIATE')
    row = await (await db.execute('SELECT daten FROM jahresendrechner_plan WHERE jahr = ?', (jahr,))).fetchone()
    revision = json.loads(row[0]).get('revision', 0) if row else 0
    if daten.get('revision', 0) != revision:
        await db.rollback()
        return JSONResponse(status_code=409, content={
            'detail': 'Plan wurde zwischenzeitlich geändert', 'revision': revision,
        })
    daten = {**daten, 'revision': revision + 1}
    await db.execute(
        "INSERT INTO jahresendrechner_plan (jahr, daten) VALUES (?, ?) "
        "ON CONFLICT(jahr) DO UPDATE SET daten = excluded.daten, aktualisiert_am = datetime('now')",
        (jahr, json.dumps(daten, ensure_ascii=False, allow_nan=False)),
    )
    return daten


async def _nur_lesen(db: aiosqlite.Connection = Depends(get_v2_db)):
    # SQLite sperrt Schreibzugriffe auch innerhalb aufgerufener Repository-Funktionen.
    vorher = (await (await db.execute('PRAGMA query_only')).fetchone())[0]
    await db.execute('PRAGMA query_only = ON')
    try:
        yield db
    finally:
        if not vorher:
            await db.execute('PRAGMA query_only = OFF')


def _wert(wert=None, quelle='nicht ermittelbar', stand=None):
    return {'wert': wert, 'quelle': quelle, 'stand': stand}


def _vorauszahlungen(payments, jahr, arten):
    passende = [p for p in payments if p.booking_year == jahr and p.kind in arten]
    voraus = []
    for p in passende:
        text = p.purpose.casefold()
        if 'nachzahlung' in text or 'erstattung' in text or p.direction == 'refund':
            continue
        if 'vorauszahlung' in text or re.search(r'\bvz\b', text):
            voraus.append(p)
        else:
            return _wert()
    if not voraus:
        return _wert()
    return _wert(round(sum(p.amount for p in voraus), 2),
                 'Steuerzahlungserkennung: im Jahr gezahlte, ausdrücklich bezeichnete Vorauszahlungen',
                 max(p.date for p in voraus))


# Grenzen verhindern Teiltreffer in falsch gruppierten oder negativen Beträgen.
_TITEL_BETRAG = re.compile(r'(?<![\w.,+−-])([0-9]{1,3}(?:\.[0-9]{3})*,[0-9]{2}) EUR(?!\w)')


def _folgejahr_vorauszahlungen(jahr):
    nicht_verfügbar = {**_wert(quelle='Steuerkalender: nicht verfügbar'), 'eintraege': [], 'hinweise': []}
    pfad = fristen_quelle.fristen_pfad()
    try:
        fristen, fehler = fristen_quelle.parse_fristen(pfad.read_text(encoding='utf-8'))
        if fehler:
            return nicht_verfügbar
        stand = datetime.datetime.fromtimestamp(pfad.stat().st_mtime).isoformat(timespec='seconds')
    except (OSError, UnicodeError, yaml.YAMLError, ValueError):
        return nicht_verfügbar

    gruppen = {
        'gewstQuartal': [f'gewst-vz-{jahr}-q{q}' for q in range(1, 5)],
        'estQuartal': [f'est-vz-{jahr}-q{q}' for q in range(1, 5)],
        'ustSondervorauszahlung': [f'ust-svz-{jahr}'],
    }
    ids = {fid for gruppe in gruppen.values() for fid in gruppe}
    einträge = []
    for frist in fristen:
        if frist.id not in ids:
            continue
        beträge = _TITEL_BETRAG.findall(frist.titel)
        betrag = float(beträge[0].replace('.', '').replace(',', '.')) if len(beträge) == 1 else None
        if betrag is not None and not math.isfinite(betrag):
            betrag = None
        einträge.append({'id': frist.id, 'titel': frist.titel, 'faellig': frist.faellig, 'betrag': betrag})
    gefunden = {e['id']: e['betrag'] for e in einträge}
    werte = {}
    hinweise = []
    for feld, gruppe in gruppen.items():
        beträge = [gefunden.get(fid) for fid in gruppe]
        werte[feld] = beträge[0] if all(b is not None and b == beträge[0] for b in beträge) else None
        if werte[feld] is None and feld != 'ustSondervorauszahlung':
            details = '; '.join(
                f"{fid}: " + (f"{gefunden[fid]:,.2f}".translate(str.maketrans(',.', '.,')) + ' EUR'
                              if gefunden.get(fid) is not None else 'nicht ermittelbar' if fid in gefunden else 'fehlt')
                for fid in gruppe
            )
            hinweise.append(f'{feld}: keine vier gleichen, eindeutig ermittelbaren Quartalsbeträge. {details}')
    return {**_wert(werte if any(w is not None for w in werte.values()) else None,
                   f'Steuerkalender: {pfad.name}', stand), 'eintraege': einträge, 'hinweise': hinweise}


@router.get('/{jahr}/ist')
async def get_ist(jahr: Jahr, db: aiosqlite.Connection = Depends(_nur_lesen)):
    db.row_factory = aiosqlite.Row
    ergebnis = {key: _wert() for key in (
        'kontostand', 'gewinnBisher', 'vorauszahlungenEst', 'vorauszahlungenGewst',
        'vorauszahlungenFolgejahr', 'ueberschussRuhigMonat', 'hebesatz',
    )}
    # Genau dieselbe Saldo-Fortschreibung wie das Finanz-Cockpit, ohne Nebenberechnungen.
    _, _, _, bank_ende = await finance_cockpit_repo.fetch_bank_months(db, jahr)
    basis = await finance_cockpit_repo._fetch_latest_account_balance(db, jahr)
    vorhanden, saldo, stand, _, quelle = await finance_cockpit_repo._derive_current_balance(db, basis, bank_ende)
    if vorhanden:
        ergebnis['kontostand'] = _wert(saldo, quelle, stand)

    window = (f'{jahr}-01-01', f'{jahr + 1}-01-01')
    realisiert = income_realisierungs_filter(await _has_order_snapshot(db))
    zufluss = _profit_date_expression(nach_zahlung=True)
    # Die Realisierungsmarke (realisiert_am) ist kein Zahlungsdatum.
    ohne_zahlungsdatum = "b.payment_date IS NULL AND b.bezahlt_am IS NULL"
    belege = await (await db.execute(
        f"""SELECT COUNT(*), MAX({zufluss}),
          COALESCE(SUM(CASE WHEN {ohne_zahlungsdatum} THEN 1 ELSE 0 END), 0)
        FROM belegtransaktion b
        WHERE COALESCE(b.is_cancelled, 0) = 0 AND ({zufluss}) >= ? AND ({zufluss}) < ?
          AND (b.type = 'expense' OR (b.type = 'income' {realisiert}
            AND (COALESCE(b.source, '') <> 'manual' OR b.payment_status = 'paid')))""", window,
    )).fetchone()
    belegwert = None
    if belege[0]:
        inputs = await _period_profit_inputs(db, window, nach_zahlung=True)
        belegwert = round(inputs['einnahmen_netto'] - inputs['betriebsausgaben'], 2)
    bank_monate = await euer_monate(db, jahr)
    kanzlei = kanzleiwert(jahr)
    bis_monat = kanzlei['bis_monat'] if kanzlei else 0
    bank_gewinn = sum((m['ergebnis'] for monat, m in bank_monate.items()
                       if monat > bis_monat), Decimal('0'))
    gewinn_quelle = 'Kontoauszug nach Zufluss/Abfluss (§ 11 EStG)'
    if kanzlei:
        bank_gewinn += kanzlei['ergebnis'] + kanzlei['nicht_abziehbare_gewst']
        monatsname = ('Januar', 'Februar', 'März', 'April', 'Mai', 'Juni',
                     'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember')[bis_monat - 1]
        gewinn_quelle = (f"Kanzlei-Auswertung Januar bis {monatsname} ({kanzlei['quelle']}), "
                         'danach Kontoauszug nach Zufluss/Abfluss (§ 11 EStG)')
    if kanzlei or any(m['anzahl'] for m in bank_monate.values()):
        ergebnis['gewinnBisher'] = _wert(
            float(round(bank_gewinn, 2)), gewinn_quelle,
            max((m['stand'] for m in bank_monate.values() if m['anzahl']), default=None),
        )
    ergebnis['gewinnBisher'].update(
        belegeMitZahlungsdatum=belege[0] - belege[2], belegeNachRechnungsdatum=belege[2],
        belegsicht={'wert': belegwert, 'belegeMitZahlungsdatum': belege[0] - belege[2],
                    'belegeNachRechnungsdatum': belege[2]},
        monate=[{'monat': monat, 'ergebnis': float(round(m['ergebnis'], 2)),
                 'anzahl': m['anzahl'], 'unklarAnzahl': m['unklar_anzahl'],
                 'zaehlt': monat > bis_monat}
                for monat, m in bank_monate.items()],
        unklarAnzahl=sum(m['unklar_anzahl'] for monat, m in bank_monate.items() if monat > bis_monat),
        kanzlei={
            'bisMonat': bis_monat, 'ergebnis': float(kanzlei['ergebnis']),
            'nichtAbziehbareGewst': float(kanzlei['nicht_abziehbare_gewst']),
            'quelle': kanzlei['quelle'],
            'bankVergleich': float(round(sum((m['ergebnis'] for monat, m in bank_monate.items()
                                            if monat <= bis_monat), Decimal('0')), 2)),
        } if kanzlei else None,
    )

    payments = (await tax_payment_repo.fetch_tax_payments(db, jahr)).payments
    ergebnis['vorauszahlungenEst'] = _vorauszahlungen(payments, jahr, {'est', 'soli'})
    ergebnis['vorauszahlungenGewst'] = _vorauszahlungen(payments, jahr, {'gewst'})
    profile = await fetch_company_profile(db) or {}
    if profile.get('gewst_hebesatz') is not None:
        ergebnis['hebesatz'] = _wert(profile['gewst_hebesatz'], 'Firmenprofil: gewst_hebesatz',
                                   (profile.get('updated_at') or profile.get('created_at') or '')[:10] or None)
    ergebnis['vorauszahlungenFolgejahr'] = _folgejahr_vorauszahlungen(jahr + 1)
    # sondervorauszahlung_betrag im Profil hat kein Bezugsjahr: keine Zuordnung zum Folgejahr.

    rows = await (await db.execute(
        'SELECT date, month, amount, direction, counterparty, purpose FROM bank_transaction '
        'WHERE year = ? ORDER BY date', (jahr,),
    )).fetchall()
    monate = {}
    owners = (str(profile.get('inhaber') or '').strip().lower(),)
    for row in rows:
        m = monate.setdefault(row['month'], {'monat': row['month'], 'saldo': 0.0, 'stand': row['date']})
        m['stand'] = row['date']
        if row['direction'] not in ('inflow', 'outflow'):
            m['saldo'] = None
            continue
        privat = finance_cockpit_repo.ist_privater_abfluss(row['counterparty'], row['purpose'], owners)
        # Dieselben Erkennungsregeln wie im Cockpit; Steuerzahlungen aller Bezugsjahre ausschließen.
        if tax_payment_repo._is_tax_candidate(row['counterparty'], row['purpose']):
            continue
        if row['direction'] == 'outflow' and privat:
            continue
        if m['saldo'] is not None:
            m['saldo'] += row['amount'] * (1 if row['direction'] == 'inflow' else -1)
    heute = datetime.date.today()
    letzter_monat = 0
    if rows:
        letztes_datum = datetime.date.fromisoformat(rows[-1]['date'])
        letzter_monat = letztes_datum.month - (letztes_datum.day < calendar.monthrange(jahr, letztes_datum.month)[1])
    monatswerte = [{**m, 'abgeschlossen': m['monat'] <= letzter_monat and datetime.date(jahr, m['monat'], 1) < heute.replace(day=1), 'saldo': round(m['saldo'], 2) if m['saldo'] is not None else None}
                  for _, m in sorted(monate.items())]
    abgeschlossen = [m for m in monatswerte if m['abgeschlossen']]
    if abgeschlossen and all(m['saldo'] is not None for m in abgeschlossen):
        ergebnis['ueberschussRuhigMonat'] = _wert(
            round(sum(m['saldo'] for m in abgeschlossen) / len(abgeschlossen), 2),
            'Bankbewegungen: Mittel der abgeschlossenen Monate ohne Steuerzahlungen und private Abflüsse; laufende betriebliche Kosten sind bereits abgezogen',
            max(m['stand'] for m in monatswerte),
        )
    ergebnis['ueberschussRuhigMonat']['monatswerte'] = monatswerte
    return ergebnis
