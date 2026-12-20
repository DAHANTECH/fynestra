import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest'
import { buildInvoiceBody, buildEntwurfBody, steuerfallAusVatBasis, canCreateInvoice, composeInvoiceNotes, netPriceFromInput, summarizeDraft, aufNullSatz, zurueckZuInland, INLAND_SAETZE, fmtEinzelpreis, zeilenBrutto } from './invoiceCreateView'

import { apiClient } from '@/lib/api/client'
import { istEigeneNummer, finalisiereEntwurf, ladeVersandEntwurf, invalidiereEigeneRechnungen, eigeneRechnungPdfUrl, eigeneRechnungXmlUrl } from '@/lib/api/eigeneRechnungen'

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })

describe('invoiceCreateView', () => {
  it('konvertiert Brutto-Preise in Netto-Positionen', () => {
    expect(netPriceFromInput(119, 0.19, 'brutto')).toBe(100)
    expect(netPriceFromInput(107, 0.07, 'brutto')).toBe(100)
  })

  it('summiert Draft-Positionen in beiden Preis-Modi konsistent', () => {
    const positions = [{ description: 'Beratung', quantity: 2, unit_price: 119, ust_rate: 0.19 }]
    expect(summarizeDraft(positions, 'brutto')).toEqual({ netto: 200, ust: 38, brutto: 238 })
    expect(summarizeDraft(positions, 'netto')).toEqual({ netto: 238, ust: 45.22, brutto: 283.22 })
  })

  it('zeigt vor dem Speichern dieselben Summen, die der Server aus dem Request rechnet', () => {
    // Server: Preis 9,99/1,19 auf 4 Stellen = 8,3950; Zeile 839,50; USt je Satz 159,51 (Codex Runde 2).
    const positions = [{ description: 'Artikel', quantity: 100, unit_price: 9.99, ust_rate: 0.19 }]
    const body = buildEntwurfBody({ customerId: 'c1', steuerfall: 'inland', leistungsdatum: '', title: '', notes: '',
      zahlungszielTage: 14, positions, mode: 'brutto' })
    expect(body.positionen[0].unit_price_netto).toBe(8.395)
    expect(summarizeDraft(positions, 'brutto')).toEqual({ netto: 839.5, ust: 159.51, brutto: 999.01 })
  })

  it('rechnet Umsatzsteuer je Satz auf die Gruppensumme und rundet kaufmännisch', () => {
    // Je Position 0,02 * 19 % = 0,0038 -> 0,00; je Satz 0,10 * 19 % = 0,019 -> 0,02 (Server rechnet je Satz).
    const fuenf = [1, 2, 3, 4, 5].map(() => ({ description: 'x', quantity: 1, unit_price: 0.02, ust_rate: 0.19 }))
    expect(summarizeDraft(fuenf, 'netto')).toEqual({ netto: 0.1, ust: 0.02, brutto: 0.12 })
    // 0,125 netto -> Zeile 0,13 (Half-up wie Decimal ROUND_HALF_UP, nicht Banker-Rundung 0,12).
    expect(summarizeDraft([{ description: 'x', quantity: 1, unit_price: 0.125, ust_rate: 0 }], 'netto'))
      .toEqual({ netto: 0.13, ust: 0, brutto: 0.13 })
    const gemischt = [
      { description: 'a', quantity: 3, unit_price: 0.07, ust_rate: 0.19 },
      { description: 'b', quantity: 1, unit_price: 10, ust_rate: 0.07 },
    ]
    expect(summarizeDraft(gemischt, 'netto')).toEqual({ netto: 10.21, ust: 0.74, brutto: 10.95 })
  })

  it('baut den API-Body ohne leere optionale Felder', () => {
    const body = buildInvoiceBody({
      customerId: 'c1',
      date: '2026-06-10',
      invoiceNumber: '',
      title: ' Rechnung ',
      notes: '',
      mode: 'brutto',
      positions: [{ description: ' Leistung ', quantity: 1, unit_price: 119, ust_rate: 0.19 }],
    })
    expect(body.invoice_number).toBeUndefined()
    expect(body.description).toBe('Rechnung')
    expect(body.notes).toBeUndefined()
    expect(body.positions[0]).toEqual({
      description: 'Leistung',
      quantity: 1,
      unit_price_netto: 100,
      ust_rate: 0.19,
    })
  })

  it('trennt Zahlungsbedingung und Nachbemerkung mit einem Absatz', () => {
    expect(composeInvoiceNotes(' Zahlbar sofort ', ' Danke ')).toBe('Zahlbar sofort\n\nDanke')
    expect(composeInvoiceNotes('Zahlbar sofort', 'Danke', 'Steuerhinweis')).toBe('Zahlbar sofort\n\nSteuerhinweis\n\nDanke')
    expect(composeInvoiceNotes('', 'Danke')).toBe('Danke')
    expect(composeInvoiceNotes('Zahlbar sofort', '')).toBe('Zahlbar sofort')
  })
})


