// Export-Bausteine fuers native Break-Even-Modul: CSV + umfassendes Druck-HTML (Gesamtdokument)
// aus dem aktuellen Stand. KEINE Steuer-/Break-Even-Mathematik hier - die kommt fertig aus
// breakevenView/lib/breakeven (eine Wahrheit; Gruppierungen ueber firmCtrlGroups/firmCategoryGroups/
// privLebensbereichGroups, dieselben wie der Kosten-Audit-Ueberblick). CSV-IO/Escaping ueber lib/csv.
import { csvField, csvNum } from '@/lib/csv'
import type { FirmCost, PrivCost, BreakevenSetting } from '@/lib/api/breakeven'
import { bruttoVonNetto, kvMon, type YearKey } from '@/lib/breakeven/engine'
import { FIRM_LAST } from '@/lib/breakeven/breakevenData'
import { costJumps } from '@/lib/breakeven/costJumps'
import {
  type BreakevenComputed, type CostScope, type CostGroup,
  firmCtrlGroups, firmCategoryGroups, privLebensbereichGroups,
  thresholdBreakdown, thresholdStatus, recommendAction, taxTrap, computeFlow,
  computeLevers, LEVER_RANKS,
} from './breakevenView'

const SEP = ';'
const row = (cells: string[]) => cells.join(SEP)
const fmtEur0 = (n: number) => (Number.isFinite(n) ? Math.round(n).toLocaleString('de-DE') + ' €' : '-')
const f2 = (n: number) => (Number.isFinite(n) ? n.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : '0')

/** Druck-/Export-Optionen (E2): Umfang (nur aktive vs. alle inkl. gekuendigte), Periode (Monat vs.
 *  Jahr) und Umsatz-Anzeige (netto vs. brutto). Default-mode aus dem Setting (ust_mode). */
export interface ExportOptions {
  scope: CostScope        // 'active' | 'all'
  period: 'monat' | 'jahr' | 'beides'   // 'beides' = Schwellen zeigen Mon UND Jahr (Fachregel)
  mode: 'netto' | 'brutto'
}

export const DEFAULT_EXPORT_OPTIONS: ExportOptions = { scope: 'active', period: 'beides', mode: 'netto' }

export interface ExportInput {
  firm: FirmCost[]
  priv: PrivCost[]
  setting: BreakevenSetting
  computed: BreakevenComputed
  year: YearKey
  /** Kostensprung-Schwelle (%, 20..100) - dieselbe wie im UI-Slider (F1). Treibt costJumps im Export. */
  jumpPct: number
}

const perLabel = (o: ExportOptions) => (o.period === 'jahr' ? '/ Jahr' : o.period === 'monat' ? '/ Mon' : '/ Mon + Jahr')
const umsLabel = (o: ExportOptions) => `${o.mode === 'brutto' ? 'Brutto' : 'Netto'}-Umsatz ${perLabel(o)}`
// Schwellen sind Netto-JAHRES-Umsaetze; Brutto/Netto anwenden. Mon- und Jahres-Sicht getrennt,
// damit 'beides' beide zeigen kann.
const thrMon = (netJahr: number, o: ExportOptions, ustSatz: number) => (o.mode === 'brutto' ? bruttoVonNetto(netJahr / 12, ustSatz) : netJahr / 12)
const thrJahr = (netJahr: number, o: ExportOptions, ustSatz: number) => (o.mode === 'brutto' ? bruttoVonNetto(netJahr, ustSatz) : netJahr)
// Einzelwert je gewaehlter Periode (monat/jahr); 'beides' nutzt thrMon + thrJahr direkt.
const dispThr = (netJahr: number, o: ExportOptions, ustSatz: number) => (o.period === 'monat' ? thrMon(netJahr, o, ustSatz) : thrJahr(netJahr, o, ustSatz))

// Eine Gruppen-Sektion als CSV-Zeilen (Gruppe; Betrag/Mon; Betrag/Jahr + Gesamtsumme). EINE Wahrheit
// fuers Voll-CSV (buildBreakevenCsv) UND den Sektions-Einzelexport (E3) - Mon + Jahr (×12), F3-Format.
function csvGroupSection(title: string, groups: CostGroup[]): string[] {
  const out = [csvField(title), row(['Gruppe', 'Betrag / Mon', 'Betrag / Jahr'].map(csvField))]
  for (const g of groups) out.push(row([csvField(g.label), csvNum(g.sum), csvNum(g.sum * 12)]))
  const gtotal = groups.reduce((s, g) => s + g.sum, 0)
  out.push(row([csvField('Gesamt'), csvNum(gtotal), csvNum(gtotal * 12)]), '')
  return out
}

// CSV-Kopf einer Einzel-Sektion (E3): Titel + Planjahr + Umfang, damit eine standalone Datei
// kontextfrei lesbar bleibt.
function csvSectionHeader(heading: string, year: YearKey, opts: ExportOptions): string[] {
  return [
    row([csvField(heading), csvField('Planjahr 20' + year)]),
    row([csvField('Umfang'), csvField(opts.scope === 'all' ? 'alle (inkl. gekuendigte)' : 'nur aktive')]),
    '',
  ]
}

/** Lesbarer Kosten-Status als Text (byte-treu exportStatus) - fuer Copy & Paste (z.B. in Claude).
 *  Immer Monats-Netto-Sicht (Text-Kurzform, unabhaengig von den Druck-Optionen). */
export function buildStatusText({ firm, priv, setting, computed, year }: ExportInput): string {
  const yk = ('m' + year) as 'm24' | 'm25' | 'm26'
  const active = firm.filter((f) => f.active).slice().sort((a, b) => (b[yk] || 0) - (a[yk] || 0))
  const inactive = firm.filter((f) => !f.active)
  const kv = kvMon(setting.kinder)
  const lines: string[] = []
  lines.push('KOSTEN-STATUS (im Tool aktualisiert)')
  lines.push(`Aktives Jahr: 20${year}`)
  lines.push(`Firma: ${fmtEur0(computed.firmMon)}/Mon | Privat inkl KV/PV: ${fmtEur0(computed.privMon)}/Mon`)
  lines.push('')
  lines.push(`== FIRMA AKTIV (20${year}, €/Mon, Kategorie) ==`)
  for (const i of active) lines.push(`- ${i.name} [${i.category}]: ${f2(i[yk] || 0)}${FIRM_LAST[i.mkey] ? ` (zuletzt ${FIRM_LAST[i.mkey]})` : ''}`)
  lines.push('')
  lines.push('== FIRMA GEKUENDIGT ==')
  if (inactive.length) for (const i of inactive) lines.push(`- ${i.name}`)
  else lines.push('(keine)')
  lines.push('')
  lines.push('== PRIVAT (€/Mon) ==')
  lines.push(`- KV/PV: ${f2(kv)} [fix]`)
  for (const i of priv.filter((p) => p.active)) lines.push(`- ${i.name}: ${f2(i.amt)}`)
  return lines.join('\n')
}

/** Vollstaendiger CSV-Export (DE-Excel, ';'-getrennt), respektiert die Druck-Optionen. Abschnitte:
 *  Einstellungen · Schwellen · Empfehlung · Kosten je Kategorie · Firmenkosten · Privatkosten. */
