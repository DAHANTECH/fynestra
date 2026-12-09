import { describe, expect, it, vi } from 'vitest'
import {
  buildFyrstAdvisorExportReceiptCopyText,
  buildFyrstReceiptTaskAdvisorPreviewRows,
  buildFyrstReceiptTaskAdvisorHandoffCsv,
  buildFyrstReceiptTaskExportCsv,
  buildFyrstReceiptTaskFollowupCsv,
  fyrstReceiptTaskAdvisorHandoffFilename,
  fyrstReceiptTaskExportFilename,
  fyrstReceiptTaskFollowupFilename,
} from './fyrstReceiptTaskExport'
import type { FyrstReceiptTaskListResponse } from '@/lib/api/taxPackageImports'

describe('fyrstReceiptTaskExport', () => {
  it('baut einen lokalen Kopiertext fuer die Steuerberater-Export-Quittung', () => {
    const text = buildFyrstAdvisorExportReceiptCopyText({
      exportedAt: '2026-06-16T20:00:00.000Z',
      filename: 'FYRST_Steuerberater-Uebergabe_Beleg-Aufgaben_2026_open_vendor.csv',
      selectionMode: 'Sichtbare Seite',
      vendorCount: 2,
      taskCount: 3,
    })

    expect(text).toContain('FYRST Steuerberater-Export-Quittung')
    expect(text).toContain('Datei: FYRST_Steuerberater-Uebergabe_Beleg-Aufgaben_2026_open_vendor.csv')
    expect(text).toContain('Auswahlmodus: Sichtbare Seite')
    expect(text).toContain('Lieferanten: 2')
    expect(text).toContain('Aufgaben: 3')
    expect(text).toContain('kein Server-Write')
    expect(text).toContain('keine Beleg- oder Steuer-KZ-Erzeugung')
    expect(text).not.toContain('tax_rate_id')
  })

  it('exportiert die gefilterte Beleg-Aufgabenliste mit Links und ohne Steuer-KZ-Ableitung', () => {
    vi.stubGlobal('window', { location: { origin: 'http://127.0.0.1:5180' } })
    const resp: FyrstReceiptTaskListResponse = {
      note: 'Beleg-Aufgaben sind operative Klaerfaelle.',
      summary: {
        year: 2026,
        status: 'open',
        total: 2,
        open_count: 1,
        resolved_count: 1,
        cancelled_count: 0,
      },
      items: [
        {
          id: 'rt-open',
          status: 'open',
          source: 'fyrst_matching',
          bank_transaction_id: 'bt-fyrst-open',
          expense_id: 'exp-open',
          vendor_id: 'ven-acme',
          vendor_name: 'ACME GmbH',
          amount: 123.45,
          booking_date: '2026-01-10',
          created_at: '2026-01-11 09:00:00',
          closed_at: null,
          cancel_reason: null,
          resolved_at: null,
          resolved_receipt_id: null,
          receipt_invoice_number: null,
          receipt_file_path: null,
          note: 'Beleg nachfordern',
          age_days: 42,
          candidate_receipts: [],
          history: [],
        },
        {
          id: 'rt-resolved',
          status: 'resolved',
          source: 'fyrst_matching',
          bank_transaction_id: 'bt-fyrst-resolved',
          expense_id: 'exp-resolved',
          vendor_id: 'ven-hosting',
          vendor_name: 'Hosting AG',
          amount: 77,
          booking_date: '2026-02-10',
          created_at: '2026-02-11 09:00:00',
          closed_at: '2026-02-12 09:00:00',
          cancel_reason: null,
          resolved_at: '2026-02-12 09:00:00',
          resolved_receipt_id: 'rec-1',
          receipt_invoice_number: 'R-2026-1',
          receipt_file_path: 'https://example.test/receipt.pdf',
          note: null,
          age_days: 1,
          candidate_receipts: [],
          history: [],
        },
      ],
    }

    const csv = buildFyrstReceiptTaskExportCsv(resp, { year: 2026, status: 'open', sort: 'priority' })

    expect(fyrstReceiptTaskExportFilename(2026, 'open', 'priority')).toBe('FYRST_Beleg-Aufgaben_2026_open_priority.csv')
    expect(csv).toContain('FYRST Beleg-Aufgaben Arbeitsliste')
    expect(csv).toContain('leitet keine Steuer-Kennziffern ab')
    expect(csv).toContain('http://127.0.0.1:5180/tax-package?fyrstTask=rt-open&fyrstTaskYear=2026&fyrstTaskStatus=open&fyrstTaskSort=priority&fyrstTaskOffset=0')
    expect(csv).toContain('https://example.test/receipt.pdf')
    expect(csv).toContain('ACME GmbH')
    expect(csv).toContain('Hoch')
    expect(csv).not.toContain('tax_rate_id')
  })

  it('setzt fuer Aufgaben jenseits der ersten Seite den passenden Tabellen-Offset', () => {
    vi.stubGlobal('window', { location: { origin: 'http://127.0.0.1:5180' } })
    const items: FyrstReceiptTaskListResponse['items'] = Array.from({ length: 51 }, (_unused, index) => ({
      id: `rt-${index + 1}`,
      status: 'open',
      source: 'fyrst_matching',
      bank_transaction_id: `bt-${index + 1}`,
      expense_id: `exp-${index + 1}`,
      vendor_id: null,
      vendor_name: `Vendor ${index + 1}`,
      amount: index + 1,
      booking_date: '2026-01-10',
      created_at: '2026-01-11 09:00:00',
      closed_at: null,
      cancel_reason: null,
      resolved_at: null,
      resolved_receipt_id: null,
      receipt_invoice_number: null,
      receipt_file_path: null,
      note: null,
      age_days: index,
          candidate_receipts: [],
          history: [],
    }))

    const csv = buildFyrstReceiptTaskExportCsv({
      note: 'x',
      summary: { year: 2026, status: 'open', total: 51, open_count: 51, resolved_count: 0, cancelled_count: 0 },
      items,
    }, { year: 2026, status: 'open', sort: 'priority' })

    expect(csv).toContain('fyrstTask=rt-51&fyrstTaskYear=2026&fyrstTaskStatus=open&fyrstTaskSort=priority&fyrstTaskOffset=50')
  })

  it('respektiert den Start-Index beim Export einer aktuellen Seitenauswahl', () => {
    vi.stubGlobal('window', { location: { origin: 'http://127.0.0.1:5180' } })
    const resp: FyrstReceiptTaskListResponse = {
      note: 'x',
      summary: { year: 2026, status: 'open', total: 1, open_count: 1, resolved_count: 0, cancelled_count: 0 },
      items: [{
        id: 'rt-page-2',
        status: 'open',
        source: 'fyrst_matching',
        bank_transaction_id: 'bt-page-2',
        expense_id: 'exp-page-2',
        vendor_id: 'ven-page',
        vendor_name: 'Page Vendor',
        amount: 49,
        booking_date: '2026-01-10',
        created_at: '2026-01-11 09:00:00',
        closed_at: null,
        cancel_reason: null,
        resolved_at: null,
        resolved_receipt_id: null,
        receipt_invoice_number: null,
        receipt_file_path: null,
        note: null,
        age_days: 3,
          candidate_receipts: [],
          history: [],
      }],
    }

    const csv = buildFyrstReceiptTaskExportCsv(resp, { year: 2026, status: 'open', sort: 'priority', startIndex: 50 })

    expect(csv).toContain('fyrstTask=rt-page-2&fyrstTaskYear=2026&fyrstTaskStatus=open&fyrstTaskSort=priority&fyrstTaskOffset=50')
  })

  it('erstellt eine gruppierte Nachfassliste ohne Steuer-KZ-Ableitung', () => {
    vi.stubGlobal('window', { location: { origin: 'http://127.0.0.1:5180' } })
    const resp: FyrstReceiptTaskListResponse = {
      note: 'x',
      summary: { year: 2026, status: 'open', total: 3, open_count: 3, resolved_count: 0, cancelled_count: 0 },
      items: [
        {
          id: 'rt-a',
          status: 'open',
          source: 'fyrst_matching',
          bank_transaction_id: 'bt-a',
          expense_id: 'exp-a',
          vendor_id: 'ven-acme',
          vendor_name: 'ACME GmbH',
          amount: 100,
          booking_date: '2026-01-10',
          created_at: '2026-01-11 09:00:00',
          closed_at: null,
          cancel_reason: null,
          resolved_at: null,
          resolved_receipt_id: null,
          receipt_invoice_number: null,
          receipt_file_path: null,
          note: 'Rechnung fehlt',
          age_days: 30,
          candidate_receipts: [],
          history: [
            {
              changed_at: '2026-01-11 09:00:00',
              action: 'Angelegt',
              status: 'open',
              reason: 'Rechnung fehlt',
              receipt_id: null,
              receipt_invoice_number: null,
              receipt_file_path: null,
            },
          ],
        },
        {
          id: 'rt-b',
          status: 'open',
          source: 'fyrst_matching',
          bank_transaction_id: 'bt-b',
          expense_id: 'exp-b',
          vendor_id: 'ven-acme',
          vendor_name: 'ACME GmbH',
          amount: 50,
          booking_date: '2026-01-11',
          created_at: '2026-01-12 09:00:00',
          closed_at: null,
          cancel_reason: null,
          resolved_at: null,
          resolved_receipt_id: null,
          receipt_invoice_number: null,
          receipt_file_path: null,
          note: null,
          age_days: 7,
          candidate_receipts: [],
          history: [
            {
              changed_at: '2026-01-12 09:00:00',
              action: 'Angelegt',
              status: 'open',
              reason: null,
              receipt_id: null,
              receipt_invoice_number: null,
              receipt_file_path: null,
            },
            {
              changed_at: '2026-01-13 10:00:00',
              action: 'Wieder geöffnet',
              status: 'open',
              reason: 'Noch offen',
              receipt_id: null,
              receipt_invoice_number: null,
              receipt_file_path: null,
            },
          ],
        },
        {
          id: 'rt-c',
          status: 'open',
          source: 'fyrst_matching',
          bank_transaction_id: 'bt-c',
          expense_id: 'exp-c',
          vendor_id: 'ven-beta',
          vendor_name: 'Beta AG',
          amount: 75,
          booking_date: '2026-01-12',
          created_at: '2026-01-13 09:00:00',
          closed_at: null,
          cancel_reason: null,
          resolved_at: null,
          resolved_receipt_id: null,
          receipt_invoice_number: null,
          receipt_file_path: null,
          note: null,
          age_days: 12,
          candidate_receipts: [],
          history: [],
        },
      ],
    }

    const csv = buildFyrstReceiptTaskFollowupCsv(resp, { year: 2026, status: 'open', sort: 'priority', startIndex: 50 })

    expect(fyrstReceiptTaskFollowupFilename(2026, 'open', 'priority')).toBe('FYRST_Nachfassliste_Beleg-Aufgaben_2026_open_priority.csv')
    expect(csv).toContain('FYRST Nachfassliste Beleg-Aufgaben')
    expect(csv).toContain('keine Steuer-Kennziffern')
    expect(csv).toContain('"ACME GmbH";"2";"150,00";"30"')
    expect(csv).toContain('"Beta AG";"1";"75,00";"12"')
    expect(csv).toContain('"Angelegt";"Offen";"Rechnung fehlt"')
    expect(csv).toContain('"Wieder geöffnet";"Offen";"Noch offen"')
    expect(csv).toContain('fyrstTask=rt-a&fyrstTaskYear=2026&fyrstTaskStatus=open&fyrstTaskSort=priority&fyrstTaskOffset=50')
  })

  it('erstellt eine kompakte Steuerberater-Übergabe pro Lieferant read-only', () => {
    vi.stubGlobal('window', { location: { origin: 'http://127.0.0.1:5180' } })
    const resp: FyrstReceiptTaskListResponse = {
      note: 'x',
      summary: { year: 2026, status: 'open', total: 3, open_count: 3, resolved_count: 0, cancelled_count: 0 },
      items: [
        {
          id: 'rt-a',
          status: 'open',
          source: 'fyrst_matching',
          bank_transaction_id: 'bt-a',
          expense_id: 'exp-a',
          vendor_id: 'ven-acme',
          vendor_name: 'ACME GmbH',
          amount: 100,
          booking_date: '2026-01-10',
          created_at: '2026-01-11 09:00:00',
          closed_at: null,
          cancel_reason: null,
          resolved_at: null,
          resolved_receipt_id: null,
          receipt_invoice_number: null,
          receipt_file_path: null,
          note: 'Rechnung fehlt',
          age_days: 30,
          candidate_receipts: [],
          history: [
            {
              changed_at: '2026-01-11 09:00:00',
              action: 'Angelegt',
              status: 'open',
              reason: 'Rechnung fehlt',
              receipt_id: null,
              receipt_invoice_number: null,
              receipt_file_path: null,
            },
          ],
        },
        {
          id: 'rt-b',
          status: 'open',
          source: 'fyrst_matching',
          bank_transaction_id: 'bt-b',
          expense_id: 'exp-b',
          vendor_id: 'ven-acme',
          vendor_name: 'ACME GmbH',
          amount: 50,
          booking_date: '2026-01-11',
          created_at: '2026-01-12 09:00:00',
          closed_at: null,
          cancel_reason: null,
          resolved_at: null,
          resolved_receipt_id: null,
          receipt_invoice_number: null,
          receipt_file_path: null,
          note: null,
          age_days: 7,
          candidate_receipts: [],
          history: [
            {
              changed_at: '2026-01-13 10:00:00',
              action: 'Wieder geöffnet',
              status: 'open',
              reason: 'Noch offen',
              receipt_id: null,
              receipt_invoice_number: null,
              receipt_file_path: null,
            },
          ],
        },
        {
          id: 'rt-c',
          status: 'open',
          source: 'fyrst_matching',
          bank_transaction_id: 'bt-c',
          expense_id: 'exp-c',
          vendor_id: 'ven-beta',
          vendor_name: 'Beta AG',
          amount: 75,
          booking_date: '2026-01-09',
          created_at: '2026-01-10 09:00:00',
          closed_at: null,
          cancel_reason: null,
          resolved_at: null,
          resolved_receipt_id: null,
          receipt_invoice_number: null,
          receipt_file_path: null,
          note: null,
          age_days: 99,
          candidate_receipts: [],
          history: [],
        },
      ],
    }

    const csv = buildFyrstReceiptTaskAdvisorHandoffCsv(resp, { year: 2026, status: 'open', sort: 'vendor', startIndex: 50 })

    expect(fyrstReceiptTaskAdvisorHandoffFilename(2026, 'open', 'vendor')).toBe('FYRST_Steuerberater-Uebergabe_Beleg-Aufgaben_2026_open_vendor.csv')
    expect(csv).toContain('FYRST Steuerberater-Übergabe Beleg-Aufgaben')
    expect(csv).toContain('read-only')
    expect(csv).toContain('keine Steuer-Kennziffern')
    expect(csv).toContain('"ACME GmbH";"2";"150,00";"30";"Angelegt";"Offen";"Rechnung fehlt";"rt-a";"2026-01-10";"100,00"')
    expect(csv).toContain('"ACME GmbH";"";"";"";"Wieder geöffnet";"Offen";"Noch offen";"rt-b";"2026-01-11";"50,00"')
    expect(csv.indexOf('"ACME GmbH"')).toBeLessThan(csv.indexOf('"Beta AG"'))
    expect(csv).toContain('fyrstTask=rt-a&fyrstTaskYear=2026&fyrstTaskStatus=open&fyrstTaskSort=vendor&fyrstTaskOffset=50')
    expect(csv).not.toContain('tax_rate_id')
  })

  it('baut kompakte Steuerberater-Übergabe-Vorschauzeilen nach Lieferant', () => {
    const items: FyrstReceiptTaskListResponse['items'] = [
      {
        id: 'rt-a',
        status: 'open',
        source: 'fyrst_matching',
        bank_transaction_id: 'bt-a',
        expense_id: 'exp-a',
        vendor_id: 'ven-acme',
        vendor_name: 'ACME GmbH',
        amount: 100,
        booking_date: '2026-01-10',
        created_at: '2026-01-11 09:00:00',
        closed_at: null,
        cancel_reason: null,
        resolved_at: null,
        resolved_receipt_id: null,
        receipt_invoice_number: null,
        receipt_file_path: null,
        note: 'Rechnung fehlt',
        age_days: 30,
        candidate_receipts: [],
        history: [
          {
            changed_at: '2026-01-11 09:00:00',
            action: 'Angelegt',
            status: 'open',
            reason: 'Rechnung fehlt',
            receipt_id: null,
            receipt_invoice_number: null,
            receipt_file_path: null,
          },
        ],
      },
      {
        id: 'rt-b',
        status: 'open',
        source: 'fyrst_matching',
        bank_transaction_id: 'bt-b',
        expense_id: 'exp-b',
        vendor_id: 'ven-acme',
        vendor_name: 'ACME GmbH',
        amount: 50,
        booking_date: '2026-01-11',
        created_at: '2026-01-12 09:00:00',
        closed_at: null,
        cancel_reason: null,
        resolved_at: null,
        resolved_receipt_id: null,
        receipt_invoice_number: null,
        receipt_file_path: null,
        note: null,
        age_days: 7,
        candidate_receipts: [],
        history: [
          {
            changed_at: '2026-01-13 10:00:00',
            action: 'Wieder geöffnet',
            status: 'open',
            reason: 'Noch offen',
            receipt_id: null,
            receipt_invoice_number: null,
            receipt_file_path: null,
          },
        ],
      },
      {
        id: 'rt-c',
        status: 'open',
        source: 'fyrst_matching',
        bank_transaction_id: 'bt-c',
        expense_id: 'exp-c',
        vendor_id: 'ven-beta',
        vendor_name: 'Beta AG',
        amount: 75,
        booking_date: '2026-01-09',
        created_at: '2026-01-10 09:00:00',
        closed_at: null,
        cancel_reason: null,
        resolved_at: null,
        resolved_receipt_id: null,
        receipt_invoice_number: null,
        receipt_file_path: null,
        note: null,
        age_days: 99,
        candidate_receipts: [],
        history: [],
      },
    ]

    const rows = buildFyrstReceiptTaskAdvisorPreviewRows(items, 'vendor')

    expect(rows).toHaveLength(2)
    expect(rows[0]).toMatchObject({
      vendor: 'ACME GmbH',
      tasksCount: 2,
      total: 150,
      oldestAge: 30,
      latestAction: 'Wieder geöffnet',
      latestStatus: 'Offen',
      latestReason: 'Noch offen',
      nextTaskId: 'rt-a',
      nextBookingDate: '2026-01-10',
    })
    expect(rows[0].tasks.map(task => task.id)).toEqual(['rt-a', 'rt-b'])
    expect(rows[0].tasks[0]).toMatchObject({
      id: 'rt-a',
      booking_date: '2026-01-10',
      amount: 100,
      note: 'Rechnung fehlt',
    })
    const lastAcmeTaskHistory = rows[0].tasks[1].history[rows[0].tasks[1].history.length - 1]
    expect(lastAcmeTaskHistory).toMatchObject({
      action: 'Wieder geöffnet',
      reason: 'Noch offen',
    })
    expect(rows[1]).toMatchObject({
      vendor: 'Beta AG',
      tasksCount: 1,
      total: 75,
      oldestAge: 99,
      latestAction: null,
    })
  })
})
