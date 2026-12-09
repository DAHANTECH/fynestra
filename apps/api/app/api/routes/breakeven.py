"""breakeven_firm_cost / breakeven_priv_cost - Persistenz der Break-Even-Kostenlisten
(Phase 2 / Slice 2).

GET liefert alle Zeilen einer Liste in Anzeigereihenfolge (nach position). POST legt eine
Zeile an (ans Ende). PUT /{id} aktualisiert die editierbaren Felder. DELETE /{id} entfernt.
Praezedenz: routes/budget.py (025/026). Die Engine-/Steuerlogik liegt im Frontend
(lib/breakeven, Slice 1) - dieser Router haelt NUR die persistente Datenwahrheit.

Wire-Format: `active` ist in der API ein bool (DB speichert 0/1); der Serializer mappt zurueck,
damit Ein-/Ausgabe symmetrisch sind. Betraege sind Euro/Monat als Float (byte-treu zur
Tool-Eingabe parseFloat).
"""
import math
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field, field_validator
import aiosqlite

from app.core.database import get_v2_db
from app.repositories.breakeven_repo import (
    fetch_firm_costs, create_firm_cost, update_firm_cost, delete_firm_cost, set_firm_active_bulk,
    fetch_priv_costs, create_priv_cost, update_priv_cost, delete_priv_cost, set_priv_active_bulk,
    reorder_priv_costs, reset_and_seed,
    seed_firm_costs, seed_priv_costs, audit_sync_firm_costs, is_audit_synced,
    backfill_firm_month_amounts, backfill_priv_month_amounts,
    get_breakeven_setting, set_breakeven_setting,
)
from app.repositories.breakeven_import_repo import (
    commit_firm_import, commit_priv_import, log_import, fetch_latest_import,
)
from app.services.breakeven_import import parse_cost_csv, parse_cost_xlsx, extract_pdf_text, extract_md_text
from app.services.breakeven_source import (
    list_breakeven_source, read_breakeven_source, BreakevenSourceError, BreakevenSourceTooLarge,
)
from app.services.breakeven_classify import classify_rows, extract_cost_rows
from app.services.breakeven_bankanalyze import analyze as analyze_bank, is_bank_export, BankAnalysis
from app.services.breakeven_import import _decode

# Maximale Upload-Groesse fuer Quellen-Importe (Adversarial-QA: gegen riesige Dateien). 5 MiB
# reicht fuer Fixkostenlisten weit ueber MAX_ROWS hinaus.
_MAX_IMPORT_BYTES = 5 * 1024 * 1024
_TARGET_YEARS = ('24', '25', '26')


async def _parse_upload(v2_db, filename: str, data: bytes):
    """Quelldatei nach Endung an den passenden Parser geben. Rueckgabe: (ParsedImport, source_format).
    .xlsx -> Excel, .pdf/.md -> KI-Extraktion (experimentell, braucht Anthropic-Schluessel), sonst CSV.
    ValueError (-> 422) propagiert der Aufrufer."""
    low = (filename or '').lower()
    if low.endswith('.xlsx'):
        return parse_cost_xlsx(data), 'xlsx'
    if low.endswith('.pdf'):
        return await extract_cost_rows(v2_db, text=extract_pdf_text(data), source_format='pdf'), 'pdf'
    if low.endswith('.md') or low.endswith('.markdown'):
        return await extract_cost_rows(v2_db, text=extract_md_text(data), source_format='md'), 'md'
    return parse_cost_csv(data), 'csv'

router = APIRouter(tags=['breakeven'])

# Erlaubte Kostenart-Werte (ctrl), byte-treu zu defFirm/FIRM_VAL: Pflicht/Leistung/Umsatz/nice.
_CTRL_VALUES = ('pflicht', 'delivery', 'revenue', 'nice')


def _serialize(row: dict) -> dict:
    """DB-Zeile fuers Wire-Format aufbereiten: active + once + vst 0/1 -> bool."""
    out = dict(row)
    if 'active' in out:
        out['active'] = bool(out['active'])
    if 'once' in out:
        out['once'] = bool(out['once'])
    if 'vst' in out:
        out['vst'] = bool(out['vst'])
    return out


def _trim_required(v: str) -> str:
    v = v.strip()
    if not v:
        raise ValueError('darf nicht leer sein')
    return v


# ---- Firmen-Fixkosten ----

class FirmCostBody(BaseModel):
    """Anlegen/Aktualisieren einer Firmen-Fixkostenzeile. Betraege Euro/Monat (>= 0, Float)
    je Jahr; position wird serverseitig vergeben."""
    name: str = Field(min_length=1, max_length=80)
    category: str = Field(default='', max_length=60)
    m24: float = Field(default=0, ge=0)
    m25: float = Field(default=0, ge=0)
    m26: float = Field(default=0, ge=0)
    active: bool = True
    # once = manuell-einmalig (zaehlt nicht als laufende Last). Editierbar. ctrl/mkey sind KEINE
    # Felder dieses Bodys: ctrl wird beim Anlegen per DB-Default 'nice' gesetzt, mkey '' (Custom-
    # Posten); ein PUT laesst beide unangetastet (Rename erhaelt die Referenz-Bindung byte-treu).
    once: bool = False
    # vst = Vorsteuer abzugsfaehig (DE-Rechnung mit 19 % USt). Editierbar (F3). Default False
    # (Custom-/Auslands-Posten, byte-treu addFirm: vst:false). Treibt firmVstMon in der USt.
    vst: bool = False

    @field_validator('name')
    @classmethod
    def _name_nonblank(cls, v: str) -> str:
        return _trim_required(v)

    def to_values(self) -> dict:
        return {
            'name': self.name, 'category': self.category.strip(),
            'm24': self.m24, 'm25': self.m25, 'm26': self.m26,
            'active': 1 if self.active else 0, 'once': 1 if self.once else 0,
            'vst': 1 if self.vst else 0,
        }

    def to_patch(self) -> dict:
        """Partielles Update fuer den PUT: AUSSCHLIESSLICH die editierbaren Datenfelder
        (name/category/m-Werte), nur sofern vom Client gesendet (model_dump exclude_unset).
        Die Flags active/once/vst werden hier BEWUSST NIE geschrieben - selbst wenn ein Client
        sie (z.B. ein gecachtes Voll-Objekt) im PUT mitschickt. Sie sind ausschliesslich ueber
        ihre fokussierten Endpoints aenderbar (PATCH /firm-costs/active bulk, /{id}/once, /{id}/vst).
        So erzwingt die API SELBST (nicht nur die eine Client-Implementierung), dass ein
        Zeilen-Edit keinen gleichzeitigen Flag-Toggle ueberschreibt (Lost-Update). name bleibt
        Pflicht (Identitaet)."""
        raw = self.model_dump(exclude_unset=True)
        patch: dict = {}
        for k in ('name', 'category', 'm24', 'm25', 'm26'):
            if k in raw:
                patch[k] = raw[k]
        if 'category' in patch:
            patch['category'] = patch['category'].strip()
        return patch


