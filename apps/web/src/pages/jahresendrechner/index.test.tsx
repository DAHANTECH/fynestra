import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { JahresendIst, JahresendPlan } from '@/lib/api/jahresendrechner'
import Jahresendrechner from './index'
import { eingaben, euro, grundwerte } from './hilfen'
import { rechne } from './modell'

const daten = vi.hoisted(() => ({ ist: undefined as JahresendIst | undefined, plan: null as JahresendPlan | null }))
vi.mock('@/app/layout/AppShell', () => ({ useSidebarControl: () => ({ setCollapsed: vi.fn() }) }))
vi.mock('@/app/store/appStore', () => ({ useAppStore: () => 2026 }))
vi.mock('@tanstack/react-query', () => ({ useQueryClient: () => ({ setQueryData: vi.fn() }) }))
vi.mock('@/lib/api/client', () => ({ isDemo: false }))
vi.mock('@/lib/api/jahresendrechner', () => ({
  useJahresendPlan: () => ({ data: daten.plan, isPending: false, isError: false }),
  useJahresendIst: () => ({ data: daten.ist, isPending: false, isError: false }),
  useSpeichereJahresendPlan: () => ({ mutateAsync: vi.fn() }),
}))

describe('Vorbelegung aus dem Steuerkalender', () => {
  it('zeigt Teilwerte, Centbeträge und Hinweise und sperrt die Übernahme fehlender Werte', () => {
    const vorhanden = { wert: 0, quelle: 'Testquelle', stand: '2026-12-01' }
    daten.ist = {
      kontostand: vorhanden, gewinnBisher: vorhanden, vorauszahlungenEst: vorhanden,
      vorauszahlungenGewst: vorhanden, hebesatz: vorhanden, ueberschussRuhigMonat: { ...vorhanden, wert: 4000 },
      vorauszahlungenFolgejahr: {
        wert: { gewstQuartal: null, estQuartal: 1500, ustSondervorauszahlung: 0 },
        quelle: 'Steuerkalender: fristen.yaml', stand: '2026-12-01',
        eintraege: [{ id: 'gewst-vz-2027-q1', titel: 'Test 2.000,25 EUR', faellig: '2027-02-15', betrag: 2000.25 }],
        hinweise: ['gewstQuartal: keine vier gleichen Quartalsbeträge.'],
      },
    }
    const html = renderToStaticMarkup(<Jahresendrechner />)
    const ruhig = html.split('<label>Rein je Monat im schwachen Jahr')[1].split('</div>')[0]
    expect(ruhig).toContain('value="0"')
    expect(ruhig).toContain('Ist-Referenz: 4.000')
    expect(ruhig).toContain('enthält Fixkosten und Vergütung bereits; beim Übernehmen diese Felder nicht doppelt zählen')
    expect(ruhig).toContain('Testquelle')
    expect(ruhig).toContain('>übernehmen</button>')
    expect(ruhig).not.toContain('min="0"')
    expect(html).toContain('min="-20000"')
    const gewst = html.split('<label>GewSt Folgejahr / Quartal')[1].split('</div>')[0]
    const est = html.split('<label>ESt Folgejahr / Quartal')[1].split('</div>')[0]
    const ust = html.split('<label>USt-Sondervorauszahlung Folgejahr')[1].split('</div>')[0]
    expect(gewst).toContain('nicht ermittelbar, bitte eintragen')
    expect(gewst).toContain('disabled=""')
    expect(gewst).toContain('gewst-vz-2027-q1 · Fällig: 2027-02-15 · 2.000,25')
    expect(gewst).toContain('keine vier gleichen Quartalsbeträge')
    expect(est).toContain('value="1500"')
    expect(est).toContain('Steuerkalender: fristen.yaml')
    expect(est).not.toContain('disabled=""')
    expect(ust).toContain('value="0"')
    expect(ust).not.toContain('nicht ermittelbar')
    expect(ust).not.toContain('disabled=""')
    expect(html).toContain('Ist-Werte sind unvollständig')
    expect(html).not.toContain('NaN')
    daten.ist.vorauszahlungenFolgejahr = { wert: null, quelle: 'nicht ermittelbar', stand: null }
    expect(renderToStaticMarkup(<Jahresendrechner />)).toContain('nicht ermittelbar, bitte eintragen')
  })
})

afterEach(() => { daten.ist = undefined; daten.plan = null })

