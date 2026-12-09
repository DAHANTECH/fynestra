/**
 * Break-Even-Engine - native TypeScript-Portierung (Phase 2, Slice 1) der
 * Kosten-/Break-Even-Mathematik aus dem Tool-Isolat
 * (`public/tools/breakeven/index.html`, Funktionen firmYearSum/privLiving/
 * kvMon/calcErtragSteuer/gewinnForNet/umsForNet/thresholds + USt-Helfer).
 *
 * Alle Formeln + Konstanten sind BYTE-TREU aus dem HTML-Tool uebernommen. Die
 * Engine ist gegen das Isolat differential-bewiesen
 * (scripts/verify-breakeven-engine-differential.py -> 0 Mismatches). Das Isolat
 * bleibt das Oracle; diese Engine ist die wartbare, testbare Grundlage fuer die
 * spaetere native UI (Slice 3+).
 *
 * WICHTIG - bewusste Abgrenzung zur Finanzrechner-Engine (lib/tax):
 * - Die STEUER-/KvPv-PRIMITIVE (calcEStMitSplitting/calcGewSt/calcSoli/calcKiSt/
 *   calcKvPv) sind byte-identisch und werden direkt aus lib/tax wiederverwendet.
 * - Die KOMPOSITION unterscheidet sich: dieses Tool wendet die §35-EStG-
 *   GewSt-Anrechnung an (ANR35_FAKTOR = 4,0 mindert die ESt), der Finanzrechner
 *   (computeEU) bewusst NICHT. Darum wird `calcErtragSteuer` hier frisch
 *   komponiert statt computeEU wiederzuverwenden. Aenderungen an den Formeln
 *   wuerden den Differential-Beweis brechen.
 */
import {
  calcEStMitSplitting,
  calcGewSt,
  calcSoli,
  calcKiSt,
  calcKvPv,
} from '@/lib/tax/estimate2026'

// ---- Datenmodell (byte-treu zum Tool: Firm-Item m24/m25/m26, Jahr als '24'|'25'|'26') ----
export type YearKey = '24' | '25' | '26'

export interface FirmCost {
  active: boolean
  m24: number
  m25: number
  m26: number
}

export interface PrivCost {
  active: boolean
  amt: number
}

/** Steuer-Parameter (entspricht dem Tool-`taxParams()`-Objekt). */
export interface BreakEvenTaxParams {
  verheiratet: boolean
  kinder: number
  kiStSatz: number
  soliOn: boolean
  gewStOn: boolean
  hebesatz: number
}

export interface ErtragSteuerResult {
  est: number
  estTariflich: number
  anrechnung: number
  gewSt: number
  gewStNet: number
  soli: number
  kiSt: number
  sum: number
  netto: number
  effRate: number
}

export interface Thresholds {
  /** Kostendeckung Firma: Firmenkosten/Jahr / Marge. */
  u1: number
  /** Privat gedeckt: Umsatz fuer privMon Netto. */
  u2: number
  /** Wunschgehalt: Umsatz fuer wunschMon Netto. */
  u3: number
}

export interface ThresholdInput {
  firm: FirmCost[]
  priv: PrivCost[]
  year: YearKey
  margePct: number
  wunschMon: number
  kinder: number
  params: BreakEvenTaxParams
}

/** §35-EStG-Anrechnungsfaktor: 4,0-faches des GewSt-Messbetrags (gesetzlich korrekt seit VZ 2020;
 *  vor 2020 war es 3,8). BEWUSSTE ABWEICHUNG vom byte-treuen Tool-Isolat (das noch 3,8 nutzte) -
 *  4,0 ist der fuer 2026 korrekte Wert; der Differential-Vergleich gegen das Isolat divergiert
 *  dadurch absichtlich (Korrektheit vor Byte-Treue, Fachregel). */
export const ANR35_FAKTOR = 4.0

/** Summe der aktiven Firmen-Fixkosten pro Monat fuer das gewaehlte Jahr. */
export function firmYearSum(firm: FirmCost[], year: YearKey): number {
  const key = ('m' + year) as 'm24' | 'm25' | 'm26'
  return firm.reduce((s, i) => s + (i.active ? i[key] || 0 : 0), 0)
}

/** Summe der aktiven privaten Ausgaben pro Monat (ohne KV/PV). */
export function privLiving(priv: PrivCost[]): number {
  return priv.reduce((s, i) => s + (i.active ? i.amt : 0), 0)
}

/**
 * KV/PV-Beitrag pro Monat. Byte-treu zum Tool: immer auf Basis von 120.000 €/Jahr
 * berechnet (>> BBG -> deckelt auf KV_BBG_MON), haengt nur an der Kinderzahl.
 */
export function kvMon(kinder: number): number {
  return calcKvPv(120000, kinder || 0, false).gesMon
}

/** Privater Bedarf pro Monat = KV/PV + private Ausgaben. */
export function privMon(priv: PrivCost[], kinder: number): number {
  return kvMon(kinder) + privLiving(priv)
}

/**
 * Ertragsteuern auf den JAHRES-Gewinn: ESt (mit Splitting) nach §35-GewSt-
 * Anrechnung + GewSt brutto + Soli + KiSt. USt bleibt aussen vor (durchlaufend).
 */
