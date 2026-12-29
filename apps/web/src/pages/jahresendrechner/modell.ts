import { anrechnung35, calcEStGesetzlich, calcGewStGesetzlich, calcSoli, tarifFuer, type Tarif } from '../../lib/tax/estimate2026'

export interface JahresendPosition {
  id: string
  name: string
  betrag: number
  art: 'ware' | 'ausgabe' | 'vorsorge' | 'privat'
  pflicht: boolean
  an: boolean
  wann: 'jetzt' | 'folgejahr'
}

export interface JahresendEingaben {
  jahr: number
  kontostand: number
  gewinnOhneEntscheidungen: number
  vorauszahlungenEst: number
  vorauszahlungenGewst: number
  krankenkasseJahr: number
  abzugsanteilKrankenkasse?: number
  sonderausgabenPauschale?: number
  hebesatz?: number
  weitereOffeneSteuern: number
  familienLizenz: { betragJahr: number; empfaengerUebrigesZvE: number }
  zusatzAbschreibung: number
  investitionsabzug: number
  material: number
  puffer: number
  positionen: JahresendPosition[]
  entnahmeMonat: number
  krankenkasseMonat: number
  fixkostenMonat: number
  lizenzMonat: number
  vorsorgeMonat: number
  etfMonat: number
  ueberschussPlanMonat: number
  ueberschussRuhigMonat: number
  vorauszahlungenFolgejahr: { gewstQuartal: number; estQuartal: number; ustSondervorauszahlung: number }
  gewstRuecklage: boolean
  estRuecklage: boolean
  vzLueckeRuecklage: boolean
}