describe('Eigene Rechnungen', () => {
  it.each([
    ['de-domestic', 'inland'], ['eu-b2b-reverse-charge', 'igl'],
    ['third-country-export', 'ausfuhr'], ['eu-b2c-destination', 'inland'],
  ])('belegt %s mit %s vor', (basis, expected) => {
    expect(steuerfallAusVatBasis(basis)).toBe(expected)
  })

  it.each([
    ['FYR-2026-000001', true], ['FYR-ST-2026-000001', true],
    ['RE-2026-001', false], ['XFYR-001', false], ['', false], [null, false], [undefined, false],
  ])('erkennt eigene Nummern: %s', (nummer, expected) => {
    expect(istEigeneNummer(nummer)).toBe(expected)
  })

  const args = {
    customerId: 'beispiel-kunde', steuerfall: 'inland' as const, leistungsdatum: '2026-12-01',
    title: ' Beratung ', notes: ' Danke ', zahlungszielTage: 14, mode: 'brutto' as const,
    positions: [{ description: ' Leistung ', quantity: 2, einheit: ' Std. ', unit_price: 119, ust_rate: 0.19 }],
  }
  it('baut einen Entwurf mit Nettopreisen, Leistungsdatum, Einheit und unvermischt gesetzter Notiz', () => {
    expect(buildEntwurfBody(args)).toEqual({
      customer_id: 'beispiel-kunde', steuerfall: 'inland', leistungsdatum: '2026-12-01',
      titel: 'Beratung', notiz: 'Danke', zahlungsziel_tage: 14,
      positionen: [{ description: 'Leistung', quantity: 2, einheit: 'Std.', unit_price_netto: 100, ust_rate: 0.19 }],
    })
  })
  it.each(['igl', 'ausfuhr', 'reverse_charge'] as const)('erzwingt bei %s null Prozent und erhält den Nettopreis', steuerfall => {
    const body = buildEntwurfBody({ ...args, steuerfall })
    expect(body.positionen[0]).toMatchObject({ unit_price_netto: 100, ust_rate: 0 })
    expect(args.positions[0].ust_rate).toBe(0.19)
  })
  it('erhält gemischte Inlandssteuersätze und Nettoeingaben', () => {
    const body = buildEntwurfBody({ ...args, mode: 'netto', positions: [0, 0.07, 0.19].map(ust_rate => ({ ...args.positions[0], ust_rate })) })
    expect(body.positionen.map(p => p.ust_rate)).toEqual([0, 0.07, 0.19])
    expect(body.positionen.map(p => p.unit_price_netto)).toEqual([119, 119, 119])
  })
  it('verwendet für freie Positionen die Backend-Standardeinheit und leert optionale Felder beim Bearbeiten', () => {
    const body = buildEntwurfBody({ ...args, title: ' ', notes: '', leistungsdatum: '', positions: [{ ...args.positions[0], einheit: undefined }] })
    expect(body).toMatchObject({ titel: null, notiz: null, leistungsdatum: null })
    expect(body.positionen[0].einheit).toBe('Stk.')
  })
  it('weist nicht unterstützte Inlandssteuersätze zurück', () => {
    expect(() => buildEntwurfBody({ ...args, positions: [{ ...args.positions[0], ust_rate: 0.2 }] })).toThrow('Ungültiger Umsatzsteuersatz.')
  })
  it('verlangt Kunde, Leistungsdatum und mindestens eine gültige Position', () => {
    const input = { customerId: 'beispiel-kunde', date: '2026-12-01', positions: args.positions }
    expect(canCreateInvoice(input)).toBe(true)
    expect(canCreateInvoice({ ...input, customerId: '' })).toBe(false)
    expect(canCreateInvoice({ ...input, date: '' })).toBe(false)
    expect(canCreateInvoice({ ...input, positions: [] })).toBe(false)
    expect(canCreateInvoice({ ...input, positions: [{ ...args.positions[0], quantity: 0 }] })).toBe(false)
  })
  it('erhält die Befundliste der 422-Antwort beim Finalisieren', async () => {
    const response = vi.spyOn(apiClient, 'response').mockResolvedValue(new Response(JSON.stringify({ detail: ['Adresse fehlt.', 'Leistungsdatum fehlt.'] }), { status: 422 }))
    await expect(finalisiereEntwurf('entwurf-1')).rejects.toMatchObject({ status: 422, befunde: ['Adresse fehlt.', 'Leistungsdatum fehlt.'] })
    expect(response).toHaveBeenCalledWith('/eigene-rechnungen/entwuerfe/entwurf-1/finalisieren', expect.objectContaining({ method: 'POST' }))
  })
  it('gibt die finale Rechnung samt Hinweis zurück', async () => {
    const result = { rechnung: { id: 'rechnung-1', nummer: 'FYR-2026-000001' }, hinweis: 'Export ausstehend.' }
    vi.spyOn(apiClient, 'response').mockResolvedValue(new Response(JSON.stringify(result), { status: 201 }))
    await expect(finalisiereEntwurf('entwurf-1')).resolves.toEqual(result)
  })
  it('lädt den Versand-Entwurf mit eigenem Body und übernimmt den PDF-Hash aus dem Header', async () => {
    const body = { an: 'beispiel@example.org', betreff: 'Rechnung', text: 'Guten Tag' }
    const response = vi.spyOn(apiClient, 'response').mockResolvedValue(new Response('Beispiel-EML', { headers: { 'X-PDF-SHA256': 'beispiel-hash' } }))
    const result = await ladeVersandEntwurf('rechnung-1', body)
    expect(await result.blob.text()).toBe('Beispiel-EML')
    expect(result.pdfSha256).toBe('beispiel-hash')
    expect(response).toHaveBeenCalledWith('/eigene-rechnungen/rechnung-1/versand-entwurf.eml', expect.objectContaining({ method: 'POST', body: JSON.stringify(body) }))
  })
  it('behandelt eine abgelehnte Versanddatei als Fehler', async () => {
    vi.spyOn(apiClient, 'response').mockResolvedValue(new Response(JSON.stringify({ detail: 'Adresse ungültig.' }), { status: 422 }))
    await expect(ladeVersandEntwurf('rechnung-1', { an: '', betreff: '', text: '' })).rejects.toMatchObject({ befunde: ['Adresse ungültig.'] })
  })
  it('invalidiert Rechnungen und alle betroffenen Steuersichten nach Abschluss oder Storno', () => {
    const invalidateQueries = vi.fn().mockResolvedValue(undefined)
    invalidiereEigeneRechnungen({ invalidateQueries })
    expect(invalidateQueries.mock.calls.map(([filter]) => filter.queryKey[0]).sort()).toEqual([
      'invoices', 'eigene-rechnungen', 'customers', 'belegliste', 'vat-ledger', 'finance-cockpit',
      'tax-classification', 'steuerpaket-preview', 'einnahmen-klaerung',
    ].sort())
  })
  it('verwendet eigene Dateirouten mit genau einem API-Prefix', () => {
    expect(eigeneRechnungPdfUrl('rechnung-1')).toBe('/api/eigene-rechnungen/rechnung-1/pdf')
    expect(eigeneRechnungXmlUrl('rechnung-1')).toBe('/api/eigene-rechnungen/rechnung-1/zugferd.xml')
  })
})


