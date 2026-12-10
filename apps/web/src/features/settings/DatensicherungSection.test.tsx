import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { DatensicherungSection, SicherungsberichtAnzeige, passwortIstGueltig } from './DatensicherungSection'
import { dateinameAusDisposition, einspielen, exportieren, holeStatus, sicherungsstatusKey, verwerfen, vormerken, type Sicherungsbericht, type Sicherungsstatus } from '@/lib/api/datensicherung'
import { ApiError, DEMO_MESSAGE } from '@/lib/api/client'

const modus = vi.hoisted(() => ({ demo: false }))
vi.mock('@/lib/api/client', async importOriginal => {
  const original = await importOriginal<typeof import('@/lib/api/client')>()
  return { ...original, get isDemo() { return modus.demo } }
})

const bericht: Sicherungsbericht = {
  ok: true, abweichungen: [], hinweise: [], geprueft_am: '2026-01-02T10:00:00Z',
  umgebung_passt: true, erstellt_am: '2026-01-01T10:00:00Z', app_env: 'dev',
  schema_version: '108', anzahl_dateien: 7, anzahl_tabellen: 2, zeilen_hauptdatenbank: 42,
  tabellen: { beispiel_a: 40, beispiel_b: 2 },
}

function render(status: Sicherungsstatus = { zustand: 'keiner', fruehere_staende: [] }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  client.setQueryData(sicherungsstatusKey, status)
  const html = renderToStaticMarkup(<QueryClientProvider client={client}><DatensicherungSection onToast={vi.fn()} /></QueryClientProvider>)
  client.clear()
  return html
}

afterEach(() => { modus.demo = false; vi.unstubAllGlobals(); vi.restoreAllMocks() })