export type Kategorie = 'gespart' | 'verschoben' | 'familie' | 'risiko'
export const kategorien: Record<string, Kategorie[]> = {
  familienLizenz: ['familie', 'gespart'], material: ['verschoben', 'risiko'],
  investitionsabzug: ['verschoben'], zusatzAbschreibung: ['verschoben'],
  gewstRuecklage: ['risiko'], estRuecklage: ['risiko'], puffer: ['risiko'],
  entnahmeMonat: ['risiko'], lizenzMonat: ['familie', 'gespart'],
  vorsorgeMonat: ['gespart'], vzLueckeRuecklage: ['risiko'],
  fixkostenMonat: [], krankenkasseMonat: [], etfMonat: [], ueberschussPlanMonat: [],
}
export const positionKategorien: Record<JahresendPosition['art'], Kategorie[]> = {
  ware: ['verschoben', 'risiko'], ausgabe: ['gespart'], vorsorge: ['gespart'], privat: ['risiko'],
}
export const MONATE = ['Jan', 'Feb', 'Mär', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez']
export const zeit = (p: JahresendPosition) => p.an ? p.wann : p.pflicht ? 'folgejahr' : 'entfällt'
const betrieb = (p: JahresendPosition) => p.art === 'ware' || p.art === 'ausgabe'
const vorsorge = (p: JahresendPosition) => p.art === 'vorsorge'
const summe = (s: JahresendEingaben, wann: 'jetzt' | 'folgejahr', filter = (_p: JahresendPosition) => true) =>
  s.positionen.filter(p => zeit(p) === wann && filter(p)).reduce((a, p) => a + p.betrag, 0)

export function steuer(gewinn: number, vorsorgeAbzug: number, hebesatz = 438, pauschale = 36, t: Tarif = tarifFuer(2026)) {
  const { messbetrag, gewst } = calcGewStGesetzlich(gewinn, hebesatz, t)
  const tarifEst = calcEStGesetzlich(gewinn - vorsorgeAbzug - pauschale, t)
  const anrechnung = anrechnung35(messbetrag, gewst, tarifEst, t)
  const est = tarifEst - anrechnung
  const soli = calcSoli(est, true, false, t)
  return { messbetrag, gewst, tarifEst, anrechnung, est, soli, summe: gewst + est + soli }
}

export interface Teilzahlung { name: string; betrag: number; frueh: boolean }
export interface Monatswert { name: string; monat: number; aus: number; rein: number; teile: Teilzahlung[]; saldo: number }
export interface Verlauf { monat: Monatswert[]; reichtBis: number | null }
export interface LeerMarker { x: number; text: string; monat: number | null; stufe: 'Anfang' | 'Mitte' | 'Ende' }

/** Interpolation zwischen Monatsenden; frühe Zahlungen können den Marker vorziehen. */
export function leer(start: number, v: Verlauf): LeerMarker | null {
  const salden = [start, ...v.monat.map(m => m.saldo)]
  const i = salden.findIndex(saldo => saldo < 0)
  if (i < 0) return null
  if (i === 0) return { x: 0, text: 'schon Ende Dezember', monat: null, stufe: 'Ende' }
  const vor = salden[i - 1], m = v.monat[i - 1]
  let anteil = vor / (vor - salden[i])
  const frueh = m.teile.filter(t => t.frueh).reduce((a, t) => a + t.betrag, 0)
  if (vor - frueh + m.rein / 2 < 0) anteil = Math.min(anteil, 0.2)
  const stufe = anteil < 1 / 3 ? 'Anfang' : anteil < 2 / 3 ? 'Mitte' : 'Ende'
  return { x: i - 1 + anteil, text: `ca. ${stufe} ${m.name}`, monat: m.monat, stufe }
}

/** Planjahr mit dem Tarif des Planjahres, Folgejahr mit dem Tarif des Folgejahres (`tarifFuer`);
 *  nicht amtliche Jahre rechnen mit dem letzten amtlichen Stand, keine Tarifprognose. */
export function rechne(s: JahresendEingaben) {
  const tJahr = tarifFuer(s.jahr), tFolge = tarifFuer(s.jahr + 1)
  const anteil = s.abzugsanteilKrankenkasse ?? 0.96
  const hebesatz = s.hebesatz ?? 438
  const pauschale = s.sonderausgabenPauschale ?? 36
  const gewinn = (e: JahresendEingaben) => e.gewinnOhneEntscheidungen - e.familienLizenz.betragJahr
    - summe(e, 'jetzt', betrieb) - e.material - e.investitionsabzug - e.zusatzAbschreibung
  const abzug = (e: JahresendEingaben) => (e.krankenkasseJahr + summe(e, 'jetzt', vorsorge)) * anteil
  const berechne = (e: JahresendEingaben) => steuer(gewinn(e), abzug(e), hebesatz, pauschale, tJahr)
  const g = gewinn(s), st = berechne(s)
  const grenzsteuersatz = (st.summe - steuer(g - 1000, abzug(s), hebesatz, pauschale, tJahr).summe) / 1000
  const empfaengerSteuer = (betrag: number, t: Tarif) => {
    const vorher = calcEStGesetzlich(s.familienLizenz.empfaengerUebrigesZvE, t)
    const nachher = calcEStGesetzlich(s.familienLizenz.empfaengerUebrigesZvE + betrag, t)
    return nachher - vorher + calcSoli(nachher, true, false, t) - calcSoli(vorher, true, false, t)
  }
  const familienSteuer = empfaengerSteuer(s.familienLizenz.betragJahr, tJahr)
  const nachGewst = st.gewst - s.vorauszahlungenGewst
  const nachEst = st.est + st.soli - s.vorauszahlungenEst
  const nach = nachGewst + nachEst
  const teil = (an: boolean, wert: number) => an || wert < 0 ? wert : 0
  const geplant = teil(s.gewstRuecklage, nachGewst) + teil(s.estRuecklage, nachEst)
  const ruecklage = Math.max(0, geplant) + s.puffer + s.weitereOffeneSteuern
  const ungedeckt = Math.max(0, nach) - Math.max(0, geplant)
  const kontoEnde = s.kontostand - s.familienLizenz.betragJahr - summe(s, 'jetzt') - s.material
  const offenFolgejahr = summe(s, 'folgejahr')
  const frei = kontoEnde - ruecklage - offenFolgejahr
  // Mit minus ohne Hebel: eine Steuerentlastung ist negativ.
  const wirk = (patch: Partial<JahresendEingaben>) => st.summe - berechne({ ...s, ...patch }).summe
  const wirkung = {
    familienLizenz: wirk({ familienLizenz: { ...s.familienLizenz, betragJahr: 0 } }),
    positionen: s.positionen.map((p, index) => ({ id: p.id, kategorien: positionKategorien[p.art],
      steuer: zeit(p) === 'jetzt' ? wirk({ positionen: s.positionen.filter((_, i) => i !== index) }) : 0 })),
    material: wirk({ material: 0 }), investitionsabzug: wirk({ investitionsabzug: 0 }),
    zusatzAbschreibung: wirk({ zusatzAbschreibung: 0 }),
  }
  const betriebFolgejahr = summe(s, 'folgejahr', betrieb), vorsorgeFolgejahr = summe(s, 'folgejahr', vorsorge)
  const gewinnFolgejahr = 12 * (s.ueberschussPlanMonat - s.fixkostenMonat - s.lizenzMonat) - betriebFolgejahr
  const abzugFolgejahr = (12 * s.krankenkasseMonat + vorsorgeFolgejahr) * anteil
  const steuerFolgejahr = steuer(Math.max(0, gewinnFolgejahr), abzugFolgejahr, hebesatz, pauschale, tFolge)
  const ohneVerschoben = steuer(Math.max(0, gewinnFolgejahr + betriebFolgejahr), abzugFolgejahr - vorsorgeFolgejahr * anteil, hebesatz, pauschale, tFolge)
  const entlastungFolgejahr = ohneVerschoben.summe - steuerFolgejahr.summe
  const vz = s.vorauszahlungenFolgejahr
  const vzFest = 4 * (vz.gewstQuartal + vz.estQuartal)
  const vzLuecke = Math.max(0, steuerFolgejahr.summe - vzFest)
  const vzZuviel = Math.max(0, vzFest - steuerFolgejahr.summe)
  const start = kontoEnde - ruecklage
  const verlauf = (rein: number): Verlauf => {
    let saldo = start
    let reichtBis: number | null = null
    const monat = MONATE.map((name, m) => {
      const teile: Teilzahlung[] = [
        { name: 'Entnahme für dich', betrag: s.entnahmeMonat, frueh: false },
        { name: 'Krankenkasse', betrag: s.krankenkasseMonat, frueh: false },
        { name: 'Fixkosten', betrag: s.fixkostenMonat, frueh: false },
        { name: 'Lizenzgebühren Angehörige', betrag: s.lizenzMonat, frueh: false },
        { name: 'Vorsorge und ETF', betrag: s.vorsorgeMonat + s.etfMonat, frueh: false },
        { name: `Rücklage Steuer ${s.jahr + 1}`, betrag: s.vzLueckeRuecklage ? vzLuecke / 12 : 0, frueh: false },
        { name: `Auf ${s.jahr + 1} verschobene Zahlungen`, betrag: m === 0 ? offenFolgejahr : 0, frueh: true },
        { name: 'Sondervorauszahlung Umsatzsteuer', betrag: m === 1 ? vz.ustSondervorauszahlung : 0, frueh: true },
        { name: 'Gewerbesteuer-Vorauszahlung', betrag: [1, 4, 7, 10].includes(m) ? vz.gewstQuartal : 0, frueh: true },
        { name: 'Einkommensteuer-Vorauszahlung', betrag: [2, 5, 8, 11].includes(m) ? vz.estQuartal : 0, frueh: true },
      ].filter(t => t.betrag > 0)
      const aus = teile.reduce((a, t) => a + t.betrag, 0)
      saldo += rein - aus
      if (saldo < 0 && reichtBis === null) reichtBis = m
      return { name, monat: m + 1, aus, rein, teile, saldo }
    })
    return { monat, reichtBis }
  }
  const plan = verlauf(s.ueberschussPlanMonat)
  const ruhig = verlauf(Math.min(s.ueberschussRuhigMonat, s.ueberschussPlanMonat))
  const notfall = verlauf(0)
  const lager = summe(s, 'jetzt', p => p.art === 'ware') + summe(s, 'folgejahr', p => p.art === 'ware') + s.material
  const vorgezogeneEntlastung = -wirkung.investitionsabzug - wirkung.zusatzAbschreibung
  const familienNetto = s.familienLizenz.betragJahr - familienSteuer
  const lizenzJahr = 12 * s.lizenzMonat
  const lizenzSteuer = empfaengerSteuer(lizenzJahr, tFolge)
  const firmaSpart = lizenzJahr * grenzsteuersatz
  const reichweite = (v: Verlauf) => v.reichtBis === null ? `ganz ${s.jahr + 1}`
    : v.reichtBis === 0 ? 'nicht durch den Januar' : `bis Ende ${MONATE[v.reichtBis - 1]}`
  return {
    jahr: s.jahr, tarifjahr: tJahr.jahr, tarif: tJahr, tarifFolgejahr: tFolge, gewinn: g, steuer: st, nach, nachGewst, nachEst,
    ruecklage, ungedeckt, kontoEnde, frei, wirkung, kategorien, grenzsteuersatz,
    gewinnFolgejahr, steuerFolgejahr, entlastungFolgejahr, offenFolgejahr, vzFest, vzLuecke, vzZuviel,
    start, plan, ruhig, notfall, leer: { plan: leer(start, plan), ruhig: leer(start, ruhig), notfall: leer(start, notfall) },
    reichtPlan: reichweite(plan), reichtRuhig: reichweite(ruhig), reichtNotfall: reichweite(notfall),
    lager, familienSteuer, familienNetto,
    verschoben: vorgezogeneEntlastung + lager * grenzsteuersatz,
    familie: frei + s.puffer - ungedeckt + entlastungFolgejahr + familienNetto
      + lager * (1 - grenzsteuersatz) - vorgezogeneEntlastung,
    lizenzFolgejahr: { jahr: lizenzJahr, firmaSpart, empfaengerSteuer: lizenzSteuer, familie: firmaSpart - lizenzSteuer },
    pflichtOffen: s.positionen.filter(p => p.pflicht && !p.an),
  }
}