// Wie bei den bestehenden Interaktionstests: echte Ereignisfunktionen ohne Browser ausführen.
const ui = vi.hoisted(() => ({
  slots: [] as unknown[], index: 0, effects: [] as (() => void)[], changed: false,
}))
vi.mock('react', async original => ({
  ...await original<typeof import('react')>(),
  useState: (initial: unknown) => {
    const i = ui.index++
    if (!(i in ui.slots)) ui.slots[i] = typeof initial === 'function' ? initial() : initial
    return [ui.slots[i], (value: unknown) => {
      const next = typeof value === 'function' ? value(ui.slots[i]) : value
      if (!Object.is(next, ui.slots[i])) ui.changed = true
      ui.slots[i] = next
    }]
  },
  useRef: (initial: unknown) => {
    const i = ui.index++
    return ui.slots[i] ??= { current: initial }
  },
  useMemo: (fn: () => unknown) => fn(),
  useEffect: (fn: () => void, deps: unknown[]) => {
    const i = ui.index++
    const before = ui.slots[i] as unknown[] | undefined
    if (!before || deps.some((value, j) => !Object.is(value, before[j]))) {
      ui.slots[i] = deps
      ui.effects.push(fn)
    }
  },
}))
vi.mock('@tanstack/react-query', async original => ({ ...await original<typeof import('@tanstack/react-query')>() }))
vi.mock('react-router-dom', () => ({ useNavigate: () => vi.fn() }))
import type { ReactElement } from 'react'
import * as eigeneApi from '@/lib/api/eigeneRechnungen'
import * as kundenApi from '@/lib/api/customers'
import * as invoiceApi from '@/lib/api/invoices'
import * as queryApi from '@tanstack/react-query'
import InvoiceCreatePage from './index'
import { InvoiceList } from '../revenue/InvoiceList'
vi.mock('@/app/store/appStore', () => ({ useAppStore: () => ({ selectedYear: 2026, setYear: vi.fn() }) }))

