// Reine Import-Logik fuer den Ausgaben-CSV-Import.
// Keine React-Abhaengigkeit - isoliert testbar.
import type { VendorRow, VendorWrite, VendorStatus, VendorRhythm } from '@/lib/api/types'

// ---- Ziel-Felder fuer das Mapping ----
export const IMPORT_FIELDS = [
  { key: 'name',        label: 'Name',              required: true,  hint: 'Pflichtfeld' },
  { key: 'category',    label: 'Kategorie',         required: false, hint: 'Kategorie-Name (wie in FYNESTRA)' },
  { key: 'status',      label: 'Status',            required: false, hint: 'aktiv / gekündigt / pausiert' },
  { key: 'rhythm',      label: 'Rhythmus',          required: false, hint: 'monatlich / jährlich / halbjährlich / einmalig' },
  { key: 'price_netto', label: 'Netto-Preis',       required: false, hint: 'Zahl, z.B. 49,90 oder 49.90' },
  { key: 'biz_pct',     label: 'Geschäftsanteil %', required: false, hint: '0-100 (100 = vollständig betrieblich)' },
  { key: 'email',       label: 'E-Mail',            required: false, hint: '' },
  { key: 'ust_idnr',    label: 'USt-IdNr',          required: false, hint: '' },
  { key: 'iban',        label: 'IBAN',              required: false, hint: '' },
  { key: 'strasse',     label: 'Strasse',           required: false, hint: '' },
  { key: 'plz',         label: 'PLZ',               required: false, hint: '' },
  { key: 'ort',         label: 'Ort',               required: false, hint: '' },
  { key: 'land',        label: 'Land',              required: false, hint: '' },
  { key: 'notes',       label: 'Notiz',             required: false, hint: '' },
  { key: 'url',         label: 'URL',               required: false, hint: '' },
] as const

export type ImportFieldKey = typeof IMPORT_FIELDS[number]['key']
// CSV-Spalte je Ziel-Feld (undefined = nicht zugeordnet)
export type ColumnMapping = Partial<Record<ImportFieldKey, string>>

// ---- CSV-Parsing ----
export interface CsvParseResult {
  headers: string[]
  rows: Record<string, string>[]
  delimiter: string
  totalRows: number
}

function detectDelimiter(firstLine: string): string {
  let semi = 0, comma = 0, tab = 0
  for (const c of firstLine) {
    if (c === ';') semi++
    else if (c === ',') comma++
    else if (c === '\t') tab++
  }
  if (semi >= comma && semi >= tab) return ';'
  if (tab > comma) return '\t'
  return ','
}

function parseCsvLine(line: string, delim: string): string[] {
  const fields: string[] = []
  let cur = ''
  let inQ = false
  for (let i = 0; i < line.length; i++) {
    const ch = line[i]
    if (ch === '"') {
      if (inQ && line[i + 1] === '"') { cur += '"'; i++ }
      else inQ = !inQ
    } else if (ch === delim && !inQ) { fields.push(cur); cur = '' }
    else cur += ch
  }
  fields.push(cur)
  return fields
}

// Spaltet den Text in CSV-Datensätze; respektiert dabei Quotes.
// Mehrzeilige quoted fields (Newline innerhalb "") werden korrekt zusammengeführt.
function splitCsvRecords(text: string, _delimiter: string): string[] {
  const records: string[] = []
  let current = ''
  let inQ = false

  for (let i = 0; i < text.length; i++) {
    const ch = text[i]
    if (ch === '"') {
      if (inQ && text[i + 1] === '"') { current += '"'; i++ }
      else inQ = !inQ
      current += ch
    } else if ((ch === '\r' || ch === '\n') && !inQ) {
      // CRLF-Handling
      if (ch === '\r' && text[i + 1] === '\n') i++
      if (current.trim()) records.push(current)
      current = ''
    } else {
      current += ch
    }
  }
  if (current.trim()) records.push(current)
  return records
}

export function parseCsv(text: string): CsvParseResult {
  // UTF-8-BOM entfernen
  const clean = text.startsWith('﻿') ? text.slice(1) : text
  if (!clean.trim()) return { headers: [], rows: [], delimiter: ';', totalRows: 0 }

  const delimiter = detectDelimiter(clean.split('\n')[0] ?? '')
  const records = splitCsvRecords(clean, delimiter)
  if (records.length === 0) return { headers: [], rows: [], delimiter, totalRows: 0 }

  const headers = parseCsvLine(records[0], delimiter).map(h => h.trim())
  const rows = records.slice(1).map(record => {
    const vals = parseCsvLine(record, delimiter)
    const row: Record<string, string> = {}
    headers.forEach((h, i) => { row[h] = (vals[i] ?? '').trim() })
    return row
  })
  return { headers, rows, delimiter, totalRows: rows.length }
}

