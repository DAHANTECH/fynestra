// fmtEur und round2 liegen in '@/lib/format' - sie werden auch von
// 'invoice-create' gebraucht und gehoeren daher nicht in ein Modul.
// Re-Export, damit die Importe innerhalb von 'revenue' unveraendert bleiben.
export { fmtEur, round2 } from '@/lib/format'
import { round2 } from '@/lib/format'

/**
 * Reine Projektion fuer Ausgangsrechnungen.
 * Keine Steuermathematik im View - Summen kommen vom Backend.
 */
import type { InvoiceDetail, InvoicePosition, PositionInput } from '@/lib/api/invoices'

export interface CompanyProfile {
  company_name: string | null
  inhaber: string | null
  strasse: string | null
  plz: string | null
  ort: string | null
  land: string | null
  email: string | null
  website: string | null
  iban: string | null
  bic: string | null
  bank_name: string | null
  ust_idnr: string | null
  st_nr_de: string | null
}

export interface CustomerForPrint {
  name: string
  display_name: string | null
  strasse: string | null
  plz: string | null
  ort: string | null
  land: string | null
  ust_idnr: string | null
}

// -----------------------------------------------------------------------
// Formatierung
// -----------------------------------------------------------------------

export function fmtDate(iso: string): string {
  if (!iso) return ''
  const [yr, mo, day] = iso.split('-')
  return `${day}.${mo}.${yr}`
}

export function fmtUstRate(r: number): string {
  return `${Math.round(r * 100)} %`
}

export const STATUS_LABELS: Record<string, string> = {
  paid: 'Bezahlt',
  open: 'Offen',
  overdue: 'Überfällig',
  unknown: 'Unbekannt',
}

export const STATUS_COLORS: Record<string, string> = {
  paid:    'var(--color-success, #16a34a)',
  open:    'var(--color-warning, #d97706)',
  overdue: 'var(--color-danger, #dc2626)',
  unknown: 'var(--color-text-muted)',
}

// -----------------------------------------------------------------------
// Positions-Berechnungen (lokal, fuer das Erstellungsformular)
// -----------------------------------------------------------------------

export function calcPositionTotals(p: PositionInput): {
  netto: number
  ust: number
  brutto: number
} {
  const netto = round2(p.quantity * p.unit_price_netto)
  const ust = round2(netto * p.ust_rate)
  return { netto, ust, brutto: round2(netto + ust) }
}

export function calcPositionSummary(positions: PositionInput[]): {
  netto: number
  ust: number
  brutto: number
} {
  const netto = round2(positions.reduce((s, p) => s + calcPositionTotals(p).netto, 0))
  const ust   = round2(positions.reduce((s, p) => s + calcPositionTotals(p).ust, 0))
  return { netto, ust, brutto: round2(netto + ust) }
}

// -----------------------------------------------------------------------
// Druckbares HTML generieren
// -----------------------------------------------------------------------

