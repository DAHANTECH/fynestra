import { rechne, type JahresendEingaben, type Kategorie } from './modell'
import type { JahresendIst, JahresendPlan } from '@/lib/api/jahresendrechner'

export const euro = (wert: number) => new Intl.NumberFormat('de-DE', {
  style: 'currency', currency: 'EUR', maximumFractionDigits: 0,
}).format(Math.round(wert) === 0 ? 0 : wert).replace('-', '−')
export const kategorieText: Record<Kategorie, string> = {
  gespart: 'echt gespart', verschoben: 'nur verschoben',
  familie: 'bleibt in der Familie', risiko: 'Liquiditätsrisiko',
}
export const kategorieFarbe = (k: Kategorie) => `var(--jahresend-${k})`
export type Ergebnis = ReturnType<typeof rechne>

export function grundwerte(jahr: number): JahresendPlan {
  return {
    jahr, kontostand: 0, gewinnOhneEntscheidungen: 0, vorauszahlungenEst: 0,
    vorauszahlungenGewst: 0, krankenkasseJahr: 0, hebesatz: 0, abzugsanteilKrankenkasse: 0.96, sonderausgabenPauschale: 36,
    weitereOffeneSteuern: 0, familienLizenz: { betragJahr: 0, empfaengerUebrigesZvE: 0 },
    zusatzAbschreibung: 0, investitionsabzug: 0, material: 0, puffer: 0, positionen: [],
    entnahmeMonat: 0, krankenkasseMonat: 0, fixkostenMonat: 0, lizenzMonat: 0,
    vorsorgeMonat: 0, etfMonat: 0, ueberschussPlanMonat: 0, ueberschussRuhigMonat: 0,
    vorauszahlungenFolgejahr: { gewstQuartal: 0, estQuartal: 0, ustSondervorauszahlung: 0 },
    gewstRuecklage: false, estRuecklage: false, vzLueckeRuecklage: false,
  }
}
export const istFelder = [
  ['kontostand', 'kontostand', 'Kontostand'],
  ['gewinnOhneEntscheidungen', 'gewinnBisher', 'Gewinn bisher'],
  ['vorauszahlungenEst', 'vorauszahlungenEst', 'Gezahlte ESt-Vorauszahlungen inkl. Soli'],
  ['vorauszahlungenGewst', 'vorauszahlungenGewst', 'Gezahlte GewSt-Vorauszahlungen'],
  ['hebesatz', 'hebesatz', 'Hebesatz (%)'],
  ['ueberschussRuhigMonat', 'ueberschussRuhigMonat', 'Rein je Monat im schwachen Jahr'],
] as const

