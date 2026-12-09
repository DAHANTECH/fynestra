import type { CustomerRow } from '@/lib/api/customers'
import { csvField, csvNumberLiteralField, downloadCsv, sanitizeCsvFormula } from '@/lib/csv'

export const TESTIMONIAL_LABELS: Record<CustomerRow['testimonial_status'], string> = {
  unknown: 'Unbekannt',
  requested: 'Angefragt',
  received: 'Erhalten',
  not_requested: 'Nicht angefragt',
}

export function shortProducts(products: string[] = []) {
  if (!products.length) return '-'
  return products.slice(0, 3).join(', ') + (products.length > 3 ? ` +${products.length - 3}` : '')
}

export const CUSTOMER_EXPORT_HEADERS = [
  'Name',
  'Email',
  'Telefon',
  'Strasse',
  'PLZ',
  'Ort',
  'Land',
  'Produktversion',
  'Erstkauf',
  'LetzterKauf',
  'Einkaeufe',
  'Total',
  'Feedback',
  'Produkte',
  'Notizen',
] as const

export type CustomerExportHeader = typeof CUSTOMER_EXPORT_HEADERS[number]
export type CustomerExportRow = Record<CustomerExportHeader, string | number>

export function customerExportRows(customers: CustomerRow[]): CustomerExportRow[] {
  return customers.map(customer => ({
    Name: customer.display_name || customer.name,
    Email: customer.email || '',
    Telefon: customer.phone || '',
    Strasse: customer.strasse || '',
    PLZ: customer.plz || '',
    Ort: customer.ort || '',
    Land: customer.land || '',
    Produktversion: customer.sha_version || '',
    Erstkauf: customer.first_order_date || '',
    LetzterKauf: customer.last_order_date || '',
    Einkaeufe: customer.order_count || 0,
    Total: customer.revenue_brutto || 0,
    Feedback: TESTIMONIAL_LABELS[customer.testimonial_status],
    Produkte: shortProducts(customer.products),
    Notizen: customer.notes || '',
  }))
}

function customerCsvValue(value: string | number) {
  if (typeof value === 'number') return csvNumberLiteralField(value)
  return csvField(String(value))
}

export function buildCustomersCsv(customers: CustomerRow[]) {
  const rows = customerExportRows(customers)
  const csv = [
    CUSTOMER_EXPORT_HEADERS.map(csvField).join(';'),
    ...rows.map(row => CUSTOMER_EXPORT_HEADERS.map(header => customerCsvValue(row[header])).join(';')),
  ].join('\n')
  return csv
}

function escapeHtml(value: string) {
  return value.replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char] ?? char))
}

function protectedHtmlValue(value: string | number) {
  const text = String(value ?? '')
  return escapeHtml(typeof value === 'number' ? text : sanitizeCsvFormula(text))
}

export function buildCustomersExcelHtml(customers: CustomerRow[]) {
  const rows = customerExportRows(customers)
  return `<!doctype html><html><head><meta charset="utf-8" /></head><body><table><thead><tr>${CUSTOMER_EXPORT_HEADERS.map(h => `<th>${protectedHtmlValue(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(row => `<tr>${CUSTOMER_EXPORT_HEADERS.map(header => `<td>${protectedHtmlValue(row[header])}</td>`).join('')}</tr>`).join('')}</tbody></table></body></html>`
}

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

export function downloadCustomersCsv(customers: CustomerRow[]) {
  downloadCsv('fynestra-kunden.csv', buildCustomersCsv(customers))
}

export function downloadCustomersExcel(customers: CustomerRow[]) {
  downloadBlob(new Blob([buildCustomersExcelHtml(customers)], { type: 'application/vnd.ms-excel;charset=utf-8' }), 'fynestra-kunden.xls')
}
