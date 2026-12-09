/**
 * Byte-treue Anzeige-Formatter des Finanzrechner-Isolats
 * (`public/tools/finanzrechner/index.html`, fmt/fmtM/fmtPct).
 *
 * Diese Funktionen MÜSSEN zeichengenau das Gleiche liefern wie das Isolat - sie sind
 * Teil der Anzeige-Wahrheit, gegen die der native Kern-Rechner differential-bewiesen wird
 * (scripts/verify-calculator-native-differential.py vergleicht u.a. die formatierten
 * Strings 1:1 mit dem Isolat-DOM). Änderungen hier würden den Beweis brechen.
 *
 * Hinweis (bewusst, byte-treu): das Isolat nutzt `toLocaleString('de-DE')` (Tausenderpunkt)
 * und ein geschütztes Leerzeichen (U+00A0) vor Einheit/Prozent. Der native Rechner läuft im
 * selben Chromium wie das Oracle, der vite-node-Differential-Adapter unter Node-Full-ICU -
 * beide erzeugen identische de-DE-Gruppierung; der Differential beweist die Parität.
 */

// Als String.fromCharCode notiert (reiner ASCII-Quelltext), damit das geschützte
// Leerzeichen (U+00A0) und das Euro-Zeichen (U+20AC) byte-exakt zum Isolat-DOM sind.
const NBSP = String.fromCharCode(0x00a0)
const EURO = String.fromCharCode(0x20ac)

/** Ganzzahl-Euro: "48.984 €" (Math.round + de-DE-Tausenderpunkt + nbsp + €). */
export function fmt(n: number): string {
  return Math.round(n).toLocaleString('de-DE') + NBSP + EURO
}

/** Monatswert: "4.082 €/Mon". */
export function fmtM(n: number): string {
  return Math.round(n).toLocaleString('de-DE') + NBSP + EURO + '/Mon'
}

/** Prozent mit einer Nachkommastelle, Komma statt Punkt: "46,7 %". */
export function fmtPct(n: number): string {
  return n.toFixed(1).replace('.', ',') + NBSP + '%'
}