export function buildBreakevenCsv(input: ExportInput, opts: ExportOptions = DEFAULT_EXPORT_OPTIONS): string {
  const { firm, priv, setting, computed, year } = input
  const t = computed.thresholds
  const ust = setting.ust_satz
  const lines: string[] = []
  const visFirm = opts.scope === 'all' ? firm : firm.filter((f) => f.active)
  const visPriv = opts.scope === 'all' ? priv : priv.filter((p) => p.active)
  const yk = ('m' + year) as 'm24' | 'm25' | 'm26'
  const kv = kvMon(setting.kinder)
  const flow = computeFlow(computed, setting, 'normal')

  lines.push(row([csvField('Break-Even Export'), csvField('Planjahr 20' + year)]))
  lines.push(row([csvField('Umfang'), csvField(opts.scope === 'all' ? 'alle (inkl. gekuendigte)' : 'nur aktive')]))
  lines.push(row([csvField('Umsatz-Schwellen'), csvField(opts.mode), csvField('Kosten'), csvField('netto (Mon + Jahr)')]))
  lines.push('')

  // S5: Fixkosten ZUERST (Owner: "Fixkosten Firma + Privat als erstes oben"), IMMER Mon + Jahr (netto).
  lines.push(csvField('Firmen-Fixkosten (netto, Mon + Jahr)'))
  lines.push(row(['Name', 'Kategorie', 'Betrag / Mon', 'Betrag / Jahr', 'Aktiv'].map(csvField)))
  for (const f of visFirm) lines.push(row([csvField(f.name), csvField(f.category), csvNum(f[yk] || 0), csvNum((f[yk] || 0) * 12), csvField(f.active ? 'ja' : 'nein')]))
  const firmSum = visFirm.reduce((s, f) => s + (f[yk] || 0), 0)
  lines.push(row([csvField('Gesamt'), csvField(''), csvNum(firmSum), csvNum(firmSum * 12), csvField('')]), '')

  lines.push(csvField('Private Ausgaben (netto, Mon + Jahr, inkl. KV/PV)'))
  lines.push(row(['Name', 'Betrag / Mon', 'Betrag / Jahr', 'Aktiv'].map(csvField)))
  lines.push(row([csvField('KV/PV'), csvNum(kv), csvNum(kv * 12), csvField('ja (fix)')]))
  for (const p of visPriv) lines.push(row([csvField(p.name), csvNum(p.amt), csvNum(p.amt * 12), csvField(p.active ? 'ja' : 'nein')]))
  const privSum = visPriv.reduce((s, p) => s + p.amt, 0) + kv
  lines.push(row([csvField('Gesamt'), csvNum(privSum), csvNum(privSum * 12), csvField('')]), '')

  // S5: Sparquote nach den privaten Fixkosten (Fachregel) - pro Monat UND Jahr.
  lines.push(csvField('Sparquote (nach privaten Fixkosten)'))
  if (flow.frei >= 0) {
    lines.push(row([csvField('Zum Zuruecklegen / Mon'), csvNum(flow.frei)]))
    lines.push(row([csvField('Zum Zuruecklegen / Jahr'), csvNum(flow.frei * 12)]))
    lines.push(row([csvField('Sparquote (% der Entnahme)'), csvNum(flow.sparPct)]))
  } else {
    lines.push(row([csvField('Unterdeckung / Mon'), csvNum(-flow.frei)]))
    lines.push(row([csvField('Unterdeckung / Jahr'), csvNum(-flow.frei * 12)]))
  }
  lines.push('')

  lines.push(csvField('Rechner-Einstellungen'))
  lines.push(row([csvField('Marge (%)'), csvNum(setting.marge_pct)]))
  lines.push(row([csvField('Wunsch-Netto/Monat'), csvNum(setting.wunsch_mon)]))
  lines.push(row([csvField('USt-Satz (%)'), csvNum(setting.ust_satz)]))
  lines.push(row([csvField('Verheiratet'), csvField(setting.verheiratet ? 'ja' : 'nein')]))
  lines.push(row([csvField('Kinder'), csvNum(setting.kinder)]))
  lines.push(row([csvField('Kirchensteuer (%)'), csvNum(setting.kist_satz)]))
  lines.push(row([csvField('Soli'), csvField(setting.soli_on ? 'an' : 'aus')]))
  lines.push(row([csvField('Hebesatz (%)'), csvNum(computed.params.hebesatz)]))
  lines.push(row([csvField('GewSt aktiv'), csvField(computed.params.gewStOn ? 'ja' : 'nein')]))
  lines.push(row([csvField('Firmenkosten/Monat'), csvNum(computed.firmMon)]))
  lines.push(row([csvField('Privater Bedarf/Monat (inkl. KV/PV)'), csvNum(computed.privMon)]))
  lines.push('')

  // S5: Schwellen - bei 'beides' Mon UND Jahr nebeneinander, sonst die gewaehlte Periode (im mode).
  lines.push(csvField(`Wie viel Umsatz brauchst du wirklich (${umsLabel(opts)})`))
  if (opts.period === 'beides') {
    lines.push(row(['Schwelle', `${opts.mode} / Mon`, `${opts.mode} / Jahr`].map(csvField)))
    lines.push(row([csvField('Damit die Firma sich traegt'), csvNum(thrMon(t.u1, opts, ust)), csvNum(thrJahr(t.u1, opts, ust))]))
    lines.push(row([csvField('Damit du davon leben kannst'), csvNum(thrMon(t.u2, opts, ust)), csvNum(thrJahr(t.u2, opts, ust))]))
    lines.push(row([csvField('Damit du dir das Wunschgehalt auszahlst'), csvNum(thrMon(t.u3, opts, ust)), csvNum(thrJahr(t.u3, opts, ust))]))
  } else {
    lines.push(row([csvField('Damit die Firma sich traegt'), csvNum(dispThr(t.u1, opts, ust))]))
    lines.push(row([csvField('Damit du davon leben kannst'), csvNum(dispThr(t.u2, opts, ust))]))
    lines.push(row([csvField('Damit du dir das Wunschgehalt auszahlst'), csvNum(dispThr(t.u3, opts, ust))]))
  }
  lines.push('')

  const reco = recommendAction({ mode: 'net', U: flow.U, m: setting.marge_pct / 100, fM: computed.firmMon, frei: flow.frei, sparPct: flow.sparPct, margePct: setting.marge_pct })
  lines.push(csvField('Empfehlung'))
  lines.push(row([csvField(reco.title), csvField(reco.body)]))
  lines.push('')

  // F1 - Hebel-Analyse (byte-treu EmpfehlungUndAnalyse). Inhaerent monatlich (base = noetiger
  // Monatsumsatz, save = Monatsersparnis), explizit /Mon netto beschriftet (auch im Brutto-Export).
  const { base: leverBase, rows: leverRows } = computeLevers(computed.firmMon, setting.marge_pct, setting.wunsch_mon, computed.params)
  lines.push(csvField('Was bewegt das Ziel am staerksten? (Hebel-Analyse, netto)'))
  lines.push(row([csvField('Aktuell noetig / Mon netto (nichts aendern)'), csvNum(leverBase)]))
  lines.push(row(['Hebel', 'Hinweis', 'Ersparnis / Mon netto', 'Rang'].map(csvField)))
  for (let i = 0; i < leverRows.length; i++) {
    lines.push(row([csvField(leverRows[i].label), csvField(leverRows[i].hint), csvNum(leverRows[i].save), csvField(LEVER_RANKS[i] ?? '')]))
  }
  lines.push('')

  // F1 - Kostensprung (costJumps, gleiche Schwelle wie der UI-Slider). Monatswerte aktiver Posten.
  const jumps = costJumps(firm, input.jumpPct)
  if (jumps.length) {
    lines.push(csvField(`Kostenspruenge (ab +${input.jumpPct} % ueber ueblichem Monatswert)`))
    lines.push(row(['Posten', 'Monat', 'Aktuell / Mon', 'Ueblich (Median)', 'Aufschlag %'].map(csvField)))
    for (const j of jumps) lines.push(row([csvField(j.name), csvField(j.mon), csvNum(j.cur), csvNum(j.med), csvNum(j.pct)]))
    lines.push('')
  }

  // F3 - Kosten-Audit-Gruppen mit BEIDEN Perioden (Mon + Jahr).
  lines.push(...csvGroupSection('Firmenkosten je Kategorie (Mon + Jahr)', firmCategoryGroups(firm, year, opts.scope)))
  lines.push(...csvGroupSection('Firmenkosten nach Kontrollierbarkeit / Kosten-Audit (Mon + Jahr)', firmCtrlGroups(firm, year, opts.scope)))
  lines.push(...csvGroupSection('Private Ausgaben nach Lebensbereich (Mon + Jahr)', privLebensbereichGroups(priv, setting.kinder, opts.scope)))

  return lines.join('\r\n')
}

