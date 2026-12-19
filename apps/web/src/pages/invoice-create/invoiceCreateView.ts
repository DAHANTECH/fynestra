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

export function summarizeDraft(positions: DraftPosition[], mode: PriceMode): DraftSummary {
  const inputs = positions.map(p => toPositionInput(p, mode))
  const netto = round2(inputs.reduce((sum, p) => sum + round2(p.quantity * p.unit_price_netto), 0))
  const ust = round2(inputs.reduce((sum, p) => sum + round2(round2(p.quantity * p.unit_price_netto) * p.ust_rate), 0))
  return { netto, ust, brutto: round2(netto + ust) }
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
      const netto = args.mode === 'netto' ? position.unit_price : position.unit_price / (1 + position.ust_rate)
      const input = { ...toPositionInput(position, args.mode), unit_price_netto: Math.round(netto * 10000) / 10000 }
      const rate = args.steuerfall === 'inland' ? input.ust_rate : 0
      if (![0, 0.07, 0.19].includes(rate)) throw new Error('Ungültiger Umsatzsteuersatz.')
      return { ...input, einheit: position.einheit?.trim() || 'Stk.', ust_rate: rate as UstSatz }
    }),
  }
}
