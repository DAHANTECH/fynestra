"""Datenbankzugriff des Moduls Belegprüfung.

Die fachlichen Regeln stehen in `services/beleg_pruefung.py`; hier liegt nur der
Weg in die und aus der Datenbank plus die Integritätsprüfungen, die eine
Entscheidung erfüllen muss, bevor sie geschrieben werden darf.
"""
from __future__ import annotations

import json

import aiosqlite

from app.services.beleg_pruefung import (
    DUBLETTEN_OPTIONEN,
    STANDARDFRAGE_DUBLETTE,
    belege_mit_rollenstreit,
    ist_nicht_loeschbar,
    normalisiere_guid,
)

ERGEBNISSE = ('entfernen', 'alle_behalten', 'komplett_entfernen', 'vertagt', 'sonstiges')

# Status, in dem ein Fall noch Arbeit bedeutet. Grundlage des Fortschritts und
# der Vorauswahl in der Liste.
OFFENE_STATUS = ('offen', 'konflikt', 'vertagt')


class EntscheidungUngueltig(ValueError):
    """Die Entscheidung passt nicht zum Fall - sie darf nicht gespeichert werden."""


def _zeile_zu_fall(zeile: aiosqlite.Row) -> dict:
    # Frage/Optionen von Dublettenfällen kommen bewusst aus der AKTUELLEN
    # Konstante, nicht aus dem beim Import eingefrorenen `frage`/`optionen_json`-
    # Snapshot: eine Textkorrektur soll für alle
    # bereits importierten Fälle sofort gelten, ohne die Entscheidungsdaten
    # (ergebnis/behalten_id/entfernen_ids/notiz - eigene Spalten/Tabelle) anzurühren.
    # Für 'fachlich'-Fälle bleibt der Import-Snapshot massgeblich - dort ist die
    # Frage tatsächlich je Fall verschieden (siehe beleg_pruefung.py).
    ist_dublette = zeile['art'] == 'dublette'
    return {
        'id': zeile['id'],
        'art': zeile['art'],
        'beleg_ids': json.loads(zeile['beleg_ids_json']),
        'dateien': json.loads(zeile['dateien_json']),
        'frage': STANDARDFRAGE_DUBLETTE if ist_dublette else zeile['frage'],
        'optionen': list(DUBLETTEN_OPTIONEN) if ist_dublette else json.loads(zeile['optionen_json']),
        'periode_von': zeile['periode_von'],
        'periode_bis': zeile['periode_bis'],
        'status': zeile['status'],
        'vollziehbar': bool(zeile['vollziehbar']),
        'hinweis': zeile['hinweis'],
        'von_mensch': bool(zeile['von_mensch']),
        'gruppe_vollstaendig': bool(zeile['gruppe_vollstaendig']),
        'konflikt_grund': zeile['konflikt_grund'],
        'ergebnis': zeile['ergebnis'],
        'antwort_text': zeile['antwort_text'] or '',
        'behalten_id': zeile['behalten_id'],
        'entfernen_ids': json.loads(zeile['entfernen_ids_json'] or '[]'),
        'notiz': zeile['notiz'] or '',
        'herkunft': zeile['herkunft'],
        'entschieden_am': zeile['entschieden_am'],
    }


_BASIS_ABFRAGE = """
    SELECT f.id, f.art, f.beleg_ids_json, f.dateien_json, f.frage, f.optionen_json,
           f.periode_von, f.periode_bis, f.status, f.vollziehbar, f.hinweis, f.von_mensch,
           f.gruppe_vollstaendig, f.konflikt_grund,
           e.ergebnis, e.antwort_text, e.behalten_id, e.entfernen_ids_json,
           e.notiz, e.herkunft, e.entschieden_am
    FROM beleg_pruefung_fall f
    LEFT JOIN beleg_pruefung_entscheidung e ON e.fall_id = f.id
"""


