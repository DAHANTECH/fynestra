"""AT-UVA: Nachweise aus dem Drive-Quartalsordner lesen und je Rechnung prüfen.

Der Quartalsordner `<Jahr>/Steuerpaket/AT/<Jahr>-Q<n>_*` ist die Belegablage,
die der Inhaber oder ein Agent füllt (Rechnungs-PDF aus StoreaBill, Ausfuhrnachweise aus
Rechnungen, Honorarnoten). FYNESTRA beschafft diese Dateien nicht selbst: es liest die
Unterordner, bettet sie mit gleichem Pfad ins Paket ein und meldet je Rechnung, welcher
Pflichtnachweis fehlt. Die Wurzel des Ordners bleibt draußen, dort liegen Mails und die
Tabellen, die FYNESTRA selbst erzeugt. Reines Lesen; die Funktionen werfen nie, ein Fehler wird
zum Status 'nicht_pruefbar' mit Grund.
"""
from __future__ import annotations

import io
import os
import re
import unicodedata
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from app.core.config import settings
from app.services.safe_local_read import SafeLocalReadNotRegular, open_nofollow_fd, regular_reader
from app.services.tax_package_drive_sync_export import BUCHHALTUNG_DRIVE_ROOT, drive_datei_id, steuerpaket_drive_base
from app.services.vat_ledger import AT_BERICHTIGUNGSHINWEIS

_ERLAUBT = {'.pdf', '.xlsx', '.csv', '.jpg', '.jpeg', '.png'}
# '_intern': Arbeitsstände für den Inhaber (Gegenproben, Vergleiche), nie für die Kanzlei.
_AUSGESCHLOSSEN = ('MAIL_', 'ERSETZT_', '_intern', '.', '~$')
_MAX_DATEI = 30 * 1024 * 1024
_MAX_GESAMT = 300 * 1024 * 1024


@dataclass(frozen=True)
class Nachweisdatei:
    pfad: str   # relativ zum Quartalsordner, Trenner '/'
    data: bytes


@dataclass
class Belegordner:
    status: str   # 'gefunden' | 'fehlt' | 'nicht_pruefbar'
    grund: str = ''
    name: str = ''
    dateien: list[Nachweisdatei] = field(default_factory=list)
    übersprungen: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class Rechnungsprüfung:
    invoice_number: str
    kunde: str
    kennzahlen: tuple[str, ...]
    rechnung_pdf: str | None = None
    rechnung_aus_drive: bool = True   # False: über beleg_path eingebettet, Pfad ist schon Paketpfad
    austritt: str | None = None
    mrn: str | None = None
    berichtigung_noetig: bool = False
    berichtigung_ordner: str | None = None
    berichtigung_storno: str | None = None
    berichtigung_neu: str | None = None
    uid_frage: str | None = None
    fehlt: list[str] = field(default_factory=list)
    pflicht: list[tuple[str, str | None, str | None]] = field(default_factory=list)   # (Art, Pfad, Lücke)
    hinweise: list[str] = field(default_factory=list)


def _drive_root() -> Path | None:
    if settings.steuerpaket_drive_root is not None:
        return settings.steuerpaket_drive_root
    return BUCHHALTUNG_DRIVE_ROOT if settings.app_env == 'live' else None


