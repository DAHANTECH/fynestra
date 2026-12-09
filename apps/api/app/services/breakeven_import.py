"""Break-Even Fixkosten-Quellen-Import - Parser (G3 Slice 1: CSV).

Reine, seiteneffektfreie Parse-Funktionen: Bytes einer Quelldatei -> strukturierte Vorschau-Zeilen.
KEINE Steuer-/Klassifikationslogik (das KI-Firma/Privat-Mapping kommt erst in Slice 4 als VORSCHLAG;
hier ist die Zielliste bereits durch den aufrufenden Endpunkt festgelegt). KEINE DB-Beruehrung.

Robustheit (Adversarial-QA-Linse): header-tolerant (deutsche/englische Spaltennamen), deutsche UND
englische Dezimaltrennung (``1.234,56`` / ``1234.56``), Trennzeichen-Sniffing (``,`` oder ``;``),
BOM-tolerant. Leere/kaputte Eingaben -> klare ValueError statt stiller Fehlzeilen.
"""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field


@dataclass
class ParsedRow:
    name: str
    category: str
    amount: float
    vst: bool
    once: bool


@dataclass
class ParsedImport:
    rows: list[ParsedRow]
    warnings: list[str] = field(default_factory=list)


# Spalten-Synonyme (lowercase, ohne Leer-/Sonderzeichen am Rand). Reihenfolge der Listen = Prioritaet.
_NAME_KEYS = ('name', 'bezeichnung', 'posten', 'anbieter', 'kostenart', 'beschreibung', 'titel')
_CATEGORY_KEYS = ('kategorie', 'category', 'kat', 'gruppe', 'art')
_AMOUNT_KEYS = (
    'betrag', 'betrag/monat', 'betragmonat', 'monatsbetrag', 'monat', 'amount', 'eur', 'eur/monat',
    'euro', 'wert', 'kosten', 'summe', 'preis',
)
_VST_KEYS = ('vst', 'vorsteuer', 'ust', 'mwst', 'umsatzsteuer')
_ONCE_KEYS = ('once', 'einmalig', 'einmal', 'einmalzahlung')

_TRUE_TOKENS = ('1', 'ja', 'j', 'yes', 'y', 'true', 'wahr', 'x')

# Max. Zeilen pro Import (Adversarial-QA: gegen riesige Dateien / spaeter Token-Kosten beim KI-Mapping).
MAX_ROWS = 1000
# PDF/MD-Extraktion (Slice 5, experimentell): Seiten-/Zeichen-Caps gegen riesige Dokumente + Token-Kosten.
_MAX_PDF_PAGES = 20
_MAX_TEXT_CHARS = 40000
# Max. Spalten, die beim Excel-Parsen ueberhaupt gelesen werden (DoS-Schutz gegen praeparierte
# Dimension wie A1:XFD...). Eine Fixkostenliste hat eine Handvoll Spalten - 64 ist grosszuegig.
_MAX_COLS = 64


def _norm_header(h: str) -> str:
    return re.sub(r'\s+', '', (h or '').strip().lower())


