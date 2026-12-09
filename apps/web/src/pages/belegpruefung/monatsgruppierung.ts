/**
 * Monatsgruppierung der Seitenspalte samt den Kontobewegungs-Zahlen ihrer Köpfe.
 *
 * Reine Funktionen, keine React-Abhängigkeit - dieselbe Trennung wie
 * `vorbelegung.ts`, `tastatur.ts` und `autosaveWarteschlange.ts`. Die
 * Vermerkstexte entstehen hier und nicht im View, weil sie fachliche Aussagen
 * über die Datenlage sind ("ohne Kontodaten", "nur N von M Monaten") und nicht
 * bloss Beschriftung.
 *
 * ⛔ Zwei Dinge, die man beim Lesen leicht falsch annimmt:
 *
 * 1. **Der Monat kommt aus `fall.monat`, NIE aus `periode_von`.** Letzteres
 *    trägt den Zeitraum des Prüflaufs. Eine Gruppierung darauf täuschte eine chronologische
 *    Feingliederung vor, die die Daten nicht hergeben.
 * 2. **Die Zahlen sagen nichts über den einzelnen Fall.** Es sind die globalen
 *    Monatssummen des Kontos, gruppiert nach dem Belegdatum. Eine Relation
 *    Beleg -> Kontoumsatz existiert nicht. Deshalb heisst es in der Oberfläche
 *    "Kontobewegungen" und nicht "Belege".
 */
import { fmtEur } from '../../lib/format'
import type { Fall, JahresZahlen, Monatsbilanz, MonatsZahlen } from '../../lib/api/belegpruefung'

/** Schlüssel der Gruppe für Fälle, deren Belege kein Datum tragen. */
export const OHNE_DATUM = 'ohne-datum'

const MONATSNAMEN = [
  'Januar', 'Februar', 'März', 'April', 'Mai', 'Juni',
  'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember',
]

/** '2025-10' -> 'Oktober 2025'. Unbekanntes Format bleibt unverändert stehen. */
export function monatsTitel(monat: string): string {
  const [jahr, nummer] = monat.split('-')
  const name = MONATSNAMEN[Number(nummer) - 1]
  return name ? `${name} ${jahr}` : monat
}

/** '2026-08-13' -> 'bis 13.08.' - der angefangene letzte Buchungsmonat. */
export function bisText(datum: string): string {
  const [, monat, tag] = datum.split('-')
  return monat && tag ? `bis ${tag}.${monat}.` : `bis ${datum}`
}

export interface KopfZahlen {
  ein: number
  aus: number
  saldo: number
  /** Ehrliche Hinweise zur Datenlage; leer, wenn der Zeitraum vollständig gedeckt ist. */
  vermerke: string[]
  /** false = für diesen Zeitraum gibt es gar keine Kontobewegungen; Beträge nicht anzeigen. */
  hatDaten: boolean
}

function ohneRichtungVermerk(anzahl: number, summe: number): string[] {
  if (anzahl <= 0) return []
  // Diese Zeilen stecken in KEINER der drei Zahlen, weil ihre Richtung fehlt.
  // Sie wegzulassen liesse den Zeitraum vollständig aussehen, obwohl Beträge
  // fehlen - genau die stille Fehlmenge, die hier vermieden werden soll.
  return [`${anzahl} ${anzahl === 1 ? 'Bewegung' : 'Bewegungen'} ohne Richtung (${fmtEur(summe)})`]
}

export function monatsZahlen(monat: MonatsZahlen): KopfZahlen {
  const vermerke: string[] = []
  if (monat.status === 'keine') vermerke.push('ohne Kontodaten')
  else if (monat.status === 'teil' && monat.bis) vermerke.push(bisText(monat.bis))
  vermerke.push(...ohneRichtungVermerk(monat.ohne_richtung_anzahl, monat.ohne_richtung_summe))
  return {
    ein: monat.ein,
    aus: monat.aus,
    saldo: monat.saldo,
    vermerke,
    hatDaten: monat.status !== 'keine',
  }
}

export function jahresZahlen(jahr: JahresZahlen): KopfZahlen {
  const vermerke: string[] = []
  if (jahr.monate_mit_daten === 0) {
    vermerke.push('ohne Kontodaten')
  } else if (jahr.monate_mit_daten < jahr.monate_gesamt) {
    // Der Nenner ist die Zahl der Fall-Monate dieses Jahres, NICHT 12 - genau
    // die Monate, die in der Seitenspalte auch als Gruppe stehen.
    vermerke.push(`nur ${jahr.monate_mit_daten} von ${jahr.monate_gesamt} Monaten mit Kontodaten`)
  }
  // Ein angefangener Monat macht auch die JAHRESsumme unvollständig. Ohne diesen
  // Vermerk sähe ein Jahr, dessen Monate alle Kontodaten haben, vollständig aus,
  // obwohl es nur bis zum letzten Buchungstag reicht - die Lücke stünde dann nur
  // in der Monatszeile, nicht dort, wo summiert wird.
  const angefangen = jahr.monate.find(m => m.status === 'teil' && m.bis)
  if (angefangen?.bis) vermerke.push(bisText(angefangen.bis))
  vermerke.push(...ohneRichtungVermerk(jahr.ohne_richtung_anzahl, jahr.ohne_richtung_summe))
  return {
    ein: jahr.ein,
    aus: jahr.aus,
    saldo: jahr.saldo,
    vermerke,
    hatDaten: jahr.monate_mit_daten > 0,
  }
}