/** E3 - Sektions-Einzelexport: NUR der Kosten-Audit (Firma nach Kategorie + nach Kontrollierbarkeit,
 *  Privat nach Lebensbereich) als standalone CSV, je Gruppe Mon + Jahr. Gleiche Gruppierungen wie der
 *  Kosten-Audit-Block des Gesamtdokuments (eine Wahrheit) - sekundaer, fuers separate Weiterverarbeiten. */
export function buildKostenAuditCsv(input: ExportInput, opts: ExportOptions = DEFAULT_EXPORT_OPTIONS): string {
  const { firm, priv, setting, year } = input
  const lines: string[] = csvSectionHeader('Kosten-Audit', year, opts)
  lines.push(...csvGroupSection('Firmenkosten je Kategorie (Mon + Jahr)', firmCategoryGroups(firm, year, opts.scope)))
  lines.push(...csvGroupSection('Firmenkosten nach Kontrollierbarkeit (Mon + Jahr)', firmCtrlGroups(firm, year, opts.scope)))
  lines.push(...csvGroupSection('Private Ausgaben nach Lebensbereich (Mon + Jahr)', privLebensbereichGroups(priv, setting.kinder, opts.scope)))
  return lines.join('\r\n')
}

/** E3 - Sektions-Einzelexport: NUR die privaten Fixkosten als standalone CSV (Name; Betrag/Mon;
 *  Betrag/Jahr; Aktiv), inkl. der fixen KV/PV-Zeile + Gesamtsumme, scope-konsistent. */
export function buildPrivCsv(input: ExportInput, opts: ExportOptions = DEFAULT_EXPORT_OPTIONS): string {
  const { priv, setting, year } = input
  const visPriv = opts.scope === 'all' ? priv : priv.filter((p) => p.active)
  const lines: string[] = csvSectionHeader('Private Fixkosten', year, opts)
  lines.push(row(['Name', 'Betrag / Mon', 'Betrag / Jahr', 'Aktiv'].map(csvField)))
  const kv = kvMon(setting.kinder)
  lines.push(row([csvField('KV/PV'), csvNum(kv), csvNum(kv * 12), csvField('ja (fix)')]))
  for (const p of visPriv) lines.push(row([csvField(p.name), csvNum(p.amt), csvNum(p.amt * 12), csvField(p.active ? 'ja' : 'nein')]))
  const total = visPriv.reduce((s, p) => s + p.amt, 0) + kv
  // 4. (Aktiv-)Zelle leer mitfuehren, damit die Gesamt-Zeile gleich breit wie Header/Posten bleibt
  // (kein ragged CSV -> saubere Spalten-Ausrichtung beim Import, Codex-P2).
  lines.push(row([csvField('Gesamt'), csvNum(total), csvNum(total * 12), csvField('')]))
  return lines.join('\r\n')
}

/** E3 - Sektions-Einzelexport: NUR die Firmen-Fixkosten als standalone CSV (Name; Kategorie;
 *  Betrag/Mon; Betrag/Jahr; Aktiv) im aktiven Jahr, inkl. Gesamtsumme, scope-konsistent. */
export function buildFirmCsv(input: ExportInput, opts: ExportOptions = DEFAULT_EXPORT_OPTIONS): string {
  const { firm, year } = input
  const yk = ('m' + year) as 'm24' | 'm25' | 'm26'
  const visFirm = opts.scope === 'all' ? firm : firm.filter((f) => f.active)
  const lines: string[] = csvSectionHeader('Firmen-Fixkosten', year, opts)
  lines.push(row(['Name', 'Kategorie', 'Betrag / Mon', 'Betrag / Jahr', 'Aktiv'].map(csvField)))
  for (const f of visFirm) lines.push(row([csvField(f.name), csvField(f.category), csvNum(f[yk] || 0), csvNum((f[yk] || 0) * 12), csvField(f.active ? 'ja' : 'nein')]))
  const total = visFirm.reduce((s, f) => s + (f[yk] || 0), 0)
  lines.push(row([csvField('Gesamt'), csvField(''), csvNum(total), csvNum(total * 12), csvField('')]))
  return lines.join('\r\n')
}

const scopeLabel = (opts: ExportOptions) => (opts.scope === 'all' ? 'alle (inkl. gekündigte)' : 'nur aktive')

/** E3 - Sektions-Einzel-PDF: NUR der Kosten-Audit (Firma nach Kategorie + Kontrollierbarkeit, Privat
 *  nach Lebensbereich, je Mon+Jahr) als eigenstaendiges Druck-Dokument. Reuse groupBlock + printDoc
 *  (eine Wahrheit mit dem Gesamtdokument). */
export function buildKostenAuditHtml(input: ExportInput, opts: ExportOptions = DEFAULT_EXPORT_OPTIONS): string {
  const { firm, priv, setting, year } = input
  const body = `<div class="row2">`
    + groupBlock('Firma je Kategorie', firmCategoryGroups(firm, year, opts.scope))
    + groupBlock('Firma nach Kontrollierbarkeit', firmCtrlGroups(firm, year, opts.scope))
    + groupBlock('Privat nach Lebensbereich', privLebensbereichGroups(priv, setting.kinder, opts.scope))
    + `</div>`
  return printDoc('Kosten-Audit', `Planjahr 20${year} · Mon + Jahr · Umfang: ${scopeLabel(opts)}`, body)
}

/** E3 - Sektions-Einzel-PDF: NUR die privaten Fixkosten (Name / Mon / Jahr / Aktiv inkl. fixer KV/PV-
 *  Zeile + Gesamtsumme) als eigenstaendiges Druck-Dokument. Inaktive durchgestrichen (scope=all). */
export function buildPrivHtml(input: ExportInput, opts: ExportOptions = DEFAULT_EXPORT_OPTIONS): string {
  const { priv, setting, year } = input
  const visPriv = opts.scope === 'all' ? priv : priv.filter((p) => p.active)
  const kv = kvMon(setting.kinder)
  const rows = [`<tr><td>KV/PV</td><td class="r">${fmtEur0(kv)}</td><td class="r">${fmtEur0(kv * 12)}</td><td class="c">✓ fix</td></tr>`]
    .concat(visPriv.map((p) => `<tr${p.active ? '' : ' class="off"'}><td>${esc(p.name)}</td><td class="r">${fmtEur0(p.amt)}</td><td class="r">${fmtEur0(p.amt * 12)}</td><td class="c">${p.active ? '✓' : '–'}</td></tr>`))
    .join('')
  const total = visPriv.reduce((s, p) => s + p.amt, 0) + kv
  const body = `<table><thead><tr><th>Name</th><th class="r">Betrag / Mon</th><th class="r">Betrag / Jahr</th><th class="c">Aktiv</th></tr></thead>`
    + `<tbody>${rows}</tbody>`
    + `<tfoot><tr><th>Gesamt</th><th class="r">${fmtEur0(total)}</th><th class="r">${fmtEur0(total * 12)}</th><th></th></tr></tfoot></table>`
  return printDoc('Private Fixkosten', `Planjahr 20${year} · Mon + Jahr (inkl. KV/PV) · Umfang: ${scopeLabel(opts)}`, body)
}

