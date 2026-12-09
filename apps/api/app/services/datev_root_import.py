"""Import aus dem gemeinsamen DATEV-Datenort (`settings.datev_data_root`).

Der konfigurierte Datenordner enthält Belegexporte und Bankumsätze.
Der Import verändert keine Quelldateien und übernimmt folgende Daten in die Datenbank:

- `belege_LATEST.csv` -> `datev_document_export_row` als EIN rollierender Schnappschuss mit
  fester Quelle `DATEV_ROOT_BELEGE_SOURCE_ID`. Ändert sich der Export, ersetzt er seine eigenen
  Zeilen vollständig; die Drive-Schnappschüsse des Backup-Importers bleiben unberührt.
- `kontobewegungen_LATEST.csv` und `fyrst_imports/*.csv` -> `bank_transaction`.

Invarianten:
1. Idempotent: ein zweiter Lauf auf denselben Dateien schreibt nichts.
2. Bank-Dubletten formatübergreifend: derselbe Umsatz steht in mehreren Dateien und Formaten
   (FYRST-Kontoumsätze, DATEV-Kontobewegungen) mit anderem Gegenpartei-/Verwendungszwecktext;
   der `import_key` des Upload-Pfads enthält diese Texte und erkennt solche Dubletten nicht.
   Deshalb tageweise: je Buchungstag zählt genau eine Datei (Vorrang: Tag nicht am Dateirand,
   dann Bankformat vor DATEV-Export, dann die neueste). Fehlend ist, was diese Datei je Fingerabdruck (Datum,
   Richtung, Betrag in Cent) öfter enthält als der Bestand. Nachgetragen wird nur, wenn danach
   die Tagessummen von Bestand und Datei je Richtung auf den Cent übereinstimmen; gleiche
   Summen bei anderer Stückelung (Gebührensplit) gelten als vollständig, alles andere wird
   gemeldet und nicht geraten.
3. Kategorisierte FYRST-Arbeitsdateien (Spalte "Kategorie", Beträge ohne Vorzeichen) werden
   nicht importiert: die Richtung ist aus Kategorien wie INTERN oder FINANZIERUNG nicht sicher
   ableitbar. Sie werden gezählt und als übersprungen gemeldet.
4. Zeilen mit Lesefehlern werden gezählt und gemeldet, nie geraten.
5. Alles oder nichts: der Schreibteil läuft in einer Transaktion mit Audit-Eintrag.
"""
from __future__ import annotations

import json
import os
import sqlite3
import uuid
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Optional

from app.parsers.datev_backup_import import DocumentExportRow, parse_document_export_bytes
from app.services.datev_backup_importer import _document_row_upsert
from app.services.fyrst_csv_import import (
    FyrstCsvValidationError,
    FyrstParsedRow,
    parse_fyrst_csv_bytes,
)
from app.services.safe_local_read import SafeLocalReadNotRegular, regular_reader

DATEV_ROOT_BELEGE_SOURCE_ID = 'datev-root-belege-latest'
# Dieselbe Beleg-ID steht in mehreren Schnappschüssen. Welche Zeile gilt, entscheiden alle Leser
# gleich: aufsteigend sortiert steht die maßgebliche zuletzt - der rollierende Export aus dem
# Datenort (frischester Stand), sonst der zuletzt importierte Schnappschuss. Erwartet die Aliase
# r (datev_document_export_row) und s (datev_import_source, LEFT JOIN über r.source_id).
BELEGZEILE_VORRANG_SQL = (
    f"(r.source_id = '{DATEV_ROOT_BELEGE_SOURCE_ID}'), COALESCE(s.imported_at, ''), r.rowid"
)
BELEGE_DATEINAME = 'belege_LATEST.csv'
KONTOBEWEGUNGEN_DATEINAME = 'kontobewegungen_LATEST.csv'
FYRST_ORDNER = 'fyrst_imports'
# Kopfzeilen, ohne die ein Belegexport nicht als vollständiger DATEV-Export gilt.
BELEGE_PFLICHTSPALTEN = ('Beleg-ID', 'Belegtyp', 'Rechnungsbetrag', 'Rechnungsdatum',
                         'Geschäftspartner-Name', 'Herkunft')
BELEGE_MINDESTANTEIL = 0.9

# Reihenfolge, in der Dateien neue Umsätze liefern dürfen (bestimmt nur, welcher Text bei einem
# neuen Umsatz gespeichert wird): die Bank-eigenen Kontoumsätze vor dem DATEV-Export.
_FORMAT_VORRANG = {'fyrst_raw': 0, 'datev_kontobewegungen': 1}
_NICHT_IMPORTIERT = {
    'fyrst_categorized': 'Kategorisierte Arbeitsdatei ohne Vorzeichen - Richtung nicht sicher ableitbar.',
}

