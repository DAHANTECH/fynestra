import { useState, useRef, useEffect } from 'react'
import { ChevronDown } from 'lucide-react'
import {
  useFirmCostsQuery, usePrivCostsQuery, useBreakevenSettingQuery,
} from '@/lib/api/breakeven'
import { useCompanyProfileQuery } from '@/lib/api/companyProfile'
import type { YearKey } from '@/lib/breakeven/engine'
import { computeBreakeven } from './breakevenView'
import {
  buildFirmCsv, buildFirmHtml, buildPrivCsv, buildPrivHtml, buildKostenAuditCsv, buildKostenAuditHtml,
  buildBreakevenXlsxSheets, type ExportInput,
} from './breakevenExport'
import { downloadCsv } from '@/lib/csv'
import PrinterIcon from './PrinterIcon'

// Wiederverwendbares Export-Dropdown fuer EINE Tabelle (Firma / Privat / Kosten-Audit) - CSV / Excel /
// PDF. Eine Wahrheit fuer das Export-Menue (frueher nur im Kosten-Audit inline). Holt dieselben
// gecachten Queries wie die Listen (kein Extra-Fetch) + computeBreakeven und ruft je table-Art die
// passenden Builder aus breakevenExport. Die .xlsx-Bibliothek wird LAZY geladen (kein Bundle-Aufschlag).

type TableKind = 'firm' | 'priv' | 'audit'

// Pro Tabelle: das passende XLSX-Blatt (Name in buildBreakevenXlsxSheets), der Datei-Basisname und die
// CSV-/PDF-Builder. So bleibt der Dropdown-Code generisch.
const CFG: Record<TableKind, {
  sheet: string; file: string
  csv: (input: ExportInput) => string
  html: (input: ExportInput) => string
}> = {
  firm: { sheet: 'Firmenkosten', file: 'firmenkosten', csv: buildFirmCsv, html: buildFirmHtml },
  priv: { sheet: 'Privat', file: 'privatkosten', csv: buildPrivCsv, html: buildPrivHtml },
  audit: { sheet: 'Kosten-Audit', file: 'kosten-audit', csv: buildKostenAuditCsv, html: buildKostenAuditHtml },
}

export default function TableExportMenu({ table, year, jumpPct = 40 }: { table: TableKind; year: YearKey; jumpPct?: number }) {
  const [open, setOpen] = useState(false)
  const menuRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const h = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', h)
    return () => document.removeEventListener('mousedown', h)
  }, [open])

  const firmQ = useFirmCostsQuery()
  const privQ = usePrivCostsQuery()
  const settingQ = useBreakevenSettingQuery()
  const profileQ = useCompanyProfileQuery()

  // Erst rendern, wenn die Daten da sind (gecacht von den Listen -> sofort). Sonst kein toter Button.
  if (!firmQ.data || !privQ.data || !settingQ.data || profileQ.isLoading) return null

  const cfg = CFG[table]
  const firm = firmQ.data.items
  const priv = privQ.data.items
  const setting = settingQ.data
  const computed = computeBreakeven(firm, priv, setting, profileQ.data?.profile, year)
  const input: ExportInput = { firm, priv, setting, computed, year, jumpPct }
  const fileBase = `break-even-${cfg.file}-20${year}`

  const onCsv = () => { downloadCsv(`${fileBase}.csv`, cfg.csv(input)); setOpen(false) }

  const onXlsx = async () => {
    const sheets = buildBreakevenXlsxSheets(input)
    const sheet = sheets.find((s) => s.name === cfg.sheet)
    if (!sheet) return
    const { default: writeXlsxFile } = await import('write-excel-file/browser')
    await writeXlsxFile([{ data: sheet.rows, sheet: sheet.name }]).toFile(`${fileBase}.xlsx`)
    setOpen(false)
  }

  const onPdf = () => {
    const w = window.open('', '_blank')
    if (!w) return
    w.document.write(cfg.html(input))
    w.document.close()
    w.focus()
    w.print()
    setOpen(false)
  }

  return (
    <div ref={menuRef} style={{ position: 'relative' }}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="menu"
        aria-expanded={open}
        title="Diese Tabelle exportieren / drucken"
        style={{
          display: 'inline-flex', alignItems: 'center', gap: 6,
          padding: '6px 12px', fontSize: 12, fontWeight: 600, cursor: 'pointer',
          border: '1px solid var(--color-border-strong)', borderRadius: 'var(--radius-md)',
          background: 'var(--color-surface-raised)', color: 'var(--color-text-primary)',
        }}
      >
        {/* Einheitliches "Export / Drucken"-Wording + Drucker-Icon ueber alle Steuerungen (G2,
            Fachregel A); gemeinsame PrinterIcon-Komponente wie ExportBar/MonthMatrix. */}
        <PrinterIcon /> Export / Drucken
        <ChevronDown size={13} aria-hidden />
      </button>
      {open && (
        <div
          role="menu"
          style={{
            position: 'absolute', top: 'calc(100% + 4px)', right: 0, zIndex: 20,
            background: 'var(--color-surface)', border: '1px solid var(--color-border)',
            borderRadius: 'var(--radius-md)', boxShadow: 'var(--shadow-card)', padding: 4, minWidth: 160,
          }}
        >
          {([
            { label: 'CSV', onClick: onCsv, print: false },
            { label: 'Excel (.xlsx)', onClick: onXlsx, print: false },
            // Ein ehrliches Print-Item: der Browser-Druckdialog erzeugt ein PDF ODER druckt auf Papier
            // (beides window.print()) - daher EIN Eintrag "PDF / Drucken" mit Drucker-Icon, kein
            // redundanter Doppel-Eintrag (anti-slop). Wording konsistent zur "Export / Drucken"-Steuerung.
            { label: 'PDF / Drucken', onClick: onPdf, print: true },
          ] as const).map((item) => (
            <button
              key={item.label}
              type="button"
              role="menuitem"
              onClick={item.onClick}
              onMouseEnter={(e) => { e.currentTarget.style.background = 'var(--color-surface-raised)' }}
              onMouseLeave={(e) => { e.currentTarget.style.background = 'none' }}
              style={{
                display: 'flex', alignItems: 'center', gap: 7, width: '100%', textAlign: 'left', padding: '7px 10px',
                fontSize: 12.5, border: 0, background: 'none', cursor: 'pointer',
                color: 'var(--color-text-primary)', borderRadius: 'var(--radius-sm)',
              }}
            >
              {item.print && <PrinterIcon />}
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
