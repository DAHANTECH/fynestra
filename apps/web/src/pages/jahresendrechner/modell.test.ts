import { describe, expect, it } from 'vitest'
import { anrechnung35, calcESt, calcEStGesetzlich, calcGewStGesetzlich } from '../../lib/tax/estimate2026'
import { leer, rechne, steuer, type JahresendEingaben, type Verlauf } from './modell'

const basis = (): JahresendEingaben => ({
  jahr: 2026, kontostand: 80000, gewinnOhneEntscheidungen: 100000,
  vorauszahlungenEst: 10000, vorauszahlungenGewst: 8000, krankenkasseJahr: 10000,
  weitereOffeneSteuern: 2000, familienLizenz: { betragJahr: 6000, empfaengerUebrigesZvE: 20000 },
  zusatzAbschreibung: 0, investitionsabzug: 0, material: 0, puffer: 4000, positionen: [],
  entnahmeMonat: 2000, krankenkasseMonat: 800, fixkostenMonat: 1000, lizenzMonat: 500,
  vorsorgeMonat: 100, etfMonat: 200, ueberschussPlanMonat: 8000, ueberschussRuhigMonat: 4000,
  vorauszahlungenFolgejahr: { gewstQuartal: 2000, estQuartal: 3000, ustSondervorauszahlung: 1000 },
  gewstRuecklage: true, estRuecklage: true, vzLueckeRuecklage: true,
})

const ohneSteuer = (): JahresendEingaben => ({ ...basis(), gewinnOhneEntscheidungen: 0,
  vorauszahlungenEst: 0, vorauszahlungenGewst: 0, weitereOffeneSteuern: 0, puffer: 0,
  familienLizenz: { betragJahr: 0, empfaengerUebrigesZvE: 0 },
  ueberschussPlanMonat: 0, ueberschussRuhigMonat: 0, vzLueckeRuecklage: false,
})

describe('Gesetzliche Rundung und Anrechnung', () => {
  it('prüft feste, unabhängig aus § 32a nachgerechnete Tarifwerte', () => {
    // z = 3,2201: 10.548,33… -> 10.548; 0,42 × 130.000 − 11.135,63 = 43.464,37.
    expect(calcEStGesetzlich(50000)).toBe(10548)
    expect(calcEStGesetzlich(130000)).toBe(43464)
    expect(calcEStGesetzlich(130000.9)).toBe(43464)
    expect(calcESt(130000.9)).toBe(43465)
    expect(calcEStGesetzlich(-1000)).toBe(0)
  })
  it('rundet den Gewerbeertrag und den Messbetrag ab', () => {
    expect(calcGewStGesetzlich(50099, 400)).toEqual({ messbetrag: 892, gewst: 3568 })
    expect(calcGewStGesetzlich(49999, 400)).toEqual({ messbetrag: 889, gewst: 3556 })
    expect(calcGewStGesetzlich(24599, 400)).toEqual({ messbetrag: 0, gewst: 0 })
    expect(calcGewStGesetzlich(-1000, 400)).toEqual({ messbetrag: 0, gewst: 0 })
  })
  it('kappt an jeder der drei Grenzen', () => {
    expect(anrechnung35(100, 500, 1000)).toBe(400)
    expect(anrechnung35(100, 300, 1000)).toBe(300)
    expect(anrechnung35(100, 500, 200)).toBe(200)
    expect(steuer(50000, 0, 400, 0)).toEqual({
      messbetrag: 892, gewst: 3568, tarifEst: 10548, anrechnung: 3568, est: 6980, soli: 0, summe: 10548,
    })
  })
})