Fingerabdruck = tuple[str, str, int]


def fingerabdruck(booking_date: date | str, direction: str, amount: float) -> Fingerabdruck:
    datum = booking_date if isinstance(booking_date, str) else booking_date.isoformat()
    return datum, direction, int(round(float(amount) * 100))


@dataclass
class BankDateiBericht:
    name: str
    status: str                     # 'gelesen' | 'ausgelassen' | 'fehler'
    format: Optional[str] = None
    zeilen: int = 0
    lesbar: int = 0
    fehlerhaft: int = 0
    neu: int = 0
    von: Optional[str] = None
    bis: Optional[str] = None
    hinweis: str = ''


@dataclass
class BankNeuzeile:
    id: str
    datum: str
    richtung: str
    betrag: float
    gegenpartei: str
    zweck: str
    quelle: str
    import_key: str


@dataclass
class BelegeSchnappschuss:
    pfad: str
    status: str                     # 'neu' | 'neuer_stand' | 'gleich' | 'blockiert'
    sha256: str
    zeilen: list[DocumentExportRow] = field(default_factory=list)
    bisher_sha256: Optional[str] = None
    bisher_zeilen: int = 0
    rechnungsdatum_von: Optional[str] = None
    rechnungsdatum_bis: Optional[str] = None
    hinweis: str = ''


@dataclass
class DatevRootImportPlan:
    root: Path
    belege: Optional[BelegeSchnappschuss] = None
    bank_dateien: list[BankDateiBericht] = field(default_factory=list)
    bank_neu: list[BankNeuzeile] = field(default_factory=list)
    hinweise: list[str] = field(default_factory=list)
    tage_andere_aufteilung: int = 0
    # Buchungstag -> Cent, die der Bestand je Richtung mehr enthält als die maßgebliche Datei.
    tage_bestand_mehr: dict[str, dict[str, int]] = field(default_factory=dict)

    @property
    def belege_schreiben(self) -> bool:
        return self.belege is not None and self.belege.status in {'neu', 'neuer_stand'}

    @property
    def hat_neues(self) -> bool:
        return self.belege_schreiben or bool(self.bank_neu)


# ---------------------------------------------------------------------------- Belege


def _belege_planen(root: Path, root_fd: int, db: sqlite3.Connection, plan: DatevRootImportPlan) -> None:
    pfad = root / BELEGE_DATEINAME
    gelesen = _lies_sicher(root_fd, BELEGE_DATEINAME)
    daten_bytes = gelesen[0] if gelesen else None
    if daten_bytes is None:
        plan.hinweise.append(f'{BELEGE_DATEINAME} fehlt oder ist keine reguläre Datei: {pfad}')
        return
    parsed = parse_document_export_bytes(daten_bytes, pfad)
    zeilen = [replace(z, source_id=DATEV_ROOT_BELEGE_SOURCE_ID) for z in parsed.rows]
    daten = sorted(z.invoice_date for z in zeilen if z.invoice_date)
    bisher = db.execute(
        'SELECT file_sha256 FROM datev_import_source WHERE id = ?',
        (DATEV_ROOT_BELEGE_SOURCE_ID,),
    ).fetchone()
    bisher_zeilen = db.execute(
        'SELECT COUNT(*) FROM datev_document_export_row WHERE source_id = ?',
        (DATEV_ROOT_BELEGE_SOURCE_ID,),
    ).fetchone()[0]
    if bisher is None:
        status = 'neu'
    elif bisher[0] == parsed.source.sha256:
        status = 'gleich'
    else:
        status = 'neuer_stand'
    schnappschuss = BelegeSchnappschuss(
        pfad=str(pfad),
        status=status,
        sha256=parsed.source.sha256,
        zeilen=zeilen,
        bisher_sha256=bisher[0] if bisher else None,
        bisher_zeilen=int(bisher_zeilen or 0),
        rechnungsdatum_von=daten[0] if daten else None,
        rechnungsdatum_bis=daten[-1] if daten else None,
    )
    # Ein neuer Stand ersetzt den bisherigen vollständig. Deshalb nur aus einem Export, der
    # nachweislich ein vollständiger DATEV-Belegexport ist; sonst bleibt der Bestand.
    if status != 'gleich':
        gruende = _belege_sperrgruende(zeilen, int(bisher_zeilen or 0))
        if gruende:
            schnappschuss.status = 'blockiert'
            schnappschuss.hinweis = '; '.join(gruende) + ' - der bisherige Stand bleibt.'
            plan.hinweise.append(f'{BELEGE_DATEINAME}: {schnappschuss.hinweis}')
    plan.belege = schnappschuss


