// CSV-Export der (gefilterten/ausgewaehlten) Lieferantenliste.
// buildVendorCsv ist rein (testbar); das generische Escaping + die Browser-IO
// kommen aus @/lib/csv (eine Wahrheit, kein dupliziertes Injection-Handling).
import type { VendorRow } from '@/lib/api/types'
import { bereichOf, vendorCost, type Weighting } from './vendorMath'
import { csvField as esc, csvNum as num, downloadCsv } from '@/lib/csv'

// Bestehende Importeure (expenses) holen downloadCsv weiterhin von hier - stabil halten.
export { downloadCsv }

const BEREICH_LABEL: Record<string, string> = {
  firma: 'Betrieb', privat: 'Privat', gemischt: 'Gemischt', ohne: 'Ohne Kategorie',
}
const STATUS_LABEL: Record<string, string> = {
  active: 'Aktiv', cancelled: 'Gekündigt', paused: 'Pausiert',
}
const RHYTHM_LABEL: Record<string, string> = {
  monthly: 'monatlich', yearly: 'jährlich', biannual: 'halbjährlich', onetime: 'einmalig',
}

function anschrift(v: VendorRow): string {
  const plzOrt = [v.plz, v.ort].filter(Boolean).join(' ')
  return [v.strasse, plzOrt, v.land].filter(Boolean).join(', ')
}

const HEADER = [
  'Name', 'Kategorie', 'Bereich', 'Status', 'Rhythmus',
  'Plan/Jahr', 'Ist/Jahr', 'Geschäftsanteil %', 'USt-IdNr', 'IBAN', 'Anschrift',
]

// Semikolon-getrennt, CRLF-Zeilenenden (Excel-freundlich). weighting steuert,
// ob Plan/Ist betrieblich-gewichtet (biz) oder gesamt (ungewichtet) exportiert werden.
export function buildVendorCsv(vendors: VendorRow[], weighting: Weighting): string {
  const lines: string[] = [HEADER.map(esc).join(';')]
  for (const v of vendors) {
    const c = vendorCost(v, weighting)
    lines.push([
      esc(v.name),
      esc(v.category_name ?? ''),
      esc(BEREICH_LABEL[bereichOf(v)]),
      esc(STATUS_LABEL[v.status] ?? v.status),
      esc(RHYTHM_LABEL[v.rhythm] ?? v.rhythm),
      esc(num(c.planYearly)),
      esc(num(c.istYearly)),
      esc(String(Math.round(v.biz_share * 100))),
      esc(v.ust_idnr),
      esc(v.iban),
      esc(anschrift(v)),
    ].join(';'))
  }
  return lines.join('\r\n')
}
