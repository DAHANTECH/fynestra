import { describe, it, expect } from 'vitest'
import { buildBreakevenCsv, buildBreakevenPrintHtml, buildBreakevenMarkdown, buildKostenAuditCsv, buildPrivCsv, buildFirmCsv, buildKostenAuditHtml, buildPrivHtml, buildFirmHtml, buildBreakevenXlsxSheets, type ExportInput, type ExportOptions } from './breakevenExport'
import type { FirmCost, PrivCost, BreakevenSetting } from '@/lib/api/breakeven'
import type { BreakevenComputed } from './breakevenView'

function input(over: Partial<ExportInput> = {}): ExportInput {
  const firm: FirmCost[] = [
    { id: 'bf-1', name: 'Steuerberater', category: 'Beratung', m24: 100, m25: 120, m26: 140, active: true, once: false, vst: true, ctrl: 'pflicht', freq_override: '', mkey: 'Steuerberater', position: 0, created_at: '', updated_at: null },
    { id: 'bf-2', name: 'Hack;Tool="x"', category: '=cmd', m24: 0, m25: 0, m26: 50, active: false, once: false, vst: false, ctrl: 'nice', freq_override: '', mkey: '', position: 1, created_at: '', updated_at: null },
  ]
  const priv: PrivCost[] = [
    { id: 'bp-1', name: 'Miete', amt: 1234.56, active: true, position: 0, created_at: '', updated_at: null },
  ]
  const setting: BreakevenSetting = {
    marge_pct: 70, wunsch_mon: 8000, verheiratet: true, kinder: 2, kist_satz: 9, soli_on: false, ust_satz: 19, ust_mode: 'brutto',
  }
  const computed: BreakevenComputed = {
    firm: [], priv: [],
    params: { verheiratet: true, kinder: 2, kiStSatz: 9, soliOn: false, gewStOn: true, hebesatz: 410 },
    thresholds: { u1: 2400, u2: 24000, u3: 240000 },
    firmMon: 190, privMon: 2500, firmVstMon: 26.6,
  }
  return { firm, priv, setting, computed, year: '26', jumpPct: 40, ...over }
}

const OPTS = (o: Partial<ExportOptions> = {}): ExportOptions => ({ scope: 'active', period: 'jahr', mode: 'netto', ...o })

