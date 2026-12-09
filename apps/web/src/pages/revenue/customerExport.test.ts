import { describe, expect, it } from 'vitest'
import type { CustomerRow } from '@/lib/api/customers'
import { buildCustomersCsv, buildCustomersExcelHtml, CUSTOMER_EXPORT_HEADERS } from './customerExport'

function customer(overrides: Partial<CustomerRow> = {}): CustomerRow {
  return {
    product_types: { 'Beispielprodukt A': 'versioned', 'Beispielprodukt B': 'unversioned' },
    id: 'cust-1',
    name: 'Erika Musterfrau',
    display_name: null,
    email: 'ada@example.test',
    merged_into_customer_id: null,
    external_source: 'woocommerce_sync',
    external_id: 'wc_1',
    contact_person: null,
    phone: '+430000001001',
    ust_idnr: null,
    strasse: 'Main Street 1',
    plz: '1010',
    ort: 'Wien',
    land: 'AT',
    status: 'active',
    testimonial_status: 'unknown',
    notes: '',
    url: null,
    first_order_date: '2026-01-02',
    order_count: 1,
    revenue_netto: 100,
    revenue_brutto: 119,
    last_order_date: '2026-01-02',
    products: ['Beispielprodukt A'],
    sha_version: 'V5',
    sha_version_auto: 'V5',
    sha_version_override: null,
    order_history: [],
    testimonials: [],
    ...overrides,
  }
}

describe('customer export', () => {
  it('behaelt die bestehende Spaltenreihenfolge bei', () => {
    const header = buildCustomersCsv([]).split('\n')[0]
    expect(header).toBe(CUSTOMER_EXPORT_HEADERS.map(header => `"${header}"`).join(';'))
  })

  it('schuetzt CSV-Freitextfelder gegen gefaehrliche Anfangszeichen', () => {
    const csv = buildCustomersCsv([customer({
      name: '=HYPERLINK("evil")',
      email: '+cmd@example.test',
      phone: '-490000',
      strasse: '@SUM(1+1)',
      plz: '\t=1',
      ort: '\r=1',
      land: '\n=1',
      notes: ' \uFEFF=Notiz',
    })])

    expect(csv).toContain('"\'=HYPERLINK(""evil"")"')
    expect(csv).toContain('"\'+cmd@example.test"')
    expect(csv).toContain('"\'-490000"')
    expect(csv).toContain('"\'@SUM(1+1)"')
    expect(csv).toContain('"\'\t=1"')
    expect(csv).toContain('"\'\r=1"')
    expect(csv).toContain('"\'\n=1"')
    expect(csv).toContain('"\' \uFEFF=Notiz"')
  })

  it('behaelt typisierte Zahlenfelder ohne Formel-Apostroph bei', () => {
    const csv = buildCustomersCsv([customer({
      order_count: 2,
      revenue_brutto: -100.5,
    })])

    expect(csv).toContain('"2";"-100.5"')
    expect(csv).not.toContain('"\'-100.5"')
  })

  it('schuetzt Excel-HTML-Freitextfelder mit derselben zentralen Logik', () => {
    const html = buildCustomersExcelHtml([customer({
      name: '=HYPERLINK("evil")',
      email: ' \t@cmd',
      strasse: '<script>alert(1)</script>',
    })])

    expect(html).toContain('&#39;=HYPERLINK(&quot;evil&quot;)')
    expect(html).toContain('&#39; \t@cmd')
    expect(html).toContain('&lt;script&gt;alert(1)&lt;/script&gt;')
    expect(html).not.toContain('<script>alert(1)</script>')
  })
})
