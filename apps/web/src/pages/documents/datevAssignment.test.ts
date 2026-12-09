import { describe, expect, it } from 'vitest'
import {
  DATEV_ASSIGNMENT_EXPORT_COLUMNS,
  buildDatevAssignmentExportCsv,
  buildDatevAssignmentExportXlsx,
  buildDatevAssignmentItemClipboardText,
  buildDatevAssignmentWorklistClipboardText,
  classifyDatevAssignmentFile,
  countStatuses,
  datevAssignmentExportFilename,
  datevAssignmentWorklistItems,
  datevAssignmentExportPurpose,
  datevPaymentTag,
  isDatevAssignmentStatusDone,
  statusDefinitionsForView,
  DATEV_ASSIGNMENT_VIEWS,
  type DatevAssignmentWorklistFilters,
  type DatevAssignmentWorklistItem,
} from './datevAssignment'

const baseFilters: DatevAssignmentWorklistFilters = {
  view: 'alle',
  status: 'all',
  query: '',
  focus: 'all',
  paymentSource: 'all',
  sortKey: 'bank_row_no',
  sortDirection: 'asc',
}

const worklistItems: DatevAssignmentWorklistItem[] = [
  {
    bank_row_key: 'bank-2',
    bank_row_no: 2,
    booking_date: '2026-06-11',
    bank_amount: -59.5,
    counterparty: 'Google Ireland',
    purpose: 'Workspace Rechnung G-200',
    status: 'pruefen',
    confidence: 62,
    provider_name: 'Google',
    datev_search_term: 'G-200',
    receipt_row_no: 7,
    receipt_amount: 59,
    amount_delta: 0.5,
    reasons: ['Betrag mit Abweichung'],
    note: 'Belegkandidat vorhanden, aber prüfen.',
    feedback_status: 'belegnummer_falsch',
    corrected_invoice_number: 'G-200-KORR',
    feedback_note: 'Kanzlei soll Betrag prüfen',
  },
  {
    bank_row_key: 'bank-1',
    bank_row_no: 1,
    booking_date: '2026-06-10',
    bank_amount: -119,
    counterparty: 'Anthropic',
    purpose: 'Claude Rechnung INV-100',
    status: 'zuordnen',
    confidence: 92,
    provider_name: 'Anthropic',
    datev_search_term: 'INV-100',
    receipt_row_no: 3,
    receipt_amount: 119,
    amount_delta: 0,
    reasons: ['Rechnungsnummer passt'],
    note: 'Eindeutiger Vorschlag.',
  },
  {
    bank_row_key: 'bank-3',
    bank_row_no: 3,
    booking_date: '2026-06-12',
    bank_amount: -25,
    counterparty: 'Unbekannt',
    purpose: 'Kartenzahlung ohne Beleg',
    status: 'fehlt',
    confidence: 0,
    provider_name: 'Unbekannt',
    datev_search_term: '',
    receipt_row_no: null,
    receipt_amount: null,
    amount_delta: null,
    reasons: [],
    note: 'Kein passender Beleg gefunden.',
  },
]