def _parse_amount(raw: str) -> float | None:
    """'1.234,56 EUR' / '1234.56' / '1 234,00' -> float. None, wenn keine Zahl erkennbar.

    Heuristik fuer das Dezimaltrennzeichen: kommen Punkt UND Komma vor, ist das ZULETZT stehende
    das Dezimaltrennzeichen (deutsch ``1.234,56``, englisch ``1,234.56``). Sonst: ein einzelnes
    Komma = Dezimal (deutsch), ein einzelner Punkt bleibt Dezimal.
    """
    if raw is None:
        return None
    # Unicode-Minuszeichen (echtes Minus U+2212, En-/Em-Dash) auf ASCII '-' normalisieren, sonst
    # wuerde das Regex unten sie entfernen und ein Minus-Betrag (Ausgabe) als positiv (Einnahme)
    # gelesen. DATEV/SAP nutzen zudem ein NACHGESTELLTES Minus ('500,00-') fuer Soll-Buchungen.
    txt = str(raw).strip().replace('−', '-').replace('–', '-').replace('—', '-')
    s = re.sub(r'[^0-9,.\-]', '', txt)
    if not s or set(s) <= {'-', '.', ','}:
        return None
    # Vorzeichen NUR aus fuehrendem ODER nachgestelltem Minus ableiten und genau diese entfernen.
    # Ein EINGEBETTETES Minus ('12-34', '2024-06-01') ist ein Trenner, kein Vorzeichen -> ungueltig
    # (sonst wuerde daraus stillschweigend 1234/20240601, Codex-B-P2).
    neg = s.startswith('-') or s.endswith('-')
    s = s.strip('-')
    if not s or '-' in s:
        return None
    has_dot, has_comma = '.' in s, ',' in s
    if has_dot and has_comma:
        if s.rfind(',') > s.rfind('.'):  # Komma steht hinten -> deutsches Format
            s = s.replace('.', '').replace(',', '.')
        else:  # Punkt steht hinten -> englisches Format
            s = s.replace(',', '')
    elif has_comma:
        s = s.replace(',', '.')
    elif has_dot:
        # Nur Punkt(e): deutsches Tausender-Format von englischem Dezimalpunkt unterscheiden. Eine oder
        # mehrere 3er-Gruppen (z.B. '2.000', '1.234.567') = Tausenderpunkte -> entfernen (sonst wuerde
        # '2.000' still zu 2,00 unter-importiert). Sonst Dezimalpunkt unveraendert ('180.00' -> 180.0).
        if re.fullmatch(r'-?\d{1,3}(\.\d{3})+', s):
            s = s.replace('.', '')
    try:
        val = float(s)
    except ValueError:
        return None
    return -val if neg else val


def _parse_bool(raw: str) -> bool:
    return _norm_header(raw) in _TRUE_TOKENS


def _is_ambiguous_thousands(raw: str) -> bool:
    """True, wenn der Rohwert EIN einzelner Punkt + genau drei Folgeziffern ohne Komma ist (z.B.
    '2.000'). Dieser Fall ist mehrdeutig: deutsch = Tausender (2000), englisch = Dezimal (2,00). Der
    Parser entscheidet sich fuer Tausender (deutsch-first) - die Vorschau warnt deshalb (Code-Review #3).
    Mehrere 3er-Gruppen ('1.234.567') sind eindeutig Tausender und loesen KEINE Warnung aus."""
    # Vorzeichen gleich behandeln wie _parse_amount (Unicode-Minus + fuehrendes/nachgestelltes '-'),
    # sonst wuerde z.B. '4.500-' (= -4500, deutsch-Tausender) faelschlich nicht als mehrdeutig zaehlen.
    txt = (raw or '').strip().replace('−', '-').replace('–', '-').replace('—', '-')
    s = re.sub(r'[^0-9,.\-]', '', txt).strip('-')
    return ',' not in s and re.fullmatch(r'\d{1,3}\.\d{3}', s) is not None


def _decode(data: bytes) -> str:
    # utf-8-sig entfernt ein evtl. BOM; latin-1 als verlustfreier Fallback fuer Alt-Exporte.
    for enc in ('utf-8-sig', 'utf-8', 'latin-1'):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode('utf-8', errors='replace')


def _match_col(headers: list[str], keys: tuple[str, ...]) -> int | None:
    """Index der ersten Spalte, deren normalisierter Header exakt einem Synonym entspricht;
    sonst die erste, die ein Synonym als Teilstring enthaelt. None, wenn nichts passt."""
    norm = [_norm_header(h) for h in headers]
    for k in keys:
        for i, h in enumerate(norm):
            if h == k:
                return i
    for k in keys:
        for i, h in enumerate(norm):
            if h and k in h:
                return i
    return None


