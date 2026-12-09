import { csvField, csvNum } from '@/lib/csv'
import type { FyrstMatchReviewResponse, FyrstMatchReviewStatus } from '@/lib/api/taxPackageImports'

const STATUS_LABEL: Record<FyrstMatchReviewStatus, string> = {
  unmatched: 'Offen',
  matched: 'Gematcht',
  ignored: 'Ignoriert',
  missing_receipt: 'Fehlender Beleg',
}

function amount(n: number | null | undefined): string {
  return n == null ? '' : csvNum(n)
}

const HEADER = [
  'Bankdatum',
  'Bankstatus',
  'Abgleichstatus',
  'Belegprüfung',
  'Bank-Gegenpartei',
  'Bank-Verwendungszweck',
  'Bank-Betrag (EUR)',
  'Bank-Quelle',
  'Expense-ID',
  'Expense-Datum',
  'Expense-Lieferant',
  'Expense-Kategorie',
  'Expense-Kostentyp',
  'Expense-Netto (EUR)',
  'Expense-USt-Satz',
  'Expense-Notiz',
  'Receipt-ID',
  'Receipt-Status',
  'Receipt-Rechnungsnummer',
  'Receipt-Datum',
  'Receipt-Brutto (EUR)',
  'Receipt-USt (EUR)',
  'Receipt-Dateipfad',
  'Klärhinweis',
]

export function fyrstMatchingExportFilename(year: number, status: FyrstMatchReviewStatus): string {
  return `FYRST_Bank-Beleg-Abgleich_${year}_${status}.csv`
}

export function buildFyrstMatchingExportCsv(
  resp: FyrstMatchReviewResponse,
  meta: { year: number; status: FyrstMatchReviewStatus },
): string {
  const lines: string[] = [
    csvField('FYRST Bank-zu-Beleg-Abgleich'),
    [csvField('Jahr'), csvField(String(meta.year))].join(';'),
    [csvField('Filter'), csvField(STATUS_LABEL[meta.status])].join(';'),
    [csvField('FYRST gesamt'), csvField(String(resp.summary.total))].join(';'),
    [csvField('Offen'), csvField(String(resp.summary.unmatched_count))].join(';'),
    [csvField('Gematcht'), csvField(String(resp.summary.matched_count))].join(';'),
    [csvField('Ignoriert'), csvField(String(resp.summary.ignored_count))].join(';'),
    [csvField('Fehlender Beleg'), csvField(String(resp.summary.missing_receipt_count))].join(';'),
    '',
    csvField('Hinweis: Diese Arbeitsliste verbindet FYRST-bank_transaction mit bestehenden Expenses/Receipts sowie mit direkt verknüpften Belegtransaktionen (kein DATEV-/Expense-Match nötig). Sie erzeugt keine Expenses, keine Belege und keine Steuer-Kennziffern. Klärfälle mit fehlendem Beleg müssen vor steuerlicher Ableitung fachlich geprüft werden.'),
    '',
    HEADER.map(csvField).join(';'),
  ]

  for (const item of resp.items) {
    const expense = item.expense_detail
    const receipt = item.receipt_detail
    // Beleg-Match (additiver Weg ohne Expense/DATEV): kein expense_detail/receipt_detail,
    // stattdessen belegtransaktion_detail - Beleg-/Lieferanten-/Dateipfad-Spalten daraus befüllen.
    const beleg = item.belegtransaktion_detail
    const belegUst = beleg && beleg.brutto != null && beleg.netto != null ? beleg.brutto - beleg.netto : null
    lines.push([
      csvField(item.date),
      csvField(item.status),
      csvField(item.reconciliation_label),
      csvField(item.receipt_check),
      csvField(item.counterparty),
      csvField(item.purpose),
      csvField(amount(item.amount)),
      csvField(item.source_file),
      csvField(expense?.id),
      csvField(expense?.date ?? beleg?.date),
      csvField(expense?.vendor_name ?? beleg?.vendor_name),
      csvField(expense?.category_name),
      csvField(expense?.cost_type),
      csvField(amount(expense?.amount_netto ?? beleg?.netto)),
      csvField(expense ? csvNum(expense.vat_rate * 100) + ' %' : ''),
      csvField(expense?.notes ?? beleg?.notes),
      csvField(receipt?.id ?? expense?.receipt_id ?? beleg?.id),
      csvField(receipt?.status ?? beleg?.payment_status),
      csvField(receipt?.invoice_number ?? beleg?.invoice_number),
      csvField(receipt?.document_date ?? beleg?.date),
      csvField(amount(receipt?.gross_amount ?? beleg?.brutto)),
      csvField(amount(receipt?.vat_amount ?? belegUst)),
      csvField(receipt?.file_path ?? beleg?.beleg_path),
      csvField(item.receipt_issue),
    ].join(';'))
  }

  return lines.join('\r\n')
}
