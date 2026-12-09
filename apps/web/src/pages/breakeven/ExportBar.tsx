import { useRef, useState } from 'react'
import { useFirmCostsQuery, usePrivCostsQuery, useBreakevenSettingQuery } from '@/lib/api/breakeven'
import { useCompanyProfileQuery } from '@/lib/api/companyProfile'
import { downloadCsv, downloadHtml, downloadMarkdown } from '@/lib/csv'
import type { YearKey } from '@/lib/breakeven/engine'
import { computeBreakeven } from './breakevenView'
import { buildBreakevenCsv, buildBreakevenPrintHtml, buildBreakevenMarkdown, buildStatusText, buildKostenAuditCsv, buildPrivCsv, buildKostenAuditHtml, buildPrivHtml, buildBreakevenXlsxSheets, DEFAULT_EXPORT_OPTIONS, type ExportInput, type ExportOptions } from './breakevenExport'
import { usePersistedState } from './usePersistedState'
import HoverButton from './HoverButton'
import PrinterIcon from './PrinterIcon'
import { FileText } from 'lucide-react'

const isExportOpts = (v: unknown): v is ExportOptions => {
  if (typeof v !== 'object' || v === null) return false
  const o = v as Record<string, unknown>
  return (o.scope === 'active' || o.scope === 'all') && (o.period === 'monat' || o.period === 'jahr' || o.period === 'beides') && (o.mode === 'netto' || o.mode === 'brutto')
}

