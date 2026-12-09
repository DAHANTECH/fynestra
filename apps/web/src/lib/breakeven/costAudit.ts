/**
 * Rhythmus-Plausibilität der Jahres-Monatswerte (m24/m25/m26).
 *
 * Die Felder m{jahr} sind laut Typvertrag "Euro / Monat". Beim CSV-Import wird der übergebene
 * Betrag aber ungeprüft in die Jahresspalte geschrieben (breakeven_import_repo), und beim
 * Nachpflegen per Hand passiert dasselbe. Dadurch steht bei Posten mit Jahres- oder
 * Einzelzahlung der VOLLE Betrag als Monatswert - und weil die Break-Even-Engine mit
 * `fMon * 12` rechnet, wird ein Jahresposten bis zu zwölffach überzeichnet.
 *
 * Diese Prüfung stellt den gespeicherten Monatswert dem Durchschnitt aus den echten
 * Bankreihen (month_amounts) gegenüber. Sie KORRIGIERT bewusst nichts: ein Posten, der erst
 * mitten im Jahr beginnt (neue Miete ab Mai), hat zu Recht einen höheren Monatswert als den
 * Jahresdurchschnitt. Nur ein Mensch kann das unterscheiden, deshalb meldet die Prüfung den
 * Widerspruch mit beiden Zahlen und dem Zahlungsmuster - Datenwahrheit vor Bequemlichkeit.
 */

import type { FreqOverride } from './freq'

/** Toleranz, damit Rundung und Cent-Differenzen keinen Befund erzeugen. */
const REL_TOLERANZ = 0.05
const ABS_TOLERANZ_EUR = 1

export type AuditJahr = '24' | '25' | '26'

export interface AuditItem {
  id: string
  name: string
  active: boolean
  m24: number
  m25: number
  m26: number
  month_amounts?: Record<string, number[]>
  /**
   * Expliziter Rhythmus des Postens. Er entscheidet, worauf sich der gespeicherte Monatswert
   * bezieht, und damit, wogegen geprüft wird. Ohne ihn meldet die Prüfung eine korrekt
   * eingetragene Jahreslizenz als zu niedrig - der Betrag ist dann bewusst ein Zwölftel und
   * nicht der Schnitt der erfassten Monate. Kanonischer Typ aus `freq.ts`, damit hier keine
   * zweite Wahrheit über den erlaubten Wertebereich entsteht.
   */
  freq_override?: FreqOverride
}

export interface RhythmusBefund {
  id: string
  name: string
  jahr: AuditJahr
  /** Was in der Spalte m{jahr} steht - laut Typvertrag ein Monatswert. */
  gespeichert: number
  /** Summe der echten Zahlungen dieses Jahres. */
  istSumme: number
  /** Anzahl erfasster Monate in der Reihe (2026 ist unterjährig). */
  monateErfasst: number
  /** Anzahl Monate mit einer Zahlung > 0. */
  monateMitZahlung: number
  /**
   * Der Monatswert, den die Reihe hergibt - die Bezugsgrösse der Prüfung.
   * Ohne Rhythmus-Override: istSumme / monateErfasst.
   * Bei `freq_override='jahr'`: istSumme / 12, weil sich eine Jahreszahlung auf zwölf Monate
   * verteilt und nicht auf die Zahl der erfassten Monate.
   */
  ausReihe: number
  /**
   * gespeichert / ausReihe. Rund 12 heisst: Jahresbetrag steht als Monatswert.
   * null, wenn ausReihe 0 ist - das tritt bei einer Reihe aus lauter Nullen ein (Posten mit
   * Betrag, aber ohne erfasste Zahlung). Negative Monatswerte gibt es nicht, die API weist
   * sie ab (routes/breakeven.py, _amounts_finite_nonneg), deshalb ist eine Nullsumme immer
   * exakt 0 und braucht keine Gleitkomma-Toleranz.
   */
  faktor: number | null
  /** Jahreswirkung der Abweichung: (gespeichert - ausReihe) * 12. */
  abweichungJahr: number
}

