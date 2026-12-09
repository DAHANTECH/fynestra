import type { TaxClassificationResponse } from '@/lib/api/taxReport'
import { MONATE } from '@/lib/period'
import { assessEinreichbarkeit, type Verdikt } from '@/pages/tax-package/ustvaForm'

// Reine Fachlogik fuer das tax-Modul (Abgeben & Abschluss): leitet aus den
// periodischen tax-report-Antworten die Jahres-Datenreife-Uebersicht ab - entweder
// quartalsweise (4 Perioden) ODER monatlich (12 Perioden). KEIN eigener Backend-
// Aufruf, KEINE zweite Einreichbarkeits-Wahrheit - die kanonische Logik
// assessEinreichbarkeit aus tax-package wird bewusst wiederverwendet (das Cockpit
// ist der Jahres-Meta-Blick auf dieselben UVA-Perioden, nicht eine zweite Bewertung).
// Diese Datei formt nur die bereits berechneten Werte um.
//
// WICHTIG (Datenwahrheit): Die Zahllast einer Periode ist nur dann belastbar, wenn
// die Periode 'einreichbar' ist. Bei 'offen' sind Ausgangsumsaetze noch nicht
// klassifiziert -> die Zahllast ist untererfasst und darf nicht als finale Zahl
// gelesen werden. Das Cockpit kennzeichnet das (zahllastBelastbar) und summiert auf
// Jahresebene NUR die einreichbaren Perioden.

/** Granularitaet der Cockpit-Sicht: vier Quartale ODER zwoelf Monate. */
export type CockpitGran = 'quartal' | 'monat'

export interface CockpitRow {
  gran: CockpitGran
  /** Periodenindex: Quartal 1..4 ODER Monat 1..12. */
  periode: number
  /** Anzeige-Label, z.B. 'Q1' bzw. 'Januar'. */
  label: string
  verdikt: Verdikt
  /** ustva.summen.zahllast der Periode (>= 0 Zahllast, < 0 Erstattung). */
  zahllast: number
  /** Nur bei verdikt 'einreichbar' true - sonst ist die Zahllast untererfasst. */
  zahllastBelastbar: boolean
  /** Offene Posten: nicht klassifizierte Ausgaenge + ungeklaerte auslaendische USt. */
  offeneCount: number
  /** Menschlich lesbare Gruende, warum (noch) nicht einreichbar. Leer bei 'einreichbar'/'leer'. */
  gruende: string[]
}

/**
 * Baut die Cockpit-Zeile einer Periode aus der bestehenden classification-Antwort.
 * Die Antwort muss mit dem passenden Zeitraum abgefragt worden sein (quarter==periode
 * bei 'quartal', month==periode bei 'monat').
 */
export function buildCockpitRow(gran: CockpitGran, periode: number, data: TaxClassificationResponse): CockpitRow {
  const status = assessEinreichbarkeit(data)
  return {
    gran,
    periode,
    label: gran === 'quartal' ? `Q${periode}` : MONATE[periode - 1],
    verdikt: status.verdikt,
    zahllast: data.ustva.summen.zahllast,
    zahllastBelastbar: status.verdikt === 'einreichbar',
    offeneCount: status.ausgangOffenCount + status.vorsteuerReviewCount,
    gruende: status.gruende,
  }
}

/**
 * Erwartete Periodenzahl je Granularitaet - die Basis fuer die Jahres-Vollstaendigkeit.
 * Quartalsweise vier, monatlich zwoelf. Diese Map ist die EINZIGE Stelle, an der die
 * Vollstaendigkeitsbasis definiert wird (sie wird ueber summary.erwartet auch an die
 * UI durchgereicht, damit der Nenner "X / N" nicht an zweiter Stelle hartkodiert wird).
 */
const PERIODEN_PRO_JAHR: Record<CockpitGran, number> = { quartal: 4, monat: 12 }

export interface CockpitSummary {
  /** Anzahl Perioden je Verdikt. */
  einreichbar: number
  offen: number
  leer: number
  /** Summe der Zahllast NUR der einreichbaren (belastbaren) Perioden. */
  zahllastEinreichbar: number
  /** Erwartete Periodenzahl der Granularitaet (4 ODER 12) - fuer die ehrliche "X / N"-Anzeige. */
  erwartet: number
  /** true NUR, wenn alle erwarteten Perioden vorliegen UND alle einreichbar sind (Jahressumme dann vollstaendig). */
  alleEinreichbar: boolean
}

/**
 * Aggregiert die Periodenzeilen zu einer ehrlichen Jahres-Zusammenfassung. Die
 * Jahres-Zahllast summiert bewusst NUR einreichbare Perioden - offene Perioden sind
 * untererfasst und wuerden eine zu niedrige Jahreslast vortaeuschen.
 *
 * Vollstaendigkeit (alleEinreichbar) verlangt die VOLLE Periodenbasis der Granularitaet
 * (4 Quartale ODER 12 Monate). Eine Teilmenge darf nie als ganzes Jahr "gesamt" gelten -
 * sonst wuerde Untererfassung als Vollstaendigkeit vorgetaeuscht.
 */
export function buildCockpitSummary(rows: CockpitRow[], gran: CockpitGran): CockpitSummary {
  const erwartet = PERIODEN_PRO_JAHR[gran]
  const einreichbar = rows.filter(r => r.verdikt === 'einreichbar')
  return {
    einreichbar: einreichbar.length,
    offen: rows.filter(r => r.verdikt === 'offen').length,
    leer: rows.filter(r => r.verdikt === 'leer').length,
    zahllastEinreichbar: einreichbar.reduce((s, r) => s + r.zahllast, 0),
    erwartet,
    alleEinreichbar: rows.length === erwartet && einreichbar.length === erwartet,
  }
}
