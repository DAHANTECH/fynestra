import { describe, expect, it } from 'vitest'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

/**
 * Jedes benutzte Farb-Token muss auch definiert sein.
 *
 * Anlass (13.08.2026): Der Modul-Schalter nutzte `var(--color-accent)`. Dieses
 * Token gibt es im Projekt nicht - es heisst `--color-accent-text`. CSS wirft
 * darauf keinen Fehler, sondern lässt die Eigenschaft still fallen. Ergebnis:
 * alle Schalter sahen gleich aus, ein- und ausgeschaltet waren nicht mehr
 * unterscheidbar. Weder der Build noch die Typprüfung noch ein Test, der auf
 * `aria-checked` schaut, bemerken so etwas - nur das Auge.
 *
 * Dieser Test schliesst die Lücke: Er sammelt jedes `var(--color-…)` aus dem
 * Quelltext und vergleicht es mit dem, was in den Token-Dateien tatsächlich
 * definiert ist.
 */

const SRC = fileURLToPath(new URL('..', import.meta.url))

function dateienUnter(pfad: string, treffer: string[] = []): string[] {
  for (const eintrag of readdirSync(pfad)) {
    const voll = join(pfad, eintrag)
    if (statSync(voll).isDirectory()) dateienUnter(voll, treffer)
    else if (/\.(tsx?|css)$/.test(eintrag) && !/\.test\.tsx?$/.test(eintrag)) treffer.push(voll)
  }
  return treffer
}

/** Alle Tokens, die irgendwo in styles/ definiert werden. */
function definierteTokens(): Set<string> {
  const namen = new Set<string>()
  for (const datei of dateienUnter(join(SRC, 'styles'))) {
    if (!datei.endsWith('.css')) continue
    for (const tr of readFileSync(datei, 'utf-8').matchAll(/(--color-[a-z0-9-]+)\s*:/g)) {
      namen.add(tr[1])
    }
  }
  return namen
}

/** Alle Tokens, die irgendwo im Quelltext benutzt werden. */
function benutzteTokens(): Map<string, string[]> {
  const nutzung = new Map<string, string[]>()
  for (const datei of dateienUnter(SRC)) {
    const kurz = datei.slice(SRC.length)
    for (const tr of readFileSync(datei, 'utf-8').matchAll(/var\(\s*(--color-[a-z0-9-]+)/g)) {
      const liste = nutzung.get(tr[1]) ?? []
      if (!liste.includes(kurz)) liste.push(kurz)
      nutzung.set(tr[1], liste)
    }
  }
  return nutzung
}

/**
 * Vorbestehende Altlasten, gefunden bei der Einführung dieses Tests am
 * 13.08.2026. Sie stammen NICHT aus der Modul-Arbeit und werden hier bewusst
 * nicht mitrepariert - fremden Code ungefragt anzufassen wäre der grössere
 * Eingriff. Sie stehen aber sichtbar hier, statt still zu verschwinden.
 *
 * Wirkung: Die betroffene CSS-Eigenschaft fällt weg, das Element erbt die
 * Farbe seines Elternteils. Meist unauffällig, aber nie beabsichtigt.
 * Beim nächsten Anfassen der jeweiligen Seite mitkorrigieren.
 */
const BEKANNTE_ALTLASTEN = new Set([
  '--color-on-primary',     // app/router/RouteError.tsx
  '--color-surface-muted',  // features/receipts, pages/breakeven
  '--color-bg',             // pages/breakeven
  '--color-primary-300',    // pages/calculator, pages/revenue
  '--color-warning-bg',     // pages/classification, pages/uva
  '--color-surface-2',      // pages/classification
  '--color-danger-bg',      // pages/documents
  '--color-primary-200',    // pages/reports
  '--color-error',          // pages/steuerpaket
  '--color-status-error',   // pages/steuerpaket
  '--color-accent',         // pages/steuerpaket
  '--color-border-subtle',  // pages/steuerpaket
  '--color-bg-subtle',      // pages/uva
])

describe('Farb-Tokens', () => {
  it('sind alle definiert, die irgendwo benutzt werden', () => {
    const definiert = definierteTokens()
    const fehlend = [...benutzteTokens()]
      .filter(([token]) => !definiert.has(token) && !BEKANNTE_ALTLASTEN.has(token))
      .map(([token, dateien]) => `${token} (benutzt in ${dateien.slice(0, 3).join(', ')})`)

    expect(
      fehlend,
      'Nicht definiertes Farb-Token. CSS ignoriert das stillschweigend - die '
      + 'betroffene Eigenschaft fällt einfach weg, ohne Fehler und ohne dass '
      + 'Build oder Typprüfung anschlagen.',
    ).toEqual([])
  })

  it('hat keine Altlast in der Liste, die längst behoben ist', () => {
    // Sonst waechst die Ausnahmeliste und verdeckt irgendwann echte Fehler.
    const definiert = definierteTokens()
    const benutzt = benutzteTokens()
    const ueberfluessig = [...BEKANNTE_ALTLASTEN]
      .filter(token => definiert.has(token) || !benutzt.has(token))
    expect(ueberfluessig, 'Altlast behoben oder entfernt - bitte aus BEKANNTE_ALTLASTEN streichen')
      .toEqual([])
  })

  it('findet überhaupt Tokens - sonst prüft der Test nichts', () => {
    // Schutz gegen einen stillen Fehlschlag der Sammelfunktionen: wären die
    // Pfade falsch, wäre die Liste leer und der Test oben immer grün.
    expect(definierteTokens().size).toBeGreaterThan(10)
    expect(benutzteTokens().size).toBeGreaterThan(10)
  })
})