def lies_belegordner(period_year: int, period_index: int, root: Path | None = None) -> Belegordner:
    root = root if root is not None else _drive_root()
    if root is None:
        return Belegordner('nicht_pruefbar', 'Drive-Ablage nur im Live-Betrieb oder mit STEUERPAKET_DRIVE_ROOT')
    basis = steuerpaket_drive_base(period_year, 'AT', root)
    praefix = f'{period_year}-Q{period_index}'
    # Kein Symlink unterhalb des konfigurierten Roots (Codex-Review 04.11.2026): O_NOFOLLOW und
    # followlinks=False schützen nur die letzte Pfadkomponente.
    teil = Path(root)
    try:
        for name in basis.relative_to(root).parts:
            teil = teil / name
            if teil.is_symlink():
                return Belegordner('nicht_pruefbar', f'{teil.name} ist ein Symlink')
    except OSError as exc:
        return Belegordner('nicht_pruefbar', f'{teil.name}: {exc.__class__.__name__}')
    try:
        treffer = sorted(e.name for e in os.scandir(basis)
                         if e.is_dir(follow_symlinks=False)
                         and (e.name == praefix or e.name.startswith(praefix + '_')))
    except FileNotFoundError:
        return Belegordner('fehlt', f'Ordner {basis} fehlt')
    except OSError as exc:
        return Belegordner('nicht_pruefbar', f'{basis.name}: {exc.__class__.__name__}')
    if not treffer:
        return Belegordner('fehlt', f'kein Quartalsordner {praefix}_* unter {basis}')
    if len(treffer) > 1:
        return Belegordner('nicht_pruefbar', 'mehrere Quartalsordner: ' + ', '.join(treffer))
    ordner = basis / treffer[0]
    if ordner.is_symlink():
        return Belegordner('nicht_pruefbar', f'{treffer[0]} ist ein Symlink')
    ergebnis = Belegordner('gefunden', name=treffer[0])
    gesamt = 0
    try:
        def _walk_fehler(exc: OSError) -> None:
            # Ein unlesbarer Unterordner darf nicht still fehlen (Codex-Review 04.11.2026).
            rel = os.path.relpath(exc.filename or str(ordner), ordner).replace(os.sep, '/')
            ergebnis.übersprungen.append((rel + '/', f'Ordner nicht lesbar ({exc.__class__.__name__})'))

        for dirpath, dirnames, filenames in os.walk(ordner, followlinks=False, onerror=_walk_fehler):
            dirnames[:] = sorted(d for d in dirnames if not d.startswith(_AUSGESCHLOSSEN))
            rel_dir = os.path.relpath(dirpath, ordner)
            if rel_dir == '.':
                continue
            for name in sorted(filenames):
                rel = f'{rel_dir}/{name}'.replace(os.sep, '/')
                if name.startswith(_AUSGESCHLOSSEN):
                    continue
                if Path(name).suffix.lower() not in _ERLAUBT:
                    ergebnis.übersprungen.append((rel, 'Dateityp nicht zugelassen'))
                    continue
                try:
                    fh, st = regular_reader(open_nofollow_fd(os.path.join(dirpath, name)))
                    with fh:
                        if st.st_size > _MAX_DATEI or gesamt + st.st_size > _MAX_GESAMT:
                            ergebnis.übersprungen.append((rel, 'zu groß'))
                            continue
                        data = fh.read(_MAX_DATEI + 1)
                except (OSError, SafeLocalReadNotRegular) as exc:
                    ergebnis.übersprungen.append((rel, f'nicht lesbar ({exc.__class__.__name__})'))
                    continue
                gesamt += len(data)
                ergebnis.dateien.append(Nachweisdatei(rel, data))
    except OSError as exc:
        return Belegordner('nicht_pruefbar', f'{treffer[0]}: {exc.__class__.__name__}')
    return ergebnis


_STREAM = re.compile(rb'stream\r?\n(.*?)\r?\nendstream', re.S)
_STRING = re.compile(rb'\(((?:\\.|[^\\)])*)\)', re.S)
_HEX = re.compile(rb'(?<!<)<([0-9A-Fa-f\s]+)>(?!>)')
_ESCAPES = {ord('n'): 10, ord('r'): 13, ord('t'): 9, ord('b'): 8, ord('f'): 12}


def _pdf_string(roh: bytes) -> str:
    out = bytearray()
    i = 0
    while i < len(roh):
        c = roh[i]
        if c == 0x5C and i + 1 < len(roh):
            n = roh[i + 1]
            if n in _ESCAPES:
                out.append(_ESCAPES[n])
                i += 2
            elif 0x30 <= n <= 0x37:
                j = i + 1
                while j < min(i + 4, len(roh)) and 0x30 <= roh[j] <= 0x37:
                    j += 1
                out.append(int(roh[i + 1:j], 8) & 0xFF)
                i = j
            else:
                out.append(n)
                i += 2
        else:
            out.append(c)
            i += 1
    b = bytes(out)
    if len(b) >= 2 and len(b) % 2 == 0 and b[0::2].count(0) * 2 >= len(b) // 2:
        return b.decode('utf-16-be', errors='ignore')
    return b.decode('latin-1')


def pdf_text(data: bytes) -> str:
    """Text aus den Flate-Streams eines PDF (StoreaBill/dompdf), nur Standardbibliothek.
    Liefert '' wenn nichts lesbar ist; der Aufrufer meldet dann 'nicht prüfbar'."""
    teile: list[str] = []
    gesamt = 0
    for m in _STREAM.finditer(data):
        try:
            # Entpackte Größe begrenzen (Bildstreams, Kompressionsbomben): 5 MB je Stream, 20 MB gesamt.
            inhalt = zlib.decompressobj().decompress(m.group(1), 5 * 1024 * 1024)
        except zlib.error:
            continue
        gesamt += len(inhalt)
        if gesamt > 20 * 1024 * 1024:
            break
        teile.extend(_pdf_string(s) for s in _STRING.findall(inhalt))
        for h in _HEX.findall(inhalt):
            try:
                teile.append(_pdf_string(bytes.fromhex(re.sub(rb'\s', b'', h).decode())))
            except ValueError:
                continue
    return ' '.join(teile)