def _belege_sperrgruende(zeilen: list[DocumentExportRow], bisher_zeilen: int) -> list[str]:
    if not zeilen:
        return ['Export enthält keine Belegzeilen']
    gruende: list[str] = []
    fehlende_spalten = [s for s in BELEGE_PFLICHTSPALTEN if s not in zeilen[0].raw]
    if fehlende_spalten:
        # Falscher Kopf oder falsches Trennzeichen: der Parser liefert dann Zeilen mit leeren
        # Fachfeldern, die den Bestand still ersetzen würden.
        return [f'Spalten fehlen ({", ".join(fehlende_spalten)}) - kein DATEV-Belegexport']
    ohne_id = sum(1 for z in zeilen if not z.beleg_id)
    if ohne_id:
        gruende.append(f'{ohne_id} Zeile(n) ohne Beleg-ID')
    # Die Zeilen-ID hängt an der Beleg-ID. Doppelte Beleg-IDs in EINEM Export würden einen
    # Beleg still überschreiben.
    ids = Counter(z.id for z in zeilen)
    doppelt = sum(1 for n in ids.values() if n > 1)
    if doppelt:
        gruende.append(f'{doppelt} Beleg-ID(s) mehrfach im Export')
    # Ein gefilterter Teilexport (z.B. nur Rechnungseingang) unter dem LATEST-Namen würde den
    # Vollbestand verkleinern. Einzelne Löschungen in DATEV bleiben möglich.
    if bisher_zeilen and len(zeilen) < bisher_zeilen * BELEGE_MINDESTANTEIL:
        gruende.append(
            f'nur {len(zeilen)} statt bisher {bisher_zeilen} Belege - wirkt wie ein Teilexport'
        )
    return gruende


def _belege_schreiben(db: sqlite3.Connection, belege: BelegeSchnappschuss) -> None:
    db.execute(
        """
        INSERT INTO datev_import_source
          (id, source_path, source_name, source_kind, file_sha256, period_year,
           period_month, period_start, period_end, confidence, import_status, notes)
        VALUES (?, ?, ?, 'belegexport_csv', ?, NULL, NULL, ?, ?, 'high', 'imported', ?)
        ON CONFLICT(id) DO UPDATE SET
          source_path = excluded.source_path,
          source_name = excluded.source_name,
          file_sha256 = excluded.file_sha256,
          period_start = excluded.period_start,
          period_end = excluded.period_end,
          import_status = excluded.import_status,
          notes = excluded.notes,
          updated_at = datetime('now')
        """,
        (
            DATEV_ROOT_BELEGE_SOURCE_ID,
            belege.pfad,
            BELEGE_DATEINAME,
            belege.sha256,
            belege.rechnungsdatum_von,
            belege.rechnungsdatum_bis,
            'Rollierender DATEV-Belegexport aus dem DATEV-Datenort; ersetzt bei jedem Import '
            'seine eigenen Zeilen vollständig.',
        ),
    )
    db.execute(
        'DELETE FROM datev_document_export_row WHERE source_id = ?',
        (DATEV_ROOT_BELEGE_SOURCE_ID,),
    )
    for zeile in belege.zeilen:
        _document_row_upsert(db, zeile)


# ---------------------------------------------------------------------------- Bank


_ORDNER_FLAGS = os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0) | getattr(os, 'O_NOFOLLOW', 0)
_DATEI_FLAGS = os.O_RDONLY | os.O_NONBLOCK | getattr(os, 'O_NOFOLLOW', 0)


def _ordner_fd(pfad: Path) -> Optional[int]:
    """Öffnet einen Ordner Pfadteil für Pfadteil ohne Symlink-Follow, jeden Teil relativ zum
    bereits geöffneten Elternordner. Ein später gegen einen Symlink getauschter Ordner wird so
    nicht betreten (O_NOFOLLOW allein schützt nur den letzten Pfadteil). None = nicht sicher."""
    teile = Path(os.path.abspath(pfad)).parts
    try:
        fd = os.open(teile[0], _ORDNER_FLAGS)
    except OSError:
        return None
    for teil in teile[1:]:
        try:
            neu = os.open(teil, _ORDNER_FLAGS, dir_fd=fd)
        except OSError:
            os.close(fd)
            return None
        os.close(fd)
        fd = neu
    return fd