// Segmented-Control-Stil fuers Optionen-Modal (aktiv = Brand-Akzent).
const seg = (active: boolean): React.CSSProperties => ({
  padding: '5px 12px', fontSize: 12, fontWeight: active ? 700 : 500, cursor: 'pointer',
  border: `1px solid ${active ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
  background: active ? 'var(--color-primary-500)' : 'var(--color-surface)',
  color: active ? 'var(--color-cta-fg)' : 'var(--color-text-muted)', borderRadius: 'var(--radius-sm)',
})

// Export-Icon-Gruppe des aktuellen nativen Stands (byte-treu expgrp): CSV-Download, Druck/PDF,
// Status-Copy (Textvorschau zum Einfuegen in Claude) und Reset (Kostenlisten auf Startwerte).
// CSV/PDF/Status sind rein client-seitig aus derselben Projektion wie das Schwellen-Display
// (computeBreakeven) - ein konsistenter Stand; Reset laeuft serverseitig + Re-Seed.

const btn: React.CSSProperties = {
  padding: '6px 12px', fontSize: 12, borderRadius: 'var(--radius-md)', cursor: 'pointer',
  border: '1px solid var(--color-border-strong)', background: 'var(--color-surface-raised)', color: 'var(--color-text-primary)',
}
// Hover: deutlicher Brand-Akzent (Rahmen + leichter Fond), damit die Klickbarkeit sichtbar ist.
// border als volles Shorthand (NICHT borderColor) - sonst mischt React Shorthand+Non-Shorthand
// fuer dieselbe Eigenschaft und warnt (Styling-Bug-Risiko beim Un-Hover).
const btnHover: React.CSSProperties = {
  background: 'var(--color-primary-50)', border: '1px solid var(--color-primary-500)', color: 'var(--color-accent-text)',
}
// S5b: auswaehlbare Export-Dokumente fuers Multi-Select-Modal. 'download' = Datei (Blob, batchbar),
// 'print' = Druck-Fenster (window.open). EINE Liste -> Checkboxen + ein zentraler "Export"-Button.
type DocKind = 'download' | 'print'
interface ExportDoc { id: string; label: string; kind: DocKind }
const EXPORT_DOCS: ReadonlyArray<ExportDoc> = [
  { id: 'gesamt-pdf', label: 'Gesamtdokument · PDF (drucken)', kind: 'print' },
  { id: 'gesamt-csv', label: 'Gesamtdokument · CSV', kind: 'download' },
  { id: 'gesamt-xlsx', label: 'Gesamtdokument · Excel (.xlsx)', kind: 'download' },
  { id: 'gesamt-html', label: 'Gesamtdokument · HTML', kind: 'download' },
  { id: 'gesamt-md', label: 'Gesamtdokument · Markdown (.md, für LLMs)', kind: 'download' },
  { id: 'audit-csv', label: 'Kosten-Audit · CSV', kind: 'download' },
  { id: 'audit-pdf', label: 'Kosten-Audit · PDF (drucken)', kind: 'print' },
  { id: 'priv-csv', label: 'Privat-Fixkosten · CSV', kind: 'download' },
  { id: 'priv-pdf', label: 'Privat-Fixkosten · PDF (drucken)', kind: 'print' },
]

export default function ExportBar({ year, jumpPct }: { year: YearKey; jumpPct: number }) {
  const firmQ = useFirmCostsQuery()
  const privQ = usePrivCostsQuery()
  const settingQ = useBreakevenSettingQuery()
  const profileQ = useCompanyProfileQuery()
  // Text-Export-Overlay: null = zu, sonst der angezeigte Text (byte-treu ovl/ovlText).
  const [statusText, setStatusText] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)
  const taRef = useRef<HTMLTextAreaElement>(null)
  // E2: persistierte Druck-/Export-Optionen (Umfang/Periode/Umsatz) - CSV+PDF nutzen sie.
  const [exportOpts, setExportOpts] = usePersistedState<ExportOptions>('exportOpts', DEFAULT_EXPORT_OPTIONS, isExportOpts)
  const [optsOpen, setOptsOpen] = useState(false)
  // Funktionaler Update (prev), NICHT { ...exportOpts } aus der Closure - sonst gewinnt bei mehreren
  // Options-Klicks im selben Tick der letzte (Stale-Closure); so akkumulieren alle Aenderungen sauber.
  const setOpt = <K extends keyof ExportOptions>(k: K, v: ExportOptions[K]) => setExportOpts((prev) => ({ ...prev, [k]: v }))

  // Export/Status erst freigeben, wenn ALLE Quellen sauber geladen sind - inkl. company_profile
  // (Hebesatz/GewSt). Bei profile-Fehler NICHT mit Fallback-Params exportieren (sonst still
  // zu niedrige Schwellen), konsistent zum Fehler-State im Schwellen-Display.
  const ready =
    !!firmQ.data && !!privQ.data && !!settingQ.data &&
    !firmQ.isError && !privQ.isError && !settingQ.isError &&
    !profileQ.isLoading && !profileQ.isError

  const buildInput = (): ExportInput | null => {
    if (!firmQ.data || !privQ.data || !settingQ.data) return null
    const setting = settingQ.data
    const computed = computeBreakeven(firmQ.data.items, privQ.data.items, setting, profileQ.data?.profile, year)
    // F1: jumpPct kommt als Prop aus index.tsx (geliftete EINE Wahrheit, dieselbe Instanz wie der
    // FirmCostList-Slider) - so druckt der Export exakt die Kostenspruenge, die der Nutzer sieht, auch
    // wenn localStorage blockiert ist (kein Re-Read-Seitenkanal mehr).
    return { firm: firmQ.data.items, priv: privQ.data.items, setting, computed, year, jumpPct }
  }

  // S5b: ausgewaehlte Dokumente (Mehrfachauswahl). Ein "Export"-Button generiert alle. Default: das
  // Gesamtdokument als PDF.
  const [selectedDocs, setSelectedDocs] = useState<Set<string>>(() => new Set(['gesamt-pdf']))
  const toggleDoc = (id: string) => setSelectedDocs((prev) => {
    const next = new Set(prev)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    return next
  })

  // window.open MUSS synchron im Click-Handler stehen (User-Gesture) - Praezedenz Invoice-Print.
  // EINE Wahrheit fuers Druck-Fenster (Gesamtdokument UND Sektions-PDFs).
  const printHtml = (html: string) => {
    const w = window.open('', '_blank')
    if (!w) return // Popup geblockt - nutzer-initiiert, kein stiller Fehlerpfad
    w.document.write(html)
    w.document.close()
    w.focus()
    w.print()
  }

  // Druck-Dokument SYNCHRON erzeugen (window.open). MUSS vor jedem await laufen, sonst ist die
  // Klick-Geste abgelaufen und der Browser blockiert das Popup (Codex-P2).
  const printDoc = (id: string, input: ExportInput) => {
    if (id === 'gesamt-pdf') printHtml(buildBreakevenPrintHtml(input, exportOpts))
    else if (id === 'audit-pdf') printHtml(buildKostenAuditHtml(input, exportOpts))
    else if (id === 'priv-pdf') printHtml(buildPrivHtml(input, exportOpts))
  }

  // Download-Dokument erzeugen. .xlsx laedt write-excel-file LAZY (async). Gleiche Projektion wie das
  // Schwellen-Display (computeBreakeven) -> ein konsistenter Stand. Respektiert die Export-Optionen.
  const downloadDoc = async (id: string, input: ExportInput) => {
    const sc = exportOpts.scope
    switch (id) {
      case 'gesamt-csv': downloadCsv(`break-even-20${year}-${sc}.csv`, buildBreakevenCsv(input, exportOpts)); break
      case 'gesamt-html': downloadHtml(`break-even-20${year}-${sc}.html`, buildBreakevenPrintHtml(input, exportOpts)); break
      case 'gesamt-md': downloadMarkdown(`break-even-20${year}-${sc}.md`, buildBreakevenMarkdown(input, exportOpts)); break
      case 'gesamt-xlsx': {
        const sheets = buildBreakevenXlsxSheets(input, exportOpts)
        const { default: writeXlsxFile } = await import('write-excel-file/browser')
        await writeXlsxFile(sheets.map((s) => ({ data: s.rows, sheet: s.name }))).toFile(`break-even-20${year}-${sc}.xlsx`)
        break
      }
      case 'audit-csv': downloadCsv(`break-even-kosten-audit-20${year}-${sc}.csv`, buildKostenAuditCsv(input, exportOpts)); break
      case 'priv-csv': downloadCsv(`break-even-privat-fixkosten-20${year}-${sc}.csv`, buildPrivCsv(input, exportOpts)); break
    }
  }

  // "Export"-Button: ALLE ausgewaehlten Dokumente erzeugen. Druck-Fenster ZUERST + synchron (Geste
  // frisch), dann die Downloads (xlsx ist async). Bei mehreren PDFs oeffnet der Browser nur das erste
  // zuverlaessig (Popup-Limit), daher der Hinweis im Modal.
  const onExport = async () => {
    const input = buildInput()
    if (!input) return
    const sel = EXPORT_DOCS.filter((d) => selectedDocs.has(d.id))
    for (const d of sel) if (d.kind === 'print') printDoc(d.id, input)
    for (const d of sel) if (d.kind === 'download') await downloadDoc(d.id, input)
    setOptsOpen(false)
  }

  const onStatus = () => {
    const input = buildInput()
    if (!input) return
    setCopied(false)
    setStatusText(buildStatusText(input))
  }

  // Copy mit Fallback (byte-treu copyStatus): zuerst Textarea markieren (damit der Nutzer im
  // Zweifel manuell Strg+C druecken kann), dann navigator.clipboard; scheitert die (HTTP/
  // Permissions/Browser-Denial), execCommand('copy') als Fallback. Nur bei Erfolg "✓ Kopiert".
  const onCopy = async () => {
    if (statusText == null) return
    const ta = taRef.current
    if (ta) { ta.focus(); ta.select() }
    let ok = false
    try { await navigator.clipboard.writeText(statusText); ok = true } catch { /* Fallback unten */ }
    if (!ok && ta) { try { ok = document.execCommand('copy') } catch { /* aufgeben - Text bleibt markiert */ } }
    setCopied(ok)
  }

  return (
    <>
      {/* Kompakte Leiste (Owner: "wirklich sehr gross"): die einzelnen Format-Buttons (CSV/PDF/HTML/
          Excel) sind ins Export-Modal gewandert - oben bleiben der Export-Einstieg und der Text-Export
          (alle Werte als Text zum Kopieren). Der fruehere Reset auf Demo-Startwerte ist entfernt: die
          Listen sind jetzt echte Produktivdaten, ein Re-Seed der veralteten Defaults waere nur Risiko. */}
      <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
        <HoverButton type="button" style={btn} hoverStyle={btnHover} onClick={() => setOptsOpen(true)}
          title="Exportieren / Drucken (CSV · Excel · PDF · HTML · Markdown) - mit Optionen für Umfang, Periode und Netto/Brutto">
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
            {/* Drucker-Icon (Fachregel statt Zahnrad) - gemeinsame PrinterIcon-Komponente (EINE
                Wahrheit, auch in MonthMatrix + TableExportMenu); currentColor folgt der Button-Textfarbe.
                Einheitliches "Export / Drucken"-Wording ueber alle Steuerungen (G2, Fachregel A:
                gleicher Trigger, Gesamt behaelt dahinter das reiche Optionen-Modal). */}
            <PrinterIcon /> Export / Drucken
          </span></HoverButton>
        {/* Frueher "Status" (Name suggerierte faelschlich eine Zustandsanzeige) - jetzt ehrlich als
            Text-Export beschriftet: oeffnet alle Werte als Text zum Kopieren (z.B. fuer einen KI-Chat). */}
        <HoverButton type="button" style={btn} hoverStyle={btnHover} disabled={!ready} onClick={onStatus} title="Alle Werte als Text öffnen - zum Kopieren, z.B. zum Einfügen in einen KI-Chat">
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
            <FileText size={14} aria-hidden /> Als Text kopieren
          </span></HoverButton>
      </div>

      {optsOpen && (
        <div role="dialog" aria-label="Druck-Optionen" onClick={() => setOptsOpen(false)}
          style={{ position: 'fixed', inset: 0, background: 'var(--color-overlay-scrim)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000, padding: 20 }}>
          <div onClick={(e) => e.stopPropagation()}
            style={{ background: 'var(--color-surface)', color: 'var(--color-text-primary)', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', maxWidth: 440, width: '100%', padding: 20, boxShadow: '0 8px 32px rgba(0,0,0,0.18)' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
              <h3 style={{ margin: 0, fontSize: 15, fontWeight: 700 }}>Druck- &amp; Export-Optionen</h3>
              <button type="button" onClick={() => setOptsOpen(false)} aria-label="Schließen"
                style={{ border: 'none', background: 'none', cursor: 'pointer', fontSize: 18, color: 'var(--color-text-muted)' }}>✕</button>
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <div>
                <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--color-text-muted)', marginBottom: 5 }}>Umfang</div>
                <div style={{ display: 'flex', gap: 6 }}>
                  <button type="button" style={seg(exportOpts.scope === 'active')} onClick={() => setOpt('scope', 'active')}>Nur aktive</button>
                  <button type="button" style={seg(exportOpts.scope === 'all')} onClick={() => setOpt('scope', 'all')}>Alle (inkl. gekündigte)</button>
                </div>
              </div>
              <div>
                <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--color-text-muted)', marginBottom: 5 }}>Periode</div>
                <div style={{ display: 'flex', gap: 6 }}>
                  <button type="button" style={seg(exportOpts.period === 'monat')} onClick={() => setOpt('period', 'monat')}>Monatlich</button>
                  <button type="button" style={seg(exportOpts.period === 'jahr')} onClick={() => setOpt('period', 'jahr')}>Jährlich</button>
                  <button type="button" style={seg(exportOpts.period === 'beides')} onClick={() => setOpt('period', 'beides')}>Beides (Mon + Jahr)</button>
                </div>
              </div>
              <div>
                <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--color-text-muted)', marginBottom: 5 }}>Umsatz-Anzeige</div>
                <div style={{ display: 'flex', gap: 6 }}>
                  <button type="button" style={seg(exportOpts.mode === 'netto')} onClick={() => setOpt('mode', 'netto')}>Netto</button>
                  <button type="button" style={seg(exportOpts.mode === 'brutto')} onClick={() => setOpt('mode', 'brutto')}>Brutto</button>
                </div>
              </div>
              {/* S5b: Mehrfachauswahl - welche Dokumente exportiert werden, dann unten EIN "Export"-Button. */}
              <div>
                <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--color-text-muted)', marginBottom: 5 }}>Dokumente auswählen (mehrere möglich)</div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 2, maxHeight: 210, overflowY: 'auto', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-sm)', padding: '6px 8px' }}>
                  {EXPORT_DOCS.map((d) => (
                    <label key={d.id} style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12.5, color: 'var(--color-text-primary)', cursor: 'pointer', padding: '2px 0' }}>
                      <input type="checkbox" checked={selectedDocs.has(d.id)} onChange={() => toggleDoc(d.id)} />
                      {d.label}
                    </label>
                  ))}
                </div>
                <div style={{ fontSize: 10.5, color: 'var(--color-text-muted)', marginTop: 4 }}>
                  Druck-Dokumente (PDF) öffnen je ein Druck-Fenster; bei mehreren PDFs auf einmal öffnet der Browser nur das erste.
                </div>
              </div>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, marginTop: 18 }}>
              <span style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>{selectedDocs.size} ausgewählt</span>
              <HoverButton type="button"
                style={{ padding: '7px 18px', fontSize: 13, fontWeight: 700, borderRadius: 'var(--radius-md)', cursor: 'pointer',
                  border: '1px solid var(--color-primary-500)',
                  background: (ready && selectedDocs.size > 0) ? 'var(--color-primary-500)' : 'var(--color-surface-raised)',
                  color: (ready && selectedDocs.size > 0) ? 'var(--color-cta-fg)' : 'var(--color-text-muted)' }}
                hoverStyle={{ filter: 'brightness(1.08)' }} disabled={!ready || selectedDocs.size === 0} onClick={onExport}>
                Export{selectedDocs.size > 0 ? ` (${selectedDocs.size})` : ''}
              </HoverButton>
            </div>
          </div>
        </div>
      )}

      {statusText != null && (
        <div role="dialog" aria-label="Werte als Text" onClick={() => setStatusText(null)}
          style={{ position: 'fixed', inset: 0, background: 'var(--color-overlay-scrim)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000, padding: 20 }}>
          <div onClick={(e) => e.stopPropagation()}
            style={{ background: 'var(--color-surface)', color: 'var(--color-text-primary)', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', maxWidth: 640, width: '100%', maxHeight: '82vh', display: 'flex', flexDirection: 'column', padding: 18, boxShadow: '0 8px 32px rgba(0,0,0,0.18)' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
              <h3 style={{ margin: 0, fontSize: 15, fontWeight: 700 }}>Alle Werte als Text (zum Kopieren)</h3>
              <button type="button" onClick={() => setStatusText(null)} aria-label="Schließen"
                style={{ border: 'none', background: 'none', cursor: 'pointer', fontSize: 18, color: 'var(--color-text-muted)' }}>✕</button>
            </div>
            <textarea ref={taRef} readOnly value={statusText} aria-label="Alle Werte als Text"
              style={{ flex: 1, minHeight: 300, fontFamily: 'var(--font-mono, monospace)', fontSize: 12, lineHeight: 1.5, padding: 10, borderRadius: 'var(--radius-sm)', border: '1px solid var(--color-border)', background: 'var(--color-surface-muted, var(--color-surface))', color: 'var(--color-text-primary)', resize: 'vertical' }}
              onFocus={(e) => e.currentTarget.select()} />
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, marginTop: 10 }}>
              <HoverButton type="button" style={btn} hoverStyle={btnHover} onClick={onCopy}>{copied ? '✓ Kopiert' : 'In Zwischenablage kopieren'}</HoverButton>
            </div>
          </div>
        </div>
      )}
    </>
  )
}
