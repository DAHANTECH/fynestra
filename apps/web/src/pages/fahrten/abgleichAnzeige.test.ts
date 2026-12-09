import { describe, expect, it } from 'vitest'
import type { AbgleichZeile, Pauschale } from '@/lib/api/fahrten'
import { formatiere, gruppiereStatus, kennzahlen, pauschaleText, sichtbareTankungen, statusStil, vormonat } from './abgleichAnzeige'

const zeile = (status: AbgleichZeile['status'], ungeklaert: boolean): AbgleichZeile => ({
  status, ungeklaert, grund: '', fahrt: null, kandidaten: [], km_seit: null, bestaetigt: false,
  tankbuchung: { id: status, datum: '2026-02-03', uhrzeit: null, ort: 'Wolkensteg', anbieter: 'Funkeltankstelle', betrag: 42.5, waehrung: 'EUR', klassifikation: 'privat', bestaetigte_fahrt_id: null, erledigt: false, notiz: '' },
})

describe('Abgleichanzeige', () => {
  it('gruppiert Status und zählt ungeklärte einschließlich betrieblich unbestätigt', () => {
    const zeilen = [zeile('OK', false), zeile('OK', true), zeile('OFFEN', true), zeile('WIDERSPRUCH', true)]
    const gruppen = gruppiereStatus(zeilen)
    expect(gruppen.OK).toHaveLength(2)
    expect(gruppen.OFFEN).toHaveLength(1)
    expect(gruppen.WIDERSPRUCH).toHaveLength(1)
    expect(kennzahlen(zeilen)).toEqual({ gesamt: 4, ungeklaert: 3 })
    expect(sichtbareTankungen(zeilen, false)).toHaveLength(3)
    expect(sichtbareTankungen(zeilen, true)).toEqual(zeilen)
  })
  it('nennt fehlende Pauschalen nicht erfasst und bewahrt echte Null', () => {
    const p: Pauschale = { monat: '2026-02', anzahl: 0, km: null, pauschale: null, satz: '0.30', hinweis: 'Keine Fahrten erfasst' }
    expect(pauschaleText(p)).toBe('nicht erfasst')
    expect(pauschaleText(undefined)).toBe('nicht erfasst')
    expect(pauschaleText({ ...p, pauschale: '0.00' })).toBe('0,00 €')
    expect(pauschaleText({ ...p, pauschale: '625.73' })).toBe('625,73 €')
    expect(formatiere(null)).toBe('nicht erfasst')
  })
  it('verwendet Status-Tokens und behandelt leere Listen', () => {
    expect(statusStil.OK.color).toBe('var(--status-active-fg)')
    expect(statusStil.WIDERSPRUCH.color).toBe('var(--status-cancelled-fg)')
    expect(statusStil.OFFEN.color).toBe('var(--status-paused-fg)')
    expect(kennzahlen([])).toEqual({ gesamt: 0, ungeklaert: 0 })
  })
  it('bestimmt den Vormonat auch über die Jahresgrenze lokal', () => {
    expect(vormonat(new Date(2026, 0, 1))).toBe('2025-12')
    expect(vormonat(new Date(2026, 2, 31))).toBe('2026-02')
  })
})
