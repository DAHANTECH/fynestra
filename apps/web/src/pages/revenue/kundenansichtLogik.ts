import type { Grundlage, KundenansichtKunde } from '@/lib/api/kundenansicht'

export const GRUNDLAGE_LABEL: Record<Grundlage, string> = {
  einwilligung: 'Einwilligung',
  bestandskunde_7_3: 'Bestandskunde § 7 Abs. 3 UWG',
  widerspruch: 'Widerspruch',
  grundlage_fehlt: 'Grundlage fehlt',
  ohne_email: 'Ohne E-Mail',
}

export const GRUNDLAGE_REIHENFOLGE: Grundlage[] = [
  'einwilligung', 'bestandskunde_7_3', 'grundlage_fehlt', 'widerspruch', 'ohne_email',
]

/** Kartenausschnitt Deutschland, Österreich, Schweiz (feste Grenzen, damit die Karte stabil bleibt). */
export const KARTE = { latMin: 45.7, latMax: 55.1, lonMin: 5.8, lonMax: 17.3 }

/** Abstandstreue genug für die Übersicht: Längengrade mit dem Kosinus der Kartenmitte gestaucht. */
export function projiziere(lat: number, lon: number, breite: number) {
  const mitte = ((KARTE.latMin + KARTE.latMax) / 2) * Math.PI / 180
  const spanneX = (KARTE.lonMax - KARTE.lonMin) * Math.cos(mitte)
  const spanneY = KARTE.latMax - KARTE.latMin
  const hoehe = breite * spanneY / spanneX
  return {
    x: ((lon - KARTE.lonMin) * Math.cos(mitte) / spanneX) * breite,
    y: ((KARTE.latMax - lat) / spanneY) * hoehe,
    hoehe,
  }
}

/** Pixel je Kilometer in derselben Projektion (für den Umkreis). */
export function pixelJeKm(breite: number) {
  const mitte = ((KARTE.latMin + KARTE.latMax) / 2) * Math.PI / 180
  const spanneKm = (KARTE.lonMax - KARTE.lonMin) * Math.cos(mitte) * 111.32
  return breite / spanneKm
}

export interface KartenPunkt {
  schlüssel: string
  land: string
  plz: string
  lat: number
  lon: number
  anzahl: number
}

/** Ein Punkt je Land und PLZ: die Karte zeigt Häufungen, keine einzelnen Personen. */
export function kartenPunkte(kunden: KundenansichtKunde[]): KartenPunkt[] {
  const punkte = new Map<string, KartenPunkt>()
  for (const k of kunden) {
    if (k.lat == null || k.lon == null || !k.land || !k.plz) continue
    const schlüssel = `${k.land}-${k.plz.trim()}`
    const vorhanden = punkte.get(schlüssel)
    if (vorhanden) vorhanden.anzahl += 1
    else punkte.set(schlüssel, { schlüssel, land: k.land, plz: k.plz.trim(), lat: k.lat, lon: k.lon, anzahl: 1 })
  }
  return [...punkte.values()].sort((a, b) => a.anzahl - b.anzahl)
}

export function punktRadius(anzahl: number) {
  return Math.min(9, 2.5 + Math.sqrt(anzahl) * 1.5)
}

/** Umkreis-Eingabe prüfen, bevor sie angewendet wird. */
export function prüfeUmkreis(land: 'DE' | 'AT' | 'CH', plz: string, radius: string): string | null {
  const p = plz.trim()
  const r = Number(radius.replace(',', '.'))
  if (!p && !radius.trim()) return null
  if (!(land === 'DE' ? /^\d{5}$/ : /^\d{4}$/).test(p)) {
    return land === 'DE' ? 'PLZ mit fünf Ziffern angeben.' : 'PLZ mit vier Ziffern angeben.'
  }
  if (!Number.isFinite(r) || r <= 0 || r > 1000) return 'Radius zwischen 1 und 1000 km angeben.'
  return null
}