describe('datevAssignment', () => {
  it('erkennt DATEV-Kontobewegungen zuerst über den Header', () => {
    expect(classifyDatevAssignmentFile('export.csv', 'Buchungsdatum;Verwendungszweck;Betrag in EUR;Anzahl Belege;Geprüft'))
      .toBe('bank')
  })

  it('erkennt DATEV-Belege zuerst über den Header', () => {
    expect(classifyDatevAssignmentFile('export.csv', 'Belegdatum;Rechnungsbetrag;Belegtyp;Geschäftspartner;Belegnummer'))
      .toBe('receipts')
  })

  it('nutzt Dateinamen nur als Fallback', () => {
    expect(classifyDatevAssignmentFile('kontobewegungen_2026.csv', '')).toBe('bank')
    expect(classifyDatevAssignmentFile('datev_belege_2026.csv', '')).toBe('receipts')
    expect(classifyDatevAssignmentFile('notizen.txt', '')).toBeNull()
  })

  it('trennt offene, erledigte und nicht belegpflichtige Statusgruppen', () => {
    expect(statusDefinitionsForView('offen').map((status) => status.id)).toEqual([
      'zuordnen',
      'beleg_da',
      'pruefen',
      'fehlt',
      'bestaetigt',
    ])
    expect(statusDefinitionsForView('erledigt').map((status) => status.id)).toEqual(['erledigt', 'gebucht'])
    expect(statusDefinitionsForView('keinbeleg').map((status) => status.id)).toEqual(['privat', 'einnahme', 'intern'])
  })

  it('zählt alle bekannten Status stabil', () => {
    const counts = countStatuses(['zuordnen', 'fehlt', 'fehlt', 'privat'])

    expect(counts.zuordnen).toBe(1)
    expect(counts.fehlt).toBe(2)
    expect(counts.privat).toBe(1)
    expect(counts.erledigt).toBe(0)
  })

  it('kennzeichnet den Export klar als Arbeitsliste, nicht als DATEV-Upload', () => {
    expect(DATEV_ASSIGNMENT_EXPORT_COLUMNS).toContain('DATEV-Suchbegriff')
    expect(DATEV_ASSIGNMENT_EXPORT_COLUMNS).toContain('Nutzerfeedback')
    expect(DATEV_ASSIGNMENT_EXPORT_COLUMNS).toContain('Korrigierte Belegnummer')
    expect(datevAssignmentExportPurpose()).toContain('kein DATEV-Buchungsstapel')
  })

  it('baut einen DATEV-Zuordnungs-CSV-Export mit Scope, Zahlen und Feedback', () => {
    const csv = buildDatevAssignmentExportCsv(worklistItems, {
      year: 2026,
      scope: 'visible',
      scopeLabel: '3 sichtbare Positionen',
      generatedAt: '2026-06-26T10:00:00.000Z',
    })

    expect(datevAssignmentExportFilename(2026, 'visible', 'csv')).toBe('FYNESTRA_DATEV_Zuordnung_2026_visible.csv')
    expect(csv).toContain('"FYNESTRA DATEV-Zuordnung Arbeitsliste"')
    expect(csv).toContain('"3 sichtbare Positionen"')
    expect(csv).toContain('"Hinweis: Arbeitsliste für manuelle DATEV-Belegzuordnung')
    expect(csv).toContain('"-59,50"')
    expect(csv).toContain('"belegnummer_falsch"')
    expect(csv).toContain('"G-200-KORR"')
    expect(csv).toContain('Betrag mit Abweichung')
  })

  it('baut einen echten XLSX-Export mit nativen Zahlen und Arbeitslisten-Hinweis', () => {
    const xlsx = buildDatevAssignmentExportXlsx(worklistItems.slice(0, 2), {
      year: 2026,
      scope: 'all',
      scopeLabel: '2 Positionen aus Arbeitsliste',
      generatedAt: '2026-06-26T10:00:00.000Z',
    })
    const raw = new TextDecoder().decode(xlsx)

    expect(datevAssignmentExportFilename(2026, 'all', 'xlsx')).toBe('FYNESTRA_DATEV_Zuordnung_2026_all.xlsx')
    expect(xlsx[0]).toBe(0x50)
    expect(xlsx[1]).toBe(0x4B)
    expect(raw).toContain('DATEV-Zuordnung Arbeitsliste')
    expect(raw).toContain('kein DATEV-Buchungsstapel')
    expect(raw).toContain('<v>-59.5</v>')
    expect(raw).toContain('G-200-KORR')
  })

  it('baut eine kopierbare DATEV-Arbeitsposition ohne Buchungsstapel-Semantik', () => {
    const text = buildDatevAssignmentItemClipboardText(worklistItems[0])

    expect(text).toContain('DATEV-Zuordnung Arbeitsposition')
    expect(text).toContain('Zeile: 2')
    expect(text).toContain('DATEV-Suchbegriff: G-200')
    expect(text).toContain('Bankbetrag: -59,50')
    expect(text).toContain('kein DATEV-Buchungsstapel')
  })

  it('baut eine sichtbare Arbeitsliste als tab-getrennten Copy-Block', () => {
    const text = buildDatevAssignmentWorklistClipboardText(worklistItems.slice(0, 2), {
      title: 'DATEV-Zuordnung 2026',
      scopeLabel: '2 sichtbare Positionen',
    })

    expect(text).toContain('kein DATEV-Buchungsstapel')
    expect(text).toContain('Zeile\tStatus\tDATEV-Suchbegriff')
    expect(text).toContain('2\tpruefen\tG-200')
    expect(text).toContain('1\tzuordnen\tINV-100')
  })

  it('filtert die DATEV-Arbeitsliste nach Ansicht, Status, Fokus und Suche', () => {
    expect(datevAssignmentWorklistItems(worklistItems, { ...baseFilters, view: 'offen' }))
      .toHaveLength(3)
    expect(datevAssignmentWorklistItems(worklistItems, { ...baseFilters, status: 'pruefen' }).map((item) => item.bank_row_key))
      .toEqual(['bank-2'])
    expect(datevAssignmentWorklistItems(worklistItems, { ...baseFilters, focus: 'missing' }).map((item) => item.bank_row_key))
      .toEqual(['bank-3'])
    expect(datevAssignmentWorklistItems(worklistItems, { ...baseFilters, focus: 'amount_delta' }).map((item) => item.bank_row_key))
      .toEqual(['bank-2'])
    expect(datevAssignmentWorklistItems(worklistItems, { ...baseFilters, query: 'claude inv-100' }).map((item) => item.bank_row_key))
      .toEqual(['bank-1'])
  })

  it('sortiert die DATEV-Arbeitsliste stabil nach gewählter Spalte', () => {
    expect(datevAssignmentWorklistItems(worklistItems, { ...baseFilters, sortKey: 'confidence', sortDirection: 'desc' }).map((item) => item.bank_row_key))
      .toEqual(['bank-1', 'bank-2', 'bank-3'])
    expect(datevAssignmentWorklistItems(worklistItems, { ...baseFilters, sortKey: 'booking_date', sortDirection: 'asc' }).map((item) => item.bank_row_key))
      .toEqual(['bank-1', 'bank-2', 'bank-3'])
    expect(datevAssignmentWorklistItems(worklistItems, { ...baseFilters, sortKey: 'provider_name', sortDirection: 'desc' }).map((item) => item.bank_row_key))
      .toEqual(['bank-3', 'bank-2', 'bank-1'])
    expect(datevAssignmentWorklistItems(worklistItems, { ...baseFilters, sortKey: 'datev_search_term', sortDirection: 'asc' }).map((item) => item.bank_row_key))
      .toEqual(['bank-3', 'bank-2', 'bank-1'])
  })
  it('leitet die Zahlungsquelle aus Gegenpartei und Verwendungszweck ab', () => {
    const basis = worklistItems[2]

    expect(datevPaymentTag({ ...basis, counterparty: 'PayPal Europe S.a.r.l.' })).toBe('paypal')
    expect(datevPaymentTag({ ...basis, counterparty: 'Stripe Payments UK' })).toBe('stripe')
    expect(datevPaymentTag({ ...basis, counterparty: 'ABRECHNUNG KARTE 1234' })).toBe('kreditkarte')
    expect(datevPaymentTag({ ...basis, counterparty: 'Unbekannt', purpose: 'SP Amazon Marketplace' })).toBe('kreditkarte')
    expect(datevPaymentTag({ ...basis, counterparty: 'Google Ireland', purpose: 'Workspace' })).toBeNull()
  })

  it('filtert die Arbeitsliste nach Zahlungsquelle', () => {
    const items: DatevAssignmentWorklistItem[] = [
      { ...worklistItems[2], bank_row_key: 'pp', bank_row_no: 11, counterparty: 'PayPal Europe' },
      { ...worklistItems[2], bank_row_key: 'kk', bank_row_no: 12, counterparty: 'ABRECHNUNG KARTE 9' },
      { ...worklistItems[2], bank_row_key: 'st', bank_row_no: 13, counterparty: 'Stripe Technology' },
      { ...worklistItems[2], bank_row_key: 'ohne', bank_row_no: 14, counterparty: 'Telekom' },
    ]

    expect(datevAssignmentWorklistItems(items, { ...baseFilters, paymentSource: 'paypal' }).map((item) => item.bank_row_key))
      .toEqual(['pp'])
    expect(datevAssignmentWorklistItems(items, { ...baseFilters, paymentSource: 'kreditkarte' }).map((item) => item.bank_row_key))
      .toEqual(['kk'])
    expect(datevAssignmentWorklistItems(items, { ...baseFilters, paymentSource: 'stripe' }).map((item) => item.bank_row_key))
      .toEqual(['st'])
    expect(datevAssignmentWorklistItems(items, baseFilters)).toHaveLength(4)
  })

  it('kombiniert den Zahlungsquellen-Filter mit der Volltextsuche', () => {
    const items: DatevAssignmentWorklistItem[] = [
      { ...worklistItems[2], bank_row_key: 'pp-a', bank_row_no: 21, counterparty: 'PayPal Europe', provider_name: 'Adobe' },
      { ...worklistItems[2], bank_row_key: 'pp-b', bank_row_no: 22, counterparty: 'PayPal Europe', provider_name: 'Notion' },
    ]

    expect(datevAssignmentWorklistItems(items, { ...baseFilters, paymentSource: 'paypal', query: 'notion' }).map((item) => item.bank_row_key))
      .toEqual(['pp-b'])
  })

  it('behandelt genau die Status der Views Erledigt und Kein-Beleg als abgearbeitet', () => {
    for (const status of DATEV_ASSIGNMENT_VIEWS.offen.statusIds ?? []) {
      expect(isDatevAssignmentStatusDone(status), `${status} darf nicht als abgearbeitet gelten`).toBe(false)
    }
    for (const status of [...(DATEV_ASSIGNMENT_VIEWS.erledigt.statusIds ?? []), ...(DATEV_ASSIGNMENT_VIEWS.keinbeleg.statusIds ?? [])]) {
      expect(isDatevAssignmentStatusDone(status), `${status} muss als abgearbeitet gelten`).toBe(true)
    }
  })
})