describe('buildBreakevenCsv', () => {
  it('enthaelt alle neuen Abschnitte', () => {
    const csv = buildBreakevenCsv(input())
    expect(csv).toContain('Rechner-Einstellungen')
    expect(csv).toContain('Wie viel Umsatz brauchst du wirklich')
    expect(csv).toContain('Empfehlung')
    expect(csv).toContain('Firmenkosten je Kategorie')
    expect(csv).toContain('Firmen-Fixkosten')
    expect(csv).toContain('Private Ausgaben')
    expect(csv).toContain('Planjahr 2026')
    expect(csv).toContain('Sparquote (nach privaten Fixkosten)')  // S5
  })

  it('S5: Fixkosten-Tabellen stehen OBEN (vor Rechner-Einstellungen) - Fachregel', () => {
    const csv = buildBreakevenCsv(input())
    expect(csv.indexOf('Firmen-Fixkosten')).toBeLessThan(csv.indexOf('Rechner-Einstellungen'))
    expect(csv.indexOf('Private Ausgaben (netto')).toBeLessThan(csv.indexOf('Rechner-Einstellungen'))
  })

  it('S5: period beides zeigt Schwellen mit Mon UND Jahr (zwei Wertspalten)', () => {
    const csv = buildBreakevenCsv(input(), OPTS({ period: 'beides', mode: 'netto' }))
    expect(csv).toContain('netto / Mon')   // Schwellen-Kopf bei beides
    expect(csv).toContain('netto / Jahr')
    expect(csv).toContain('240000,00')      // u3 Jahr
    expect(csv).toContain('20000,00')       // u3 / 12 (Mon)
  })

  it('F1: Hebel-Analyse-Sektion mit Rang vorhanden', () => {
    const csv = buildBreakevenCsv(input())
    expect(csv).toContain('Was bewegt das Ziel am staerksten')
    expect(csv).toContain('Deckungsmarge +5 %')  // ein Hebel-Label (aus computeLevers)
    expect(csv).toContain('größter Hebel')        // LEVER_RANKS[0] (Daten tragen Umlaut)
  })

  it('F1: Kostensprung-Sektion bei einem beispielhaften Sprung (FIRM_MONTHLY Beispiel KI 06, jumpPct 40)', () => {
    const firm: FirmCost[] = [
      { id: 'bf-p', name: 'Beispiel KI 06', category: 'KI', m24: 0, m25: 25, m26: 30, active: true, once: false, vst: false, ctrl: 'revenue', freq_override: '', mkey: 'Beispiel KI 06', position: 0, created_at: '', updated_at: null },
    ]
    expect(buildBreakevenCsv(input({ firm, jumpPct: 40 }))).toContain('Kostenspruenge')
    // ohne erkannten Sprung KEINE Sektion (Fixture-Default hat keine FIRM_MONTHLY-Posten)
    expect(buildBreakevenCsv(input())).not.toContain('Kostenspruenge')
  })

  it('F3: Kosten-Audit-Gruppen mit Mon+Jahr-Spalten (Kategorie + ctrl + Lebensbereich)', () => {
    const csv = buildBreakevenCsv(input())
    expect(csv).toContain('Betrag / Mon')
    expect(csv).toContain('Betrag / Jahr')
    expect(csv).toContain('nach Kontrollierbarkeit') // Kosten-Audit (ctrl) jetzt auch im CSV
    expect(csv).toContain('nach Lebensbereich')      // Privat-Gruppen jetzt auch im CSV
  })

  it('Cross-Cutting: fixe KV/PV-Zeile in ALLEN Privat-Exporten (Voll-CSV/PDF + Section-CSV)', () => {
    expect(buildBreakevenCsv(input())).toContain('KV/PV')        // Voll-CSV jetzt auch
    expect(buildBreakevenPrintHtml(input())).toContain('KV/PV')  // Voll-PDF jetzt auch
    expect(buildPrivCsv(input())).toContain('KV/PV')             // Section (war schon)
  })

  it('escaped CSV-Injection + Sonderzeichen (Formel-Prefix, ;, ") - bei scope all', () => {
    const csv = buildBreakevenCsv(input(), OPTS({ scope: 'all' }))
    expect(csv).toContain('"Hack;Tool=""x"""') // ; und " escaped
    expect(csv).toContain(`"'=cmd"`)           // Formel-Prefix geschuetzt
  })

  it('Zahlen im DE-Format (Komma) - period monat netto', () => {
    const csv = buildBreakevenCsv(input(), OPTS({ scope: 'all', period: 'monat', mode: 'netto' }))
    expect(csv).toContain('1234,56') // Miete monatlich unveraendert
    expect(csv).toContain('140,00')  // firm bf-1 m26 monatlich
  })

  it('scope active blendet gekuendigte aus, scope all zeigt sie', () => {
    expect(buildBreakevenCsv(input(), OPTS({ scope: 'active' }))).not.toContain('Hack;Tool')
    expect(buildBreakevenCsv(input(), OPTS({ scope: 'all' }))).toContain('Hack;Tool')
  })

  it('period jahr = monat * 12 (Miete)', () => {
    const monat = buildBreakevenCsv(input(), OPTS({ period: 'monat' }))
    const jahr = buildBreakevenCsv(input(), OPTS({ period: 'jahr' }))
    expect(monat).toContain('1234,56')  // 1234.56/Mon
    expect(jahr).toContain('14814,72')  // *12
  })

  it('mode brutto schlaegt USt auf die Schwellen (groesser als netto)', () => {
    const netto = buildBreakevenCsv(input(), OPTS({ mode: 'netto', period: 'jahr' }))
    const brutto = buildBreakevenCsv(input(), OPTS({ mode: 'brutto', period: 'jahr' }))
    expect(netto).toContain('240000,00')  // u3 netto jahr
    expect(brutto).toContain('285600,00') // u3 * 1.19
  })
})