// ---- Zahlen-Parsing (DE + EN) ----
export function parseDeNumber(raw: string): number | null {
  const cleaned = raw.replace(/[^0-9.,\-]/g, '').trim()
  if (!cleaned) return null
  let normalized = cleaned
  if (normalized.includes(',') && normalized.includes('.')) {
    // 1.234,56 -> Tausender = Punkt, Dezimal = Komma
    normalized = normalized.replace(/\./g, '').replace(',', '.')
  } else if (normalized.includes(',')) {
    const parts = normalized.split(',')
    if (parts.length === 2 && parts[1].length <= 2) {
      normalized = normalized.replace(',', '.')
    } else {
      normalized = normalized.replace(/,/g, '')
    }
  }
  const n = parseFloat(normalized)
  return isNaN(n) ? null : n
}

// ---- Status/Rhythmus-Normalisierung ----
const STATUS_MAP: Record<string, VendorStatus> = {
  aktiv: 'active', active: 'active',
  'gekündigt': 'cancelled', cancelled: 'cancelled', inaktiv: 'cancelled',
  pausiert: 'paused', paused: 'paused',
}
const RHYTHM_MAP: Record<string, VendorRhythm> = {
  monatlich: 'monthly', monthly: 'monthly', monats: 'monthly',
  'jährlich': 'yearly', yearly: 'yearly', jaehrlich: 'yearly', annual: 'yearly',
  'halbjährlich': 'biannual', biannual: 'biannual', halbjahr: 'biannual',
  einmalig: 'onetime', onetime: 'onetime', einmal: 'onetime',
}

export function parseStatus(raw: string): VendorStatus | null {
  return STATUS_MAP[raw.toLowerCase().trim()] ?? null
}

export function parseRhythm(raw: string): VendorRhythm | null {
  return RHYTHM_MAP[raw.toLowerCase().trim()] ?? null
}

// ---- Name- und IBAN-Normalisierung fuer Duplikat-Erkennung ----
export function normalizeName(name: string): string {
  return name.toLowerCase().replace(/\s+/g, ' ').trim()
}

export function normalizeIban(iban: string): string {
  return iban.replace(/\s/g, '').toUpperCase()
}

// ---- Auto-Suggest: CSV-Spalte -> Ziel-Feld ----
// Schluessel-Begriffe je Ziel-Feld (lowercase, Teilmatch)
const SUGGEST_PATTERNS: Record<ImportFieldKey, string[]> = {
  name:        ['name', 'bezeichnung', 'lieferant', 'firma', 'titel', 'position'],
  category:    ['kategorie', 'category', 'art', 'gruppe', 'typ'],
  status:      ['status'],
  rhythm:      ['rhythmus', 'rhythm', 'zyklus', 'interval', 'turnus'],
  price_netto: ['preis', 'price', 'netto', 'betrag', 'kosten', 'cost', 'wert', 'amount'],
  biz_pct:     ['anteil', 'geschäft', 'betrieb', 'biz', 'prozent', 'share'],
  email:       ['email', 'e-mail', 'mail'],
  ust_idnr:    ['ust', 'ustid', 'vat', 'steuer'],
  iban:        ['iban', 'konto'],
  strasse:     ['strasse', 'straße', 'street', 'adresse', 'address'],
  plz:         ['plz', 'postleitzahl', 'zip', 'postal'],
  ort:         ['ort', 'city', 'stadt', 'ort'],
  land:        ['land', 'country', 'staat'],
  notes:       ['notiz', 'notes', 'bemerkung', 'anmerkung', 'kommentar'],
  url:         ['url', 'website', 'web', 'link', 'homepage'],
}

export function autoSuggestMapping(headers: string[]): ColumnMapping {
  const mapping: ColumnMapping = {}
  for (const field of IMPORT_FIELDS) {
    const patterns = SUGGEST_PATTERNS[field.key]
    for (const header of headers) {
      const h = header.toLowerCase()
      if (patterns.some(p => h.includes(p))) {
        mapping[field.key] = header
        break
      }
    }
  }
  return mapping
}

// ---- Gemappte Zeile + Validierung ----
export interface MappedRow {
  raw: Record<string, string>
  rawIndex: number
  // gemappte Felder
  name: string
  category_name: string
  status: VendorStatus | null
  rhythm: VendorRhythm | null
  price_netto: number | null
  biz_share: number | null
  email: string
  ust_idnr: string
  iban: string
  strasse: string
  plz: string
  ort: string
  land: string
  notes: string
  url: string
  // Fehler/Warnungen
  errors: string[]
  warnings: string[]
}

function get(row: Record<string, string>, mapping: ColumnMapping, key: ImportFieldKey): string {
  const col = mapping[key]
  return col ? (row[col] ?? '').trim() : ''
}

