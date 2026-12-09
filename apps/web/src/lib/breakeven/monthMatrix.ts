/**
 * monthMatrix.ts - Aufbereitung der Monats-Matrix (Anbieter x Monate) aus der statischen
 * Referenzmatrix FIRM_MONTHLY. BYTE-TREU zu renderMonthTable() im Original-Tool
 * (public/tools/breakeven/index.html) - OHNE Kostensprung-Marker (die kommen in D5; hier nur
 * Peak-Hervorhebung v > Median*1.3).
 *
 * Reine Funktion -> testbar + differential-faehig. Join ueber `mkey`. Items ohne Monatsdaten
 * oder mit Jahressumme 0 fallen raus (byte-treu: `if(!m||!m[key])return; if(s<=0)return;`).
 */
import { FIRM_MONTHLY, FIRM_BUDGET, MON } from './breakevenData'
import { freqOf, type Freq, type FreqOverride } from './freq'

export type MonthYear = '24' | '25' | '26'
// A2/A3: 'type' (Sortierung nach Rhythmus freq.t - EINE Wahrheit mit dem 'rhythmus'-Sort der
// Jahres-Tabelle) und 'active' (expliziter aktiv/inaktiv-Sort) ergänzt; 'name'/'sum' bestehen.
export type MtSort = 'name' | 'type' | 'sum' | 'active'

/** Ein Eingabe-Posten (Teilmenge der DB-Zeile). */
export interface MatrixItem {
  id: string
  name: string
  category: string
  active: boolean
  once: boolean
  freq_override: FreqOverride
  mkey: string
  /** Echte Monatsreihen je Jahr (Migration 090): {"24":[...],"25":[...],"26":[...]}. Hat Vorrang
   *  vor der Legacy-Referenz FIRM_MONTHLY. Fehlt/leer -> Legacy- bzw. Flach-Fallback. */
  month_amounts?: Record<string, number[]>
  /** Jahres-Monatswert m{year} des aktiven Jahres (vom Aufrufer gesetzt). Flach-Fallback, wenn weder
   *  echte Monatsreihe noch FIRM_MONTHLY vorhanden sind: arr = Array(n).fill(mval). */
  mval?: number
}

/** Aufloesung der Monatsreihe EINES Postens fuer das aktive Jahr - die EINE Wahrheit fuer Matrix
 *  UND per-Zeile-Sparkline (keine Doppellogik). Reihenfolge:
 *   (a) ECHT: item.month_amounts?.[yearKey], falls vorhanden und Summe > 0.
 *   (b) LEGACY: FIRM_MONTHLY[item.mkey]?.['m'+yearKey] (bisheriges Verhalten).
 *   (c) FLACH: wenn (a)+(b) leer und mval > 0: Array(n).fill(mval).
 *  Die gewaehlte Reihe wird auf genau n Monate gebracht (gesliced bzw. mit 0 aufgefuellt). Leere
 *  Quelle -> [] (Aufrufer entscheidet, ob der Posten herausfaellt). */
export function resolveMonthly(item: MatrixItem, yearKey: '24' | '25' | '26', n: number): number[] {
  const fit = (a: number[]): number[] => {
    const out = a.slice(0, n)
    while (out.length < n) out.push(0)
    return out
  }
  // Quelle nach PRAESENZ des Arrays waehlen, nicht nach Summe>0: sonst wuerde ein vorhandener
  // Null-Verlauf (echt ODER Legacy, z.B. Monatswerte eines Postens = lauter 0 bei m26>0) faelschlich
  // auf die Flach-Schaetzung (mval) durchfallen und Fake-Balken zeigen. buildMonthMatrix wirft
  // Null-Summen-Zeilen ohnehin per s<=0 raus -> Legacy-Verhalten byte-treu (Codex P1).
  const real = item.month_amounts?.[yearKey]
  if (real && real.length) return fit(real)
  const legacy = FIRM_MONTHLY[item.mkey]?.[`m${yearKey}` as 'm25' | 'm26']
  if (legacy && legacy.length) return fit(legacy)
  // Flach-Schaetzung NUR, wenn weder echte noch Legacy-Monatsreihe existiert (neuer/importierter Posten).
  if ((item.mval ?? 0) > 0) return new Array(n).fill(item.mval as number)
  return []
}

export interface MatrixRow {
  item: MatrixItem
  name: string
  /** Monatsbetraege (Laenge = months.length). */
  arr: number[]
  sum: number
  active: boolean
  freq: Freq
  /** Median der >0-Werte (fuer Peak-Hervorhebung). */
  median: number
}

export interface MonthMatrix {
  /** Monatslabels (z.B. ['Jan'..'Dez'] oder ['Jan'..'Jun']). */
  months: string[]
  rows: MatrixRow[]
  /** Spaltensummen je Monat. */
  colSums: number[]
  /** Gesamtsumme. */
  grand: number
}

