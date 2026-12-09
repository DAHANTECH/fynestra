"""Plausibilität und Kilometerpauschale, ohne Buchungen oder geschätzte Werte."""
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
import re

KM_SATZ = Decimal('0.30')
_TOLERANZ = timedelta(minutes=60)


def fahrtfenster(fahrt: dict) -> tuple[datetime, datetime] | None:
    if not fahrt.get('abfahrt') or not fahrt.get('ankunft'):
        return None
    start = datetime.fromisoformat(f"{fahrt['datum']}T{fahrt['abfahrt']}")
    ende = datetime.fromisoformat(f"{fahrt['datum']}T{fahrt['ankunft']}")
    if ende < start:
        ende += timedelta(days=1)
    return start, ende


def bestaetigung_gueltig(tank: dict, fahrt: dict) -> bool:
    return bool(tank.get('bestaetigte_fahrt_id') == fahrt['id']
                and tank.get('bestaetigte_fahrt_updated_at')
                and tank['bestaetigte_fahrt_updated_at'] == fahrt.get('updated_at'))


def ort_passt(tank: dict, fahrt: dict) -> bool:
    tokens = re.findall(r'[^\W_]+', (tank.get('ort', '') + ' ' + tank.get('plz', '')).casefold())
    strecke = set(re.findall(r'[^\W_]+', (fahrt.get('start', '') + ' ' + fahrt.get('ziel', '')).casefold()))
    return any(t in strecke for t in tokens if (len(t) >= 4 and t.isalpha()) or (len(t) == 5 and t.isdigit()))


def _kandidaten(tank: dict, fahrten: list[dict]) -> list[dict]:
    tag = date.fromisoformat(tank['datum'])
    vortag = (tag - timedelta(days=1)).isoformat() if tag > date.min else ''
    result = []
    for f in fahrten:
        fenster = fahrtfenster(f)
        if f['datum'] == tank['datum'] or (f['datum'] == vortag and (fenster is None
                or (fenster[1] + _TOLERANZ).date() >= tag)):
            result.append({**f, 'fenster': (f'{(fenster[0] - _TOLERANZ):%d.%m. %H:%M} bis '
                            f'{(fenster[1] + _TOLERANZ):%d.%m. %H:%M}') if fenster else 'nicht ermittelbar'})
    return result


def _einzeln(tank: dict, fahrten: list[dict], tankungen: list[dict]) -> dict:
    kandidaten = _kandidaten(tank, fahrten)
    result = dict(tankbuchung=tank, status='OFFEN', grund='', fahrt=None,
                  kandidaten=kandidaten, km_seit=None)

    def antwort(status, grund, fahrt=None):
        return {**result, 'status': status, 'grund': grund, 'fahrt': fahrt}

    if not kandidaten:
        if not any(f['datum'][:7] == tank['datum'][:7] for f in fahrten):
            return antwort('OFFEN', 'Keine Fahrten für diesen Monat erfasst')
        return antwort('WIDERSPRUCH', 'Keine Fahrt am Kartendatum')
    if tank.get('anbieter') and any(
            t['id'] != tank['id'] and t['datum'] == tank['datum']
            and t.get('anbieter', '').casefold() == tank['anbieter'].casefold()
            and t.get('ort') != tank.get('ort')
            and (not t.get('uhrzeit') or not tank.get('uhrzeit') or t['uhrzeit'] == tank['uhrzeit'])
            for t in tankungen):
        return antwort('WIDERSPRUCH', 'Tankort mehrdeutig: gleiche Marke ohne trennende Uhrzeit')
    if not tank.get('uhrzeit'):
        return antwort('OFFEN', 'Uhrzeit nicht ermittelbar')
    zeit = datetime.fromisoformat(f"{tank['datum']}T{tank['uhrzeit']}")
    passend = [f for f in kandidaten if (w := fahrtfenster(f))
               and w[0] - _TOLERANZ <= zeit <= w[1] + _TOLERANZ]
    if not passend:
        if any(fahrtfenster(f) is None for f in kandidaten):
            return antwort('OFFEN', 'Fahrtfenster nicht ermittelbar: Abfahrt oder Ankunft fehlt')
        return antwort('WIDERSPRUCH', 'Tankzeit außerhalb des Fahrtfensters (plus/minus 1 Stunde)')

    def rang(f):
        start, ende = fahrtfenster(f)
        abstand = max((start - zeit).total_seconds(), (zeit - ende).total_seconds(), 0)
        return abstand, f['datum'], f['abfahrt'], f['id']

    passend.sort(key=rang)
    # Ein Ortsnachweis darf zu einer anderen passenden Fahrt gehören; dann diese anzeigen.
    belegt = [f for f in passend if bestaetigung_gueltig(tank, f) or ort_passt(tank, f)]
    if belegt:
        return antwort('OK', 'Zeitfenster und Strecke belegt', belegt[0])
    return antwort('OFFEN', 'Ort liegt nicht erkennbar auf der Strecke', passend[0])


def abgleich_tankungen_fahrten(tankungen: list[dict], fahrten: list[dict]) -> dict:
    sortiert = sorted(tankungen, key=lambda t: (t['datum'], t.get('uhrzeit') or '', t['id']))
    result = [_einzeln(t, fahrten, tankungen) for t in sortiert]
    fahrten_sortiert = sorted(fahrten, key=lambda f: (f['datum'], f.get('abfahrt') or '', f['id']))
    position = {f['id']: i for i, f in enumerate(fahrten_sortiert)}
    for vorher, jetzt in zip(result, result[1:]):
        a, b = vorher['fahrt'], jetzt['fahrt']
        if a and b and vorher['status'] == jetzt['status'] == 'OK':
            links, rechts = position[a['id']], position[b['id']]
            if links < rechts:
                zwischen = fahrten_sortiert[links + 1:rechts + 1]
                if all(fahrtfenster(f) for f in zwischen):
                    jetzt['km_seit'] = str(sum((Decimal(str(f['km'])) for f in zwischen), Decimal(0)))
    for r in result:
        t = r['tankbuchung']
        bestaetigt = any(bestaetigung_gueltig(t, f) for f in r['kandidaten'])
        r['bestaetigt'] = bestaetigt
        r['ungeklaert'] = (r['status'] != 'OK' or
                          (not t.get('erledigt') and t.get('klassifikation') == 'betrieblich' and not bestaetigt))
    return dict(zeilen=result, ungeklaert=sum(r['ungeklaert'] for r in result))


def km_pauschale_monat(fahrten: list[dict], monat: str) -> dict:
    alle = [f for f in fahrten if f['datum'][:7] == monat]
    betriebliche = [f for f in alle if f['betrieblich']]
    km = sum((Decimal(str(f['km'])) for f in betriebliche), Decimal(0)) if alle else None
    return dict(monat=monat, anzahl=len(betriebliche), km=str(km) if km is not None else None,
                satz=str(KM_SATZ), pauschale=str((km * KM_SATZ).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))
                if km is not None else None, hinweis='' if alle else 'Keine Fahrten erfasst')