def parse_cost_csv(data: bytes) -> ParsedImport:
    """CSV-Bytes -> Vorschau-Zeilen. Erwartet eine Kopfzeile mit mindestens einer Namens- und einer
    Betragsspalte (Synonyme s.o.). category/vst/once sind optional. Wirft ValueError bei leerer Datei
    oder fehlenden Pflichtspalten - der Endpunkt mappt das auf 422 mit klarer Meldung."""
    text = _decode(data)
    if not text.strip():
        raise ValueError('Die Datei ist leer.')

    # Trennzeichen sniffen (Semikolon ist im deutschen Excel-CSV ueblich); Fallback Komma.
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=',;\t')
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = ';' if sample.count(';') >= sample.count(',') else ','

    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    all_rows = [r for r in reader if any((c or '').strip() for c in r)]
    if not all_rows:
        raise ValueError('Die Datei enthaelt keine Zeilen.')
    return _parse_grid(all_rows)


def _parse_grid(all_rows: list[list[str]]) -> ParsedImport:
    """Gemeinsame Kernlogik fuer CSV und Excel: ein 2D-Gitter (Kopfzeile + Datenzeilen, alles als
    String) -> Vorschau-Zeilen. Header-Erkennung + Zeilen-Parsing identisch fuer beide Formate."""
    headers = all_rows[0]
    i_name = _match_col(headers, _NAME_KEYS)
    i_amount = _match_col(headers, _AMOUNT_KEYS)
    if i_name is None or i_amount is None:
        raise ValueError(
            'Kopfzeile nicht erkannt. Erwartet werden mindestens eine Namens-Spalte '
            '(z.B. "Name"/"Bezeichnung") und eine Betrags-Spalte (z.B. "Betrag"/"EUR/Monat").'
        )
    i_cat = _match_col(headers, _CATEGORY_KEYS)
    i_vst = _match_col(headers, _VST_KEYS)
    i_once = _match_col(headers, _ONCE_KEYS)

    rows: list[ParsedRow] = []
    warnings: list[str] = []
    skipped = 0
    ambiguous = 0
    for r in all_rows[1:]:
        if len(rows) >= MAX_ROWS:
            warnings.append(f'Es werden nur die ersten {MAX_ROWS} Zeilen importiert.')
            break

        def cell(idx: int | None) -> str:
            return (r[idx].strip() if idx is not None and idx < len(r) and r[idx] is not None else '')

        name = cell(i_name)
        amount_raw = cell(i_amount)
        amount = _parse_amount(amount_raw)
        if not name or amount is None:
            skipped += 1
            continue
        if _is_ambiguous_thousands(amount_raw):
            ambiguous += 1
        rows.append(ParsedRow(
            name=name[:80],
            category=cell(i_cat)[:60],
            amount=round(amount, 2),
            vst=_parse_bool(cell(i_vst)) if i_vst is not None else False,
            once=_parse_bool(cell(i_once)) if i_once is not None else False,
        ))

    if not rows:
        raise ValueError('Keine gueltigen Zeilen gefunden (Name + Betrag erforderlich).')
    if skipped:
        warnings.append(f'{skipped} Zeile(n) ohne gueltigen Namen/Betrag uebersprungen.')
    if ambiguous:
        warnings.append(
            f'{ambiguous} Betrag/Betraege im Format "2.000" wurden als Tausender gelesen '
            '(2.000 -> 2000). Bei englischem Dezimalformat (5.250 = 5,25) bitte den Betrag in der '
            'Vorschau korrigieren.'
        )
    return ParsedImport(rows=rows, warnings=warnings)