export function initialisiere(jahr: number, plan: Partial<JahresendPlan> | null, ist?: JahresendIst): JahresendPlan {
  const basis = grundwerte(jahr)
  for (const [feld, quelle] of istFelder) {
    if (feld === 'ueberschussRuhigMonat') continue
    const wert = ist?.[quelle].wert
    if (wert != null) basis[feld] = wert
  }
  for (const feld of Object.keys(basis.vorauszahlungenFolgejahr) as (keyof JahresendEingaben['vorauszahlungenFolgejahr'])[]) {
    const wert = ist?.vorauszahlungenFolgejahr.wert?.[feld]
    if (wert != null) basis.vorauszahlungenFolgejahr[feld] = wert
  }
  const { revision: _revision, vergleich: _vergleich, ...vergleich } = (plan?.vergleich ?? {}) as JahresendPlan
  return { ...basis, ...plan, jahr, vergleich: plan?.vergleich ? { ...grundwerte(jahr), ...vergleich, jahr } : null }
}
export function eingaben(plan: JahresendPlan): JahresendEingaben {
  const { materialAktiv, lizenzAktiv, investitionsabzugAktiv, zusatzAbschreibungAktiv, vergleich: _vergleich, revision: _revision, ...werte } = plan
  return {
    ...werte,
    material: materialAktiv === false ? 0 : werte.material,
    familienLizenz: { ...werte.familienLizenz, betragJahr: lizenzAktiv === false ? 0 : werte.familienLizenz.betragJahr },
    investitionsabzug: investitionsabzugAktiv === false ? 0 : werte.investitionsabzug,
    zusatzAbschreibung: zusatzAbschreibungAktiv === false ? 0 : werte.zusatzAbschreibung,
  }
}
export function vergleichText(aktuell: Ergebnis, vergleich: Ergebnis): string {
  const abstand = aktuell.familie - vergleich.familie
  return Math.abs(abstand) < 50 ? 'so viel wie der Vergleich'
    : `${euro(Math.abs(abstand))} ${abstand < 0 ? 'weniger' : 'mehr'} als der Vergleich`
}
export function hinweise(r: Ergebnis, s: JahresendEingaben): { kategorie: Kategorie; text: string }[] {
  const texte: { kategorie: Kategorie; text: string }[] = []
  if (r.leer.plan) texte.push({ kategorie: 'risiko', text: `Das freie Geld reicht nicht durch ${s.jahr + 1}: ${r.leer.plan.text}.` })
  if (r.ungedeckt > 0) texte.push({ kategorie: 'risiko', text: `${euro(r.ungedeckt)} Nachzahlung sind nicht zurückgelegt.` })
  for (const p of r.pflichtOffen) texte.push({ kategorie: 'verschoben', text: `Pflichtzahlung „${p.name || 'Ohne Bezeichnung'}“ ist verschoben und wird im Januar des Folgejahrs berücksichtigt.` })
  if (r.vzLuecke > 0) texte.push({ kategorie: 'risiko', text: `Vorauszahlungs-Lücke: ${euro(r.vzLuecke)}.${s.vzLueckeRuecklage ? ' Monatliche Rücklage ist berücksichtigt.' : ' Dafür ist keine Rücklage eingeplant.'}` })
  if (r.verschoben > 0) texte.push({ kategorie: 'verschoben', text: 'Ein Teil der Entlastung verschiebt Steuerbelastung in spätere Jahre.' })
  if (s.familienLizenz.betragJahr > 0) texte.push({ kategorie: 'familie', text: `Vergütung nach geschätzter Steuer beim Empfänger: ${euro(r.familienNetto)}.` })
  return texte
}

