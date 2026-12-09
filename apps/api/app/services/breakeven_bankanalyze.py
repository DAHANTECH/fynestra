"""G4 Slice 1: Bank-Bewegungs-Analyse (DATEV-Kontobewegungs-Export -> Zahlungsanalyse).

Es gibt keine vorbereitete Fixkostenliste; die Quelle ist ein Kontobewegungs-Export
(Transaktionsstrom). Dieses Modul klassifiziert die Bewegungen DETERMINISTISCH (keine KI - die
Typisierung muss auditierbar sein) je Empfaenger-Gruppe in volle Kostenkontrolle:
Einzahlung / Umbuchung-Entnahme / Karten-Sammelbuchung / Steuer-Termin / wiederkehrend / einmalig.

Harte Datenwahrheit-Grenze: NUR Typ 'wiederkehrend' ist spaeter (Slice 2) als Fixkosten in die
Break-Even-Rechnung uebernehmbar. Einmaliges/Steuer/Umbuchung/Karten werden angezeigt und
analysierbar, sind aber KEINE Fixkosten. Teilzeitraum wird nie still auf ein Volljahr hochgerechnet.

Reines, seiteneffektfreies Lesen: Bytes -> strukturierte Analyse. KEINE Persistenz, KEINE DB.
``_parse_amount`` wird aus breakeven_import wiederverwendet (eine Wahrheit fuer das Betragsparsen).
"""
from __future__ import annotations

import csv
import io
import re
import statistics
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

from app.core.operator_rules import rule_strings
from app.services.breakeven_import import _parse_amount, _decode, _is_ambiguous_thousands

# Konto-Eigner (Umbuchung/Entnahme-Erkennung). Eine Belastung AN den Eigner ist keine Ausgabe,
# sondern eine Privatentnahme/Umbuchung -> nie Fixkosten. Heuristik, vom Owner erweiterbar.

# Behoerden/Steuer-Empfaenger (Steuer-Termin). NICHT 'steuerberatung'/'stb' (das ist ein Vendor =
# laufende Kosten). Bewusst auf echte Kassen/Aemter beschraenkt (Datenprofil 27.06.).
_AUTHORITY_KEYS = (
    'finanzamt', 'landeshauptkasse', 'bundeskasse', 'hauptzollamt', 'stadtkasse', 'kreiskasse',
    'gemeindekasse', 'zollamt', 'hauptzoll', 'oberfinanz',
)

# Karten-/Sammelbuchung (z.B. "ABRECHNUNG KARTE" buendelt hunderte Einzel-Kartenzahlungen unter
# einem Pseudo-Empfaenger - kein realer Payee, riesige Betragsstreuung -> nie Fixkosten).
_CARD_COLLECTOR_KEYS = ('abrechnung karte', 'kartenabrechnung', 'kartenzahlung sammel')

# Caps (Adversarial-QA: gegen riesige Statements + Antwortgroesse).
_MAX_TX = 8000              # max. verarbeitete Transaktionszeilen
_MAX_GROUPS = 400           # max. zurueckgegebene Gruppen (nach Betrag sortiert), Rest -> Warnung
_MAX_TX_PER_GROUP = 60      # Zahlungsverlauf je Gruppe gekappt (Anzeige), occurrences bleibt voll

# Wiederkehr: >=3 verschiedene Monate (Datenprofil: trennt echte Daueraufträge von Zufalls-Doppeln).
_RECUR_MIN_MONTHS = 3
# Betragsstabilitaet (fix vs. variabel): max <= min * 1.30 gilt als stabil.
_STABLE_RATIO = 1.30

BankType = str  # 'einzahlung'|'umbuchung_entnahme'|'karten_sammel'|'steuer_termin'|'wiederkehrend'|'einmalig'
Cadence = str   # 'monatlich'|'quartalsweise'|'jaehrlich'|'unregelmaessig'|'einmalig'


@dataclass
class BankTx:
    d: Optional[date]
    amount: float
    zweck: str


