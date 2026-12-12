import { afterEach, describe, expect, it, vi } from 'vitest'
import { autospeicher, kEur, eingaben, euro, grundwerte, hinweise, initialisiere, linien, linienpunkte, skalierung, vergleichText } from './hilfen'
import { rechne } from './modell'
import type { JahresendIst } from '@/lib/api/jahresendrechner'

afterEach(() => vi.useRealTimers())
describe('Grundlagen und Hinweise', () => {
  it('beginnt ohne Beispielbeträge oder Positionen', () => {
    const s = grundwerte(2026)
    expect(s.positionen).toEqual([])
    for (const [k, v] of Object.entries(s)) if (typeof v === 'number' && !['jahr', 'abzugsanteilKrankenkasse', 'sonderausgabenPauschale'].includes(k)) expect(v).toBe(0)
    expect(rechne(s).steuer.summe).toBe(0)
  })
  it('übernimmt nur vorhandene Ist-Werte, gespeicherte Entscheidungen haben Vorrang', () => {
    const leer = { wert: null, quelle: 'nicht ermittelbar', stand: null }
    const ist: JahresendIst = {
      kontostand: { wert: 20000, quelle: 'Testkonto', stand: '2026-01-01' }, gewinnBisher: leer,
      vorauszahlungenEst: leer, vorauszahlungenGewst: leer, hebesatz: leer,
      ueberschussRuhigMonat: { ...leer, wert: 4000 }, vorauszahlungenFolgejahr: { ...leer, eintraege: [], hinweise: [] },
    }
    expect(initialisiere(2026, null, ist).ueberschussRuhigMonat).toBe(0)
    expect(initialisiere(2026, { ueberschussRuhigMonat: -100 }, ist).ueberschussRuhigMonat).toBe(-100)
    expect(initialisiere(2026, null, ist).kontostand).toBe(20000)
    expect(initialisiere(2026, { kontostand: 0 }, ist).kontostand).toBe(0)
    expect(initialisiere(2026, null, ist).gewinnOhneEntscheidungen).toBe(0)
    ist.vorauszahlungenFolgejahr.wert = { estQuartal: 1500, gewstQuartal: null, ustSondervorauszahlung: 0 }
    expect(initialisiere(2026, null, ist).vorauszahlungenFolgejahr).toEqual({
      estQuartal: 1500, gewstQuartal: 0, ustSondervorauszahlung: 0,
    })
    const gespeichert = { estQuartal: 2000, gewstQuartal: 500, ustSondervorauszahlung: 100 }
    expect(initialisiere(2026, { vorauszahlungenFolgejahr: gespeichert }, ist).vorauszahlungenFolgejahr).toEqual(gespeichert)
  })
  it('schaltet Material ohne Verlust des Betrags aus und hält den Vergleich unverändert', () => {
    const s = { ...grundwerte(2026), material: 2000, materialAktiv: false }
    const vergleich = structuredClone(eingaben({ ...s, revision: 3 }))
    expect(vergleich).not.toHaveProperty('revision')
    s.material = 3000
    expect(eingaben(s).material).toBe(0)
    expect(vergleich.material).toBe(0)
    expect(eingaben({ ...s, materialAktiv: true }).material).toBe(3000)
  })
  it('setzt abgewählte Hebel auf null, erhält ihre Werte und aktiviert alte Pläne ohne Schalter', () => {
    const plan = { ...grundwerte(2026), gewinnOhneEntscheidungen: 80000, hebesatz: 400,
      familienLizenz: { betragJahr: 6000.25, empfaengerUebrigesZvE: 20000 },
      investitionsabzug: 2000, zusatzAbschreibung: 1000,
    }
    expect(rechne(eingaben(plan)).wirkung.familienLizenz).toBeLessThan(-0.5)
    const abgewählt = { ...plan, lizenzAktiv: false, investitionsabzugAktiv: false, zusatzAbschreibungAktiv: false }
    const werte = eingaben(abgewählt), r = rechne(werte)
    expect(werte.familienLizenz.betragJahr).toBe(0)
    expect(r.wirkung.familienLizenz).toBe(0)
    expect(r.wirkung.investitionsabzug).toBe(0)
    expect(r.wirkung.zusatzAbschreibung).toBe(0)
    expect(abgewählt.familienLizenz.betragJahr).toBe(6000.25)
    expect(abgewählt.investitionsabzug).toBe(2000)
    expect(abgewählt.zusatzAbschreibung).toBe(1000)
    expect(eingaben({ ...abgewählt, lizenzAktiv: true }).familienLizenz.betragJahr).toBe(6000.25)
    const mitVergleich = initialisiere(2026, { ...plan, vergleich: abgewählt })
    expect(rechne(eingaben(mitVergleich.vergleich!)).wirkung.familienLizenz).toBe(0)
  })
  it('kennzeichnet fehlende Liquidität, ungedeckte Steuer und verschobene Pflichtzahlungen', () => {
    const s = { ...grundwerte(2026), gewinnOhneEntscheidungen: 80000, entnahmeMonat: 1000,
      ueberschussPlanMonat: 10000, hebesatz: 400,
      positionen: [{ id: 'test', name: 'Testrechnung', betrag: 2000, art: 'ausgabe' as const, pflicht: true, an: false, wann: 'jetzt' as const }],
    }
    const h = hinweise(rechne(s), s)
    expect(h.some(x => x.text.includes('Nachzahlung'))).toBe(true)
    expect(h.some(x => x.text.includes('Pflichtzahlung'))).toBe(true)
    expect(h.some(x => x.text.includes('Vorauszahlungs-Lücke'))).toBe(true)
    const ohne = { ...s, ueberschussPlanMonat: 0 }
    expect(hinweise(rechne(ohne), ohne).some(x => x.text.includes('nicht durch'))).toBe(true)
  })
})
describe('Diagrammdaten und Formatierung', () => {
  it('formatiert auf null gerundete Beträge ohne Minuszeichen', () => {
    for (const wert of [-0.5, -0.49, -0.01, -0, 0, 0.49]) expect(euro(wert)).toMatch(/^0\s€$/)
    expect(euro(-0.51)).toMatch(/^−1\s€$/)
  })

  it('bildet Start, zwölf Monate, Rücklage und kumulierte Entnahmen korrekt ab', () => {
    const s = { ...grundwerte(2026), kontostand: 20000, puffer: 1000, entnahmeMonat: 500 }
    const r = rechne(s), reihen = linien(r, s, r)
    expect(reihen.every(l => l.werte.length === 13)).toBe(true)
    expect(reihen.find(l => l.id === 'plan')!.werte[0]).toBe(19000)
    expect(reihen.find(l => l.id === 'konto')!.werte[12]).toBe(14000)
    expect(reihen.find(l => l.id === 'entnahmen')!.werte[12]).toBe(6000)
    expect(reihen.find(l => l.id === 'vergleich')!.werte).toEqual(reihen[0].werte)
  })
  it('skaliert auch leere und ausschließlich negative Reihen ohne ungültige Koordinaten', () => {
    for (const reihen of [[], [[0, 0]], [[-20000, -40000]]]) {
      const sk = skalierung(reihen)
      expect(Number.isFinite(sk.y(0))).toBe(true)
      expect(sk.y(sk.max)).toBeLessThan(sk.y(sk.min))
      expect(linienpunkte([0, -1000], sk.x, sk.y)).not.toMatch(/NaN|Infinity/)
    }
    expect(linienpunkte([10, 20], i => i * 2, v => v / 2)).toBe('0,5 2,10')
  })
  it('begrenzt tiefe Notfallwerte und setzt Raster sowie Monatskoordinaten wie die Vorlage', () => {
    const sk = skalierung([[20000, -80000]])
    expect(sk.abgeschnitten).toBe(true)
    expect(sk.max).toBe(21920)
    expect(sk.min).toBe(-13920)
    expect(sk.raster).toEqual([-10000, 10000, 20000])
    expect(sk.x(0)).toBe(46)
    expect(sk.x(12)).toBe(706)
    expect(sk.y(sk.max)).toBe(30)
    expect(sk.y(sk.min)).toBe(240)
    expect(kEur(949)).toBe('0')
    expect(kEur(12000)).toBe('12k')
    expect(kEur(-12000)).toBe('−12k')
  })
  it('formatiert Euro und beschreibt die Richtung des Vergleichs', () => {
    expect(euro(1234)).toMatch(/1\.234\s€/)
    const s = grundwerte(2026)
    expect(vergleichText(rechne({ ...s, kontostand: 49 }), rechne(s))).toBe('so viel wie der Vergleich')
    expect(vergleichText(rechne({ ...s, entnahmeMonat: 500 }), rechne(s))).toBe('so viel wie der Vergleich')
    expect(vergleichText(rechne(s), rechne({ ...s, kontostand: 1000 }))).toContain('weniger')
    expect(vergleichText(rechne({ ...s, kontostand: 1000 }), rechne(s))).toContain('mehr')
  })
})
describe('Automatisches Speichern', () => {
  it('fasst schnelle Änderungen zusammen und speichert den letzten Stand', async () => {
    vi.useFakeTimers()
    const put = vi.fn().mockResolvedValue(null), status = vi.fn()
    const speichern = autospeicher(put, status)
    speichern.ändern(1); speichern.ändern(2)
    await vi.advanceTimersByTimeAsync(799)
    expect(put).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1)
    expect(put).toHaveBeenCalledTimes(1)
    expect(put).toHaveBeenCalledWith(2)
    expect(status).toHaveBeenLastCalledWith('gespeichert')
  })
  it('serialisiert Anfragen, flush sichert beim Jahreswechsel und Fehler bleiben sichtbar', async () => {
    let fertig!: () => void
    const put = vi.fn().mockImplementationOnce(() => new Promise<void>(resolve => { fertig = resolve })).mockRejectedValueOnce(new Error('Testfehler'))
    const status = vi.fn(), speichern = autospeicher(put, status)
    speichern.ändern(1)
    const erste = speichern.flush()
    await Promise.resolve()
    speichern.ändern(2)
    const zweite = speichern.flush()
    expect(put).toHaveBeenCalledTimes(1)
    fertig()
    await erste; await zweite
    expect(put.mock.calls.map(c => c[0])).toEqual([1, 2])
    expect(status).not.toHaveBeenCalledWith('gespeichert')
    expect(status).toHaveBeenLastCalledWith('Fehler')
  })
})

