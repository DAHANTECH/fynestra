import { describe, expect, it } from 'vitest'
import type { BookingItem } from '@/lib/api/types'
import {
  advisorEvidenceFilename,
  buildAdvisorEvidenceCsv,
  buildAdvisorEvidenceXlsx,
} from './advisorEvidenceExport'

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
    counterparty: '=BEISPIELSOFTWARE. TEST',
    purpose: 'Beispielsoftware Plus; Upgrade',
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
    open_receipt_task_id: 'rt-beispielsoftware',
    open_receipt_task_note: 'Beleg nachreichen',
  },
  {
    id: 'bt-open',
    date: '2026-03-31',
    counterparty: 'Unbekannt',
    purpose: 'Noch offen',
    amount: 50,
    status: 'unmatched',
    source_file: 'FYRST_2026-04.csv',
    vendor_name: null,
    has_expense: false,
    expense_id: null,
    expense_amount_netto: null,
    receipt_id: null,
    receipt_status: null,
    receipt_file_path: null,
    receipt_invoice_number: null,
    receipt_document_date: null,
    receipt_gross_amount: null,
    receipt_vat_amount: null,
    open_receipt_task_id: null,
    open_receipt_task_note: null,
  },
]

describe('advisorEvidenceExport', () => {
  it('erstellt einen Steuerberater-CSV-Nachweis mit getrenntem Buchungs- und Belegstatus', () => {
    const csv = buildAdvisorEvidenceCsv(BOOKINGS, {
      year: 2026,
      scope: 'filtered',
      scopeLabel: '3 gefilterte Kontobewegungen',
      generatedAt: '2026-06-16T12:00:00.000Z',
    })

    expect(advisorEvidenceFilename(2026, 'filtered', 'csv')).toBe('FYNESTRA_Steuerberater_Belegnachweis_2026_filtered.csv')
    expect(csv).toContain('FYNESTRA Steuerberater-Belegnachweis')
    expect(csv).toContain('"Liste";"Belegtyp";"Position";"Referenz / RE-/WC-Nr.";"Betrag (EUR)";"Klassifikation";"Buchungsstatus";"Belegstatus";"Belegdatei";"FYNESTRA Receipt-ID";"Nachweis über";"Abgleich";"Abgleichsdetail";"Matching-Pruefstatus";"Matching-Grundlage";"Kontodatum";"Quelle";"Kommentar FYNESTRA";"Notiz Kanzlei";"Buchungs-ID";"Expense-ID"')
    expect(csv).toContain('"Belegzentrale Kontobewegungen";"Rechnungseingang";"DATEV EG";"TEST-1001";"-59,50";"Kontobewegung mit Beleg";"Zugeordnet";"Beleg in FYNESTRA verknüpft";"20260408_EK_DATEV_TEST-1001.pdf";"rec-datev";"Echter Receipt-Link über bank_transaction -> expense -> receipt";"Betrag passt";"Beleg brutto entspricht der Kontobewegung";"Kein Vorschlag";"Kein offener Matching-Vorschlag erforderlich.";"2026-04-08";"FYRST_2026-04.csv";"Rechnung April | Beleg rec-datev ist mit der Expense verknüpft";"";"bt-linked";"exp-datev"')
    expect(csv).toContain('"Belegzentrale Kontobewegungen";"Rechnungseingang";"\'=BEISPIELSOFTWARE. TEST";"bt-missing";"-120,00";"Kontobewegung mit fehlendem Beleg";"Zugeordnet";"Beleg fehlt";"";"";"Echte Expense vorhanden, Receipt-Link fehlt";"Netto passt";"Expense netto entspricht der Kontobewegung, Bruttobeleg fehlt noch";"Kein Vorschlag";"Für diese Kontobewegung gibt es aktuell keinen echten Matching-Vorschlag.";"2026-04-16";"FYRST_2026-04.csv";"Beispielsoftware Plus; Upgrade | Zugeordnet, Beleg fehlt noch | Belegaufgabe: Beleg nachreichen";"";"bt-missing";"exp-beispielsoftware"')
    expect(csv).toContain('"Belegzentrale Kontobewegungen";"Sonstige";"Unbekannt";"bt-open";"50,00";"Offene Kontobewegung";"Offen";"Noch nicht zugeordnet";"";"";"Bankbewegung noch ohne Expense-Link";"Nicht prüfbar";"Ohne Expense-Link noch kein Betragsabgleich möglich";"Kein Vorschlag";"Kein offener Matching-Vorschlag erforderlich.";"2026-03-31"')
    expect(csv).not.toContain('"\'-120,00"')
    expect(csv).toContain('kein DATEV-Upload')
  })

  it('entschaerft Formelstarts auch nach fuehrendem Zeilenumbruch im CSV', () => {
    const csv = buildAdvisorEvidenceCsv([
      {
        ...BOOKINGS[1],
        id: 'bt-lf-formula',
        counterparty: '\n=HYPERLINK("https://example.invalid","x")',
      },
    ], {
      year: 2026,
      scope: 'selected',
      scopeLabel: '1 ausgewählte Kontobewegung',
      generatedAt: '2026-06-16T12:00:00.000Z',
    })

    expect(csv).toContain('"\'\n=HYPERLINK(""https://example.invalid"",""x"")"')
  })

  it('laesst Belegdatei leer, wenn ein verknuepfter Receipt keinen Dateipfad hat', () => {
    const csv = buildAdvisorEvidenceCsv([
      {
        ...BOOKINGS[0],
        receipt_file_path: null,
      },
    ], {
      year: 2026,
      scope: 'selected',
      scopeLabel: '1 ausgewählte Kontobewegung',
      generatedAt: '2026-06-16T12:00:00.000Z',
    })

    expect(csv).toContain('"Kontobewegung mit Beleg";"Zugeordnet";"Beleg in FYNESTRA verknüpft";"";"rec-datev";"Echter Receipt-Link über bank_transaction -> expense -> receipt"')
  })

  it('kennzeichnet vermutete Stripe- oder PayPal-Gebuehren im Nachweis getrennt als Abgleichshinweis', () => {
    const csv = buildAdvisorEvidenceCsv([
      {
        ...BOOKINGS[0],
        id: 'bt-fee',
        counterparty: 'Stripe Payments',
        purpose: 'Stripe payout after fees',
        amount: 55.5,
        receipt_gross_amount: 59.50,
        expense_amount_netto: 59.50,
      },
    ], {
      year: 2026,
      scope: 'selected',
      scopeLabel: '1 ausgewählte Kontobewegung',
      generatedAt: '2026-06-16T12:00:00.000Z',
    })

    expect(csv).toContain('"55,50";"Kontobewegung mit Beleg";"Zugeordnet";"Beleg in FYNESTRA verknüpft";"20260408_EK_DATEV_TEST-1001.pdf";"rec-datev";"Echter Receipt-Link über bank_transaction -> expense -> receipt";"Fee-Hinweis";"Stripe-Auszahlung liegt 4,00 EUR unter beleg brutto";"Kein Vorschlag"')
    expect(csv).toContain('kein DATEV-Upload')
  })

  it('entschaerft Formelstarts auch nach fuehrendem Whitespace im CSV', () => {
    const csv = buildAdvisorEvidenceCsv([
      {
        ...BOOKINGS[1],
        id: 'bt-space-formula',
        counterparty: ' \t=SUM(1,1)',
      },
    ], {
      year: 2026,
      scope: 'selected',
      scopeLabel: '1 ausgewählte Kontobewegung',
      generatedAt: '2026-06-16T12:00:00.000Z',
    })

    expect(csv).toContain('"\' \t=SUM(1,1)"')
  })

  it('erstellt eine echte XLSX-Datei mit Zahlen und Datumswerten im Worksheet', () => {
    const xlsx = buildAdvisorEvidenceXlsx(BOOKINGS.slice(0, 2), {
      year: 2026,
      scope: 'selected',
      scopeLabel: '2 ausgewählte Kontobewegungen',
      generatedAt: '2026-06-16T12:00:00.000Z',
    })
    const raw = new TextDecoder().decode(xlsx)

    expect(advisorEvidenceFilename(2026, 'selected', 'xlsx')).toBe('FYNESTRA_Steuerberater_Belegnachweis_2026_selected.xlsx')
    expect(xlsx[0]).toBe(0x50)
    expect(xlsx[1]).toBe(0x4B)
    expect(raw).toContain('xl/worksheets/sheet1.xml')
    expect(raw).toContain('FYNESTRA Steuerberater-Belegnachweis')
    expect(raw).toContain('<v>-59.5</v>')
    expect(raw).toContain('<v>-120</v>')
    expect(raw).toContain('<autoFilter ref="A9:U11"/>')
    expect(raw).toContain('<t>bt-linked</t>')
    expect(raw).toContain('<t>exp-datev</t>')
    expect(raw).toContain('<t>=BEISPIELSOFTWARE. TEST</t>')
    expect(raw).toContain('<t>Beispielsoftware Plus; Upgrade | Zugeordnet, Beleg fehlt noch | Belegaufgabe: Beleg nachreichen</t>')
    expect(raw).toContain('<t>20260408_EK_DATEV_TEST-1001.pdf</t>')
    expect(raw).not.toContain('<f>')
  })

  it('laesst ungueltige ISO-Daten im XLSX als Text stehen', () => {
    const xlsx = buildAdvisorEvidenceXlsx([
      {
        ...BOOKINGS[0],
        id: 'bt-invalid-date',
        date: '2026-02-31',
        receipt_document_date: '2026-02-31',
      },
    ], {
      year: 2026,
      scope: 'selected',
      scopeLabel: '1 ausgewählte Kontobewegung',
      generatedAt: '2026-06-16T12:00:00.000Z',
    })
    const raw = new TextDecoder().decode(xlsx)

    expect(raw).toContain('<t>2026-02-31</t>')
  })

  it('entfernt ungueltige XML-Control-Characters im XLSX-Text', () => {
    const xlsx = buildAdvisorEvidenceXlsx([
      {
        ...BOOKINGS[0],
        id: 'bt-control-char',
        purpose: 'Acme\u0000\u000bGmbH',
      },
    ], {
      year: 2026,
      scope: 'selected',
      scopeLabel: '1 ausgewählte Kontobewegung',
      generatedAt: '2026-06-16T12:00:00.000Z',
    })
    const raw = new TextDecoder().decode(xlsx)

    expect(raw).toContain('<t>AcmeGmbH | Beleg rec-datev ist mit der Expense verknüpft</t>')
    expect(raw).not.toContain('Acme\u0000')
    expect(raw).not.toContain('Acme\u000b')
  })
})
