import { describe, expect, it } from 'vitest'
import { buildPrintHtml } from './uvaPrint'

describe('buildPrintHtml', () => {
  it('renders title, meta rows and a table', () => {
    const html = buildPrintHtml({
      title: 'UStVA Einzelbelege - Q1 2026',
      subtitle: 'Belegstand',
      meta: [{ label: 'Status', value: 'final' }],
      tables: [
        {
          title: 'Deutsche Ausgangsumsaetze (1)',
          head: ['Datum', 'Kunde', 'Netto', 'USt'],
          rows: [['01.01.2026', 'Mustermann', '100,00 €', '19,00 €']],
        },
      ],
      note: 'Hinweis',
    })

    expect(html).toContain('<h1>UStVA Einzelbelege - Q1 2026</h1>')
    expect(html).toContain('Deutsche Ausgangsumsaetze (1)')
    expect(html).toContain('<td class="">Mustermann</td>')
    // letzte beiden Spalten sind Betraege -> rechtsbuendig
    expect(html).toContain('<td class="num">19,00 €</td>')
    expect(html).toContain('window.print()')
  })

  it('shows the empty hint when a table has no rows', () => {
    const html = buildPrintHtml({
      title: 'Leer',
      tables: [{ title: 'Vorsteuer', head: ['Datum'], rows: [], emptyHint: 'Keine Belege.' }],
    })
    expect(html).toContain('Keine Belege.')
    expect(html).not.toContain('<tbody>')
  })

  it('escapes HTML-relevant characters in cell values', () => {
    const html = buildPrintHtml({
      title: 'Test',
      tables: [{ head: ['Kunde', 'Wert'], rows: [['<script>x</script>', 'A & B']] }],
    })
    expect(html).toContain('&lt;script&gt;x&lt;/script&gt;')
    expect(html).toContain('A &amp; B')
    expect(html).not.toContain('<script>x</script>')
  })
})