describe('grundwerte', () => {
  it('nutzt die Rechenannahmen des Modells statt null für Krankenkassenanteil und Pauschale', () => {
    const s = grundwerte(2026)
    expect(s.abzugsanteilKrankenkasse).toBe(0.96)
    expect(s.sonderausgabenPauschale).toBe(36)
  })
})

it('sperrt nach 409 wartende, vorgemerkte und weitere Speicherungen samt flush', async () => {
  vi.useFakeTimers()
  let ablehnen!: (fehler: unknown) => void
  const put = vi.fn(() => new Promise((_resolve, reject) => { ablehnen = reject }))
  const status = vi.fn(), speichern = autospeicher(put, status)
  speichern.ändern(1)
  const erste = speichern.flush()
  await Promise.resolve()
  speichern.ändern(2)
  const zweite = speichern.flush()
  speichern.ändern(3)
  ablehnen({ status: 409 })
  await erste
  await zweite
  speichern.ändern(4)
  await speichern.flush()
  await vi.runAllTimersAsync()
  expect(put).toHaveBeenCalledTimes(1)
  expect(status).toHaveBeenLastCalledWith('In einem anderen Tab geändert: bitte neu laden')
})

it('skalierung ohne Kappung zeigt tiefe Werte vollständig', () => {
  const s = skalierung([[12000], [-11500]], false)
  expect(s.abgeschnitten).toBe(false)
  expect(s.min).toBeLessThan(-11500)
  expect(skalierung([[12000], [-11500]]).abgeschnitten).toBe(true)
})
