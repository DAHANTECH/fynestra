import { describe, expect, it } from 'vitest'
import type { Fall, FallStatus } from '@/lib/api/belegpruefung'
import { ERGEBNIS_LABEL, STATUS_LABEL, statusReihenfolge } from './fallAnzeige'

function fall(status: FallStatus, periode = '2026-06', id = 'a'): Fall {
  return {
    id, art: 'dublette', beleg_ids: [], beleg_anzeige: [], monat: null, dateien: [], frage: '', optionen: [],
    periode_von: periode, periode_bis: periode, status, vollziehbar: true,
    hinweis: '', von_mensch: false, gruppe_vollstaendig: true, konflikt_grund: '',
    ergebnis: null, antwort_text: '', behalten_id: null,
    entfernen_ids: [], notiz: '', herkunft: null, entschieden_am: null,
  }
}

describe('Reihenfolge der Warteschlange', () => {
  it('stellt widersprüchliche Fälle nach vorn', () => {
    const sortiert = [fall('entschieden'), fall('offen'), fall('konflikt')].sort(statusReihenfolge)
    expect(sortiert.map(f => f.status)).toEqual(['konflikt', 'offen', 'entschieden'])
  })

  it('reiht Zurückgestelltes vor Entschiedenes', () => {
    const sortiert = [fall('entschieden'), fall('vertagt')].sort(statusReihenfolge)
    expect(sortiert.map(f => f.status)).toEqual(['vertagt', 'entschieden'])
  })

  it('sortiert bei gleichem Status nach Periode', () => {
    const sortiert = [fall('offen', '2026-07'), fall('offen', '2025-08')].sort(statusReihenfolge)
    expect(sortiert.map(f => f.periode_von)).toEqual(['2025-08', '2026-07'])
  })

  it('ist bei gleichem Status und gleicher Periode stabil über die Kennung', () => {
    const sortiert = [fall('offen', '2026-06', 'b'), fall('offen', '2026-06', 'a')]
      .sort(statusReihenfolge)
    expect(sortiert.map(f => f.id)).toEqual(['a', 'b'])
  })
})

describe('Beschriftungen', () => {
  it('benennt jeden Status', () => {
    const alle: FallStatus[] = ['offen', 'entschieden', 'konflikt', 'vertagt']
    expect(alle.every(s => STATUS_LABEL[s].length > 0)).toBe(true)
  })

  it('benennt jedes Ergebnis', () => {
    const alle = ['entfernen', 'alle_behalten', 'komplett_entfernen', 'vertagt', 'sonstiges'] as const
    expect(alle.every(e => ERGEBNIS_LABEL[e].length > 0)).toBe(true)
  })
})