describe('buildBreakevenPrintHtml', () => {
  it('Gesamtdokument mit allen Sektionen', () => {
    const html = buildBreakevenPrintHtml(input())
    expect(html).toContain('<!DOCTYPE html>')
    expect(html).toContain('Rechner-Einstellungen')
    expect(html).toContain('Wie viel Umsatz brauchst du wirklich')
    expect(html).toContain('Empfehlung')
    expect(html).toContain('Kosten je Kategorie')
    expect(html).toContain('Steuerberater')
    expect(html).toContain('Planjahr 2026')
    expect(html).toContain('Sparquote (nach privaten Fixkosten)')  // S5
    // S5: Fixkosten-Tabellen oben (vor Rechner-Einstellungen)
    expect(html.indexOf('Firmen-Fixkosten')).toBeLessThan(html.indexOf('Rechner-Einstellungen'))
  })

  it('F1: Hebel-Analyse-Infobox im PDF (Empfehlung), Umlaute korrekt', () => {
    const html = buildBreakevenPrintHtml(input())
    expect(html).toContain('Was bewegt das Ziel am stärksten?')
    expect(html).toContain('class="hebel"')
    expect(html).toContain('größter Hebel')
  })

  it('F3: PDF-Gruppen-Bloecke zeigen /Mon und /Jahr (ghead-Spaltenkopf)', () => {
    const html = buildBreakevenPrintHtml(input())
    expect(html).toContain('class="ghead"')
    expect(html).toContain('Kosten je Kategorie &amp; Kosten-Audit (Mon + Jahr)')
  })

  it('HTML-escaped Sonderzeichen in Namen (kein Markup-Bruch) - scope all', () => {
    const html = buildBreakevenPrintHtml(input(), OPTS({ scope: 'all' }))
    expect(html).toContain('Hack;Tool=&quot;x&quot;')
    expect(html).not.toContain('Tool="x"</td>')
  })

  it('inaktive Zeilen nur bei scope all + als .off markiert', () => {
    expect(buildBreakevenPrintHtml(input(), OPTS({ scope: 'active' }))).not.toContain('Hack;Tool')
    expect(buildBreakevenPrintHtml(input(), OPTS({ scope: 'all' }))).toContain('class="off"')
  })
})