export function calcErtragSteuer(gewinn: number, params: BreakEvenTaxParams): ErtragSteuerResult {
  const g = Math.max(0, gewinn)
  const estT = calcEStMitSplitting(g, params.verheiratet)
  const gewSt = calcGewSt(g, params.hebesatz, params.gewStOn)
  const messbetrag = Math.max(0, g - 24500) * 0.035
  const anrechnung = Math.round(Math.min(gewSt, ANR35_FAKTOR * messbetrag, estT))
  const est = estT - anrechnung
  const soli = calcSoli(est, params.soliOn)
  const kiSt = calcKiSt(est, params.kiStSatz)
  const sum = est + gewSt + soli + kiSt
  return {
    est,
    estTariflich: estT,
    anrechnung,
    gewSt,
    gewStNet: gewSt - anrechnung,
    soli,
    kiSt,
    sum,
    netto: g - sum,
    effRate: g > 0 ? (sum / g) * 100 : 0,
  }
}

/**
 * ESt-GRENZSTEUERSATZ (% auf den naechsten Euro) nach §32a, byte-treu calcEstGrenzsatz.
 * Fuer die Progressions-/Steuerfallen-Warnung (taxWarn).
 */
export function calcEstGrenzsatz(g: number): number {
  if (g <= 12348) return 0
  if (g <= 17799) { const y = (g - 12348) / 10000; return Math.min(100, (2 * 914.51 * y + 1400) / 100) }
  if (g <= 69878) { const x = (g - 17799) / 10000; return Math.min(100, (2 * 173.10 * x + 2397) / 100) }
  if (g <= 277825) return 42
  return 45
}

/** Grenzsteuersatz mit Splitting (verheiratet -> halber Gewinn in den Tarif). Byte-treu. */
export function calcEstGrenzsatzMitSplitting(g: number, verheiratet: boolean): number {
  return verheiratet ? calcEstGrenzsatz(Math.round(g / 2)) : calcEstGrenzsatz(g)
}

/**
 * Inverse: welcher JAHRES-Gewinn ergibt ein Jahres-Netto von `zielJahr`?
 * Bisektion (60 Iterationen, lo=zielJahr, hi=zielJahr*4). Byte-treu zum Tool.
 */
export function gewinnForNet(zielJahr: number, params: BreakEvenTaxParams): number {
  if (!zielJahr || zielJahr < 1) return 0
  let lo = zielJahr
  let hi = zielJahr * 4
  for (let i = 0; i < 60; i++) {
    const mid = (lo + hi) / 2
    if (calcErtragSteuer(mid, params).netto < zielJahr) lo = mid
    else hi = mid
  }
  return Math.round((lo + hi) / 2)
}

/**
 * Benoetigter NETTO-Jahresumsatz, damit nach Firmenkosten + Steuern ein
 * Monats-Netto von `netMon` uebrig bleibt. Byte-treu zum Tool-`umsForNet`.
 */
export function umsForNet(
  netMon: number,
  fMon: number,
  mPct: number,
  params: BreakEvenTaxParams,
): number {
  return (fMon * 12 + gewinnForNet(netMon * 12, params)) / (mPct / 100)
}

/** Die drei Break-Even-Umsatzschwellen (u1 Kostendeckung, u2 Privat, u3 Wunsch). */
export function thresholds(input: ThresholdInput): Thresholds {
  const fM = firmYearSum(input.firm, input.year)
  const m = input.margePct / 100
  return {
    u1: (fM * 12) / m,
    u2: umsForNet(privMon(input.priv, input.kinder), fM, input.margePct, input.params),
    u3: umsForNet(input.wunschMon, fM, input.margePct, input.params),
  }
}

/**
 * Deckungsmarge aus einem Verkaufspreis + Wareneinsatz (Marge-Rechner). Wie die Tool-Funktion
 * `calcMarge`: im Brutto-Anzeigemodus wird der VK erst auf netto gerechnet, dann Deckungsbeitrag/
 * Marge. Gibt null zurueck bei ungueltigen Eingaben oder wenn die Marge nicht in (0, 100] liegt.
 * Bewusste Abweichung vom Original (Owner: Marge bis 100 %): genau 100 % (Wareneinsatz 0, z.B. rein
 * digitale Leistung ohne variable Kosten) ist jetzt gueltig - das Original sperrte schon bei >= 100 %.
 */
export function calcMargeFromVk(
  vkInput: number, ustSatz: number, wareneinsatz: number, ustMode: 'netto' | 'brutto',
): number | null {
  if (!Number.isFinite(vkInput) || !Number.isFinite(wareneinsatz) || vkInput <= 0 || wareneinsatz < 0) return null
  const vkN = ustMode === 'netto' ? vkInput : vkInput / (1 + (ustSatz || 0) / 100)
  const db = vkN - wareneinsatz
  const dm = (db / vkN) * 100
  if (dm <= 0 || dm > 100) return null
  return dm
}

// ---- USt-Anzeige-Schicht (Engine rechnet immer netto; USt ist durchlaufend) ----
export function ustFaktor(ustSatz: number): number {
  return 1 + (ustSatz || 0) / 100
}

export function ustVonNetto(n: number, ustSatz: number): number {
  return (n * (ustSatz || 0)) / 100
}

export function bruttoVonNetto(n: number, ustSatz: number): number {
  return n * ustFaktor(ustSatz)
}