export interface MatrixOpts {
  year: MonthYear
  search?: string
  type?: '' | 'mon' | 'jahr' | 'once'
  sort?: MtSort
  dir?: 1 | -1
  /** Nur aktive Posten (gekuendigte ausblenden) - wirkt auch auf Spalten-/Gesamtsummen,
   *  damit die Matrix-Summen konsistent zur gefilterten Auswahl bleiben (nicht nur dimmen). */
  onlyActive?: boolean
}

function median(a: number[]): number {
  const v = a.filter((x) => x > 0).sort((p, q) => p - q)
  if (!v.length) return 0
  const m = Math.floor(v.length / 2)
  return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2
}

export function buildMonthMatrix(items: MatrixItem[], opts: MatrixOpts): MonthMatrix {
  const year = opts.year
  const key = `m${year}` as 'm24' | 'm25' | 'm26'
  const yearKey = year as '24' | '25' | '26'
  // Monatszahl dynamisch aus den tatsaechlichen Daten (byte-treu: Invariante Matrix-Spalten ==
  // Laenge von m25/m26), jetzt zusaetzlich aus den echten month_amounts-Reihen. Fallback 6 (2026)
  // bzw. 12, gedeckelt auf MON.length.
  let nmax = 0
  for (const it of items) {
    // Legacy FIRM_MONTHLY hat NUR m25/m26 (kein 2024) - fuer 2024 traegt die Laenge allein
    // month_amounts['24'] bzw. der Flach-Fallback (12 Monate).
    const mm = year !== '24' ? FIRM_MONTHLY[it.mkey] : undefined
    const legacyKey = key as 'm25' | 'm26'
    if (mm && mm[legacyKey]) nmax = Math.max(nmax, mm[legacyKey].length)
    const real = it.month_amounts?.[yearKey]
    if (real) nmax = Math.max(nmax, real.length)
  }
  if (!nmax) nmax = year === '26' ? 6 : 12
  if (nmax > MON.length) nmax = MON.length
  const months = MON.slice(0, nmax)
  const n = months.length

  const q = (opts.search || '').toLowerCase().trim()
  const rows: MatrixRow[] = []
  for (const it of items) {
    if (opts.onlyActive && !it.active) continue
    // Resolver-Reihenfolge real -> legacy -> flach (EINE Wahrheit mit der Sparkline). Ein Item
    // faellt NUR raus, wenn ALLE drei Quellen Summe <= 0 ergeben (resolveMonthly liefert dann []).
    const arr = resolveMonthly(it, yearKey, n)
    const s = arr.reduce((a, b) => a + (b || 0), 0)
    if (s <= 0) continue
    if (q && `${it.name} ${it.category}`.toLowerCase().indexOf(q) < 0) continue
    const freq = freqOf(it.mkey, it.once, it.freq_override, it.month_amounts)
    if (opts.type && freq.cat !== opts.type) continue
    rows.push({ item: it, name: it.name, arr, sum: s, active: it.active, freq, median: median(arr) })
  }

  const sk: MtSort = opts.sort || 'sum'
  const sd = opts.dir ?? -1
  // A1: inaktive (gekündigte) Posten rutschen IMMER ans Ende - byActive ist primärer
  // Sortierschlüssel (byte-treu zu FirmCostList/sortFirm S2b), nicht nur gedimmt. Ausnahme A3:
  // sortiert der Nutzer EXPLIZIT nach aktiv/inaktiv (sk='active'), ist active der primäre
  // Schlüssel mit umkehrbarer Richtung.
  const byActive = (a: MatrixRow, b: MatrixRow) => (a.active === b.active ? 0 : a.active ? -1 : 1)
  rows.sort((a, b) => {
    if (sk === 'active') {
      // A3: dir=-1 -> aktive zuerst (= A1-Default), dir=1 -> inaktive zuerst. Sekundär nach
      // Summe absteigend (erwartbare Reihung innerhalb der aktiven bzw. inaktiven Gruppe).
      const x = a.active ? 1 : 0
      const z = b.active ? 1 : 0
      if (x !== z) return x < z ? -1 * sd : 1 * sd
      return b.sum - a.sum
    }
    const ba = byActive(a, b)
    if (ba !== 0) return ba
    const x = sk === 'name' ? a.name.toLowerCase() : sk === 'type' ? a.freq.t || 'zzz' : a.sum
    const z = sk === 'name' ? b.name.toLowerCase() : sk === 'type' ? b.freq.t || 'zzz' : b.sum
    return x < z ? -1 * sd : x > z ? 1 * sd : 0
  })

  const colSums = new Array(n).fill(0)
  let grand = 0
  for (const r of rows) {
    for (let i = 0; i < n; i++) colSums[i] += r.arr[i] || 0
    grand += r.sum
  }
  return { months, rows, colSums, grand }
}

/** Letzte-Abbuchung-Anzeige: 'Mai 26' aus '2026-05-...' (byte-treu fmtLast). */
export function fmtLast(s: string): string {
  if (!s) return '-'
  const p = String(s).split('-')
  if (p.length < 2) return s
  const mi = parseInt(p[1], 10) - 1
  return `${MON[mi] || p[1]} ${p[0].slice(2)}`
}