// Die Props werden hier absichtlich generisch gelesen, damit native und eigene Knöpfe prüfbar sind.
type UiElement = ReactElement<Record<string, any>>
function elements(value: unknown): UiElement[] {
  if (Array.isArray(value)) return value.flatMap(elements)
  if (!value || typeof value !== 'object' || !('props' in value)) return []
  const element = value as UiElement
  return [element, ...elements(element.props.children)]
}
function textOf(value: unknown): string {
  if (typeof value === 'string' || typeof value === 'number') return String(value)
  if (Array.isArray(value)) return value.map(textOf).join('')
  if (value && typeof value === 'object' && 'props' in value) return textOf((value as UiElement).props.children)
  return ''
}
function view(component: () => ReactElement = InvoiceCreatePage) {
  let tree: UiElement
  let attempts = 0
  do {
    ui.index = 0; ui.changed = false; ui.effects = []
    tree = component() as UiElement
    ui.effects.forEach(effect => effect())
    if (++attempts > 10) throw new Error('Komponente stabilisiert sich nicht.')
  } while (ui.changed)
  return tree
}
function button(label: string) {
  const element = elements(view()).find(e => typeof e.props.onClick === 'function' && textOf(e).trim() === label)
  if (!element) throw new Error(`Knopf fehlt: ${label}`)
  return element
}
function field(id: string) { return elements(view()).find(e => e.props.id === id)! }
async function click(label: string) {
  button(label).props.onClick()
  await new Promise(resolve => setTimeout(resolve, 0))
}

