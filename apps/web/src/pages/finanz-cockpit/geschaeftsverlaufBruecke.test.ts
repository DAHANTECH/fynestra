import { describe, expect, it } from 'vitest'
import { chartBridgePayload } from './index'
import type { GeschaeftsverlaufDaten } from './geschaeftsverlaufDaten'

const theme = {
  accent: '#5aa', accentHover: '#488', accentBg: '#eff', bg: '#fff', card: '#fff',
  border: '#ccc', soft: '#eee', text: '#111', muted: '#555', faint: '#888',
  chartGrid: '#ddd', chartAxis: '#555', chartHalo: '#fff', chartPoint: '#fff',
}

describe('Datenbrücke des Geschäftsverlaufs', () => {
  it('sendet Jahresdaten und Monatsdaten zusammen mit Auswahl und Theme', () => {
    const daten: GeschaeftsverlaufDaten = {
      years: [2025, 2026],
      jahre: { 2025: { ein: 90, aus: 40, gewinn: 50, steuer: null, teiljahr_bis: null } },
      monate: { 2025: { ein: [120], aus: [60] } },
    }
    expect(chartBridgePayload(2025, theme, daten)).toEqual({ cwYear: 2025, cwTheme: theme, cwData: daten })
  })

  it('sendet einen leeren Datenstand ausdrücklich und lässt andere Diagramme unverändert', () => {
    const daten: GeschaeftsverlaufDaten = { years: [2025, 2026], jahre: {}, monate: {} }
    expect(chartBridgePayload(2026, theme, daten).cwData).toEqual(daten)
    expect(chartBridgePayload(2026, theme)).toEqual({ cwYear: 2026, cwTheme: theme })
  })
})