describe('Jahresendentscheidungen', () => {
  it('verschiebt abgewählte Pflichtpositionen in den Januar', () => {
    const s = basis()
    s.positionen = [{ id: 'pflicht', name: 'Materialrechnung', betrag: 2000, art: 'ware', pflicht: true, an: false, wann: 'jetzt' }]
    const r = rechne(s)
    expect(r.gewinn).toBe(94000)
    expect(r.kontoEnde).toBe(74000)
    expect(r.offenFolgejahr).toBe(2000)
    expect(r.gewinnFolgejahr).toBe(76000)
    expect(r.lager).toBe(2000)
    expect(r.pflichtOffen).toHaveLength(1)
    expect(r.wirkung.positionen[0].steuer).toBe(0)
    expect(r.plan.monat[0].teile.find(t => t.name === 'Auf 2027 verschobene Zahlungen')?.betrag).toBe(2000)
    expect(r.plan.monat[1].teile.some(t => t.name === 'Auf 2027 verschobene Zahlungen')).toBe(false)
    expect(rechne({ ...s, positionen: [{ ...s.positionen[0], pflicht: false }] }).offenFolgejahr).toBe(0)
  })
  it('trennt Geldabfluss, Betriebsausgabe, Vorsorge und private Position', () => {
    const s = basis()
    s.positionen = ['ware', 'ausgabe', 'vorsorge', 'privat'].map((art, i) => ({
      id: String(i), name: 'Testposition', betrag: 1000, art: art as 'ware', pflicht: false, an: true, wann: 'jetzt',
    }))
    const r = rechne(s)
    expect(r.gewinn).toBe(92000)
    expect(r.kontoEnde).toBe(70000)
    expect(r.lager).toBe(1000)
    expect(r.steuer).toEqual(steuer(92000, 10560))
    expect(r.wirkung.positionen[3].steuer).toBe(0)
    expect(r.wirkung.positionen[0].steuer).toBeLessThan(0)
    expect(r.wirkung.positionen[0].kategorien).toEqual(['verschoben', 'risiko'])
  })
  it('verwendet die Defaults und verändert keine Eingaben', () => {
    const s = basis(), kopie = structuredClone(s)
    expect(rechne(s)).toEqual(rechne({ ...s, hebesatz: 438, abzugsanteilKrankenkasse: 0.96, sonderausgabenPauschale: 36 }))
    expect(s).toEqual(kopie)
  })
  it('berechnet Wirkung als mit minus ohne und Familiensteuer aus dem Empfängertarif', () => {
    const s = { ...basis(), zusatzAbschreibung: 1000, investitionsabzug: 2000, material: 1000 }
    const r = rechne(s)
    expect(r.wirkung.investitionsabzug).toBe(r.steuer.summe - rechne({ ...s, investitionsabzug: 0 }).steuer.summe)
    expect(r.familienSteuer).toBe(calcEStGesetzlich(26000) - calcEStGesetzlich(20000))
    expect(r.familienNetto).toBe(6000 - r.familienSteuer)
    expect(r.grenzsteuersatz).toBe((r.steuer.summe - steuer(r.gewinn - 1000, 9600).summe) / 1000)
    expect(r.verschoben).toBe(-r.wirkung.investitionsabzug - r.wirkung.zusatzAbschreibung + r.lager * r.grenzsteuersatz)
    expect(r.lizenzFolgejahr.firmaSpart).toBe(6000 * r.grenzsteuersatz)
  })
  it('berücksichtigt beim Empfänger auch die Soli-Differenz', () => {
    const s = basis()
    s.familienLizenz = { betragJahr: 10000, empfaengerUebrigesZvE: 100000 }
    // ESt-Differenz 4.200; Soli in der Milderungszone: 1.751 minus 1.251.
    expect(rechne(s).familienSteuer).toBe(4700)
  })
  it('zeigt getrennte Nachzahlungen und ungedeckte Rücklagen', () => {
    const s = { ...basis(), gewstRuecklage: false, estRuecklage: false }
    const r = rechne(s)
    expect(r.nachGewst).toBe(r.steuer.gewst - 8000)
    expect(r.nachEst).toBe(r.steuer.est + r.steuer.soli - 10000)
    expect(r.ruecklage).toBe(6000)
    expect(r.ungedeckt).toBe(r.nach)
    expect(r.frei).toBe(r.kontoEnde - r.ruecklage)
    const erstattung = rechne({ ...s, vorauszahlungenGewst: 20000 })
    expect(erstattung.nachGewst).toBeLessThan(0)
    expect(erstattung.ruecklage).toBe(6000)
    expect(erstattung.ungedeckt).toBe(Math.max(0, erstattung.nach))
  })
})

describe('Folgejahr und Leer-Zeitpunkte', () => {
  it('enthält alle Vorauszahlungen in den richtigen Monaten', () => {
    const r = rechne({ ...basis(), ueberschussPlanMonat: 12000 })
    const monate = (name: string) => r.plan.monat.filter(m => m.teile.some(t => t.name === name)).map(m => m.monat)
    expect(monate('Gewerbesteuer-Vorauszahlung')).toEqual([2, 5, 8, 11])
    expect(monate('Einkommensteuer-Vorauszahlung')).toEqual([3, 6, 9, 12])
    expect(monate('Sondervorauszahlung Umsatzsteuer')).toEqual([2])
    expect(r.vzFest).toBe(20000)
    expect(r.vzLuecke).toBe(Math.max(0, r.steuerFolgejahr.summe - 20000))
    expect(r.plan.monat[0].teile.find(t => t.name === 'Rücklage Steuer 2027')?.betrag).toBe(r.vzLuecke / 12)
  })
  it('rechnet den Notfall ohne Einnahmen und begrenzt den ruhigen Verlauf auf den Plan', () => {
    const r = rechne({ ...ohneSteuer(), ueberschussRuhigMonat: 10000 })
    expect(r.notfall.monat).toHaveLength(12)
    expect(r.notfall.monat.every(m => m.rein === 0)).toBe(true)
    expect(r.ruhig).toEqual(r.plan)
    // Monatlich 4.600, viermal 5.000 Vorauszahlungen und einmal 1.000 Sondervorauszahlung.
    expect(r.notfall.monat[11].saldo).toBe(80000 - 12 * 4600 - 20000 - 1000)
  })
  it.each([[100, 'Anfang'], [500, 'Mitte'], [900, 'Ende']] as const)('markiert bei Start %s den Zeitpunkt %s', (start, stufe) => {
    const v: Verlauf = { reichtBis: 0, monat: [{ name: 'Jan', monat: 1, aus: 1000, rein: 0, teile: [], saldo: start - 1000 }] }
    expect(leer(start, v)?.stufe).toBe(stufe)
    expect(leer(start, v)?.x).toBe(start / 1000)
  })
  it('zieht frühe Zahlungen auf den Monatsanfang vor', () => {
    const v: Verlauf = { reichtBis: 0, monat: [{ name: 'Jan', monat: 1, aus: 2000, rein: 1000,
      teile: [{ name: 'Auf 2027 verschobene Zahlungen', betrag: 2000, frueh: true }], saldo: -100 }] }
    expect(leer(900, v)).toEqual({ x: 0.2, text: 'ca. Anfang Jan', monat: 1, stufe: 'Anfang' })
    expect(leer(-100, v)?.text).toBe('schon Ende Dezember')
    expect(leer(0, { monat: [], reichtBis: null })).toBeNull()
  })
})
