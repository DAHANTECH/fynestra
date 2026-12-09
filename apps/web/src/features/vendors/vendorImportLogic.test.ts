import { describe, test, expect } from 'vitest'
import {
  parseCsv, parseDeNumber, parseStatus, parseRhythm,
  normalizeName, normalizeIban, autoSuggestMapping,
  mapAndValidateRow, findDuplicate, buildVendorWrite,
} from './vendorImportLogic'
import type { VendorRow } from '@/lib/api/types'

describe('parseCsv', () => {
  test('Semikolon-getrennt mit BOM', () => {
    const result = parseCsv('﻿Name;Preis\nTelekom;49,90\n')
    expect(result.delimiter).toBe(';')
    expect(result.headers).toEqual(['Name', 'Preis'])
    expect(result.rows).toHaveLength(1)
    expect(result.rows[0]['Name']).toBe('Telekom')
    expect(result.rows[0]['Preis']).toBe('49,90')
  })

  test('Komma-getrennt', () => {
    const result = parseCsv('Name,Price\nTelekom,49.90\n')
    expect(result.delimiter).toBe(',')
    expect(result.rows[0]['Name']).toBe('Telekom')
  })

  test('Quoted fields mit Semikolon darin', () => {
    const result = parseCsv('Name;Notiz\n"Telekom GmbH";"Haupt; Backup"\n')
    expect(result.rows[0]['Name']).toBe('Telekom GmbH')
    expect(result.rows[0]['Notiz']).toBe('Haupt; Backup')
  })

  test('Leere Zeilen werden ignoriert', () => {
    const result = parseCsv('Name;Preis\nTelekom;10\n\n   \n')
    expect(result.totalRows).toBe(1)
  })

  test('Leere Datei ergibt leeres Ergebnis', () => {
    const result = parseCsv('')
    expect(result.headers).toHaveLength(0)
    expect(result.totalRows).toBe(0)
  })
})

describe('parseDeNumber', () => {
  test('DE Dezimalkomma 49,90', () => { expect(parseDeNumber('49,90')).toBe(49.90) })
  test('DE Tausendertrenner 1.234,56', () => { expect(parseDeNumber('1.234,56')).toBe(1234.56) })
  test('US Format 1234.56', () => { expect(parseDeNumber('1234.56')).toBe(1234.56) })
  test('mit Währungssymbol', () => { expect(parseDeNumber('49,90 €')).toBe(49.90) })
  test('leer ergibt null', () => { expect(parseDeNumber('')).toBeNull() })
  test('ungültig ergibt null', () => { expect(parseDeNumber('abc')).toBeNull() })
  test('Ganzzahl', () => { expect(parseDeNumber('100')).toBe(100) })
})

describe('parseStatus', () => {
  test('aktiv', () => { expect(parseStatus('aktiv')).toBe('active') })
  test('Großschreibung', () => { expect(parseStatus('Aktiv')).toBe('active') })
  test('gekündigt', () => { expect(parseStatus('gekündigt')).toBe('cancelled') })
  test('unbekannt', () => { expect(parseStatus('xyz')).toBeNull() })
})

describe('parseRhythm', () => {
  test('monatlich', () => { expect(parseRhythm('monatlich')).toBe('monthly') })
  test('jährlich', () => { expect(parseRhythm('jährlich')).toBe('yearly') })
  test('unbekannt', () => { expect(parseRhythm('täglich')).toBeNull() })
})

describe('normalizeName + normalizeIban', () => {
  test('normalizeName trimmt und lowercased', () => {
    expect(normalizeName('  Telekom GmbH  ')).toBe('telekom gmbh')
  })
  test('normalizeIban entfernt Leerzeichen und uppercase', () => {
    expect(normalizeIban('DE89 3704 0044 0532 0130 00')).toBe('DE89370400440532013000')
  })
})

