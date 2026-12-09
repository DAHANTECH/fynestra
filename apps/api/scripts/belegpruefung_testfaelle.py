"""Fallkatalog der Belegprüfung: jede Fallvariante eines Dublettenlaufs als synthetisches Szenario.

Der Katalog liefert synthetische Fallvarianten für die Prüfung von Dublettenläufen.
Die Tests prüfen erwartete Zustände und das Zusammenspiel von Import und App-Code.

Aufbau: Bausteine für die drei Quellmuster des Altsystems 8766 (Prüfung_Ergebnis*.json,
prüffälle_*.json, Zusatzgruppen_*.json), ein Übernahmelauf gegen eine sqlite3-Verbindung und der
Katalog `KATALOG` mit je Szenario disjunkten Beleg-GUIDs (alle Szenarien passen zugleich in eine
DB, ohne sich zu berühren - Rollenstreit entsteht nur INNERHALB eines Szenarios).

Kein Produktivbezug: alle GUIDs, Namen und Antworten sind erfunden.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.services.beleg_pruefung import fasse_faelle_zusammen  # noqa: E402
from import_belegpruefung import lade_quellen, schreibe  # noqa: E402

# Die vier festen 8766-Antworten (siehe beleg_pruefung.py:ANTWORT_ZU_ERGEBNIS) plus zwei
# Hinweise, wie die Zusatzgruppen-Datei sie führt.
DUBLETTE_WEG = 'Dublette(n) löschen (Empfehlung)'
ALLE_BEHALTEN = 'Alle behalten (keine Dublette)'
KOMPLETT = 'Komplett entfernen (gehört nicht in DATEV)'
UNSICHER = 'Unsicher - später klären'
HINWEIS_GEBUCHT = 'gebucht - nicht löschbar, Partner prüfen'
HINWEIS_BANK = 'an Bankbewegung zugeordnet - Umsatz zuerst umhängen'

MONAT = '2026-06'


def datei(kennung: str, name: str) -> str:
    """Name einer Ergebnisdatei, je Szenario eindeutig.

    Der Importer behandelt den Quelldateinamen als Identität über Läufe hinweg (in 8766 ist er je
    Monat eindeutig): ein Lauf, der eine bekannte Datei liest, entwertet Stände, die darin nicht
    mehr vorkommen. Teilen sich zwei Szenarien einen Namen, entwerten sie einander - im
    Gesamtkatalog (eine DB) wäre das ein Scheinbefund.
    """
    return f'{kennung}-{name}'


def guid(szenario: str, nr: int) -> str:
    """Erfundene, je Szenario disjunkte Beleg-GUID (Form wie DATEV, Inhalt sprechend)."""
    return f'{szenario:0>8}-0000-0000-0000-{nr:012d}'.upper()


# --- Bausteine für die Quelldateien -----------------------------------------------------------

def schreibe_ergebnis(pfad: Path, name: str, monat: str, antworten: dict,
                      entfernen: dict | None = None, behalten: dict | None = None) -> Path:
    """Prüfung_Ergebnis_<name>.json - Antwort, Löschkandidaten und Keeper je Gruppe."""
    inhalt = {'monat': monat, 'antworten': antworten, 'löschkandidaten': entfernen or {}}
    if behalten is not None:
        inhalt['behalten_ids'] = behalten
    ziel = pfad / f'Prüfung_Ergebnis_{name}.json'
    ziel.write_text(json.dumps(inhalt, ensure_ascii=False), encoding='utf-8')
    return ziel


def schreibe_zusatzgruppen(pfad: Path, monat: str, gruppen: list[dict]) -> Path:
    """Zusatzgruppen_<monat>.json - Hinweise je GUID-Menge (z. B. 'gebucht - nicht löschbar')."""
    ziel = pfad / f'Zusatzgruppen_{monat}.json'
    ziel.write_text(json.dumps(gruppen, ensure_ascii=False), encoding='utf-8')
    return ziel


def schreibe_prueffaelle(pfad: Path, monat: str, faelle: list[dict]) -> Path:
    """prüffälle_<monat>.json - Frage, Optionen und Datei je fachlichem Prüffall."""
    ziel = pfad / f'prüffälle_{monat}.json'
    ziel.write_text(json.dumps(faelle, ensure_ascii=False), encoding='utf-8')
    return ziel


def entferne_datei(pfad: Path, dateiname: str) -> None:
    (pfad / dateiname).unlink()


# --- Übernahmelauf und Leser -------------------------------------------------------------------

def importiere(db: sqlite3.Connection, quelle: Path, bekannt: set[str] | None = None,
              trocken: bool = False) -> dict:
    """Ein Übernahmelauf wie `import_belegpruefung.py --quelle`, gegen eine sqlite3-Verbindung."""
    staende, dateien, hinweise = lade_quellen(quelle)
    faelle = fasse_faelle_zusammen(staende)
    zahlen = schreibe(db, faelle, bekannt if bekannt is not None else set(), hinweise,
                      trocken, dateien)
    if not trocken:
        db.commit()
    return zahlen


def lies_faelle(db: sqlite3.Connection) -> dict[str, dict]:
    return {
        z[0]: {'status': z[1], 'grund': z[2], 'von_mensch': z[3], 'ganze_gruppe': z[4],
               'art': z[5], 'beleg_ids': tuple(json.loads(z[6])), 'vollziehbar': z[7],
               'hinweis': z[8], 'frage': z[9], 'dateien': tuple(json.loads(z[10]))}
        for z in db.execute(
            'SELECT id, status, konflikt_grund, von_mensch, gruppe_vollstaendig, art, '
            'beleg_ids_json, vollziehbar, hinweis, frage, dateien_json FROM beleg_pruefung_fall')
    }


def lies_entscheidungen(db: sqlite3.Connection) -> dict[str, dict]:
    return {
        z[0]: {'ergebnis': z[1], 'behalten_id': z[2], 'entfernen_ids': json.loads(z[3]),
               'antwort_text': z[4] or '', 'herkunft': z[5]}
        for z in db.execute(
            'SELECT fall_id, ergebnis, behalten_id, entfernen_ids_json, antwort_text, herkunft '
            'FROM beleg_pruefung_entscheidung')
    }


def lies_quellstaende(db: sqlite3.Connection) -> dict[str, list[dict]]:
    staende: dict[str, list[dict]] = {}
    for z in db.execute(
            'SELECT fall_id, ergebnis, behalten_id, entfernen_ids_json, quell_antwort '
            'FROM beleg_pruefung_quelle'):
        staende.setdefault(z[0], []).append({
            'ergebnis': z[1], 'behalten_id': z[2], 'entfernen_ids': json.loads(z[3] or '[]'),
            'antwort_text': z[4] or ''})
    return staende


# --- Katalog -----------------------------------------------------------------------------------

@dataclass
class Lauf:
    """Ein Übernahmelauf: bereitet das Quellverzeichnis vor (anlegen/löschen), optional zuvor
    einen Eingriff in die DB (menschliche Entscheidung), und nennt die erwarteten Zähler."""
    dateien: Callable[[Path], None]
    zahlen: dict = field(default_factory=dict)
    vorher: Callable[[sqlite3.Connection], None] | None = None
    bekannt: set[str] | None = None  # None = alle GUIDs des Szenarios sind FYNESTRA bekannt


@dataclass
class Szenario:
    kennung: str
    titel: str
    guids: tuple[str, ...]
    laeufe: list[Lauf]
    # Erwarteter Endzustand je Fall: gefunden über die sortierten beleg_ids (Dubletten) bzw.
    # über art='fachlich' (Prüffälle, beleg_ids leer). Nur die genannten Schlüssel werden geprüft.
    faelle: list[dict]
    handarbeit: bool = False  # Szenario greift zwischen den Läufen von Hand in die DB ein
    # Bekannter Fehler: `laeufe[..].zahlen` und `faelle` beschreiben, was HEUTE gilt und normal
    # geprüft wird; `nach_fix` nennt die fachlich richtige Erwartung, die der Code noch nicht
    # erfüllt - sie läuft als xfail(strict) und schlägt an, sobald der Fix da ist.
    bekannter_fehler: str = ''
    nach_fix: dict = field(default_factory=dict)  # {'zahlen': [je Lauf], 'faelle': [...]}


def spiele(szenario: Szenario, db: sqlite3.Connection, pfad: Path) -> list[dict]:
    """Alle Läufe eines Szenarios nacheinander; gibt die Zähler je Lauf zurück."""
    ergebnisse = []
    for lauf in szenario.laeufe:
        lauf.dateien(pfad)
        if lauf.vorher is not None:
            lauf.vorher(db)
            db.commit()
        bekannt = lauf.bekannt if lauf.bekannt is not None else set(szenario.guids)
        ergebnisse.append(importiere(db, pfad, bekannt))
    return ergebnisse


def _als_mensch(fall_guids: tuple[str, ...], ergebnis: str, behalten: str | None,
                entfernen: list[str], *, ersatzbezug: str = '',
                antwort_text: str = '') -> Callable[[sqlite3.Connection], None]:
    """Simuliert eine menschliche Entscheidung samt Grabstein am Fall (wie setze_entscheidung).

    `ersatzbezug` bildet die Kennung eines fachlichen statt eines Dubletten-Falls (der keine
    Beleg-GUIDs hat, siehe fallkennung); `antwort_text` traegt den Wortlaut der Handentscheidung -
    bei Dubletten bleibt er wie bisher leer, ein fachlicher Fall lebt aber vom Wortlaut.
    """
    from app.services.beleg_pruefung import fallkennung
    fall_id = fallkennung('fachlich', [], ersatzbezug) if ersatzbezug \
        else fallkennung('dublette', list(fall_guids))

    def eingriff(db: sqlite3.Connection) -> None:
        db.execute(
            """INSERT INTO beleg_pruefung_entscheidung
                 (fall_id, ergebnis, antwort_text, behalten_id, entfernen_ids_json, notiz,
                  herkunft, entschieden_am)
               VALUES (?, ?, ?, ?, ?, '', 'fynestra', datetime('now'))
               ON CONFLICT(fall_id) DO UPDATE SET
                 ergebnis = excluded.ergebnis, antwort_text = excluded.antwort_text,
                 behalten_id = excluded.behalten_id, entfernen_ids_json = excluded.entfernen_ids_json,
                 notiz = excluded.notiz, herkunft = 'fynestra',
                 entschieden_am = excluded.entschieden_am""",
            (fall_id, ergebnis, antwort_text, behalten, json.dumps(entfernen)))
        db.execute("UPDATE beleg_pruefung_fall SET von_mensch = 1, status = 'entschieden' WHERE id = ?",
                   (fall_id,))
    return eingriff


def _zurueckgenommen(fall_guids: tuple[str, ...]) -> Callable[[sqlite3.Connection], None]:
    """Simuliert die Rücknahme durch den Menschen (wie entferne_entscheidung): die Zeile ist weg,
    der Fall wieder offen - nur der Grabstein von_mensch bleibt und schützt vor Wiederbelebung."""
    from app.services.beleg_pruefung import fallkennung
    fall_id = fallkennung('dublette', list(fall_guids))

    def eingriff(db: sqlite3.Connection) -> None:
        db.execute('DELETE FROM beleg_pruefung_entscheidung WHERE fall_id = ?', (fall_id,))
        db.execute("UPDATE beleg_pruefung_fall SET von_mensch = 1, status = 'offen' WHERE id = ?",
                   (fall_id,))
    return eingriff


def _katalog() -> list[Szenario]:
    k: list[Szenario] = []

    # V1 - je ein einiger Stand pro Ausgang.
    g = [guid('V01', n) for n in range(1, 11)]
    k.append(Szenario('V1', 'Einiger Stand je Ausgang', tuple(g), [Lauf(
        lambda p, g=g: schreibe_ergebnis(
            p, datei('V1', 'a'), MONAT,
            {'D01': {'antwort': DUBLETTE_WEG}, 'D02': {'antwort': ALLE_BEHALTEN},
             'D03': {'antwort': KOMPLETT}, 'D04': {'antwort': UNSICHER},
             'D05': {'antwort': 'Privat - raus aus der Buchhaltung'}},
            {'D01': [g[0]], 'D02': [g[2]], 'D03': [g[4]], 'D04': [g[6]], 'D05': [g[8]]},
            {'D01': g[1], 'D02': g[3], 'D03': g[5], 'D04': g[7], 'D05': g[9]}),
        zahlen={'faelle': 5, 'entschieden': 5, 'konflikt': 0, 'nicht_vollziehbar': 0}),
    ], faelle=[
        {'beleg_ids': (g[0], g[1]), 'status': 'entschieden', 'ergebnis': 'entfernen',
         'behalten_id': g[1], 'entfernen_ids': [g[0]]},
        {'beleg_ids': (g[2], g[3]), 'status': 'entschieden', 'ergebnis': 'alle_behalten',
         'behalten_id': None, 'entfernen_ids': []},
        {'beleg_ids': (g[4], g[5]), 'status': 'entschieden', 'ergebnis': 'komplett_entfernen',
         'behalten_id': None, 'entfernen_ids': [g[4], g[5]]},
        {'beleg_ids': (g[6], g[7]), 'status': 'vertagt', 'ergebnis': 'vertagt'},
        {'beleg_ids': (g[8], g[9]), 'status': 'entschieden', 'ergebnis': 'sonstiges',
         'antwort_text': 'Privat - raus aus der Buchhaltung', 'entfernen_ids': []},
    ]))

    # V2 - Quellwiderspruch: Lauf A behält B und löscht A, Lauf B genau umgekehrt.
    a, b = guid('V02', 1), guid('V02', 2)
    k.append(Szenario('V2', 'Quellwiderspruch (Keeper vertauscht)', (a, b), [Lauf(
        lambda p, a=a, b=b: (
            schreibe_ergebnis(p, datei('V2', 'a'), MONAT, {'D01': {'antwort': DUBLETTE_WEG}}, {'D01': [a]}, {'D01': b}),
            schreibe_ergebnis(p, datei('V2', 'b'), MONAT, {'D01': {'antwort': DUBLETTE_WEG}}, {'D01': [b]}, {'D01': a})),
        zahlen={'faelle': 1, 'konflikt': 1, 'entschieden': 0}),
    ], faelle=[{'beleg_ids': (a, b), 'status': 'konflikt', 'grund': 'quellen', 'ergebnis': None}]))

    # V3 - Rollenstreit: B bleibt in D01, soll in D02 weg.
    a, b, c = guid('V03', 1), guid('V03', 2), guid('V03', 3)
    k.append(Szenario('V3', 'Rollenstreit über zwei Fälle', (a, b, c), [Lauf(
        lambda p, a=a, b=b, c=c: schreibe_ergebnis(
            p, datei('V3', 'a'), MONAT,
            {'D01': {'antwort': DUBLETTE_WEG}, 'D02': {'antwort': DUBLETTE_WEG}},
            {'D01': [a], 'D02': [b]}, {'D01': b, 'D02': c}),
        zahlen={'faelle': 2, 'rollenstreit': 2}),
    ], faelle=[
        {'beleg_ids': (a, b), 'status': 'konflikt', 'grund': 'rollenstreit', 'ergebnis': None},
        {'beleg_ids': (b, c), 'status': 'konflikt', 'grund': 'rollenstreit', 'ergebnis': None},
    ]))

    # V4 - unvollständige Gruppe: nur der Löschkandidat ist bekannt, kein Keeper-Feld.
    a = guid('V04', 1)
    k.append(Szenario('V4', 'Unvollständige Gruppe (Keeper unbekannt)', (a,), [Lauf(
        lambda p, a=a: schreibe_ergebnis(p, datei('V4', 'a'), MONAT, {'D01': {'antwort': DUBLETTE_WEG}}, {'D01': [a]}),
        zahlen={'faelle': 1, 'unvollstaendig_offen': 1, 'entschieden': 0}),
    ], faelle=[{'beleg_ids': (a,), 'status': 'offen', 'ganze_gruppe': 0, 'ergebnis': None}]))

    # V5 - nicht vollziehbar: einer der beiden Belege ist FYNESTRA unbekannt.
    a, b = guid('V05', 1), guid('V05', 2)
    k.append(Szenario('V5', 'Nicht vollziehbar (Beleg FYNESTRA unbekannt)', (a, b), [Lauf(
        lambda p, a=a, b=b: schreibe_ergebnis(p, datei('V5', 'a'), MONAT, {'D01': {'antwort': DUBLETTE_WEG}}, {'D01': [a]}, {'D01': b}),
        zahlen={'faelle': 1, 'nicht_vollziehbar': 1, 'entschieden': 1}, bekannt={a}),
    ], faelle=[{'beleg_ids': (a, b), 'status': 'entschieden', 'vollziehbar': 0, 'ergebnis': 'entfernen'}]))

    # V6 - gebucht/nicht löschbar: Löschentscheidung wird nicht übernommen, Fall bleibt offen;
    # die Sperre überlebt einen späteren Lauf ohne Zusatzgruppen-Datei und behält einen neuen Hinweis.
    a, b = guid('V06', 1), guid('V06', 2)
    k.append(Szenario('V6', 'Gebucht - nicht löschbar (Sperre auf allen Schreibwegen)', (a, b), [
        Lauf(lambda p, a=a, b=b: (
                schreibe_ergebnis(p, datei('V6', 'a'), MONAT, {'D01': {'antwort': DUBLETTE_WEG}}, {'D01': [a]}, {'D01': b}),
                schreibe_zusatzgruppen(p, MONAT, [{'id': 'Z1', 'beleg_ids': [a, b], 'hinweis': HINWEIS_GEBUCHT}])),
             zahlen={'faelle': 1, 'gesperrt_gebucht': 1, 'entschieden': 0, 'mit_hinweis': 1}),
        Lauf(lambda p: entferne_datei(p, f'Zusatzgruppen_{MONAT}.json'),
             zahlen={'gesperrt_gebucht': 1, 'entschieden': 0, 'mit_hinweis': 1}),
        Lauf(lambda p, a=a, b=b: schreibe_zusatzgruppen(
                p, MONAT, [{'id': 'Z1', 'beleg_ids': [a, b], 'hinweis': HINWEIS_BANK}]),
             zahlen={'gesperrt_gebucht': 1, 'entschieden': 0}),
    ], faelle=[{'beleg_ids': (a, b), 'status': 'offen', 'ergebnis': None,
                'hinweis': f'{HINWEIS_BANK} | {HINWEIS_GEBUCHT}'}]))

    # V6b - Sperre trifft einen von Hand entschiedenen Fall: Entscheidung bleibt, wird gemeldet.
    a, b = guid('V6B', 1), guid('V6B', 2)
    k.append(Szenario('V6b', 'Sperre trifft Handentscheidung (bleibt, wird gemeldet)', (a, b), [
        Lauf(lambda p, a=a, b=b: schreibe_ergebnis(p, datei('V6b', 'a'), MONAT, {'D01': {'antwort': DUBLETTE_WEG}}, {'D01': [a]}, {'D01': b}),
             zahlen={'entschieden': 1}),
        Lauf(lambda p, a=a, b=b: schreibe_zusatzgruppen(
                p, MONAT, [{'id': 'Z1', 'beleg_ids': [a, b], 'hinweis': HINWEIS_GEBUCHT}]),
             vorher=_als_mensch((a, b), 'entfernen', b, [a]),
             zahlen={'gesperrt_gebucht': 1, 'gesperrt_handarbeit': 1, 'handarbeit_geschont': 1}),
    ], faelle=[{'beleg_ids': (a, b), 'status': 'entschieden', 'ergebnis': 'entfernen',
                'antwort_text': '', 'herkunft': 'fynestra', 'von_mensch': 1}], handarbeit=True))

    # V7 - Konflikt aus dem Protokoll: der zweite Lauf sieht nur noch eine der beiden Dateien.
    a, b = guid('V07', 1), guid('V07', 2)
    k.append(Szenario('V7', 'Konflikt aus dem Protokoll (Teillauf)', (a, b), [
        Lauf(lambda p, a=a, b=b: (
                schreibe_ergebnis(p, datei('V7', 'a'), MONAT, {'D01': {'antwort': DUBLETTE_WEG}}, {'D01': [a]}, {'D01': b}),
                schreibe_ergebnis(p, datei('V7', 'b'), MONAT, {'D01': {'antwort': DUBLETTE_WEG}}, {'D01': [b]}, {'D01': a})),
             zahlen={'konflikt': 1}),
        Lauf(lambda p: entferne_datei(p, f"Prüfung_Ergebnis_{datei('V7', 'b')}.json"),
             zahlen={'konflikt_aus_protokoll': 1, 'entschieden': 0}),
    ], faelle=[{'beleg_ids': (a, b), 'status': 'konflikt', 'grund': 'quellen', 'ergebnis': None}]))

    # V8 - die Quelle ändert die Gruppe (Keeper fällt weg): alte Entscheidung wird entwertet.
    a, b = guid('V08', 1), guid('V08', 2)
    k.append(Szenario('V8', 'Quelle ändert die Gruppe (Entwertung)', (a, b), [
        Lauf(lambda p, a=a, b=b: schreibe_ergebnis(p, datei('V8', 'a'), MONAT, {'D01': {'antwort': DUBLETTE_WEG}}, {'D01': [a]}, {'D01': b}),
             zahlen={'entschieden': 1}),
        Lauf(lambda p, a=a: schreibe_ergebnis(p, datei('V8', 'a'), MONAT, {'D01': {'antwort': DUBLETTE_WEG}}, {'D01': [a]}),
             zahlen={'entwertet': 1, 'unvollstaendig_offen': 1, 'entschieden': 0}),
    ], faelle=[
        {'beleg_ids': (a, b), 'status': 'offen', 'ergebnis': None},
        {'beleg_ids': (a,), 'status': 'offen', 'ganze_gruppe': 0, 'ergebnis': None},
    ]))

    # V9 - Grabstein: der Mensch entscheidet um; ein erneuter Lauf überschreibt nicht.
    a, b = guid('V09', 1), guid('V09', 2)
    k.append(Szenario('V9', 'Grabstein (Handarbeit wird nicht überschrieben)', (a, b), [
        Lauf(lambda p, a=a, b=b: schreibe_ergebnis(p, datei('V9', 'a'), MONAT, {'D01': {'antwort': DUBLETTE_WEG}}, {'D01': [a]}, {'D01': b}),
             zahlen={'entschieden': 1}),
        Lauf(lambda p: None, vorher=_als_mensch((a, b), 'alle_behalten', None, []),
             zahlen={'handarbeit_geschont': 1}),
    ], faelle=[{'beleg_ids': (a, b), 'status': 'entschieden', 'ergebnis': 'alle_behalten',
                'antwort_text': '', 'herkunft': 'fynestra', 'von_mensch': 1}], handarbeit=True))

    # V9b - Grabstein nach Rücknahme: die Zeile ist weg, nur von_mensch=1 verhindert, dass ein
    # erneuter Lauf den alten Quellstand zurückschreibt.
    a, b = guid('V9B', 1), guid('V9B', 2)
    k.append(Szenario('V9b', 'Grabstein nach Rücknahme (nichts wird wiederbelebt)', (a, b), [
        Lauf(lambda p, a=a, b=b: schreibe_ergebnis(p, datei('V9b', 'a'), MONAT, {'D01': {'antwort': DUBLETTE_WEG}}, {'D01': [a]}, {'D01': b}),
             zahlen={'entschieden': 1}),
        Lauf(lambda p: None, vorher=_zurueckgenommen((a, b)),
             zahlen={'handarbeit_geschont': 1, 'entschieden': 0}),
    ], faelle=[{'beleg_ids': (a, b), 'status': 'offen', 'ergebnis': None, 'von_mensch': 1}],
        handarbeit=True))

    # V10 - fachlicher Prüffall ohne GUID-Bezug, Frage/Optionen aus prüffälle_<monat>.json.
    k.append(Szenario('V10', 'Fachlicher Prüffall (eigene Frage, Dateibezug)', (), [Lauf(
        lambda p: (
            schreibe_ergebnis(p, datei('V10', 'a'), MONAT, {'P1': {'antwort': 'Bahnticket - 7%'}}),
            schreibe_prueffaelle(p, MONAT, [{'id': 'P1', 'frage': 'Bahnticket oder andere Leistung?',
                                             'optionen': ['Bahnticket - 7%', 'Andere Leistung - 19%'],
                                             'datei': 'db.pdf'}])),
        zahlen={'faelle': 1, 'entschieden': 1, 'unvollstaendig_offen': 0, 'nicht_vollziehbar': 0}),
    ], faelle=[{'art': 'fachlich', 'frage': 'Bahnticket oder andere Leistung?', 'dateien': ('db.pdf',),
                'status': 'entschieden', 'ergebnis': 'sonstiges', 'antwort_text': 'Bahnticket - 7%',
                'ganze_gruppe': 1, 'vollziehbar': 1}]))

    # V10b - fachlicher Prüffall, von Hand entschieden: der Mensch antwortet mit eigenen Worten,
    # und diese Handentscheidung überlebt eine geänderte Quellantwort im zweiten Lauf. Für
    # Dubletten deckt das V9 ab; für fachliche Fälle war es bis zum Fix vom 16.08.2026 nicht
    # erreichbar, weil ein fachlicher Fall gar keine geltende Entscheidung trug.
    v10b_quelldatei = f"Prüfung_Ergebnis_{datei('V10b', 'a')}.json"
    k.append(Szenario('V10b', 'Fachlicher Prüffall von Hand entschieden (Grabstein)', (), [
        Lauf(lambda p: (
            schreibe_ergebnis(p, datei('V10b', 'a'), MONAT, {'P1': {'antwort': 'Bahnticket - 7%'}}),
            schreibe_prueffaelle(p, MONAT, [{'id': 'P1', 'frage': 'Bahnticket oder andere Leistung?',
                                             'optionen': ['Bahnticket - 7%', 'Andere Leistung - 19%'],
                                             'datei': 'db.pdf'}])),
             zahlen={'entschieden': 1}),
        Lauf(lambda p: schreibe_ergebnis(p, datei('V10b', 'a'), MONAT,
                                         {'P1': {'antwort': 'Andere Leistung - 19%'}}),
             vorher=_als_mensch((), 'sonstiges', None, [],
                                ersatzbezug=f'{v10b_quelldatei}#P1',
                                antwort_text='Zugticket laut Kontoauszug, Beleg liegt im Ordner Reisekosten'),
             zahlen={'handarbeit_geschont': 1, 'entschieden': 0}),
    ], faelle=[{'art': 'fachlich', 'status': 'entschieden', 'ergebnis': 'sonstiges',
                'antwort_text': 'Zugticket laut Kontoauszug, Beleg liegt im Ordner Reisekosten',
                'von_mensch': 1, 'herkunft': 'fynestra'}],
        # Wie V9/V9b nimmt handarbeit=True dieses Szenario von der Trockenlauf-Paritätsprüfung
        # aus: den von_mensch-Grabstein liest nur der Echtlauf-Zweig (bekannte Lücke, siehe
        # Kommentar bei TROCKENLAUF_ZAEHLER) - für fachliche Fälle ist das seit dem Fix vom
        # 16.08.2026 erstmals erreichbar, weil sie erstmals eine geltende Entscheidung tragen.
        handarbeit=True))

    return k


KATALOG: list[Szenario] = _katalog()

# Zähler, die der Trockenlauf mit dem Echtlauf teilen muss. Nicht dabei: die reinen Schreib-
# Nachläufe (entwertet, rollenstreit) und alles, was am Grabstein `von_mensch` hängt
# (handarbeit_geschont, gesperrt_handarbeit) - der Trockenlauf liest ihn nicht (bekannte
# Lücke, Codex-Runde 5 P3, in docs/ai/belegpruefung-testsuite-plan.md).
TROCKENLAUF_ZAEHLER = ('faelle', 'entschieden', 'konflikt', 'nicht_vollziehbar', 'quellstaende',
                       'unvollstaendig_offen', 'gesperrt_gebucht', 'konflikt_aus_protokoll',
                       'mit_hinweis')
