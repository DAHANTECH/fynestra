import { afterEach, describe, expect, it, vi } from 'vitest'
import { eingangText, protokollPeriode, ProtokollAbgelehnt, uploadProtokoll } from './ustvaProtokoll'

afterEach(() => vi.unstubAllGlobals())

describe('protokollPeriode', () => {
  it('liest Monat und Quartal aus der UVA-Auswahl', () => {
    expect(protokollPeriode('2026-07')).toEqual({ year: 2026, kind: 'monat', index: 7 })
    expect(protokollPeriode('2026-Q3')).toEqual({ year: 2026, kind: 'quartal', index: 3 })
  })

  it('lehnt alles ab, was kein einzelner Abgabezeitraum ist', () => {
    expect(protokollPeriode('2026-13')).toBeNull()
    expect(protokollPeriode('2026')).toBeNull()
    expect(protokollPeriode('2026-Q5')).toBeNull()
  })
})

describe('eingangText', () => {
  it('zeigt den Eingang auf Server so, wie ELSTER ihn druckt', () => {
    expect(eingangText('2026-08-14T10:52:08')).toBe('14.08.2026, 10:52')
    expect(eingangText(undefined)).toBe('')
  })
})

describe('uploadProtokoll', () => {
  const periode = { year: 2026, kind: 'monat' as const, index: 7 }
  const datei = new File([new Uint8Array([37, 80, 68, 70])], 'protokoll.pdf', { type: 'application/pdf' })

  it('gibt bei 422 die Abweichungen je Feld weiter', async () => {
    const body = {
      detail: 'Das Protokoll weicht von der Sollfassung ab; nichts wurde übernommen.',
      abweichungen: [{ feld: 'Kz 66', soll: '600,50 €', ist: '120,25 €' }],
    }
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status: 422 }))
    vi.stubGlobal('fetch', fetchMock)

    const fehler = await uploadProtokoll(periode, datei).catch((e) => e)
    expect(fehler).toBeInstanceOf(ProtokollAbgelehnt)
    expect(fehler.message).toBe(body.detail)
    expect(fehler.abweichungen).toEqual(body.abweichungen)
    expect(fetchMock.mock.calls[0][0]).toBe('/api/ustva/protokoll?period_year=2026&period_kind=monat&period_index=7')
  })

  it('liefert den Stand bei Erfolg', async () => {
    const stand = { status: 'übernommen', transferticket: 'ep2263', drive_link: 'https://drive.google.com/file/d/x/view' }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(stand), { status: 200 })))
    await expect(uploadProtokoll(periode, datei)).resolves.toEqual(stand)
  })
})