export interface Linie {
  id: string; name: string; titel: string; farbe: string; dick: number; werte: number[]; strich?: string
  verlauf?: Ergebnis['plan']; marker?: Ergebnis['leer']['plan']
}
export function linien(r: Ergebnis, s: JahresendEingaben, vergleich?: Ergebnis): Linie[] {
  const reihe = (v: Ergebnis['plan']) => [r.start, ...v.monat.map(m => m.saldo)]
  return [
    { id: 'plan', name: `Normales Jahr: ${euro(s.ueberschussPlanMonat)} je Monat rein`,
      titel: `Was ${s.jahr + 1} jeden Monat reinkommt: Einnahmen ohne Umsatzsteuer, abzüglich Ware. Fixkosten, Entnahme und Steuer-Vorauszahlungen zieht der Rechner selbst ab.`,
      farbe: 'var(--je-primary-l)', dick: 2.5, werte: reihe(r.plan), verlauf: r.plan, marker: r.leer.plan },
    { id: 'ruhig', name: `Schwaches Jahr: ${euro(Math.min(s.ueberschussRuhigMonat, s.ueberschussPlanMonat))} je Monat rein`,
      titel: 'Ein Jahr mit deutlich weniger Verkäufen, etwa ohne Produktstart oder große Aktion. Gleiche Rechnung wie das normale Jahr.',
      farbe: kategorieFarbe('familie'), strich: '9 3', dick: 2, werte: reihe(r.ruhig), verlauf: r.ruhig, marker: r.leer.ruhig },
    { id: 'notfall', name: 'Ab Januar keine Einnahmen mehr',
      titel: 'Zeigt, wie lange das Geld reicht, wenn ab Januar nichts mehr reinkommt und die Kosten weiterlaufen.',
      farbe: 'var(--je-muted)', strich: '5 4', dick: 1.5, werte: reihe(r.notfall), verlauf: r.notfall, marker: r.leer.notfall },
    ...(vergleich ? [{ id: 'vergleich', name: 'Gemerkter Vergleich', titel: 'Der zuvor gemerkte Plan zum Vergleich.',
      farbe: 'var(--jahresend-est)', strich: '2 3', dick: 1.5, werte: [vergleich.start, ...vergleich.plan.monat.map(m => m.saldo)],
      verlauf: vergleich.plan, marker: vergleich.leer.plan }] : []),
    { id: 'konto', name: 'Kontostand mit Steuerrücklage',
      titel: `Was auf dem Konto liegt, solange die Rücklage für die Steuer ${s.jahr} noch nicht abgebucht ist.`,
      farbe: 'var(--jahresend-soli)', dick: 1.5, werte: reihe(r.plan).map(v => v + r.ruecklage) },
    { id: 'entnahmen', name: 'An dich entnommen (Summe)', titel: `Deine Entnahmen ${s.jahr + 1} zusammengezählt: das ist privat bei dir angekommen.`,
      farbe: kategorieFarbe('verschoben'), dick: 1.5, werte: Array.from({ length: 13 }, (_, i) => i * s.entnahmeMonat) },
  ]
}
export const kEur = (wert: number) => Math.abs(wert) < 950 ? '0' : `${wert < 0 ? '−' : ''}${Math.round(Math.abs(wert) / 1000)}k`
export function skalierung(reihen: number[][], kappen = true) {
  const werte = reihen.flat()
  let max = Math.max(1000, ...werte), min = Math.min(0, ...werte)
  const boden = -Math.max(max * 0.6, 10000)
  const abgeschnitten = kappen && min < boden
  if (kappen) min = Math.max(min, boden)
  const pad = (max - min) * 0.06
  max += pad
  if (min < 0) min -= pad
  const roh = (max - min) / 4, e = Math.pow(10, Math.floor(Math.log10(roh)))
  const schritt = e * (roh / e > 5 ? 10 : roh / e > 2 ? 5 : 2)
  const raster: number[] = []
  for (let v = Math.ceil(min / schritt) * schritt; v <= max; v += schritt) if (Math.abs(v) > 1) raster.push(v)
  return { x: (monat: number) => 46 + monat * (720 - 46 - 14) / 12,
    y: (wert: number) => 30 + (max - wert) * (262 - 30 - 22) / (max - min), min, max, raster, abgeschnitten }
}
export function linienpunkte(werte: number[], x: (i: number) => number, y: (v: number) => number) {
  return werte.map((v, i) => `${x(i)},${y(v)}`).join(' ')
}

/** Serialisiert PUTs; ein älterer Abschluss darf neuere Änderungen nicht als gespeichert melden. */
export function autospeicher<T>(speichern: (stand: T) => Promise<unknown>, status: (text: string) => void) {
  let timer: ReturnType<typeof setTimeout> | undefined
  let neu: { stand: T; version: number } | undefined
  let gesperrt = false
  let version = 0
  let kette = Promise.resolve()
  const flush = () => {
    clearTimeout(timer)
    const auftrag = neu
    if (gesperrt || !auftrag) return kette
    neu = undefined
    kette = kette.then(async () => {
      if (gesperrt) return
      status('Speichert …')
      try {
        await speichern(auftrag.stand)
        if (auftrag.version === version) status('gespeichert')
      } catch (fehler) {
        if (typeof fehler === 'object' && fehler !== null && 'status' in fehler && fehler.status === 409) {
          gesperrt = true
          neu = undefined
          clearTimeout(timer)
          status('In einem anderen Tab geändert: bitte neu laden')
        } else if (auftrag.version === version) status('Fehler')
      }
    })
    return kette
  }
  return {
    ändern(stand: T) {
      if (gesperrt) return
      neu = { stand, version: ++version }
      status('Ungespeicherte Änderungen')
      clearTimeout(timer)
      timer = setTimeout(flush, 800)
    },
    flush,
  }
}
