import { renderToStaticMarkup } from 'react-dom/server'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import type { ErsteSchritteStatus } from '@/lib/api/ersteSchritte'
import { StarteHier, startseitenSichtbarkeit } from './StarteHier'

const zustand = vi.hoisted(() => ({
  data: undefined as ErsteSchritteStatus | undefined,
  isPending: false, isError: false, fahrten: true, effekte: [] as (() => void)[],
}))
vi.mock('@/lib/api/ersteSchritte', () => ({ useErsteSchritte: () => zustand }))
vi.mock('@/app/modules/useModulZustand', () => ({ useModulAktiv: () => zustand.fahrten }))
vi.mock('react-router-dom', () => ({ Link: ({ to, children }: { to: string; children: React.ReactNode }) => <a href={to}>{children}</a> }))
vi.mock('react', async importOriginal => ({
  ...await importOriginal<typeof import('react')>(),
  // Server-Rendering führt Effekte nicht aus; für den Speichercheck gezielt nachholen.
  useEffect: (effekt: () => void) => { zustand.effekte.push(effekt) },
}))

const leer: ErsteSchritteStatus = { firmenprofil: false, bankumsaetze: 0, ausgabebelege: 0, rechnungen: 0, kunden: 0, fixkosten: 0, fahrten: 0 }
const vollständig: ErsteSchritteStatus = { firmenprofil: true, bankumsaetze: 1, ausgabebelege: 1, rechnungen: 1, kunden: 0, fixkosten: 1, fahrten: 0 }
const speicher = { ausgeblendet: false, aktiv: false, sicherung: false }

beforeEach(() => {
  zustand.data = { ...leer }
  zustand.isPending = false
  zustand.isError = false
  zustand.fahrten = true
  zustand.effekte = []
  const werte = new Map<string, string>()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => werte.get(key) ?? null,
    setItem: (key: string, value: string) => { werte.set(key, value) },
    removeItem: (key: string) => { werte.delete(key) },
  })
})

describe('Checkliste', () => {
  it('setzt Haken nach den Zählern und zählt Fahrten nicht zum Pflichtfortschritt', () => {
    let html = renderToStaticMarkup(<StarteHier />)
    expect(html).toContain('0 von 6 erledigt')
    expect(html).not.toContain('lucide-circle-check')
    zustand.data = { ...vollständig, fahrten: 1 }
    html = renderToStaticMarkup(<StarteHier />)
    expect(html).toContain('5 von 6 erledigt')
    for (const titel of ['Firmenprofil anlegen', 'Bankumsätze importieren', 'Ausgabebelege importieren', 'Ausgangsrechnungen und Kunden', 'Fixkosten eintragen', 'Fahrten erfassen (optional)']) {
      expect(html).toContain(`aria-label="${titel}: erledigt"`)
    }
    expect(html).toContain('aria-label="Erste Sicherung herunterladen: offen"')
    expect(html.match(/lucide-circle-check/g)).toHaveLength(6)
    zustand.data = { ...leer, kunden: 1 }
    expect(renderToStaticMarkup(<StarteHier />)).toContain('aria-label="Ausgangsrechnungen und Kunden: erledigt"')
  })

  it('lässt den Fahrtenschritt bei ausgeschaltetem Modul weg', () => {
    zustand.fahrten = false
    const html = renderToStaticMarkup(<StarteHier />)
    expect(html).not.toContain('Fahrten erfassen')
    expect(html).toContain('0 von 6 erledigt')
  })

  it('liest die Sicherungsbestätigung und bietet einen sicheren externen Link', () => {
    localStorage.setItem('fynestra.starteHier.sicherung', '1')
    const html = renderToStaticMarkup(<StarteHier />)
    expect(html).toContain('1 von 6 erledigt')
    expect(html).toContain('aria-label="Erste Sicherung herunterladen: erledigt"')
    expect(html).toContain('target="_blank" rel="noreferrer"')
    expect(html).toContain('href="/settings?tab=backup"')
    expect(html).toContain('checked=""')
  })

  it('bleibt im Import auch ausgeblendet und vollständig verfügbar', () => {
    zustand.data = vollständig
    localStorage.setItem('fynestra.starteHier.sicherung', '1')
    localStorage.setItem('fynestra.starteHier.ausgeblendet', '1')
    expect(renderToStaticMarkup(<StarteHier />)).toContain('Auf der Startseite wieder anzeigen')
  })

  it('zeigt bei Ladefehlern einen Hinweis und auf der Startseite nichts', () => {
    zustand.isError = true
    expect(renderToStaticMarkup(<StarteHier />)).toContain('konnte nicht geladen werden')
    expect(renderToStaticMarkup(<StarteHier startseite />)).toBe('')
  })
})

describe('Sichtbarkeit auf der Startseite', () => {
  it('zeigt eine leere App und speichert die Aktivierung', () => {
    expect(startseitenSichtbarkeit(leer, speicher)).toEqual({ sichtbar: true, aktivieren: true })
    expect(renderToStaticMarkup(<StarteHier startseite />)).toContain('Starte hier')
    zustand.effekte.forEach(effekt => effekt())
    expect(localStorage.getItem('fynestra.starteHier.aktiv')).toBe('1')
  })

  it('bleibt nach dem ersten Import nur bei aktiver Checkliste sichtbar', () => {
    const importiert = { ...leer, bankumsaetze: 1 }
    expect(startseitenSichtbarkeit(importiert, speicher).sichtbar).toBe(false)
    expect(startseitenSichtbarkeit(importiert, { ...speicher, aktiv: true }).sichtbar).toBe(true)
  })

  it('blendet auf Wunsch und bei vollständig erledigten Pflichtschritten aus', () => {
    expect(startseitenSichtbarkeit(leer, { ...speicher, ausgeblendet: true }).sichtbar).toBe(false)
    localStorage.setItem('fynestra.starteHier.ausgeblendet', '1')
    expect(renderToStaticMarkup(<StarteHier startseite />)).toBe('')
    expect(startseitenSichtbarkeit(vollständig, { ...speicher, aktiv: true, sicherung: true }).sichtbar).toBe(false)
    localStorage.removeItem('fynestra.starteHier.ausgeblendet')
    localStorage.setItem('fynestra.starteHier.aktiv', '1')
    localStorage.setItem('fynestra.starteHier.sicherung', '1')
    zustand.data = vollständig
    expect(renderToStaticMarkup(<StarteHier startseite />)).toBe('')
  })

  it('zeigt bei fehlendem, ladendem oder fehlerhaftem Status nichts', () => {
    expect(startseitenSichtbarkeit(undefined, speicher).sichtbar).toBe(false)
    expect(startseitenSichtbarkeit(leer, speicher, true).sichtbar).toBe(false)
    expect(startseitenSichtbarkeit(leer, speicher, false, true).sichtbar).toBe(false)
  })
})