describe('Datensicherung', () => {
  it('zeigt den Passwort-Hinweis und sperrt den Download ohne gültiges Passwort', () => {
    const html = render()
    expect(html).toContain('Ohne dieses Passwort lässt sich die Sicherung nicht mehr öffnen. Bewahre es im Passwortmanager auf.')
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Sicherung herunterladen<\/button>/)
    expect(html.match(/autoComplete="new-password"/g)).toHaveLength(2)
  })

  it.each([
    ['', '', false], ['kurz', 'kurz', false], ['123456789012', '123456789013', false],
    ['123456789012', '123456789012', true], ['🔐🔐🔐🔐🔐🔐', '🔐🔐🔐🔐🔐🔐', false],
  ])('prüft Länge und Wiederholung (%s)', (passwort, wiederholung, gueltig) => {
    expect(passwortIstGueltig(passwort, wiederholung)).toBe(gueltig)
  })

  it('zeigt Kennzahlen, lokale Zeit und Tabellen', () => {
    const html = renderToStaticMarkup(<SicherungsberichtAnzeige bericht={bericht} />)
    for (const text of ['Prüfergebnis: ok', 'Erstellt am', new Date(bericht.erstellt_am!).toLocaleString('de-DE'), 'dev', '108', 'Anzahl Dateien', '>7<', 'Anzahl Tabellen', '>2<', 'Zeilen gesamt', '>42<', 'beispiel_a', '>40<']) expect(html).toContain(text)
  })

  it('zeigt Abweichungen als Liste und erfindet keine fehlenden Kennzahlen', () => {
    const html = renderToStaticMarkup(<SicherungsberichtAnzeige bericht={{ ok: false, abweichungen: ['Dateihash weicht ab'], hinweise: [], geprueft_am: bericht.geprueft_am, umgebung_passt: false }} />)
    expect(html).toContain('<li>Dateihash weicht ab</li>')
    expect(html).toContain('Nicht verfügbar')
  })

  it('verlangt Bestätigung und zeigt die Warnung bei anderer Umgebung', () => {
    const html = render({ zustand: 'geprueft', bericht: { ...bericht, umgebung_passt: false }, fruehere_staende: [] })
    expect(html).toContain('Trotzdem einspielen')
    expect(html).toContain('Ich habe die Kennzahlen geprüft.')
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>Für den nächsten Start vormerken<\/button>/)
  })

  it('zeigt Vormerkung, Fehler und frühere Stände', () => {
    const html = render({ zustand: 'vorgemerkt', bericht, fruehere_staende: [{ name: '.vor-wiederherstellung-test', zeitpunkt: null }] })
    expect(html).toContain('Wiederherstellung ist vorgemerkt und wird beim nächsten Start der App ausgeführt.')
    expect(html).toContain('Vormerkung verwerfen')
    expect(html).toContain('.vor-wiederherstellung-test')
    expect(html).not.toContain('Für den nächsten Start vormerken')
    expect(render({ zustand: 'fehlgeschlagen', fehler: 'Prüfung fehlgeschlagen', fruehere_staende: [] })).toContain('Prüfung fehlgeschlagen')
  })

  it.each([
    ['attachment; filename="stand.fbk"', 'stand.fbk'],
    ['attachment; filename=stand.fbk', 'stand.fbk'],
    ["attachment; filename=alt.fbk; filename*=UTF-8''Pr%C3%BCfung.fbk", 'Prüfung.fbk'],
    ["attachment; filename=alt.fbk; filename*=UTF-8''%XX", 'alt.fbk'],
    [null, 'fynestra-sicherung.fbk'],
  ])('liest den Download-Dateinamen (%s)', (header, erwartet) => {
    expect(dateinameAusDisposition(header)).toBe(erwartet)
  })

  it('exportiert mit JSON und erhält Datei und Dateiname', async () => {
    const fetch = vi.fn().mockResolvedValue(new Response('archiv', { headers: { 'Content-Disposition': 'attachment; filename="stand.fbk"' } }))
    vi.stubGlobal('fetch', fetch)
    const ergebnis = await exportieren('test-passwort')
    expect(fetch).toHaveBeenCalledWith('/api/datensicherung/export', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ passwort: 'test-passwort' }) })
    expect(ergebnis.dateiname).toBe('stand.fbk')
    expect(await ergebnis.blob.text()).toBe('archiv')
  })

  it.each([{ detail: 'Passwort zu kurz' }, { detail: [{ msg: 'Passwort zu kurz' }] }])('übersetzt Exportfehler in lesbare ApiError', async body => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status: 422 })))
    await expect(exportieren('kurz')).rejects.toEqual(new ApiError(422, 'Passwort zu kurz'))
  })

  it('sendet Upload und Bestätigung in den vom Backend verlangten Feldern', async () => {
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify(bericht)))
    vi.stubGlobal('fetch', fetch)
    const datei = new Blob(['test']) as File
    await einspielen(datei, 'test-passwort')
    const form = fetch.mock.calls[0][1].body as FormData
    expect(form.get('passwort')).toBe('test-passwort')
    expect(form.get('datei')).toBeInstanceOf(Blob)
    expect(fetch.mock.calls[0][1].headers).toEqual({})
    fetch.mockResolvedValue(new Response('{"zustand":"vorgemerkt"}'))
    await vormerken(true)
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ bestaetigen: true, andere_umgebung_erlauben: true })
  })

  it('führt in der Demo für keine Sicherungsaktion einen fetch aus', async () => {
    modus.demo = true
    const fetch = vi.fn()
    vi.stubGlobal('fetch', fetch)
    expect(await holeStatus()).toEqual({ zustand: 'keiner', fruehere_staende: [] })
    for (const aktion of [() => exportieren('test-passwort'), () => einspielen(new Blob() as File, 'test-passwort'), () => vormerken(true), () => verwerfen()]) {
      await expect(aktion()).rejects.toThrow(DEMO_MESSAGE)
    }
    render()
    expect(fetch).not.toHaveBeenCalled()
  })
})