describe('Entwurfsablauf der Komponente', () => {
  const customer = { id: 'kunde-1', name: 'Beispiel GmbH', display_name: 'Beispiel GmbH', land: 'DE', strasse: 'Beispielstraße 1', plz: '12345', ort: 'Beispielstadt', ust_idnr: null }
  const saved: eigeneApi.Rechnungsentwurf = {
    id: 'entwurf-1', customer_id: customer.id, customer_name: customer.name,
    steuerfall: 'inland', leistungsdatum: '2026-12-01', titel: 'Beratung', notiz: 'Danke', zahlungsziel_tage: 14,
    positionen: [{ description: 'Beratung', quantity: 1, einheit: 'Std.', unit_price_netto: 100, ust_rate: 0.19 }],
    netto: 100, ust: 19, brutto: 119, befunde: [], updated_at: '2026-12-01 10:00:00',
  }
  const save = vi.fn(), finalize = vi.fn(), remove = vi.fn()
  beforeEach(() => {
    ui.slots = []; ui.index = 0; ui.effects = []; ui.changed = false
    save.mockReset().mockResolvedValue(saved)
    finalize.mockReset()
    remove.mockReset().mockResolvedValue(undefined)
    vi.spyOn(queryApi, 'useQueryClient').mockReturnValue({ invalidateQueries: vi.fn(), setQueryData: vi.fn() } as never)
    vi.spyOn(kundenApi, 'useCustomersQuery').mockReturnValue({ data: [customer] } as never)
    vi.spyOn(kundenApi, 'useCustomerQuery').mockImplementation(id => ({ data: id ? customer : undefined }) as never)
    vi.spyOn(kundenApi, 'patchCustomer').mockResolvedValue(customer as never)
    vi.spyOn(invoiceApi, 'useInvoiceProductsQuery').mockReturnValue({ data: [] } as never)
    vi.spyOn(eigeneApi, 'useSteuerfaelleQuery').mockReturnValue({ data: [
      { id: 'inland', label: 'Inland', hinweis: null, gesperrt: false },
      { id: 'igl', label: 'EU-Lieferung', hinweis: 'Steuerfreie Lieferung.', gesperrt: false },
      { id: 'reverse_charge', label: 'Reverse Charge', hinweis: 'Export aktiv.', gesperrt: true },
    ] } as never)
    vi.spyOn(eigeneApi, 'useEntwuerfeQuery').mockReturnValue({ data: [saved] } as never)
    vi.spyOn(eigeneApi, 'ladeEntwurf').mockResolvedValue(saved)
    vi.spyOn(eigeneApi, 'useSpeichereEntwurf').mockReturnValue({ mutateAsync: save } as never)
    vi.spyOn(eigeneApi, 'useFinalisiereEntwurf').mockReturnValue({ mutateAsync: finalize } as never)
    vi.spyOn(eigeneApi, 'useLoescheEntwurf').mockReturnValue({ mutateAsync: remove } as never)
    vi.spyOn(eigeneApi, 'useVersandVorgabenQuery').mockReturnValue({ data: undefined } as never)
  })
  it('öffnet einen Entwurf netto und aktualisiert seine ID auch nach Bearbeiten erneut', async () => {
    await click('Öffnen')
    expect(field('leistungsdatum').props.value).toBe('2026-12-01')
    expect(field('zahlungsziel').props.value).toBe(14)
    await click('Entwurf speichern')
    expect(save.mock.calls[0][0]).toMatchObject({ id: 'entwurf-1', body: { steuerfall: 'inland', positionen: [{ unit_price_netto: 100, einheit: 'Std.' }] } })
    expect(textOf(view())).toContain('Brutto: 119,00')
    await click('Bearbeiten')
    await click('Entwurf speichern')
    expect(save.mock.calls[1][0].id).toBe('entwurf-1')
  })
  it('zeigt Serverbefunde und sperrt ausschließlich die Finalisierung', async () => {
    save.mockResolvedValue({ ...saved, netto: 321, ust: 0, brutto: 321, befunde: ['Adresse fehlt.'] })
    await click('Öffnen')
    await click('Entwurf speichern')
    expect(textOf(view())).toContain('Brutto: 321,00')
    expect(button('Finalisieren').props.disabled).toBe(true)
    expect(button('Finalisieren').props.title).toBe('Adresse fehlt.')
    expect(button('Bearbeiten').props.disabled).toBe(false)
  })
  it('zeigt 422-Befunde als einzelne Listeneinträge und bleibt im Entwurf', async () => {
    finalize.mockRejectedValue(new eigeneApi.Rechnungsfehler(422, ['Adresse fehlt.', 'Profil fehlt.']))
    await click('Öffnen'); await click('Entwurf speichern'); await click('Finalisieren')
    expect(elements(view()).filter(e => e.type === 'li').map(textOf)).toEqual(['Adresse fehlt.', 'Profil fehlt.'])
    expect(button('Bearbeiten')).toBeDefined()
  })
  it('wechselt nach Finalisierung zu eigenen Dateilinks und Versandfeldern', async () => {
    finalize.mockResolvedValue({ rechnung: { id: 'rechnung-1', nummer: 'FYR-2026-000001' }, hinweis: 'Export ausstehend.' })
    vi.spyOn(eigeneApi, 'useVersandVorgabenQuery').mockReturnValue({ data: { an: 'beispiel@example.org', betreff: 'Rechnung', text: 'Guten Tag', dateiname: 'Beispiel.pdf' } } as never)
    await click('Öffnen'); await click('Entwurf speichern'); await click('Finalisieren')
    expect(textOf(view())).toContain('FYR-2026-000001')
    expect(textOf(view())).toContain('Export ausstehend.')
    expect(elements(view()).filter(e => e.type === 'a').map(e => e.props.href)).toEqual(['/api/eigene-rechnungen/rechnung-1/pdf', '/api/eigene-rechnungen/rechnung-1/zugferd.xml'])
    expect(elements(view()).find(e => e.props.type === 'email')?.props.value).toBe('beispiel@example.org')
  })
  it('zeigt nach dem Versanddownload den Header-Hash und lädt ausschließlich eine EML-Datei', async () => {
    finalize.mockResolvedValue({ rechnung: { id: 'rechnung-1', nummer: 'FYR-2026-000001' }, hinweis: null })
    vi.spyOn(eigeneApi, 'useVersandVorgabenQuery').mockReturnValue({ data: { an: 'beispiel@example.org', betreff: 'Rechnung', text: 'Guten Tag', dateiname: 'Beispiel.pdf' } } as never)
    const download = vi.spyOn(eigeneApi, 'ladeVersandEntwurf').mockResolvedValue({ blob: new Blob(['Beispiel']), pdfSha256: 'hash-aus-header' })
    const anchor = { href: '', download: '', click: vi.fn(), remove: vi.fn() }
    vi.stubGlobal('document', { createElement: () => anchor, body: { appendChild: vi.fn() } })
    await click('Öffnen'); await click('Entwurf speichern'); await click('Finalisieren')
    elements(view()).find(e => e.type === 'form')!.props.onSubmit({ preventDefault: vi.fn() })
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(download).toHaveBeenCalledWith('rechnung-1', { an: 'beispiel@example.org', betreff: 'Rechnung', text: 'Guten Tag' })
    expect(anchor.download).toBe('FYR-2026-000001.eml')
    expect(anchor.click).toHaveBeenCalledTimes(1)
    expect(textOf(view())).toContain('PDF SHA-256: hash-aus-header')
  })
  it('legt nach einem Speicherfehler den bereits angelegten Kunden nicht erneut an', async () => {
    const create = vi.spyOn(kundenApi, 'createCustomer').mockResolvedValue(customer as never)
    await click('Öffnen'); await click('Neu')
    elements(view()).find(e => e.props.placeholder === 'Name oder Firma')!.props.onChange({ target: { value: 'Beispiel GmbH' } })
    save.mockRejectedValueOnce(new Error('Speichern fehlgeschlagen.')).mockResolvedValueOnce(saved)
    await click('Entwurf speichern')
    expect(textOf(view())).toContain('Speichern fehlgeschlagen.')
    await click('Entwurf speichern')
    expect(create).toHaveBeenCalledTimes(1)
    expect(save).toHaveBeenCalledTimes(2)
  })
  it('übernimmt manuelle Steuerfälle und setzt Positionen auf null Prozent', async () => {
    await click('Öffnen')
    field('steuerfall').props.onChange({ target: { value: 'igl' } })
    await click('Entwurf speichern')
    expect(save.mock.calls[0][0].body).toMatchObject({ steuerfall: 'igl', positionen: [{ ust_rate: 0, unit_price_netto: 100 }] })
  })
  it('deaktiviert gesperrte Steuerfälle mit Begründung', () => {
    const option = elements(view()).find(e => e.type === 'option' && e.props.value === 'reverse_charge')!
    expect(option.props.disabled).toBe(true)
    expect(option.props.title).toBe('Export aktiv.')
  })
  it('verhindert doppelte Speicheranfragen während einer laufenden Anfrage', async () => {
    await click('Öffnen')
    let complete!: (value: eigeneApi.Rechnungsentwurf) => void
    save.mockImplementation(() => new Promise(resolve => { complete = resolve }))
    const handler = button('Entwurf speichern').props.onClick
    handler(); handler()
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(save).toHaveBeenCalledTimes(1)
    complete(saved)
    await new Promise(resolve => setTimeout(resolve, 0))
  })
  it('löscht einen geöffneten Entwurf und speichert danach einen neuen', async () => {
    await click('Öffnen'); await click('Löschen'); await click('Entwurf speichern')
    expect(remove).toHaveBeenCalledWith('entwurf-1')
    expect(save.mock.calls[0][0].id).toBeUndefined()
  })
})