/**
 * Prüft einen einzelnen Jahrgang eines Postens. Gibt null NUR zurück, wenn es keine Datenbasis
 * gibt (keine oder leere Reihe) oder die Abweichung innerhalb der Toleranz liegt.
 *
 * Bewusst NICHT ausgeschlossen werden: ein gespeicherter Wert von 0 bei vorhandenen Zahlungen
 * (der Posten wird dann mit 0 EUR angesetzt, obwohl Geld fliesst - dieselbe Klasse Datenfehler,
 * nur mit umgekehrtem Vorzeichen) und eine Reihe aus lauter Nullen bei gesetztem Betrag (die
 * Engine rechnet dann Kosten hoch, denen keine Zahlung gegenübersteht). Ein Guard, der beides
 * verwirft, verwechselt "kein Befund" mit "keine Datenbasis".
 */
export function befundJahr(item: AuditItem, jahr: AuditJahr): RhythmusBefund | null {
  const reihe = item.month_amounts?.[jahr]
  if (!reihe || reihe.length === 0) return null

  const istSumme = reihe.reduce((s, v) => s + v, 0)
  const gespeichert = jahr === '24' ? item.m24 : jahr === '25' ? item.m25 : item.m26

  // Bei ausgewiesener Jahreszahlung ist der korrekte Monatswert ein Zwölftel des Jahresbetrags,
  // nicht der Schnitt der erfassten Monate. Sonst meldet die Prüfung genau die Posten, die
  // jemand gerade richtiggestellt hat.
  //
  // ⛔ 'once' bekommt bewusst KEINE Sonderbehandlung. Naheliegend wäre, einen einmaligen Posten
  // von der Prüfung auszunehmen - er hat ja keinen Rhythmus. Das wäre aber falsch, solange
  // `firmYearSum` (engine.ts) jeden aktiven Posten summiert, ohne `once` oder `freq_override`
  // anzusehen, und der Break-Even das Ergebnis mal zwölf nimmt. Ein Einmalbetrag als Monatswert
  // ist damit die stärkste Überzeichnung überhaupt - genau die, die gemeldet werden muss.
  const teiler = item.freq_override === 'jahr' ? 12 : reihe.length
  const ausReihe = istSumme / teiler

  // Beide Seiten ohne Betrag: nichts zu vergleichen, kein Datenfehler.
  if (gespeichert === 0 && ausReihe === 0) return null

  const diff = Math.abs(gespeichert - ausReihe)
  const bezug = Math.max(Math.abs(gespeichert), Math.abs(ausReihe))
  if (diff <= ABS_TOLERANZ_EUR || diff / bezug <= REL_TOLERANZ) return null

  return {
    id: item.id,
    name: item.name,
    jahr,
    gespeichert,
    istSumme,
    monateErfasst: reihe.length,
    monateMitZahlung: reihe.filter((v) => v > 0).length,
    ausReihe,
    faktor: ausReihe === 0 ? null : gespeichert / ausReihe,
    abweichungJahr: (gespeichert - ausReihe) * 12,
  }
}

/**
 * Alle Rhythmus-Befunde über die aktiven Posten, grösste Jahreswirkung zuerst.
 * `jahr` begrenzt auf einen Jahrgang; ohne Angabe werden alle drei geprüft.
 */
export function rhythmusBefunde(items: AuditItem[], jahr?: AuditJahr): RhythmusBefund[] {
  const jahre: AuditJahr[] = jahr ? [jahr] : ['24', '25', '26']
  const out: RhythmusBefund[] = []
  for (const it of items) {
    if (!it.active) continue
    for (const j of jahre) {
      const b = befundJahr(it, j)
      if (b) out.push(b)
    }
  }
  return out.sort((a, b) => Math.abs(b.abweichungJahr) - Math.abs(a.abweichungJahr))
}

/** Summe der Jahreswirkung aller Befunde - wie stark die Jahressicht insgesamt verzerrt ist. */
export function summeAbweichung(befunde: RhythmusBefund[]): number {
  return befunde.reduce((s, b) => s + b.abweichungJahr, 0)
}
