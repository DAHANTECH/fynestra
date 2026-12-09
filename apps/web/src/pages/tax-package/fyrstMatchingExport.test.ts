import { describe, expect, it } from 'vitest'
import { buildFyrstMatchingExportCsv, fyrstMatchingExportFilename } from './fyrstMatchingExport'
import type { FyrstMatchReviewResponse } from '@/lib/api/taxPackageImports'

describe('fyrstMatchingExport', () => {
  it('exportiert den Bank-zu-Beleg-Abgleich mit Klärfall fuer fehlenden Beleg', () => {
    const resp: FyrstMatchReviewResponse = {
      note: 'Review-Liste',
      summary: {
        year: 2026,
        status: 'missing_receipt',
        total: 1,
        unmatched_count: 0,
        matched_count: 1,
        ignored_count: 0,
        missing_receipt_count: 1,
      },
      items: [{
        id: 'bt-fyrst-1',
        date: '2026-01-10',
        month: 1,
        year: 2026,
        direction: 'outflow',
        counterparty: 'ACME GmbH',
        purpose: 'Hosting Januar',
        amount: 12.34,
        status: 'matched',
        source_file: 'FYRST.csv',
        vendor_id: 'ven-acme',
        vendor_name: 'ACME GmbH',
        expense_id: 'exp-acme-jan',
        expense_vendor_name: 'ACME GmbH',
        reconciliation_status: 'missing_receipt',
        reconciliation_label: 'Klärfall: Beleg fehlt',
        receipt_check: 'missing',
        receipt_issue: 'Die gematchte Expense hat keinen receipt_id.',
        expense_detail: {
          id: 'exp-acme-jan',
          vendor_id: 'ven-acme',
          vendor_name: 'ACME GmbH',
          category_id: 'cat-hosting',
          category_name: 'Hosting',
          cost_type: 'BETRIEBSAUSG',
          amount_netto: 12.34,
          vat_rate: 0.19,
          date: '2026-01-10',
          month: 1,
          year: 2026,
          receipt_id: null,
          notes: 'Hosting Januar',
          import_key: 'exp-key',
        },
        receipt_detail: null,
        receipt_task: null,
        vendor_suggestions: [],
        expense_suggestions: [],
      }],
    }

    const csv = buildFyrstMatchingExportCsv(resp, { year: 2026, status: 'missing_receipt' })

    expect(fyrstMatchingExportFilename(2026, 'missing_receipt')).toBe('FYRST_Bank-Beleg-Abgleich_2026_missing_receipt.csv')
    expect(csv).toContain('FYRST Bank-zu-Beleg-Abgleich')
    expect(csv).toContain('Fehlender Beleg')
    expect(csv).toContain('Klärfall: Beleg fehlt')
    expect(csv).toContain('Die gematchte Expense hat keinen receipt_id.')
    expect(csv).toContain('ACME GmbH')
    expect(csv).toContain('erzeugt keine Expenses')
  })

  it('exportiert eine Beleg-Match-Zeile mit Beleg-/Lieferanten-/Dateipfad-Spalten aus belegtransaktion_detail', () => {
    const resp: FyrstMatchReviewResponse = {
      note: 'Review-Liste',
      summary: {
        year: 2026,
        status: 'matched',
        total: 1,
        unmatched_count: 0,
        matched_count: 1,
        ignored_count: 0,
        missing_receipt_count: 0,
      },
      items: [{
        id: 'bt-fyrst-2',
        date: '2026-01-10',
        month: 1,
        year: 2026,
        direction: 'outflow',
        counterparty: 'ACME GmbH',
        purpose: 'Hosting Januar',
        amount: 14.68,
        status: 'matched',
        source_file: 'FYRST.csv',
        vendor_id: null,
        vendor_name: null,
        expense_id: null,
        expense_vendor_name: null,
        reconciliation_status: 'matched_with_receipt',
        reconciliation_label: 'Gematcht mit Beleg (Belegtransaktion)',
        receipt_check: 'ok',
        receipt_issue: null,
        expense_detail: null,
        receipt_detail: null,
        belegtransaktion_detail: {
          id: 'belt-acme-jan',
          vendor_id: 'ven-acme',
          vendor_name: 'ACME GmbH',
          brutto: 14.68,
          netto: 12.34,
          date: '2026-01-10',
          month: 1,
          year: 2026,
          beleg_path: '/demo/belegtransaktion.pdf',
          notes: 'Hosting Januar',
          payment_status: 'paid',
          payment_date: '2026-01-10',
          invoice_number: 'ACME-2026-01',
        },
        receipt_task: null,
        vendor_suggestions: [],
        expense_suggestions: [],
        beleg_suggestions: [],
      }],
    }

    const csv = buildFyrstMatchingExportCsv(resp, { year: 2026, status: 'matched' })
    const lines = csv.split('\r\n')
    const dataLine = lines[lines.length - 1]

    expect(dataLine).toContain('ACME GmbH')
    expect(dataLine).toContain('/demo/belegtransaktion.pdf')
    expect(dataLine).toContain('ACME-2026-01')
    expect(dataLine).toContain('14,68')
    expect(dataLine).toContain('2,34')
    expect(csv).toContain('direkt verknüpften Belegtransaktionen')
  })
})