async def liste_faelle(
    db: aiosqlite.Connection,
    status: str | None = None,
    art: str | None = None,
    periode: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> list[dict]:
    """Fälle der Warteschlange.

    Sortierung: Konflikte zuerst. Sie sind die einzigen Fälle, in denen bereits
    zweimal gegensätzlich entschieden wurde, und tragen deshalb das grösste
    Risiko einer falschen Entfernung in DATEV.
    """
    bedingungen: list[str] = []
    werte: list[object] = []
    if status:
        bedingungen.append('f.status = ?')
        werte.append(status)
    if art:
        bedingungen.append('f.art = ?')
        werte.append(art)
    if periode:
        # Ein Fall zählt zur Periode, wenn sie in seinen Zeitraum fällt. Beim
        # Mehrmonats-Modus deckt ein Fall mehrere Monate ab; ein Gleichheitstest
        # auf periode_von würde ihn in jedem Folgemonat unterschlagen.
        bedingungen.append('? BETWEEN f.periode_von AND f.periode_bis')
        werte.append(periode)

    sql = _BASIS_ABFRAGE
    if bedingungen:
        sql += ' WHERE ' + ' AND '.join(bedingungen)
    sql += """
        ORDER BY CASE f.status WHEN 'konflikt' THEN 0 WHEN 'offen' THEN 1
                               WHEN 'vertagt' THEN 2 ELSE 3 END,
                 f.periode_von, f.id
        LIMIT ? OFFSET ?
    """
    werte.extend([max(1, min(limit, 1000)), max(0, offset)])

    db.row_factory = aiosqlite.Row
    async with db.execute(sql, werte) as zeiger:
        return [_zeile_zu_fall(z) for z in await zeiger.fetchall()]


async def hole_fall(db: aiosqlite.Connection, fall_id: str) -> dict | None:
    db.row_factory = aiosqlite.Row
    async with db.execute(_BASIS_ABFRAGE + ' WHERE f.id = ?', (fall_id,)) as zeiger:
        zeile = await zeiger.fetchone()
    return _zeile_zu_fall(zeile) if zeile else None


async def hole_quellstaende(db: aiosqlite.Connection, fall_id: str) -> list[dict]:
    """Die übernommenen Stände eines Falls - bei Konflikt die einzige Erklärung.

    Ohne sie stünde im Fokus-Modus nur 'konflikt', ohne dass jemand sehen könnte,
    welche Läufe was gesagt haben.
    """
    db.row_factory = aiosqlite.Row
    async with db.execute(
        """SELECT quelldatei, quell_gruppen_id, quell_antwort, ergebnis,
                  behalten_id, entfernen_ids_json, erfasst_am
           FROM beleg_pruefung_quelle WHERE fall_id = ?
           ORDER BY quelldatei, quell_gruppen_id""",
        (fall_id,),
    ) as zeiger:
        return [
            {
                'quelldatei': z['quelldatei'],
                'quell_gruppen_id': z['quell_gruppen_id'],
                'quell_antwort': z['quell_antwort'],
                'ergebnis': z['ergebnis'],
                'behalten_id': z['behalten_id'],
                'entfernen_ids': json.loads(z['entfernen_ids_json'] or '[]'),
                'erfasst_am': z['erfasst_am'],
            }
            for z in await zeiger.fetchall()
        ]


async def fortschritt(db: aiosqlite.Connection, periode: str | None = None) -> dict:
    """Zahlen für die Fortschrittsanzeige ('12 von 47')."""
    sql = 'SELECT status, COUNT(*) AS anzahl FROM beleg_pruefung_fall'
    werte: list[object] = []
    if periode:
        sql += ' WHERE ? BETWEEN periode_von AND periode_bis'
        werte.append(periode)
    sql += ' GROUP BY status'

    db.row_factory = aiosqlite.Row
    async with db.execute(sql, werte) as zeiger:
        je_status = {z['status']: z['anzahl'] for z in await zeiger.fetchall()}

    gesamt = sum(je_status.values())
    offen = sum(je_status.get(s, 0) for s in OFFENE_STATUS)
    return {
        'gesamt': gesamt,
        'erledigt': gesamt - offen,
        'offen': offen,
        'konflikt': je_status.get('konflikt', 0),
        'vertagt': je_status.get('vertagt', 0),
    }


def _pruefe_entscheidung(fall: dict, ergebnis: str, behalten_id: str | None,
                         entfernen_ids: list[str], antwort_text: str) -> tuple[str | None, list[str]]:
    """Eine Entscheidung gegen ihren Fall prüfen.

    Das ist die wichtigste Schranke dieses Moduls. Ohne sie könnte über die
    Schnittstelle ein Auftrag entstehen, Belege zu entfernen, die gar nicht zu
    diesem Fall gehören - und der spätere Vollzug würde ihn ausführen, weil die
    Zugehörigkeit dort nicht mehr prüfbar ist.
    """
    if ergebnis not in ERGEBNISSE:
        raise EntscheidungUngueltig(f'Unbekanntes Ergebnis: {ergebnis}')

    # Von diesem Fall sind nur die Löschkandidaten bekannt, nicht die ganze
    # Gruppe. Ein Auftrag zum Entfernen träfe dann eine Teilmenge und liesse den
    # unbekannten Keeper stehen, über den nie entschieden wurde.
    if not fall.get('gruppe_vollstaendig', True) and ergebnis in ('entfernen', 'komplett_entfernen'):
        raise EntscheidungUngueltig(
            'Von diesem Fall ist die vollständige Gruppe nicht bekannt - '
            'ein Auftrag zum Entfernen ist darauf nicht zulässig')

    # Die Quelle meldet den Beleg als gebucht und damit nicht löschbar
    # ('gebucht - nicht löschbar, Partner prüfen'). Diese Schranke gehört
    # hierher und nicht nur ins Frontend: dort sperrt sie lediglich einen Knopf,
    # ein direkter oder veralteter Client käme daran vorbei (Codex-Fund P1,
    # Bedienleisten-Review). Bewusst Freitext-Erkennung - einen strukturierten
    # Buchungsstatus gibt es weder hier noch in den Quell-JSONs; sie SPERRT nur
    # und gibt nie frei, greift das Muster nicht, bleibt alles wie bisher.
    if ergebnis in ('entfernen', 'komplett_entfernen') \
            and ist_nicht_loeschbar(fall.get('hinweis')):
        raise EntscheidungUngueltig(
            'Dieser Beleg ist als nicht löschbar gemeldet - '
            'ein Auftrag zum Entfernen ist darauf nicht zulässig')

    erlaubt = {normalisiere_guid(g) for g in fall['beleg_ids']}
    keeper = normalisiere_guid(behalten_id) if behalten_id else None
    weg = [normalisiere_guid(g) for g in entfernen_ids]

    if ergebnis in ('alle_behalten', 'komplett_entfernen', 'vertagt') and keeper:
        raise EntscheidungUngueltig(f"'{ergebnis}' verträgt keinen Keeper")
    if ergebnis == 'entfernen':
        if not keeper:
            raise EntscheidungUngueltig("'entfernen' verlangt einen Beleg, der bleibt")
        if not weg:
            raise EntscheidungUngueltig("'entfernen' verlangt mindestens einen Beleg, der weg soll")
    if ergebnis == 'sonstiges' and not antwort_text.strip():
        raise EntscheidungUngueltig("'sonstiges' verlangt einen Antworttext")
    # 'komplett_entfernen' heisst, dass die GANZE Gruppe nicht nach DATEV gehört.
    # Eine Teilmenge wäre ein anderer, stillschweigend engerer Auftrag - und der
    # Vollzug könnte nicht erkennen, dass etwas fehlt.
    if ergebnis == 'komplett_entfernen':
        # Ohne diese Schranke bestuende der Gleichheitstest bei einem fachlichen
        # Fall trivial (beide Mengen leer) und es entstuende ein Auftrag zum
        # Entfernen ohne einen einzigen Zielbeleg.
        if not erlaubt:
            raise EntscheidungUngueltig(
                "'komplett_entfernen' setzt einen Fall mit bekannten Belegen voraus")
        if set(weg) != erlaubt:
            raise EntscheidungUngueltig(
                "'komplett_entfernen' verlangt alle Belege des Falls als Ziel")
    # 'vertagt' ist ausdrücklich keine Entscheidung. Zielbelege daran zu hängen
    # würde einen Auftrag hinterlassen, den niemand getroffen hat.
    if ergebnis == 'vertagt' and weg:
        raise EntscheidungUngueltig("'vertagt' verträgt keine Belege, die weg sollen")
    # 'sonstiges' trägt seine Bedeutung im Wortlaut, nicht in einer Zielmenge.
    if ergebnis == 'sonstiges' and weg:
        raise EntscheidungUngueltig("'sonstiges' verträgt keine Belege, die weg sollen")

    if keeper and keeper not in erlaubt:
        raise EntscheidungUngueltig('Der bleibende Beleg gehört nicht zu diesem Fall')
    fremd = [g for g in weg if g not in erlaubt]
    if fremd:
        raise EntscheidungUngueltig(f'Diese Belege gehören nicht zu diesem Fall: {", ".join(fremd)}')
    if keeper and keeper in weg:
        raise EntscheidungUngueltig('Derselbe Beleg kann nicht bleiben und weg sein')

    # 'alle_behalten' mit gefüllter Entfernen-Liste wäre ein Widerspruch in sich
    # und würde den Vollzug zum Entfernen veranlassen, obwohl nichts weg soll.
    if ergebnis == 'alle_behalten' and weg:
        raise EntscheidungUngueltig("'alle_behalten' verträgt keine Belege, die weg sollen")

    return keeper, sorted(set(weg))


async def _pruefe_rollenstreit(db: aiosqlite.Connection, fall: dict, ergebnis: str,
                               keeper: str | None, weg: list[str]) -> None:
    """Die neue Entscheidung gegen alle anderen geltenden prüfen.

    Die Fälle überlappen sich über gemeinsame Belege, weil 8766 die Gruppen
    zwischen den Läufen anders geschnitten hat. Ohne diese Prüfung könnte ein
    Mensch in zwei Fällen nacheinander gegensätzlich entscheiden - jede für sich
    zulässig, zusammen aber ein Auftrag, denselben Beleg zu behalten und zu
    entfernen. Der Endzustand in DATEV wäre dann von der Reihenfolge abhängig.

    Abgewiesen statt automatisch markiert: der Mensch steht gerade davor und kann
    den anderen Fall aufsuchen. Ihn stillschweigend mit auf 'konflikt' zu setzen
    würde eine bereits getroffene Entscheidung hinter seinem Rücken entwerten.
    """
    db.row_factory = aiosqlite.Row
    async with db.execute(
        """SELECT e.fall_id, e.ergebnis, e.behalten_id, e.entfernen_ids_json,
                  f.beleg_ids_json
           FROM beleg_pruefung_entscheidung e
           JOIN beleg_pruefung_fall f ON f.id = e.fall_id
           WHERE e.fall_id <> ?""",
        (fall['id'],),
    ) as zeiger:
        andere = [
            {'fall_id': z['fall_id'], 'ergebnis': z['ergebnis'], 'behalten_id': z['behalten_id'],
             'entfernen_ids': json.loads(z['entfernen_ids_json'] or '[]'),
             'beleg_ids': json.loads(z['beleg_ids_json'] or '[]')}
            for z in await zeiger.fetchall()
        ]

    neu = {'fall_id': fall['id'], 'ergebnis': ergebnis, 'behalten_id': keeper,
           'entfernen_ids': weg, 'beleg_ids': fall['beleg_ids']}
    strittig = belege_mit_rollenstreit([*andere, neu])
    betroffen = {guid: faelle for guid, faelle in strittig.items() if fall['id'] in faelle}
    if betroffen:
        guid, faelle = next(iter(betroffen.items()))
        gegner = sorted(faelle - {fall['id']})
        raise EntscheidungUngueltig(
            f'Beleg {guid} ist bereits in einem anderen Fall entgegengesetzt entschieden '
            f'({", ".join(gegner)}). Bitte dort zuerst klären.')


async def setze_entscheidung(
    db: aiosqlite.Connection,
    fall_id: str,
    ergebnis: str,
    antwort_text: str = '',
    behalten_id: str | None = None,
    entfernen_ids: list[str] | None = None,
    notiz: str = '',
) -> dict | None:
    """Die geltende Entscheidung eines Falls setzen oder ersetzen.

    Überschreibt bewusst auch eine übernommene Entscheidung: der Mensch ist die
    höhere Instanz. Die Herkunft wechselt dabei auf 'fynestra', damit ein
    späterer Übernahmelauf diese Entscheidung nicht wieder zurückdreht.
    """
    fall = await hole_fall(db, fall_id)
    if fall is None:
        return None

    keeper, weg = _pruefe_entscheidung(fall, ergebnis, behalten_id, entfernen_ids or [], antwort_text)
    await _pruefe_rollenstreit(db, fall, ergebnis, keeper, weg)

    await db.execute(
        """INSERT INTO beleg_pruefung_entscheidung
           (fall_id, ergebnis, antwort_text, behalten_id, entfernen_ids_json,
            notiz, herkunft, entschieden_am)
           VALUES (?, ?, ?, ?, ?, ?, 'fynestra', datetime('now'))
           ON CONFLICT(fall_id) DO UPDATE SET
             ergebnis           = excluded.ergebnis,
             antwort_text       = excluded.antwort_text,
             behalten_id        = excluded.behalten_id,
             entfernen_ids_json = excluded.entfernen_ids_json,
             notiz              = excluded.notiz,
             herkunft           = 'fynestra',
             entschieden_am     = excluded.entschieden_am""",
        (fall_id, ergebnis, antwort_text, keeper, json.dumps(weg, ensure_ascii=False), notiz),
    )
    # Ein entschiedener Fall ist nicht mehr strittig: die menschliche Entscheidung
    # löst den Konflikt auf, sonst bliebe er für immer in der Warteschlange.
    # `von_mensch` bleibt danach dauerhaft gesetzt und schützt den Fall auch dann
    # vor einem erneuten Übernahmelauf, wenn die Entscheidung zurückgenommen wird.
    await db.execute(
        'UPDATE beleg_pruefung_fall SET status = ?, von_mensch = 1 WHERE id = ?',
        ('vertagt' if ergebnis == 'vertagt' else 'entschieden', fall_id),
    )
    return await hole_fall(db, fall_id)


async def entferne_entscheidung(db: aiosqlite.Connection, fall_id: str) -> dict | None:
    """Eine Entscheidung zurücknehmen.

    Der Fall fällt in den Zustand zurück, den die übernommenen Stände hergeben:
    gab es dort einen Widerspruch, ist er wieder 'konflikt' - sonst wäre der
    Widerspruch nach einmaligem Zurücknehmen unsichtbar und der Fall sähe
    harmlos aus.
    """
    fall = await hole_fall(db, fall_id)
    if fall is None:
        return None

    await db.execute('DELETE FROM beleg_pruefung_entscheidung WHERE fall_id = ?', (fall_id,))

    staende = await hole_quellstaende(db, fall_id)
    # Wie in QuellStand.kern: bei 'sonstiges' traegt allein der Wortlaut die
    # Bedeutung, sonst gaelten zwei verschiedene Freitextantworten als einig.
    kerne = {
        (s['ergebnis'], s['behalten_id'], tuple(s['entfernen_ids']),
         s['quell_antwort'].strip() if s['ergebnis'] == 'sonstiges' else '')
        for s in staende
    }
    # `von_mensch` wird auch HIER gesetzt, nicht nur beim Entscheiden. Wer eine
    # uebernommene Entscheidung direkt zuruecknimmt, hat vorher nie ein PUT
    # ausgeloest; ohne diese Zeile bliebe der Grabstein leer und der naechste
    # Uebernahmelauf schriebe genau die Entscheidung zurueck, die gerade verworfen
    # wurde. Das Zuruecknehmen IST eine menschliche Entscheidung.
    await db.execute(
        'UPDATE beleg_pruefung_fall SET status = ?, von_mensch = 1 WHERE id = ?',
        ('konflikt' if len(kerne) > 1 else 'offen', fall_id),
    )
    return await hole_fall(db, fall_id)