@dataclass
class BankGroup:
    name: str
    iban: str
    type: BankType
    cadence: Cadence
    stable: Optional[bool]          # nur fuer Ausgaben aussagekraeftig (sonst None)
    occurrences: int
    months: int                     # Anzahl verschiedener Kalendermonate
    amount_typical: float           # Median des (Absolut-)Betrags
    amount_min: float
    amount_max: float
    amount_monthly: float           # auf Monat normiert (quartalsweise/3, jaehrlich/12), sonst typical
    total: float                    # Summe (vorzeichenbehaftet: Ausgaben negativ)
    confidence: str                 # 'hoch'|'mittel'|'niedrig'
    sample_zweck: str
    first_date: Optional[str] = None  # frueheste/spaeteste Buchung der Gruppe (ISO) - aus dem VOLLEN
    last_date: Optional[str] = None   # Datensatz (nicht der gekappten transactions-Liste), fuer korrekte
    #                                   Monatsnormierung downstream (Nenner = verstrichene Kalendermonate).
    transactions: list[dict] = field(default_factory=list)


@dataclass
class BankAnalysis:
    period_from: Optional[str]
    period_to: Optional[str]
    months_covered: int
    incoming_count: int
    incoming_sum: float
    outgoing_count: int
    outgoing_sum: float
    groups: list[BankGroup]
    warnings: list[str] = field(default_factory=list)


def _norm(s: str) -> str:
    return re.sub(r'\s+', ' ', (s or '').strip().lower())


# Header-Signatur des DATEV-Kontobewegungs-Exports: Empfaenger + Verwendungszweck + Betrag +
# Buchungsdatum muessen gemeinsam vorkommen (so wird ein simples Bezeichnung/Betrag-Raster NICHT
# faelschlich als Bank-Export erkannt).
def is_bank_export(headers: list[str]) -> bool:
    h = {re.sub(r'[^a-z]', '', (c or '').lower()) for c in headers}
    blob = ' '.join(h)
    has_payee = any('empfnger' in x or 'empfaenger' in x or 'auftraggeber' in x for x in h)
    has_zweck = any('verwendungszweck' in x for x in h)
    has_amount = any('betrag' in x for x in h)
    has_date = any('buchungsdatum' in x or 'buchungstag' in x for x in h)
    return has_payee and has_zweck and has_amount and has_date


def _find(headers_norm: list[str], *needles: str) -> Optional[int]:
    for i, h in enumerate(headers_norm):
        if any(n in h for n in needles):
            return i
    return None


def _parse_date(raw: str) -> Optional[date]:
    s = (raw or '').strip()
    for fmt in ('%d.%m.%Y', '%d.%m.%y', '%Y-%m-%d'):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def _cadence_from_dates(dates: list[date]) -> Cadence:
    ds = sorted(d for d in dates if d)
    if len(ds) <= 1:
        return 'einmalig'
    gaps = [(ds[i] - ds[i - 1]).days for i in range(1, len(ds))]
    gaps = [g for g in gaps if g > 0]
    if not gaps:
        return 'einmalig'
    med = statistics.median(gaps)
    if med <= 45:
        return 'monatlich'
    if med <= 135:
        return 'quartalsweise'
    if med <= 400:
        return 'jaehrlich'
    return 'unregelmaessig'


def _monthly_equiv(typical: float, cadence: Cadence) -> float:
    if cadence == 'quartalsweise':
        return round(typical / 3.0, 2)
    if cadence == 'jaehrlich':
        return round(typical / 12.0, 2)
    return typical  # monatlich / unregelmaessig / einmalig: Originalbetrag


def _classify_type(name: str, distinct_months: int, is_card: bool) -> BankType:
    n = _norm(name)
    if any(_norm(o) in n for o in rule_strings('owner_names')):
        return 'umbuchung_entnahme'
    if is_card or any(k in n for k in _CARD_COLLECTOR_KEYS):
        return 'karten_sammel'
    if any(k in n for k in _AUTHORITY_KEYS):
        return 'steuer_termin'
    if distinct_months >= _RECUR_MIN_MONTHS:
        return 'wiederkehrend'
    return 'einmalig'