describe('Kanzleiwert beim Gewinn bisher', () => {
  it('zeigt Kanzleiergebnis samt GewSt und Bankvergleich nur mit Kanzleistand', () => {
    const vorhanden = { wert: 0, quelle: 'Testquelle', stand: null }
    daten.ist = {
      kontostand: vorhanden, vorauszahlungenEst: vorhanden, vorauszahlungenGewst: vorhanden,
      hebesatz: vorhanden, ueberschussRuhigMonat: vorhanden,
      vorauszahlungenFolgejahr: { ...vorhanden, wert: null },
      gewinnBisher: { ...vorhanden, kanzlei: {
        bisMonat: 3, ergebnis: 1234.56, nichtAbziehbareGewst: 100.44,
        quelle: 'Testauswertung', bankVergleich: 987.65,
      } },
    }
    const html = renderToStaticMarkup(<Jahresendrechner />)
    const gewinn = html.split('<label>Gewinn bisher')[1].split('</div>')[0]
    expect(gewinn).toContain(`<small>Januar bis März laut Kanzlei: ${euro(1335)} (Kontoauszug: ${euro(987.65)})</small>`)
    daten.ist.gewinnBisher.kanzlei = null
    expect(renderToStaticMarkup(<Jahresendrechner />)).not.toContain('laut Kanzlei:')
    delete daten.ist.gewinnBisher.kanzlei
    expect(renderToStaticMarkup(<Jahresendrechner />)).not.toContain('laut Kanzlei:')
  })
})

describe('Ansicht nach Vorlage', () => {
  it('beginnt mit Diagramm und Kennzahlen und enthält keinen eigenen Seitentitel', () => {
    const html = renderToStaticMarkup(<Jahresendrechner />)
    expect(html).not.toMatch(/<h[12][^>]*>Jahresendrechner/)
    expect(html).not.toContain('<h2>Liquidität')
    expect(html).toContain('Vergütung an Angehörige (Lizenzgebühren)')
    const bereiche = ['class="band"', 'class="regler"', 'class="empf"', 'class="grundlagen"', 'class="fakten"'].map(klasse => html.indexOf(klasse))
    expect(bereiche.every(i => i >= 0)).toBe(true)
    expect(bereiche).toEqual([...bereiche].sort((a, b) => a - b))
    expect(html).toContain('viewBox="0 0 720 262" width="100%"')
    expect(html).not.toContain('preserveAspectRatio="none"')
    expect(html).toContain('Firma frei, Puffer, Angehörige netto')
    expect(html).not.toContain('Als Vergleich merken')
    expect(html).toContain('role="status"')
    expect(html).toContain('@container (max-width:960px)')
    expect(html).not.toMatch(/var\(--(?:bg|surface|text2?|primary|border)\)/)
    expect(html.match(/class="kpi"/g)).toHaveLength(4)
  })
  it('zeigt bei abgewählter Lizenz keine Steuerwirkung und bewahrt den Betrag', () => {
    daten.plan = { ...grundwerte(2026), gewinnOhneEntscheidungen: 80000, hebesatz: 400,
      familienLizenz: { betragJahr: 6000.25, empfaengerUebrigesZvE: 20000 },
    }
    const aktiv = renderToStaticMarkup(<Jahresendrechner />)
    expect(aktiv).toContain(`Steuer ${euro(rechne(eingaben(daten.plan)).wirkung.familienLizenz)}`)
    daten.plan.lizenzAktiv = false
    const html = renderToStaticMarkup(<Jahresendrechner />)
    const zeile = html.split('<div class="rz aus">')[1].split('</div>')[0]
    expect(zeile).toContain('value="6000"')
    expect(zeile).toContain('<span class="w"></span>')
    expect(zeile).not.toContain('checked=""')
    expect(rechne(eingaben(daten.plan)).wirkung.familienLizenz).toBe(0)
    expect(daten.plan.familienLizenz.betragJahr).toBe(6000.25)
  })
  it('startet mit drei Linien und bietet den gemerkten Vergleich ausgeschaltet an', () => {
    daten.plan = { ...grundwerte(2026), vergleich: grundwerte(2026) }
    const html = renderToStaticMarkup(<Jahresendrechner />)
    const chips = html.split('aria-label="Linien ein- und ausblenden"')[1].split('</div>')[0]
    expect(chips.match(/aria-pressed="true"/g)).toHaveLength(3)
    expect(chips.match(/aria-pressed="false"/g)).toHaveLength(3)
    expect(chips).toContain('Gemerkter Vergleich')
    expect(html).toContain('so viel wie der Vergleich')
  })
  it('zeigt Pflichtpositionen mit Januarwirkung und begrenzt neue Positionen auf 200', () => {
    daten.plan = { ...grundwerte(2026), positionen: Array.from({ length: 200 }, (_, i) => ({
      id: String(i), name: 'Testposition', betrag: 1000, art: 'ausgabe', pflicht: true, an: false, wann: 'jetzt',
    })) }
    const html = renderToStaticMarkup(<Jahresendrechner />)
    expect(html).toContain('class="rz pz pflicht aus"')
    expect(html).toContain('Pflicht: Januar')
    expect(html).toContain('class="neu-knopf" disabled="">+ Position hinzufügen')
    expect(html).toContain('Testposition ist eine Pflichtzahlung: sie entfällt nicht')
    expect(html).toContain('>Dez.</button>')
    expect(html).toContain('>2027</button>')
  })
})
