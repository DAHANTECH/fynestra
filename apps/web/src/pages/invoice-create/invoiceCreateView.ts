import type { InvoiceCreateBody, PositionInput } from '@/lib/api/invoices'
import type { EntwurfBody, Steuerfall, UstSatz } from '@/lib/api/eigeneRechnungen'
import { round2 } from '@/lib/format'

export type PriceMode = 'netto' | 'brutto'

export interface DraftPosition {
  description: string
  einheit?: string
  quantity: number
  unit_price: number
  ust_rate: number
  /** Inlandssatz und Preis vor einem Wechsel auf einen steuerfreien Fall; hängt an der Position,
   *  damit Löschen oder Umsortieren die Zuordnung nicht verschiebt. Geht nicht an die API. */
  inland_vorher?: InlandVorher
}

export interface InlandVorher { ust_rate: number; unit_price: number; modus: PriceMode; netto: number }

export interface DraftSummary {
  netto: number
  ust: number
  brutto: number
}

export function netPriceFromInput(price: number, ustRate: number, mode: PriceMode): number {
  if (mode === 'netto') return round2(price)
  return round2(price / (1 + ustRate))
}

export function toPositionInput(pos: DraftPosition, mode: PriceMode): PositionInput {
  return {
    description: pos.description.trim(),
    quantity: pos.quantity,
    unit_price_netto: netPriceFromInput(pos.unit_price, pos.ust_rate, mode),
    ust_rate: pos.ust_rate,
  }
}

/** Einzelpreis mit gespeicherter Genauigkeit (2 bis 4 Nachkommastellen); Geldsummen bleiben bei `fmtEur`. */
export function fmtEinzelpreis(n: number): string {
  return n.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 4 }) + ' €'
}

/** Cent kaufmännisch (ROUND_HALF_UP) wie `eigene_rechnung_repo.cent`; toPrecision entfernt Gleitkommarauschen. */
export function centHalfUp(n: number): number {
  const scaled = Number((Math.abs(n) * 100).toPrecision(15))
  return (Math.sign(n) * Math.round(scaled)) / 100 || 0
}

/** Netto-Einzelpreis mit bis zu vier Nachkommastellen, genau wie er an die API geht. */
export function entwurfNettoPreis(position: Pick<DraftPosition, 'unit_price' | 'ust_rate'>, mode: PriceMode): number {
  return auf4(mode === 'netto' ? position.unit_price : position.unit_price / (1 + position.ust_rate))
}

/** Sätze, die der Server für Inland annimmt (`INLAND_SAETZE` in `eigene_rechnung_repo`). */
export const INLAND_SAETZE = [0.07, 0.19]

function auf4(n: number): number {
  return Number((Math.round(Number((n * 10000).toPrecision(15))) / 10000).toFixed(4))
}

/** Wechsel weg von Inland: alle Positionen auf 0 %, Preis netto (bei 0 % ist brutto = netto).
 *  Jede Position merkt sich Satz, Preis und Preismodus für einen späteren Rückwechsel. */
export function aufNullSatz(positions: DraftPosition[], mode: PriceMode): DraftPosition[] {
  return positions.map(p => {
    const netto = entwurfNettoPreis(p, mode)
    const inland_vorher = p.ust_rate !== 0 ? { ust_rate: p.ust_rate, unit_price: p.unit_price, modus: mode, netto } : p.inland_vorher
    return { ...p, unit_price: netto, ust_rate: 0, inland_vorher }
  })
}

/** Rückwechsel zu Inland: jede Position ohne gültigen Inlandssatz bekommt ihren gemerkten Satz
 *  (sonst 19 %). Unveränderter Preis im selben Modus kommt exakt zurück, sonst aus netto umgerechnet. */
export function zurueckZuInland(positions: DraftPosition[], mode: PriceMode): DraftPosition[] {
  if (positions.every(p => INLAND_SAETZE.includes(p.ust_rate) && !p.inland_vorher)) return positions
  return positions.map(({ inland_vorher: alt, ...p }) => {
    if (INLAND_SAETZE.includes(p.ust_rate)) return p
    const rate = alt && INLAND_SAETZE.includes(alt.ust_rate) ? alt.ust_rate : 0.19
    if (alt && alt.netto === p.unit_price && alt.modus === mode) return { ...p, ust_rate: rate, unit_price: alt.unit_price }
    return { ...p, ust_rate: rate, unit_price: mode === 'brutto' ? auf4(p.unit_price * (1 + rate)) : p.unit_price }
  })
}