describe('Eigene Rechnungen in der Rechnungsliste', () => {
  const own = { id: 'eigene-1', invoice_number: 'FYR-2026-000001', customer_id: 'kunde-1', customer_name: 'Beispiel GmbH', date: '2026-12-01', brutto: 119, is_cancelled: false, payment_status: 'open' }
  const old = { ...own, id: 'alte-1', invoice_number: 'RE-2026-001' }
  const storno = vi.fn(), cancel = vi.fn(), remove = vi.fn()
  beforeEach(() => {
    vi.spyOn(eigeneApi, 'useEigeneRechnungenQuery').mockReturnValue({ data: [] } as never)
    ui.slots = []; ui.index = 0; ui.effects = []; ui.changed = false
    storno.mockReset().mockResolvedValue({ rechnung: { id: 'storno-1' }, hinweis: null })
    cancel.mockReset(); remove.mockReset()
    vi.spyOn(invoiceApi, 'useInvoicesQuery').mockReturnValue({ data: [own, old] } as never)
    vi.spyOn(invoiceApi, 'useInvoiceDetailQuery').mockReturnValue({ data: undefined } as never)
    vi.spyOn(invoiceApi, 'useCancelInvoice').mockReturnValue({ mutateAsync: cancel } as never)
    vi.spyOn(invoiceApi, 'useDeleteInvoice').mockReturnValue({ mutateAsync: remove } as never)
    vi.spyOn(eigeneApi, 'useStorniereEigeneRechnung').mockReturnValue({ mutateAsync: storno } as never)
  })
  function listElements() { return elements(view(InvoiceList)) }
  it('bietet Bearbeiten und Löschen nur für alte Rechnungen und getrennte PDF-Routen an', () => {
    const all = listElements()
    expect(all.filter(e => e.props.title === 'Rechnung bearbeiten')).toHaveLength(1)
    expect(all.filter(e => e.props.title === 'Rechnung komplett löschen')).toHaveLength(1)
    expect(all.filter(e => e.props.title === 'Rechnung stornieren')).toHaveLength(1)
    expect(all.filter(e => e.props.title === 'Stornorechnung')).toHaveLength(1)
    expect(all.filter(e => e.props.title === 'PDF öffnen').map(e => e.props.href)).toEqual(['/api/eigene-rechnungen/eigene-1/pdf', '/api/invoices/alte-1/pdf'])
    expect(all.filter(e => typeof e.type === 'function' && e.props.currentStatus === 'open')).toHaveLength(2)
  })
  it('sperrt bei gemischter Auswahl auch den Löschhandler selbst', async () => {
    listElements().find(e => e.props['aria-label'] === 'Alle sichtbaren Rechnungen auswählen')!.props.onChange({ target: { checked: true } })
    const deletion = listElements().find(e => e.type === 'button' && textOf(e).trim() === 'Löschen')!
    expect(deletion.props.disabled).toBe(true)
    await deletion.props.onClick()
    expect(remove).not.toHaveBeenCalled()
  })
  it('erstellt Storno erst nach Bestätigung im vorhandenen Dialog über die eigene API', async () => {
    listElements().find(e => e.props.title === 'Stornorechnung')!.props.onClick()
    expect(storno).not.toHaveBeenCalled()
    expect(textOf(view(InvoiceList))).toContain('Eine eigene Stornorechnung mit neuer Nummer')
    listElements().find(e => e.type === 'button' && textOf(e) === 'Stornorechnung erstellen')!.props.onClick()
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(storno).toHaveBeenCalledWith('eigene-1')
    expect(cancel).not.toHaveBeenCalled()
  })
  it('zeigt einen Stornokonflikt im Dialog statt den alten Storno-Endpunkt aufzurufen', async () => {
    storno.mockRejectedValue(new eigeneApi.Rechnungsfehler(409, ['Bereits storniert.']))
    listElements().find(e => e.props.title === 'Stornorechnung')!.props.onClick()
    listElements().find(e => e.type === 'button' && textOf(e) === 'Stornorechnung erstellen')!.props.onClick()
    await new Promise(resolve => setTimeout(resolve, 0))
    expect(listElements().find(e => e.props.role === 'alert')?.props.children).toBe('Bereits storniert.')
    expect(cancel).not.toHaveBeenCalled()
  })
})