_UID_RE = re.compile(r'(?:Umsatzsteuer-?ID|USt-?ID(?:-?Nr)?\.?|UID(?:-Nr\.?)?)\s*:?\s*([A-Z]{2}U?\s?\d[\d ]{7,11})',
                     re.IGNORECASE)
_MRN_RE = re.compile(r'MRN[-_ ]?([0-9]{2}[A-Z]{2}[0-9A-Z]{14})')


def _ascii(text: str) -> str:
    text = unicodedata.normalize('NFC', text).lower().replace('ä', 'ae').replace('ö', 'oe').replace('ü', 'ue').replace('ß', 'ss')
    return unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode()


_NEU_KENNZEICHEN = {'entwurf', 'neu', 'neue', 'berichtigt', 'berichtigte', 'berichtigung',
                    'korrigiert', 'korrigierte', 'korrektur'}
_KEIN_NAME = {'gmbh', 'mbh', 'ges', 'kg', 'og', 'ag', 'ug', 'eu', 'ltd', 'inc', 'llc', 'sarl', 'sagl',
              'gbr', 'ohg', 'kgaa', 'eg', 'ev', 'co', 'und', 'the', 'solution', 'solutions', 'handel',
              'service', 'services', 'group', 'holding', 'firma', 'inh'}


def _kunden_nachname(kunde: str) -> str | None:
    """Letztes Namenswort (>= 3 Zeichen, keine Rechtsform): 'Beispiel GmbH (Max Mustermann)' -> 'mustermann'.
    Rechtsformen und Allerweltswörter tragen keine Zuordnung ('Alpha GmbH' -> 'alpha')."""
    tokens = [t for t in re.split(r'[^a-z0-9]+', _ascii(kunde))
              if len(t) >= 3 and t not in _KEIN_NAME and not t.isdigit()]
    return tokens[-1] if tokens else None


def _ausgang_schluessel(pfad: str) -> str:
    # Nur die MRN belegt denselben Ausfuhrvorgang; ohne MRN ist jede Datei ein eigener Vorgang.
    m = _MRN_RE.search(pfad)
    return m.group(1) if m else pfad


def _rechnungsnummern(pfad: str) -> set[str]:
    """Neunstellige Zahlen im Pfad (Rechnungsnummern; Datumsangaben sind achtstellig)."""
    return {t for t in re.split(r'[^0-9]+', pfad) if len(t) == 9}


def _datei_token(pfad: str, token: str) -> bool:
    return token in re.split(r'[^a-z0-9]+', _ascii(pfad))


def _genau_einer(p: Rechnungsprüfung, art: str, kandidaten: list[str], fehlt_text: str) -> str | None:
    """Invariante aller Pflichtnachweise: genau ein passendes Dokument. Keins -> fehlt, mehrere ->
    mehrdeutig (fehlt). Ergebnis steht in `p.pflicht`; `p.fehlt` wird nur von hier befüllt, damit
    Manifest, Tabellen und Mail dieselbe Wahrheit zeigen."""
    if len(kandidaten) == 1:
        p.pflicht.append((art, kandidaten[0], None))
        return kandidaten[0]
    grund = fehlt_text if not kandidaten else f"{fehlt_text}: mehrere Kandidaten ({', '.join(kandidaten)})"
    p.pflicht.append((art, None, grund))
    p.fehlt.append(grund)
    return None


def _wörter(name: str) -> set[str]:
    return set(re.split(r'[^a-z0-9]+', _ascii(name)))