def _unterordner_fd(dir_fd: int, name: str) -> Optional[int]:
    try:
        return os.open(name, _ORDNER_FLAGS, dir_fd=dir_fd)
    except OSError:
        return None


def _existiert(dir_fd: int, name: str) -> bool:
    try:
        os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        return True
    except OSError:
        return False


def _lies_sicher(dir_fd: int, name: str) -> Optional[tuple[bytes, float]]:
    """Liest eine Quelldatei relativ zum abgesicherten Ordner ohne Symlink-Follow, prüft per
    fstat auf dem Deskriptor, dass sie regulär ist. Liefert (Inhalt, mtime) oder None."""
    try:
        fd = os.open(name, _DATEI_FLAGS, dir_fd=dir_fd)
    except OSError:
        return None
    try:
        fh, st = regular_reader(fd)
    except SafeLocalReadNotRegular:
        return None
    with fh:
        return fh.read(), st.st_mtime


def _bank_quellen(
    root: Path, root_fd: int, offen: list[int], plan: DatevRootImportPlan,
) -> list[tuple[Path, int, str]]:
    """(Anzeigepfad, Ordner-fd, Dateiname) aller Bankquellen. Geöffnete Ordner-fds landen in
    `offen`, der Aufrufer schließt sie."""
    quellen: list[tuple[Path, int, str]] = []
    if _existiert(root_fd, KONTOBEWEGUNGEN_DATEINAME):
        quellen.append((root / KONTOBEWEGUNGEN_DATEINAME, root_fd, KONTOBEWEGUNGEN_DATEINAME))
    fyrst_fd = _unterordner_fd(root_fd, FYRST_ORDNER)
    if fyrst_fd is None and _existiert(root_fd, FYRST_ORDNER):
        plan.hinweise.append(f'{FYRST_ORDNER}/ ist kein echter Ordner (Symlink?) - FYRST-Exporte nicht gelesen.')
    if fyrst_fd is not None:
        offen.append(fyrst_fd)
        for name in sorted(n for n in os.listdir(fyrst_fd) if n.lower().endswith('.csv')):
            quellen.append((root / FYRST_ORDNER / name, fyrst_fd, name))
    return quellen


def _bestand_index(db: sqlite3.Connection) -> tuple[dict[str, Counter], set[str], set[str]]:
    """Bestand je Buchungstag als Fingerabdruck-Multimenge, alle vergebenen import_keys und
    die Tage mit Bestandszeilen ohne Richtung (Altimporte): dort ist unklar, was fehlt."""
    bestand: dict[str, Counter] = {}
    unklar: set[str] = set()
    for datum, richtung, betrag in db.execute(
        'SELECT date, direction, amount FROM bank_transaction'
    ):
        if richtung in ('inflow', 'outflow') and betrag is not None:
            fp = fingerabdruck(str(datum), richtung, betrag)
            bestand.setdefault(fp[0], Counter())[fp] += 1
        else:
            unklar.add(str(datum)[:10])
    vergeben = {
        str(r[0]) for r in db.execute(
            'SELECT import_key FROM bank_transaction WHERE import_key IS NOT NULL'
        )
    }
    return bestand, vergeben, unklar


def _freier_key(basis: str, vergeben: set[str]) -> str:
    if basis not in vergeben:
        return basis
    n = 2
    while f'{basis}#{n}' in vergeben:
        n += 1
    return f'{basis}#{n}'


