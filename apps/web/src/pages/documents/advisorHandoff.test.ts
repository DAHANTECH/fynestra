import { describe, expect, it } from 'vitest'
import type { BookingItem } from '@/lib/api/types'
import { buildAdvisorHandoffClipboardText } from './advisorHandoff'

const BOOKINGS: BookingItem[] = [
  {
    id: 'bt-linked',
    date: '2026-04-08',
    counterparty: 'DATEV EG',
    purpose: 'Rechnung April',
    amount: -59.50,
    status: 'matched',
    source_file: 'FYRST_2026-04.csv',
    vendor_name: 'DATEV EG',
    has_expense: true,
    expense_id: 'exp-datev',
    expense_amount_netto: 59.50,
    receipt_id: 'rec-datev',
    receipt_status: 'linked',
    receipt_file_path: '/receipts/20260408_EK_DATEV_TEST-1001.pdf',
    receipt_invoice_number: 'TEST-1001',
    receipt_document_date: '2026-04-08',
    receipt_gross_amount: 59.50,
    receipt_vat_amount: 9.50,
    open_receipt_task_id: null,
    open_receipt_task_note: null,
  },
  {
    id: 'bt-missing',
    date: '2026-04-16',
    counterparty: 'BEISPIELSOFTWARE',
    purpose: 'Upgrade',
    amount: -120.00,
    status: 'matched',
    source_file: 'FYRST_2026-04.csv',
    vendor_name: 'BEISPIELSOFTWARE',
    has_expense: true,
    expense_id: 'exp-beispielsoftware',
    expense_amount_netto: 120.00,
    receipt_id: null,
    receipt_status: null,
    receipt_file_path: null,
    receipt_invoice_number: null,
    receipt_document_date: null,
    receipt_gross_amount: null,
    receipt_vat_amount: null,
    open_receipt_task_id: 'rt-tech',
    open_receipt_task_note: 'Beleg nachreichen',
  },
]

describe('advisorHandoff', () => {
  it('builds a manual handoff copy text with scope and deliverables', () => {
    const text = buildAdvisorHandoffClipboardText(BOOKINGS, {
      year: 2026,
      scopeLabel: '2 ausgewählte Kontobewegungen',
      csvFilename: 'FYNESTRA_Steuerberater_Belegnachweis_2026_selected.csv',
      xlsxFilename: 'FYNESTRA_Steuerberater_Belegnachweis_2026_selected.xlsx',
      receiptPackageFilename: 'FYNESTRA_Belegpaket_2026_selected.zip',
      datevInboundEmail: 'eingang@datev.example.com',
      datevOutboundEmail: 'ausgang@datev.example.com',
      datevOtherEmail: 'sonstige@datev.example.com',
    })

    expect(text).toContain('FYNESTRA Belegzentrale - Steuerberater-Uebergabe')
    expect(text).toContain('Umfang: 2 ausgewählte Kontobewegungen')
    expect(text).toContain('Beleg verknuepft: 1')
    expect(text).toContain('Beleg fehlt: 1')
    expect(text).toContain('Nachweis CSV: FYNESTRA_Steuerberater_Belegnachweis_2026_selected.csv')
    expect(text).toContain('Belegpaket ZIP: FYNESTRA_Belegpaket_2026_selected.zip')
    expect(text).toContain('Eingangsrechnungen: eingang@datev.example.com')
    expect(text).toContain('Ausgangsrechnungen: ausgang@datev.example.com')
    expect(text).toContain('Sonstige Belege: sonstige@datev.example.com')
    expect(text).toContain('manifest.csv mit Exportstatus und Fehlstellen')
    expect(text).toContain('Versand aus FYNESTRA erfolgt aktuell noch manuell')
  })
})