/** Frische-Klasse einer Abbuchung (byte-treu lastCell): fresh >= 2026-04, mid >= 2025-12, sonst old. */
export function lastFreshness(s: string): 'fresh' | 'mid' | 'old' | '' {
  if (!s) return ''
  return s >= '2026-04' ? 'fresh' : s >= '2025-12' ? 'mid' : 'old'
}

function escHtml(s: string): string {
  return String(s).replace(/[&<>"]/g, (c) => (c === '&' ? '&amp;' : c === '<' ? '&lt;' : c === '>' ? '&gt;' : '&quot;'))
}

export interface MonthMatrixPrintMeta {
  year: MonthYear
  /** Aktive Filter als Untertitel (z.B. "Gefiltert: nur aktive · Typ: Monatlich"). */
  filterNote?: string
}

/** 1b: Druckbares HTML der Monats-Matrix (Anbieter x Monate) - eigenstaendig, fuer window.print aus
 *  der Monatsansicht heraus. Zeigt EXAKT die uebergebene (gefilterte) Matrix inkl. Summenzeile,
 *  damit der Ausdruck dem entspricht, was der Nutzer sieht. Rein + deterministisch (kein Datum
 *  im Output) -> testbar. Namen werden HTML-escaped (XSS-sicher fuer Custom-Posten). */
export function buildMonthMatrixPrintHtml(mx: MonthMatrix, meta: MonthMatrixPrintMeta): string {
  const f0 = (n: number) => Math.round(n).toLocaleString('de-DE')
  const title = `Firmen-Fixkosten - Monatsverlauf 20${meta.year}`
  const note = meta.filterNote ? `<p class="note">${escHtml(meta.filterNote)}</p>` : ''
  const head = mx.months.map((m) => `<th class="r">${escHtml(m)}</th>`).join('')
  // Budget-Marker (Lösung 2) auch im Druck/PDF, konsistent zur interaktiven Monatsansicht: die
  // variablen KI-Posten tragen ein "Budget"-Label; eine Legende erklärt die zwei Wahrheiten.
  const hasBudget = mx.rows.some((row) => FIRM_BUDGET[row.item.mkey])
  const body = mx.rows.length
    ? mx.rows.map((row) => {
        const cells = row.arr.map((v) => `<td class="r">${v > 0 ? f0(v) : '&middot;'}</td>`).join('')
        const bdg = FIRM_BUDGET[row.item.mkey] ? ' <span class="bdg">Budget</span>' : ''
        return `<tr${row.active ? '' : ' class="off"'}><td>${escHtml(row.name)}${bdg}</td>${cells}<td class="r b">${f0(row.sum)}</td></tr>`
      }).join('')
    : `<tr><td colspan="${mx.months.length + 2}" class="empty">Keine Posten.</td></tr>`
  const legend = hasBudget
    ? '<p class="note legend">Budget = stabiler Planwert für die Break-Even-Rechnung; der Ist (Monatswerte oben) schwankt.</p>'
    : ''
  const foot = mx.colSums.map((c) => `<td class="r b">${c > 0 ? f0(c) : '&middot;'}</td>`).join('')
  return `<!doctype html><html lang="de"><head><meta charset="utf-8"><title>${escHtml(title)}</title>
<style>
  @page { size: A4 landscape; margin: 14mm; }
  * { box-sizing: border-box; }
  body { font: 12px/1.4 -apple-system, "Segoe UI", Roboto, sans-serif; color: #1a1a1a; margin: 0; }
  h1 { font-size: 16px; margin: 0 0 2px; }
  .note { font-size: 11px; color: #666; margin: 0 0 10px; }
  table { border-collapse: collapse; width: 100%; }
  th, td { padding: 4px 7px; border-bottom: 1px solid #ddd; font-size: 11px; white-space: nowrap; }
  th { text-align: left; text-transform: uppercase; letter-spacing: .03em; color: #555; border-bottom: 1.5px solid #999; }
  td.r, th.r { text-align: right; }
  td.b { font-weight: 700; }
  tr.off td { color: #aaa; text-decoration: line-through; }
  tfoot td { border-top: 1.5px solid #999; font-weight: 700; }
  .empty { color: #888; font-style: italic; }
  .bdg { font-size: 9px; font-weight: 700; color: #555; border: 1px solid #bbb; border-radius: 8px; padding: 0 4px; margin-left: 5px; white-space: nowrap; }
  .legend { margin: 8px 0 0; }
</style></head><body>
<h1>${escHtml(title)}</h1>${note}
<table>
<thead><tr><th>Anbieter</th>${head}<th class="r">Summe 20${meta.year}</th></tr></thead>
<tbody>${body}</tbody>
<tfoot><tr><td>Summe /Mon</td>${foot}<td class="r b">${f0(mx.grand)}</td></tr></tfoot>
</table>${legend}
</body></html>`
}