export function mapAndValidateRow(
  row: Record<string, string>,
  rawIndex: number,
  mapping: ColumnMapping,
  categories: { id: string; name: string }[],
): MappedRow {
  const errors: string[] = []
  const warnings: string[] = []

  const name = get(row, mapping, 'name')
  if (!name) errors.push('Name fehlt (Pflichtfeld).')

  const rawStatus = get(row, mapping, 'status')
  const status = rawStatus ? (parseStatus(rawStatus) ?? null) : null
  if (rawStatus && !status) warnings.push(`Status "${rawStatus}" unbekannt, wird ignoriert.`)

  const rawRhythm = get(row, mapping, 'rhythm')
  const rhythm = rawRhythm ? (parseRhythm(rawRhythm) ?? null) : null
  if (rawRhythm && !rhythm) warnings.push(`Rhythmus "${rawRhythm}" unbekannt, wird ignoriert.`)

  const rawPrice = get(row, mapping, 'price_netto')
  const price_netto = rawPrice ? parseDeNumber(rawPrice) : null
  if (rawPrice && price_netto === null) errors.push(`Preis "${rawPrice}" nicht lesbar.`)
  if (price_netto !== null && price_netto < 0) errors.push('Preis darf nicht negativ sein.')

  const rawBiz = get(row, mapping, 'biz_pct')
  const bizPct = rawBiz ? parseDeNumber(rawBiz) : null
  const biz_share = bizPct !== null ? Number((bizPct / 100).toFixed(6)) : null
  if (rawBiz && bizPct === null) errors.push(`Geschäftsanteil "${rawBiz}" nicht lesbar.`)
  if (bizPct !== null && (bizPct < 0 || bizPct > 100)) errors.push('Geschäftsanteil muss 0-100 sein.')

  const category_name = get(row, mapping, 'category')
  if (category_name) {
    const match = categories.find(c => c.name.toLowerCase().trim() === category_name.toLowerCase().trim())
    if (!match) warnings.push(`Kategorie "${category_name}" nicht gefunden - wird ohne Kategorie importiert.`)
  }

  return {
    raw: row, rawIndex, name, category_name,
    status, rhythm, price_netto, biz_share,
    email: get(row, mapping, 'email'),
    ust_idnr: get(row, mapping, 'ust_idnr'),
    iban: get(row, mapping, 'iban'),
    strasse: get(row, mapping, 'strasse'),
    plz: get(row, mapping, 'plz'),
    ort: get(row, mapping, 'ort'),
    land: get(row, mapping, 'land'),
    notes: get(row, mapping, 'notes'),
    url: get(row, mapping, 'url'),
    errors, warnings,
  }
}

// ---- Duplikat-Erkennung ----
export type DupMatch = 'exact' | 'name-only' | null

export function findDuplicate(
  mapped: MappedRow,
  existing: VendorRow[],
): { vendor: VendorRow; match: DupMatch } | null {
  const normalName = normalizeName(mapped.name)
  const normalIban = mapped.iban ? normalizeIban(mapped.iban) : null

  for (const v of existing) {
    const vName = normalizeName(v.name)
    const vIban = v.iban ? normalizeIban(v.iban) : null

    if (normalName === vName) {
      if (normalIban && vIban && normalIban === vIban) return { vendor: v, match: 'exact' }
      if (!normalIban || !vIban) return { vendor: v, match: 'name-only' }
    }
  }
  return null
}

// ---- VendorWrite bauen aus MappedRow ----
export function buildVendorWrite(
  mapped: MappedRow,
  categories: { id: string; name: string }[],
  existing?: VendorRow,
): VendorWrite {
  const catMatch = mapped.category_name
    ? categories.find(c => c.name.toLowerCase().trim() === mapped.category_name.toLowerCase().trim())
    : undefined

  return {
    name: mapped.name,
    category_id: catMatch ? catMatch.id : (existing?.category_id ?? null),
    status: mapped.status ?? existing?.status ?? 'active',
    rhythm: mapped.rhythm ?? existing?.rhythm ?? 'monthly',
    price_netto: mapped.price_netto ?? existing?.price_netto ?? 0,
    biz_share: mapped.biz_share ?? existing?.biz_share ?? 1.0,
    email: mapped.email || existing?.email || null,
    ust_idnr: mapped.ust_idnr || existing?.ust_idnr || null,
    iban: mapped.iban ? normalizeIban(mapped.iban) : (existing?.iban ?? null),
    strasse: mapped.strasse || existing?.strasse || null,
    plz: mapped.plz || existing?.plz || null,
    ort: mapped.ort || existing?.ort || null,
    land: mapped.land || existing?.land || null,
    notes: mapped.notes || existing?.notes || null,
    url: mapped.url || existing?.url || null,
    ausgaben_typ: existing?.ausgaben_typ ?? 'abo',
  }
}
