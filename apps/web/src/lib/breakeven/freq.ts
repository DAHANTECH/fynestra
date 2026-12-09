/**
 * freq.ts - Zahlungs-Rhythmus eines Firmenpostens aus der statischen Monats-Referenzmatrix
 * (FIRM_MONTHLY). BYTE-TREU zu freqOf() im Original-Tool (public/tools/breakeven/index.html).
 *
 * Treibt in D3 den Typ-Filter (Alle/Monatlich/Jährlich/Einmalig) und in D4 das Rhythmus-Badge
 * + die Monatsmatrix. Reine Funktion auf den Referenzdaten - join ueber `mkey` (= Original-Name,
 * stabil ueber Renames). Ein Custom-Posten (mkey '') hat keine Monatsdaten -> Rhythmus leer.
 * (Divergenz zum Original, das mkey||name nutzt: native Custom-Posten borgen sich NICHT die
 * Historie eines gleichnamigen Vendors - mkey ist die Identitaet.)
 */
import { FIRM_MONTHLY } from './breakevenData'

export type FreqCat = '' | 'once' | 'mon' | 'jahr'

export interface Freq {
  /** Anzeige-Text: 'monatlich' | 'mehrmals/J' | 'jährlich' | 'einmalig' | '' (keine Daten). */
  t: string
  /** Filter-/Badge-Kategorie. */
  cat: FreqCat
  /** wiederkehrend? (false bei einmalig, null bei keinen Daten). */
  r: boolean | null
  /** Anzahl Monate mit Buchung 2025 / 2026. */
  n25: number
  n26: number
  /** stark schwankende Betraege (Variationskoeffizient > 0.35). */
  varies: boolean
}

/** Expliziter Rhythmus-Override (B4, Migration 034): '' = auto (Ableitung), sonst harter Wert. */
export type FreqOverride = '' | 'mon' | 'jahr' | 'once'

const OVERRIDE_TEXT: Record<Exclude<FreqOverride, ''>, string> = {
  mon: 'monatlich', jahr: 'jährlich', once: 'einmalig',
}

/**
 * EINE Wahrheit fuer "ist dieser Posten einmalig?" - exakt die freqOf-Prioritaet: ein gesetzter
 * Override entscheidet (nur 'once' = einmalig), sonst faellt es auf das Legacy-once-Flag zurueck.
 * Konsumenten (costJumps-Unterdrueckung, MonthMatrix-Badge) nutzen das, damit es keine zweite
 * Wahrheit (override vs. once) fuer denselben Zustand gibt.
 */
export function isOneOff(once: boolean, freqOverride: FreqOverride): boolean {
  return freqOverride !== '' ? freqOverride === 'once' : once
}

/**
 * Rhythmus eines Postens. `mkey` joint in FIRM_MONTHLY, `once` = manuell-einmalig-Flag.
 * `freqOverride` (B4) hat VORRANG vor Ableitung UND once: 'mon'/'jahr'/'once' erzwingen den
 * Rhythmus (auch fuer Custom-Posten ohne Historie, mkey=''), '' = bisheriges Auto/once-Verhalten.
 * n25/n26/varies bleiben aus den Realdaten (fuer Sparkline/↕-Anzeige), nur t/cat/r werden forciert.
 */
// freqOverride ist BEWUSST required (kein Default): so faengt der Compiler jeden Aufrufer, der den
// Override vergessen wuerde -> keine zweite Wahrheit (Auto-Anzeige trotz gesetztem Override).
// `monthAmounts` (optional, Migration 090/091): echte Monatsreihen je Jahr. Hat NUR dann Wirkung,
// wenn es KEINE Legacy-Referenz FIRM_MONTHLY[mkey] gibt (importierte/Custom-Posten, mkey='') - dann
// wird der Rhythmus aus den echten Bankdaten abgeleitet, statt '-' zu zeigen / faelschlich aus dem
// Typfilter zu fallen. Mit Legacy-Referenz bleibt das Verhalten byte-treu (Param ignoriert).
export function freqOf(mkey: string, once: boolean, freqOverride: FreqOverride, monthAmounts?: Record<string, number[]>): Freq {
  const m = FIRM_MONTHLY[mkey]
  // Ohne Legacy-Referenz aus den echten Reihen ableiten - inkl. 2024 (Monatsansicht kennt jetzt '24'),
  // damit ein reiner 2024-Import-Posten (mkey='') nicht rhythmus-/cat-leer bleibt. '25' bevorzugt, sonst '24'.
  const a = (m && m.m25) || monthAmounts?.['25'] || monthAmounts?.['24'] || []
  const b = (m && m.m26) || monthAmounts?.['26'] || []
  const n25 = a.filter((x) => x > 0).length
  const n26 = b.filter((x) => x > 0).length
  const tot = n25 + n26
  const vals = a.concat(b).filter((x) => x > 0)
  let varies = false
  if (vals.length >= 3) {
    const mean = vals.reduce((s, x) => s + x, 0) / vals.length
    const sd = Math.sqrt(vals.reduce((s, x) => s + (x - mean) * (x - mean), 0) / vals.length)
    varies = mean > 0 && sd / mean > 0.35
  }
  if (freqOverride !== '') {
    const cat: FreqCat = freqOverride
    return { t: OVERRIDE_TEXT[freqOverride], cat, r: cat === 'once' ? false : true, n25, n26, varies }
  }
  if (once) return { t: 'einmalig', cat: 'once', r: false, n25, n26, varies }
  if (tot === 0) return { t: '', cat: '', r: null, n25: 0, n26: 0, varies }
  let t: string
  let cat: FreqCat
  if (n25 >= 10 || n26 >= 5) {
    t = 'monatlich'
    cat = 'mon'
  } else if (n25 >= 3 || n26 >= 3) {
    t = 'mehrmals/J'
    cat = 'jahr'
  } else {
    // 1-2 Buchungen/Jahr: Jahresabo ODER Einmalkauf/totes Abo - ueber 12-Monats-Wiederholung +
    // Aktualitaet unterscheiden (byte-treu zum Original).
    const seq = a.concat(b)
    const idxs: number[] = []
    for (let i = 0; i < seq.length; i++) if (seq[i] > 0) idxs.push(i)
    const lastIdx = idxs.length ? idxs[idxs.length - 1] : -1
    const lastData = seq.length - 1
    let recurs = false
    for (let p = 0; p < idxs.length && !recurs; p++) {
      for (let q = p + 1; q < idxs.length; q++) {
        const d = idxs[q] - idxs[p]
        if (d >= 11 && d <= 13) {
          recurs = true
          break
        }
      }
    }
    if (a.length === 12 && !recurs && lastIdx >= 0 && lastData - lastIdx > 12) {
      t = 'einmalig'
      cat = 'once'
    } else {
      t = 'jährlich'
      cat = 'jahr'
    }
  }
  return { t, cat, r: cat === 'once' ? false : true, n25, n26, varies }
}
