/**
 * Formatierung und Rundung, die MEHRERE Module brauchen.
 *
 * Lag zuvor in `pages/revenue/invoiceView.ts` und wurde von `invoice-create`
 * dort hineingegriffen. Das war die einzige Stelle, an der ein Modul aus einem
 * anderen eine Funktion holte - kein fachlicher Zusammenhang, sondern nur ein
 * Ablageort, der historisch gewachsen ist. Geteilter Code gehört nach `lib/`,
 * dann bleiben die Modulgrenzen sauber.
 *
 * Der Inhalt ist unverändert übernommen. Insbesondere `round2` darf nicht
 * angefasst werden: es bildet das Rundungsverhalten des Backends nach, und eine
 * Abweichung würde zu Cent-Differenzen zwischen Vorschau und gespeicherter
 * Rechnung führen.
 */

export function fmtEur(n: number): string {
  return n.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €'
}

/**
 * Banker's Rounding auf 2 Dezimalstellen - entspricht Python round(x, 2).
 * Rundet bei exakt .5 Cents zur nächsten geraden Zahl (IEEE 754),
 * damit Frontend-Preview und Backend-Persistenz identische Beträge zeigen.
 */
export function round2(n: number): number {
  const shifted = n * 100
  const floored = Math.floor(shifted)
  const remainder = shifted - floored
  if (Math.abs(remainder - 0.5) < 1e-9) {
    return (floored % 2 === 0 ? floored : floored + 1) / 100
  }
  return Math.round(shifted) / 100
}