def prüfe_rechnungen(at_belege: list[dict], ordner: Belegordner,
                     eingebettet: dict[str, tuple[str, bytes]] | None = None,
                     *, ust_idnr_at: str | None = None) -> list[Rechnungsprüfung]:
    """Pflichtnachweise je AT-Rechnung, jeweils genau ein PDF (`_genau_einer`):
    - Rechnungs-PDF `*AR_<Nr>*` außerhalb von Entwurfs-/Berichtigungsordnern; nur wenn der
      Drive-Ordner keine hat, die über `beleg_path` eingebettete Rechnung (`eingebettet`).
    - Kz 011: Austrittsbestätigung (Wort im Dateinamen), mit der Rechnungsnummer oder - nur bei
      genau einer Ausfuhrrechnung des Kunden und ohne fremde Rechnungsnummer - mit dem Nachnamen;
      mehrere Dateien zählen als ein Nachweis nur bei gleicher MRN.
    - Berichtigungsfall: genau ein Ordner `<Nr>_Berichtigung*`, darin genau eine Stornorechnung
      (Wort 'storno...rechnung') und genau eine gekennzeichnete neue Rechnung.
    - Kz 022 ohne Berichtigungsbedarf: AT-UID auf der Rechnung."""
    ust_idnr_at = str(ust_idnr_at or '').replace(' ', '').upper()
    eingebettet = eingebettet or {}
    je_nr: dict[str, list[dict]] = {}
    for b in at_belege:
        je_nr.setdefault(str(b.get('invoice_number') or b.get('id')), []).append(b)
    pdfs = [d.pfad for d in ordner.dateien if d.pfad.lower().endswith('.pdf')]
    daten = {d.pfad: d.data for d in ordner.dateien}
    austritte = [x for x in pdfs if 'austrittsbest' in _ascii(x.rsplit('/', 1)[-1])]
    nachnamen_011: dict[str | None, int] = {}
    for zeilen in je_nr.values():
        if any(str(z.get('kennzahl') or '022') == '011' for z in zeilen):
            name = _kunden_nachname(str(zeilen[0].get('customer_name') or ''))
            nachnamen_011[name] = nachnamen_011.get(name, 0) + 1
    ergebnis = []
    for nr, zeilen in je_nr.items():
        kunde = str(zeilen[0].get('customer_name') or '')
        kz = tuple(sorted({str(z.get('kennzahl') or '022') for z in zeilen}))
        p = Rechnungsprüfung(nr, kunde, kz)
        p.berichtigung_noetig = any(z.get('pruefhinweis') == AT_BERICHTIGUNGSHINWEIS for z in zeilen)
        ergebnis.append(p)

        ar = re.compile(rf'(?:^|[_ ])AR_{re.escape(nr)}(?:[_ .]|$)')
        originale = [x for x in pdfs if ar.search(x.rsplit('/', 1)[-1])
                     and not any(k in _ascii(x) for k in ('entwurf', 'entwuerf', 'berichtigung'))]
        if not originale and nr in eingebettet:
            p.rechnung_aus_drive = False
            originale = [eingebettet[nr][0]]
        p.rechnung_pdf = _genau_einer(p, 'Rechnungs-PDF', originale, f'Rechnungs-PDF (Dateiname mit AR_{nr})')
        pdf_daten = (daten.get(p.rechnung_pdf) if p.rechnung_aus_drive else eingebettet[nr][1]) if p.rechnung_pdf else None

        if '011' in kz:
            mit_nr = [x for x in austritte if nr in _rechnungsnummern(x)]
            nachname = _kunden_nachname(kunde)
            mit_name = [x for x in austritte if nachname and nachnamen_011.get(nachname) == 1
                        and _datei_token(x, nachname) and not (_rechnungsnummern(x) - {nr})]
            kandidaten = mit_nr or mit_name
            # Bestätigung + Dachser-Mail zur selben MRN sind EIN Ausgang: die Bestätigung zählt.
            if kandidaten and len({_ausgang_schluessel(x) for x in kandidaten}) == 1:
                kandidaten = sorted(kandidaten, key=lambda x: 'mail' in _wörter(x.rsplit('/', 1)[-1]))[:1]
            p.austritt = _genau_einer(p, 'Austrittsbestätigung', kandidaten, 'Austrittsbestätigung (Ausfuhrnachweis)')
            m = _MRN_RE.search(p.austritt) if p.austritt else None
            p.mrn = m.group(1) if m else None

        if p.berichtigung_noetig:
            def _fassung(pfad: str) -> str | None:
                teile = pfad.split('/')[:-1]
                i = next((i for i, teil in enumerate(teile) if teil.startswith(f'{nr}_Berichtigung')), None)
                return None if i is None else '/'.join(teile[:i + 1])
            fassungen = sorted({f for f in map(_fassung, pdfs) if f})
            ordner_pfad = _genau_einer(p, 'Berichtigungsordner', fassungen,
                                       f'Berichtigungsordner {nr}_Berichtigung')
            if ordner_pfad is not None:
                p.berichtigung_ordner = ordner_pfad.rsplit('/', 1)[-1]
                darin = [x for x in pdfs if _fassung(x) == ordner_pfad]
                storno = [x for x in darin if any(w.startswith('storno') and w.endswith('rechnung') or w == 'storno'
                                                  for w in _wörter(x.rsplit('/', 1)[-1]))]
                neu = [x for x in darin if x not in storno
                       and 'rechnung' in _wörter(x.rsplit('/', 1)[-1])
                       and _wörter(x.rsplit('/', 1)[-1]) & _NEU_KENNZEICHEN
                       and not any(k in _ascii(x.rsplit('/', 1)[-1]) for k in ('falsch', 'original'))]
                p.berichtigung_storno = _genau_einer(p, 'Stornorechnung', storno, f'Stornorechnung zu {nr}')
                # Eine Berichtigung kann mehrere neue Rechnungen ergeben (A: Österreich 20 %,
                # B: Deutschland igL). Mehrere gelten nur mit je eigenem Buchstaben nach 'Rechnung';
                # sonst sind es Fassungen derselben Rechnung (Kopie, v1/v2) und bleiben offen.
                def _teil(pfad: str) -> str | None:
                    w = re.split(r'[^a-z0-9]+', _ascii(pfad.rsplit('/', 1)[-1]))
                    i = w.index('rechnung')
                    return w[i + 1] if i + 1 < len(w) and re.fullmatch(r'[a-z]', w[i + 1]) else None
                teile = [_teil(x) for x in neu]
                if len(neu) > 1 and (None in teile or len(set(teile)) != len(teile)):
                    p.berichtigung_neu = _genau_einer(p, 'neue Rechnung', neu, f'neue Rechnung zu {nr}')
                elif not neu:
                    p.berichtigung_neu = _genau_einer(p, 'neue Rechnung', [], f'neue Rechnung zu {nr}')
                else:
                    p.berichtigung_neu = neu[0]
                    p.pflicht += [('neue Rechnung', x, None) for x in neu]
        elif '022' in kz and pdf_daten is not None:
            text = pdf_text(pdf_daten)
            if not ust_idnr_at:
                p.hinweise.append('UID auf der Rechnung nicht prüfbar (eigene AT-UID nicht hinterlegt)')
            elif not text.strip():
                p.hinweise.append('UID auf der Rechnung nicht prüfbar (PDF ohne lesbaren Text)')
            elif ust_idnr_at not in text.replace(' ', ''):
                gefunden = sorted({u.replace(' ', '').upper() for u in _UID_RE.findall(text)} - {ust_idnr_at})
                if gefunden:
                    p.uid_frage = (f"Die Rechnung trägt {' / '.join(gefunden)} "
                                   f'statt meiner österreichischen UID {ust_idnr_at}.')
                else:
                    # Keine UID gelesen heißt nicht 'keine UID auf der Rechnung'.
                    p.hinweise.append('UID auf der Rechnung nicht prüfbar (keine UID im lesbaren Text)')
    return ergebnis