def _xlsx_cell_str(value: object) -> str:
    """Excel-Zelle -> String fuer den gemeinsamen Parser. Zahlen ohne Tausenderpunkte (Excel speichert
    Rohwerte) -> str; ganze Floats ohne Nachkommastellen sauber (2000.0 -> '2000'). None -> ''."""
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'ja' if value else 'nein'
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def parse_cost_xlsx(data: bytes) -> ParsedImport:
    """Excel-(.xlsx)-Bytes -> Vorschau-Zeilen (erstes Arbeitsblatt). Gleiche header-tolerante Logik wie
    CSV. read_only + data_only (Formelergebnisse statt Formeln). Wirft ValueError bei leerer/kaputter
    Datei oder fehlenden Pflichtspalten -> Endpunkt mappt auf 422."""
    import openpyxl  # lokaler Import: Dependency nur fuer den xlsx-Pfad geladen
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        raise ValueError('Die Excel-Datei konnte nicht gelesen werden (kein gueltiges .xlsx?).')
    try:
        ws = wb.worksheets[0] if wb.worksheets else None
        if ws is None:
            raise ValueError('Die Excel-Datei enthaelt kein Arbeitsblatt.')
        # HARTE Grenzen direkt an iter_rows (Codex P1): eine kleine, bewusst praeparierte .xlsx kann eine
        # riesige Dimension deklarieren (z.B. A1:XFD1048576) und sonst Millionen leerer Zellen durch die
        # Schleife treiben (DoS), obwohl die Datei winzig ist. max_row/max_col begrenzen die Iteration
        # UNABHAENGIG von der deklarierten Dimension - der Non-Empty-Zaehler allein reicht nicht.
        all_rows: list[list[str]] = []
        for excel_row in ws.iter_rows(min_row=1, max_row=MAX_ROWS + 2, max_col=_MAX_COLS, values_only=True):
            cells = [_xlsx_cell_str(c) for c in excel_row]
            if any(c.strip() for c in cells):
                all_rows.append(cells)
    finally:
        wb.close()
    if not all_rows:
        raise ValueError('Die Excel-Datei enthaelt keine Zeilen.')
    return _parse_grid(all_rows)


def extract_pdf_text(data: bytes) -> str:
    """PDF-Bytes -> Rohtext (Slice 5, experimentell). Liest bis _MAX_PDF_PAGES Seiten, kappt bei
    _MAX_TEXT_CHARS. Kein Textlayer / kaputtes PDF -> ValueError (Endpunkt -> 422)."""
    import pdfplumber  # lokaler Import: Dependency nur fuer den PDF-Pfad
    try:
        # Ressourcen-Grenze (bewusst, dokumentiert): pages= begrenzt die TEURE Arbeit - pdfplumber baut
        # + extrahiert nur die ersten _MAX_PDF_PAGES Seiten (Page-Objekte + Layout/Text). pdfminer walkt
        # zwar den Seiten-Baum zur Filterung, aber das ist billige Ref-Enumeration und durch den
        # 5-MB-Upload-Cap begrenzt (eine <=5 MB-PDF kann keinen unbegrenzten Seitenbaum kodieren). Den
        # PDF-Pfad auf rohes pdfminer umzubauen, nur um die billige Enumeration zu kappen, waere fuer ein
        # experimentelles Single-User-Feature unverhaeltnismaessig (Scope-Creep, Regressionsrisiko).
        with pdfplumber.open(io.BytesIO(data), pages=list(range(1, _MAX_PDF_PAGES + 1))) as pdf:
            parts: list[str] = []
            for page in pdf.pages:
                parts.append(page.extract_text() or '')
                if sum(len(p) for p in parts) >= _MAX_TEXT_CHARS:
                    break
    except Exception:
        raise ValueError('Die PDF-Datei konnte nicht gelesen werden (kein gueltiges PDF?).')
    text = '\n'.join(parts).strip()
    if not text:
        raise ValueError('Kein Text im PDF gefunden (gescanntes Bild ohne Textlayer wird nicht unterstuetzt).')
    return text[:_MAX_TEXT_CHARS]


def extract_md_text(data: bytes) -> str:
    """Markdown-/Text-Bytes -> Rohtext (Slice 5). Dekodiert tolerant, kappt bei _MAX_TEXT_CHARS."""
    text = _decode(data).strip()
    if not text:
        raise ValueError('Die Datei ist leer.')
    return text[:_MAX_TEXT_CHARS]
