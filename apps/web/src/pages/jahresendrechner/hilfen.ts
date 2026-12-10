import { rechne, type JahresendEingaben, type Kategorie } from './modell'
import type { JahresendIst, JahresendPlan } from '@/lib/api/jahresendrechner'

export const euro = (wert: number) => new Intl.NumberFormat('de-DE', {
  style: 'currency', currency: 'EUR', maximumFractionDigits: 0,
}).format(wert)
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
  ['ueberschussRuhigMonat', 'ueberschussRuhigMonat', 'Überschuss ohne großen Launch / Monat'],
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
  return { ...basis, ...plan, jahr, vergleich: plan?.vergleich ? { ...grundwerte(jahr), ...plan.vergleich, jahr } : null }
}
export function eingaben(plan: JahresendPlan): JahresendEingaben {
  const { materialAktiv, vergleich: _vergleich, ...werte } = plan
  return { ...werte, material: materialAktiv === false ? 0 : werte.material }
}
export function vergleichText(aktuell: Ergebnis, vergleich: Ergebnis): string {
  const abstand = aktuell.plan.monat[11].saldo - vergleich.plan.monat[11].saldo
  return `${euro(Math.abs(abstand))} ${abstand < 0 ? 'weniger' : 'mehr'} als der Vergleich (Ende Folgejahr)`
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
  id: string; name: string; farbe: string; werte: number[]; strich?: string
  verlauf?: Ergebnis['plan']; marker?: Ergebnis['leer']['plan']
}
export function linien(r: Ergebnis, s: JahresendEingaben, vergleich?: Ergebnis): Linie[] {
  const reihe = (v: Ergebnis['plan']) => [r.start, ...v.monat.map(m => m.saldo)]
  return [
    { id: 'plan', name: 'Plan', farbe: 'var(--color-accent-text)', werte: reihe(r.plan), verlauf: r.plan, marker: r.leer.plan },
    { id: 'ruhig', name: 'Ohne großen Launch', farbe: kategorieFarbe('familie'), strich: '8 4', werte: reihe(r.ruhig), verlauf: r.ruhig, marker: r.leer.ruhig },
    { id: 'notfall', name: 'Notfall', farbe: 'var(--color-text-secondary)', strich: '3 4', werte: reihe(r.notfall), verlauf: r.notfall, marker: r.leer.notfall },
    ...(vergleich ? [{ id: 'vergleich', name: 'Vergleich', farbe: kategorieFarbe('gespart'), strich: '10 3 2 3', werte: [vergleich.start, ...vergleich.plan.monat.map(m => m.saldo)], verlauf: vergleich.plan, marker: vergleich.leer.plan }] : []),
    { id: 'konto', name: 'Kontostand mit Steuerrücklage', farbe: 'var(--color-text-muted)', strich: '2 2', werte: reihe(r.plan).map(v => v + r.ruecklage) },
    { id: 'entnahmen', name: 'Summe Entnahmen', farbe: kategorieFarbe('verschoben'), werte: Array.from({ length: 13 }, (_, i) => i * s.entnahmeMonat) },
  ]
}
export function skalierung(reihen: number[][], breite = 980) {
  const werte = reihen.flat()
  const oben = Math.max(1, ...werte), unten = Math.min(0, ...werte)
  const abstand = (oben - unten) * 0.15
  const min = unten - abstand, max = oben + abstand
  return { x: (monat: number) => 55 + monat * (breite - 145) / 12, y: (wert: number) => 18 + (max - wert) / (max - min) * 180, min, max }
}
export function linienpunkte(werte: number[], x: (i: number) => number, y: (v: number) => number) {
  return werte.map((v, i) => `${x(i)},${y(v)}`).join(' ')
}

/** Serialisiert PUTs; ein älterer Abschluss darf neuere Änderungen nicht als gespeichert melden. */
export function autospeicher<T>(speichern: (stand: T) => Promise<unknown>, status: (text: string) => void) {
  let timer: ReturnType<typeof setTimeout> | undefined
  let neu: { stand: T; version: number } | undefined
  let version = 0
  let kette = Promise.resolve()
  const flush = () => {
    clearTimeout(timer)
    const auftrag = neu
    if (!auftrag) return kette
    neu = undefined
    kette = kette.then(async () => {
      status('Speichert …')
      try {
        await speichern(auftrag.stand)
        if (auftrag.version === version) status('gespeichert')
      } catch {
        if (auftrag.version === version) status('Fehler')
      }
    })
    return kette
  }
  return {
    ändern(stand: T) {
      neu = { stand, version: ++version }
      status('Ungespeicherte Änderungen')
      clearTimeout(timer)
      timer = setTimeout(flush, 800)
    },
    flush,
  }
}


/** Endwerte bleiben auch bei identischen oder sehr nahen Salden einzeln lesbar. */
export function endBeschriftungen(reihen: Linie[], y: (wert: number) => number): Record<string, number> {
  const sortiert = reihen.map(r => ({ id: r.id, y: y(r.werte[12]) })).sort((a, b) => a.y - b.y)
  let vorher = 0
  const punkte = sortiert.map(r => {
    vorher = Math.max(r.y, vorher + 15)
    return { ...r, y: vorher }
  })
  const versatz = Math.max(0, (punkte[punkte.length - 1]?.y ?? 0) - 205)
  return Object.fromEntries(punkte.map(p => [p.id, p.y - versatz]))
}