/**
 * Zahlen zu einem Gruppenschlüssel, oder null wenn es keine gibt.
 *
 * `null` heisst "für diesen Zeitraum liegt keine Bilanz vor" und ist etwas
 * anderes als `hatDaten: false` ("Bilanz vorhanden, aber keine Kontobewegung").
 * Der Unterschied zählt: eine noch nicht geladene Bilanz darf nicht wie ein
 * leerer Monat aussehen.
 */
export function zahlenFuerGruppe(
  bilanz: Monatsbilanz | undefined,
  modus: 'monat' | 'jahr',
  schlüssel: string,
): KopfZahlen | null {
  if (!bilanz || schlüssel === OHNE_DATUM) return null
  if (modus === 'jahr') {
    const jahr = bilanz.jahre.find(j => j.jahr === schlüssel)
    return jahr ? jahresZahlen(jahr) : null
  }
  for (const jahr of bilanz.jahre) {
    const treffer = jahr.monate.find(m => m.monat === schlüssel)
    if (treffer) return monatsZahlen(treffer)
  }
  return null
}

export interface MonatsGruppe {
  schlüssel: string
  titel: string
  faelle: Fall[]
}

/** Granularität der Zeitgruppierung. Beide leiten sich aus `fall.monat` ab. */
export type Zeitraster = 'monat' | 'jahr'

/** Der Gruppenschlüssel eines Falls im gewünschten Raster, oder OHNE_DATUM. */
export function zeitSchlüssel(fall: Fall, raster: Zeitraster): string {
  if (!fall.monat) return OHNE_DATUM
  return raster === 'jahr' ? fall.monat.slice(0, 4) : fall.monat
}

/**
 * Fälle nach ihrem Belegdatum gruppieren - je nach Raster monats- oder jahresweise.
 *
 * ⛔ BEIDE Raster leiten sich aus `fall.monat` ab, nie aus `periode_von`. Der
 * Jahr-Modus tat das früher und geriet damit in Widerspruch zu den Zahlen in
 * seinem eigenen Gruppenkopf: die Kontobewegungen eines Jahres kommen aus den
 * Belegdatum-Monaten, der Gruppenkopf zählte aber Fälle nach Prüflauf-Jahr. Der
 * Kopf beschrieb damit eine andere Fallmenge als die Zahlen darunter.
 *
 * Fälle ohne Datum bekommen KEINEN geratenen Zeitraum, sondern eine eigene
 * Gruppe am Ende, damit sie auch ohne Zeitzuordnung sichtbar bleiben. Innerhalb einer Gruppe wird nach Fall-Kennung sortiert, damit
 * die Reihenfolge über Neuladen hinweg stabil bleibt.
 */
export function monatsGruppen(
  faelle: Fall[],
  neuesteZuerst: boolean,
  raster: Zeitraster = 'monat',
): MonatsGruppe[] {
  const nachMonat = new Map<string, Fall[]>()
  const ohneDatum: Fall[] = []
  for (const fall of faelle) {
    if (!fall.monat) {
      ohneDatum.push(fall)
      continue
    }
    const gruppe = zeitSchlüssel(fall, raster)
    const bisher = nachMonat.get(gruppe)
    if (bisher) bisher.push(fall)
    else nachMonat.set(gruppe, [fall])
  }

  const monate = [...nachMonat.keys()].sort((a, b) =>
    neuesteZuerst ? b.localeCompare(a) : a.localeCompare(b))

  const gruppen: MonatsGruppe[] = monate.map(monat => {
    // Erst chronologisch nach Belegmonat, dann stabil nach Kennung - DANACH bei
    // Bedarf umdrehen. Im Jahr-Raster enthält eine Gruppe mehrere Monate; ohne
    // den Monatsvergleich drehte `neuesteZuerst` dort nur Kennungen statt der
    // Chronologie, und Pfeilnavigation wie Auto-Advance folgen dieser flachen
    // Reihenfolge. Im Monats-Raster tragen alle Fälle denselben Monat, dort
    // entscheidet allein die Kennung.
    const sortiert = [...(nachMonat.get(monat) ?? [])].sort((a, b) => {
      const zeitA = a.monat ?? ''
      const zeitB = b.monat ?? ''
      if (zeitA !== zeitB) return zeitA < zeitB ? -1 : 1
      return a.id < b.id ? -1 : a.id > b.id ? 1 : 0
    })
    return {
      schlüssel: monat,
      titel: raster === 'jahr' ? monat : monatsTitel(monat),
      faelle: neuesteZuerst ? sortiert.reverse() : sortiert,
    }
  })

  if (ohneDatum.length) {
    const sortiert = [...ohneDatum].sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))
    gruppen.push({
      schlüssel: OHNE_DATUM,
      titel: 'Ohne Datum',
      faelle: neuesteZuerst ? sortiert.reverse() : sortiert,
    })
  }
  return gruppen
}