def _confidence(occurrences: int, months: int, stable: bool, cadence: Cadence) -> str:
    if occurrences >= 6 and months >= 6 and stable and cadence == 'monatlich':
        return 'hoch'
    if months >= _RECUR_MIN_MONTHS and occurrences >= 3:
        return 'mittel'
    return 'niedrig'


def _extract_card_merchant(zweck: str) -> Optional[str]:
    """Aus dem Verwendungszweck einer Karten-Sammelbuchung ("ABRECHNUNG KARTE") den echten Haendler
    ziehen. FYRST schreibt ihn vor "//" (z.B. "ANTHROPIC//SAN FRANCISCO/US 09-06-2026T...",
    "GOOGLE .Google One//DUBLIN 2/IE ...", "salt.ch//Renens VD/CH ..."). None, wenn kein "//" vorkommt
    oder der Teil davor keinen Buchstaben enthaelt (reine Transaktions-IDs gruppieren ohnehin nicht)."""
    s = (zweck or '').strip()
    if '//' not in s:
        return None
    m = re.sub(r'\s+', ' ', s.split('//', 1)[0].strip())
    if len(m) < 2 or not re.search(r'[A-Za-z]', m):
        return None
    # UNgekappt zurueck: der Gruppierungs-Key braucht den vollen Haendler (sonst kollidieren zwei lange
    # Haendler mit gleichem 60-Zeichen-Praefix, Codex P2). Die Anzeige kappt der Aufrufer.
    return m