# ---------------------------------------------------------------------------
# Online-Links für die Mail
# ---------------------------------------------------------------------------

FYNESTRA_FINAL = 'Fynestra final'
EXPORT_SUFFIX = 'FYNESTRA'   # Ordnersuffix des Drive-Exports (Route drive-sync-export)


@dataclass(frozen=True)
class OnlineLinks:
    """Links auf den Drive-Export des Pakets. Alle drei oder keiner: fehlt einer, nennt `grund`
    den Anlass, und die Mail bekommt einen Vorab-Hinweis statt eines erfundenen Links."""
    ordner: str | None = None
    zusammenfassung: str | None = None
    rechnungsliste: str | None = None
    grund: str = ''

    @property
    def vollständig(self) -> bool:
        return bool(self.ordner and self.zusammenfassung and self.rechnungsliste)


def _xlsx_werte(data: bytes) -> list:
    import openpyxl   # lokaler Import wie im Paketbau
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        return [(ws.title, [tuple(row) for row in ws.iter_rows(values_only=True)]) for ws in wb.worksheets]
    finally:
        wb.close()


def _gleiche_datei(pfad: Path, erwartet: os.stat_result) -> bool:
    try:
        st = os.lstat(pfad)
    except OSError:
        return False
    return ((st.st_dev, st.st_ino, st.st_mtime_ns, st.st_size)
            == (erwartet.st_dev, erwartet.st_ino, erwartet.st_mtime_ns, erwartet.st_size))