def _bank_planen(root: Path, root_fd: int, db: sqlite3.Connection, plan: DatevRootImportPlan) -> None:
    gelesen: list[tuple[Path, str, list[FyrstParsedRow], BankDateiBericht, float]] = []
    offen: list[int] = []
    try:
        quellen = _bank_quellen(root, root_fd, offen, plan)
        dateien = [(pfad, _lies_sicher(dir_fd, name)) for pfad, dir_fd, name in quellen]
    finally:
        for fd in offen:
            os.close(fd)
    for pfad, gelesen_roh in dateien:
        bericht = BankDateiBericht(name=_anzeige_name(root, pfad), status='gelesen')
        plan.bank_dateien.append(bericht)
        if gelesen_roh is None:
            bericht.status = 'ausgelassen'
            bericht.hinweis = 'Keine reguläre Datei (Symlink oder Ordner).'
            continue
        inhalt, mtime = gelesen_roh
        try:
            parsed = parse_fyrst_csv_bytes(inhalt)
        except FyrstCsvValidationError as exc:
            bericht.status = 'fehler'
            bericht.hinweis = str(exc)
            continue
        bericht.format = parsed.format
        bericht.zeilen = len(parsed.rows)
        lesbar = [z for z in parsed.rows if z.is_valid]
        bericht.lesbar = len(lesbar)
        bericht.fehlerhaft = bericht.zeilen - bericht.lesbar
        if lesbar:
            bericht.von = min(z.booking_date for z in lesbar).isoformat()
            bericht.bis = max(z.booking_date for z in lesbar).isoformat()
        if parsed.format in _NICHT_IMPORTIERT:
            bericht.status = 'ausgelassen'
            bericht.hinweis = _NICHT_IMPORTIERT[parsed.format]
            continue
        if bericht.fehlerhaft:
            plan.hinweise.append(f'{bericht.name}: {bericht.fehlerhaft} Zeile(n) nicht lesbar, nicht importiert.')
        gelesen.append((pfad, parsed.format, lesbar, bericht, mtime))

    # Je Buchungstag zählt genau EINE Datei. Eine Vereinigung über Dateien hinweg zählte
    # Umsätze doppelt, die die Formate verschieden stückeln (FYRST bucht die Monatsgebühr als
    # 6,65, DATEV als 6,08 + 0,57). Vorrang: ein Tag mitten im Zeitraum einer Datei vor ihren
    # Randtagen (erster/letzter Tag können angeschnitten sein), dann Bankformat, dann die neueste.
    nach_tag: dict[str, dict[Path, list[FyrstParsedRow]]] = {}
    rang: dict[Path, tuple] = {}
    raender: dict[Path, tuple[str, str]] = {}
    for pfad, fmt, zeilen, bericht, mtime in gelesen:
        rang[pfad] = (_FORMAT_VORRANG.get(fmt, 9), -mtime, pfad.name, fmt, bericht)
        if zeilen:
            tage = [z.booking_date.isoformat() for z in zeilen]
            raender[pfad] = (min(tage), max(tage))
        for zeile in zeilen:
            nach_tag.setdefault(zeile.booking_date.isoformat(), {}).setdefault(pfad, []).append(zeile)

    bestand, vergeben, unklar = _bestand_index(db)
    key_bestand = Counter(_basis_key(k) for k in vergeben)
    # Eine Datei deckt jeden Tag ihres Zeitraums ab, auch umsatzfreie: dort sagt sie "Summe 0".
    # Ohne diese leeren Tage würde eine andere Datei an einem solchen Tag still nachgetragen und
    # ein Bestandsüberhang an Tagen ohne Quellzeilen nie gemeldet.
    for tag in set(nach_tag) | set(bestand):
        for pfad, (von, bis) in raender.items():
            if von < tag < bis:
                nach_tag.setdefault(tag, {}).setdefault(pfad, [])
    for tag in sorted(nach_tag):
        je_datei = nach_tag[tag]

        def am_rand(p: Path) -> bool:
            # Erster und letzter Tag einer Datei können angeschnitten sein (Exportzeitpunkt).
            return tag in raender[p]

        fps = {
            p: Counter(fingerabdruck(z.booking_date, z.direction, z.amount) for z in je_datei[p])
            for p in je_datei
        }
        summen = {p: _summen(fps[p].elements()) for p in je_datei}
        # Innen liegende Tage gelten als vollständig. Gibt es nur Randtage, ist die Datei mit
        # der höheren Tagessumme die vollständigere (ein angeschnittener Tag enthält nur weniger).
        pfad = min(je_datei, key=lambda p: (
            am_rand(p), -(summen[p]['inflow'] + summen[p]['outflow']) if am_rand(p) else 0, rang[p][:3],
        ))
        fmt, bericht, zeilen = rang[pfad][3], rang[pfad][4], je_datei[pfad]
        datei_summe = summen[pfad]
        im_bestand = bestand.get(tag, Counter())
        kandidaten = _fehlende_zeilen(zeilen, im_bestand, key_bestand)
        bestand_summe = _summen(im_bestand.elements())
        if kandidaten and tag in unklar:
            plan.hinweise.append(
                f'Bank {tag}: Bestand enthält Umsätze ohne Richtung - nicht importiert, manuell prüfen.'
            )
            continue
        # Ungeklärt ist ein Tag, wenn offen bleibt, welche Datei stimmt - dann melden statt raten,
        # auch wenn aus der gewählten nichts fehlt:
        # - eine andere Datei führt ihn als vollständig (innen) mit anderer Tagessumme;
        # - eine angeschnittene andere Datei nennt einen Umsatz, den die gewählte nicht hat. Ist
        #   die gewählte selbst vollständig (innen), zählt das nur bei abweichender Summe (dort ist
        #   gleiche Summe bei anderer Stückelung erklärt); ist auch sie angeschnitten, beweist eine
        #   gleiche Summe nichts.
        auswahl_innen = not am_rand(pfad)
        widerspruch = [
            p for p in je_datei if p != pfad and (
                (summen[p] != datei_summe if not am_rand(p) else
                 bool(fps[p] - fps[pfad]) and (summen[p] != datei_summe or not auswahl_innen))
            )
        ]
        if widerspruch:
            plan.hinweise.append(
                f'Bank {tag}: {pfad.name} und {", ".join(p.name for p in widerspruch)} '
                'nennen verschiedene Tagessummen - nicht importiert, manuell prüfen.'
            )
            continue
        if not kandidaten:
            # Nichts fehlt. Liegt der Bestand trotzdem über der Datei, sind dort Umsätze, die
            # die Bank nicht kennt (z.B. Altdubletten aus früheren Uploads): melden, nicht löschen.
            if bestand_summe != datei_summe:
                plan.tage_bestand_mehr[tag] = {
                    r: bestand_summe[r] - datei_summe[r] for r in ('inflow', 'outflow')
                }
            continue
        neu_summe = _summen(fingerabdruck(z.booking_date, z.direction, z.amount) for z in kandidaten)
        if bestand_summe == datei_summe and auswahl_innen:
            # Gleiche Tagessummen, nur anders gestückelt: der Tag ist vollständig. An einem
            # angeschnittenen Randtag beweist die gleiche Summe das nicht (Summenprobe unten).
            plan.tage_andere_aufteilung += 1
            continue
        if any(bestand_summe[r] + neu_summe[r] != datei_summe[r] for r in ('inflow', 'outflow')):
            plan.hinweise.append(
                f'Bank {tag}: Bestand und {pfad.name} passen nicht zusammen '
                f'(Bestand {_cent_text(bestand_summe)}, Datei {_cent_text(datei_summe)}) '
                '- nicht importiert, manuell prüfen.'
            )
            continue
        for zeile in kandidaten:
            _neu_aufnehmen(plan, zeile, fmt, pfad, bericht, vergeben, key_bestand)