/** E3 - Sektions-Einzel-PDF: NUR die Firmen-Fixkosten (Name / Kategorie / Mon / Jahr / Aktiv) im aktiven
 *  Jahr als eigenstaendiges Druck-Dokument. Inaktive durchgestrichen (scope=all). */
export function buildFirmHtml(input: ExportInput, opts: ExportOptions = DEFAULT_EXPORT_OPTIONS): string {
  const { firm, year } = input
  const yk = ('m' + year) as 'm24' | 'm25' | 'm26'
  const visFirm = opts.scope === 'all' ? firm : firm.filter((f) => f.active)
  const rows = visFirm.map((f) => `<tr${f.active ? '' : ' class="off"'}><td>${esc(f.name)}</td><td>${esc(f.category)}</td><td class="r">${fmtEur0(f[yk] || 0)}</td><td class="r">${fmtEur0((f[yk] || 0) * 12)}</td><td class="c">${f.active ? '✓' : '–'}</td></tr>`).join('')
  const total = visFirm.reduce((s, f) => s + (f[yk] || 0), 0)
  const body = `<table><thead><tr><th>Name</th><th>Kategorie</th><th class="r">Betrag / Mon</th><th class="r">Betrag / Jahr</th><th class="c">Aktiv</th></tr></thead>`
    + `<tbody>${rows}</tbody>`
    + `<tfoot><tr><th>Gesamt</th><th></th><th class="r">${fmtEur0(total)}</th><th class="r">${fmtEur0(total * 12)}</th><th></th></tr></tfoot></table>`
  return printDoc('Firmen-Fixkosten', `Planjahr 20${year} · Mon + Jahr · Umfang: ${scopeLabel(opts)}`, body)
}

// ---- E4: .xlsx-Export (mehrere saubere Tabellenblaetter) ----
// Reine Daten-Projektion (gleiche Quellen/Gruppierungen wie CSV/PDF). EIN Blatt = EINE saubere
// Tabelle -> oeffnet in Google Sheets / Excel nativ + fehlerfrei (kein ';'/BOM/Mehr-Sektionen-Problem
// wie bei der Report-CSV). Die Bibliothek (write-excel-file) wird im ExportBar LAZY geladen - kein
// Initial-Bundle-Aufschlag. XlsxCell ist write-excel-file-kompatibel (value + type-Konstruktor).
// Diskriminierte Union (value<->type gekoppelt) -> direkt zuweisbar an den Cell-Typ von write-excel-file.
export type XlsxCell =
  | { value: string; type: StringConstructor; fontWeight?: 'bold' }
  | { value: number; type: NumberConstructor }
  | null
export interface XlsxSheet { name: string; rows: XlsxCell[][] }

const xS = (value: string, bold = false): XlsxCell => (bold ? { value, type: String, fontWeight: 'bold' } : { value, type: String })
// ROHEN Wert schreiben (NICHT runden): ein Spreadsheet haelt die echten Betraege als Zahlen -
// jede unabhaengige Rundung von Mon- und Jahres-Zelle wuerde die Relation Jahr = Mon*12 brechen,
// sobald ein Monatswert mehr als 2 Nachkommastellen hat (z.B. 1000 €/Jahr -> 83,3333.../Mon). Mit
// dem Rohwert ist Jahr (= amt*12) IMMER exakt das Zwoelffache der Mon-Zelle (= amt); die Anzeige-
// Rundung uebernimmt Excel/Google Sheets ueber das Zellformat. (Lehre: round-each -> Cent-Drift.)
const xN = (value: number): XlsxCell => ({ value: Number.isFinite(value) ? value : 0, type: Number })

/** E4 - Break-Even als .xlsx-Sheet-Daten (Einstellungen / Schwellen / Kosten-Audit / Firmenkosten /
 *  Privat). Reine Funktion (keine Library) -> testbar. Respektiert den Umfang (scope); Schwellen netto
 *  Mon+Jahr + brutto Jahr; Kosten-Audit + Tabellen mit Mon+Jahr. */
export function buildBreakevenXlsxSheets(input: ExportInput, opts: ExportOptions = DEFAULT_EXPORT_OPTIONS): XlsxSheet[] {
  const { firm, priv, setting, computed, year } = input
  const t = computed.thresholds
  const ust = setting.ust_satz
  const visFirm = opts.scope === 'all' ? firm : firm.filter((f) => f.active)
  const visPriv = opts.scope === 'all' ? priv : priv.filter((p) => p.active)
  const yk = ('m' + year) as 'm24' | 'm25' | 'm26'
  const flow = computeFlow(computed, setting, 'normal')

  const einstellungen: XlsxCell[][] = [
    [xS('Rechner-Einstellung', true), xS('Wert', true)],
    [xS('Planjahr'), xS('20' + year)],
    [xS('Umfang'), xS(opts.scope === 'all' ? 'alle (inkl. gekuendigte)' : 'nur aktive')],
    [xS('Marge (%)'), xN(setting.marge_pct)],
    [xS('Wunsch-Netto / Monat'), xN(setting.wunsch_mon)],
    [xS('USt-Satz (%)'), xN(setting.ust_satz)],
    [xS('Verheiratet'), xS(setting.verheiratet ? 'ja' : 'nein')],
    [xS('Kinder'), xN(setting.kinder)],
    [xS('Kirchensteuer (%)'), xN(setting.kist_satz)],
    [xS('Soli'), xS(setting.soli_on ? 'an' : 'aus')],
    [xS('Hebesatz (%)'), xN(computed.params.hebesatz)],
    [xS('GewSt aktiv'), xS(computed.params.gewStOn ? 'ja' : 'nein')],
    [xS('Firmenkosten / Monat'), xN(computed.firmMon)],
    [xS('Privater Bedarf / Monat (inkl. KV/PV)'), xN(computed.privMon)],
    [xS('Sparquote / Monat (nach Privat)'), xN(flow.frei)],
    [xS('Sparquote / Jahr (nach Privat)'), xN(flow.frei * 12)],
    [xS('Sparquote (% der Entnahme)'), xN(flow.sparPct)],
  ]

  const thr = (label: string, netJahr: number): XlsxCell[] => [xS(label), xN(netJahr / 12), xN(netJahr), xN(bruttoVonNetto(netJahr, ust))]
  const schwellen: XlsxCell[][] = [
    [xS('Wie viel Umsatz brauchst du wirklich', true), xS('Netto / Mon', true), xS('Netto / Jahr', true), xS('Brutto / Jahr', true)],
    thr('Damit die Firma sich traegt', t.u1),
    thr('Damit du davon leben kannst', t.u2),
    thr('Damit du dir das Wunschgehalt auszahlst', t.u3),
  ]

  const auditRows: XlsxCell[][] = [[xS('Bereich', true), xS('Gruppe', true), xS('Betrag / Mon', true), xS('Betrag / Jahr', true)]]
  const pushGroups = (bereich: string, groups: CostGroup[]) => {
    for (const g of groups) auditRows.push([xS(bereich), xS(g.label), xN(g.sum), xN(g.sum * 12)])
  }
  pushGroups('Firma / Kategorie', firmCategoryGroups(firm, year, opts.scope))
  pushGroups('Firma / Kontrollierbarkeit', firmCtrlGroups(firm, year, opts.scope))
  pushGroups('Privat / Lebensbereich', privLebensbereichGroups(priv, setting.kinder, opts.scope))

  const firmenkosten: XlsxCell[][] = [[xS('Name', true), xS('Kategorie', true), xS('Betrag / Mon', true), xS('Betrag / Jahr', true), xS('Aktiv', true)]]
  for (const f of visFirm) firmenkosten.push([xS(f.name), xS(f.category), xN(f[yk] || 0), xN((f[yk] || 0) * 12), xS(f.active ? 'ja' : 'nein')])

  const kv = kvMon(setting.kinder)
  const privat: XlsxCell[][] = [[xS('Name', true), xS('Betrag / Mon', true), xS('Betrag / Jahr', true), xS('Aktiv', true)]]
  privat.push([xS('KV/PV'), xN(kv), xN(kv * 12), xS('ja (fix)')])
  for (const p of visPriv) privat.push([xS(p.name), xN(p.amt), xN(p.amt * 12), xS(p.active ? 'ja' : 'nein')])

  // S5: Fixkosten-Blaetter zuerst (Owner: "Fixkosten als erstes oben"), dann Einstellungen/Schwellen/Audit.
  return [
    { name: 'Firmenkosten', rows: firmenkosten },
    { name: 'Privat', rows: privat },
    { name: 'Einstellungen', rows: einstellungen },
    { name: 'Schwellen', rows: schwellen },
    { name: 'Kosten-Audit', rows: auditRows },
  ]
}