describe('autoSuggestMapping', () => {
  test('erkennt gängige Spaltennamen', () => {
    const mapping = autoSuggestMapping(['Name', 'Preis', 'IBAN', 'E-Mail', 'Kategorie'])
    expect(mapping.name).toBe('Name')
    expect(mapping.price_netto).toBe('Preis')
    expect(mapping.iban).toBe('IBAN')
    expect(mapping.email).toBe('E-Mail')
    expect(mapping.category).toBe('Kategorie')
  })

  test('erkennt englische Namen', () => {
    const mapping = autoSuggestMapping(['Vendor Name', 'Monthly Price'])
    expect(mapping.name).toBe('Vendor Name')
    expect(mapping.price_netto).toBe('Monthly Price')
  })
})

describe('mapAndValidateRow', () => {
  const cats = [{ id: 'cat-1', name: 'Software & SaaS' }]
  const mapping = { name: 'Name', price_netto: 'Preis', category: 'Kat' }
  const row = { Name: 'Telekom', Preis: '49,90', Kat: 'Software & SaaS' }

  test('gültige Zeile hat keine Fehler', () => {
    const r = mapAndValidateRow(row, 0, mapping, cats)
    expect(r.errors).toHaveLength(0)
    expect(r.name).toBe('Telekom')
    expect(r.price_netto).toBe(49.90)
  })

  test('fehlender Name ist Fehler', () => {
    const r = mapAndValidateRow({ ...row, Name: '' }, 0, mapping, cats)
    expect(r.errors.some(e => e.includes('Name'))).toBe(true)
  })

  test('ungültiger Preis ist Fehler', () => {
    const r = mapAndValidateRow({ ...row, Preis: 'abc' }, 0, mapping, cats)
    expect(r.errors.some(e => e.includes('Preis'))).toBe(true)
  })

  test('unbekannte Kategorie ist Warnung', () => {
    const r = mapAndValidateRow({ ...row, Kat: 'Unbekannt' }, 0, mapping, cats)
    expect(r.warnings.some(w => w.includes('Kategorie'))).toBe(true)
  })
})

describe('findDuplicate', () => {
  const existing: Partial<VendorRow>[] = [
    { id: 'v1', name: 'Telekom GmbH', iban: 'DE89370400440532013000' },
  ]

  test('findet exact-Match (Name + IBAN)', () => {
    const mapped = { name: 'Telekom GmbH', iban: 'DE89 3704 0044 0532 0130 00' } as Parameters<typeof findDuplicate>[0]
    const result = findDuplicate(mapped, existing as VendorRow[])
    expect(result?.match).toBe('exact')
  })

  test('findet name-only-Match', () => {
    const mapped = { name: 'Telekom GmbH', iban: '' } as Parameters<typeof findDuplicate>[0]
    const result = findDuplicate(mapped, existing as VendorRow[])
    expect(result?.match).toBe('name-only')
  })

  test('kein Match bei anderem Namen', () => {
    const mapped = { name: 'AWS', iban: '' } as Parameters<typeof findDuplicate>[0]
    expect(findDuplicate(mapped, existing as VendorRow[])).toBeNull()
  })
})

describe('buildVendorWrite', () => {
  const cats = [{ id: 'cat-1', name: 'Software & SaaS' }]

  test('baut VendorWrite aus MappedRow', () => {
    const mapping = { name: 'Name', price_netto: 'Preis', biz_pct: 'Biz', category: 'Kat', iban: 'IBAN' }
    const row = { Name: 'Telekom', Preis: '49,90', Biz: '70', Kat: 'Software & SaaS', IBAN: 'DE89 3704 0044 0532 0130 00' }
    const mapped = mapAndValidateRow(row, 0, mapping, cats)
    const write = buildVendorWrite(mapped, cats)
    expect(write.name).toBe('Telekom')
    expect(write.price_netto).toBe(49.90)
    expect(write.biz_share).toBeCloseTo(0.7, 5)
    expect(write.category_id).toBe('cat-1')
    expect(write.iban).toBe('DE89370400440532013000')
  })

  test('füllt fehlende Felder mit Defaults', () => {
    const mapping = { name: 'Name' }
    const row = { Name: 'Telekom' }
    const mapped = mapAndValidateRow(row, 0, mapping, cats)
    const write = buildVendorWrite(mapped, cats)
    expect(write.status).toBe('active')
    expect(write.rhythm).toBe('monthly')
    expect(write.price_netto).toBe(0)
    expect(write.biz_share).toBe(1.0)
  })
})
