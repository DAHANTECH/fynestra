import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { readFileSync, readdirSync } from 'node:fs'
import { resolve } from 'node:path'

const publicDir = resolve(__dirname, '../../../public')
const fetchMock = vi.fn()

beforeEach(() => {
  vi.resetModules()
  vi.stubGlobal('fetch', fetchMock)
  fetchMock.mockReset()
})
afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
})

function staticFetch() {
  fetchMock.mockImplementation(async (path: string) => {
    expect(path.startsWith('/demo-daten/')).toBe(true)
    return new Response(readFileSync(resolve(publicDir, path.slice(1))), {
      headers: { 'Content-Type': path.endsWith('.json') ? 'application/json' : 'application/pdf' },
    })
  })
}

describe('Demo-Client', () => {
  beforeEach(() => vi.stubEnv('VITE_DEMO', '1'))

  it('liest echte Aufnahmen mit sortierten Query-Parametern und lädt den Index nur einmal', async () => {
    staticFetch()
    const { apiClient } = await import('./client')
    const vendors = await apiClient.get<Array<{ name: string }>>('/vendors?year=2026')
    expect(vendors.length).toBeGreaterThan(0)
    expect(vendors.some(v => v.name.includes('Beispiel'))).toBe(true)
    const a = await apiClient.get('/tax-report/belegliste?year=2026&month=1')
    const b = await apiClient.get('/tax-report/belegliste?month=1&year=2026')
    expect(a).toEqual(b)
    expect(fetchMock.mock.calls.filter(([url]) => url === '/demo-daten/index.json')).toHaveLength(1)
  })

  it.each([
    '/vendors?year=2026&date_from=2026-01-01&date_to=2026-12-31',
    '/invoices?year=2026&state=active',
    '/customers?year=2026&limit=5000&sort=last_order_date&direction=desc',
    '/expenses?vendor_id=demo-v-1&year=2026&limit=100',
    '/bookings?year=2026&status=matched',
    '/belegpruefung/faelle?limit=1000',
  ])('deckt die Standardauswahl der Seite ab: %s', async path => {
    staticFetch()
    const { apiClient } = await import('./client')
    await expect(apiClient.get(path)).resolves.toBeInstanceOf(Array)
  })

  it.each(['POST', 'PUT', 'PATCH', 'DELETE', 'post', 'HEAD'])('sperrt %s vor jedem Netzwerkzugriff', async method => {
    const { apiClient } = await import('./client')
    await expect(apiClient.response('/company-profile', { method })).rejects.toThrow('Demo: nichts gespeichert')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('sperrt JSON, FormData, Rohdateien und Blob-Exporte ohne Erfolg vorzutäuschen', async () => {
    const { apiClient } = await import('./client')
    const calls = [
      apiClient.post('/invoices', {}), apiClient.put('/company-profile', {}),
      apiClient.patch('/customers/demo', {}), apiClient.delete('/customers/demo'),
      apiClient.upload('/documents/receipt-inbox', new FormData()),
      apiClient.postBlob('/documents/receipt-package', {}),
      apiClient.response('/classification/beleg/demo/invoice', { method: 'POST', body: new Blob() }),
    ]
    const results = await Promise.allSettled(calls)
    expect(results.every(r => r.status === 'rejected' && r.reason.message === 'Demo: nichts gespeichert')).toBe(true)
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('deaktiviert OAuth auch vor der Weiterleitung', async () => {
    const { startGoogleDriveOAuth } = await import('./integrations')
    await expect(startGoogleDriveOAuth('/settings')).rejects.toThrow('Demo: nichts gespeichert')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('fällt bei fehlenden GETs niemals auf das Backend zurück', async () => {
    staticFetch()
    const { apiClient } = await import('./client')
    await expect(apiClient.get('/overview?year=2099')).rejects.toThrow('keine Beispieldaten')
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('behält aufgezeichnete HTTP-Fehler bei', async () => {
    staticFetch()
    const { apiClient } = await import('./client')
    const raw = await apiClient.response('/documents/datev-assignment/current-worklist')
    expect(raw.status).toBe(404)
    await expect(apiClient.get('/documents/datev-assignment/current-worklist')).rejects.toMatchObject({ status: 404 })
  })

  it('berücksichtigt abgebrochene Anfragen', async () => {
    const { apiClient } = await import('./client')
    const controller = new AbortController()
    controller.abort()
    await expect(apiClient.get('/overview?year=2026', controller.signal)).rejects.toMatchObject({ name: 'AbortError' })
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('verhindert Pfad- und externe URL-Einträge im Index', async () => {
    fetchMock.mockResolvedValue(new Response(JSON.stringify({ 'GET /overview': '../secret.json' })))
    const { apiClient } = await import('./client')
    await expect(apiClient.get('/overview')).rejects.toThrow('Ungültiger Dateneintrag')
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('liefert Rechnungsdateien aus dem Seed und statische Datei-Links', async () => {
    staticFetch()
    const { apiClient, apiUrl } = await import('./client')
    const path = '/invoices/btx-inv-demo-01/pdf'
    const blob = await apiClient.getBlob(path)
    expect((await blob.text()).startsWith('%PDF')).toBe(true)
    expect(apiUrl(path)).toMatch(/^\/demo-daten\/\w+\.pdf$/)
    expect(apiUrl('/invoices/fehlend/pdf')).toBe('/demo-datei.html')
  })

  it('liest und schreibt keine dauerhaften Browser-Einstellungen', async () => {
    const storage = { getItem: vi.fn(), setItem: vi.fn(), removeItem: vi.fn() }
    vi.stubGlobal('localStorage', storage)
    const { appStorage } = await import('../storage')
    expect(appStorage.getItem('theme')).toBeNull()
    appStorage.setItem('theme', 'dark')
    expect(appStorage.getItem('theme')).toBe('dark')
    appStorage.removeItem('theme')
    expect(appStorage.getItem('theme')).toBeNull()
    expect(Object.values(storage).every(fn => fn.mock.calls.length === 0)).toBe(true)
  })
})

describe('Normalbetrieb', () => {
  beforeEach(() => vi.stubEnv('VITE_DEMO', '0'))

  it('behält API-Präfix, JSON-Body und Signal bei', async () => {
    fetchMock.mockResolvedValue(new Response('{"saved":true}'))
    const { apiClient, apiUrl } = await import('./client')
    await expect(apiClient.post('/settings', { text: 'Änderung' })).resolves.toEqual({ saved: true })
    expect(fetchMock).toHaveBeenCalledWith('/api/settings', expect.objectContaining({
      method: 'POST', body: '{"text":"Änderung"}', headers: { 'Content-Type': 'application/json' },
    }))
    expect(apiUrl('/invoices/demo/pdf')).toBe('/api/invoices/demo/pdf')
  })

  it('erhält Multipart, spezielle Fehlerkörper und Download-Header', async () => {
    const { apiClient } = await import('./client')
    const form = new FormData()
    fetchMock.mockResolvedValueOnce(new Response('{}'))
    await apiClient.upload('/customers/import-csv', form)
    expect(fetchMock).toHaveBeenLastCalledWith('/api/customers/import-csv', expect.objectContaining({ body: form, headers: {} }))
    fetchMock.mockResolvedValueOnce(new Response('{"abweichungen":[]}', { status: 422 }))
    const response = await apiClient.response('/ustva/protokoll', { method: 'POST', body: form })
    expect(response.status).toBe(422)
    expect(await response.json()).toEqual({ abweichungen: [] })
    fetchMock.mockResolvedValueOnce(new Response('datei', { headers: { 'X-Fynestra-Tax-Package-Files': '2' } }))
    const download = await apiClient.response('/tax-package/bundle', { method: 'POST' })
    expect(download.headers.get('X-Fynestra-Tax-Package-Files')).toBe('2')
    expect(await (await download.blob()).text()).toBe('datei')
  })

  it('behandelt 204 und strukturierte Fehler unverändert', async () => {
    const { apiClient } = await import('./client')
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 204 }))
    await expect(apiClient.delete('/customers/demo')).resolves.toBeUndefined()
    fetchMock.mockResolvedValueOnce(new Response('{"detail":[{"msg":"Ungültig"}]}', { status: 422 }))
    await expect(apiClient.get('/overview')).rejects.toMatchObject({ status: 422, message: 'Ungültig' })
  })
})

it('enthält nur vorhandene Aufnahmen und keine direkten API-Bypässe', () => {
  const index = JSON.parse(readFileSync(resolve(publicDir, 'demo-daten/index.json'), 'utf8')) as Record<string, string>
  expect(Object.keys(index).length).toBeGreaterThan(100)
  for (const [key, file] of Object.entries(index)) {
    expect(key.startsWith('GET /')).toBe(true)
    expect(readFileSync(resolve(publicDir, 'demo-daten', file)).length).toBeGreaterThan(0)
  }
  function scan(dir: string) {
    for (const entry of readdirSync(dir, { withFileTypes: true })) {
      const path = resolve(dir, entry.name)
      if (entry.isDirectory()) scan(path)
      else if (/\.tsx?$/.test(entry.name) && !entry.name.includes('.test.') && entry.name !== 'client.ts') {
        expect(readFileSync(path, 'utf8'), path).not.toMatch(/\bfetch\(/)
        if (entry.name !== 'storage.ts') {
          expect(readFileSync(path, 'utf8'), path).not.toMatch(/localStorage\.(getItem|setItem|removeItem)\(/)
        }
      }
    }
  }
  scan(resolve(__dirname, '../..'))
})

it('zeigt den vollständigen Demo-Hinweis und den vorhandenen Quellcode-Link', async () => {
  const { createElement } = await import('react')
  const { renderToStaticMarkup } = await import('react-dom/server')
  const { DemoBanner } = await import('../../app/layout/DemoBanner')
  const html = renderToStaticMarkup(createElement(DemoBanner))
  expect(html).toContain('Demo mit erfundenen Daten, Änderungen werden nicht gespeichert, AGPL-3.0')
  expect(html).toContain('https://github.com/DAHANTECH/fynestra')
})