function esc(s: string): string {
  return s.replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c] as string))
}

// Kompakte Gruppen-Liste (Kosten-Audit / Kategorie) als HTML-Block + Gesamtsumme (F5). F3: jede
// Gruppe/Zeile zeigt BEIDE Perioden - Monatswert UND Jahreswert (×12) - unabhaengig von der
// gewaehlten period-Option, damit der Kosten-Audit beide Sichten auf einen Blick bietet.
function groupBlock(title: string, groups: CostGroup[]): string {
  const amt = (mon: number) => `<span class="gm">${fmtEur0(mon)}</span><span class="gy">${fmtEur0(mon * 12)}</span>`
  const body = groups.map((g) => {
    const rows = g.rows.map((r) => `<div class="gr"><span>${esc(r.name)}</span>${amt(r.v)}</div>`).join('')
    return `<div class="gbox"><div class="gh"><span>${esc(g.label)}</span>${amt(g.sum)}</div>${rows}</div>`
  }).join('')
  const total = groups.reduce((s, g) => s + g.sum, 0)
  return `<div class="gcol"><div class="gtitle">${esc(title)}</div>`
    + `<div class="ghead"><span></span><span class="gm">/ Mon</span><span class="gy">/ Jahr</span></div>${body}`
    + `<div class="gtotal"><span>Gesamt</span>${amt(total)}</div></div>`
}

// Gemeinsame Print-Styles (eigenstaendig, kein App-CSS) - EINE Wahrheit fuer das Gesamtdokument UND
// die Sektions-Einzel-PDFs (E3). Hardcoded Hex (Print-Dokument, kein Token-System).
const PRINT_STYLES = `*{box-sizing:border-box}
body{font-family:system-ui,Arial,sans-serif;color:#1A1F36;margin:14mm 12mm;font-size:9.5px;line-height:1.35}
h1{font-size:15px;margin:0 0 2px} h2{font-size:11px;margin:11px 0 4px;color:#3B4ACF;border-bottom:1px solid #E2E5ED;padding-bottom:2px}
.sub{color:#5C6680;font-size:9px;margin-bottom:6px}
.row2{display:flex;gap:10px;align-items:flex-start}
.row2>div{flex:1;min-width:0}
.settings{display:grid;grid-template-columns:repeat(5,1fr);gap:3px 8px}
.si{display:flex;justify-content:space-between;gap:6px;border-bottom:1px dotted #E2E5ED;padding:1px 0}
.si span{color:#5C6680} .si b{font-variant-numeric:tabular-nums}
.thrwrap{display:flex;gap:7px}
.thrcard{flex:1;border:1px solid #E2E5ED;border-radius:5px;padding:5px 7px}
.thrcard .tl{font-weight:700;font-size:9.5px} .thrcard .ts{color:#5C6680;font-size:8px;margin-bottom:2px}
.thrcard .tv{font-size:13px;font-weight:700;color:#1A1F36} .thrcard .tv span{font-size:8px;font-weight:400;color:#5C6680}
.tstat{font-size:8.5px;font-weight:700;margin:1px 0 3px} .tstat.ok{color:#16794a} .tstat.near{color:#B25E00} .tstat.far{color:#C72626}
.brk .br{display:flex;justify-content:space-between;font-size:8.5px;padding:0.5px 0;color:#5C6680;font-variant-numeric:tabular-nums}
.brk .br.total{font-weight:700;color:#1A1F36;border-top:1px solid #E2E5ED;margin-top:1px;padding-top:1px}
.reco{border:1px solid #E2E5ED;border-radius:5px;padding:5px 8px;background:#FAFBFC}
.reco b{color:#B25E00} .reco .rb{color:#1A1F36}
.hebel{margin-top:6px;border-top:1px solid #E2E5ED;padding-top:5px}
.hebel .hh{display:flex;justify-content:space-between;font-weight:700;font-size:9px;margin-bottom:3px}
.hebel .hh span:last-child{font-weight:400;color:#5C6680}
.hr{display:flex;justify-content:space-between;gap:8px;font-size:8.5px;padding:0.5px 0;color:#1A1F36;font-variant-numeric:tabular-nums}
.hr small{color:#5C6680;font-weight:400}
.hr .pos{color:#16794a;font-weight:700} .hr .neg{color:#5C6680}
.jump{border:1px solid #E2A23A;border-left:3px solid #E2A23A;background:#FDF6EC;border-radius:5px;padding:6px 9px;font-size:9px;line-height:1.4;color:#1A1F36}
.jump>b{color:#B25E00}
.jumps{margin-top:3px}
.jr{display:flex;justify-content:space-between;gap:8px;font-size:8.5px;padding:0.5px 0;font-variant-numeric:tabular-nums}
.jr .jp{color:#B25E00}
.gcol{flex:1;min-width:0}
.gtitle{font-weight:700;font-size:9.5px;margin-bottom:3px}
.gbox{margin-bottom:5px}
.ghead,.gh,.gr,.gtotal{display:grid;grid-template-columns:1fr 52px 52px;gap:5px;align-items:baseline;font-variant-numeric:tabular-nums}
.ghead>span+span,.gh>span+span,.gr>span+span,.gtotal>span+span{text-align:right}
.ghead{font-size:7px;text-transform:uppercase;letter-spacing:.03em;color:#A0A8BD;margin-bottom:1px}
.gh{border-bottom:1px solid #E2E5ED;font-size:8.5px;text-transform:uppercase;color:#5C6680;font-weight:700}
.gh .gm{color:#1A1F36}
.gr{font-size:8.5px;color:#5C6680}
.gtotal{font-size:8.5px;font-weight:700;color:#1A1F36;border-top:1.5px solid #C7CDDA;margin-top:2px;padding-top:1px}
.gy{color:#A0A8BD;font-weight:400}
table{border-collapse:collapse;width:100%} th,td{border:1px solid #E2E5ED;padding:2px 5px;text-align:left;font-size:8.5px}
th{background:#F0F2F7;text-transform:uppercase;font-size:8px} td.r,th.r{text-align:right;font-variant-numeric:tabular-nums} td.c,th.c{text-align:center}
tr.off td{color:#A0A8BD;text-decoration:line-through}
.foot{margin-top:8px;color:#A0A8BD;font-size:8px}
@media print{body{margin:8mm}}`

