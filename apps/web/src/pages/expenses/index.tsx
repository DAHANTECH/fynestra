import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useVirtualizer } from '@tanstack/react-virtual'
import { useSearchParams } from 'react-router-dom'
import { createColumnHelper, flexRender, getCoreRowModel, getSortedRowModel, useReactTable, type ColumnDef } from '@tanstack/react-table'
import { Plus, Pencil, Trash2, Download, Printer, UploadCloud, Table2, BarChart2, ToggleLeft, ToggleRight, X, Search, SlidersHorizontal } from 'lucide-react'
import { Toast, mkToast, type ToastMsg } from '@/components/ui/Toast'
import { PageContainer } from '@/components/layout/PageContainer'
// DataTable wird in anderen Modulen genutzt; VirtualVendorTable ersetzt es hier fuer Performance.
import { VendorDetail } from '@/features/vendors/VendorDetail'
import { VendorForm } from '@/features/vendors/VendorForm'
import { VendorCostSummary } from '@/features/vendors/VendorCostSummary'
import { VendorCategoryChart } from '@/features/vendors/VendorCategoryChart'
import { buildVendorCsv, downloadCsv } from '@/features/vendors/vendorCsv'
import { InlineNumberCell, InlineSelectCell } from '@/features/vendors/InlineCell'
import { VendorImport } from '@/features/vendors/VendorImport'
import { useVendorsQuery, useUpdateVendor, useDeleteVendor } from '@/lib/api/vendors'
import { useCategoriesQuery } from '@/lib/api/categories'
import { useAppStore } from '@/app/store/appStore'
import { ApiError } from '@/lib/api/client'
import { useDismissableLayer } from '@/lib/useDismissableLayer'
import type { VendorRow, VendorWrite, VendorStatus, VendorRhythm, CostType } from '@/lib/api/types'
import {
  sumCosts, filterVendors,
  type Bereich, type VendorFilterState,
} from '@/features/vendors/vendorMath'

// VendorRow -> VendorWrite (Archivieren = Vollupdate mit geaendertem Status).
function rowToWrite(v: VendorRow): VendorWrite {
  return {
    name: v.name, category_id: v.category_id, status: v.status, rhythm: v.rhythm,
    price_netto: v.price_netto, biz_share: v.biz_share,
    email: v.email, ust_idnr: v.ust_idnr, iban: v.iban,
    strasse: v.strasse, plz: v.plz, ort: v.ort, land: v.land,
    notes: v.notes, url: v.url, ausgaben_typ: v.ausgaben_typ,
  }
}

type FormTarget = null | 'create' | VendorRow

const STATUS_STYLE: Record<VendorStatus, { bg: string; color: string; label: string }> = {
  active:    { bg: 'var(--status-active-bg)',    color: 'var(--status-active-fg)',    label: 'Aktiv' },
  cancelled: { bg: 'var(--color-surface-raised)', color: 'var(--color-text-muted)',   label: 'Inaktiv' },
  paused:    { bg: 'var(--color-surface-raised)', color: 'var(--color-text-muted)',   label: 'Inaktiv' },
}
const RHYTHM_LABEL: Record<VendorRhythm, string> = {
  monthly: 'monatlich', yearly: 'jährlich', biannual: 'halbjährlich', onetime: 'einmalig',
}
const COST_TYPE_LABEL: Record<CostType, string> = {
  BETRIEBSAUSG: 'Betrieb', PRIVATAUSG: 'Privat', GEMISCHT: 'Gemischt',
}

type StatusFilter = 'active' | 'all' | 'cancelled'
type CostGroupId =
  | 'software'
  | 'marketing'
  | 'admin'
  | 'beratung'
  | 'logistik'
  | 'waren'
  | 'steuern'
  | 'finanzen'
  | 'buero'
  | 'privat'
  | 'sonstiges'
  | 'uncategorized'

const COST_GROUPS: { id: CostGroupId; label: string; short: string }[] = [
  { id: 'software', label: 'Software, KI & Web', short: 'Software' },
  { id: 'marketing', label: 'Marketing & Vertrieb', short: 'Marketing' },
  { id: 'admin', label: 'Buchhaltung & Verwaltung', short: 'Verwaltung' },
  { id: 'beratung', label: 'Beratung & Fremdleistungen', short: 'Beratung' },
  { id: 'logistik', label: 'Logistik & Versand', short: 'Logistik' },
  { id: 'waren', label: 'Waren & Material', short: 'Waren' },
  { id: 'steuern', label: 'Steuern & Abgaben', short: 'Steuern' },
  { id: 'finanzen', label: 'Versicherung & Finanzen', short: 'Finanzen' },
  { id: 'buero', label: 'Büro, Betrieb & Geräte', short: 'Büro' },
  { id: 'privat', label: 'Privat / gemischt', short: 'Privat' },
  { id: 'sonstiges', label: 'Sonstiges', short: 'Sonstiges' },
  { id: 'uncategorized', label: 'Nicht zugeordnet', short: 'Offen' },
]

function statusSetForFilter(filter: StatusFilter): Set<VendorStatus> {
  if (filter === 'all') return new Set()
  if (filter === 'cancelled') return new Set(['cancelled', 'paused'])
  return new Set([filter])
}

function statusFilterFromUrl(status: string | null): StatusFilter {
  if (status === 'paused' || status === 'cancelled') return 'cancelled'
  return status === 'active' ? 'active' : 'active'
}

function categoryGroupFor(categoryName?: string | null, costType?: string | null): CostGroupId {
  if (!categoryName) return 'uncategorized'
  const name = categoryName.toLowerCase()
  if (costType === 'PRIVATAUSG' || name.includes('privat')) return 'privat'
  if (/(ki|tool|crm|e-mail|email|website|hosting|plugin|cloud|geräte)/.test(name)) return 'software'
  if (/(marketing|sm|social|vertrieb|design)/.test(name)) return 'marketing'
  if (/(buchhaltung|admin|steuerberatung)/.test(name)) return 'admin'
  if (/(freelancer|beratung|dienstleistung)/.test(name)) return 'beratung'
  if (/(logistik|versand|verpackung)/.test(name)) return 'logistik'
  if (/(lieferant|einkauf|material|ware)/.test(name)) return 'waren'
  if (/(steuer|abgabe|ust|umsatzsteuer)/.test(name)) return 'steuern'
  if (/(versicherung|bank|gebühr|finanz)/.test(name)) return 'finanzen'
  if (/(büro|betrieb|zubehör|it)/.test(name)) return 'buero'
  return 'sonstiges'
}

function costGroupMeta(id: CostGroupId) {
  return COST_GROUPS.find(g => g.id === id) ?? COST_GROUPS[COST_GROUPS.length - 1]
}

function fmt(n: number) {
  return n.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €'
}

const col = createColumnHelper<VendorRow>()

// Schlanke Filter-Checkbox fuer die Steuerzeile (Nur betrieblich / Nur privat / Inaktive).
function FilterCheckbox({ label, checked, onChange }: { label: string; checked: boolean; onChange: () => void }) {
  return (
    <label className="flex items-center gap-2 no-print" style={{ cursor: 'pointer', fontSize: 13, color: 'var(--color-text-secondary)', userSelect: 'none', whiteSpace: 'nowrap' }}>
      <input type="checkbox" checked={checked} onChange={onChange}
        style={{ cursor: 'pointer', width: 15, height: 15, accentColor: 'var(--color-primary-600)' }} />
      {label}
    </label>
  )
}