/** Vorschau mit derselben Rechnung wie der Server (`berechne`): Zeile auf Cent, USt je Satz auf die Gruppensumme. */
export function summarizeDraft(positions: DraftPosition[], mode: PriceMode): DraftSummary {
  const gruppen = new Map<number, number>()
  for (const p of positions) {
    const zeile = centHalfUp(p.quantity * entwurfNettoPreis(p, mode))
    gruppen.set(p.ust_rate, centHalfUp((gruppen.get(p.ust_rate) ?? 0) + zeile))
  }
  let netto = 0
  let ust = 0
  for (const [satz, gruppenNetto] of gruppen) {
    netto = centHalfUp(netto + gruppenNetto)
    ust = centHalfUp(ust + centHalfUp(gruppenNetto * satz))
  }
  return { netto, ust, brutto: centHalfUp(netto + ust) }
}

/** Brutto je Zeile wie der Server speichert (`zeilen_ust`): USt je Satz auf die Gruppe gerundet und
 *  centgenau auf die Zeilen verteilt, damit die Zeilen zusammen genau den Gesamtbetrag ergeben. */
export function zeilenBrutto(positions: DraftPosition[], mode: PriceMode): number[] {
  const netto = positions.map(p => centHalfUp(p.quantity * entwurfNettoPreis(p, mode)))
  const ust = positions.map((p, i) => centHalfUp(netto[i] * p.ust_rate))
  for (const satz of new Set(positions.map(p => p.ust_rate))) {
    const idx = positions.flatMap((p, i) => (p.ust_rate === satz ? [i] : []))
    const gruppe = idx.reduce((summe, i) => centHalfUp(summe + netto[i]), 0)
    const diff = Math.round((centHalfUp(gruppe * satz) - idx.reduce((summe, i) => summe + ust[i], 0)) * 100)
    if (!diff) continue
    const r = diff > 0 ? 1 : -1
    // Ganzzahlig (Cent x Basispunkte), damit gleiche Reste exakt gleich sind wie im Decimal-Server.
    const bp = Math.round(satz * 10000)
    const rest = (i: number) => -r * (Math.round(netto[i] * 100) * bp - Math.round(ust[i] * 100) * 10000)
    const reihenfolge = [...idx].sort((a, b) => rest(a) - rest(b) || a - b)
    for (let k = 0; k < Math.abs(diff); k++) {
      const i = reihenfolge[k % reihenfolge.length]
      ust[i] = centHalfUp(ust[i] + r * 0.01)
    }
  }
  return positions.map((_, i) => centHalfUp(netto[i] + ust[i]))
}

export function buildInvoiceBody(args: {
  customerId: string
  date: string
  invoiceNumber: string
  title: string
  notes: string
  positions: DraftPosition[]
  mode: PriceMode
}): InvoiceCreateBody {
  return {
    customer_id: args.customerId,
    date: args.date,
    invoice_number: args.invoiceNumber.trim() || undefined,
    description: args.title.trim() || undefined,
    notes: args.notes.trim() || undefined,
    positions: args.positions.map(p => toPositionInput(p, args.mode)),
  }
}

export function composeInvoiceNotes(paymentTerm: string, notes: string, taxNote = ''): string {
  return [paymentTerm.trim(), taxNote.trim(), notes.trim()].filter(Boolean).join('\n\n')
}

export function canCreateInvoice(args: {
  customerId: string
  date: string
  positions: DraftPosition[]
}): boolean {
  return Boolean(args.customerId && args.date)
    && args.positions.length > 0
    && args.positions.every(p => p.description.trim() && p.quantity > 0 && p.unit_price >= 0)
}

export function steuerfallAusVatBasis(basis: string): Steuerfall {
  switch (basis) {
    case 'eu-b2b-reverse-charge': return 'igl'
    case 'third-country-export': return 'ausfuhr'
    default: return 'inland'
  }
}

export function buildEntwurfBody(args: {
  customerId: string
  steuerfall: Steuerfall
  leistungsdatum: string
  title: string
  notes: string
  zahlungszielTage: number
  positions: DraftPosition[]
  mode: PriceMode
}): EntwurfBody {
  return {
    customer_id: args.customerId,
    steuerfall: args.steuerfall,
    leistungsdatum: args.leistungsdatum || null,
    titel: args.title.trim() || null,
    notiz: args.notes.trim() || null,
    zahlungsziel_tage: args.zahlungszielTage,
    positionen: args.positions.map(position => {
      // Einzelpreis mit bis zu vier Nachkommastellen (wie die API), damit ein Entwurf beim Speichern
      // seinen Preis nicht verliert; die Zeile rundet erst der Server auf Cent.
      const input = { ...toPositionInput(position, args.mode), unit_price_netto: entwurfNettoPreis(position, args.mode) }
      const rate = args.steuerfall === 'inland' ? input.ust_rate : 0
      if (![0, 0.07, 0.19].includes(rate)) throw new Error('Ungültiger Umsatzsteuersatz.')
      return { ...input, einheit: position.einheit?.trim() || 'Stk.', ust_rate: rate as UstSatz }
    }),
  }
}
