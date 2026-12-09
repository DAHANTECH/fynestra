"""Einmalige Übernahme der Prüfserver-Ergebnisse in den einen Speicherort.

Liest die Ergebnis-JSONs von Port 8766 (und, falls vorhanden, die zugehörigen
prüffälle_<monat>.json), bündelt sie über den Fallkennung-Fingerabdruck und legt
sie in beleg_pruefung_fall / _entscheidung / _quelle ab.

Kernregel: Widersprechen sich zwei Stände desselben Falls, wird KEINE Entscheidung
geschrieben. Der Fall bekommt den Status 'konflikt' und geht zurück an den
Menschen. Die widersprechenden Stände bleiben im Quellprotokoll sichtbar.

Der Lauf ist wiederholbar: Fälle werden über ihre Kennung aktualisiert, Quellstände
über UNIQUE(fall_id, quelldatei, quell_gruppen_id) entdoppelt. Eine in FYNESTRA
selbst getroffene Entscheidung wird NIE von einem erneuten Lauf überschrieben -
sonst würde die Übernahme spätere Handarbeit stillschweigend zurückdrehen.

Aufruf:
    python scripts/import_belegpruefung.py --quelle <verzeichnis> [--trocken]
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.services.beleg_pruefung import (  # noqa: E402
    als_json,
    belege_mit_rollenstreit,
    fasse_faelle_zusammen,
    hinweise_je_fall,
    ist_nicht_loeschbar,
    lies_ergebnis_datei,
    normalisiere_guid,
    reichere_fachfaelle_an,
)

ERGEBNIS_MUSTER = 'Prüfung_Ergebnis*.json'
FACHFALL_MUSTER = 'prüffälle_*.json'
ZUSATZGRUPPEN_MUSTER = 'Zusatzgruppen_*.json'


def _ist_sicherungskopie(pfad: Path) -> bool:
    """Sicherungskopien (.bak, .bak-vor-tausch) sind ältere Stände derselben Datei.

    Sie mitzulesen würde überholte Zwischenstände als gleichrangige Meinung in die
    Konflikterkennung tragen und massenhaft Scheinkonflikte erzeugen.
    """
    return '.bak' in pfad.name


def lade_quellen(verzeichnis: Path):
    """Alle Ergebnis-Stände eines Verzeichnisses einlesen."""
    staende = []
    dateien = sorted(p for p in verzeichnis.glob(ERGEBNIS_MUSTER) if not _ist_sicherungskopie(p))
    for pfad in dateien:
        inhalt = json.loads(pfad.read_text(encoding='utf-8'))
        gelesen = lies_ergebnis_datei(inhalt, pfad.name)

        # Passende Prüffall-Datei suchen: gleiche Periode, anderes Präfix.
        monat = str(inhalt.get('monat') or '').strip()
        for fachpfad in sorted(verzeichnis.glob(FACHFALL_MUSTER)):
            if monat and monat in fachpfad.stem:
                roh = json.loads(fachpfad.read_text(encoding='utf-8'))
                nach_id = {str(e.get('id')): e for e in roh if isinstance(e, dict) and e.get('id')}
                gelesen = reichere_fachfaelle_an(gelesen, nach_id, pfad.name)
                break
        staende.extend(gelesen)

    # Hinweise aus allen Zusatzgruppen-Dateien einsammeln. Sie sind nach der
    # GUID-Menge geschluesselt und damit lauf-unabhaengig zuzuordnen.
    hinweise: dict[str, str] = {}
    for pfad in sorted(verzeichnis.glob(ZUSATZGRUPPEN_MUSTER)):
        if _ist_sicherungskopie(pfad):
            continue
        roh = json.loads(pfad.read_text(encoding='utf-8'))
        if isinstance(roh, list):
            hinweise.update(hinweise_je_fall(roh))

    return staende, [p.name for p in dateien], hinweise


def bekannte_belege(db: sqlite3.Connection) -> set[str]:
    """Alle DATEV-Beleg-GUIDs, die FYNESTRA aus den DATEV-Exporten kennt."""
    zeilen = db.execute(
        "SELECT DISTINCT beleg_id FROM datev_document_export_row WHERE beleg_id <> ''"
    ).fetchall()
    return {normalisiere_guid(z[0]) for z in zeilen}


def schreibe(db: sqlite3.Connection, faelle, bekannt: set[str], hinweise: dict[str, str],
             trocken: bool, gelesene_dateien: list[str] | None = None) -> dict:
    dateien_menge = set(gelesene_dateien or [])
    zahlen = {'faelle': 0, 'entschieden': 0, 'konflikt': 0, 'nicht_vollziehbar': 0,
              'quellstaende': 0, 'handarbeit_geschont': 0, 'mit_hinweis': 0, 'gesperrt_gebucht': 0,
              'gesperrt_handarbeit': 0,
              'rollenstreit': 0, 'unvollstaendig_offen': 0, 'entwertet': 0,
              'konflikt_aus_protokoll': 0}

    # (quelldatei, gruppen_id) -> fall_id dieses Laufs. Grundlage des Abgleichs
    # am Ende: aendert eine Quellkorrektur die Fallkennung, muss der alte Fall
    # seine uebernommene Entscheidung verlieren.
    gesehen: dict[tuple[str, str], str] = {}

    # Dieselben Identitaeten, aber VOLLSTAENDIG und vorab: waehrend der Schleife
    # ist `gesehen` erst halb gefuellt, ein frueh gepruefter Fall saehe spaetere
    # Staende faelschlich als entfallen an.
    aktuell = {(s.quelldatei, s.quell_gruppen_id) for f in faelle for s in f.staende}

    for fall in faelle:
        # Vollziehbar nur, wenn JEDER beteiligte Beleg in FYNESTRA bekannt ist.
        # Teilweise bekannt reicht nicht: ein Auftrag zum Entfernen, dessen Ziel
        # das System nicht kennt, ist nicht ausführbar und darf nicht so aussehen.
        # Fachliche Prüffälle sind davon ausgenommen: sie benennen ihre Belege
        # über Dateinamen statt GUIDs, haben also nie welche zu kennen. Die
        # GUID-Regel auf sie anzuwenden hiesse, jeden fachlichen Fall dauerhaft
        # als nicht vollziehbar zu führen - er ist aber beantwortbar, nur eben
        # ohne Löschauftrag.
        vollziehbar = (fall.art == 'fachlich'
                       or (bool(fall.beleg_ids) and all(g in bekannt for g in fall.beleg_ids)))
        if not vollziehbar:
            zahlen['nicht_vollziehbar'] += 1

        geltend = fall.geltender_stand
        # Von dieser Gruppe sind nur die Loeschkandidaten bekannt. Ueber Belege,
        # die man nicht kennt, laesst sich keine geltende Entscheidung fuehren:
        # ein 'alle behalten' wuerde nur die BEKANNTEN Belege schuetzen, und ein
        # spaeterer vollstaendiger Lauf duerfte den unbekannten entfernen, ohne
        # dass die Rollenpruefung etwas bemerkt. Der Stand bleibt im
        # Herkunftsprotokoll sichtbar, der Fall geht offen in die Warteschlange.
        if not fall.gruppe_vollstaendig:
            geltend = None
            status = 'offen'
            zahlen['unvollstaendig_offen'] += 1
        elif fall.strittig:
            status = 'konflikt'
            zahlen['konflikt'] += 1
        elif geltend is not None and geltend.ergebnis == 'vertagt':
            status = 'vertagt'
        else:
            status = 'entschieden'

        hinweis = hinweise.get(fall.fall_id, '')
        # Die Sperre gibt nie frei: Der Hinweis kommt aus der OPTIONALEN
        # Zusatzgruppen-Datei. Fehlt sie einem späteren Lauf, käme der Fall ohne
        # Hinweis an, der Upsert unten schriebe den gespeicherten Sperr-Hinweis
        # leer und die Löschentscheidung würde wieder angelegt (Codex-Fund P1,
        # Runde 4). Ein bestehender Sperr-Hinweis bleibt deshalb stehen, solange
        # der Lauf keinen eigenen Sperr-Hinweis mitbringt; ein neuer, anderer
        # Hinweis wird davor gestellt statt verworfen (Runde 5) - idempotent,
        # damit wiederholte Läufe den Text nicht aufblähen.
        if not ist_nicht_loeschbar(hinweis):
            gespeichert = db.execute(
                'SELECT hinweis FROM beleg_pruefung_fall WHERE id = ?', (fall.fall_id,),
            ).fetchone()
            if gespeichert is not None and ist_nicht_loeschbar(gespeichert[0]):
                alt = gespeichert[0]
                hinweis = alt if (not hinweis or hinweis in alt) else f'{hinweis} | {alt}'
        if hinweis:
            zahlen['mit_hinweis'] += 1

        # Der Widerspruch muss auch die Stände einbeziehen, die dieser Lauf
        # NICHT gelesen hat. Fehlt eine der beiden Quelldateien eines
        # strittigen Falls, enthält fall.staende nur noch den gelesenen Stand
        # und der Fall sähe einig aus - ein unvollständiger Quellpfad würde
        # so aus einem bewahrten Konflikt eine geltende Löschentscheidung
        # machen. Die Gegenseite steht noch im Herkunftsprotokoll; genau dafür
        # ist es da. Die Prüfung liest nur fremde Stände (die eigenen sind in
        # fall.staende) und läuft deshalb VOR dem Schreiben - und VOR der
        # Löschsperre: 'konflikt' ist der stärkere Zustand, er darf nicht
        # hinter einem 'offen' verschwinden (Codex-Fund P2, Runde 4).
        if geltend is not None and _widerspricht_dem_protokoll(
                db, fall, geltend, aktuell, dateien_menge):
            geltend = None
            status = 'konflikt'
            zahlen['konflikt_aus_protokoll'] += 1

        # ⛔ Dieselbe Schranke wie im Schreibpfad der Schnittstelle
        # (_pruefe_entscheidung): Meldet die Quelle den Beleg als gebucht und
        # nicht löschbar, darf daraus KEINE geltende Löschentscheidung werden.
        # Dieser Weg schreibt direkt per SQL und lief bisher an der Prüfung
        # vorbei - genau so ist der bestehende Fall f6305b73 entstanden, der als
        # 'entschieden/entfernen' im Bestand steht, obwohl die API ihn heute
        # ablehnen würde (Codex-Fund P1, Bedienleisten-Review Runde 3).
        # Der Fall bleibt offen statt zu verschwinden: ein Mensch muss ihn sehen.
        if (geltend is not None
                and geltend.ergebnis in ('entfernen', 'komplett_entfernen')
                and ist_nicht_loeschbar(hinweis)):
            geltend = None
            status = 'offen'
            zahlen['gesperrt_gebucht'] += 1

        if not trocken:
            db.execute(
                """INSERT INTO beleg_pruefung_fall
                   (id, art, beleg_ids_json, dateien_json, frage, optionen_json,
                    periode_von, periode_bis, status, vollziehbar, hinweis,
                    gruppe_vollstaendig, konflikt_grund)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET
                     beleg_ids_json = excluded.beleg_ids_json,
                     dateien_json   = excluded.dateien_json,
                     frage          = excluded.frage,
                     optionen_json  = excluded.optionen_json,
                     periode_von    = excluded.periode_von,
                     periode_bis    = excluded.periode_bis,
                     vollziehbar    = excluded.vollziehbar,
                     hinweis        = excluded.hinweis,
                     gruppe_vollstaendig = excluded.gruppe_vollstaendig""",
                (fall.fall_id, fall.art, als_json(fall.beleg_ids), als_json(fall.dateien),
                 fall.frage, als_json(fall.optionen), fall.periode_von, fall.periode_bis,
                 status, int(vollziehbar), hinweis, int(fall.gruppe_vollstaendig),
                 'quellen' if status == 'konflikt' else ''),
            )

            for stand in fall.staende:
                db.execute(
                    """INSERT INTO beleg_pruefung_quelle
                       (fall_id, quelldatei, quell_gruppen_id, quell_antwort,
                        quell_rohdaten_json, ergebnis, behalten_id, entfernen_ids_json)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(fall_id, quelldatei, quell_gruppen_id) DO UPDATE SET
                         quell_antwort       = excluded.quell_antwort,
                         quell_rohdaten_json = excluded.quell_rohdaten_json,
                         ergebnis            = excluded.ergebnis,
                         behalten_id         = excluded.behalten_id,
                         entfernen_ids_json  = excluded.entfernen_ids_json,
                         erfasst_am          = datetime('now')""",
                    (fall.fall_id, stand.quelldatei, stand.quell_gruppen_id,
                     stand.quell_antwort, json.dumps(stand.rohdaten, ensure_ascii=False),
                     stand.ergebnis, stand.behalten_id, als_json(stand.entfernen_ids)),
                )
                gesehen[(stand.quelldatei, stand.quell_gruppen_id)] = fall.fall_id
                zahlen['quellstaende'] += 1

            # In FYNESTRA getroffene Entscheidungen sind der Übernahme überlegen:
            # sie sind neuer und stammen von einem Menschen, der den Fall gesehen
            # hat. Geprüft wird der Grabstein am FALL, nicht die Herkunft der
            # Entscheidungszeile: nimmt der Mensch seine Entscheidung zurück, ist
            # die Zeile weg, und eine Herkunftsprüfung sähe einen unberührten Fall.
            # Dieser Lauf würde dann den alten Stand aus der Quelle zurückschreiben
            # und damit genau die Entscheidung wiederbeleben, die gerade verworfen
            # wurde - womöglich einen Auftrag zum Entfernen.
            beruehrt = db.execute(
                'SELECT von_mensch FROM beleg_pruefung_fall WHERE id = ?',
                (fall.fall_id,),
            ).fetchone()
            if beruehrt is not None and beruehrt[0]:
                zahlen['handarbeit_geschont'] += 1
                # Handarbeit überschreibt der Lauf grundsätzlich nicht (der Hinweis
                # ist eine Heuristik der Quelle, der Mensch kann in DATEV nachgesehen
                # haben). Trägt der Fall aber eine Sperre UND die von Hand
                # gespeicherte Entscheidung ist zerstörend, meldet der Lauf das
                # sichtbar, damit jemand den Fall im Modul prüft. Gemessen wird an
                # der gespeicherten Entscheidung, nicht am Quellstand (Runde 5).
                if ist_nicht_loeschbar(hinweis):
                    gespeicherte = db.execute(
                        'SELECT ergebnis FROM beleg_pruefung_entscheidung WHERE fall_id = ?',
                        (fall.fall_id,),
                    ).fetchone()
                    if gespeicherte is not None \
                            and gespeicherte[0] in ('entfernen', 'komplett_entfernen'):
                        zahlen['gesperrt_handarbeit'] += 1
                zahlen['faelle'] += 1
                continue

            if geltend is None:
                # Keine geltende Entscheidung - aus zwei verschiedenen Gruenden,
                # die auseinandergehalten werden muessen:
                #   'konflikt' = die Quellstaende widersprechen einander.
                #   'offen'    = die Gruppe ist nicht vollstaendig bekannt - oder
                #                die Löschsperre (gebucht) hat den Stand genullt.
                # Beides fuehrt dazu, dass eine vorhandene uebernommene
                # Entscheidung entfernt wird; eine von zwei widerspruechlichen
                # stehen zu lassen waere die stille Bevorzugung, die dieser Slice
                # verhindern soll.
                db.execute(
                    "DELETE FROM beleg_pruefung_entscheidung WHERE fall_id = ? AND herkunft = 'import'",
                    (fall.fall_id,),
                )
                db.execute(
                    'UPDATE beleg_pruefung_fall SET status = ?, konflikt_grund = ? WHERE id = ?',
                    (status, 'quellen' if status == 'konflikt' else '', fall.fall_id))
            else:
                db.execute(
                    """INSERT INTO beleg_pruefung_entscheidung
                       (fall_id, ergebnis, antwort_text, behalten_id,
                        entfernen_ids_json, notiz, herkunft)
                       VALUES (?, ?, ?, ?, ?, ?, 'import')
                       ON CONFLICT(fall_id) DO UPDATE SET
                         ergebnis           = excluded.ergebnis,
                         antwort_text       = excluded.antwort_text,
                         behalten_id        = excluded.behalten_id,
                         entfernen_ids_json = excluded.entfernen_ids_json,
                         notiz              = excluded.notiz""",
                    (fall.fall_id, geltend.ergebnis, geltend.quell_antwort,
                     geltend.behalten_id, als_json(geltend.entfernen_ids),
                     str(geltend.rohdaten.get('notiz') or '')),
                )
                # Status in derselben Transaktion nachziehen. Der Fall-Upsert oben
                # lässt `status` bewusst unangetastet (er darf keinen menschlich
                # gesetzten Stand überschreiben); ohne diese Zeile bliebe nach
                # einem erneuten Lauf mit geänderter Quellantwort ein 'vertagt'
                # oder 'konflikt' stehen, unter dem in Wahrheit ein Auftrag zum
                # Entfernen liegt.
                # Konfliktgrund mitziehen: ein Fall, der bei einem frueheren Lauf
                # wegen Rollenstreit markiert war, darf nicht als 'rollenstreit'
                # beschriftet bleiben, wenn jetzt ein Quellwiderspruch gilt - oder
                # gar keiner mehr. Die Oberflaeche wiese sonst zur falschen
                # Aufloesung.
                db.execute(
                    'UPDATE beleg_pruefung_fall SET status = ?, konflikt_grund = ? WHERE id = ?',
                    (status, '', fall.fall_id))
                zahlen['entschieden'] += 1
        else:
            for stand in fall.staende:
                gesehen[(stand.quelldatei, stand.quell_gruppen_id)] = fall.fall_id
            zahlen['quellstaende'] += len(fall.staende)
            if geltend is not None:
                zahlen['entschieden'] += 1

        zahlen['faelle'] += 1

    if not trocken:
        zahlen['entwertet'] = _entwerte_alte_faelle(db, gesehen, gelesene_dateien or [])
        zahlen['rollenstreit'] = _loese_rollenstreit_auf(db)
    return zahlen


def _widerspricht_dem_protokoll(db: sqlite3.Connection, fall, geltend,
                                aktuell: set, gelesene_dateien: set) -> bool:
    """Steht im Herkunftsprotokoll ein Stand, der dem geltenden widerspricht?

    Verglichen wird derselbe Kern wie in QuellStand.kern - inklusive Wortlaut bei
    'sonstiges', wo nur er die Bedeutung traegt. Beruecksichtigt werden nur
    Eintraege, die dieser Lauf NICHT selbst geschrieben hat; die eigenen sind in
    fall.staende bereits enthalten.
    """
    eigene = {(s.quelldatei, s.quell_gruppen_id) for s in fall.staende}
    kern_neu = (geltend.ergebnis, geltend.behalten_id, tuple(geltend.entfernen_ids),
                geltend.quell_antwort.strip() if geltend.ergebnis == 'sonstiges' else '')
    for quelldatei, gruppen_id, ergebnis, behalten_id, ziele, antwort in db.execute(
        """SELECT quelldatei, quell_gruppen_id, ergebnis, behalten_id,
                  entfernen_ids_json, quell_antwort
           FROM beleg_pruefung_quelle WHERE fall_id = ?""",
        (fall.fall_id,),
    ).fetchall():
        if (quelldatei, gruppen_id) in eigene:
            continue
        # Der Eintrag stammt aus einer Datei, die dieser Lauf gelesen hat, kommt
        # dort aber nicht mehr vor: die Quelle hat ihn zurueckgezogen. Er darf
        # dann kein Gegenstand mehr sein - sonst bliebe der Fall bis zum naechsten
        # Lauf im Konflikt, obwohl der Widerspruch bereits aufgeloest ist.
        # (Die Zeile selbst raeumt _entwerte_alte_faelle am Ende weg.)
        if quelldatei in gelesene_dateien and (quelldatei, gruppen_id) not in aktuell:
            continue
        kern_alt = (ergebnis, behalten_id, tuple(json.loads(ziele or '[]')),
                    (antwort or '').strip() if ergebnis == 'sonstiges' else '')
        if kern_alt != kern_neu:
            return True
    return False


def _entwerte_alte_faelle(db: sqlite3.Connection, gesehen: dict,
                          gelesene_dateien: list[str]) -> int:
    """Entscheidungen entwerten, die der aktuelle Quellstand nicht mehr traegt.

    Zwei Wege fuehren dahin, und beide bedeuten dasselbe: die Quelle deckt diese
    Entscheidung nicht mehr.

    1. Der Eintrag ist gewandert. Die Fallkennung haengt an der Belegmenge;
       korrigiert eine Quelle ihre Gruppe - verliert sie etwa den Keeper -, zeigt
       derselbe Quelleintrag (quelldatei, gruppen_id) auf eine ANDERE Kennung.
    2. Der Eintrag ist verschwunden. Die Gruppe wurde aus 'antworten' entfernt
       oder ihre Antwort geleert.

    In beiden Faellen bliebe der alte Fall sonst mitsamt seiner uebernommenen
    Loeschentscheidung bestehen: ein Auftrag zum Entfernen, den niemand mehr
    autorisiert hat.

    Abgeglichen wird ueber die Quellenidentitaet, die das Herkunftsprotokoll
    ohnehin fuehrt, und NUR gegen Dateien, die dieser Lauf tatsaechlich gelesen
    hat. Fehlt eine Datei ganz, laesst sich nicht unterscheiden, ob ihr Inhalt
    zurueckgezogen wurde oder ob nur ein falscher Quellpfad angegeben ist - ein
    Lauf mit falschem Pfad duerfte niemals den ganzen Bestand entwerten. Bewusste
    Grenze: das Zuruecknehmen einer kompletten Quelldatei wird so nicht erkannt.

    Angefasst werden nur uebernommene Staende und Faelle, die kein Mensch
    beruehrt hat - eine menschliche Entscheidung bleibt immer stehen.
    """
    if not gelesene_dateien:
        return 0

    veraltet: list[tuple[str, str, str]] = []
    for quelldatei in gelesene_dateien:
        for kennung, gruppen_id in db.execute(
            'SELECT fall_id, quell_gruppen_id FROM beleg_pruefung_quelle WHERE quelldatei = ?',
            (quelldatei,),
        ).fetchall():
            if gesehen.get((quelldatei, gruppen_id)) != kennung:
                veraltet.append((kennung, quelldatei, gruppen_id))

    entwertet = 0
    for alte_kennung, quelldatei, gruppen_id in veraltet:
        db.execute(
            """DELETE FROM beleg_pruefung_quelle
               WHERE fall_id = ? AND quelldatei = ? AND quell_gruppen_id = ?""",
            (alte_kennung, quelldatei, gruppen_id),
        )
        # Traegt der alte Fall noch andere Quellstaende, bleibt er gueltig - dann
        # stand seine Entscheidung nicht allein auf dem entfallenen Eintrag. Erst
        # wenn nichts mehr uebrig ist, faellt die Grundlage weg.
        rest = db.execute(
            'SELECT COUNT(*) FROM beleg_pruefung_quelle WHERE fall_id = ?',
            (alte_kennung,),
        ).fetchone()[0]
        if rest:
            continue
        cur = db.execute(
            """DELETE FROM beleg_pruefung_entscheidung
               WHERE fall_id = ? AND herkunft = 'import'
                 AND EXISTS (SELECT 1 FROM beleg_pruefung_fall f
                             WHERE f.id = ? AND f.von_mensch = 0)""",
            (alte_kennung, alte_kennung),
        )
        if cur.rowcount:
            db.execute(
                """UPDATE beleg_pruefung_fall
                   SET status = 'offen', konflikt_grund = '' WHERE id = ?""",
                (alte_kennung,),
            )
            entwertet += 1
    return entwertet


def _loese_rollenstreit_auf(db: sqlite3.Connection) -> int:
    """Fälle, die sich über einen gemeinsamen Beleg widersprechen, als Konflikt führen.

    Läuft NACH der Übernahme, weil der Widerspruch erst zwischen fertigen Fällen
    sichtbar wird. Menschlich entschiedene Fälle bleiben unangetastet - wer den
    Fall gesehen hat, hat auch diese Überschneidung verantwortet.
    """
    # ALLE geltenden Entscheidungen erheben, auch die von Hand getroffenen. Wer
    # einen Beleg selbst behalten hat, muss einen importierten Gegenauftrag
    # blockieren koennen - ein Filter auf von_mensch=0 machte ihn unsichtbar.
    zeilen = db.execute(
        """SELECT e.fall_id, e.ergebnis, e.behalten_id, e.entfernen_ids_json,
                  f.beleg_ids_json
           FROM beleg_pruefung_entscheidung e
           JOIN beleg_pruefung_fall f ON f.id = e.fall_id"""
    ).fetchall()
    entscheidungen = [
        {'fall_id': z[0], 'ergebnis': z[1], 'behalten_id': z[2],
         'entfernen_ids': json.loads(z[3] or '[]'), 'beleg_ids': json.loads(z[4] or '[]')}
        for z in zeilen
    ]
    betroffen: set[str] = set()
    for faelle in belege_mit_rollenstreit(entscheidungen).values():
        betroffen.update(faelle)
    geaendert = 0
    for fall_id in sorted(betroffen):
        # Menschlich entschiedene Faelle bleiben stehen - wer den Fall gesehen
        # hat, hat auch die Ueberschneidung verantwortet. Zurueckgedreht wird nur
        # die uebernommene Gegenseite.
        cur = db.execute(
            """UPDATE beleg_pruefung_fall
               SET status = 'konflikt', konflikt_grund = 'rollenstreit'
               WHERE id = ? AND von_mensch = 0""",
            (fall_id,),
        )
        if cur.rowcount:
            db.execute(
                "DELETE FROM beleg_pruefung_entscheidung WHERE fall_id = ? AND herkunft = 'import'",
                (fall_id,),
            )
            geaendert += 1
    return geaendert


def main() -> int:
    zerleger = argparse.ArgumentParser(description=__doc__)
    zerleger.add_argument('--quelle', required=True, type=Path,
                          help='Verzeichnis mit den Ergebnis-JSONs von Port 8766')
    zerleger.add_argument('--db', type=Path, default=None,
                          help='Ziel-Datenbank (Vorgabe: die konfigurierte fynestra_v2.db)')
    zerleger.add_argument('--trocken', action='store_true',
                          help='Nur zählen und berichten, nichts schreiben')
    args = zerleger.parse_args()

    if not args.quelle.is_dir():
        print(f'Quellverzeichnis fehlt: {args.quelle}', file=sys.stderr)
        return 2

    staende, dateien, hinweise = lade_quellen(args.quelle)
    faelle = fasse_faelle_zusammen(staende)

    ziel = args.db or settings.db_path
    db = sqlite3.connect(ziel)
    try:
        bekannt = bekannte_belege(db)
        zahlen = schreibe(db, faelle, bekannt, hinweise, args.trocken, dateien)
        if not args.trocken:
            db.commit()
    finally:
        db.close()

    print(f'Quelldateien:        {len(dateien)}  ({", ".join(dateien)})')
    print(f'Quellstaende:        {zahlen["quellstaende"]}')
    print(f'Faelle gesamt:       {zahlen["faelle"]}')
    print(f'  davon entschieden: {zahlen["entschieden"]}')
    print(f'  davon Konflikt:    {zahlen["konflikt"]}  (bleiben ohne Entscheidung)')
    print(f'  nicht vollziehbar: {zahlen["nicht_vollziehbar"]}  (Belege in FYNESTRA unbekannt)')
    print(f'  mit Hinweis:       {zahlen["mit_hinweis"]}')
    if zahlen['unvollstaendig_offen']:
        print(f'  Gruppe unbekannt:  {zahlen["unvollstaendig_offen"]}  (keine Entscheidung '
              f'uebernommen, Fall bleibt offen)')
    if zahlen['konflikt_aus_protokoll']:
        print(f'  Aus Protokoll:     {zahlen["konflikt_aus_protokoll"]}  (Gegenstand nicht '
              f'mitgelesen, Konflikt bleibt bestehen)')
    if zahlen['entwertet']:
        print(f'  Entwertet:         {zahlen["entwertet"]}  (Quelle hat die Gruppe geaendert, '
              f'alte Entscheidung entwertet)')
    if zahlen['rollenstreit']:
        print(f'  Rollenstreit:      {zahlen["rollenstreit"]}  (Beleg bleibt hier, soll dort weg '
              f'-> ebenfalls Konflikt)')
    if zahlen['handarbeit_geschont']:
        print(f'  Handarbeit erhalten: {zahlen["handarbeit_geschont"]}')
    if zahlen['gesperrt_gebucht']:
        print(f'  Gesperrt (gebucht): {zahlen["gesperrt_gebucht"]}  (Löschentscheidung nicht '
              f'übernommen, Fall bleibt offen)')
    if zahlen['gesperrt_handarbeit']:
        print(f'  ⚠ Sperre trifft von Hand entschiedene Fälle: {zahlen["gesperrt_handarbeit"]}  '
              f'(Entscheidung bleibt - im Modul prüfen)')
    print('TROCKENLAUF - nichts geschrieben' if args.trocken else f'Geschrieben nach {ziel}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
