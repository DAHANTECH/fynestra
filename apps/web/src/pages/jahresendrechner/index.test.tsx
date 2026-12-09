import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import type { JahresendIst } from '@/lib/api/jahresendrechner'
import Jahresendrechner from './index'

const daten = vi.hoisted(() => ({ ist: undefined as JahresendIst | undefined }))
vi.mock('@/app/layout/AppShell', () => ({ useSidebarControl: () => ({ setCollapsed: vi.fn() }) }))
vi.mock('@/app/store/appStore', () => ({ useAppStore: () => 2026 }))
vi.mock('@tanstack/react-query', () => ({ useQueryClient: () => ({ setQueryData: vi.fn() }) }))
vi.mock('./Diagramm', () => ({ Diagramm: () => null }))
vi.mock('@/lib/api/client', () => ({ isDemo: false }))
vi.mock('@/lib/api/jahresendrechner', () => ({
  useJahresendPlan: () => ({ data: null, isPending: false, isError: false }),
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
    const ruhig = html.split('<label>Überschuss ohne großen Launch / Monat')[1].split('</div>')[0]
    expect(ruhig).toContain('value="0"')
    expect(ruhig).toContain('Ist-Referenz: 4.000')
    expect(ruhig).toContain('enthält Fixkosten und Vergütung bereits; beim Übernehmen diese Felder nicht doppelt zählen')
    expect(ruhig).toContain('Testquelle')
    expect(ruhig).toContain('>übernehmen</button>')
    expect(ruhig).not.toContain('min="0"')
    expect(html).toContain('min="-10000"')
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
