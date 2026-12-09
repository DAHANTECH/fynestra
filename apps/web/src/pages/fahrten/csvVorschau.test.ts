import { describe, expect, it } from 'vitest'
import type { Vorschau } from '@/lib/api/fahrten'
import { fehlerText, kannUebernehmen, vorschauText } from './csvVorschau'

const v: Vorschau = { zeilen: [], zaehler: { neu: 2, dublette: 3, fehler: 1 }, warnungen: [] }
describe('CSV-Vorschau', () => {
  it('zeigt alle Zähler und lässt nur neue Zeilen nach der Vorschau zu', () => {
    expect(vorschauText(v)).toBe('2 neu, 3 bereits vorhanden, 1 fehlerhaft')
    expect(kannUebernehmen(v, false)).toBe(true)
    expect(kannUebernehmen(v, true)).toBe(false)
    expect(kannUebernehmen(undefined, false)).toBe(false)
    expect(kannUebernehmen({ ...v, zaehler: { neu: 0, dublette: 3, fehler: 1 } }, false)).toBe(false)
  })
  it('verwendet verständliche Fehlertexte und spiegelt unbekannte Objekte nicht', () => {
    expect(fehlerText(new Error('Pflichtspalte fehlt.'))).toBe('Pflichtspalte fehlt.')
    expect(fehlerText({ inhalt: 'GEHEIMER_TESTINHALT' })).toBe('Import fehlgeschlagen. Datei und Format prüfen.')
  })
})