// Minimalistischer Toggle-Switch: kleines Lucide-Icon + Text. Dezent, passt ins Gesamtbild.
function StatusToggleButton({
  isActive, onToggle,
}: {
  isActive: boolean
  onToggle: () => Promise<unknown>
}) {
  const [saving, setSaving] = useState(false)
  async function handleClick(e: React.MouseEvent) {
    e.preventDefault()
    e.stopPropagation()
    setSaving(true)
    try {
      await onToggle()
    }
    finally { setSaving(false) }
  }
  const Icon = isActive ? ToggleRight : ToggleLeft
  return (
    <button type="button" onClick={handleClick as any} disabled={saving}
      title={isActive ? 'Klicken zum Deaktivieren' : 'Klicken zum Aktivieren'}
      aria-pressed={isActive}
      style={{
        display: 'inline-flex', alignItems: 'center', gap: 4,
        background: isActive ? 'var(--status-active-bg)' : 'var(--color-surface-raised)',
        border: `1px solid ${isActive ? 'color-mix(in srgb, var(--status-active-fg) 35%, transparent)' : 'var(--color-border)'}`,
        borderRadius: 999, padding: '1px 7px 1px 5px',
        cursor: 'pointer', fontFamily: 'inherit',
        color: isActive ? 'var(--status-active-fg)' : 'var(--color-text-muted)',
        opacity: saving ? 0.5 : 1, fontSize: 11, fontWeight: 600, whiteSpace: 'nowrap',
      }}>
      <Icon size={13} strokeWidth={2.2} />
      {isActive ? 'Aktiv' : 'Inaktiv'}
    </button>
  )
}

