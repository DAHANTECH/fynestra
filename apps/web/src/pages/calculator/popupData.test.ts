import { describe, it, expect } from 'vitest'
import { POPUP_DATA, type PopupKey } from './popupData'

/**
 * Integritaet des Erklaer-Content-Ports (Calculator-Paritaet P3). Reiner Content -> wir pruefen
 * Vollstaendigkeit, saubere Umlaute/keine Gedankenstriche und die entkoppelten "Mehr erfahren"-Links.
 */
describe('POPUP_DATA', () => {
  const keys = Object.keys(POPUP_DATA) as PopupKey[]

  it('enthaelt alle 23 portierten Erklaer-Fenster', () => {
    expect(keys).toHaveLength(23)
  })

  it('jeder Eintrag hat nicht-leeren title + html', () => {
    for (const k of keys) {
      expect(POPUP_DATA[k].title.trim().length, `title ${k}`).toBeGreaterThan(0)
      expect(POPUP_DATA[k].html.trim().length, `html ${k}`).toBeGreaterThan(0)
    }
  })

  it('keine Gedankenstriche (— U+2014) im Content', () => {
    for (const k of keys) {
      const blob = POPUP_DATA[k].title + POPUP_DATA[k].html
      expect(blob.includes('—'), `em-dash in ${k}`).toBe(false)
    }
  })

  it('keine ASCII-Umlaut-Tippfehler aus dem Quell-Monolith mehr', () => {
    // gezielte Formen, die im Original fehlerhaft ASCII-isiert/getippt waren
    const bad = /\b(konnen|naerm|hoher!|ausschliesslich|naechst|zusaetzlich|hoechste|abhaengig|nuetzlich|erhoehen|Solidaritaetszuschlag|Koerperschaft|fuer|ueber)\b/i
    for (const k of keys) {
      const blob = POPUP_DATA[k].title + ' ' + POPUP_DATA[k].html
      const m = blob.match(bad)
      expect(m, `ASCII-Umlaut-Leak in ${k}: ${m?.[0]}`).toBeNull()
    }
  })

  it('die 3 "Mehr erfahren"-Links sind entkoppelt (data-lex, kein inline-onclick)', () => {
    const linked: Record<string, string> = {
      'steuerTipps-sweetspot': 'steuerTipps',
      'bilanzpflicht-141ao': 'bilanz',
      'thesaurierung-34a': '34a',
    }
    for (const [key, lexId] of Object.entries(linked)) {
      const html = POPUP_DATA[key as PopupKey].html
      expect(html, `${key} data-lex`).toContain(`data-lex="${lexId}"`)
      expect(html, `${key} kein onclick`).not.toContain('onclick')
      expect(html, `${key} kein rl-wiki-more-link`).not.toContain('rl-wiki-more-link')
    }
  })

  it('keine anderen Eintraege enthalten Restlinks/Skript-Reste', () => {
    for (const k of keys) {
      expect(POPUP_DATA[k].html, `onclick in ${k}`).not.toContain('onclick')
      expect(POPUP_DATA[k].html, `window. in ${k}`).not.toContain('window.')
    }
  })
})