@router.get('/breakeven/firm-costs')
async def list_firm_costs(v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    # audit_synced: ob der Kostenabgleich in dieser DB bereits vermerkt ist - das Frontend
    # ueberspringt den Audit-Sync dann (Marker = EINE Wahrheit, kein Resurrect geloeschter Zeilen).
    return {'items': [_serialize(r) for r in await fetch_firm_costs(v2_db)], 'audit_synced': await is_audit_synced(v2_db)}


@router.post('/breakeven/firm-costs')
async def create_firm(body: FirmCostBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    return {'item': _serialize(await create_firm_cost(v2_db, body.to_values()))}


@router.put('/breakeven/firm-costs/{row_id}')
async def update_firm(row_id: str, body: FirmCostBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    # Partiell (to_patch): der Voll-Zeilen-Editor schreibt nur name/category/m-Werte, nie die
    # Flags active/once -> kein Lost-Update gegen die fokussierten Flag-Endpoints.
    item = await update_firm_cost(v2_db, row_id, body.to_patch())
    if item is None:
        raise HTTPException(status_code=404, detail='Firmen-Kostenzeile nicht gefunden')
    return {'item': _serialize(item)}


@router.delete('/breakeven/firm-costs/{row_id}')
async def delete_firm(row_id: str, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    if not await delete_firm_cost(v2_db, row_id):
        raise HTTPException(status_code=404, detail='Firmen-Kostenzeile nicht gefunden')
    return {'deleted': True}


# ---- Fixkosten-Quellen-Import (G3 Slice 1: CSV-Upload Firma) ----
# Flow: /import/preview parst die Datei (stateless) + erkennt Duplikate gegen die bestehende Liste;
# der Nutzer prueft/editiert in der Vorschau; /import/commit schreibt die BESTAETIGTEN Zeilen. Die
# DB breakeven_firm_cost bleibt einzige Verarbeitungswahrheit. /import/last liefert "zuletzt aktualisiert".

class ImportRow(BaseModel):
    """Eine bestaetigte Import-Zeile (Commit). Betrag Euro/Monat (>= 0, Float)."""
    name: str = Field(min_length=1, max_length=80)
    category: str = Field(default='', max_length=60)
    amount: float = Field(default=0, ge=0)
    vst: bool = False
    once: bool = False

    @field_validator('name')
    @classmethod
    def _name_nonblank(cls, v: str) -> str:
        return _trim_required(v)


class FirmImportCommitBody(BaseModel):
    target_year: Literal['24', '25', '26']
    source_format: Literal['csv', 'xlsx', 'pdf', 'md'] = 'csv'
    source_kind: Literal['upload', 'drive', 'local'] = 'upload'
    filename: str = Field(default='', max_length=255)
    rows: list[ImportRow] = Field(min_length=1, max_length=1000)


def _dup_key(name: str, category: str) -> tuple[str, str]:
    return ((name or '').strip().lower(), (category or '').strip().lower())


async def _firm_preview_dict(v2_db, parsed, fmt: str, filename: str, source_kind: str = 'upload') -> dict:
    """Firma-Vorschau aus einem geparsten Import bauen (Duplikat-Erkennung name+category). Geteilt von
    Upload-Preview UND Source-Draft (Datei aus Drive/lokalem Ordner) - eine Wahrheit, keine Doppellogik."""
    existing = {_dup_key(e.get('name', ''), e.get('category', '')) for e in await fetch_firm_costs(v2_db)}
    rows = []
    dup = 0
    for r in parsed.rows:
        is_dup = _dup_key(r.name, r.category) in existing
        if is_dup:
            dup += 1
        rows.append({
            'name': r.name, 'category': r.category, 'amount': r.amount,
            'vst': r.vst, 'once': r.once, 'row_status': 'duplicate' if is_dup else 'new',
        })
    return {
        'rows': rows, 'warnings': parsed.warnings,
        'counts': {'total': len(rows), 'new': len(rows) - dup, 'duplicate': dup},
        'filename': (filename or '')[:255], 'source_format': fmt, 'source_kind': source_kind,
    }


async def _priv_preview_dict(v2_db, parsed, fmt: str, filename: str, source_kind: str = 'upload') -> dict:
    """Privat-Vorschau (Duplikat-Erkennung per Name). Geteilt von Upload-Preview UND Source-Draft."""
    existing = {(e.get('name', '') or '').strip().lower() for e in await fetch_priv_costs(v2_db)}
    rows = []
    dup = 0
    for r in parsed.rows:
        is_dup = r.name.strip().lower() in existing
        if is_dup:
            dup += 1
        rows.append({'name': r.name, 'amount': r.amount, 'row_status': 'duplicate' if is_dup else 'new'})
    return {
        'rows': rows, 'warnings': parsed.warnings,
        'counts': {'total': len(rows), 'new': len(rows) - dup, 'duplicate': dup},
        'filename': (filename or '')[:255], 'source_format': fmt, 'source_kind': source_kind,
    }


@router.post('/breakeven/firm-costs/import/preview')
async def preview_firm_import(
    file: UploadFile = File(...),
    target_year: str = Form(...),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    """CSV parsen + gegen die bestehende Firmenliste auf Duplikate (name+category) pruefen. Stateless -
    schreibt NICHTS. Antwort: Vorschau-Zeilen mit row_status new|duplicate + Zaehler + Warnungen."""
    if target_year not in _TARGET_YEARS:
        raise HTTPException(status_code=422, detail='Ungueltiges Ziel-Jahr (erwartet 24/25/26).')
    data = await file.read()
    if not data:
        raise HTTPException(status_code=422, detail='Leere Datei.')
    if len(data) > _MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail='Datei zu gross (max. 5 MB).')
    try:
        parsed, fmt = await _parse_upload(v2_db, file.filename or '', data)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return await _firm_preview_dict(v2_db, parsed, fmt, file.filename or '', 'upload')


@router.post('/breakeven/firm-costs/import/commit')
async def commit_firm_import_route(body: FirmImportCommitBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    """Bestaetigte Zeilen schreiben (Update bei Match name+category im Ziel-Jahr, sonst Insert) +
    Import-Log fuer "zuletzt aktualisiert". Eine Transaktion (Commit der DB-Session am Request-Ende)."""
    result = await commit_firm_import(
        v2_db, target_year=body.target_year,
        rows=[r.model_dump() for r in body.rows],
    )
    log = await log_import(
        v2_db, list_kind='firm', source_format=body.source_format, source_kind=body.source_kind,
        filename=body.filename, target_year=body.target_year,
        inserted=result['inserted'], updated=result['updated'],
    )
    # get_v2_db committet die Session am Request-Ende (P2.5) - Repos committen nicht selbst.
    return {**result, 'last_import': log}


@router.get('/breakeven/firm-costs/import/last')
async def last_firm_import(v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    return {'last_import': await fetch_latest_import(v2_db, 'firm')}


# ---- Privat-Quellen-Import (G3 Slice 2: CSV-Upload Privat) ----
# Wie der Firma-Import, aber Privat hat KEINE Jahres-Spalten/Kategorie: der Monatsbetrag geht direkt
# in amt, Dedup per Name. Der CSV-Parser ist derselbe (parse_cost_csv); category/vst/once werden hier
# ignoriert. Im Import-Log ist target_year nur Audit-Kontext (aktives Planjahr), NICHT auf amt angewandt.

class PrivImportRow(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    amount: float = Field(default=0, ge=0)

    @field_validator('name')
    @classmethod
    def _name_nonblank(cls, v: str) -> str:
        return _trim_required(v)


class PrivImportCommitBody(BaseModel):
    # audit_year: nur Protokoll-Kontext (welches Planjahr war aktiv) - Privatbetraege sind jahreslos.
    audit_year: Literal['24', '25', '26'] = '26'
    source_format: Literal['csv', 'xlsx', 'pdf', 'md'] = 'csv'
    source_kind: Literal['upload', 'drive', 'local'] = 'upload'
    filename: str = Field(default='', max_length=255)
    rows: list[PrivImportRow] = Field(min_length=1, max_length=1000)


@router.post('/breakeven/priv-costs/import/preview')
async def preview_priv_import(
    file: UploadFile = File(...),
    v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    """CSV parsen + gegen die bestehende Privatliste auf Duplikate (Name) pruefen. Stateless. Privat
    kennt kein Ziel-Jahr (Monatsbetrag jahreslos), daher kein target_year-Parameter."""
    data = await file.read()
    if not data:
        raise HTTPException(status_code=422, detail='Leere Datei.')
    if len(data) > _MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail='Datei zu gross (max. 5 MB).')
    try:
        parsed, fmt = await _parse_upload(v2_db, file.filename or '', data)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return await _priv_preview_dict(v2_db, parsed, fmt, file.filename or '', 'upload')


@router.post('/breakeven/priv-costs/import/commit')
async def commit_priv_import_route(body: PrivImportCommitBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    """Bestaetigte Privat-Zeilen schreiben (Update bei Namens-Match, sonst Insert) + Import-Log."""
    result = await commit_priv_import(v2_db, rows=[r.model_dump() for r in body.rows])
    log = await log_import(
        v2_db, list_kind='priv', source_format=body.source_format, source_kind=body.source_kind,
        filename=body.filename, target_year=body.audit_year,
        inserted=result['inserted'], updated=result['updated'],
    )
    return {**result, 'last_import': log}


@router.get('/breakeven/priv-costs/import/last')
async def last_priv_import(v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    return {'last_import': await fetch_latest_import(v2_db, 'priv')}


# ---- Quellen-Import aus Drive-/lokalem Ordner (G3 Slice 3, reuse C2-Muster) ----
# Verbindung/Ordner liegen in den Einstellungen (Credential-Service 'breakeven_costs'); der Trigger
# sitzt kontextuell auf der Fixkosten-Seite. /import/source listet die Dateien (CSV/Excel) der aktiven
# Quelle; /import/source/draft liest eine gewaehlte Datei + erzeugt dieselbe Vorschau wie ein Upload
# (source_kind=drive|local). Read-only - die DB bleibt Verarbeitungswahrheit.

class SourceDraftBody(BaseModel):
    ref: str = Field(min_length=1, max_length=512)


@router.get('/breakeven/import/source')
async def breakeven_import_source(v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    """Dateien der konfigurierten Fixkosten-Quelle (Drive ODER lokaler Ordner) auflisten. source_type
    None = keine Quelle konfiguriert (ehrlicher Hinweis statt Fehler)."""
    try:
        listing = await list_breakeven_source(v2_db)
    except BreakevenSourceError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {
        'source_type': listing.source_type, 'message': listing.message,
        'files': [
            {'ref': f.ref, 'name': f.name, 'modified_time': f.modified_time, 'size': f.size}
            for f in listing.files
        ],
    }


async def _read_source_or_422(v2_db, ref: str):
    try:
        # max_bytes wird VOR dem Lesen/Download geprueft (Ressourcenschutz, Codex P2).
        data, name, src_type = await read_breakeven_source(v2_db, ref=ref, max_bytes=_MAX_IMPORT_BYTES)
    except BreakevenSourceTooLarge:
        raise HTTPException(status_code=413, detail='Datei zu gross (max. 5 MB).')
    except BreakevenSourceError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if not data:
        raise HTTPException(status_code=422, detail='Quelle-Datei ist leer.')
    # Belt-and-suspenders: Drive-Dateien ohne Groessen-Metadaten werden hier nach dem Download gekappt.
    if len(data) > _MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail='Datei zu gross (max. 5 MB).')
    try:
        parsed, fmt = await _parse_upload(v2_db, name, data)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return parsed, fmt, name, src_type


@router.post('/breakeven/firm-costs/import/source/draft')
async def firm_source_draft(body: SourceDraftBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    parsed, fmt, name, src_type = await _read_source_or_422(v2_db, body.ref)
    return await _firm_preview_dict(v2_db, parsed, fmt, name, src_type)


@router.post('/breakeven/priv-costs/import/source/draft')
async def priv_source_draft(body: SourceDraftBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    parsed, fmt, name, src_type = await _read_source_or_422(v2_db, body.ref)
    return await _priv_preview_dict(v2_db, parsed, fmt, name, src_type)


# ---- G4 Slice 1: Bank-Bewegungs-Analyse (Kontobewegungs-Export -> Zahlungsanalyse) ----
# Erkennt einen DATEV-Kontobewegungs-Export und liefert eine deterministisch klassifizierte
# Zahlungsanalyse (volle Kostenkontrolle). KEIN Auto-Import: nur Typ 'wiederkehrend' ist spaeter
# als Fixkosten uebernehmbar (Slice 2). Ist es KEIN Bank-Export -> {kind:'grid'} (Frontend nutzt
# dann die bestehende Bezeichnung/Betrag-Vorschau).

def _bank_group_dict(g) -> dict:
    return {
        'name': g.name, 'iban': g.iban, 'type': g.type, 'cadence': g.cadence, 'stable': g.stable,
        'occurrences': g.occurrences, 'months': g.months, 'amount_typical': g.amount_typical,
        'amount_min': g.amount_min, 'amount_max': g.amount_max, 'amount_monthly': g.amount_monthly,
        'total': g.total, 'confidence': g.confidence, 'sample_zweck': g.sample_zweck,
        'first_date': g.first_date, 'last_date': g.last_date,
        'transactions': g.transactions,
    }


def _bank_analysis_dict(a: BankAnalysis) -> dict:
    return {
        'kind': 'bank',
        'period_from': a.period_from, 'period_to': a.period_to, 'months_covered': a.months_covered,
        'incoming_count': a.incoming_count, 'incoming_sum': a.incoming_sum,
        'outgoing_count': a.outgoing_count, 'outgoing_sum': a.outgoing_sum,
        'groups': [_bank_group_dict(g) for g in a.groups], 'warnings': a.warnings,
    }


def _looks_like_bank(filename: str, data: bytes) -> bool:
    """Billiger Header-Peek: nur Text-/CSV-Dateien koennen ein Bank-Export sein (xlsx/pdf/md nicht)."""
    low = (filename or '').lower()
    if low.endswith(('.xlsx', '.pdf', '.md', '.markdown')):
        return False
    try:
        text = _decode(data[:8192])
    except Exception:
        return False
    # Die ersten nicht-leeren Zeilen pruefen (DATEV-Exporte koennen Vorspann-/Meta-Zeilen vor dem
    # Header haben) - nicht nur die erste.
    for ln in [x for x in text.splitlines() if x.strip()][:20]:
        delim = ';' if ln.count(';') >= ln.count(',') else ','
        if is_bank_export(ln.split(delim)):
            return True
    return False


def _bank_dispatch(filename: str, data: bytes) -> dict:
    if not _looks_like_bank(filename, data):
        return {'kind': 'grid'}
    try:
        return _bank_analysis_dict(analyze_bank(data))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post('/breakeven/import/bank/analyze/source')
async def bank_analyze_source(body: SourceDraftBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    try:
        data, name, _src = await read_breakeven_source(v2_db, ref=body.ref, max_bytes=_MAX_IMPORT_BYTES)
    except BreakevenSourceTooLarge:
        raise HTTPException(status_code=413, detail='Datei zu gross (max. 5 MB).')
    except BreakevenSourceError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if not data:
        raise HTTPException(status_code=422, detail='Quelle-Datei ist leer.')
    if len(data) > _MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail='Datei zu gross (max. 5 MB).')
    return _bank_dispatch(name, data)


@router.post('/breakeven/import/bank/analyze')
async def bank_analyze_upload(
    file: UploadFile = File(...), v2_db: aiosqlite.Connection = Depends(get_v2_db),
) -> dict:
    # BOUNDED read (Codex P2): max_bytes+1 lesen, damit ein riesiger Upload nicht erst komplett im
    # Speicher materialisiert wird, bevor 413 greift.
    data = await file.read(_MAX_IMPORT_BYTES + 1)
    if not data:
        raise HTTPException(status_code=422, detail='Leere Datei.')
    if len(data) > _MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail='Datei zu gross (max. 5 MB).')
    return _bank_dispatch(file.filename or '', data)


# ---- KI-Vorschlag Firma/Privat (G3 Slice 4, Fachregel B) ----
# Klassifiziert je importierte Zeile Firma (betrieblich) / Privat als VORSCHLAG fuer die Vorschau.
# NIE Auto-Commit: der Nutzer prueft/aendert jede Zeile. Default 'priv' (konservativ) ohne Schluessel
# oder bei Fehler. Mengen-Limit gegen Token-/Kosten-Explosion.

class ClassifyItem(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category: str = Field(default='', max_length=60)


class ClassifyBody(BaseModel):
    rows: list[ClassifyItem] = Field(min_length=1, max_length=200)


@router.post('/breakeven/import/classify')
async def classify_import_rows(body: ClassifyBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    """KI-Firma/Privat-Vorschlag je Zeile. Antwort index-aligned zur Eingabe. source='ki' (Modell
    geantwortet) oder 'default' (kein Schluessel/Fehler -> konservativ priv)."""
    suggestions = await classify_rows(v2_db, [r.model_dump() for r in body.rows])
    used_ki = any(s.source == 'ki' for s in suggestions)
    return {
        'suggestions': [
            {'name': s.name, 'target': s.target, 'category': s.category, 'source': s.source}
            for s in suggestions
        ],
        # ehrlich: lief die KI ueberhaupt (Schluessel vorhanden + Antwort) oder nur der Default?
        'used_ki': used_ki,
    }


class OnceBody(BaseModel):
    """Fokussiertes Update NUR des once-Flags (manuell-einmalig). Beruehrt KEINE m-Werte ->
    kein Lost-Update gegen einen gleichzeitigen Zeilen-Edit (Codex D5-P2)."""
    once: bool


class VstBody(BaseModel):
    """Fokussiertes Update NUR des vst-Flags (Vorsteuer abzugsfaehig). Beruehrt KEINE m-Werte/
    Flags -> kein Lost-Update gegen einen gleichzeitigen Zeilen-Edit (F3, gleiche Disziplin wie once)."""
    vst: bool


class FreqBody(BaseModel):
    """Fokussiertes Update NUR des Rhythmus-Overrides (B4). '' = auto (Ableitung via freqOf/once),
    'mon'/'jahr'/'once' = harter Override. Beruehrt KEINE m-Werte/anderen Flags (gleiche fokussierte
    Disziplin wie once/vst -> kein Lost-Update gegen einen gleichzeitigen Zeilen-Edit). Literal-Typ
    erzwingt die Werte-Whitelist serverseitig (422 bei ungueltig, konsistent zum DB-CHECK)."""
    freq_override: Literal['', 'mon', 'jahr', 'once']


class CtrlBody(BaseModel):
    """Fokussiertes Update NUR der Kostenart (ctrl, G2) - byte-treu zu defFirm/FIRM_VAL: pflicht|
    delivery|revenue|nice. Treibt die Kosten-Audit-Gruppierung (firmCtrlGroups) + Hebel-/
    Entscheidungslogik. Beruehrt KEINE m-Werte/anderen Flags (gleiche fokussierte Disziplin wie
    once/vst/freq -> kein Lost-Update gegen einen gleichzeitigen Zeilen-Edit). Der Literal-Typ
    erzwingt dieselbe Werte-Whitelist wie _CTRL_VALUES serverseitig (422 bei ungueltig, konsistent
    zum DB-CHECK aus Migration 032)."""
    ctrl: Literal['pflicht', 'delivery', 'revenue', 'nice']


class BulkActiveBody(BaseModel):
    """Master-"Alle aktiv"-Toggle (byte-treu tAllFirm/tAllPriv): setzt active fuer die uebergebenen
    ids in einer Transaktion. Generisch fuer Firma UND Privat (gleiche Wire-Form)."""
    ids: list[str] = Field(min_length=1, max_length=500)
    active: bool


@router.patch('/breakeven/firm-costs/active')
async def patch_firm_active_bulk(body: BulkActiveBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    n = await set_firm_active_bulk(v2_db, body.ids, body.active)
    return {'updated': n}


@router.patch('/breakeven/firm-costs/{row_id}/once')
async def patch_firm_once(row_id: str, body: OnceBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    # update_firm_cost setzt nur die im Patch enthaltenen Whitelist-Spalten - hier ausschliesslich once.
    item = await update_firm_cost(v2_db, row_id, {'once': 1 if body.once else 0})
    if item is None:
        raise HTTPException(status_code=404, detail='Firmen-Kostenzeile nicht gefunden')
    return {'item': _serialize(item)}


@router.patch('/breakeven/firm-costs/{row_id}/vst')
async def patch_firm_vst(row_id: str, body: VstBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    # update_firm_cost setzt nur die im Patch enthaltenen Whitelist-Spalten - hier ausschliesslich vst.
    item = await update_firm_cost(v2_db, row_id, {'vst': 1 if body.vst else 0})
    if item is None:
        raise HTTPException(status_code=404, detail='Firmen-Kostenzeile nicht gefunden')
    return {'item': _serialize(item)}


@router.patch('/breakeven/firm-costs/{row_id}/freq')
async def patch_firm_freq(row_id: str, body: FreqBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    # freq_override ist die EINE Wahrheit fuer den Rhythmus (B4). Dieser PATCH setzt freq_override
    # UND loescht dabei das Legacy-once-Flag (once=0): so wird eine evtl. aus der alten once-Aera
    # stammende Zeile (once=1, freq_override='') beim ersten Rhythmus-Klick autoritativ auf
    # freq_override umgestellt und laesst sich danach sauber ent-markieren (sonst fiele '' auf
    # once=1 zurueck -> nicht abwaehlbar, Codex-P2). Beide Spalten betreffen DENSELBEN Zustand
    # (einmalig), es gibt keinen anderen once-Schreiber mehr -> kein Lost-Update; m-Werte/Name
    # bleiben unberuehrt (fokussierte Disziplin wie /vst).
    item = await update_firm_cost(v2_db, row_id, {'freq_override': body.freq_override, 'once': 0})
    if item is None:
        raise HTTPException(status_code=404, detail='Firmen-Kostenzeile nicht gefunden')
    return {'item': _serialize(item)}


@router.patch('/breakeven/firm-costs/{row_id}/ctrl')
async def patch_firm_ctrl(row_id: str, body: CtrlBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    # update_firm_cost setzt nur die im Patch enthaltenen Whitelist-Spalten - hier ausschliesslich
    # ctrl. ctrl ist ein eigener Zustand (Kostenart), unabhaengig von once/freq_override -> KEIN
    # Clearing anderer Spalten noetig (anders als /freq, das die Legacy-once-Spalte mit raeumt).
    # m-Werte/Name/Flags bleiben unberuehrt (fokussierte Disziplin wie /vst).
    item = await update_firm_cost(v2_db, row_id, {'ctrl': body.ctrl})
    if item is None:
        raise HTTPException(status_code=404, detail='Firmen-Kostenzeile nicht gefunden')
    return {'item': _serialize(item)}


# ---- Erstbefuellung (Seed aus dem Frontend-Daten-Modul) ----
# Die Original-Posten liegen im Frontend-Asset (breakevenData.ts), NICHT in einer Migration
# (CLAUDE.md: keine Produktivdaten in Migrationen). Das Frontend schickt sie genau einmal beim
# ersten leeren Laden. Der Endpunkt fuellt nur, wenn die Tabelle LEER ist (server-seitiger Guard
# -> idempotent, kein Doppel-Seed bei erneutem Aufruf), und legt alle Zeilen atomar an.

class FirmSeedRow(BaseModel):
    """Ein Seed-Posten der Firmen-Fixkosten inkl. Meta (once/ctrl/mkey, byte-treu zu defFirm)."""
    name: str = Field(min_length=1, max_length=80)
    category: str = Field(default='', max_length=60)
    m24: float = Field(default=0, ge=0)
    m25: float = Field(default=0, ge=0)
    m26: float = Field(default=0, ge=0)
    active: bool = True
    once: bool = False
    ctrl: str = 'nice'
    mkey: str = Field(default='', max_length=80)
    vst: bool = False

    @field_validator('name')
    @classmethod
    def _name_nonblank(cls, v: str) -> str:
        return _trim_required(v)

    @field_validator('ctrl')
    @classmethod
    def _ctrl_allowed(cls, v: str) -> str:
        if v not in _CTRL_VALUES:
            raise ValueError(f'ctrl muss eines von {_CTRL_VALUES} sein')
        return v

    def to_values(self) -> dict:
        return {
            'name': self.name, 'category': self.category.strip(),
            'm24': self.m24, 'm25': self.m25, 'm26': self.m26,
            'active': 1 if self.active else 0, 'once': 1 if self.once else 0,
            'ctrl': self.ctrl, 'mkey': self.mkey.strip(),
            'vst': 1 if self.vst else 0,
        }


class FirmSeedBody(BaseModel):
    items: list[FirmSeedRow] = Field(min_length=1, max_length=500)


@router.post('/breakeven/firm-costs/seed')
async def seed_firm(body: FirmSeedBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    seeded, count = await seed_firm_costs(v2_db, [r.to_values() for r in body.items])
    return {'seeded': seeded, 'count': count}


class AuditUpdateRow(BaseModel):
    """Ein non-destruktiver m26/active-Update fuer einen Bestands-Vendor (Match per mkey). old_* ist
    die Vergleichsbasis: der Server aktualisiert NUR, wenn der gespeicherte Wert noch dem alten
    Seed-Wert entspricht - so wird ein manuell geaenderter Wert nie ueberschrieben."""
    mkey: str = Field(min_length=1, max_length=80)
    old_m26: float = Field(ge=0)
    new_m26: float = Field(ge=0)
    old_active: Optional[bool] = None
    new_active: Optional[bool] = None


class AuditSyncBody(BaseModel):
    """Aktualisierte Lieferantenwerte übernehmen, ohne manuelle Änderungen zu überschreiben.
    updates enthält m26/active-Korrekturen; inserts enthält neue Posten inklusive mkey/ctrl.
    Der Seed greift nur bei leerer Tabelle."""
    updates: list[AuditUpdateRow] = Field(default_factory=list, max_length=200)
    inserts: list[FirmSeedRow] = Field(default_factory=list, max_length=50)


@router.post('/breakeven/firm-costs/audit-sync')
async def audit_sync_firm(body: AuditSyncBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    # Atomar + idempotent (Repo: UPDATE nur unveraenderte Zeilen per WHERE-Guard, INSERT nur fehlende
    # per WHERE NOT EXISTS). Eine Transaktion über get_v2_db schützt manuelle
    # Änderungen und verhindert Duplikate.
    return await audit_sync_firm_costs(
        v2_db,
        [u.model_dump() for u in body.updates],
        [r.to_values() for r in body.inserts],
    )


# ---- Echte Monatsreihen je Firmen-Posten (Backfill, Migration 090) ----
# Fuellt month_amounts (JSON {"24":[...],"25":[...],"26":[...]}) je Posten und Jahr. Match per
# lower(trim(name)) + lower(trim(category)) im Repo. Setzt nur das eine Jahr (merge - andere Jahre
# bleiben). Validiert: jede Zahl finite und >= 0 (sonst 422), 1..12 Monatswerte je Reihe.

class MonthBackfillRow(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category: str = Field(default='', max_length=60)
    year: Literal['24', '25', '26']
    amounts: list[float] = Field(min_length=1, max_length=12)

    @field_validator('amounts')
    @classmethod
    def _amounts_finite_nonneg(cls, v: list[float]) -> list[float]:
        for x in v:
            if not math.isfinite(x) or x < 0:
                raise ValueError('amounts: jede Zahl muss endlich und >= 0 sein')
        return v


class MonthBackfillBody(BaseModel):
    rows: list[MonthBackfillRow] = Field(min_length=1, max_length=500)


@router.post('/breakeven/firm-costs/months/backfill')
async def backfill_firm_months(body: MonthBackfillBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    # Eine Transaktion ueber get_v2_db; das Repo merged je Posten/Jahr in die bestehende
    # month_amounts-JSON (andere Jahre bleiben erhalten). Rueckgabe: Anzahl aktualisierter Zeilen.
    n = await backfill_firm_month_amounts(v2_db, [r.model_dump() for r in body.rows])
    return {'updated': n}


# Privat-Pendant zu /firm-costs/months/backfill. Match per lower(trim(name)) - die Privatliste hat
# KEINE Kategorie. Gleiche Validierung (finite, >= 0; 1..12 Monatswerte je Reihe).

class PrivMonthBackfillRow(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    year: Literal['24', '25', '26']
    amounts: list[float] = Field(min_length=1, max_length=12)

    @field_validator('amounts')
    @classmethod
    def _amounts_finite_nonneg(cls, v: list[float]) -> list[float]:
        for x in v:
            if not math.isfinite(x) or x < 0:
                raise ValueError('amounts: jede Zahl muss endlich und >= 0 sein')
        return v


class PrivMonthBackfillBody(BaseModel):
    rows: list[PrivMonthBackfillRow] = Field(min_length=1, max_length=500)


@router.post('/breakeven/priv-costs/months/backfill')
async def backfill_priv_months(body: PrivMonthBackfillBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    # Eine Transaktion ueber get_v2_db; das Repo merged je Posten/Jahr in die bestehende
    # month_amounts-JSON (andere Jahre bleiben erhalten). Rueckgabe: Anzahl aktualisierter Zeilen.
    n = await backfill_priv_month_amounts(v2_db, [r.model_dump() for r in body.rows])
    return {'updated': n}


# ---- Private Ausgaben ----

class PrivCostBody(BaseModel):
    """Anlegen/Aktualisieren einer privaten Ausgabenzeile. amt Euro/Monat (>= 0, Float)."""
    name: str = Field(min_length=1, max_length=80)
    amt: float = Field(default=0, ge=0)
    active: bool = True

    @field_validator('name')
    @classmethod
    def _name_nonblank(cls, v: str) -> str:
        return _trim_required(v)

    def to_values(self) -> dict:
        return {'name': self.name, 'amt': self.amt, 'active': 1 if self.active else 0}

    def to_patch(self) -> dict:
        """Partielles Update fuer den PUT: NUR name/amt (sofern gesendet, exclude_unset). active
        wird hier NIE geschrieben - nur ueber den fokussierten Bulk-Endpoint /priv-costs/active,
        damit kein Zeilen-Edit einen Master-Toggle ueberschreibt (Lost-Update, wie Firma)."""
        raw = self.model_dump(exclude_unset=True)
        patch: dict = {}
        if 'name' in raw:
            patch['name'] = raw['name']
        if 'amt' in raw:
            patch['amt'] = raw['amt']
        return patch


@router.get('/breakeven/priv-costs')
async def list_priv_costs(v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    return {'items': [_serialize(r) for r in await fetch_priv_costs(v2_db)]}


@router.post('/breakeven/priv-costs')
async def create_priv(body: PrivCostBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    return {'item': _serialize(await create_priv_cost(v2_db, body.to_values()))}


@router.put('/breakeven/priv-costs/{row_id}')
async def update_priv(row_id: str, body: PrivCostBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    # Partiell (to_patch): der Voll-Zeilen-Editor schreibt nur name/amt, nie active -> kein
    # Lost-Update gegen den fokussierten Master-Toggle /priv-costs/active.
    item = await update_priv_cost(v2_db, row_id, body.to_patch())
    if item is None:
        raise HTTPException(status_code=404, detail='Private Kostenzeile nicht gefunden')
    return {'item': _serialize(item)}


@router.delete('/breakeven/priv-costs/{row_id}')
async def delete_priv(row_id: str, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    if not await delete_priv_cost(v2_db, row_id):
        raise HTTPException(status_code=404, detail='Private Kostenzeile nicht gefunden')
    return {'deleted': True}


@router.patch('/breakeven/priv-costs/active')
async def patch_priv_active_bulk(body: BulkActiveBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    # Master-"Alle aktiv"-Toggle der Privatliste (byte-treu tAllPriv), eine Transaktion.
    n = await set_priv_active_bulk(v2_db, body.ids, body.active)
    return {'updated': n}


class ReorderBody(BaseModel):
    """Drag&Drop-Umsortierung der Privatliste (byte-treu dPrivDrop): die neue Reihenfolge ALLER
    Privat-ids; das Backend vergibt position = Listenindex neu."""
    ids: list[str] = Field(min_length=1, max_length=500)


@router.patch('/breakeven/priv-costs/reorder')
async def patch_priv_reorder(body: ReorderBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    # Vollstaendigkeits-Guard: die Liste MUSS exakt alle aktuellen Privat-ids genau einmal enthalten.
    # Sonst (stale Tab nach fremdem Add/Delete/Reorder, Duplikat, unbekannte id) wuerde ein
    # Teil-Reorder Positionen kollidieren/luecken lassen -> 409, der Client refetcht + konvergiert.
    current_ids = {r['id'] for r in await fetch_priv_costs(v2_db)}
    if len(body.ids) != len(set(body.ids)) or set(body.ids) != current_ids:
        raise HTTPException(status_code=409, detail='Reorder-Liste muss exakt alle aktuellen Privat-Posten genau einmal enthalten')
    n = await reorder_priv_costs(v2_db, body.ids)
    return {'updated': n}


class PrivSeedRow(BaseModel):
    """Ein Seed-Posten der privaten Ausgaben (byte-treu zu defPriv)."""
    name: str = Field(min_length=1, max_length=80)
    amt: float = Field(default=0, ge=0)
    active: bool = True

    @field_validator('name')
    @classmethod
    def _name_nonblank(cls, v: str) -> str:
        return _trim_required(v)

    def to_values(self) -> dict:
        return {'name': self.name, 'amt': self.amt, 'active': 1 if self.active else 0}


class PrivSeedBody(BaseModel):
    items: list[PrivSeedRow] = Field(min_length=1, max_length=500)


@router.post('/breakeven/priv-costs/seed')
async def seed_priv(body: PrivSeedBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    seeded, count = await seed_priv_costs(v2_db, [r.to_values() for r in body.items])
    return {'seeded': seeded, 'count': count}


class ResetBody(BaseModel):
    """Kosten-Audit-Reset (C6): die Default-Posten (firm/priv), mit denen nach dem Loeschen neu
    geseedet wird - das Frontend liefert sie aus breakevenData (keine Produktivdaten im Backend)."""
    firm: list[FirmSeedRow] = Field(min_length=1, max_length=500)
    priv: list[PrivSeedRow] = Field(min_length=1, max_length=500)


@router.post('/breakeven/reset')
async def post_reset(body: ResetBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    # ATOMAR (byte-treu resetAll, nur Kostenlisten): loescht firm/priv + Seed-Marker UND seedet die
    # mitgelieferten Defaults in EINER Transaktion - schlaegt etwas fehl, rollt der ganze Reset
    # zurueck (kein leerer Zwischenzustand). breakeven_setting bleibt unangetastet.
    return await reset_and_seed(v2_db, [r.to_values() for r in body.firm], [r.to_values() for r in body.priv])


# ---- Singleton-Parameter (031) ----
# Break-even-spezifische Planungs-Parameter. Hebesatz + GewSt-an/aus liest das Frontend aus
# company_profile (kanonisch) - hier bewusst NICHT dupliziert.

_SETTING_BOOLS = ('verheiratet', 'soli_on')


def _serialize_setting(row: dict) -> dict:
    """0/1 -> bool fuers Wire-Format (verheiratet, soli_on). Restliche Felder unveraendert."""
    out = dict(row)
    for k in _SETTING_BOOLS:
        if k in out and out[k] is not None:
            out[k] = bool(out[k])
    return out


class BreakevenSettingBody(BaseModel):
    """Partielles Update der Break-Even-Parameter (nur gesetzte Felder werden geschrieben).
    marge_pct 0..100, wunsch_mon >= 0, kinder 0..20, kist_satz in {0,8,9}, ust_satz 0..100,
    ust_mode netto|brutto. verheiratet/soli_on als bool (DB 0/1)."""
    marge_pct: Optional[float] = Field(default=None, ge=0, le=100)
    wunsch_mon: Optional[float] = Field(default=None, ge=0)
    verheiratet: Optional[bool] = None
    kinder: Optional[int] = Field(default=None, ge=0, le=20)
    kist_satz: Optional[float] = Field(default=None)
    soli_on: Optional[bool] = None
    ust_satz: Optional[float] = Field(default=None, ge=0, le=100)
    ust_mode: Optional[str] = Field(default=None)

    @field_validator('kist_satz')
    @classmethod
    def _kist_allowed(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and v not in (0, 8, 9):
            raise ValueError('kist_satz muss 0, 8 oder 9 sein')
        return v

    @field_validator('ust_mode')
    @classmethod
    def _ust_mode_allowed(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in ('netto', 'brutto'):
            raise ValueError("ust_mode muss 'netto' oder 'brutto' sein")
        return v


@router.get('/breakeven/setting')
async def read_setting(v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    return _serialize_setting(await get_breakeven_setting(v2_db))


@router.put('/breakeven/setting')
async def write_setting(body: BreakevenSettingBody, v2_db: aiosqlite.Connection = Depends(get_v2_db)) -> dict:
    # Nur explizit gesetzte, NICHT-NULL Felder schreiben (Partial-Update). Ein explizites
    # JSON null fuer ein Feld wird verworfen (alle Spalten sind NOT NULL) - kein 500 durch
    # Integrity-Error, null = "nicht aendern". bool -> 0/1 fuer die DB.
    patch = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    for k in _SETTING_BOOLS:
        if k in patch:
            patch[k] = 1 if patch[k] else 0
    return _serialize_setting(await set_breakeven_setting(v2_db, patch))
