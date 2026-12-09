import { describe, expect, it } from 'vitest'
import { ablageText, bankImportText } from './importText'

describe('bankImportText', () => {
  it('nennt nur vorhandene Dubletten und Fehler', () => {
    expect(bankImportText({ row_count: 3, importable_count: 3, duplicate_count: 0, error_count: 0 }))
      .toBe('3 Zeilen gelesen, 3 neu.')
    expect(bankImportText({ row_count: 5, importable_count: 2, duplicate_count: 2, error_count: 1 }))
      .toBe('5 Zeilen gelesen, 2 neu, 2 schon vorhanden, 1 fehlerhaft (werden nicht übernommen).')
  })
})

describe('ablageText', () => {
  it('meldet Drive-Ablage und Fehler, sonst nichts', () => {
    expect(ablageText({ storage_target: 'drive', storage_status: 'archived' })).toContain('Google-Drive')
    expect(ablageText({ storage_target: 'local', storage_status: 'failed' })).toContain('fehlgeschlagen')
    expect(ablageText({ storage_target: null, storage_status: 'skipped' })).toBeNull()
    expect(ablageText(null)).toBeNull()
  })
})