describe('Entwurf: Einzelpreis mit vier Nachkommastellen', () => {
  it('behält 0,0125 im Nettomodus und rechnet Brutto auf vier Stellen zurück', () => {
    const basis = { customerId: 'k1', steuerfall: 'inland' as const, leistungsdatum: '2026-12-18', title: '', notes: '', zahlungszielTage: 14 }
    const netto = buildEntwurfBody({ ...basis, mode: 'netto', positions: [{ description: 'Kleinteil', quantity: 1000, unit_price: 0.0125, ust_rate: 0.19 }] })
    expect(netto.positionen[0].unit_price_netto).toBe(0.0125)
    const brutto = buildEntwurfBody({ ...basis, mode: 'brutto', positions: [{ description: 'Teil', quantity: 1, unit_price: 10, ust_rate: 0.19 }] })
    expect(brutto.positionen[0].unit_price_netto).toBe(8.4034)
  })
})

describe('Steuerfallwechsel', () => {
  const start = [
    { description: 'a', quantity: 1, unit_price: 9.99, ust_rate: 0.19 },
    { description: 'b', quantity: 2, unit_price: 10.7, ust_rate: 0.07 },
  ]

  it('stellt beim Rückwechsel zu Inland Sätze und unveränderte Preise exakt wieder her', () => {
    const igl = aufNullSatz(start, 'brutto')
    expect(igl.map(p => [p.ust_rate, p.unit_price])).toEqual([[0, 8.395], [0, 10]])
    expect(zurueckZuInland(aufNullSatz(igl, 'brutto'), 'brutto')).toEqual(start)  // igL -> Ausfuhr -> Inland
  })

  it('behält die Zuordnung nach dem Löschen einer Position (Codex Runde 4)', () => {
    const ohneA = aufNullSatz(start, 'brutto').slice(1)
    expect(zurueckZuInland(ohneA, 'brutto')).toEqual([start[1]])
  })

  it('rechnet nach Moduswechsel aus netto um (Codex Runde 4)', () => {
    const igl = aufNullSatz([{ description: 'a', quantity: 1, unit_price: 119, ust_rate: 0.19 }], 'brutto')
    expect(zurueckZuInland(igl, 'netto')).toEqual([{ description: 'a', quantity: 1, unit_price: 100, ust_rate: 0.19 }])
    expect(zurueckZuInland(igl, 'brutto')[0].unit_price).toBe(119)
  })

  it('rechnet geänderte Preise um und nimmt ohne Gedächtnis 19 %', () => {
    const igl = [{ description: 'a', quantity: 1, unit_price: 100, ust_rate: 0 }]
    expect(zurueckZuInland(igl, 'brutto')).toEqual([{ ...igl[0], ust_rate: 0.19, unit_price: 119 }])
    const geaendert = aufNullSatz([{ description: 'a', quantity: 1, unit_price: 5, ust_rate: 0.07 }], 'netto')
      .map(p => ({ ...p, unit_price: 100 }))
    expect(zurueckZuInland(geaendert, 'netto')).toEqual([{ description: 'a', quantity: 1, unit_price: 100, ust_rate: 0.07 }])
    const inland = [{ description: 'a', quantity: 1, unit_price: 1, ust_rate: 0.07 }]
    expect(zurueckZuInland(inland, 'brutto')).toBe(inland)
    expect(INLAND_SAETZE).toEqual([0.07, 0.19])
  })
})

