import type { InvoiceCreateBody, PositionInput } from '@/lib/api/invoices'
import { round2 } from '@/lib/format'

export type PriceMode = 'netto' | 'brutto'

export interface DraftPosition {
  description: string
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
