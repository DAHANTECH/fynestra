"""G3 Slice 4: KI-Vorschlag Firma/Privat fuer importierte Fixkosten-Zeilen (Claude Haiku).

Fachregel B (Faktentreue, NICHT verhandelbar): Das Ergebnis ist ein VORSCHLAG fuer die Vorschau -
NIE ein Auto-Commit. Bei Unsicherheit, fehlendem Schluessel oder jedem Fehler ist der Default
``priv`` (konservativ: keine erfundene Betriebsausgabe). Der Nutzer prueft/aendert jede Zeile, bevor
etwas in die Listen geschrieben wird.

Kein Anthropic-SDK noetig - direkter httpx-Call wie connection_tests.py (x-api-key + anthropic-version).
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Literal

import aiosqlite
import httpx

from app.repositories.credential_repo import get_credentials

Target = Literal['firm', 'priv']

# Modell + Limits. Haiku 4.5 ist guenstig/schnell und reicht fuer die Firma/Privat-Klassifikation.
_MODEL = 'claude-haiku-4-5-20251001'
_MAX_ITEMS = 200            # Mengen-Limit (Kosten-/Token-Schutz; Route weist mehr ab).
_TIMEOUT_S = 30.0
_API_URL = 'https://api.anthropic.com/v1/messages'


@dataclass
class ClassifySuggestion:
    name: str
    target: Target
    category: str          # Kategorie-Vorschlag (leer, wenn keiner)
    source: Literal['ki', 'default']   # 'default' = ohne KI (kein Schluessel/Fehler) -> priv


def _default(items: list[dict]) -> list[ClassifySuggestion]:
    """Konservativer Fallback ohne KI: alles 'priv', keine Kategorie - der Nutzer entscheidet."""
    return [ClassifySuggestion(name=(it.get('name') or ''), target='priv', category='', source='default') for it in items]


_SYSTEM = (
    'Du klassifizierst einzelne Fixkosten-Posten eines Solo-Unternehmers/einer GmbH als '
    "'firm' (betrieblich/geschaeftlich veranlasst) oder 'priv' (private Lebenshaltung). "
    'Beispiele firm: Buero-Miete, Steuerberater, Server/Hosting, Software-Abos, Firmen-Versicherung. '
    'Beispiele priv: Lebensmittel, private Miete/Wohnung, private KV, Netflix, Fitnessstudio. '
    "Im Zweifel IMMER 'priv' (konservativ - keine betriebliche Veranlassung unterstellen). "
    'Antworte AUSSCHLIESSLICH mit einem JSON-Array, ein Objekt je Eingabe-Index, Form: '
    '[{"i":0,"target":"firm","kategorie":"Software"}]. Keine Erklaerung, kein Text drumherum.'
)


async def _anthropic_text(db: aiosqlite.Connection, *, system: str, user: str, max_tokens: int) -> str | None:
    """Einen Anthropic-Messages-Call absetzen und den reinen Text-Inhalt zurueckgeben. None bei
    fehlendem Schluessel ODER jedem Fehler/unerwarteter Antwortform - der AUFRUFER entscheidet ueber
    den Fallback (Klassifikation: konservativer Default; Extraktion: ehrlicher Fehler). follow_redirects
    + trust_env aus -> kein Auth-Header-Leak an Fremd-Host/Proxy (wie connection_tests.py)."""
    creds = await get_credentials(db, 'anthropic') or {}
    api_key = str(creds.get('api_key') or '').strip()
    if not api_key:
        return None
    payload = {'model': _MODEL, 'max_tokens': max_tokens, 'system': system,
               'messages': [{'role': 'user', 'content': user}]}
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_S, follow_redirects=False, trust_env=False) as client:
            resp = await client.post(
                _API_URL, json=payload,
                headers={'x-api-key': api_key, 'anthropic-version': '2023-06-01', 'content-type': 'application/json'},
            )
        if resp.status_code != 200:
            return None
        data = resp.json()
        # Defensiv: jede unerwartete Antwort-Form (kein dict, content kein list, Block kein dict) -> None.
        if not isinstance(data, dict):
            return None
        content = data.get('content')
        if not isinstance(content, list):
            return None
        return ''.join(blk.get('text', '') for blk in content if isinstance(blk, dict) and blk.get('type') == 'text')
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _extract_json_array(text: str) -> list | None:
    """Defensiv das erste JSON-Array aus einer Modell-Antwort ziehen (auch mit Text drumherum). None,
    wenn nichts Parsebares oder kein Array."""
    try:
        match = re.search(r'\[.*\]', text, re.DOTALL)
        arr = json.loads(match.group(0)) if match else json.loads(text)
    except (json.JSONDecodeError, AttributeError, ValueError):
        return None
    return arr if isinstance(arr, list) else None


def _parse_response(text: str, items: list[dict]) -> list[ClassifySuggestion]:
    """Die Modell-Antwort defensiv parsen und index-aligned auf die Eingabe abbilden. Jede Zeile, die
    nicht eindeutig 'firm' ist, faellt auf 'priv' (konservativ)."""
    out = _default(items)  # Start: alles priv; KI-Treffer ueberschreiben gezielt
    arr = _extract_json_array(text)
    if arr is None:
        return out
    for entry in arr:
        if not isinstance(entry, dict):
            continue
        try:
            idx = int(entry.get('i'))
        except (TypeError, ValueError):
            continue
        if not (0 <= idx < len(out)):
            continue
        target: Target = 'firm' if str(entry.get('target', '')).strip().lower() == 'firm' else 'priv'
        kat = str(entry.get('kategorie') or '').strip()[:60]
        out[idx] = ClassifySuggestion(name=out[idx].name, target=target, category=kat, source='ki')
    return out


async def classify_rows(db: aiosqlite.Connection, items: list[dict]) -> list[ClassifySuggestion]:
    """items: list of {name, category}. Gibt je Eingabe einen Firma/Privat-Vorschlag zurueck.
    Ohne Anthropic-Schluessel oder bei jedem Fehler: konservativer Default (alles 'priv')."""
    items = items[:_MAX_ITEMS]
    if not items:
        return []
    listing = '\n'.join(
        f"{i}: {(it.get('name') or '')[:80]}" + (f" (Kategorie: {it.get('category')})" if it.get('category') else '')
        for i, it in enumerate(items)
    )
    # Kein Schluessel / jeder Fehler -> text None -> konservativer Default (alles 'priv'), der Import
    # bricht NIE an der KI ab.
    text = await _anthropic_text(db, system=_SYSTEM, user=f'Klassifiziere diese Posten:\n{listing}', max_tokens=2048)
    if text is None:
        return _default(items)
    return _parse_response(text, items)


# ---- PDF/Markdown-Extraktion (G3 Slice 5, experimentell) ----
# Aus unstrukturiertem Text (PDF-Textlayer / Markdown) Fixkosten-Zeilen ziehen. Anders als CSV/Excel
# gibt es hier KEINE deterministische Struktur - daher KI-gestuetzt und ehrlich als experimentell
# markiert. OHNE Anthropic-Schluessel ist PDF/MD nicht moeglich (kein stiller Fake) -> ValueError.

_EXTRACT_SYSTEM = (
    'Du extrahierst Fixkosten-Posten aus dem folgenden Text (PDF/Notiz). Gib AUSSCHLIESSLICH ein '
    'JSON-Array zurueck, ein Objekt je Posten, Form: '
    '[{"name":"Miete Buero","betrag":1200.0,"kategorie":"Raum"}]. betrag ist der MONATSBETRAG in Euro '
    'als Zahl (Punkt als Dezimaltrenner, keine Tausenderpunkte, kein Waehrungssymbol). Ist nur ein '
    'Jahresbetrag genannt, teile durch 12. Nimm NUR klar erkennbare Posten mit Betrag auf; rate nichts '
    'dazu. kategorie ist optional (leer lassen, wenn unklar). Keine Erklaerung, kein Text drumherum.'
)


async def extract_cost_rows(db: aiosqlite.Connection, *, text: str, source_format: str) -> 'object':
    """Aus Rohtext (PDF/MD) Fixkosten-Zeilen via Haiku extrahieren. Rueckgabe: ParsedImport (aus
    breakeven_import) mit einer Experimentell-Warnung. OHNE Schluessel -> ValueError (ehrlich:
    PDF/MD braucht KI), bei Modell-/Parse-Fehler -> ValueError statt geratener Daten."""
    from app.services.breakeven_import import ParsedImport, ParsedRow  # lokaler Import (keine Zyklen)

    # Key-Check separat fuer die EHRLICHE No-Key-Meldung (PDF/MD ohne KI nicht moeglich); der Call
    # selbst laeuft ueber den gemeinsamen _anthropic_text-Helfer (None = Fehler -> ehrlicher Abbruch).
    creds = await get_credentials(db, 'anthropic') or {}
    if not str(creds.get('api_key') or '').strip():
        raise ValueError('PDF-/Markdown-Import braucht einen Claude-Schluessel (Einstellungen → Datenanbindung).')

    out_text = await _anthropic_text(db, system=_EXTRACT_SYSTEM, user=text[:40000], max_tokens=4096)
    if out_text is None:
        raise ValueError('KI-Extraktion fehlgeschlagen - bitte CSV/Excel nutzen.')
    arr = _extract_json_array(out_text)
    if arr is None:
        raise ValueError('Aus dem Dokument liessen sich keine Posten erkennen.')

    rows: list[ParsedRow] = []
    for entry in arr[:_MAX_ITEMS]:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get('name') or '').strip()[:80]
        try:
            amount = round(float(entry.get('betrag')), 2)
        except (TypeError, ValueError):
            continue
        # NaN/Infinity (json.loads akzeptiert sie) verwerfen - amount < 0 faengt nan/inf NICHT (Codex P2).
        if not name or not math.isfinite(amount) or amount < 0:
            continue
        rows.append(ParsedRow(name=name, category=str(entry.get('kategorie') or '').strip()[:60],
                              amount=amount, vst=False, once=False))
    if not rows:
        raise ValueError('Aus dem Dokument liessen sich keine Posten erkennen.')
    label = 'PDF' if source_format == 'pdf' else 'Markdown'
    return ParsedImport(rows=rows, warnings=[
        f'Experimentell: Die Posten wurden von der KI aus dem {label} extrahiert - bitte jede Zeile sorgfaeltig pruefen.'
    ])
