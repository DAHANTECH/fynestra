import { describe, it, expect } from 'vitest'
import { buildMonthMatrix, buildMonthMatrixPrintHtml, fmtLast, lastFreshness, type MatrixItem } from './monthMatrix'

function item(over: Partial<MatrixItem> & { mkey: string }): MatrixItem {
  return { id: over.id ?? over.mkey, name: over.name ?? over.mkey, category: over.category ?? 'X', active: over.active ?? true, once: over.once ?? false, freq_override: over.freq_override ?? '', mkey: over.mkey, month_amounts: over.month_amounts, mval: over.mval }
}

const ITEMS: MatrixItem[] = [
  item({ mkey: 'Beispiel CRM 05', name: 'Beispiel CRM 05', category: 'CRM' }),
  item({ mkey: 'Beispiel CRM 25', name: 'Beispiel CRM 25', category: 'CRM' }),
  item({ mkey: 'Beispiel Web 45', name: 'Beispiel Web 45', category: 'Web', active: false }),
  item({ mkey: '', name: 'Custom Tool', category: 'Neu' }), // keine Monatsdaten -> raus
]

describe('buildMonthMatrix', () => {
  it('Jahr 25: 12 Monate, alle mit sum>0, sortiert nach Summe absteigend', () => {
    const mx = buildMonthMatrix(ITEMS, { year: '25' })
    expect(mx.months).toHaveLength(12)
    expect(mx.rows.map((r) => r.name)).toEqual(['Beispiel CRM 05', 'Beispiel CRM 25', 'Beispiel Web 45'])
    expect(mx.rows[0].sum).toBe(1320) // Beispiel CRM 05 2025
    expect(mx.rows[1].sum).toBe(270) // Beispiel CRM 25 9*25
    expect(mx.rows[2].sum).toBe(45) // Beispiel Web 45
    expect(mx.grand).toBe(1320 + 270 + 45)
  })

  it('Jahr 24: 12 Monate; Posten mit echter 24er-Reihe erscheint, Posten ohne 2024-Daten faellt raus', () => {
    // FIRM_MONTHLY hat KEIN m24 -> 2024 traegt allein month_amounts['24'] bzw. der Flach-Fallback (mval).
    const items = [
      item({ mkey: '', name: 'Beispielprodukt', category: 'Prod', month_amounts: { '24': [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 100, 200] } }),
      item({ mkey: 'Beispiel CRM 05', name: 'Beispiel CRM 05' }), // nur 25/26-Legacy, kein 24 + kein mval -> raus
    ]
    const mx = buildMonthMatrix(items, { year: '24' })
    expect(mx.months).toHaveLength(12)
    expect(mx.rows.map((r) => r.name)).toEqual(['Beispielprodukt'])
    expect(mx.rows[0].sum).toBe(300)
  })

  it('Jahr 26: 6 Monate, Beispiel Web 45 faellt raus (sum 0)', () => {
    const mx = buildMonthMatrix(ITEMS, { year: '26' })
    expect(mx.months).toHaveLength(6)
    expect(mx.rows.map((r) => r.name)).toEqual(['Beispiel CRM 05', 'Beispiel CRM 25'])
    expect(mx.rows.find((r) => r.name === 'Beispiel Web 45')).toBeUndefined()
  })

  it('Custom-Posten (mkey "") ohne Monatsdaten ist nie enthalten', () => {
    const mx = buildMonthMatrix(ITEMS, { year: '25' })
    expect(mx.rows.find((r) => r.name === 'Custom Tool')).toBeUndefined()
  })

  it('Suche filtert name+kat', () => {
    const mx = buildMonthMatrix(ITEMS, { year: '25', search: 'beispiel crm 25' })
    expect(mx.rows.map((r) => r.name)).toEqual(['Beispiel CRM 25'])
  })

  it('Typ-Filter via freqOf.cat (monatlich)', () => {
    const mx = buildMonthMatrix(ITEMS, { year: '25', type: 'mon' })
    // Beispiel CRM 05 + Beispiel CRM 25 sind monatlich, Beispiel Web 45 einmalig
    expect(mx.rows.map((r) => r.name).sort()).toEqual(['Beispiel CRM 05', 'Beispiel CRM 25'])
  })

  it('Sortierung nach Name aufsteigend - inaktive (Beispiel Web 45) trotzdem ans Ende (A1)', () => {
    const mx = buildMonthMatrix(ITEMS, { year: '25', sort: 'name', dir: 1 })
    // A1: byActive ist primärer Schlüssel - Beispiel Web 45 ist inaktiv und rutscht hinter die aktiven,
    // obwohl es alphabetisch führen würde. Beispiel CRM 05 < Beispiel CRM 25 (beide aktiv).
    expect(mx.rows.map((r) => r.name)).toEqual(['Beispiel CRM 05', 'Beispiel CRM 25', 'Beispiel Web 45'])
  })

  it('colSums je Monat korrekt (Jan 25: Beispiel CRM 05 0 + Beispiel CRM 25 0 + Beispiel Web 45 45 = 45)', () => {
    const mx = buildMonthMatrix(ITEMS, { year: '25' })
    expect(mx.colSums[0]).toBe(45) // Jan: nur Beispiel Web 45 45
    expect(mx.colSums[1]).toBe(120) // Feb: Beispiel CRM 05 120
  })

  it('onlyActive: inaktive (Beispiel Web 45) raus - inkl. Spalten-/Gesamtsummen', () => {
    const all = buildMonthMatrix(ITEMS, { year: '25' })
    const act = buildMonthMatrix(ITEMS, { year: '25', onlyActive: true })
    expect(all.rows.map((r) => r.name)).toContain('Beispiel Web 45')
    expect(act.rows.map((r) => r.name)).toEqual(['Beispiel CRM 05', 'Beispiel CRM 25'])
    expect(act.grand).toBe(all.grand - 45) // Beispiel Web 45 (45) faellt aus der Gesamtsumme
    expect(act.colSums[0]).toBe(0) // Jan war nur Beispiel Web 45 45 -> jetzt 0
  })

  it('A1: inaktive Posten rutschen ans Ende - auch bei hoher Summe (byActive primär)', () => {
    // Beispiel CRM 05 (Summe 1320) inaktiv, Beispiel CRM 25 (270) aktiv -> trotz Default-Sort (Summe absteigend)
    // steht der aktive Posten oben; der inaktive sinkt ans Ende statt nur gedimmt zu werden.
    const items = [
      item({ id: 'h', mkey: 'Beispiel CRM 05', name: 'Beispiel CRM 05', active: false }),
      item({ id: 't', mkey: 'Beispiel CRM 25', name: 'Beispiel CRM 25', active: true }),
    ]
    const mx = buildMonthMatrix(items, { year: '25' })
    expect(mx.rows.map((r) => r.name)).toEqual(['Beispiel CRM 25', 'Beispiel CRM 05'])
  })

  it('A2: Sortierung nach Typ (freq.t) aufsteigend - einmalig < jährlich < monatlich', () => {
    // freq_override erzwingt den Rhythmus deterministisch (unabhängig von den Monatsdaten); alle
    // drei nutzen Beispiel CRM 05s Monatsmatrix (Summe > 0), bleiben also in der Matrix und sind aktiv.
    const items = [
      item({ id: 'a', mkey: 'Beispiel CRM 05', name: 'A-mon', freq_override: 'mon' }),
      item({ id: 'b', mkey: 'Beispiel CRM 05', name: 'B-jahr', freq_override: 'jahr' }),
      item({ id: 'c', mkey: 'Beispiel CRM 05', name: 'C-once', freq_override: 'once' }),
    ]
    const mx = buildMonthMatrix(items, { year: '25', sort: 'type', dir: 1 })
    expect(mx.rows.map((r) => r.name)).toEqual(['C-once', 'B-jahr', 'A-mon'])
  })

  it('A3: explizit nach aktiv/inaktiv sortierbar - dir kehrt die Reihung um', () => {
    const items = [
      item({ id: 'h', mkey: 'Beispiel CRM 05', name: 'Aktiv', active: true }),
      item({ id: 't', mkey: 'Beispiel CRM 25', name: 'Inaktiv', active: false }),
    ]
    const def = buildMonthMatrix(items, { year: '25', sort: 'active', dir: -1 })
    expect(def.rows.map((r) => r.name)).toEqual(['Aktiv', 'Inaktiv']) // aktive zuerst (= A1-Default)
    const rev = buildMonthMatrix(items, { year: '25', sort: 'active', dir: 1 })
    expect(rev.rows.map((r) => r.name)).toEqual(['Inaktiv', 'Aktiv']) // inaktive nach oben geholt
  })

  it('fmtLast / lastFreshness byte-treu', () => {
    expect(fmtLast('2026-05-13')).toBe('Mai 26')
    expect(fmtLast('')).toBe('-')
    expect(lastFreshness('2026-05-13')).toBe('fresh')
    expect(lastFreshness('2026-01-15')).toBe('mid')
    expect(lastFreshness('2025-06-45')).toBe('old')
  })

  it('buildMonthMatrixPrintHtml: Titel, Namen, Summenzeile, Filter-Note', () => {
    const mx = buildMonthMatrix(ITEMS, { year: '25' })
    const html = buildMonthMatrixPrintHtml(mx, { year: '25', filterNote: 'Alle Posten' })
    expect(html).toContain('Monatsverlauf 2025')
    expect(html).toContain('Beispiel CRM 05')
    expect(html).toContain('Alle Posten')
    expect(html).toContain('Summe /Mon')
    expect(html).toContain((1320 + 270 + 45).toLocaleString('de-DE')) // grand total
  })

  it('buildMonthMatrixPrintHtml: HTML-escaped Custom-Namen (XSS-sicher)', () => {
    const mx = buildMonthMatrix([item({ mkey: 'Beispiel CRM 05', name: '<b>x</b>' })], { year: '25' })
    const html = buildMonthMatrixPrintHtml(mx, { year: '25' })
    expect(html).not.toContain('<b>x</b>')
    expect(html).toContain('&lt;b&gt;x&lt;/b&gt;')
  })

  it('buildMonthMatrixPrintHtml: Budget-Marker + Legende fuer variable KI-Posten (Lösung 2)', () => {
    const mx = buildMonthMatrix([item({ mkey: 'Beispiel KI 03', name: 'Beispiel KI 03' })], { year: '26' })
    const html = buildMonthMatrixPrintHtml(mx, { year: '26' })
    expect(html).toContain('<span class="bdg">Budget</span>') // Budget-Posten im Druck markiert
    expect(html).toContain('stabiler Planwert')                // Legende vorhanden
    // Gegenprobe: Nicht-Budget-Posten ohne Marker, keine Legende
    const html2 = buildMonthMatrixPrintHtml(buildMonthMatrix([item({ mkey: 'Beispiel CRM 05', name: 'Beispiel CRM 05' })], { year: '26' }), { year: '26' })
    expect(html2).not.toContain('class="bdg"')
    expect(html2).not.toContain('stabiler Planwert')
  })
})