describe('E3 Sektions-Einzelexport (CSV)', () => {
  it('buildKostenAuditCsv: nur Kosten-Audit-Gruppen (Mon+Jahr), keine Voll-Doc-Sektionen', () => {
    const csv = buildKostenAuditCsv(input())
    expect(csv).toContain('Kosten-Audit')
    expect(csv).toContain('Firmenkosten je Kategorie')
    expect(csv).toContain('nach Kontrollierbarkeit')
    expect(csv).toContain('nach Lebensbereich')
    expect(csv).toContain('Betrag / Jahr')
    // sektionsrein: KEINE Voll-Dokument-Sektionen
    expect(csv).not.toContain('Rechner-Einstellungen')
    expect(csv).not.toContain('Empfehlung')
  })

  it('buildPrivCsv: nur Privat-Fixkosten inkl. KV/PV (Mon+Jahr), keine Firmenkosten', () => {
    const csv = buildPrivCsv(input())
    expect(csv).toContain('Private Fixkosten')
    expect(csv).toContain('KV/PV')
    expect(csv).toContain('Miete')           // Fixture-Privatposten
    expect(csv).toContain('Betrag / Jahr')
    expect(csv).not.toContain('Firmenkosten')
    expect(csv).not.toContain('Steuerberater') // Firma nicht im Privat-Export
  })

  it('Sektions-Export respektiert scope (gekuendigte Firma nur bei all)', () => {
    expect(buildKostenAuditCsv(input(), OPTS({ scope: 'active' }))).not.toContain('=cmd')
    expect(buildKostenAuditCsv(input(), OPTS({ scope: 'all' }))).toContain('=cmd')
  })

  it('E3-PDF: buildKostenAuditHtml - eigenstaendiges Doc, nur Kosten-Audit-Gruppen', () => {
    const html = buildKostenAuditHtml(input())
    expect(html).toContain('<!DOCTYPE html>')
    expect(html).toContain('<title>Kosten-Audit</title>')
    expect(html).toContain('class="ghead"')               // Mon+Jahr-Gruppen-Spaltenkopf
    expect(html).toContain('Firma je Kategorie')
    expect(html).not.toContain('Rechner-Einstellungen')   // sektionsrein
    expect(html).not.toContain('Empfehlung')
  })

  it('E3-PDF: buildPrivHtml - nur Privat-Tabelle inkl. KV/PV, keine Firmenkosten', () => {
    const html = buildPrivHtml(input())
    expect(html).toContain('<title>Private Fixkosten</title>')
    expect(html).toContain('KV/PV')
    expect(html).toContain('Miete')
    expect(html).not.toContain('Steuerberater')           // keine Firma im Privat-PDF
  })

  it('buildFirmCsv: nur Firmen-Fixkosten (Name/Kategorie/Mon+Jahr/Aktiv), keine Privat-/KV-Zeile', () => {
    const csv = buildFirmCsv(input())
    expect(csv).toContain('Firmen-Fixkosten')
    expect(csv).toContain('Steuerberater')      // Fixture-Firmenposten (aktiv)
    expect(csv).toContain('Beratung')           // Kategorie
    expect(csv).toContain('Betrag / Jahr')
    expect(csv).not.toContain('KV/PV')  // keine Privat-Zeile
    expect(csv).not.toContain('Miete')           // Privat nicht im Firma-Export
  })

  it('buildFirmCsv: scope steuert gekuendigte (=cmd nur bei all)', () => {
    expect(buildFirmCsv(input(), OPTS({ scope: 'active' }))).not.toContain('=cmd')
    expect(buildFirmCsv(input(), OPTS({ scope: 'all' }))).toContain('=cmd')
  })

  it('E3-PDF: buildFirmHtml - nur Firmen-Tabelle, keine Privat-/KV-Zeile', () => {
    const html = buildFirmHtml(input())
    expect(html).toContain('<title>Firmen-Fixkosten</title>')
    expect(html).toContain('Steuerberater')
    expect(html).not.toContain('KV/PV')
    expect(html).not.toContain('Miete')
  })

  it('E3-PDF: PRINT_STYLES geteilt - Voll-PDF + Section-PDF gleiche Grid-Regel (eine Wahrheit)', () => {
    expect(buildKostenAuditHtml(input())).toContain('.ghead,.gh,.gr,.gtotal{display:grid')
    expect(buildBreakevenPrintHtml(input())).toContain('.ghead,.gh,.gr,.gtotal{display:grid')
  })
})

