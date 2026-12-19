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
}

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

/** Cent kaufmännisch (ROUND_HALF_UP) wie `eigene_rechnung_repo.cent`; toPrecision entfernt Gleitkommarauschen. */
export function centHalfUp(n: number): number {
  const scaled = Number((Math.abs(n) * 100).toPrecision(15))
  return (Math.sign(n) * Math.round(scaled)) / 100 || 0
}

/** Netto-Einzelpreis mit bis zu vier Nachkommastellen, genau wie er an die API geht. */
export function entwurfNettoPreis(position: Pick<DraftPosition, 'unit_price' | 'ust_rate'>, mode: PriceMode): number {
  const netto = mode === 'netto' ? position.unit_price : position.unit_price / (1 + position.ust_rate)
  return Number((Math.round(Number((netto * 10000).toPrecision(15))) / 10000).toFixed(4))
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