function escHtml(s: string | null | undefined): string {
  if (!s) return ''
  return s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

export function generatePrintHtml(
  invoice: InvoiceDetail,
  company: CompanyProfile,
  customer: CustomerForPrint,
): string {
  const eur = (n: number) => n.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' EUR'
  const paymentGoal = /(\d+)\s*Tage?/i.exec(invoice.notes || '')?.[1]
    ? `${/(\d+)\s*Tage?/i.exec(invoice.notes || '')?.[1]} Tage netto`
    : '14 Tage netto'
  const dueDate = (() => {
    const d = new Date(`${invoice.date}T00:00:00`)
    if (Number.isNaN(d.getTime())) return ''
    const days = Number(/(\d+)\s*Tage?/i.exec(invoice.notes || '')?.[1] ?? 14)
    d.setDate(d.getDate() + days)
    return d.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric' })
  })()
  const servicePeriod = (() => {
    const last = new Date(invoice.year, invoice.month, 0).getDate()
    return `01.${String(invoice.month).padStart(2, '0')}. - ${String(last).padStart(2, '0')}.${String(invoice.month).padStart(2, '0')}.${invoice.year}`
  })()
  const posRows = invoice.positions
    .map((p: InvoicePosition, i: number) => `
      <tr class="pos-row">
        <td class="pos-no">${String(i + 1).padStart(2, '0')}</td>
        <td class="desc"><strong>${escHtml(p.description)}</strong></td>
        <td class="num">${p.quantity.toLocaleString('de-DE')}</td>
        <td class="num">${eur(p.unit_price_netto).replace(' EUR', '')}</td>
        <td class="num total">${eur(p.total_netto).replace(' EUR', '')}</td>
      </tr>`)
    .join('')

  const customerBlock = [
    escHtml(customer.display_name || customer.name),
    escHtml(customer.strasse),
    customer.plz && customer.ort ? `${escHtml(customer.plz)} ${escHtml(customer.ort)}` : '',
    customer.land && customer.land !== 'DE' ? escHtml(customer.land) : '',
  ].filter(Boolean).join('<br>')

  return `<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="UTF-8">
<title>Rechnung ${escHtml(invoice.invoice_number ?? '')} - ${escHtml(company.company_name ?? '')}</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: Arial, Helvetica, sans-serif; color: #1f2321; background: #fff; padding: 36px; }
  .muted { color: #929292; }
  .label { color: #929292; font-size: 10px; letter-spacing: .04em; text-transform: uppercase; }
  .top { display: grid; grid-template-columns: 1fr 260px; min-height: 112px; border-bottom: 1px solid #ddd; }
  .brand { font-size: 18px; font-weight: 700; margin-bottom: 10px; }
  .small { font-size: 12px; line-height: 1.55; }
  .right { text-align: right; }
  .doc { font-size: 10px; letter-spacing: .06em; text-transform: uppercase; color: #929292; }
  .no { font-size: 34px; font-weight: 800; margin: 6px 0 4px; }
  .due { color: #21610f; font-weight: 700; }
  .parties { display: grid; grid-template-columns: 1fr 280px; min-height: 160px; padding-top: 38px; border-bottom: 1px solid #ddd; }
  .recipient { margin-top: 18px; font-size: 15px; line-height: 1.45; }
  .recipient strong { font-weight: 800; }
  .service { margin-top: 18px; font-size: 14px; line-height: 1.65; }
  .meta { display: grid; grid-template-columns: 1fr 1.45fr 1.45fr 1.25fr; padding: 14px 18px 13px; margin-top: 18px; border: 1px solid #e3e8e5; border-radius: 10px; gap: 30px; background: #f5f8f6; }
  .meta strong { display: block; margin-top: 6px; font-size: 13px; }
  table.items { width: 100%; border-collapse: collapse; margin-top: 22px; }
  table.items th { color: #929292; font-size: 10px; font-weight: 500; letter-spacing: .04em; text-align: left; padding: 0 0 10px; border-bottom: 1px solid #ddd; }
  table.items th.num, table.items td.num { text-align: right; }
  table.items td { padding: 11px 0; border-bottom: 1px solid #e4e4e4; font-size: 13px; vertical-align: top; }
  table.items td.desc { padding-left: 22px; }
  table.items td.total { font-weight: 700; }
  .amounts { width: 330px; margin: 18px 0 28px auto; border-top: 1px solid #ddd; }
  .amount-row { display: flex; justify-content: space-between; padding: 9px 0; border-bottom: 1px solid #e4e4e4; color: #666; font-size: 13px; }
  .amount-row strong { color: #171717; }
  .grand { display: flex; justify-content: space-between; padding-top: 14px; font-size: 19px; font-weight: 800; }
  .pay { display: grid; grid-template-columns: 1fr 1fr; gap: 80px; padding: 22px 0 18px; border-top: 1px solid #ddd; border-bottom: 1px solid #ddd; }
  .pay strong { display: block; margin: 11px 0 5px; font-size: 13px; }
  .footer { color: #929292; font-size: 10px; line-height: 1.45; padding-top: 12px; }
  @media print {
    body { padding: 12mm; }
    @page { margin: 0; }
  }
</style>
</head>
<body>

<div class="top">
  <div>
    <div class="brand">${escHtml(company.company_name || 'Meine Firma')}</div>
    <div class="small muted">${escHtml(company.inhaber || 'Max Mustermann · Einzelunternehmen')}</div>
    <div class="small muted" style="margin-top:18px">${escHtml(company.strasse || '')} · ${escHtml(`${company.plz || ''} ${company.ort || ''}`.trim())}</div>
    ${company.email ? `<div class="small muted">${escHtml(company.email)}</div>` : ''}
  </div>
  <div class="right">
    <div class="doc">Rechnung</div>
    <div class="no">${escHtml(invoice.invoice_number ?? '-')}</div>
    <div class="small muted">Datum: ${fmtDate(invoice.date)}</div>
    <div class="small due">Fällig: ${dueDate}</div>
  </div>
</div>

<div class="parties">
  <div>
    <div class="label">Rechnungsempfänger</div>
    <div class="recipient">${customerBlock || '<em>Keine Adresse hinterlegt</em>'}</div>
  </div>
  <div class="right">
    <div class="label">Leistungszeitraum</div>
    <div class="service">
      <strong>${servicePeriod}</strong><br>
      ${customer.ust_idnr ? `USt-IdNr. ${escHtml(customer.ust_idnr)}<br>` : ''}
      ${company.st_nr_de ? `Steuer-Nr. ${escHtml(company.st_nr_de)}` : ''}
    </div>
  </div>
</div>

<div class="meta">
  <div><span class="label">Rechnungs-Nr.</span><strong>${escHtml(invoice.invoice_number ?? '-')}</strong></div>
  <div><span class="label">Datum</span><strong>${fmtDate(invoice.date)}</strong></div>
  <div><span class="label">Zahlungsziel</span><strong>${paymentGoal}</strong></div>
  <div><span class="label">Projektreferenz</span><strong>${escHtml(invoice.description || '-')}</strong></div>
</div>

<table class="items">
  <thead>
    <tr>
      <th style="width:34px">#</th>
      <th>Leistung / Beschreibung</th>
      <th class="num" style="width:86px">Menge</th>
      <th class="num" style="width:105px">Einzel EUR</th>
      <th class="num" style="width:110px">Gesamt EUR</th>
    </tr>
  </thead>
  <tbody>
    ${posRows}
  </tbody>
</table>

<div class="amounts">
  <div class="amount-row"><span>Nettobetrag</span><strong>${eur(invoice.netto)}</strong></div>
  <div class="amount-row"><span>zzgl. ${Math.round(invoice.ust_rate * 100)}% MwSt.</span><strong>${eur(invoice.ust_amount)}</strong></div>
  <div class="grand"><span>Gesamtbetrag</span><span>${eur(invoice.brutto)}</span></div>
</div>

<div class="pay">
  <div>
    <div class="label">Bankverbindung</div>
    <strong>${escHtml(company.company_name || 'Meine Firma')} · ${escHtml(company.bank_name || 'Meine Bank')}</strong>
    <div>${company.iban ? `IBAN ${escHtml(company.iban)}` : ''}</div>
    <div>${company.bic ? `BIC ${escHtml(company.bic)}` : ''}</div>
  </div>
  <div>
    <div class="label">Verwendungszweck</div>
    <strong>RE ${escHtml(invoice.invoice_number ?? '-')} · ${escHtml(invoice.customer_name)}</strong>
    <div>Bitte bei Überweisung angeben.</div>
    <div>Vielen Dank für Ihr Vertrauen.</div>
  </div>
</div>

<div class="footer">
  <span>${escHtml(company.company_name || 'Meine Firma')} · ${escHtml(company.inhaber || '')} · ${escHtml(company.strasse || '')}, ${escHtml(`${company.plz || ''} ${company.ort || ''}`.trim())}${company.st_nr_de ? ` · St-Nr. ${escHtml(company.st_nr_de)}` : ''}</span>
</div>

</body>
</html>`
}
