/**
 * budgetView - reine Projektion des nativen Budget-Planers (B2 Slice 5).
 *
 * Ersetzt den Budget-Planer der iframe-Isolat-UI durch eine native React/TS-Sektion mit ECHTER
 * SQLite-Persistenz (Backend, Fachregel B). Diese Datei ist die reine Anzeige-MATHEMATIK
 * (totalAusgaben/Ueberschuss/Sparquote/Hint) - byte-treu zur Oracle-Funktion rlBgtUpdateUeberschuss
 * (public/tools/finanzrechner/index.html). KEINE Steuermathematik: der Planer KONSUMIERT nur das
 * bereits berechnete Kern-Netto und KV/PV - er rechnet keine Steuer.
 *
 * Trennung wie kernView/progView:
 *  - `budgetSummary(nettoVal, amounts)` -> die ANZEIGE-ZAHLEN + formatierten Strings + die cls-Klasse.
 *     Diese reine Funktion wird gegen das Isolat-Oracle differential-bewiesen
 *     (scripts/verify-budget-native-differential.py treibt rlBgtChangeAmt -> rlBgtUpdateUeberschuss
 *     und liest #rlBgtAusgabenGesamt / #rlBgtUeberschuss(+className) / #rlBgtHint).
 *  - `BudgetPlaner.tsx` rendert sie + verwaltet Persistenz/CRUD (ueber API + E2E bewiesen, NICHT
 *     ueber den Differential).
 *
 * FORMAT: identisch zum Oracle - dessen RUECKLAGEN-fmt/fmtM nutzen  € (NBSP+EURO), genau
 * wie format.ts. Daher wird format.ts hier DIREKT wiederverwendet (kein Oracle-Mirror noetig, anders
 * als bei progView). Regel 0b: native korrekte Umlaute (Ueberschuss->Überschuss, uebersteigen->
 * übersteigen, uebrig->übrig); der Differential normalisiert die verbatim-ue-Quirks der Oracle-Hints
 * beim Vergleich. Keine Gedankenstriche (Regel 0): die Hints nutzen Bindestriche, byte-treu zum Oracle.
 */
import { fmtM } from './format'

export type BudgetCls = 'positive' | 'amber' | 'negative'

export interface BudgetSummary {
  /** Summe aller sichtbaren Ausgaben-Betraege (KV/PV-Auto + User-Items). */
  totalAusgaben: number
  /** nettoVal - totalAusgaben (kann negativ sein). */
  ueberschuss: number
  /** nettoVal > 0 ? round(ueberschuss / nettoVal * 100) : 0 (Sparquote in %). */
  sparPct: number
  /** Farbklasse byte-treu zur Oracle-cls-Kette. */
  cls: BudgetCls
  /** #rlBgtAusgabenGesamt: totalAusgaben > 0 ? fmtM : '-'. */
  ausgabenStr: string
  /** #rlBgtUeberschuss: fmtM(ueberschuss). */
  ueberschussStr: string
  /** #rlBgtHint: byte-treu zum Oracle (native korrekte Umlaute). */
  hintText: string
}

/**
 * Budget-Mathematik fuer den gewaehlten nettoVal (monatliches Netto: Kern-Netto ODER manuelle
 * Eingabe) und die Liste aller sichtbaren Ausgaben-Betraege (`amounts` = [KV/PV-Auto, ...User-Items],
 * ganze Euro/Monat). Spiegelt rlBgtUpdateUeberschuss 1:1: totalAusgaben = Summe; ueberschuss =
 * netto - total; sparPct = round(ueberschuss/netto*100); cls negative bei netto<=0 ODER ueberschuss<0,
 * sonst positive >=50 / amber >=25 / sonst negative; Hint-Texte im Darstellung der erfassten Überschüsse.
 */
export function budgetSummary(nettoVal: number, amounts: number[]): BudgetSummary {
  const totalAusgaben = amounts.reduce((sum, a) => sum + (a || 0), 0)
  const ueberschuss = nettoVal - totalAusgaben
  const sparPct = nettoVal > 0 ? Math.round((ueberschuss / nettoVal) * 100) : 0

  let cls: BudgetCls
  if (nettoVal <= 0 || ueberschuss < 0) cls = 'negative'
  else if (sparPct >= 50) cls = 'positive'
  else if (sparPct >= 25) cls = 'amber'
  else cls = 'negative'

  let hintText: string
  if (nettoVal <= 0) {
    hintText = 'Netto eingeben um den Überschuss zu berechnen.'
  } else if (ueberschuss < 0) {
    hintText = `Ausgaben übersteigen dein Netto um ${fmtM(Math.abs(ueberschuss))}.`
  } else if (ueberschuss === 0) {
    hintText = 'Ausgaben = Netto. Nichts zum Sparen übrig.'
  } else if (sparPct >= 50) {
    hintText = `${sparPct}% Sparquote - mindestens die Hälfte bleibt übrig.`
  } else if (sparPct >= 25) {
    hintText = `${sparPct}% Sparquote - prüfe dein persönliches Sparziel.`
  } else {
    hintText = `${sparPct}% Sparquote - wenig Spielraum nach den Ausgaben.`
  }

  return {
    totalAusgaben,
    ueberschuss,
    sparPct,
    cls,
    ausgabenStr: totalAusgaben > 0 ? fmtM(totalAusgaben) : '-',
    ueberschussStr: fmtM(ueberschuss),
    hintText,
  }
}