describe('S5b Markdown-Export', () => {
  it('buildBreakevenMarkdown: GFM mit Fixkosten oben, Sparquote, Schwellen, Tabellen', () => {
    const md = buildBreakevenMarkdown(input())
    expect(md).toContain('# Fixkosten & Break-Even 2026')
    expect(md).toContain('## Firmen-Fixkosten (netto)')
    expect(md).toContain('| Anbieter | Kategorie | € / Mon | € / Jahr | Aktiv |')
    expect(md).toContain('## Sparquote (nach privaten Fixkosten)')
    expect(md).toContain('## Wie viel Umsatz brauchst du wirklich?')
    expect(md).toContain('Steuerberater')
    // S5: Fixkosten oben (vor Rechner-Einstellungen)
    expect(md.indexOf('## Firmen-Fixkosten')).toBeLessThan(md.indexOf('## Rechner-Einstellungen'))
  })

  it('buildBreakevenMarkdown: Schwellen folgen der Periode (monat = eine Spalte, beides = zwei)', () => {
    const monat = buildBreakevenMarkdown(input(), OPTS({ period: 'monat', mode: 'netto' }))
    expect(monat).toContain('| Schwelle | netto / Mon |')          // eine Wertspalte
    expect(monat).not.toContain('| Schwelle | netto / Mon | netto / Jahr |')
    const beides = buildBreakevenMarkdown(input(), OPTS({ period: 'beides', mode: 'netto' }))
    expect(beides).toContain('| Schwelle | netto / Mon | netto / Jahr |')  // zwei Wertspalten
  })

  it('buildBreakevenMarkdown: | in Zellwerten escaped (GFM-Tabelle bleibt heil)', () => {
    const firm: FirmCost[] = [
      { id: 'bf-x', name: 'A|B Tool', category: 'X|Y', m24: 0, m25: 0, m26: 10, active: true, once: false, vst: false, ctrl: 'nice', freq_override: '', mkey: '', position: 0, created_at: '', updated_at: null },
    ]
    const md = buildBreakevenMarkdown(input({ firm }))
    expect(md).toContain('A\\|B Tool')   // | escaped -> Tabelle bleibt 5-spaltig
    expect(md).not.toContain('| A|B Tool |')
  })
})

describe('E4 .xlsx-Sheet-Daten', () => {
  it('5 benannte Blaetter, fette Kopfzeilen, Schwellen 4-spaltig, Privat mit KV/PV (Number)', () => {
    const sheets = buildBreakevenXlsxSheets(input())
    expect(sheets.map((s) => s.name)).toEqual(['Firmenkosten', 'Privat', 'Einstellungen', 'Schwellen', 'Kosten-Audit'])
    for (const s of sheets) expect(s.rows[0].every((c) => c !== null && 'fontWeight' in c && c.fontWeight === 'bold')).toBe(true)
    const schwellen = sheets.find((s) => s.name === 'Schwellen')!
    expect(schwellen.rows).toHaveLength(4)            // Kopf + u1/u2/u3
    expect(schwellen.rows[0]).toHaveLength(4)         // Schwelle, Netto/Mon, Netto/Jahr, Brutto/Jahr
    const privat = sheets.find((s) => s.name === 'Privat')!
    const kvRow = privat.rows.find((r) => r[0]?.value === 'KV/PV')
    expect(kvRow).toBeTruthy()
    expect(kvRow![1]?.type).toBe(Number)             // Betraege als echte Zahlen (nicht Text)
  })

  it('respektiert scope; Sonderzeichen-Name unescaped als Zellwert (kein CSV-Escaping noetig)', () => {
    const firmNames = (sc: 'active' | 'all') =>
      buildBreakevenXlsxSheets(input(), OPTS({ scope: sc })).find((s) => s.name === 'Firmenkosten')!.rows.slice(1).map((r) => r[0]?.value)
    expect(firmNames('active')).not.toContain('Hack;Tool="x"')
    expect(firmNames('all')).toContain('Hack;Tool="x"') // roher Wert, .xlsx-Zelle (type String) -> keine Formel/Injection
  })

  it('Betraege mit Cents bleiben erhalten (keine Ganz-Euro-Rundung), Mon*12 konsistent', () => {
    const privat = buildBreakevenXlsxSheets(input()).find((s) => s.name === 'Privat')!
    const miete = privat.rows.find((r) => r[0]?.value === 'Miete')!
    expect(miete[1]?.value).toBe(1234.56)        // Mon: Cents erhalten (nicht 1235)
    expect(miete[2]?.value).toBe(1234.56 * 12)   // Jahr = Mon*12 konsistent (14814,72)
  })
})