describe('fmtEinzelpreis', () => {
  it('zeigt die gespeicherte Genauigkeit bis vier Stellen (Codex Runde 7)', () => {
    expect(fmtEinzelpreis(0.0125)).toBe('0,0125 €')
    expect(fmtEinzelpreis(8.395)).toBe('8,395 €')
    expect(fmtEinzelpreis(1004.2)).toBe('1.004,20 €')
  })
})

describe('zeilenBrutto', () => {
  it('verteilt die Gruppensteuer wie der Server, Zeilen ergeben den Gesamtbetrag (Codex Runde 13)', () => {
    const fuenf = Array.from({ length: 5 }, () => ({ description: 'x', quantity: 1, unit_price: 10.03, ust_rate: 0.19 }))
    expect(zeilenBrutto(fuenf, 'netto')).toEqual([11.93, 11.93, 11.94, 11.94, 11.94])
    expect(summarizeDraft(fuenf, 'netto').brutto).toBe(59.68)
    // Gleichstand mathematisch gleicher Reste nach Positionsindex (Codex Runde 14, Server: 5,98/9,56).
    const staffel = [4.03, 5.03, 6.03, 7.03, 8.03].map(preis => ({ description: 'x', quantity: 1, unit_price: preis, ust_rate: 0.19 }))
    expect(zeilenBrutto(staffel, 'netto')).toEqual([4.79, 5.98, 7.18, 8.37, 9.56])  // = zeilen_ust auf dem Server
    const gemischt = [
      ...Array.from({ length: 5 }, () => ({ description: 'a', quantity: 1, unit_price: 0.02, ust_rate: 0.19 })),
      { description: 'b', quantity: 3, unit_price: 3.33, ust_rate: 0.07 },
    ]
    const summe = zeilenBrutto(gemischt, 'netto').reduce((a, b) => a + b, 0)
    expect(Math.round(summe * 100) / 100).toBe(summarizeDraft(gemischt, 'netto').brutto)
  })
})
