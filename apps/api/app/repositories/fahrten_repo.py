"""Persistenz des Fahrtenmoduls. Keine Schreibzugriffe auf Bank, Aufwand oder Vorsteuer."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from app.repositories.audit_repo import append_audit
from app.services.fahrten_abgleich import abgleich_tankungen_fahrten, km_pauschale_monat
from app.services.fahrten_bank import tankung_aus_bank

TABELLEN = {'fahrten': 'fahrt', 'tankbuchungen': 'tankbuchung'}


async def zeilen(db, sql, args=()):
    async with db.execute(sql, args) as cur:
        return [dict(r) for r in await cur.fetchall()]


async def import_csv(db, art, vorschau, schreiben=False):
    tabelle = TABELLEN[art]
    if schreiben and not db.in_transaction:
        await db.execute('BEGIN IMMEDIATE')
    vorhanden = {r['import_key'] for r in await zeilen(db, f'SELECT import_key FROM {tabelle}')}
    for z in vorschau['zeilen']:
        daten = z['daten']
        if daten is None:
            continue
        if daten['import_key'] in vorhanden:
            z.update(status='dublette', grund='Bereits importiert')
        elif schreiben:
            daten = {**daten, 'id': str(uuid4())}
            # SQLite REAL speichert die vorab validierten Dezimalzahlen. Berechnungen
            # lesen sie anschließend per Decimal(str(...)), nie über float-Summen.
            spalten = ', '.join(daten)
            await db.execute(f'INSERT INTO {tabelle} ({spalten}) VALUES ({", ".join("?" for _ in daten)})', tuple(daten.values()))
            await append_audit(db, entity_type=tabelle, entity_id=daten['id'], action='create', after=daten)
            vorhanden.add(daten['import_key'])
    zaehler = {s: sum(z['status'] == s for z in vorschau['zeilen']) for s in ('neu', 'dublette', 'fehler')}
    return {**vorschau, 'zaehler': zaehler}


async def monatszeilen(db, art, monat):
    return await zeilen(db, f'SELECT * FROM {TABELLEN[art]} WHERE substr(datum, 1, 7) = ? ORDER BY datum, id', (monat,))


async def fahrten_monat(db, monat):
    fahrten = await monatszeilen(db, 'fahrten', monat)
    return dict(fahrten=fahrten, km_gesamt=str(sum((Decimal(str(f['km'])) for f in fahrten), Decimal(0))),
                pauschale=km_pauschale_monat(fahrten, monat))


async def abgleich(db, monat):
    # Vorgeschichte einbeziehen, damit km_seit und der erste Tag an Monatsgrenzen stimmen.
    fahrten = await zeilen(db, 'SELECT * FROM fahrt WHERE substr(datum, 1, 7) <= ?', (monat,))
    tankungen = await zeilen(db, 'SELECT * FROM tankbuchung WHERE substr(datum, 1, 7) <= ?', (monat,))
    result = abgleich_tankungen_fahrten(tankungen, fahrten)
    result['zeilen'] = [r for r in result['zeilen'] if r['tankbuchung']['datum'][:7] == monat]
    result['ungeklaert'] = sum(r['ungeklaert'] for r in result['zeilen'])
    return result


async def bank_kandidaten(db, monat):
    # Filter am abgeleiteten Kartendatum, nicht am möglicherweise späteren Buchungstag.
    bank = await zeilen(db, """SELECT b.* FROM bank_transaction b
        WHERE (b.direction = 'outflow' OR b.direction IS NULL)
        AND NOT EXISTS (SELECT 1 FROM tankbuchung t WHERE t.bank_transaction_id = b.id)""")
    return [t for b in bank if (t := tankung_aus_bank(b)) and t['datum'][:7] == monat]


async def bank_import(db, ids):
    if not db.in_transaction:
        await db.execute('BEGIN IMMEDIATE')
    neu = dublette = 0
    for bid in dict.fromkeys(ids):
        if await zeilen(db, 'SELECT id FROM tankbuchung WHERE bank_transaction_id = ?', (bid,)):
            dublette += 1
            continue
        bank = await zeilen(db, 'SELECT * FROM bank_transaction WHERE id = ?', (bid,))
        t = tankung_aus_bank(bank[0]) if bank else None
        if not t:
            raise ValueError('Auswahl enthält keine gültige ausgehende Tankbuchung.')
        t['id'] = str(uuid4())
        await db.execute(f'INSERT INTO tankbuchung ({", ".join(t)}) VALUES ({", ".join("?" for _ in t)})', tuple(t.values()))
        await append_audit(db, entity_type='tankbuchung', entity_id=t['id'], action='create', after=t)
        neu += 1
    return dict(neu=neu, dublette=dublette)


async def patch_tankbuchung(db, tid, patch):
    if not db.in_transaction:
        await db.execute('BEGIN IMMEDIATE')
    rows = await zeilen(db, 'SELECT * FROM tankbuchung WHERE id = ?', (tid,))
    if not rows:
        raise KeyError(tid)
    vorher = rows[0]
    nachher = {**vorher, **patch}
    fid = nachher.get('bestaetigte_fahrt_id')
    fahrt = await zeilen(db, 'SELECT * FROM fahrt WHERE id = ?', (fid,)) if fid else []
    if fid:
        tag = date.fromisoformat(nachher['datum'])
        vortag = (tag - timedelta(days=1)).isoformat() if tag > date.min else ''
        if not fahrt or fahrt[0]['datum'] not in (nachher['datum'], vortag):
            raise ValueError('Bestätigte Fahrt muss am Kartendatum oder Vortag liegen.')
        if 'bestaetigte_fahrt_id' in patch:
            nachher['bestaetigte_fahrt_updated_at'] = fahrt[0]['updated_at']
        elif nachher['bestaetigte_fahrt_updated_at'] != fahrt[0]['updated_at']:
            nachher.update(bestaetigte_fahrt_id=None, bestaetigte_fahrt_updated_at=None, erledigt=0)
    else:
        nachher['bestaetigte_fahrt_updated_at'] = None
    if nachher['klassifikation'] == 'betrieblich' and nachher['erledigt'] and not nachher['bestaetigte_fahrt_id']:
        raise ValueError('Betrieblich und erledigt erfordert eine bestätigte Fahrt.')
    nachher['updated_at'] = datetime.now(timezone.utc).isoformat()
    felder = ('klassifikation', 'bestaetigte_fahrt_id', 'bestaetigte_fahrt_updated_at', 'erledigt', 'notiz', 'updated_at')
    await db.execute(f'UPDATE tankbuchung SET {", ".join(f + " = ?" for f in felder)} WHERE id = ?',
                     tuple(nachher[f] for f in felder) + (tid,))
    await append_audit(db, entity_type='tankbuchung', entity_id=tid, action='update', before=vorher, after=nachher)
    return nachher


async def loeschen(db, art, rid):
    if not db.in_transaction:
        await db.execute('BEGIN IMMEDIATE')
    tabelle = TABELLEN[art]
    rows = await zeilen(db, f'SELECT * FROM {tabelle} WHERE id = ?', (rid,))
    if not rows:
        raise KeyError(rid)
    if art == 'fahrten':
        for tank in await zeilen(db, 'SELECT * FROM tankbuchung WHERE bestaetigte_fahrt_id = ?', (rid,)):
            # Vor ON DELETE SET NULL die CHECK-Bedingung erfüllen, in derselben Transaktion.
            await patch_tankbuchung(db, tank['id'], dict(bestaetigte_fahrt_id=None, erledigt=False))
    await db.execute(f'DELETE FROM {tabelle} WHERE id = ?', (rid,))
    await append_audit(db, entity_type=tabelle, entity_id=rid, action='tombstone', before=rows[0])
