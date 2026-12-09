"""Beleg-Metadaten-Extraktion aus PDF-Text (Option C, Slice 3).

Reine Parser - Text rein, Werte raus. KEIN PDF-IO (pdfplumber) und KEIN Naming hier:
  - PDF->Text ist die Sache der IMAP-/Fetch-Schicht (eigener Slice),
  - der Dateiname wird von gmail_beleg_naming.ziel_dateiname() gebaut (EK/AR/EB).

Generische Muster für Rechnungsmetadaten. Zusätzliche Aussteller werden durch
die private Betreiberregeldatei konfiguriert.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Optional

from app.core.operator_rules import rule_pairs

_MONATE_EN = {
    'january': 1, 'february': 2, 'march': 3, 'april': 4,
    'may': 5, 'june': 6, 'july': 7, 'august': 8,
    'september': 9, 'october': 10, 'november': 11, 'december': 12,
}

# Betragskern: gruppierte oder ungruppierte Zahlen mit genau zwei Nachkommastellen.
# Die Grenzen verhindern Teiltreffer innerhalb längerer Beträge oder Ziffernfolgen.
# Nur vollständige Betragsangaben dürfen die Plausibilitätsprüfung erreichen.
_AMT = r'(?<![\d.,])(?:\d{1,3}(?:[.,]\d{3})+[.,]\d{2}|\d{1,6}[.,]\d{2})(?![\d.,])'
# Reihenfolge WICHTIG: spezifische Labels zuerst, generisch zuletzt (kein falscher Teilbetrag).
AMOUNT_PATTERNS = [
    rf'F.{{1,6}}lliger Betrag[:\s\(brutto\)]*\s*({_AMT})',
    rf'Gesamtsumme\s*\(brutto\)[:\s]+({_AMT})',
    rf'Rechnungsbetrag[:\s]+({_AMT})',
    rf'Zu zahlen[:\s]+({_AMT})',
    rf'Amount due[:\s]+\$?\s*({_AMT})',
    rf'Total due[:\s]+\$?\s*({_AMT})',
    rf'Paid[:\s]+\$?\s*({_AMT})',
    rf'\$\s*({_AMT})',
    rf'USD\s*({_AMT})',
    rf'({_AMT})\s*USD',
    rf'({_AMT})\s*CHF',
    rf'CHF\s*({_AMT})',
    rf'Gesamtbetrag[:\s]+({_AMT})',
    rf'Gesamtbeitrag[:\s]+({_AMT})',
    rf'Gesamt[:\s]+({_AMT})',
    rf'Total[:\s]+\$?\s*({_AMT})',
    rf'Amount[:\s]+\$?\s*({_AMT})',
    rf'({_AMT})\s*€',
    rf'€\s*({_AMT})',
    rf'EUR\s*({_AMT})',
    rf'({_AMT})\s*EUR\b',
]

DATUM_PATTERNS = [
    (r'Rechnungsdatum[:\s]+(\d{2})\.(\d{2})\.(20\d{2})', 'dmy'),
    (r'Date of issue\s+([A-Za-z]+)\s+(\d{1,2}),?\s+(20\d{2})', 'en'),
    (r'Paid\s+([A-Za-z]+)\s+(\d{1,2}),?\s+(20\d{2})', 'en'),
    (r'(\d{4})-(\d{2})-(\d{2})', 'ymd'),
    (r'\b(\d{2})\.(\d{2})\.(20\d{2})\b', 'dmy'),
    (r'\b(\d{2})/(\d{2})/(20\d{2})\b', 'dmy'),
]

RECHNUNGSNR_PATTERNS = [
    (r'Invoice number[\s\x00]+([A-Z0-9]+)[\s\x00]+(\d+)', 'anthropic'),
    (r'Invoice number[\s\x00]+([A-Z0-9]+-\d+)', 'stripe'),
    (r'Rechnungsnummer[:\s]+(\d{4}/\d+)', 'de'),
    (r'Re(?:chnungs)?[.\-]?\s*Nr\.?[:\s]+(\d{4}/\d+)', 'de'),
    (r'Invoice\s+No\.?\s*:?\s*([A-Z0-9/-]{4,20})', 'generic'),
]

# Bekannte Aussteller: Schluesselwort im PDF -> Kurzname (Port aus belege_renamer.AUSSTELLER_MAP).
AUSSTELLER_MAP = [
    ('Anthropic', 'Anthropic'), ('Amazon Web Services', 'AWS'), ('AMAZON', 'Amazon'),
    ('Google LLC', 'Google'), ('Google Ireland', 'Google'), ('Meta Platforms', 'Meta'),
    ('Facebook', 'Meta'), ('Adobe Inc', 'Adobe'), ('Adobe Systems', 'Adobe'),
    ('DACHSER', 'DACHSER'),
    ('Deutsche Post', 'DHL'), ('DHL', 'DHL'), ('FedEx', 'FedEx'), ('HubSpot', 'HubSpot'),
    ('Vattenfall', 'Vattenfall'), ('LexOffice', 'LexOffice'), ('Lexware', 'LexOffice'),
    ('DATEV', 'DATEV'), ('ElevenLabs', 'ElevenLabs'), ('Perplexity', 'Perplexity'),
    ('Typeform', 'Typeform'), ('Canva', 'Canva'), ('Vodafone', 'Vodafone'), ('Telefonica', 'O2'),
    ('o2online', 'O2'), ('Revolut', 'Revolut'), ('PayPal', 'PayPal'), ('Stripe', 'Stripe'),
    ('Elementor', 'Elementor'), ('WooCommerce', 'WooCommerce'),
    ('Paddle', 'Paddle'),
]


def _parse_betrag(s: str) -> Optional[float]:
    """'1.165,50' -> 1165.5 (de) ; '1,165.50' -> 1165.5 (en). Komma an drittletzter Stelle = de."""
    try:
        s = s.strip()
        if len(s) >= 3 and s[-3] == ',':
            return float(s.replace('.', '').replace(',', '.'))
        return float(s.replace(',', ''))
    except ValueError:
        return None


def extrahiere_datum(text: str) -> Optional[date]:
    """Rechnungs-/Belegdatum aus PDF-Text. Erste plausible Fundstelle (Pattern-Prioritaet)."""
    for pattern, fmt in DATUM_PATTERNS:
        m = re.search(pattern, text or '', re.IGNORECASE)
        if not m:
            continue
        try:
            if fmt == 'dmy':
                d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            elif fmt == 'en':
                mo = _MONATE_EN.get(m.group(1).lower())
                if not mo:
                    continue
                d, y = int(m.group(2)), int(m.group(3))
            else:  # ymd
                y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if 2015 <= y <= 2030 and 1 <= mo <= 12 and 1 <= d <= 31:
                return date(y, mo, d)
        except ValueError:
            continue
    return None


def extrahiere_betrag(text: str) -> Optional[float]:
    """Brutto-/Endbetrag. Plausibilitaet 0,50..500.000 EUR."""
    if not text:
        return None
    for pattern in AMOUNT_PATTERNS:
        m = re.search(pattern, text, re.IGNORECASE)
        if m:
            betrag = _parse_betrag(m.group(1))
            if betrag and 0.50 <= betrag <= 500_000:
                return betrag
    return None


def extrahiere_rechnungsnr(text: str) -> Optional[str]:
    for pattern, typ in RECHNUNGSNR_PATTERNS:
        m = re.search(pattern, text or '', re.IGNORECASE)
        if not m:
            continue
        if typ == 'anthropic':
            return f'{m.group(1)}-{m.group(2)}'
        return m.group(1).strip().replace('/', '-').replace(' ', '-')[:30]
    return None


def extrahiere_aussteller(text: str, fallback: str = 'unbekannt') -> str:
    """Bekannten Aussteller am Text-Keyword erkennen, sonst Fallback (z.B. Absender-Domain)."""
    low = (text or '').lower()
    for keyword, kurzname in (*rule_pairs('issuer_aliases'), *AUSSTELLER_MAP):
        if keyword.lower() in low:
            return kurzname
    return fallback