def lies_online_links(period_year: int, export_ordner: str, tabellen: list[tuple[str, bytes]],
                      root: Path | None = None) -> OnlineLinks:
    """Liest die Google-IDs des Drive-Exports `<AT>/Fynestra final/<export_ordner>` und seiner
    beiden Tabellen (Zusammenfassung, Rechnungsliste) aus dem Drive-Mount. Ein Tabellen-Link
    entsteht nur, wenn die Tabelle dort dieselben Werte hat wie im gerade gebauten Paket: eine
    ältere Fassung soll die Kanzlei nicht online sehen. Reines Lesen, wirft nie."""
    root = root if root is not None else _drive_root()
    if root is None:
        return OnlineLinks(grund='Drive-Ablage nur im Live-Betrieb oder mit STEUERPAKET_DRIVE_ROOT')
    ordner = steuerpaket_drive_base(period_year, 'AT', root) / FYNESTRA_FINAL / export_ordner
    neu = 'in FYNESTRA "Erstellen" klicken (legt das Paket nach Drive), Synchronisierung abwarten, ZIP neu erzeugen'
    warten = 'Synchronisierung abwarten, ZIP neu erzeugen'
    teil = Path(root)
    try:
        for name in ordner.relative_to(root).parts:
            teil = teil / name
            if teil.is_symlink():
                return OnlineLinks(grund=f'{teil.name} ist ein Symlink')
        if not ordner.is_dir():
            return OnlineLinks(grund=f'Paket liegt nicht in Drive ({FYNESTRA_FINAL}/{export_ordner}): {neu}')
    except OSError as exc:
        return OnlineLinks(grund=f'{teil.name}: {exc.__class__.__name__}')
    # Geprüfte Datei und gelesene ID gehören zusammen (Codex-Review 06.11.2026): IDs nur ohne
    # Symlink-Folgen lesen und danach per lstat bestätigen, dass am Pfad noch dieselbe Datei liegt.
    geändert = f'{export_ordner} wurde während der Prüfung geändert: ZIP neu erzeugen'
    try:
        ordner_st = os.lstat(ordner)
    except OSError as exc:
        return OnlineLinks(grund=f'{export_ordner}: {exc.__class__.__name__}')
    ordner_id = drive_datei_id(ordner, symlink_folgen=False)
    if not _gleiche_datei(ordner, ordner_st):
        return OnlineLinks(grund=geändert)
    if not ordner_id:
        return OnlineLinks(grund=f'Ordner {export_ordner} hat noch keine Google-ID: {warten}')
    ids: list[str] = []
    for name, data in tabellen:
        pfad = ordner / name
        try:
            fh, st = regular_reader(open_nofollow_fd(str(pfad)))
            with fh:
                if st.st_size > _MAX_DATEI:
                    return OnlineLinks(grund=f'{name} in Drive ist zu groß')
                online = fh.read(_MAX_DATEI + 1)
        except FileNotFoundError:
            return OnlineLinks(grund=f'{name} fehlt im Drive-Export: {neu}')
        except (OSError, SafeLocalReadNotRegular) as exc:
            return OnlineLinks(grund=f'{name} in Drive nicht lesbar ({exc.__class__.__name__})')
        try:
            gleich = _xlsx_werte(online) == _xlsx_werte(data)
        except Exception as exc:   # beschädigte oder halb synchronisierte Datei
            return OnlineLinks(grund=f'{name} in Drive nicht lesbar ({exc.__class__.__name__})')
        if not gleich:
            return OnlineLinks(grund=f'{name} in Drive ist eine ältere Fassung: {neu}')
        datei_id = drive_datei_id(pfad, symlink_folgen=False)
        if not _gleiche_datei(pfad, st):
            return OnlineLinks(grund=geändert)
        if not datei_id:
            return OnlineLinks(grund=f'{name} hat noch keine Google-ID: {warten}')
        ids.append(datei_id)
    if len(ids) != 2:
        return OnlineLinks(grund='Zusammenfassung und Rechnungsliste erwartet')
    if not _gleiche_datei(ordner, ordner_st):
        return OnlineLinks(grund=geändert)
    return OnlineLinks(ordner=f'https://drive.google.com/drive/folders/{ordner_id}',
                       zusammenfassung=f'https://docs.google.com/spreadsheets/d/{ids[0]}/edit',
                       rechnungsliste=f'https://docs.google.com/spreadsheets/d/{ids[1]}/edit')