// Virtualisierte Tabelle fuer den Ausgaben-Bereich.
// Rendert nur sichtbare Zeilen - loest das Performance-Problem bei 535+ Posten.
// Eigene Komponente statt DataTable, damit DataTable.tsx generisch bleibt.
function VirtualVendorTable({ rows, columns }: { rows: VendorRow[]; columns: ColumnDef<VendorRow, any>[] }) {
  const parentRef = useRef<HTMLDivElement>(null)
  // Druck-Modus: alle Zeilen rendern statt nur die virtualisierten.
  const [isPrinting, setIsPrinting] = useState(false)
  useEffect(() => {
    const before = () => setIsPrinting(true)
    const after  = () => setIsPrinting(false)
    window.addEventListener('beforeprint', before)
    window.addEventListener('afterprint', after)
    return () => { window.removeEventListener('beforeprint', before); window.removeEventListener('afterprint', after) }
  }, [])
  const table = useReactTable({
    data: rows,
    columns,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    columnResizeMode: 'onEnd',
    enableColumnResizing: true,
  })
  const { rows: tableRows } = table.getRowModel()

  const virtualizer = useVirtualizer({
    count: tableRows.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => 44,
    overscan: 10,
  })
  const items = virtualizer.getVirtualItems()

  // Pixelbreiten aus TanStack (ermoeglicht Drag-to-Resize); Fallback auf flex fuer unbekannte IDs
  const colWidth = (header: { id: string; getSize: () => number }) => {
    const size = header.getSize()
    return size > 0 ? `0 0 ${size}px` : (header.id === 'actions' ? '0 0 90px' : header.id === 'select' ? '0 0 40px' : '1 1 0')
  }
  // colFlex unused - replaced by colWidth above

  return (
    <div
      role="table"
      aria-rowcount={tableRows.length + 1}
      aria-label="Ausgaben-Liste"
      className="rounded-[var(--radius-card)] overflow-hidden"
      style={{ border: '1px solid var(--color-border)' }}
    >
      {/* Header */}
      <style>{`
        .sort-col:hover .sort-icon-idle { opacity: 0.6 !important; }
        .sort-col:hover { color: var(--color-text-secondary) !important; }
      `}</style>
      <div role="rowgroup">
        <div role="row" style={{ background: 'var(--color-surface-raised)', borderBottom: '1px solid var(--color-border)', display: 'flex' }}>
          {table.getHeaderGroups()[0].headers.map(header => {
            const sorted = header.column.getIsSorted()
            const canSort = header.column.getCanSort()
            const canResize = header.column.getCanResize()
            return (
              <div
                key={header.id}
                role="columnheader"
                className={canSort ? 'sort-col' : undefined}
                aria-sort={sorted === 'asc' ? 'ascending' : sorted === 'desc' ? 'descending' : 'none'}
                onClick={header.column.getToggleSortingHandler()}
                style={{
                  position: 'relative',
                  padding: '8px 12px', fontSize: 11, fontWeight: 600, color: 'var(--color-text-muted)',
                  textTransform: 'uppercase', letterSpacing: '0.05em', userSelect: 'none',
                  cursor: canSort ? 'pointer' : 'default',
                  flex: colWidth(header), minWidth: 0,
                  display: 'flex', alignItems: 'center', gap: 4,
                }}>
                {flexRender(header.column.columnDef.header, header.getContext())}
                {canSort && (
                  sorted === 'asc' ? (
                    // Aktiv aufsteigend: voller Pfeil nach oben
                    <svg width="10" height="10" viewBox="0 0 10 10" style={{ flexShrink: 0, color: 'var(--color-accent-text)' }}>
                      <path d="M5 2 L9 8 L1 8 Z" fill="currentColor" />
                    </svg>
                  ) : sorted === 'desc' ? (
                    // Aktiv absteigend: voller Pfeil nach unten
                    <svg width="10" height="10" viewBox="0 0 10 10" style={{ flexShrink: 0, color: 'var(--color-accent-text)' }}>
                      <path d="M5 8 L9 2 L1 2 Z" fill="currentColor" />
                    </svg>
                  ) : (
                    // Inaktiv: dezenter Doppelpfeil, wird beim Hover sichtbarer (via CSS)
                    <svg className="sort-icon-idle" width="10" height="10" viewBox="0 0 10 10"
                      style={{ flexShrink: 0, opacity: 0.25, transition: 'opacity 0.12s' }}>
                      <path d="M5 1 L8 4 L2 4 Z" fill="currentColor" />
                      <path d="M5 9 L8 6 L2 6 Z" fill="currentColor" />
                    </svg>
                  )
                )}
                {/* Resize-Handle */}
                {canResize && (
                  <div
                    onMouseDown={e => { e.stopPropagation(); header.getResizeHandler()(e) }}
                    onTouchStart={header.getResizeHandler()}
                    style={{
                      position: 'absolute', right: 0, top: 0, bottom: 0, width: 4,
                      cursor: 'col-resize', background: header.column.getIsResizing() ? 'var(--color-primary-500)' : 'transparent',
                      transition: 'background 0.1s',
                    }}
                    title="Spalte verschieben"
                  />
                )}
              </div>
            )
          })}
        </div>
      </div>
      {/* Body - virtualisiert (Bildschirm) / alle Zeilen beim Druck (beforeprint->isPrinting). */}
      <div role="rowgroup">
        <div
          ref={parentRef}
          className="virtual-vendor-scroll"
          style={{ height: isPrinting ? 'auto' : `min(${Math.max(tableRows.length * 44, 44)}px, calc(100vh - 300px))`, minHeight: isPrinting ? undefined : 220, overflow: isPrinting ? 'visible' : 'auto', position: 'relative' }}
        >
          <div style={{ height: isPrinting ? 'auto' : virtualizer.getTotalSize(), position: 'relative' }}>
            {(isPrinting ? tableRows.map((row, i) => ({ rowIndex: i, start: 0, tableRow: row })) : items.map(vRow => ({ rowIndex: vRow.index, start: vRow.start, tableRow: tableRows[vRow.index] }))).map(({ rowIndex, start, tableRow }) => (
              <div
                key={tableRow.id}
                role="row"
                aria-rowindex={rowIndex + 2}
                data-index={rowIndex}
                ref={isPrinting ? undefined : virtualizer.measureElement}
                style={{
                  position: isPrinting ? 'static' : 'absolute', top: 0, left: 0, right: 0,
                  transform: isPrinting ? 'none' : `translateY(${start}px)`,
                  display: 'flex', alignItems: 'center',
                  borderBottom: '1px solid var(--color-border)',
                  background: rowIndex % 2 === 0 ? 'var(--color-surface)' : 'var(--color-surface-raised)',
                  minHeight: 44,
                  // Inaktive Zeilen dezent ausgrauen
                  opacity: (tableRow.original as any).status === 'cancelled' ? 0.45 : 1,
                }}>
                {tableRow.getVisibleCells().map(cell => (
                  <div key={cell.id} role="cell"
                    style={{ padding: '6px 12px', fontSize: 13, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', flex: `0 0 ${cell.column.getSize()}px`, minWidth: 0 }}>
                    {flexRender(cell.column.columnDef.cell, cell.getContext())}
                  </div>
                ))}
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}

interface ColCtx {
  writable: boolean
  selectable: boolean
  selectionMode: boolean
  isSelected: (id: string) => boolean
  toggleRow: (id: string) => void
  toggleAllFiltered: (checked: boolean) => void
  onNameClick: (v: VendorRow) => void
  onEdit: (v: VendorRow) => void
  onArchive: (v: VendorRow) => void
  onDelete: (v: VendorRow) => void
  // Inline-Edit: sendet immer das volle VendorWrite (PUT = Vollupdate).
  onInlineUpdate: (v: VendorRow, patch: Partial<VendorWrite>) => Promise<unknown>
  categories: { id: string; name: string }[]
  onInlineStatusUpdate: (v: VendorRow, newStatus: VendorStatus) => Promise<unknown>
}
const iconBtn: React.CSSProperties = {
  background: 'none', border: 'none', cursor: 'pointer', padding: 4,
  color: 'var(--color-text-muted)', display: 'inline-flex', alignItems: 'center',
}

function makeColumns(ctx: ColCtx): ColumnDef<VendorRow, any>[] {
  const cols: ColumnDef<VendorRow, any>[] = []

  // Optionale Checkbox-Spalte fuer Bulk-Aktionen
  if (ctx.selectable) {
    cols.push(col.display({
      id: 'select', size: 40, minSize: 40, maxSize: 40,
      header: () => (
        <input type="checkbox" checked={ctx.selectionMode}
          onChange={event => ctx.toggleAllFiltered(event.currentTarget.checked)}
          aria-label="Alle sichtbaren Ausgaben markieren"
          title={ctx.selectionMode ? 'Auswahl aufheben' : 'Alle sichtbaren Ausgaben markieren'}
          style={{ cursor: 'pointer' }} />
      ),
      cell: info => ctx.selectionMode ? (
        <input type="checkbox" checked={ctx.isSelected(info.row.original.id)}
          onChange={() => ctx.toggleRow(info.row.original.id)} aria-label={`${info.row.original.name} auswählen`}
          style={{ cursor: 'pointer' }} />
      ) : null,
    }))
  }

  cols.push(col.accessor('name', {
    size: 200, minSize: 100, header: 'Name',
    cell: info => {
      const v = info.row.original
      return (
        <div className="flex items-center gap-1">
          <button onClick={() => ctx.onNameClick(v)}
            style={{ background: 'none', border: 'none', padding: 0, cursor: 'pointer',
                     color: 'var(--color-accent-text)', textDecoration: 'underline', fontSize: 13, fontWeight: 600 }}>
            {info.getValue() as string}
          </button>
          {v.has_override && (
            <span className="text-[10px] font-medium px-1 rounded"
              style={{ background: 'var(--color-primary-100)', color: 'var(--color-primary-700)' }}
              title="Preis oder Rhythmus manuell überschrieben">Override</span>
          )}
        </div>
      )
    },
  }))

  cols.push(col.accessor('category_name', {
    size: 155, minSize: 105, header: 'Kostenart',
    cell: info => {
      const v = info.row.original
      const detailLabel = (info.getValue() as string | null) ?? 'Nicht zugeordnet'
      const group = costGroupMeta(categoryGroupFor(v.category_name, v.cost_type))
      if (!ctx.writable) {
        return (
          <div style={{ minWidth: 0 }}>
            <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--color-text-primary)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{group.short}</div>
            <div style={{ fontSize: 11, color: 'var(--color-text-muted)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{detailLabel}</div>
          </div>
        )
      }
      const catOptions = [
        { value: '', label: '— keine Kategorie —' },
        ...ctx.categories.map(c => ({ value: c.id, label: c.name })),
      ]
      return (
        <InlineSelectCell
          value={v.category_id ?? ''}
          options={catOptions}
          onSave={newId => ctx.onInlineUpdate(v, { category_id: newId || null })}
          renderDisplay={() => (
            <div style={{ cursor: 'pointer', minWidth: 0 }} title={`Kategorie ändern: ${detailLabel}`}>
              <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--color-text-primary)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{group.short}</div>
              <div style={{ fontSize: 11, color: 'var(--color-text-muted)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{detailLabel}</div>
            </div>
          )}
          selectWidth={160}
          title="Kategorie ändern (klicken)"
        />
      )
    },
  }))

  cols.push(col.accessor('cost_type', {
    id: 'bereich', size: 90, minSize: 70,
    header: 'Bereich',
    cell: info => {
      const v = info.row.original
      const ct = info.getValue() as string | null
      const bereichBadge = (val: string | null) => {
        if (!val) return <span style={{ color: 'var(--color-text-muted)', fontSize: 11 }}>—</span>
        return (
          <span className="text-[10px] font-medium px-1.5 rounded"
            style={{
              background: val === 'BETRIEBSAUSG' ? 'var(--color-bereich-firma-bg)' : val === 'PRIVATAUSG' ? 'var(--color-bereich-privat-bg)' : 'var(--color-bereich-gemischt-bg)',
              color: val === 'BETRIEBSAUSG' ? 'var(--color-bereich-firma-fg)' : val === 'PRIVATAUSG' ? 'var(--color-bereich-privat-fg)' : 'var(--color-bereich-gemischt-fg)',
              cursor: ctx.writable ? 'pointer' : 'default',
            }}>
            {COST_TYPE_LABEL[val as keyof typeof COST_TYPE_LABEL] ?? val}
          </span>
        )
      }
      if (!ctx.writable) return bereichBadge(ct)
      // Editierbar: Kategorie-Dropdown gefiltert nach Bereich
      // cost_type kommt von der Kategorie -> Kategorie-Wechsel ändert den Bereich
      const bereichOpts = [
        { value: '', label: '— keine Kategorie —' },
        ...ctx.categories.map(c => ({ value: c.id, label: c.name })),
      ]
      return (
        <InlineSelectCell
          value={v.category_id ?? ''}
          options={bereichOpts}
          onSave={newId => ctx.onInlineUpdate(v, { category_id: newId || null })}
          renderDisplay={() => bereichBadge(ct)}
          selectWidth={160}
          title="Bereich ändern (über Kategorie-Auswahl)"
        />
      )
    },
  }))

  cols.push(col.accessor('status', {
    size: 105, minSize: 80, header: 'Status',
    cell: info => {
      const v = info.row.original
      const s = info.getValue() as VendorStatus
      const isActive = s === 'active'
      // Read-only: nur Badge
      if (!ctx.writable) {
        const st = STATUS_STYLE[s]
        return <span style={{ fontSize: 11, fontWeight: 600, padding: '2px 8px 2px 6px', borderRadius: 999, background: st.bg, color: st.color, display: 'inline-flex', alignItems: 'center', gap: 4 }}>
          <span style={{ width: 7, height: 7, borderRadius: '50%', background: 'currentColor', flexShrink: 0 }} />
          {st.label}
        </span>
      }
      // Omvai-Style Toggle: grüne Pill = Aktiv, graue Pill = Inaktiv.
      // Klick wechselt zwischen active/cancelled. Tooltip erklärt die Aktion.
      return (
        <StatusToggleButton
          isActive={isActive}
          onToggle={() => ctx.onInlineStatusUpdate(v, isActive ? 'cancelled' : 'active')}
        />
      )
    },
  }))

  cols.push(col.accessor('rhythm', {
    header: 'Rhythmus',
    cell: info => {
      const v = info.row.original
      const r = info.getValue() as VendorRhythm
      if (!ctx.writable) return <span>{RHYTHM_LABEL[r]}</span>
      const rhythmOptions: { value: string; label: string }[] = [
        { value: 'monthly',  label: RHYTHM_LABEL.monthly },
        { value: 'yearly',   label: RHYTHM_LABEL.yearly },
        { value: 'biannual', label: RHYTHM_LABEL.biannual },
        { value: 'onetime',  label: RHYTHM_LABEL.onetime },
      ]
      return (
        <InlineSelectCell
          value={r}
          options={rhythmOptions}
          onSave={newRhythm => ctx.onInlineUpdate(v, { rhythm: newRhythm as VendorRhythm })}
          selectWidth={110}
          title="Rhythmus ändern"
        />
      )
    },
  }))

  // Abo-Preis: zeigt price_netto + Rhythmus-Kürzel, inline-editierbar
  cols.push(col.accessor('price_netto', {
    id: 'aboPreis', size: 110, minSize: 80,
    header: () => <span title="Betrag pro Periode laut Vertragsstammdaten">Betrag</span>,
    cell: info => {
      const v = info.row.original
      const rhythmKurz: Record<string, string> = {
        monthly: '/Mon', yearly: '/Jahr', biannual: '/Halbjahr', onetime: ' einmalig',
      }
      const kuerzel = rhythmKurz[v.rhythm] ?? ''
      const displayText = `${info.getValue() as number > 0 ? fmt(info.getValue() as number) : '—'}${kuerzel}`
      if (!ctx.writable) return <span style={{ fontVariantNumeric: 'tabular-nums', fontSize: 12 }}>{displayText}</span>
      return (
        <InlineNumberCell
          displayText={displayText}
          editValue={v.price_netto}
          onSave={price => ctx.onInlineUpdate(v, { price_netto: price })}
          validate={raw => {
            const n = Number(raw)
            return Number.isNaN(n) || n < 0 ? 'Preis muss >= 0 sein.' : null
          }}
          parse={raw => Number(raw)}
          inputWidth={90}
          inputStep="0.01"
          inputMin={0}
          editLabel="Betrag (Netto)"
          title={`Betrag bearbeiten (aktuell: ${v.price_netto.toLocaleString('de-DE', { minimumFractionDigits: 2 })} €${kuerzel})`}
        />
      )
    },
  }))

  // Gezahlt/Mon: Näherung aus Ist/Jahr ÷ 12
  cols.push(col.accessor('ist_jahr_brutto', {
    id: 'gezahltMon', size: 95, minSize: 70,
    header: () => <span title="Durchschnitt pro Monat (Jahr ÷ 12)">Monat</span>,
    cell: info => {
      const n = info.getValue() as number
      return <span style={{ fontVariantNumeric: 'tabular-nums', fontSize: 12, color: n > 0 ? 'var(--color-text-muted)' : 'var(--color-text-muted)' }}>
        {n > 0 ? fmt(n / 12) : '—'}
      </span>
    },
  }))

  cols.push(col.accessor('ist_jahr_brutto', {
    id: 'istYearly', size: 105, minSize: 80,
    header: () => <span title="Tatsächlich bezahlte Beträge in diesem Jahr">Jahr</span>,
    cell: info => {
      const n = info.getValue() as number
      return <span style={{ fontVariantNumeric: 'tabular-nums', fontWeight: 600, color: n > 0 ? 'var(--color-text-primary)' : 'var(--color-text-muted)' }}>{n > 0 ? fmt(n) : '—'}</span>
    },
  }))

  if (ctx.writable) {
    cols.push(col.display({
      id: 'actions', size: 90, minSize: 90, maxSize: 90, header: 'Aktionen',
      cell: info => {
        const v = info.row.original
        return (
          <div className="flex items-center justify-end gap-0.5 no-print">
            <button type="button" style={iconBtn} title="Stammdaten bearbeiten" aria-label={`${v.name} bearbeiten`} onClick={() => ctx.onEdit(v)}><Pencil size={15} /></button>
            <button type="button" style={{ ...iconBtn, color: 'var(--color-danger)' }} title="Löschen" aria-label={`${v.name} löschen`} onClick={() => ctx.onDelete(v)}><Trash2 size={15} /></button>
          </div>
        )
      },
    }))
  }

  return cols
}

function toggleInSet<T>(set: Set<T>, val: T): Set<T> {
  const n = new Set(set)
  if (n.has(val)) n.delete(val); else n.add(val)
  return n
}

export default function SuppliersPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const { selectedYear } = useAppStore()
  const over_plan = searchParams.get('over_plan') === '1' ? 1 as const : 0 as const
  const yearParam = over_plan ? selectedYear : (parseInt(searchParams.get('year') ?? '', 10) || selectedYear)

  // Drawer-/Dialog-State (Slice 2)
  const [detail, setDetail] = useState<VendorRow | null>(null)
  const [formTarget, setFormTarget] = useState<FormTarget>(null)
  const [deleteTarget, setDeleteTarget] = useState<VendorRow | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [importOpen, setImportOpen] = useState(false)

  // Filter-/Anzeige-State (Slice 4, client-seitig).
  // Beim Mount aus der URL initialisieren, damit Dashboard-Drilldowns wie
  // /expenses?status=active oder ?category_id=X weiterhin greifen (sonst Regression).
  const [search, setSearch] = useState(() => searchParams.get('search') ?? '')
  const [selCats, setSelCats] = useState<Set<string>>(() => {
    const c = searchParams.get('category_id'); return c ? new Set([c]) : new Set()
  })
  const [selCostGroups, setSelCostGroups] = useState<Set<CostGroupId>>(new Set())
  const [selBereich, setSelBereich] = useState<Set<Bereich>>(new Set())
  const [statusFilter, setStatusFilter] = useState<StatusFilter>(() => statusFilterFromUrl(searchParams.get('status')))
  const selStatus = useMemo(() => statusSetForFilter(statusFilter), [statusFilter])
  const [statusOverrides, setStatusOverrides] = useState<Record<string, VendorStatus>>({})
  const [filterPanelOpen, setFilterPanelOpen] = useState(false)
  const filterPanelRef = useRef<HTMLDivElement>(null)
  const [toast, setToast] = useState<ToastMsg | null>(null)
  const showToast = useCallback((message: string, type: ToastMsg['type'] = 'success') => {
    setToast(mkToast(message, type))
  }, [])
  // Optionale Zeilen-Auswahl fuer Bulk-Aktionen - State hier, Memos NACH filtered-Definition
  const [selectionMode, setSelectionMode] = useState(false)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  // Auswahl-Modus aus: Auswahl leeren
  useEffect(() => { if (!selectionMode) setSelected(new Set()) }, [selectionMode])

  // Bulk-Kategorie-Änderung
  const [bulkCatTarget, setBulkCatTarget] = useState<string>('')
  const [bulkSaving, setBulkSaving] = useState(false)

  const [view, setView] = useState<'table' | 'chart'>('table')

  useDismissableLayer({
    active: filterPanelOpen,
    refs: [filterPanelRef],
    onDismiss: () => setFilterPanelOpen(false),
  })

  // ---- Zeitraum-Filter ----
  type PeriodType = 'year' | 'quarter' | 'month' | 'custom'
  const [periodType, setPeriodType] = useState<PeriodType>('year')
  const [selectedQuarter, setSelectedQuarter] = useState<1|2|3|4>(1)
  const [selectedMonth, setSelectedMonth] = useState<number>(new Date().getMonth() + 1)
  const [customFrom, setCustomFrom] = useState<string>('')
  const [customTo, setCustomTo] = useState<string>('')

  // date_from/date_to aus Zeitraum-Auswahl berechnen
  const { datePeriodFrom, datePeriodTo, periodLabel } = useMemo(() => {
    const y = selectedYear
    const pad = (n: number) => String(n).padStart(2, '0')
    const lastDay = (year: number, month: number) =>
      new Date(year, month, 0).getDate()
    switch (periodType) {
      case 'quarter': {
        const qStart = [1, 4, 7, 10][selectedQuarter - 1]
        const qEnd   = [3, 6, 9, 12][selectedQuarter - 1]
        return {
          datePeriodFrom: `${y}-${pad(qStart)}-01`,
          datePeriodTo:   `${y}-${pad(qEnd)}-${lastDay(y, qEnd)}`,
          periodLabel:    `Q${selectedQuarter} ${y}`,
        }
      }
      case 'month': {
        const m = selectedMonth
        return {
          datePeriodFrom: `${y}-${pad(m)}-01`,
          datePeriodTo:   `${y}-${pad(m)}-${lastDay(y, m)}`,
          periodLabel:    new Date(y, m - 1, 1).toLocaleString('de-DE', { month: 'long', year: 'numeric' }),
        }
      }
      case 'custom':
        return {
          datePeriodFrom: customFrom || undefined,
          datePeriodTo:   customTo   || undefined,
          periodLabel:    customFrom && customTo
            ? `${customFrom.split('-').reverse().join('.')} bis ${customTo.split('-').reverse().join('.')}`
            : 'Eigendefiniert',
        }
      default: // 'year'
        return {
          datePeriodFrom: `${y}-01-01`,
          datePeriodTo:   `${y}-12-31`,
          periodLabel:    String(y),
        }
    }
  }, [periodType, selectedYear, selectedQuarter, selectedMonth, customFrom, customTo])

  // URL-Filter-Resync: aendert sich die URL bei gemountetem Page (Back/Forward,
  // erneuter Drilldown-Klick auf /expenses?status=...), lokalen Filter angleichen.
  // Laeuft nur bei echter URL-Aenderung - lokale Chip-Toggles schreiben NICHT in die
  // URL, lösen den Effekt also nicht aus (kein Ueberschreiben der Nutzer-Auswahl).
  const urlStatus = searchParams.get('status')
  const urlCategory = searchParams.get('category_id')
  const urlSearch = searchParams.get('search') ?? ''
  useEffect(() => {
    setStatusFilter(statusFilterFromUrl(urlStatus))
    setSelCats(urlCategory ? new Set([urlCategory]) : new Set())
    setSelCostGroups(new Set())
    setSearch(urlSearch)
  }, [urlStatus, urlCategory, urlSearch])

  const { mutate: mutateUpdate, mutateAsync: mutateUpdateAsync } = useUpdateVendor(selectedYear)
  const deleteMut = useDeleteVendor()

  // Datenladung: normal = ALLE (client-filtert); over_plan = server-seitiger KPI.
  // year IMMER mitgeben - ist_jahr/ist_jahr_brutto sind jahresspezifisch; sonst
  // zeigt die Ist-Spalte/Summe Daten des Backend-Default-Jahres statt selectedYear.
  const { data = [], isLoading, isError } = useVendorsQuery(
    over_plan
      ? { over_plan: 1, year: yearParam }
      : { year: selectedYear, date_from: datePeriodFrom, date_to: datePeriodTo }
  )
  const { data: allCategories = [] } = useCategoriesQuery()

  const rowsWithStatusOverrides = useMemo(() => {
    if (Object.keys(statusOverrides).length === 0) return data
    return data.map(row => {
      const status = statusOverrides[row.id]
      return status ? { ...row, status } : row
    })
  }, [data, statusOverrides])

  useEffect(() => {
    if (Object.keys(statusOverrides).length === 0) return
    setStatusOverrides(current => {
      const next = { ...current }
      let changed = false
      for (const row of data) {
        if (next[row.id] && next[row.id] === row.status) {
          delete next[row.id]
          changed = true
        }
      }
      return changed ? next : current
    })
  }, [data, statusOverrides])

  // ---- Client-Filter + Aggregation ----
  // 'Nur betrieblich'/'Nur privat' schliessen gemischte Posten mit ein (gehoeren zu
  // beiden Bereichen) - konsistent mit der Kategorie-Logik im VendorForm.
  const bereichWithMixed: Set<Bereich> = selBereich.size > 0
    ? new Set<Bereich>([...selBereich, 'gemischt'])
    : selBereich
  const fAll: VendorFilterState = { cats: selCats, bereich: bereichWithMixed, status: selStatus, search }

  const filtered = useMemo(() => {
    const base = over_plan ? rowsWithStatusOverrides : filterVendors(rowsWithStatusOverrides, fAll)
    const list = selCostGroups.size === 0
      ? base
      : base.filter(v => selCostGroups.has(categoryGroupFor(v.category_name, v.cost_type)))
    // Default-Ranking: teuerste zuerst nach Gezahlt/Jahr (Ist-Wert, ungewichtet).
    return [...list].sort((a, b) => b.ist_jahr_brutto - a.ist_jahr_brutto)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rowsWithStatusOverrides, over_plan, selCats, selBereich, selStatus, selCostGroups, search])

  const groupCounts = useMemo(() => {
    const counts = new Map<CostGroupId, number>()
    for (const v of filterVendors(rowsWithStatusOverrides, { ...fAll, cats: new Set() })) {
      const group = categoryGroupFor(v.category_name, v.cost_type)
      counts.set(group, (counts.get(group) ?? 0) + 1)
    }
    return counts
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rowsWithStatusOverrides, selBereich, selStatus, search])

  const filteredSum = useMemo(() => sumCosts(filtered, 'gesamt'), [filtered])

  // Auswahl-Logik (nach filtered-Definition)
  const filteredIds = useMemo(() => filtered.map(v => v.id), [filtered])
  const selectedFiltered = useMemo(() => filtered.filter(v => selected.has(v.id)), [filtered, selected])
  const toggleRow = useCallback((id: string) => setSelected(prev => toggleInSet(prev, id)), [])
  const toggleAllFiltered = useCallback((checked: boolean) => {
    setSelectionMode(checked)
    if (!checked) {
      setSelected(new Set())
      return
    }
    setSelected(new Set(filteredIds))
  }, [filteredIds])

  async function applyBulkCategory() {
    if (!bulkCatTarget || selectedFiltered.length === 0) return
    setBulkSaving(true)
    try {
      for (const v of selectedFiltered) {
        await mutateUpdateAsync({ id: v.id, body: { ...rowToWrite(v), category_id: bulkCatTarget } })
      }
      showToast(`Kategorie für ${selectedFiltered.length} Posten geändert.`)
      setSelected(new Set())
      setBulkCatTarget('')
    } catch {
      setActionError('Fehler beim Ändern der Kategorie.')
    } finally {
      setBulkSaving(false)
    }
  }

  // savingRows verhindert Race-Conditions zwischen gleichzeitigen Row-Saves.
  // Lock wird nach Mutation + kurzem Puffer (Refetch-Fenster) freigegeben.
  const savingRows = useRef(new Set<string>())
  function releaseSavingRow(id: string) {
    // Kurze Verzögerung, damit der TanStack-Refetch abgeschlossen werden kann
    // bevor ein weiterer Save den stale Snapshot liest.
    setTimeout(() => savingRows.current.delete(id), 300)
  }
  const onInlineUpdate = useCallback(
    async (v: VendorRow, patch: Partial<VendorWrite>) => {
      if (savingRows.current.has(v.id)) {
        throw new Error('Bitte warte, bis die vorherige Änderung gespeichert wurde.')
      }
      savingRows.current.add(v.id)
      try {
        return await mutateUpdateAsync({ id: v.id, body: { ...rowToWrite(v), ...patch } })
      } finally {
        releaseSavingRow(v.id)
      }
    },
    [mutateUpdateAsync],
  )

  const onInlineStatusUpdate = useCallback(async (v: VendorRow, newStatus: VendorStatus) => {
    const previousStatus = v.status
    setStatusOverrides(current => ({ ...current, [v.id]: newStatus }))
    setStatusFilter(current => current !== 'all' && current !== newStatus ? 'all' : current)
    try {
      await onInlineUpdate(v, { status: newStatus })
      showToast(newStatus === 'active' ? `"${v.name}" ist jetzt aktiv.` : `"${v.name}" ist jetzt inaktiv.`)
    } catch (err) {
      setStatusOverrides(current => ({ ...current, [v.id]: previousStatus }))
      setActionError(err instanceof Error ? err.message : 'Status konnte nicht gespeichert werden.')
      throw err
    }
  }, [onInlineUpdate, showToast])

  const columns = useMemo(() => makeColumns({
    writable: over_plan === 0,
    selectable: over_plan === 0,
    selectionMode,
    isSelected: (id) => selected.has(id),
    toggleRow, toggleAllFiltered,
    onNameClick: setDetail,
    onEdit: (v) => { setActionError(null); setFormTarget(v) },
    onArchive: (v) => {
      setActionError(null)
      if (savingRows.current.has(v.id)) {
        setActionError('Bitte warte, bis die aktuelle Änderung gespeichert wurde.')
        return
      }
      // Gemeinsamer Lock: Archive belegt savingRows für seine Laufzeit,
      // damit kein gleichzeitiger Inline-Edit die stale Row überschreiben kann.
      savingRows.current.add(v.id)
      mutateUpdateAsync({ id: v.id, body: { ...rowToWrite(v), status: 'cancelled' } })
        .then(() => showToast(`"${v.name}" archiviert.`))
        .catch((err: unknown) => setActionError(err instanceof ApiError ? err.message : 'Archivieren fehlgeschlagen.'))
        .finally(() => releaseSavingRow(v.id))
    },
    onDelete: (v) => { setActionError(null); setDeleteTarget(v) },
    onInlineUpdate,
    categories: allCategories,
    onInlineStatusUpdate,
  }), [over_plan, selectionMode, selected, toggleRow, toggleAllFiltered, allCategories, mutateUpdate, onInlineUpdate, onInlineStatusUpdate])

  function confirmDelete() {
    if (!deleteTarget) return
    deleteMut.mutate(deleteTarget.id, {
      onSuccess: () => setDeleteTarget(null),
      onError: (err) => setActionError(err instanceof ApiError ? err.message : 'Löschen fehlgeschlagen.'),
    })
  }

  // monthFilter/quarterFilter: Platzhalter fuer Slice B (Zeitraum-Filter)
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  const [_monthFilter, _setMonthFilter] = useState<number | undefined>(undefined)
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  const [_quarterFilter, _setQuarterFilter] = useState<number | undefined>(undefined)

  // Reset: Standardansicht ist Aktiv; alle weiteren Filter loeschen
  const resetFilters = () => {
    setSelCats(new Set())
    setSelCostGroups(new Set())
    setSelBereich(new Set())
    setStatusFilter('active')
    setFilterPanelOpen(false)
    setSearch('')
    setPeriodType('year')
    setSelectedQuarter(1)
    setSelectedMonth(new Date().getMonth() + 1)
    setCustomFrom('')
    setCustomTo('')
    _setMonthFilter(undefined)
    _setQuarterFilter(undefined)
  }

  // Irgendein Filter aktiv? Steuert die Sichtbarkeit des Zuruecksetzen-Buttons
  // in der Steuerzeile (Single Source - kein zweiter Reset mehr in VendorFilters).
  const hasActiveFilters = selCats.size > 0 || selCostGroups.size > 0 || selBereich.size > 0 || statusFilter !== 'active' ||
    search.trim() !== '' || periodType !== 'year'

  const handleExportCsv = () => {
    downloadCsv(`ausgaben_${selectedYear}.csv`, buildVendorCsv(filtered, 'gesamt'))
  }

  const secondaryBtn: React.CSSProperties = {
    display: 'inline-flex', alignItems: 'center', gap: 6,
    background: 'var(--color-surface)', color: 'var(--color-text-secondary)',
    border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)',
    height: 34, padding: '0 12px', fontSize: 13, cursor: 'pointer',
  }

  return (
    <PageContainer
      title="Ausgaben"
      description={over_plan ? `Jahresbudget überschritten — ${yearParam}` : 'Ausgaben-Übersicht'}
      actions={!over_plan ? (
        <div className="flex items-center gap-2 no-print">
          <button type="button" onClick={() => setImportOpen(true)} style={secondaryBtn}
            title="Posten aus CSV-Datei importieren">
            <UploadCloud size={14} /> Importieren
          </button>
          <button type="button" onClick={handleExportCsv} style={secondaryBtn}
            title="Gefilterte Liste als CSV exportieren">
            <Download size={14} /> CSV
          </button>
          <button type="button" onClick={() => window.print()} style={secondaryBtn}
            title="Druckansicht (A4)">
            <Printer size={14} /> Drucken
          </button>
          <button type="button" onClick={() => { setActionError(null); setFormTarget('create') }}
            className="flex items-center gap-1.5"
            style={{ background: 'var(--color-cta-bg)', color: 'var(--color-cta-fg)', border: 'none', borderRadius: 'var(--radius-md)', height: 34, padding: '0 14px', fontSize: 13, fontWeight: 600, cursor: 'pointer' }}>
            <Plus size={14} /> Neue Ausgabe
          </button>
        </div>
      ) : undefined}
    >
      <Toast toast={toast} onDismiss={() => setToast(null)} />
      {isError && (
        <div className="rounded-[var(--radius-card)] px-4 py-3 text-sm mb-4"
          style={{ background: 'var(--color-surface)', color: 'var(--color-danger)', border: '1px solid var(--color-border)' }}>
          Backend nicht erreichbar.
        </div>
      )}

      {actionError && (
        <div role="alert" className="rounded-[var(--radius-card)] px-4 py-2.5 text-sm mb-3 flex items-center justify-between"
          style={{ background: 'var(--status-cancelled-bg)', color: 'var(--status-cancelled-fg)', border: '1px solid var(--color-border)' }}>
          <span>{actionError}</span>
          <button onClick={() => setActionError(null)} aria-label="Hinweis schließen"
            style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'inherit', fontSize: 16 }}>✕</button>
        </div>
      )}

      {/* Bulk-Aktions-Bar: erscheint wenn Einträge ausgewählt */}
      {selectionMode && selected.size > 0 && (
        <div className="rounded-[var(--radius-card)] px-4 py-2.5 mb-3 flex items-center gap-3 flex-wrap no-print"
          style={{ background: 'color-mix(in srgb, var(--color-primary-500) 8%, transparent)', border: '1px solid var(--color-primary-500)', fontSize: 13 }}>
          <span style={{ fontWeight: 600, color: 'var(--color-accent-text)', flexShrink: 0 }}>
            {selected.size} ausgewählt
          </span>
          <span style={{ color: 'var(--color-text-muted)' }}>Kategorie ändern:</span>
          <select value={bulkCatTarget} onChange={e => setBulkCatTarget(e.target.value)}
            style={{ fontFamily: 'inherit', fontSize: 13, padding: '4px 8px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', flex: '1 0 180px', maxWidth: 260 }}>
            <option value="">— Kategorie wählen —</option>
            {allCategories.sort((a, b) => a.name.localeCompare(b.name, 'de')).map(c => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
          <button type="button" disabled={!bulkCatTarget || bulkSaving}
            onClick={applyBulkCategory}
            style={{ background: 'var(--color-cta-bg)', color: 'var(--color-cta-fg)', border: 'none', borderRadius: 'var(--radius-md)', padding: '0 14px', height: 32, fontSize: 13, fontWeight: 600, cursor: bulkCatTarget && !bulkSaving ? 'pointer' : 'not-allowed', opacity: (!bulkCatTarget || bulkSaving) ? 0.5 : 1 }}>
            {bulkSaving ? 'Speichert…' : 'Übernehmen'}
          </button>
          <button type="button" onClick={() => setSelected(new Set())}
            style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--color-text-muted)', fontSize: 12 }}>
            Auswahl leeren
          </button>
        </div>
      )}

      {over_plan ? (
        <div className="rounded-[var(--radius-card)] px-4 py-2.5 mb-3 text-sm flex items-center justify-between"
          style={{ background: 'var(--status-paused-bg)', border: '1px solid var(--color-border)', color: 'var(--status-paused-fg)' }}>
          <span>Nur Posten, die ihr Jahresbudget {yearParam} bereits überschritten haben (konservativ).</span>
          <button onClick={() => setSearchParams(new URLSearchParams(), { replace: true })}
            style={{ background: 'none', border: 'none', cursor: 'pointer', fontSize: 12, color: 'var(--color-accent-text)', textDecoration: 'underline' }}>
            Alle anzeigen
          </button>
        </div>
      ) : (
        <div className="flex flex-col gap-3">
          <div className="flex items-center justify-between gap-2 flex-wrap no-print">
            <div className="flex items-center gap-2 flex-wrap" style={{ minWidth: 0 }}>
              <select value={periodType} onChange={e => setPeriodType(e.target.value as PeriodType)}
                style={{ fontFamily: 'inherit', fontSize: 13, padding: '0 10px', height: 34, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-secondary)', cursor: 'pointer' }}>
                <option value="year">Jahr</option>
                <option value="quarter">Quartal</option>
                <option value="month">Monat</option>
                <option value="custom">Zeitraum</option>
              </select>
              {periodType === 'quarter' && (
                <select value={selectedQuarter} onChange={e => setSelectedQuarter(Number(e.target.value) as 1|2|3|4)}
                  style={{ fontFamily: 'inherit', fontSize: 13, padding: '0 10px', height: 34, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-secondary)', cursor: 'pointer' }}>
                  {([1,2,3,4] as const).map(q => <option key={q} value={q}>Q{q}</option>)}
                </select>
              )}
              {periodType === 'month' && (
                <select value={selectedMonth} onChange={e => setSelectedMonth(Number(e.target.value))}
                  style={{ fontFamily: 'inherit', fontSize: 13, padding: '0 10px', height: 34, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-secondary)', cursor: 'pointer' }}>
                  {Array.from({ length: 12 }, (_, i) => (
                    <option key={i+1} value={i+1}>
                      {new Date(2000, i, 1).toLocaleString('de-DE', { month: 'short' })}
                    </option>
                  ))}
                </select>
              )}
              {periodType === 'custom' ? (
                <>
                  <input type="date" value={customFrom} onChange={e => setCustomFrom(e.target.value)}
                    title="Von (Datum)"
                    style={{ fontFamily: 'inherit', fontSize: 13, padding: '0 10px', height: 34, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-secondary)' }} />
                  <input type="date" value={customTo} onChange={e => setCustomTo(e.target.value)}
                    title="Bis (Datum)"
                    style={{ fontFamily: 'inherit', fontSize: 13, padding: '0 10px', height: 34, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-secondary)' }} />
                </>
              ) : (
                <select value={selectedYear}
                  onChange={e => useAppStore.getState().setYear(Number(e.target.value))}
                  style={{ fontFamily: 'inherit', fontSize: 13, padding: '0 10px', height: 34, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-secondary)', cursor: 'pointer' }}>
                  {[2023, 2024, 2025, 2026].map(y => <option key={y} value={y}>{y}</option>)}
                </select>
              )}
              <div style={{ position: 'relative', width: 'min(340px, 42vw)' }}>
                <Search size={15} style={{ position: 'absolute', left: 11, top: 9, color: 'var(--color-text-muted)', pointerEvents: 'none' }} />
                <input value={search} onChange={e => setSearch(e.target.value)}
                  placeholder="Name, Anbieter oder Notiz..."
                  style={{ width: '100%', height: 34, padding: '0 12px 0 34px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', fontFamily: 'inherit', fontSize: 13 }} />
              </div>
            </div>

            <div className="flex items-center gap-2 flex-wrap justify-end">
              <div style={{ display: 'inline-flex', gap: 2, padding: 2, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)' }}>
                {([
                  ['active', 'Aktiv'],
                  ['all', 'Alle'],
                  ['cancelled', 'Inaktiv'],
                ] as const).map(([value, label]) => (
                  <button key={value} type="button" onClick={() => setStatusFilter(value)}
                    style={{
                      border: 'none', cursor: 'pointer', padding: '0 10px', height: 28, borderRadius: 'var(--radius-sm)',
                      background: statusFilter === value ? 'var(--color-primary-600)' : 'transparent',
                      color: statusFilter === value ? 'var(--color-cta-fg)' : 'var(--color-text-secondary)',
                      fontFamily: 'inherit', fontSize: 12, fontWeight: 600,
                    }}>
                    {label}
                  </button>
                ))}
              </div>
              <div style={{ display: 'inline-flex', gap: 2, padding: 2, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)' }}>
                {([
                  ['all', 'Alle'],
                  ['firma', 'Betrieb'],
                  ['privat', 'Privat'],
                ] as const).map(([value, label]) => {
                  const active = value === 'all'
                    ? selBereich.size === 0
                    : selBereich.size === 1 && selBereich.has(value as Bereich)
                  return (
                    <button key={value} type="button"
                      onClick={() => setSelBereich(value === 'all' ? new Set() : new Set([value as Bereich]))}
                      title={value === 'all' ? 'Alle Bereiche anzeigen' : value === 'firma' ? 'Betriebliche Ausgaben anzeigen' : 'Private Ausgaben anzeigen'}
                      style={{
                        border: 'none', cursor: 'pointer', padding: '0 10px', height: 28, borderRadius: 'var(--radius-sm)',
                        background: active ? 'var(--color-primary-600)' : 'transparent',
                        color: active ? 'var(--color-cta-fg)' : 'var(--color-text-secondary)',
                        fontFamily: 'inherit', fontSize: 12, fontWeight: 600,
                      }}>
                      {label}
                    </button>
                  )
                })}
              </div>
              <div ref={filterPanelRef} style={{ position: 'relative' }}>
                <button type="button" onClick={() => setFilterPanelOpen(v => !v)} style={secondaryBtn}
                  aria-expanded={filterPanelOpen}
                  title="Kostenarten und Bereiche filtern">
                  <SlidersHorizontal size={14} /> Filter{selCostGroups.size ? ` · ${selCostGroups.size}` : ''}
                </button>
                {filterPanelOpen && (
                  <div
                    style={{
                      position: 'absolute', right: 0, top: 40, zIndex: 30, width: 360,
                      background: 'var(--color-surface)', border: '1px solid var(--color-border)',
                      borderRadius: 'var(--radius-card)', padding: 12,
                    }}>
                    <div className="flex items-center justify-between" style={{ marginBottom: 8 }}>
                      <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-text-primary)' }}>Kostenarten</span>
                      <button type="button" onClick={() => { setSelCostGroups(new Set()); setSelBereich(new Set()) }}
                        style={{ background: 'none', border: 'none', cursor: 'pointer', fontSize: 12, color: 'var(--color-text-muted)' }}>
                        Leeren
                      </button>
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 6 }}>
                      {COST_GROUPS.map(group => {
                        const selectedGroup = selCostGroups.has(group.id)
                        const count = groupCounts.get(group.id) ?? 0
                        if (count === 0 && !selectedGroup) return null
                        return (
                          <button key={group.id} type="button" onClick={() => setSelCostGroups(s => toggleInSet(s, group.id))}
                            style={{
                              height: 32, borderRadius: 'var(--radius-md)', border: `1px solid ${selectedGroup ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
                              background: selectedGroup ? 'color-mix(in srgb, var(--color-primary-500) 12%, transparent)' : 'var(--color-surface-raised)',
                              color: selectedGroup ? 'var(--color-accent-text)' : 'var(--color-text-secondary)',
                              cursor: 'pointer', fontFamily: 'inherit', fontSize: 12, display: 'flex', justifyContent: 'space-between', alignItems: 'center', padding: '0 9px',
                            }}>
                            <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{group.short}</span>
                            <span style={{ color: 'var(--color-text-muted)', marginLeft: 8 }}>{count}</span>
                          </button>
                        )
                      })}
                    </div>
                    <div className="flex items-center gap-4" style={{ marginTop: 10, paddingTop: 10, borderTop: '1px solid var(--color-border)' }}>
                      <FilterCheckbox label="Betrieb"
                        checked={selBereich.has('firma')}
                        onChange={() => setSelBereich(s => toggleInSet(s, 'firma' as Bereich))} />
                      <FilterCheckbox label="Privat"
                        checked={selBereich.has('privat')}
                        onChange={() => setSelBereich(s => toggleInSet(s, 'privat' as Bereich))} />
                    </div>
                  </div>
                )}
              </div>
              <div style={{ display: 'inline-flex', gap: 2, padding: 2, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)' }}>
                {([['table', Table2], ['chart', BarChart2]] as const).map(([v, Icon]) => (
                  <button key={v} type="button" onClick={() => setView(v)}
                    title={v === 'table' ? 'Tabellen-Ansicht' : 'Diagramm-Ansicht'}
                    aria-label={v === 'table' ? 'Tabelle' : 'Diagramm'}
                    style={{
                      border: 'none', cursor: 'pointer', padding: '5px 8px', borderRadius: 'var(--radius-sm)',
                      background: view === v ? 'var(--color-primary-600)' : 'transparent',
                      color: view === v ? 'var(--color-cta-fg)' : 'var(--color-text-muted)',
                      display: 'flex', alignItems: 'center',
                    }}>
                    <Icon size={15} />
                  </button>
                ))}
              </div>
              {hasActiveFilters && (
                <button type="button" onClick={resetFilters}
                  className="flex items-center gap-1"
                  style={{ background: 'none', border: 'none', cursor: 'pointer', fontSize: 12, color: 'var(--color-text-muted)' }}>
                  <X size={13} /> Reset
                </button>
              )}
            </div>
          </div>
          <VendorCostSummary
            filteredCount={filtered.length} filtered={filteredSum}
            year={selectedYear} allRows={filtered} periodLabel={periodLabel}
          />
        </div>
      )}

      {/* Ansicht-Switcher ist jetzt in den Status-Tabs integriert (oben rechts) */}

      <div className="mt-3">
        {!over_plan && view === 'chart' ? (
          <VendorCategoryChart vendors={filtered} />
        ) : isLoading ? (
          <div className="rounded-[var(--radius-card)] overflow-hidden" style={{ border: '1px solid var(--color-border)' }}>
            {[...Array(6)].map((_, i) => (
              <div key={i} style={{ height: 44, borderBottom: '1px solid var(--color-border)', background: i % 2 === 0 ? 'var(--color-surface)' : 'var(--color-surface-raised)', display: 'flex', gap: 12, padding: '0 12px', alignItems: 'center' }}>
                {[60, 120, 60, 80, 70, 70, 80, 60].map((w, j) => (
                  <div key={j} className="rounded animate-pulse" style={{ height: 12, width: w, background: 'var(--color-border)' }} />
                ))}
              </div>
            ))}
          </div>
        ) : filtered.length === 0 ? (
          <div className="rounded-[var(--radius-card)] px-4 py-8 text-center text-sm" style={{ border: '1px solid var(--color-border)', color: 'var(--color-text-muted)' }}>
            {over_plan ? `Keine Ausgaben-Posten haben das Jahresbudget ${yearParam} überschritten.` : 'Keine Posten für diese Filter.'}
          </div>
        ) : (
          <VirtualVendorTable rows={filtered} columns={columns} />
        )}
      </div>

      {detail && (
        <VendorDetail
          vendor={detail}
          onClose={() => setDetail(null)}
          onEdit={over_plan ? undefined : (v) => { setDetail(null); setActionError(null); setFormTarget(v) }}
        />
      )}

      {formTarget !== null && (
        <VendorForm vendor={formTarget === 'create' ? undefined : formTarget} onClose={() => setFormTarget(null)} />
      )}

      {deleteTarget && (
        <ConfirmDeleteDialog vendor={deleteTarget} pending={deleteMut.isPending} onConfirm={confirmDelete} onCancel={() => setDeleteTarget(null)} />
      )}

      {importOpen && (
        <VendorImport
          onClose={() => setImportOpen(false)}
          existingVendors={data}
          categories={allCategories}
          year={selectedYear}
        />
      )}
    </PageContainer>
  )
}

// ---- Lösch-Bestätigung ----
function ConfirmDeleteDialog({ vendor, pending, onConfirm, onCancel }: {
  vendor: VendorRow; pending: boolean; onConfirm: () => void; onCancel: () => void
}) {
  useEffect(() => {
    const handler = (e: KeyboardEvent) => { if (e.key === 'Escape' && !pending) onCancel() }
    document.addEventListener('keydown', handler)
    return () => document.removeEventListener('keydown', handler)
  }, [onCancel, pending])

  return (
    <>
      <div onClick={() => !pending && onCancel()} style={{ position: 'fixed', inset: 0, background: 'var(--color-overlay-scrim)', zIndex: 60 }} />
      <div role="alertdialog" aria-modal="true" aria-label="Posten löschen" style={{
        position: 'fixed', top: '50%', left: '50%', transform: 'translate(-50%, -50%)',
        width: 'min(420px, 92vw)', background: 'var(--color-surface)', borderRadius: 'var(--radius-card)',
        boxShadow: '0 8px 32px rgba(0,0,0,0.2)', zIndex: 70, padding: '1.5rem',
      }}>
        <h3 style={{ margin: '0 0 0.5rem', fontSize: 16, color: 'var(--color-text-primary)' }}>Posten löschen?</h3>
        <p style={{ margin: '0 0 1rem', fontSize: 13, color: 'var(--color-text-secondary)', lineHeight: 1.5 }}>
          <strong>{vendor.name}</strong> wird endgültig gelöscht. Posten mit erfassten Buchungen lassen sich nicht löschen - nutze dann <em>Archivieren</em>.
        </p>
        <div style={{ display: 'flex', gap: '0.5rem', justifyContent: 'flex-end' }}>
          <button type="button" onClick={() => !pending && onCancel()} disabled={pending} style={{
            background: 'var(--color-surface)', color: 'var(--color-text-primary)', border: '1px solid var(--color-border)',
            borderRadius: 'var(--radius-md)', padding: '0 16px', height: 36, fontSize: 13, cursor: pending ? 'default' : 'pointer',
          }}>Abbrechen</button>
          <button type="button" onClick={onConfirm} disabled={pending} style={{
            background: 'var(--color-danger)', color: '#fff', border: 'none', borderRadius: 'var(--radius-md)',
            padding: '0 16px', height: 36, fontSize: 13, fontWeight: 600, cursor: pending ? 'default' : 'pointer', opacity: pending ? 0.6 : 1,
          }}>{pending ? 'Löscht…' : 'Endgültig löschen'}</button>
        </div>
      </div>
    </>
  )
}