// Eigenstaendiges Print-Dokument um beliebigen Body-HTML (E3-Sektions-PDFs nutzen es; Gesamtdokument
// baut sein eigenes, identisch gestyltes). title = <title> + h1; sub = Untertitelzeile.
function printDoc(title: string, sub: string, body: string): string {
  return `<!DOCTYPE html><html lang="de"><head><meta charset="utf-8"><title>${esc(title)}</title>
<style>${PRINT_STYLES}</style></head><body>
<h1>${esc(title)}</h1>
<div class="sub">${esc(sub)}</div>
${body}
<div class="foot">Erstellt aus dem Fynestra Break-Even-Rechner</div>
</body></html>`
}

/** Druckfertiges, eigenstaendiges Gesamtdokument (eigene Print-Styles, kein App-CSS). KOMPAKT +
 *  platzsparend + gut scannbar: alle Sektionen (Einstellungen, Schwellen+Aufschluesselung, Empfehlung,
 *  Kosten je Kategorie, Kosten-Audit, Firmen-/Privat-Tabellen). Respektiert die Druck-Optionen. */
export function buildBreakevenPrintHtml(input: ExportInput, opts: ExportOptions = DEFAULT_EXPORT_OPTIONS): string {
  const { firm, priv, setting, computed, year } = input
  const t = computed.thresholds
  const ust = setting.ust_satz
  const visFirm = opts.scope === 'all' ? firm : firm.filter((f) => f.active)
  const visPriv = opts.scope === 'all' ? priv : priv.filter((p) => p.active)
  const yk = ('m' + year) as 'm24' | 'm25' | 'm26'
  const flow = computeFlow(computed, setting, 'normal')
  const reco = recommendAction({ mode: 'net', U: flow.U, m: setting.marge_pct / 100, fM: computed.firmMon, frei: flow.frei, sparPct: flow.sparPct, margePct: setting.marge_pct })
  const trap = taxTrap(setting, computed.params)
  // F1 - Infoboxen: Hebel-Analyse (byte-treu EmpfehlungUndAnalyse) + Kostensprung (costJumps, gleiche
  // Schwelle wie der UI-Slider). Beide inhaerent monatlich -> nicht mit der Jahres-Periode skaliert.
  const { base: leverBase, rows: leverRows } = computeLevers(computed.firmMon, setting.marge_pct, setting.wunsch_mon, computed.params)
  const jumps = costJumps(firm, input.jumpPct)
  const leverRowsHtml = leverRows.map((r, i) =>
    `<div class="hr"><span><b>${esc(r.label)}</b> <small>${esc(r.hint)}</small></span>`
    + `<span class="${r.save > 0 ? 'pos' : 'neg'}">${r.save > 0 ? '-' : '+'}${fmtEur0(Math.abs(r.save))} <small>${esc(LEVER_RANKS[i] ?? '')}</small></span></div>`).join('')
  const jumpRowsHtml = jumps.map((j) =>
    `<div class="jr"><span><b>${esc(j.name)}</b> ${esc(j.mon)} ${fmtEur0(j.cur)} <b class="jp">+${j.pct}%</b></span><span>üblich ${fmtEur0(j.med)}/Mon</span></div>`).join('')
  // Schwellen-Aufschluesselung soll dem GEWAEHLTEN Export-Modus folgen, nicht dem gespeicherten
  // ust_mode des Rechners (sonst mischt die Karte Brutto-Headline mit Netto-Breakdown, Codex-P2).
  const exportSetting = { ...setting, ust_mode: opts.mode }
  // Tabellen-Summen aus den SICHTBAREN Zeilen (scope-konsistent): bei scope='all' zaehlen auch
  // gekuendigte mit, sodass die Ueberschrift zur Tabelle passt (computed.firmMon ist nur aktiv).
  const firmSumMon = visFirm.reduce((s, f) => s + (f[yk] || 0), 0)
  const privSumMon = visPriv.reduce((s, p) => s + p.amt, 0) + kvMon(setting.kinder)

  // Schwellen-Karten mit Aufschluesselung (thresholdBreakdown - byte-treu goalBreak).
  const thrCard = (label: string, sub: string, netJahr: number, mode: 'firma' | 'entnahme', endLabel: string, isWunsch = false) => {
    const monNet = netJahr / 12
    const brk = thresholdBreakdown(computed, exportSetting, monNet, mode, endLabel, isWunsch)
    const st = thresholdStatus(flow.U, monNet)
    const rows = brk.map((b) => `<div class="br ${b.kind}"><span>${esc(b.label)}${b.hint ? ` <span style="opacity:.6;font-weight:400">(${esc(b.hint)})</span>` : ''}</span><span>${fmtEur0(opts.period === 'monat' ? b.value : b.value * 12)}</span></div>`).join('')
    const suffix = opts.mode === 'brutto' ? ' brutto' : ''
    const headline = opts.period === 'beides'
      ? `${fmtEur0(thrMon(netJahr, opts, ust))}<span> /Mon</span> &middot; ${fmtEur0(thrJahr(netJahr, opts, ust))}<span> /J${suffix}</span>`
      : `${fmtEur0(dispThr(netJahr, opts, ust))}<span> ${opts.period === 'jahr' ? '/J' : '/Mon'}${suffix}</span>`
    return `<div class="thrcard"><div class="tl">${esc(label)}</div><div class="ts">${esc(sub)}</div>`
      + `<div class="tv">${headline}</div>`
      + (st ? `<div class="tstat ${st.tone}">${esc(st.text)}</div>` : '')
      + `<div class="brk">${rows}</div></div>`
  }

  const setItem = (k: string, v: string) => `<div class="si"><span>${esc(k)}</span><b>${esc(v)}</b></div>`
  const settings = [
    setItem('Marge', `${csvNum(setting.marge_pct)} %`),
    setItem('Wunsch-Netto', `${fmtEur0(setting.wunsch_mon)}/Mon`),
    setItem('USt', `${csvNum(setting.ust_satz)} %`),
    setItem('Verheiratet', setting.verheiratet ? 'ja' : 'nein'),
    setItem('Kinder', String(setting.kinder)),
    setItem('KiSt', `${csvNum(setting.kist_satz)} %`),
    setItem('Soli', setting.soli_on ? 'an' : 'aus'),
    setItem('Hebesatz', computed.params.gewStOn ? `${csvNum(computed.params.hebesatz)} %` : 'GewSt aus'),
    setItem('Firmenkosten', `${fmtEur0(computed.firmMon)}/Mon`),
    setItem('Privat (inkl. KV/PV)', `${fmtEur0(computed.privMon)}/Mon`),
  ].join('')

  // S5: Fixkosten-Tabellen zeigen IMMER Mon UND Jahr (Owner: "immer Mon und Jahr"), unabhaengig von
  // der Periode. Kosten sind netto (Eingabewerte) - so beschriftet.
  const firmRows = visFirm.map((f) => `<tr${f.active ? '' : ' class="off"'}><td>${esc(f.name)}</td><td>${esc(f.category)}</td><td class="r">${fmtEur0(f[yk] || 0)}</td><td class="r">${fmtEur0((f[yk] || 0) * 12)}</td><td class="c">${f.active ? '✓' : '–'}</td></tr>`).join('')
  // Fixe KV/PV-Zeile zuerst (die Ueberschrift 'inkl. KV/PV' + privSumMon zaehlen sie) -> die Tabelle
  // summiert sich jetzt auf die Ueberschrift, konsistent mit Section-/.xlsx-Export (Cross-Cutting-Review).
  const kvM = kvMon(setting.kinder)
  const privRows = `<tr><td>KV/PV</td><td class="r">${fmtEur0(kvM)}</td><td class="r">${fmtEur0(kvM * 12)}</td><td class="c">✓</td></tr>`
    + visPriv.map((p) => `<tr${p.active ? '' : ' class="off"'}><td>${esc(p.name)}</td><td class="r">${fmtEur0(p.amt)}</td><td class="r">${fmtEur0(p.amt * 12)}</td><td class="c">${p.active ? '✓' : '–'}</td></tr>`).join('')

  // S5: Sparquote nach den privaten Fixkosten (Fachregel) - wie viel pro Monat/Jahr zum Zuruecklegen
  // bleibt. flow.frei = Entnahme (net) minus private Fixkosten; flow.sparPct = Anteil der Entnahme.
  const spar = flow.frei
  const sparHtml = spar >= 0
    ? `Nach Steuern, Entnahme (${fmtEur0(flow.net)}/Mon) und deinen privaten Fixkosten bleiben <b>${fmtEur0(spar)}/Mon</b> &middot; <b>${fmtEur0(spar * 12)}/Jahr</b> zum Zurücklegen <span class="rb">(Sparquote ${flow.sparPct} % der Entnahme).</span>`
    : `Deine privaten Fixkosten übersteigen die Entnahme (${fmtEur0(flow.net)}/Mon) um <b>${fmtEur0(-spar)}/Mon</b> &middot; <b>${fmtEur0(-spar * 12)}/Jahr</b> - aktuell keine Rücklage möglich.`

  const scopeTxt = opts.scope === 'all' ? 'alle (inkl. gekündigte)' : 'nur aktive'
  return `<!DOCTYPE html><html lang="de"><head><meta charset="utf-8"><title>Break-Even 20${year}</title>
<style>${PRINT_STYLES}</style></head><body>
<h1>Fixkosten &amp; Break-Even</h1>
<div class="sub">Planjahr 20${year} &middot; Umsatz-Schwellen: ${opts.mode === 'brutto' ? 'brutto' : 'netto'} ${perLabel(opts)} &middot; Kosten: netto, Mon + Jahr &middot; Umfang: ${scopeTxt}</div>

<h2>Firmen-Fixkosten (${fmtEur0(firmSumMon)} / Mon &middot; ${fmtEur0(firmSumMon * 12)} / Jahr, netto)</h2>
<table><thead><tr><th>Name</th><th>Kategorie</th><th class="r">Betrag / Mon</th><th class="r">Betrag / Jahr</th><th class="c">Aktiv</th></tr></thead><tbody>${firmRows || '<tr><td colspan="5">keine</td></tr>'}</tbody></table>

<h2>Private Ausgaben (${fmtEur0(privSumMon)} / Mon &middot; ${fmtEur0(privSumMon * 12)} / Jahr inkl. KV/PV, netto)</h2>
<table><thead><tr><th>Name</th><th class="r">Betrag / Mon</th><th class="r">Betrag / Jahr</th><th class="c">Aktiv</th></tr></thead><tbody>${privRows || '<tr><td colspan="4">keine</td></tr>'}</tbody></table>

<h2>Sparquote (nach privaten Fixkosten)</h2>
<div class="reco">${sparHtml}</div>

<h2>Rechner-Einstellungen</h2>
<div class="settings">${settings}</div>

<h2>Wie viel Umsatz brauchst du wirklich? (${umsLabel(opts)})</h2>
<div class="thrwrap">
  ${thrCard('Damit die Firma sich trägt', 'Firmenkosten gedeckt', t.u1, 'firma', '')}
  ${thrCard('Damit du davon leben kannst', 'Entnahme = Privatkosten', t.u2, 'entnahme', 'Entnahme', false)}
  ${thrCard(`Damit du dir ${fmtEur0(setting.wunsch_mon)} auszahlst`, 'Entnahme = Wunschgehalt', t.u3, 'entnahme', 'Entnahme', true)}
</div>

<h2>Empfehlung</h2>
<div class="reco"><b>${esc(reco.title)}</b> <span class="rb">${esc(reco.body)}</span>
<div class="hebel"><div class="hh"><span>Was bewegt das Ziel am stärksten?</span><span>Aktuell nötig: ${fmtEur0(leverBase)}/Mon netto &middot; Ziel ${fmtEur0(setting.wunsch_mon)} netto</span></div>${leverRowsHtml}</div>
<div class="rb" style="margin-top:5px;font-size:8.5px">Steuerfalle: Grenzsteuersatz ~${csvNum(trap.grenz)} % &middot; von 1.000 € Mehrgewinn bleiben ~${fmtEur0(trap.netto1000)} netto.</div></div>

<h2>Kosten je Kategorie &amp; Kosten-Audit (Mon + Jahr)</h2>
<div class="row2">
  ${groupBlock('Firma je Kategorie', firmCategoryGroups(firm, year, opts.scope))}
  ${groupBlock('Firma nach Kontrollierbarkeit', firmCtrlGroups(firm, year, opts.scope))}
  ${groupBlock('Privat nach Lebensbereich', privLebensbereichGroups(priv, setting.kinder, opts.scope))}
</div>

${jumps.length ? `<h2>Kostensprung erkannt</h2>
<div class="jump"><b>${jumps.length === 1 ? '1 Posten liegt' : jumps.length + ' Posten liegen'}</b> aktuell deutlich über dem üblichen Monatswert (ab +${input.jumpPct} %). Prüfen: Preiserhöhung, Mehr-Nutzung oder versehentliches Upgrade?<div class="jumps">${jumpRowsHtml}</div></div>` : ''}

<div class="foot">Erstellt aus dem Fynestra Break-Even-Rechner &middot; Kosten netto, Mon + Jahr &middot; Umsatz ${opts.mode === 'brutto' ? 'brutto' : 'netto'}</div>
</body></html>`
}