def _fehlende_zeilen(zeilen: list[FyrstParsedRow], im_bestand: Counter,
                     key_bestand: Counter) -> list[FyrstParsedRow]:
    """Zeilen des Tages, die der Bestand nicht enthält, je Fingerabdruck mit Vielfachheit.
    Innerhalb eines Fingerabdrucks werden zuerst die Zeilen abgezogen, deren import_key
    (gleiches Format, gleicher Text) schon im Bestand steht - sonst entschiede die
    Reihenfolge, und eine vorhandene Steuerzahlung käme statt eines anderen Umsatzes
    gleicher Höhe ein zweites Mal hinein."""
    gruppen: dict[Fingerabdruck, list[FyrstParsedRow]] = {}
    for zeile in zeilen:
        gruppen.setdefault(fingerabdruck(zeile.booking_date, zeile.direction, zeile.amount), []).append(zeile)
    fehlend_gesamt: list[FyrstParsedRow] = []
    for fp, gruppe in gruppen.items():
        fehlend = len(gruppe) - im_bestand[fp]
        if fehlend <= 0:
            continue
        belegt: Counter = Counter()
        kandidaten = []
        for zeile in gruppe:
            basis = str(zeile.import_key)
            if belegt[basis] < key_bestand[basis]:
                belegt[basis] += 1
            else:
                kandidaten.append(zeile)
        fehlend_gesamt.extend(kandidaten[:fehlend])
    return fehlend_gesamt


def _summen(fps) -> dict[str, int]:
    summe = {'inflow': 0, 'outflow': 0}
    for _datum, richtung, cent in fps:
        summe[richtung] += cent
    return summe


def _cent_text(summe: dict[str, int]) -> str:
    return f"Eingang {summe['inflow'] / 100:.2f}, Ausgang {summe['outflow'] / 100:.2f}"


def _basis_key(import_key: str) -> str:
    return import_key.split('#', 1)[0]


