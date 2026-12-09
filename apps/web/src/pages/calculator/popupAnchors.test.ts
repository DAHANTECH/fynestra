import { describe, it, expect } from 'vitest'
import { readdirSync, readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { POPUP_DATA, type PopupKey } from './popupData'

/**
 * Anker-Integritaet: jeder portierte POPUP_DATA-Key muss im Calculator-Modul real verdrahtet sein
 * (`<InfoButton popupKey="...">`) ODER bewusst in der Hostlos-Allowlist stehen. Das macht die
 * "X/23 Anker"-Aussage test-gestuetzt statt nur doku-basiert und verhindert stilles Anker-Drift
 * (neuer/umbenannter Key ohne Host, oder ein Anker auf einen nicht existenten Key).
 *
 * Reine Quell-Inspektion (fs), keine Render-Abhaengigkeit - passt zum node-Test-Setup.
 */

const DIR = fileURLToPath(new URL('.', import.meta.url))

/** Alle `popupKey="..."`-Anker aus den Calculator-Quelldateien einsammeln. */
function collectAnchors(): Set<string> {
  const anchors = new Set<string>()
  const re = /popupKey="([^"]+)"/g
  for (const file of readdirSync(DIR)) {
    if (!file.endsWith('.tsx')) continue
    const src = readFileSync(`${DIR}${file}`, 'utf8')
    for (const m of src.matchAll(re)) anchors.add(m[1])
  }
  return anchors
}

/** Alle 23 Popups sind verankert - HOSTLESS bleibt leer. */
const HOSTLESS: PopupKey[] = []

describe('Calculator popup anchors', () => {
  const allKeys = Object.keys(POPUP_DATA) as PopupKey[]
  const anchors = collectAnchors()

  it('jeder Anker zeigt auf einen existierenden POPUP_DATA-Key', () => {
    for (const a of anchors) {
      expect(allKeys, `unbekannter popupKey "${a}"`).toContain(a)
    }
  })

  it('jeder POPUP_DATA-Key ist verdrahtet oder bewusst hostlos (keiner faellt still durch)', () => {
    for (const k of allKeys) {
      const wired = anchors.has(k) || HOSTLESS.includes(k)
      expect(wired, `popupKey "${k}" weder verdrahtet noch in HOSTLESS`).toBe(true)
    }
  })

  it('naechste-10k ist im Optimizer verdrahtet (dieser Slice)', () => {
    expect(anchors.has('naechste-10k')).toBe(true)
    const optimizer = readFileSync(`${DIR}SteuerOptimizer.tsx`, 'utf8')
    expect(optimizer).toContain('popupKey="naechste-10k"')
  })

  it('alle 23 von 23 Erklaerfenstern sind verankert (0 bewusst hostlos)', () => {
    const verankert = allKeys.filter((k) => anchors.has(k))
    expect(verankert).toHaveLength(23)
    expect(HOSTLESS).toHaveLength(0)
  })
})