// ---- S5b: Markdown-Export (Gesamtdokument fuer LLMs) ----
// '|' in Zellwerten escapen (sonst bricht die GFM-Tabelle), Zeilenumbrueche zu Leerzeichen.
const mdEsc = (s: string) => s.replace(/\|/g, '\\|').replace(/\n/g, ' ')

/** Vollstaendiges Break-Even-Dokument als Markdown (GFM) - fuer LLM-Weiterverarbeitung. Gleiche
 *  Sektionen + Reihenfolge wie das Druck-PDF (Fixkosten oben, Mon+Jahr, Sparquote, Schwellen,
 *  Empfehlung, Kosten-Audit). Respektiert die Export-Optionen (Umfang/Modus). */
export function buildBreakevenMarkdown(input: ExportInput, opts: ExportOptions = DEFAULT_EXPORT_OPTIONS): string {
  const { firm, priv, setting, computed, year } = input
  const t = computed.thresholds
  const ust = setting.ust_satz
  const visFirm = opts.scope === 'all' ? firm : firm.filter((f) => f.active)
  const visPriv = opts.scope === 'all' ? priv : priv.filter((p) => p.active)
  const yk = ('m' + year) as 'm24' | 'm25' | 'm26'
  const kv = kvMon(setting.kinder)
  const flow = computeFlow(computed, setting, 'normal')
  const firmSum = visFirm.reduce((s, f) => s + (f[yk] || 0), 0)
  const privSum = visPriv.reduce((s, p) => s + p.amt, 0) + kv
  const md: string[] = []

  md.push(`# Fixkosten & Break-Even 20${year}`, '')
  md.push(`- **Umsatz-Schwellen:** ${opts.mode}`, `- **Kosten:** netto (Mon + Jahr)`, `- **Umfang:** ${opts.scope === 'all' ? 'alle (inkl. gekündigte)' : 'nur aktive'}`, '')

  md.push('## Firmen-Fixkosten (netto)', '', '| Anbieter | Kategorie | € / Mon | € / Jahr | Aktiv |', '|---|---|--:|--:|:--:|')
  for (const f of visFirm) md.push(`| ${mdEsc(f.name)} | ${mdEsc(f.category)} | ${fmtEur0(f[yk] || 0)} | ${fmtEur0((f[yk] || 0) * 12)} | ${f.active ? 'ja' : 'nein'} |`)
  md.push(`| **Gesamt** |  | **${fmtEur0(firmSum)}** | **${fmtEur0(firmSum * 12)}** |  |`, '')

  md.push('## Private Ausgaben (netto, inkl. KV/PV)', '', '| Posten | € / Mon | € / Jahr | Aktiv |', '|---|--:|--:|:--:|')
  md.push(`| KV/PV | ${fmtEur0(kv)} | ${fmtEur0(kv * 12)} | ja (fix) |`)
  for (const p of visPriv) md.push(`| ${mdEsc(p.name)} | ${fmtEur0(p.amt)} | ${fmtEur0(p.amt * 12)} | ${p.active ? 'ja' : 'nein'} |`)
  md.push(`| **Gesamt** | **${fmtEur0(privSum)}** | **${fmtEur0(privSum * 12)}** |  |`, '')

  md.push('## Sparquote (nach privaten Fixkosten)', '')
  md.push(flow.frei >= 0
    ? `Nach Steuern, Entnahme (${fmtEur0(flow.net)}/Mon) und privaten Fixkosten bleiben **${fmtEur0(flow.frei)}/Mon** · **${fmtEur0(flow.frei * 12)}/Jahr** zum Zurücklegen (Sparquote **${flow.sparPct} %** der Entnahme).`
    : `Die privaten Fixkosten übersteigen die Entnahme (${fmtEur0(flow.net)}/Mon) um **${fmtEur0(-flow.frei)}/Mon** · **${fmtEur0(-flow.frei * 12)}/Jahr** - aktuell keine Rücklage möglich.`, '')

  md.push('## Rechner-Einstellungen', '', '| Parameter | Wert |', '|---|--:|')
  const si = (k: string, v: string) => md.push(`| ${k} | ${v} |`)
  si('Marge', `${csvNum(setting.marge_pct)} %`); si('Wunsch-Netto / Monat', fmtEur0(setting.wunsch_mon)); si('USt-Satz', `${csvNum(setting.ust_satz)} %`)
  si('Verheiratet', setting.verheiratet ? 'ja' : 'nein'); si('Kinder', String(setting.kinder)); si('Kirchensteuer', `${csvNum(setting.kist_satz)} %`)
  si('Soli', setting.soli_on ? 'an' : 'aus'); si('Hebesatz', computed.params.gewStOn ? `${csvNum(computed.params.hebesatz)} %` : 'GewSt aus')
  si('Firmenkosten / Monat', fmtEur0(computed.firmMon)); si('Privat / Monat (inkl. KV/PV)', fmtEur0(computed.privMon))
  md.push('')

  // Schwellen folgen der Periode wie PDF/CSV: 'beides' -> Mon UND Jahr, sonst eine Wertspalte.
  md.push(`## Wie viel Umsatz brauchst du wirklich? (${umsLabel(opts)})`, '')
  if (opts.period === 'beides') {
    md.push(`| Schwelle | ${opts.mode} / Mon | ${opts.mode} / Jahr |`, '|---|--:|--:|')
    const thrRow = (label: string, netJahr: number) => md.push(`| ${label} | ${fmtEur0(thrMon(netJahr, opts, ust))} | ${fmtEur0(thrJahr(netJahr, opts, ust))} |`)
    thrRow('Damit die Firma sich trägt', t.u1); thrRow('Damit du davon leben kannst', t.u2); thrRow(`Damit du dir ${fmtEur0(setting.wunsch_mon)} auszahlst`, t.u3)
  } else {
    md.push(`| Schwelle | ${opts.mode} ${perLabel(opts)} |`, '|---|--:|')
    const thrRow = (label: string, netJahr: number) => md.push(`| ${label} | ${fmtEur0(dispThr(netJahr, opts, ust))} |`)
    thrRow('Damit die Firma sich trägt', t.u1); thrRow('Damit du davon leben kannst', t.u2); thrRow(`Damit du dir ${fmtEur0(setting.wunsch_mon)} auszahlst`, t.u3)
  }
  md.push('')

  const reco = recommendAction({ mode: 'net', U: flow.U, m: setting.marge_pct / 100, fM: computed.firmMon, frei: flow.frei, sparPct: flow.sparPct, margePct: setting.marge_pct })
  md.push('## Empfehlung', '', `**${reco.title}** ${reco.body}`, '')
  const { base: leverBase, rows: leverRows } = computeLevers(computed.firmMon, setting.marge_pct, setting.wunsch_mon, computed.params)
  md.push('### Was bewegt das Ziel am stärksten? (netto)', '', `Aktuell nötig: **${fmtEur0(leverBase)}/Mon netto**`, '', '| Hebel | Hinweis | Ersparnis / Mon | Rang |', '|---|---|--:|---|')
  for (let i = 0; i < leverRows.length; i++) md.push(`| ${mdEsc(leverRows[i].label)} | ${mdEsc(leverRows[i].hint)} | ${leverRows[i].save > 0 ? '-' : '+'}${fmtEur0(Math.abs(leverRows[i].save))} | ${mdEsc(LEVER_RANKS[i] ?? '')} |`)
  md.push('')

  const grp = (title: string, groups: CostGroup[]) => {
    md.push(`### ${title}`, '', '| Gruppe | € / Mon | € / Jahr |', '|---|--:|--:|')
    for (const g of groups) md.push(`| ${mdEsc(g.label)} | ${fmtEur0(g.sum)} | ${fmtEur0(g.sum * 12)} |`)
    const tot = groups.reduce((s, g) => s + g.sum, 0)
    md.push(`| **Gesamt** | **${fmtEur0(tot)}** | **${fmtEur0(tot * 12)}** |`, '')
  }
  md.push('## Kosten je Kategorie & Kosten-Audit (Mon + Jahr)', '')
  grp('Firma je Kategorie', firmCategoryGroups(firm, year, opts.scope))
  grp('Firma nach Kontrollierbarkeit', firmCtrlGroups(firm, year, opts.scope))
  grp('Privat nach Lebensbereich', privLebensbereichGroups(priv, setting.kinder, opts.scope))

  md.push('---', '_Erstellt aus dem Fynestra Break-Even-Rechner - Kosten netto, Mon + Jahr._')
  return md.join('\n')
}