def _neu_aufnehmen(plan: DatevRootImportPlan, zeile: FyrstParsedRow, fmt: str, pfad: Path,
                   bericht: BankDateiBericht, vergeben: set[str], key_bestand: Counter) -> None:
    import_key = _freier_key(str(zeile.import_key), vergeben)
    vergeben.add(import_key)
    key_bestand[_basis_key(import_key)] += 1
    prefix = 'bt-datev-' if fmt == 'datev_kontobewegungen' else 'bt-fyrst-'
    plan.bank_neu.append(BankNeuzeile(
        id=prefix + uuid.uuid4().hex[:12],
        datum=zeile.booking_date.isoformat(),
        richtung=str(zeile.direction),
        betrag=float(zeile.amount),
        gegenpartei=zeile.counterparty[:200],
        zweck=zeile.purpose[:500],
        quelle=pfad.name,
        import_key=import_key,
    ))
    bericht.neu += 1


def _bank_schreiben(db: sqlite3.Connection, neu: list[BankNeuzeile]) -> None:
    for z in neu:
        jahr, monat = int(z.datum[:4]), int(z.datum[5:7])
        db.execute(
            """
            INSERT INTO bank_transaction
              (id, date, month, year, counterparty, purpose, amount,
               vendor_id, expense_id, status, source_file, import_key, direction)
            VALUES (?, ?, ?, ?, ?, ?, ?, NULL, NULL, 'unmatched', ?, ?, ?)
            """,
            (z.id, z.datum, monat, jahr, z.gegenpartei, z.zweck, z.betrag, z.quelle,
             z.import_key, z.richtung),
        )


# ---------------------------------------------------------------------------- Ablauf


def _anzeige_name(root: Path, pfad: Path) -> str:
    try:
        return str(pfad.relative_to(root))
    except ValueError:
        return pfad.name


def build_datev_root_plan(root: Path, db: sqlite3.Connection) -> DatevRootImportPlan:
    """Liest den Datenort und berechnet, was sich ändern würde. Schreibt nichts."""
    plan = DatevRootImportPlan(root=root)
    if not root.is_dir():
        plan.hinweise.append(f'DATEV-Datenort fehlt: {root}')
        return plan
    # Die Symlink-Sperre gilt für den ganzen Pfad, nicht nur für die einzelnen Dateien:
    # ein verlinkter Datenort (oder Elternordner) würde sonst einen fremden Ordner einlesen.
    if os.path.realpath(root) != os.path.abspath(root):
        plan.hinweise.append(
            f'DATEV-Datenort führt über einen Symlink ({root} -> {os.path.realpath(root)}) '
            '- nicht gelesen. Den echten Pfad angeben.'
        )
        return plan
    root_fd = _ordner_fd(root)
    if root_fd is None:
        plan.hinweise.append(f'DATEV-Datenort nicht sicher lesbar (Symlink im Pfad?): {root}')
        return plan
    try:
        _belege_planen(root, root_fd, db, plan)
        _bank_planen(root, root_fd, db, plan)
    finally:
        os.close(root_fd)
    return plan


def import_datev_root(db: sqlite3.Connection, root: Path) -> tuple[DatevRootImportPlan, dict]:
    """Plant und schreibt unter EINER Schreibsperre (BEGIN IMMEDIATE): der Bestand, gegen den
    die Dubletten gezählt werden, kann sich bis zum Commit nicht mehr ändern. Alles oder
    nichts, samt Audit-Eintrag. Ohne Änderung wird nichts geschrieben."""
    if db.in_transaction:
        raise RuntimeError('import_datev_root braucht eine Verbindung ohne offene Transaktion.')
    db.execute('BEGIN IMMEDIATE')
    try:
        plan = build_datev_root_plan(root, db)
        ergebnis = _plan_schreiben(db, plan)
        db.commit()
    except BaseException:
        db.rollback()
        raise
    return plan, ergebnis


def _plan_schreiben(db: sqlite3.Connection, plan: DatevRootImportPlan) -> dict:
    ergebnis = {
        'belege_status': plan.belege.status if plan.belege else 'fehlt',
        'belege_zeilen': len(plan.belege.zeilen) if plan.belege_schreiben else 0,
        'bank_neu': len(plan.bank_neu),
    }
    if not plan.hat_neues:
        return ergebnis
    if plan.belege_schreiben:
        _belege_schreiben(db, plan.belege)
    _bank_schreiben(db, plan.bank_neu)
    db.execute(
        'INSERT INTO audit_log (id, entity_type, entity_id, action, actor, before_json, '
        'after_json, reason) VALUES (?, ?, ?, ?, NULL, ?, ?, ?)',
        (
            'al-' + uuid.uuid4().hex[:12],
            'datev_root_import',
            str(plan.root),
            'create',
            json.dumps({
                'belege_sha256': plan.belege.bisher_sha256 if plan.belege else None,
                'belege_zeilen': plan.belege.bisher_zeilen if plan.belege else 0,
            }, sort_keys=True),
            json.dumps({
                **ergebnis,
                'belege_sha256': plan.belege.sha256 if plan.belege_schreiben else None,
                'bank_transaction_ids': [z.id for z in plan.bank_neu],
            }, ensure_ascii=False, sort_keys=True),
            'Import aus dem DATEV-Datenort (belege_LATEST, Kontobewegungen, FYRST-Exporte).',
        ),
    )
    return ergebnis