def analyze(data: bytes) -> BankAnalysis:
    """Kontobewegungs-Export (Bytes) -> klassifizierte Zahlungsanalyse. ValueError bei nicht
    erkennbarem Bank-Export oder leeren Daten (Aufrufer mappt auf 422)."""
    text = _decode(data)
    # Trennzeichen-Sniff: DATEV-Export ist ';'-getrennt; ',' als Fallback.
    sample = text[:4096]
    delim = ';' if sample.count(';') >= sample.count(',') else ','
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    rows = [r for r in reader if any((c or '').strip() for c in r)]
    if len(rows) < 2:
        raise ValueError('Kontobewegungs-Export ist leer oder hat keine Datenzeilen.')
    # Header-Zeile suchen (DATEV-Exporte koennen Vorspann-/Meta-Zeilen vor dem Header haben), nicht
    # blind rows[0] annehmen.
    header_idx = next((i for i, r in enumerate(rows[:20]) if is_bank_export(r)), None)
    if header_idx is None:
        raise ValueError('Datei sieht nicht wie ein Kontobewegungs-Export aus.')
    headers = rows[header_idx]
    data_rows = rows[header_idx + 1:]
    if not data_rows:
        raise ValueError('Kontobewegungs-Export hat keine Datenzeilen.')
    hn = [re.sub(r'\s+', '', (c or '').strip().lower()) for c in headers]
    i_automat = _find(hn, 'automat')
    i_sammler = _find(hn, 'sammler', 'samml')
    i_date = _find(hn, 'buchungsdatum', 'buchungstag')
    i_name = _find(hn, 'empfnger', 'empfaenger', 'empf', 'auftraggeber')
    i_iban = _find(hn, 'iban', 'kontonummer')
    i_zweck = _find(hn, 'verwendungszweck', 'zweck')
    i_amount = _find(hn, 'betrag')
    if i_name is None or i_amount is None:
        raise ValueError('Kontobewegungs-Export: Empfaenger- oder Betragsspalte nicht gefunden.')

    warnings: list[str] = []
    if len(data_rows) > _MAX_TX:
        warnings.append(f'Nur die ersten {_MAX_TX} von {len(data_rows)} Bewegungen wurden ausgewertet.')

    def cell(r: list[str], idx: Optional[int]) -> str:
        if idx is None or idx >= len(r):
            return ''
        return (r[idx] or '').strip()

    inc_cnt = out_cnt = 0
    inc_sum = out_sum = 0.0
    all_dates: list[date] = []
    unparsed = 0
    ambiguous = 0
    # Schluessel -> (name, iban, is_card, list[BankTx])
    groups: dict[str, list] = {}

    for r in data_rows[:_MAX_TX]:
        amount_raw = cell(r, i_amount)
        if _is_ambiguous_thousands(amount_raw):
            ambiguous += 1
        amt = _parse_amount(amount_raw)
        if amt is None:
            unparsed += 1
            continue
        # Nullbetrag traegt kein Kosten-/Richtungssignal (waere sonst als Ausgang gezaehlt und koennte
        # als wiederkehrend adoptierbar werden, Codex P2) -> neutral ueberspringen.
        if amt == 0:
            continue
        d = _parse_date(cell(r, i_date))
        if d:
            all_dates.append(d)
        name = cell(r, i_name)
        iban = cell(r, i_iban)
        zweck = cell(r, i_zweck)
        automat = _norm(cell(r, i_automat)) in ('ja', 'j', 'yes', 'true', '1')
        sammler = _norm(cell(r, i_sammler)) in ('ja', 'j', 'yes', 'true', '1')
        is_card_raw = (automat and sammler) or any(k in _norm(name) for k in _CARD_COLLECTOR_KEYS)
        # Karten-Sammelbuchung buendelt viele echte Haendler unter EINEM Pseudo-Empfaenger; den echten
        # Haendler aus dem Zweck ziehen und je Haendler gruppieren (kartenbezahlte Abos werden einzeln
        # sichtbar). Nur wenn kein Haendler extrahierbar ist, bleibt es die unspezifische Sammelbuchung.
        # Zweck zuerst von DATEV-Praefixen (EREF/SVWZ ...) bereinigen, sonst wuerde ein wechselnder
        # Praefix den Haendler in lauter Einzelgruppen splitten (Codex P1).
        card_merchant = _extract_card_merchant(_clean_zweck(zweck)) if is_card_raw else None
        if amt > 0:
            inc_cnt += 1
            inc_sum += amt
            direction = 'in'
        else:
            out_cnt += 1
            out_sum += amt
            direction = 'out'
        if card_merchant:
            # Key = voller normalisierter Haendler (kollisionsfrei); Anzeige auf 60 Zeichen gekappt.
            g_name, g_iban, g_card = card_merchant[:60], '', False
            key = 'CARD:' + _norm(card_merchant) + '|' + direction
        else:
            g_name, g_iban, g_card = name, iban, is_card_raw
            key = (iban.strip() or ('NAME:' + _norm(name))) + '|' + direction
        bucket = groups.setdefault(key, [g_name, g_iban, g_card, direction, []])
        # is_card sticky, falls eine der Buchungen das Sammler-Flag traegt (nur fuer die Fallback-Gruppe)
        bucket[2] = bucket[2] or g_card
        bucket[4].append(BankTx(d=d, amount=amt, zweck=zweck))

    months_set = {(d.year, d.month) for d in all_dates}
    period_from = min(all_dates).isoformat() if all_dates else None
    period_to = max(all_dates).isoformat() if all_dates else None
    if unparsed:
        warnings.append(f'{unparsed} Zeile(n) ohne lesbaren Betrag wurden uebersprungen.')
    if ambiguous:
        warnings.append(
            f'{ambiguous} Betrag/Betraege mit mehrdeutigem Punkt (z.B. "4.500") - als Tausenderpunkt '
            f'gelesen; bei englischem Dezimalpunkt im Export pruefen.'
        )

    built: list[BankGroup] = []
    for name, iban, is_card, direction, txs in groups.values():
        amounts = [abs(t.amount) for t in txs]
        gdates = [t.d for t in txs if t.d]
        distinct_months = len({(d.year, d.month) for d in gdates})
        occurrences = len(txs)
        amt_min, amt_max = (min(amounts), max(amounts)) if amounts else (0.0, 0.0)
        typical = round(statistics.median(amounts), 2) if amounts else 0.0
        total = round(sum(t.amount for t in txs), 2)
        stable: Optional[bool]
        if amt_min <= 0:
            stable = amt_min == amt_max
        else:
            stable = amt_max <= amt_min * _STABLE_RATIO

        if direction == 'in':
            gtype: BankType = 'einzahlung'
            cadence: Cadence = _cadence_from_dates(gdates) if occurrences > 1 else 'einmalig'
            stable_out = None
        else:
            gtype = _classify_type(name, distinct_months, is_card)
            cadence = _cadence_from_dates(gdates) if occurrences > 1 else 'einmalig'
            stable_out = stable

        monthly = _monthly_equiv(typical, cadence) if gtype == 'wiederkehrend' else typical
        # Konfidenz nutzt die Stabilitaet nur fuer Ausgaben (stable_out); fuer Einzahlungen ist
        # 'hoch' nicht definiert (stable wird dort gar nicht ausgewiesen).
        conf = _confidence(occurrences, distinct_months, bool(stable_out), cadence)

        tx_sorted = sorted(txs, key=lambda t: (t.d or date.min), reverse=True)[:_MAX_TX_PER_GROUP]
        built.append(BankGroup(
            name=name or '(ohne Empfaenger)', iban=iban, type=gtype, cadence=cadence,
            stable=stable_out, occurrences=occurrences, months=distinct_months,
            amount_typical=typical, amount_min=round(amt_min, 2), amount_max=round(amt_max, 2),
            amount_monthly=monthly, total=total, confidence=conf,
            first_date=min(gdates).isoformat() if gdates else None,
            last_date=max(gdates).isoformat() if gdates else None,
            sample_zweck=_clean_zweck(txs[0].zweck if txs else ''),
            transactions=[
                {'date': t.d.isoformat() if t.d else None, 'amount': round(t.amount, 2),
                 'zweck': _clean_zweck(t.zweck)}
                for t in tx_sorted
            ],
        ))

    # Sortierung: groesste betragliche Relevanz zuerst (Ausgaben nach |total|), Einzahlungen danach.
    built.sort(key=lambda g: (g.type == 'einzahlung', -abs(g.total)))
    if len(built) > _MAX_GROUPS:
        warnings.append(f'Nur die {_MAX_GROUPS} betragsstaerksten von {len(built)} Empfaenger-Gruppen werden gezeigt.')
        built = built[:_MAX_GROUPS]

    if months_set and len(months_set) < 12:
        warnings.append(
            f'Teilzeitraum: {len(months_set)} Monat(e) abgedeckt ({period_from} bis {period_to}). '
            'Betraege sind Ist-Werte, keine Hochrechnung aufs Volljahr.'
        )
    # Stille-Fehlklassifikation-Guard (P1): erkennt der Export evtl. Soll/Haben getrennt (unsignierter
    # Betrag), landet alles auf einer Richtung. Ehrlich warnen statt eine halbe Analyse vorzutaeuschen.
    if inc_cnt and not out_cnt:
        warnings.append('Alle Bewegungen wurden als Eingang gelesen - evtl. fehlt eine Soll/Haben-Spalte. Betraege im Export pruefen.')
    elif out_cnt and not inc_cnt:
        warnings.append('Alle Bewegungen wurden als Ausgang gelesen - evtl. fehlt eine Soll/Haben-Spalte. Betraege im Export pruefen.')

    return BankAnalysis(
        period_from=period_from, period_to=period_to, months_covered=len(months_set),
        incoming_count=inc_cnt, incoming_sum=round(inc_sum, 2),
        outgoing_count=out_cnt, outgoing_sum=round(out_sum, 2),
        groups=built, warnings=warnings,
    )


def _clean_zweck(z: str) -> str:
    """DATEV-Verwendungszweck entrauschen: die EREF/KREF/MREF/SVWZ-Praefixe entfernen, damit der
    lesbare Verwendungstext (nach SVWZ+) sichtbar wird. Gekappt auf 140 Zeichen."""
    s = (z or '').strip()
    m = re.search(r'SVWZ\+(.*)$', s)
    if m:
        s = m.group(1).strip()
    else:
        s = re.sub(r'^(EREF|KREF|MREF|CRED|DEBT|COAM|ABWA|ABWE)\+\S*\s*', '', s).strip()
    return s[:140]
