import { renderToStaticMarkup } from 'react-dom/server'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { DatensicherungSection, SicherungsberichtAnzeige, passwortIstGueltig, schemaIstNeuer, vormerkenIstErlaubt, einspielFehlertext, zeitpunkt } from './DatensicherungSection'
import { dateinameAusDisposition, istSicherungsdatei, einspielen, exportieren, holeStatus, sicherungsstatusKey, verwerfen, vormerken, type Sicherungsbericht, type Sicherungsstatus } from '@/lib/api/datensicherung'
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

afterEach(() => { modus.demo = false; vi.unstubAllGlobals(); vi.restoreAllMocks(); vi.useRealTimers() })

describe('Datensicherung', () => {
  it('zeigt den Passwort-Hinweis und sperrt den Download ohne gültiges Passwort', () => {
    const html = render()
    expect(html).toContain('Ohne dieses Passwort lässt sich die Sicherung nicht mehr öffnen. Bewahre es im Passwortmanager auf.')
    expect(passwortIstGueltig('', '')).toBe(false)
    expect(html.split('autoComplete="new-password"')).toHaveLength(3)
    expect(html.split('aria-describedby="sicherung-passwort-hinweis"')).toHaveLength(3)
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
    expect(html).toContain('Für den nächsten Start vormerken')
  })

  it('zeigt Vormerkung, Fehler und frühere Stände', () => {
    const html = render({ zustand: 'vorgemerkt', bericht, fruehere_staende: [{ name: '.vor-wiederherstellung-test', zeitpunkt: null }] })
    expect(html).toContain('Wiederherstellung ist vorgemerkt und wird beim nächsten Start der App ausgeführt.')
    expect(html).toContain('Vormerkung verwerfen')
    expect(html).toContain('.vor-wiederherstellung-test')
    expect(html).not.toContain('Für den nächsten Start vormerken')
    expect(render({ zustand: 'fehlgeschlagen', fehler: 'Prüfung fehlgeschlagen', fruehere_staende: [] })).toContain('Prüfung fehlgeschlagen')
  })

  it('erkennt den neueren Datenbankstand anhand des Backend-Hinweises', () => {
    expect(schemaIstNeuer({ hinweise: ['Schema-Version ist höher als die höchste Migration im Code.'] })).toBe(true)
    for (const wert of [undefined, null, {}, { hinweise: null }, bericht]) expect(schemaIstNeuer(wert)).toBe(false)
    expect(render({ zustand: 'geprueft', bericht: { ...bericht, hinweise: ['Schema-Version ist höher als die höchste Migration im Code.'] } })).toContain('Neueren Datenbankstand trotzdem einspielen')
  })

  it('verlangt alle für Bericht, Zustand, Umgebung und Schema nötigen Bestätigungen', () => {
    for (const zustand of ['keiner', 'geprueft', 'vorgemerkt', 'fehlgeschlagen', null, undefined] as const) {
      for (const ok of [true, false, null, undefined]) {
        for (const umgebung of [true, false, null, undefined]) {
          for (const schemaNeu of [true, false]) {
            for (const bestaetigt of [true, false]) {
              for (const andereUmgebung of [true, false]) {
                for (const neueresSchema of [true, false]) {
                  const pruefbericht = { ...bericht, ok, umgebung_passt: umgebung, hinweise: schemaNeu ? ['Schema-Version ist höher als die höchste Migration im Code.'] : [] }
                  expect(vormerkenIstErlaubt({ bericht: pruefbericht, zustand, bestaetigt, andereUmgebung, neueresSchema })).toBe(
                    zustand === 'geprueft' && ok === true && bestaetigt && (umgebung === true || andereUmgebung) && (!schemaNeu || neueresSchema),
                  )
                }
              }
            }
          }
        }
      }
    }
    for (const wert of [null, undefined, {}]) expect(vormerkenIstErlaubt({ bericht: wert, zustand: 'geprueft', bestaetigt: true, andereUmgebung: true, neueresSchema: true })).toBe(false)
  })

  it('rendert fehlende und nullwertige Bericht- und Statusfelder sicher', () => {
    const leer: Sicherungsbericht = {
      ok: null, abweichungen: null, hinweise: null, geprueft_am: null, umgebung_passt: null,
      erstellt_am: null, app_env: null, app_commit: null, schema_version: null,
      anzahl_dateien: null, anzahl_tabellen: null, zeilen_hauptdatenbank: null, tabellen: null, manifest_sha256: null,
    }
    for (const wert of [leer, {}]) {
      const html = renderToStaticMarkup(<SicherungsberichtAnzeige bericht={wert} />)
      // Leere Listen zeigen keine leeren Überschriften.
      expect(html).not.toContain('>Abweichungen</h3>')
      expect(html).not.toContain('>Hinweise</h3>')
      expect(html).toContain('Nicht verfügbar')
    }
    for (const status of [{}, { zustand: null, bericht: null, fehler: null, hinweise: null, fruehere_staende: null }]) expect(render(status)).toContain('Sicherung herunterladen')
    const fehlgeschlagen = render({ zustand: 'fehlgeschlagen', bericht })
    expect(fehlgeschlagen).not.toContain('Prüfergebnis')
    expect(fehlgeschlagen).not.toContain('Für den nächsten Start vormerken')
  })

  it('formatiert gültige Zeitstempel und fängt ungültige ab', () => {
    for (const wert of [null, undefined, '', 'kein Datum']) expect(zeitpunkt(wert)).toBe('Nicht verfügbar')
    expect(zeitpunkt('2026-01-01T10:00:00Z')).toBe(new Date('2026-01-01T10:00:00Z').toLocaleString('de-DE'))
  })

  it('zeigt bei Uploadfehlern einen verständlichen Text', () => {
    for (const error of [new TypeError('fetch failed'), new Error('abgebrochen'), null]) expect(einspielFehlertext(error)).toBe('Verbindung unterbrochen oder Datei zu groß')
    expect(einspielFehlertext(new ApiError(413, 'Die Sicherungsdatei ist zu groß.'))).toBe('Die Sicherungsdatei ist zu groß.')
  })

  it.each([['stand.fbk', true], ['STAND.FBK', true], ['stand.zip', false], ['stand.fbk.zip', false], ['', false]])('prüft die Dateiendung %s', (name, erlaubt) => {
    expect(istSicherungsdatei(name)).toBe(erlaubt)
  })

  it('verweigert falsche Dateiendungen ohne Anfrage', async () => {
    const fetch = vi.fn()
    vi.stubGlobal('fetch', fetch)
    await expect(einspielen(new File(['test'], 'stand.zip'), 'test-passwort')).rejects.toThrow('Endung .fbk')
    expect(fetch).not.toHaveBeenCalled()
  })

  it('verwirft per POST mit leerem JSON-Objekt', async () => {
    const fetch = vi.fn().mockResolvedValue(new Response('{"zustand":"keiner"}'))
    vi.stubGlobal('fetch', fetch)
    await verwerfen()
    expect(fetch).toHaveBeenCalledWith('/api/datensicherung/verwerfen', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })
  })

  it('sendet beide Erlaubnisfelder auch bei verweigerter Freigabe', async () => {
    const fetch = vi.fn().mockResolvedValue(new Response('{"zustand":"vorgemerkt"}'))
    vi.stubGlobal('fetch', fetch)
    await vormerken({ andereUmgebungErlauben: false, neueresSchemaErlauben: false })
    expect(fetch).toHaveBeenCalledWith('/api/datensicherung/vormerken', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ bestaetigen: true, andere_umgebung_erlauben: false, neueres_schema_erlauben: false }) })
  })

  it('wiederholt Statuskonflikte mit Pause höchstens dreimal', async () => {
    vi.useFakeTimers()
    const fetch = vi.fn().mockImplementation(() => Promise.resolve(new Response('{"detail":"Belegt"}', { status: 409 })))
    vi.stubGlobal('fetch', fetch)
    const ergebnis = expect(holeStatus()).rejects.toEqual(new ApiError(409, 'Belegt'))
    await vi.advanceTimersByTimeAsync(299)
    expect(fetch).toHaveBeenCalledTimes(1)
    await vi.runAllTimersAsync()
    await ergebnis
    expect(fetch).toHaveBeenCalledTimes(4)
  })

  it('beendet die Wiederholung nach erfolgreichem Status und wiederholt andere Fehler nicht', async () => {
    vi.useFakeTimers()
    const fetch = vi.fn().mockResolvedValueOnce(new Response('{}', { status: 409 })).mockResolvedValueOnce(new Response('{"zustand":"keiner"}'))
    vi.stubGlobal('fetch', fetch)
    const ergebnis = holeStatus()
    await vi.runAllTimersAsync()
    expect(await ergebnis).toEqual({ zustand: 'keiner' })
    expect(fetch).toHaveBeenCalledTimes(2)
    fetch.mockResolvedValueOnce(new Response('{"detail":"Fehler"}', { status: 500 }))
    await expect(holeStatus()).rejects.toEqual(new ApiError(500, 'Fehler'))
    expect(fetch).toHaveBeenCalledTimes(3)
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
    const datei = new File(['test'], 'stand.fbk')
    await einspielen(datei, 'test-passwort')
    const form = fetch.mock.calls[0][1].body as FormData
    expect(form.get('passwort')).toBe('test-passwort')
    expect(form.get('datei')).toBeInstanceOf(Blob)
    expect(fetch.mock.calls[0][1].headers).toEqual({})
    fetch.mockResolvedValue(new Response('{"zustand":"vorgemerkt"}'))
    await vormerken({ andereUmgebungErlauben: true, neueresSchemaErlauben: true })
    expect(JSON.parse(fetch.mock.calls[1][1].body)).toEqual({ bestaetigen: true, andere_umgebung_erlauben: true, neueres_schema_erlauben: true })
  })

  it('führt in der Demo für keine Sicherungsaktion einen fetch aus', async () => {
    modus.demo = true
    const fetch = vi.fn()
    vi.stubGlobal('fetch', fetch)
    expect(await holeStatus()).toEqual({ zustand: 'keiner', fruehere_staende: [] })
    for (const aktion of [() => exportieren('test-passwort'), () => einspielen(new Blob() as File, 'test-passwort'), () => vormerken({ andereUmgebungErlauben: true, neueresSchemaErlauben: true }), () => verwerfen()]) {
      await expect(aktion()).rejects.toThrow(DEMO_MESSAGE)
    }
    render()
    expect(fetch).not.toHaveBeenCalled()
  })
})

describe('Bericht mit Einträgen', () => {
  it('zeigt Abweichungen und Hinweise getrennt mit Überschrift', () => {
    const html = renderToStaticMarkup(<SicherungsberichtAnzeige bericht={{ ok: false, abweichungen: ['Größe abweichend: a.txt'], hinweise: ['Schema-Version ist höher als die höchste Migration im Code.'] }} />)
    expect(html).toContain('>Abweichungen</h3>')
    expect(html).toContain('Größe abweichend: a.txt')
    expect(html).toContain('>Hinweise</h3>')
  })
})