def report_dict(plan: DatevRootImportPlan) -> dict:
    belege = plan.belege
    neu = plan.bank_neu
    return {
        'root': str(plan.root),
        'belege': None if belege is None else {
            'status': belege.status,
            'zeilen': len(belege.zeilen),
            'bisher_zeilen': belege.bisher_zeilen,
            'rechnungsdatum_von': belege.rechnungsdatum_von,
            'rechnungsdatum_bis': belege.rechnungsdatum_bis,
            'hinweis': belege.hinweis,
        },
        'bank_dateien': [vars(b) for b in plan.bank_dateien],
        'bank_neu': {
            'anzahl': len(neu),
            'eingang_summe': round(sum(z.betrag for z in neu if z.richtung == 'inflow'), 2),
            'ausgang_summe': round(sum(z.betrag for z in neu if z.richtung == 'outflow'), 2),
            'von': min((z.datum for z in neu), default=None),
            'bis': max((z.datum for z in neu), default=None),
        },
        'tage_andere_aufteilung': plan.tage_andere_aufteilung,
        'tage_bestand_mehr': {
            'anzahl': len(plan.tage_bestand_mehr),
            'eingang_mehr': round(sum(v['inflow'] for v in plan.tage_bestand_mehr.values()) / 100, 2),
            'ausgang_mehr': round(sum(v['outflow'] for v in plan.tage_bestand_mehr.values()) / 100, 2),
            'tage': sorted(plan.tage_bestand_mehr),
        },
        'hinweise': list(plan.hinweise),
    }


def report_markdown(plan: DatevRootImportPlan) -> str:
    d = report_dict(plan)
    zeilen = [f'# Import aus dem DATEV-Datenort', '', f'Ort: `{d["root"]}`', '']
    b = d['belege']
    if b is None:
        zeilen.append('- Belegexport: fehlt')
    else:
        zeilen.append(
            f'- Belegexport: {b["status"]}, {b["zeilen"]} Zeilen (bisher {b["bisher_zeilen"]}), '
            f'Rechnungsdatum {b["rechnungsdatum_von"]} bis {b["rechnungsdatum_bis"]}'
        )
    n = d['bank_neu']
    zeilen.append(
        f'- Bank neu: {n["anzahl"]} Umsätze ({n["von"]} bis {n["bis"]}), '
        f'Eingang {_eur(n["eingang_summe"])}, Ausgang {_eur(n["ausgang_summe"])}'
    )
    m = d['tage_bestand_mehr']
    if m['anzahl']:
        zeilen.append(
            f'- Bestand enthält an {m["anzahl"]} Tag(en) mehr als die Bankdatei '
            f'(Eingang {_eur(m["eingang_mehr"])}, Ausgang {_eur(m["ausgang_mehr"])}; '
            f'{m["tage"][0]} bis {m["tage"][-1]}) - mögliche Altdubletten, nichts gelöscht'
        )
    if d['tage_andere_aufteilung']:
        zeilen.append(f'- Tage mit gleicher Summe, aber anderer Stückelung (vollständig): '
                      f'{d["tage_andere_aufteilung"]}')
    zeilen += ['', '| Datei | Status | Format | Zeilen | Fehler | Neu | Zeitraum | Hinweis |',
               '|---|---|---|---:|---:|---:|---|---|']
    for f in d['bank_dateien']:
        zeilen.append(
            f'| {f["name"]} | {f["status"]} | {f["format"] or ""} | {f["zeilen"]} | '
            f'{f["fehlerhaft"]} | {f["neu"]} | {f["von"] or ""} - {f["bis"] or ""} | {f["hinweis"]} |'
        )
    if d['hinweise']:
        zeilen += ['', '## Hinweise', *[f'- {h}' for h in d['hinweise']]]
    return '\n'.join(zeilen) + os.linesep


def _eur(wert: float) -> str:
    return f'{wert:,.2f} EUR'.replace(',', 'X').replace('.', ',').replace('X', '.')
