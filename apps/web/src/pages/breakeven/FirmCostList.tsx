import { useEffect, useMemo, useRef, useState } from 'react'
import { useIsMutating, useQueryClient } from '@tanstack/react-query'
import {
  useFirmCostsQuery, useAddFirmCost, useUpdateFirmCost, useDeleteFirmCost, useSetFirmActiveBulk,
  useToggleFirmVst, useToggleFirmFreq, FIRM_ACTIVE_MUTATION_KEY, FIRM_KEY,
  type FirmCost, type FirmCostDataBody,
} from '@/lib/api/breakeven'
import { FIRM_INFO, FIRM_LAST } from '@/lib/breakeven/breakevenData'
import { freqOf } from '@/lib/breakeven/freq'
import { fmtLast, lastFreshness } from '@/lib/breakeven/monthMatrix'
import { costJumps, jumpTitle, type CostJump } from '@/lib/breakeven/costJumps'
import type { YearKey } from '@/lib/breakeven/engine'
import { CTRL_ORDER, CTRL_LABELS } from './breakevenView'
import { useRowEditor, parseNum, parseNumKeep } from './rowEditor'
import HoverButton from './HoverButton'
import { usePersistedState } from './usePersistedState'
import RhythmusMenu from './RhythmusMenu'
import { BarChart3 } from 'lucide-react'
import { FilterBar } from '@/components/filters/FilterBar'
import { Slider } from '@/components/ui/Slider'
import BudgetBadge from './BudgetBadge'
import Sparkline from './Sparkline'
import MonthMatrix from './MonthMatrix'
import JumpAlert from './JumpAlert'
import { SegmentedToggle } from './SegmentedToggle'
import TableExportMenu from './TableExportMenu'

// Firmen-Fixkosten: reiche native Tabelle (D3-D5 + C5) gegen /api/breakeven/firm-costs.
// Anbieter (+ⓘ aus FIRM_INFO[mkey]) / Kategorie / Rhythmus-Badge / VSt (statische Referenz
// FIRM_VST[mkey], reine Anzeige - byte-treu zum Original, keine zweite Wahrheit in der DB) /
// Jahre 2024-26 (aktives Jahr hervorgehoben) / Zuletzt / Aktiv. Dazu Suche, Typ-Filter
// (Alle/Monatlich/Jährlich/Einmalig ueber freqOf), Kategorie-Pills (Summe je Kategorie),
// Sparkline/Monatsmatrix, Kostensprung-Alert, Summenzeile, klickbare Spalten-Sortierung
// (byte-treu sortFirm) + Master-"Alle aktiv"-Toggle (Bulk-PATCH, byte-treu tAllFirm).

const fmt0 = (n: number) => Math.round(n).toLocaleString('de-DE')

const cell: React.CSSProperties = {
  padding: '6px 8px', fontSize: 13, border: '1px solid var(--color-border)',
  background: 'var(--color-surface)', color: 'var(--color-text-primary)',
  borderRadius: 'var(--radius-sm)', width: '100%', boxSizing: 'border-box',
}
const num: React.CSSProperties = { ...cell, textAlign: 'right' }
const th: React.CSSProperties = {
  textAlign: 'left', fontSize: 11, fontWeight: 600, textTransform: 'uppercase',
  letterSpacing: '0.04em', color: 'var(--color-text-muted)', padding: '4px 8px',
}
const yearTh = (active: boolean): React.CSSProperties => ({
  ...th, textAlign: 'right', width: 86,
  color: active ? 'var(--color-accent-text)' : 'var(--color-text-muted)',
})
const yearCellBg = (active: boolean): React.CSSProperties =>
  active ? { background: 'var(--color-primary-50)', borderRadius: 'var(--radius-sm)' } : {}

const TYPES: Array<{ key: '' | 'mon' | 'jahr' | 'once'; label: string }> = [
  { key: '', label: 'Alle' },
  { key: 'mon', label: 'Monatlich' },
  { key: 'jahr', label: 'Jährlich' },
  { key: 'once', label: 'Einmalig' },
]

const freshColor: Record<string, string> = {
  fresh: 'var(--color-success, #16794a)', mid: 'var(--color-text-muted)', old: 'var(--color-danger, #C72626)', '': 'var(--color-text-muted)',
}


interface FirmForm {
  name: string; category: string; m24: string; m25: string; m26: string; active: boolean; vst: boolean
}
function toForm(it: FirmCost): FirmForm {
  return { name: it.name, category: it.category, m24: String(it.m24), m25: String(it.m25), m26: String(it.m26), active: it.active, vst: it.vst }
}

function FirmRow({ item, year, onShowInfo, expanded, onToggleExpand, jump, flash, onJumpTo, activeWriting }: {
  item: FirmCost; year: YearKey; onShowInfo: (mkey: string) => void
  expanded: boolean; onToggleExpand: (id: string) => void
  jump?: CostJump; flash: boolean; onJumpTo: (id: string) => void
  /** IRGENDEIN active-Write (Master ODER eine Zeile, gleicher mutationKey) ist in flight ->
   *  Zeile sperren. Serialisiert alle active-Writes: kein zweiter Write gegen die active-Spalte,
   *  egal in welcher Reihenfolge (Master-vs-Einzel, Einzel-vs-Master). */
  activeWriting: boolean
}) {
  const update = useUpdateFirmCost()
  const del = useDeleteFirmCost()
  // Einzelzeilen-Aktiv-Toggle laeuft ueber das fokussierte Bulk-Endpoint (ids:[id]) - schreibt
  // NUR die active-Spalte, nie die Datenfelder. activeWriting (useIsMutating auf dem gemeinsamen
  // FIRM_ACTIVE_MUTATION_KEY) deckt den eigenen Write UND jeden fremden ab -> Zeile disabled +
  // useRowEditor-Resync feuert beim Settle (Rollback der optimistischen Checkbox bei Fehlschlag).
  const setActive = useSetFirmActiveBulk()
  // vst-Toggle: fokussierter PATCH (nur die vst-Spalte). isPending in pending -> Zeile disabled +
  // useRowEditor-Resync beim Settle (Rollback der optimistischen Checkbox bei Fehlschlag).
  const toggleVst = useToggleFirmVst()
  const toggleFreq = useToggleFirmFreq()
  const pending = update.isPending || del.isPending || activeWriting || toggleVst.isPending
  const { form, set, onFocus, onBlur } = useRowEditor<FirmForm>(toForm(item), pending)
  const qc = useQueryClient()
  // B1b Live-Echtzeit: Feld-onChange schreibt sofort optimistisch in den firm-Cache -> Summen/Geldfluss/
  // Schwellen/Kosten-Audit/Dashboard aktualisieren beim Tippen UND per Spinner-Pfeil, nicht erst on-blur.
  // Server-PUT bleibt onBlur; baseRef (bei Focus erfasst) ist die No-op-Vergleichsbasis (Cache optimistisch).
  const baseRef = useRef(item)
  const onFocusCapture = () => { baseRef.current = item; onFocus() }
  const updateCache = (fn: (it: FirmCost) => FirmCost) =>
    qc.setQueryData<{ items: FirmCost[] }>(FIRM_KEY, (old) =>
      (old ? { items: old.items.map((it) => (it.id === item.id ? fn(it) : it)) } : old))
  const livePatch = (patch: Partial<FirmCost>) => updateCache((it) => ({ ...it, ...patch }))
  const liveNum = (key: 'm24' | 'm25' | 'm26', v: string) => {
    const t = v.trim().replace(',', '.')
    // Nur GUELTIGE (endliche, nicht-negative) Eingaben optimistisch in den Cache schreiben - sonst
    // wuerde ein negativer/ungueltiger Wert hier als 0 landen, waehrend der Commit den Vorwert behaelt
    // (Cache/Server-Divergenz, Codex-C-P2). Konsistent mit parseNumKeep + PrivCostList-validNum-Guard.
    if (t === '' || !(Number.isFinite(Number(t)) && Number(t) >= 0)) return
    updateCache((it) => ({ ...it, [key]: parseNum(v) }))
  }
  const hasInfo = !!FIRM_INFO[item.mkey]
  const freq = freqOf(item.mkey, item.once, item.freq_override, item.month_amounts)
  const last = FIRM_LAST[item.mkey] || ''
  const rowRef = useRef<HTMLTableRowElement>(null)
  useEffect(() => {
    if (flash) rowRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }, [flash])

  // Voll-Zeilen-Edit: schreibt NUR die Datenfelder (name/category/m-Werte). Die Flags
  // active/once gehoeren NICHT in diesen PUT - sie laufen ueber fokussierte Endpoints
  // (setActive-Checkbox bzw. /once), sonst koennte ein Zeilen-Edit einen Flag-Toggle
  // ueberschreiben (Lost-Update, Codex C5-P2). Dirty-Check entsprechend nur auf Datenfelder.
  // restoreData: optimistisch geschriebene Datenfelder im Cache auf baseRef (Focus-Serverstand)
  // zuruecksetzen, wenn der Blur-Commit no-oppt - sonst bliebe ein Zwischenwert divergent (Codex-P2).
  const restoreData = () => livePatch({
    name: baseRef.current.name, category: baseRef.current.category,
    m24: baseRef.current.m24, m25: baseRef.current.m25, m26: baseRef.current.m26,
  })
  const commit = (f: FirmForm): boolean => {
    const name = f.name.trim()
    if (!name) { restoreData(); return false }
    const body: FirmCostDataBody = {
      name, category: f.category.trim(),
      m24: parseNumKeep(f.m24, baseRef.current.m24), m25: parseNumKeep(f.m25, baseRef.current.m25),
      m26: parseNumKeep(f.m26, baseRef.current.m26),
    }
    if (
      body.name === baseRef.current.name && body.category === baseRef.current.category && body.m24 === baseRef.current.m24 &&
      body.m25 === baseRef.current.m25 && body.m26 === baseRef.current.m26
    ) { restoreData(); return false }
    update.mutate({ id: item.id, body })
    return true
  }

  const numField = (key: 'm24' | 'm25' | 'm26', y: YearKey) => (
    <input type="number" min={0} step="0.01" style={num} value={form[key]} disabled={pending}
      onFocus={onFocusCapture} onChange={(e) => { set(key, e.target.value); liveNum(key, e.target.value) }} onBlur={() => onBlur(() => commit(form))}
      aria-label={`20${y} Euro/Monat`} />
  )

  const colCount = 10
  return (
    <>
    <tr ref={rowRef} style={{ opacity: form.active ? 1 : 0.5, transition: 'background 1.5s ease-out', background: flash ? 'color-mix(in srgb, var(--color-warning) 28%, transparent)' : 'transparent' }}>
      <td style={{ padding: 2, textAlign: 'center', width: 36 }}>
        <input type="checkbox" checked={form.active} title="Aktiv (zählt in die Summe)" disabled={pending}
          onChange={(e) => { set('active', e.target.checked); setActive.mutate({ ids: [item.id], active: e.target.checked }) }} />
      </td>
      <td style={{ padding: 2 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
          {jump && (
            <button type="button" title={`${jumpTitle(jump)} (klicken: hervorheben)`} onClick={() => onJumpTo(item.id)}
              style={{ flex: '0 0 auto', border: 'none', cursor: 'pointer', color: 'var(--color-warning)', background: 'color-mix(in srgb, var(--color-warning) 18%, transparent)', borderRadius: 4, fontSize: 11, fontWeight: 800, lineHeight: 1, padding: '1px 3px' }}>
              ↑
            </button>
          )}
          <input style={cell} value={form.name} placeholder="Name" disabled={pending}
            onFocus={onFocusCapture} onChange={(e) => { set('name', e.target.value); if (e.target.value.trim() !== '') livePatch({ name: e.target.value }) }} onBlur={() => onBlur(() => commit(form))} />
          {hasInfo && (
            <button type="button" title="Aufschlüsselung anzeigen" onClick={() => onShowInfo(item.mkey)}
              style={{ flex: '0 0 auto', border: 'none', background: 'none', cursor: 'pointer', color: 'var(--color-accent-text)', fontSize: 14, lineHeight: 1 }}>
              ⓘ
            </button>
          )}
          <BudgetBadge mkey={item.mkey} />
        </div>
      </td>
      <td style={{ padding: 2, width: 130 }}>
        {/* S2a: Kategorie-Freitext. Das fruehere ctrl-Auswahl-Dropdown (Pflicht/Lieferung/Umsatz-
            kritisch/Nice-to-have) wurde auf Fachregel entfernt - die Kosten-Audit-Gruppierung nach
            Kontrollierbarkeit bleibt read-only auf Basis der Seed-Werte (item.ctrl, weiter im Datensatz). */}
        <input style={cell} value={form.category} placeholder="Kategorie" disabled={pending}
          onFocus={onFocusCapture} onChange={(e) => { set('category', e.target.value); livePatch({ category: e.target.value }) }} onBlur={() => onBlur(() => commit(form))} />
      </td>
      {/* B4: Rhythmus - RhythmusMenu (Badge-Knopf mit Override/Verlauf) + daneben ein eigenstaendiges,
          textloses Balken-Icon als 1-Klick-Toggle fuer den Monatsverlauf (aktiv = Primary-Farbe).
          Override (freq_override) hat Vorrang vor der Ableitung; 'Auto' = aus den Daten. */}
      <td style={{ padding: 2, textAlign: 'center', width: 116 }}>
        <div style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
          <RhythmusMenu
            freq={freq}
            value={item.freq_override}
            onChange={(v) => toggleFreq.mutate({ id: item.id, freq_override: v })}
            onShowHistory={() => onToggleExpand(item.id)}
            expanded={expanded}
            disabled={pending || toggleFreq.isPending}
            itemName={item.name}
          />
          {/* Eigenstaendiger Toggle-Button mit echter Button-Optik (weisser Grund + grauer Rand) und
              sichtbarem Label "Monate" neben dem Balken-Icon, damit der Monatsverlauf auffindbar ist
              (vorher textloses Icon). Hover = Brand-Akzent; aktiv (Verlauf offen) = Primary-Fond/-Rand
              als sichtbarer Toggle-Zustand. */}
          <HoverButton
            type="button"
            onClick={() => onToggleExpand(item.id)}
            aria-pressed={expanded}
            aria-label={`Monatsverlauf ${expanded ? 'ausblenden' : 'anzeigen'} - ${item.name}`}
            title={expanded ? 'Monatsverlauf ausblenden' : 'Monatsverlauf anzeigen'}
            style={{
              display: 'inline-flex', alignItems: 'center', justifyContent: 'center', gap: 3,
              height: 24, padding: '0 6px', cursor: 'pointer', fontSize: 10.5, fontWeight: 600,
              border: `1px solid ${expanded ? 'var(--color-primary-500)' : 'var(--color-border-strong)'}`,
              borderRadius: 'var(--radius-sm)',
              background: expanded ? 'var(--color-primary-50)' : 'var(--color-surface)',
              color: expanded ? 'var(--color-accent-text)' : 'var(--color-text-muted)',
            }}
            hoverStyle={{ border: '1px solid var(--color-primary-500)', background: 'var(--color-primary-50)', color: 'var(--color-accent-text)' }}
          >
            <BarChart3 size={13} aria-hidden /> Monate
          </HoverButton>
        </div>
      </td>
      <td style={{ padding: 2, textAlign: 'center', width: 44 }}>
        <input type="checkbox" checked={form.vst} disabled={pending}
          title="Vorsteuer abzugsfähig (DE-Rechnung mit 19% USt) - reduziert die geschätzte USt-Zahllast"
          aria-label={`Vorsteuer abzugsfähig: ${item.name}`}
          onChange={(e) => { set('vst', e.target.checked); toggleVst.mutate({ id: item.id, vst: e.target.checked }) }} />
      </td>
      <td style={{ padding: 2, ...yearCellBg(year === '24') }}>{numField('m24', '24')}</td>
      <td style={{ padding: 2, ...yearCellBg(year === '25') }}>{numField('m25', '25')}</td>
      <td style={{ padding: 2, ...yearCellBg(year === '26') }}>{numField('m26', '26')}</td>
      <td style={{ padding: 2, textAlign: 'right', width: 70, fontSize: 11, color: freshColor[lastFreshness(last)] }}
        title={last ? `letzte Abbuchung ${last}` : 'keine Daten'}>
        {fmtLast(last)}
      </td>
      <td style={{ padding: 2, textAlign: 'center', width: 36 }}>
        <button type="button" title="Zeile löschen" disabled={pending} onClick={() => del.mutate(item.id)}
          style={{ border: 'none', background: 'none', cursor: 'pointer', color: 'var(--color-text-muted)', fontSize: 15 }}>
          ✕
        </button>
      </td>
    </tr>
    {expanded && (
      <tr>
        <td colSpan={colCount} style={{ padding: 0, borderBottom: '1px solid var(--color-border)' }}>
          <Sparkline item={{ mkey: item.mkey, once: item.once, freqOverride: item.freq_override, month_amounts: item.month_amounts, m25: item.m25, m26: item.m26 }} />
        </td>
      </tr>
    )}
    </>
  )
}

// Add-Row byte-treu zu addFirm(): Name / Kategorie / EIN Betrag - der Betrag landet NUR im
// aktiven Jahr (m{year}), die anderen Jahre bleiben 0; leere Kategorie -> 'Neu'. Der Betrags-
// Input steht in der Spalte des aktiven Jahres (visuell unter dem Jahr-Header).
function AddFirmRow({ year }: { year: YearKey }) {
  const add = useAddFirmCost()
  const [name, setName] = useState('')
  const [category, setCategory] = useState('')
  const [amt, setAmt] = useState('')
  // Betrag gueltig: nicht leer, endliche Zahl >= 0 (byte-treu: addFirm verwirft isNaN(am)).
  const amtRaw = amt.trim().replace(',', '.')
  const amtNum = Number(amtRaw)
  const amtOk = amtRaw !== '' && Number.isFinite(amtNum) && amtNum >= 0
  const canAdd = name.trim() !== '' && amtOk && !add.isPending
  const submit = () => {
    if (!canAdd) return
    add.mutate(
      {
        name: name.trim(), category: category.trim() || 'Neu',
        m24: year === '24' ? amtNum : 0, m25: year === '25' ? amtNum : 0, m26: year === '26' ? amtNum : 0,
        active: true, once: false, vst: false,
      },
      { onSuccess: () => { setName(''); setCategory(''); setAmt('') } },
    )
  }
  const onEnter = (e: React.KeyboardEvent) => { if (e.key === 'Enter') submit() }
  const amtCell = (y: YearKey) => (
    <td style={{ padding: 2 }}>
      {y === year && (
        <input type="number" min={0} step="1" style={num} value={amt} placeholder="€/M" disabled={add.isPending}
          onChange={(e) => setAmt(e.target.value)} onKeyDown={onEnter} aria-label={`Betrag 20${year} Euro/Monat`} />
      )}
    </td>
  )
  return (
    <tr>
      <td style={{ padding: 2 }} />
      <td style={{ padding: 2 }}>
        <input style={cell} value={name} placeholder="+ Firmen-Posten (z.B. OpenAI)" disabled={add.isPending}
          onChange={(e) => setName(e.target.value)} onKeyDown={onEnter} />
      </td>
      <td style={{ padding: 2 }}>
        <input style={cell} value={category} placeholder="Kat" disabled={add.isPending}
          onChange={(e) => setCategory(e.target.value)} onKeyDown={onEnter} />
      </td>
      <td style={{ padding: 2 }} />
      <td style={{ padding: 2 }} />
      {amtCell('24')}
      {amtCell('25')}
      {amtCell('26')}
      <td style={{ padding: 2 }} />
      <td style={{ padding: 2, textAlign: 'center' }}>
        <HoverButton type="button" onClick={submit} disabled={!canAdd}
          title={`Hinzufügen (Betrag zählt für 20${year})`}
          style={{ padding: '6px 10px', fontSize: 13, borderRadius: 'var(--radius-md)', cursor: canAdd ? 'pointer' : 'not-allowed',
            border: '1px solid var(--color-primary-500)', background: canAdd ? 'var(--color-primary-500)' : 'var(--color-surface)', color: canAdd ? 'var(--color-cta-fg)' : 'var(--color-text-muted)' }}
          hoverStyle={{ filter: 'brightness(1.08)' }}>
          +
        </HoverButton>
      </td>
    </tr>
  )
}

function InfoModal({ mkey, onClose }: { mkey: string; onClose: () => void }) {
  const html = FIRM_INFO[mkey]
  if (!html) return null
  return (
    <div onClick={onClose} role="presentation"
      style={{ position: 'fixed', inset: 0, background: 'var(--color-overlay-scrim)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000, padding: 20 }}>
      <div onClick={(e) => e.stopPropagation()} role="dialog" aria-label={`Aufschlüsselung ${mkey}`}
        style={{ background: 'var(--color-surface)', color: 'var(--color-text-primary)', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', maxWidth: 540, maxHeight: '80vh', overflow: 'auto', padding: 20, boxShadow: '0 8px 32px rgba(0,0,0,0.18)' }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
          <h3 style={{ margin: 0, fontSize: 15, fontWeight: 700 }}>{mkey}</h3>
          <button type="button" onClick={onClose} aria-label="Schließen"
            style={{ border: 'none', background: 'none', cursor: 'pointer', fontSize: 18, color: 'var(--color-text-muted)' }}>✕</button>
        </div>
        {/* Statischer Referenztext aus dem Daten-Asset (kein Nutzerinput). */}
        <div style={{ fontSize: 13, lineHeight: 1.5 }} dangerouslySetInnerHTML={{ __html: html }} />
      </div>
    </div>
  )
}

export default function FirmCostList({ year, jumpPct, onJumpPct }: { year: YearKey; jumpPct: number; onJumpPct: (v: number) => void }) {
  const query = useFirmCostsQuery()
  const items = useMemo(() => query.data?.items ?? [], [query.data])
  const [search, setSearch] = useState('')
  const [type, setType] = useState<'' | 'mon' | 'jahr' | 'once'>('')
  const [cats, setCats] = useState<string[]>([])
  // 1c: ctrl-Filter (Steuerbarkeit: Pflicht/Lieferung/Umsatz-kritisch/Nice-to-have) - dieselbe
  // Taxonomie wie das Kosten-Audit (CTRL_ORDER/CTRL_LABELS, EINE Wahrheit). '' = alle.
  const [ctrlFilter, setCtrlFilter] = usePersistedState<'' | (typeof CTRL_ORDER)[number]>('firmCtrl', '', (v) => v === '' || (CTRL_ORDER as readonly string[]).includes(v as string))
  // B3: "Nur Aktive zeigen" - blendet gekuendigte (inaktive) aus. Default AUS (alle sichtbar, byte-
  // treu zum Original, das Inaktive nur dimmt). Persistiert wie die uebrigen View-Prefs.
  const [status, setStatus] = usePersistedState<'all' | 'active' | 'inactive'>(
    'firmStatus', 'all', (v) => v === 'all' || v === 'active' || v === 'inactive')
  const [infoMkey, setInfoMkey] = useState<string | null>(null)
  const [view, setView] = usePersistedState<'year' | 'month'>('firmView', 'year', (v) => v === 'year' || v === 'month')
  const [expandedId, setExpandedId] = useState<string | null>(null)
  const toggleExpand = (id: string) => setExpandedId((cur) => (cur === id ? null : id))
  // Spalten-Sortierung (byte-treu sortFirm): leer = Eingabereihenfolge.
  type SortKey = '' | 'name' | 'cat' | 'rhythmus' | 'vst' | 'last' | 'm24' | 'm25' | 'm26'
  const [sortKey, setSortKey] = usePersistedState<SortKey>('firmSortKey', '', (v) => (['', 'name', 'cat', 'rhythmus', 'vst', 'last', 'm24', 'm25', 'm26'] as unknown[]).includes(v))
  const [sortDir, setSortDir] = usePersistedState<1 | -1>('firmSortDir', -1, (v) => v === 1 || v === -1)
  // Starthöhe der Firmen-Scroll-Box: Default '60vh' (Fachregel: mehr Posten sofort sichtbar,
  // fenster-relativ). Zieht der Nutzer die Box per Resize-Griff höher/niedriger, wird die px-Höhe
  // persistiert (einmal ziehen, bleibt - kein Reset auf Reload); ein Klick allein persistiert NICHT
  // (nur echte Höhenänderung zwischen pointerdown/up). isValid-Guard hält stale Werte vom Default ab.
  const [firmListH, setFirmListH] = usePersistedState<number | null>('firmListHeight', null, (v) => v === null || (typeof v === 'number' && v >= 160 && v <= 4000))
  const scrollBoxRef = useRef<HTMLDivElement>(null)
  const dragStartH = useRef<number | null>(null)
  const sortBy = (k: SortKey) => {
    if (sortKey === k) setSortDir((d) => (d * -1) as 1 | -1)
    else { setSortKey(k); setSortDir(k === 'name' || k === 'cat' ? 1 : -1) }
  }
  const bulk = useSetFirmActiveBulk()
  // Serialisierung aller active-Writes (Master + Einzelzeilen, gleicher mutationKey): solange
  // IRGENDEIN active-Write in flight ist, sperren wir die active-Controls -> kein konkurrierender
  // zweiter Write gegen die active-Spalte (Invariante, deckt alle Reihenfolgen).
  const activeWriting = useIsMutating({ mutationKey: FIRM_ACTIVE_MUTATION_KEY }) > 0
  // Kostensprung-Schwelle (F1): GELIFTET nach index.tsx (eine Wahrheit) - kommt als Prop, der Slider
  // schreibt via onJumpPct zurueck. So teilen Slider UND Export exakt denselben Wert (kein localStorage-
  // Seitenkanal zwischen den Komponenten).
  const [flashId, setFlashId] = useState<string | null>(null)
  const flashTimer = useRef<number | null>(null)
  useEffect(() => () => { if (flashTimer.current) window.clearTimeout(flashTimer.current) }, [])
  const jumps = useMemo(() => costJumps(items, jumpPct), [items, jumpPct])
  const jumpById = useMemo(() => new Map(jumps.map((j) => [j.id, j])), [jumps])

  // Sprung-Eintrag anklicken: in die Jahr-Tabelle wechseln, Filter zuruecksetzen (sonst koennte
  // die Zielzeile ausgeblendet sein), Zeile per flash hervorheben (FirmRow scrollt + faerbt).
  const jumpTo = (id: string) => {
    setView('year'); setSearch(''); setType(''); setCats([]); setCtrlFilter('')
    if (flashTimer.current) window.clearTimeout(flashTimer.current)
    setFlashId(null)
    requestAnimationFrame(() => {
      setFlashId(id)
      flashTimer.current = window.setTimeout(() => setFlashId((cur) => (cur === id ? null : cur)), 1600)
    })
  }

  // Kategorie-Pills: Summe der aktiven Posten je Kategorie im aktiven Jahr (byte-treu zum
  // Original: cats[it.cat] += m[year] fuer active, sortiert absteigend, Schwelle Summe >= 1).
  const catSums = useMemo(() => {
    const acc: Record<string, number> = {}
    for (const it of items) if (it.active) acc[it.category] = (acc[it.category] || 0) + (it[`m${year}`] || 0)
    return Object.entries(acc).filter(([, v]) => v >= 1).sort((a, b) => b[1] - a[1])
  }, [items, year])

  // Sichtbare (gefilterte) Zeilen: Suche (name+kat), Typ (freqOf.cat), Kategorie.
  const visible = useMemo(() => {
    const q = search.toLowerCase().trim()
    return items.filter((it) => {
      if (status === 'active' && !it.active) return false
      if (status === 'inactive' && it.active) return false
      if (q && `${it.name} ${it.category}`.toLowerCase().indexOf(q) < 0) return false
      if (type && freqOf(it.mkey, it.once, it.freq_override, it.month_amounts).cat !== type) return false
      // Kategorie-Mehrfachauswahl: leer = alle; sonst muss die Kategorie in der Auswahl sein (kombiniert).
      if (cats.length && !cats.includes(it.category)) return false
      if (ctrlFilter && (it.ctrl || 'nice') !== ctrlFilter) return false
      return true
    })
  }, [items, search, type, cats, status, ctrlFilter])

  // Sortierung (byte-treu sortFirm): name/cat lowercase, last via FIRM_LAST, vst aus der DB-Spalte
  // (editierbar, F3), rhythmus via freqOf().t (||'zzz'), Jahresspalten numerisch.
  // S2b: inaktive (abgewaehlte) Posten rutschen IMMER ans Ende (Fachregel: aus dem Blickfeld),
  // unabhaengig von der Spalten-Sortierung - active ist der primaere Schluessel; innerhalb der aktiven
  // bzw. inaktiven Gruppe gilt die gewaehlte Sortierung bzw. die Eingabereihenfolge (stabiles
  // Array.sort). Der onlyActive-Filter blendet Inaktive ganz aus; ohne ihn sinken sie nur.
  const sorted = useMemo(() => {
    const byActive = (a: FirmCost, b: FirmCost) => (a.active === b.active ? 0 : a.active ? -1 : 1)
    // Ohne Spalten-Sortierung: nur Inaktive ans Ende, Eingabereihenfolge bleibt erhalten (stabil).
    // Der fruehe Return verengt zugleich sortKey (schliesst '' aus) -> it[sortKey] unten ist typsicher.
    if (!sortKey) return [...visible].sort(byActive)
    const v = (it: FirmCost): string | number =>
      sortKey === 'name' ? it.name.toLowerCase()
        : sortKey === 'cat' ? it.category.toLowerCase()
          : sortKey === 'last' ? (FIRM_LAST[it.mkey] || '')
            : sortKey === 'vst' ? (it.vst ? 0 : 1)
              : sortKey === 'rhythmus' ? (freqOf(it.mkey, it.once, it.freq_override, it.month_amounts).t || 'zzz')
                : (it[sortKey] || 0)
    return [...visible].sort((a, b) => {
      const byA = byActive(a, b)
      if (byA !== 0) return byA
      const x = v(a), y = v(b)
      return x < y ? -1 * sortDir : x > y ? 1 * sortDir : 0
    })
  }, [visible, sortKey, sortDir])

  // Jahres-Summen aller AKTIVEN Posten (byte-treu firmYearSum: filter-unabhaengig) - fuer die
  // 3-Jahres-tfoot (C3). Die aktive Monats-/Jahres-Summe wird oben im Eltern-Container (index.tsx)
  // einheitlich angezeigt, daher kein eigener Subheader-Wert mehr hier.
  // Sichtbare aktive Summen je Jahr (FILTER-treu): das ist der Wert, der zur aktuellen Kategorie-/
  // Status-Auswahl gehoert und im Tabellenfuss erscheint. Ohne Filter == yearSums (Gesamt).
  const visSums = useMemo(() => {
    const s = { '24': 0, '25': 0, '26': 0 }
    for (const it of visible) if (it.active) { s['24'] += it.m24 || 0; s['25'] += it.m25 || 0; s['26'] += it.m26 || 0 }
    return s as Record<YearKey, number>
  }, [visible])
  const filtered = !!(search.trim() || type || cats.length || ctrlFilter)
  // Summe der gewaehlten Kategorien (aktives Jahr) + Auswahl-Helfer fuer die Kategorie-Chips.
  const toggleCat = (c: string) => setCats((cs) => (cs.includes(c) ? cs.filter((x) => x !== c) : [...cs, c]))
  const catSelSum = catSums.filter(([c]) => cats.includes(c)).reduce((s, [, v]) => s + v, 0)
  // Master-"Alle aktiv": wirkt auf die sichtbaren Zeilen (byte-treu tAllFirm). Indeterminate bei gemischt.
  const visibleActive = visible.filter((it) => it.active).length
  const allActive = visible.length > 0 && visibleActive === visible.length
  const someActive = visibleActive > 0 && visibleActive < visible.length
  const toggleAll = () => { if (!activeWriting && visible.length) bulk.mutate({ ids: visible.map((it) => it.id), active: !allActive }) }
  const arrow = (k: SortKey) => (sortKey === k ? (sortDir > 0 ? ' ▲' : ' ▼') : ' ⇅')

  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap', margin: '0 0 10px' }}>
        <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, flexWrap: 'wrap' }}>
          <h2 style={{ fontSize: 15, fontWeight: 600, margin: 0, color: 'var(--color-text-primary)' }}>Firma Fixkosten</h2>
          {/* "2026" ist FEST (byte-treu cFirm): der Haken ist EIN globales active-Flag (kein
              Jahr-spezifisches) - eine dynamische Jahreszahl wuerde faelschlich Pro-Jahr suggerieren.
              Die Monats-/Jahres-Summe steht jetzt EINHEITLICH oben im Eltern-Container (index.tsx),
              damit sie beim Firma/Privat-Wechsel nicht springt. */}
          <span style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>Haken = 2026 noch aktiv?</span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          {/* Jahr/Monate als SegmentedToggle (einheitlich mit Bearbeiten/Ueberblick + Firma/Privat). */}
          <SegmentedToggle
            ariaLabel="Jahres- oder Monatsansicht"
            size="sm"
            value={view}
            onChange={setView}
            options={[
              { value: 'year', label: 'Jahr', title: 'Jahresspalten 2024-26' },
              { value: 'month', label: 'Monate', title: 'Monatsmatrix des aktiven Jahres' },
            ]}
          />
          {/* Export/Druck der Firma-Tabelle (CSV / Excel / PDF) - nur in der Jahr-Ansicht, denn der
              Export liefert die Jahres-Tabelle (Name/Kategorie/Mon/Jahr/Aktiv); in der Monate-Ansicht
              steht stattdessen die MonthMatrix, dann waere der Export inhaltlich entkoppelt (Codex-P2). */}
          {view === 'year' && <TableExportMenu table="firm" year={year} jumpPct={jumpPct} />}
        </div>
      </div>

      <JumpAlert jumps={jumps} onJumpTo={jumpTo} />
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 11, fontSize: 11, flexWrap: 'wrap' }}
        title="Schwelle, ab der ein Posten als Kostensprung markiert wird - gemessen am üblichen Monatswert (Median 2026). Niedriger = mehr Treffer, höher = nur grobe Ausreißer.">
        <span style={{ textTransform: 'uppercase', letterSpacing: '0.03em', fontWeight: 700, color: 'var(--color-text-muted)' }}>Kostensprung-Warnung ab</span>
        <Slider min={20} max={100} step={5} value={jumpPct} onChange={(e) => onJumpPct(Number(e.target.value))}
          aria-label="Kostensprung-Schwelle in Prozent" style={{ flex: '0 1 170px' }} />
        <span style={{ fontWeight: 700, color: 'var(--color-accent-text)', minWidth: 42 }}>+{jumpPct} %</span>
        <span style={{ color: 'var(--color-text-muted)' }}>über üblichem Monatswert</span>
      </div>

      {view === 'month' && <MonthMatrix jumpPct={jumpPct} />}

      {view === 'year' && (
      <>
      {/* Filter im Revenue-Stil (geteilte FilterBar): Suche + beschriftete Dropdowns (Typ / Steuerbarkeit /
          Kategorie) + "Nur aktive" rechts - konsistent mit Kunden/Rechnungen, statt der fruehereren
          Chip-Pillen-Reihen. Dieselben Filter-States (search/type/ctrlFilter/cat/onlyActive). */}
      <div style={{ marginBottom: 10 }}>
        <FilterBar
          filters={[
            { type: 'search', key: 'search', placeholder: 'Anbieter suchen…' },
            { type: 'select', key: 'typ', label: 'Typ: Alle', options: TYPES.filter((t) => t.key).map((t) => ({ value: t.key, label: t.label })) },
            { type: 'select', key: 'ctrl', label: 'Steuerbarkeit: Alle', options: CTRL_ORDER.map((k) => ({ value: k, label: CTRL_LABELS[k] })) },
          ]}
          values={{ search, typ: type, ctrl: ctrlFilter }}
          onChange={(key, value) => {
            if (key === 'search') setSearch(value)
            else if (key === 'typ') setType(value as '' | 'mon' | 'jahr' | 'once')
            else if (key === 'ctrl') setCtrlFilter(value as '' | (typeof CTRL_ORDER)[number])
          }}
          actions={
            // Status: Alle / Aktiv / nur Inaktiv (gekuendigte gezielt sichtbar). Ersetzt das alte
            // "Nur aktive"-Haekchen - ein Control fuer alle drei Faelle, kein zweiter Filterzustand.
            <div style={{ display: 'inline-flex', height: 34, border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', overflow: 'hidden' }} role="group" aria-label="Status-Filter">
              {(['all', 'active', 'inactive'] as const).map((s, i) => (
                <button key={s} type="button" onClick={() => setStatus(s)} aria-pressed={status === s}
                  title={s === 'inactive' ? 'Nur inaktive/gekündigte Posten' : s === 'active' ? 'Nur aktive Posten' : 'Alle Posten'}
                  style={{ padding: '0 12px', fontSize: 12.5, fontWeight: status === s ? 600 : 400, cursor: 'pointer', border: 0,
                    borderLeft: i > 0 ? '1px solid var(--color-border)' : 0,
                    background: status === s ? 'var(--color-primary-500)' : 'var(--color-surface)',
                    color: status === s ? 'var(--color-cta-fg)' : 'var(--color-text-secondary)' }}>
                  {s === 'all' ? 'Alle' : s === 'active' ? 'Aktiv' : 'Inaktiv'}
                </button>
              ))}
            </div>
          }
        />
        {/* Kategorie-Mehrfachauswahl (kombiniert): mehrere Chips anklickbar, Summe je Kategorie + Auswahl-Gesamtsumme. */}
        {catSums.length > 0 && (
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap', marginTop: 8 }}>
            <span style={{ fontSize: 11.5, color: 'var(--color-text-muted)' }}>Kategorien:</span>
            {catSums.map(([c, sum]) => {
              const on = cats.includes(c)
              return (
                <button key={c} type="button" onClick={() => toggleCat(c)} aria-pressed={on}
                  style={{ display: 'inline-flex', alignItems: 'center', gap: 5, padding: '3px 9px', fontSize: 11.5, cursor: 'pointer',
                    border: `1px solid ${on ? 'var(--color-primary-500)' : 'var(--color-border)'}`, borderRadius: 'var(--radius-sm)',
                    background: on ? 'var(--color-primary-500)' : 'var(--color-surface)',
                    color: on ? 'var(--color-cta-fg)' : 'var(--color-text-secondary)', fontWeight: on ? 600 : 400 }}>
                  {c}<span style={{ opacity: 0.75, fontFamily: 'var(--font-mono, monospace)' }}>{Math.round(sum).toLocaleString('de-DE')} €</span>
                </button>
              )
            })}
            {cats.length > 0 && (
              <>
                <span style={{ fontSize: 11.5, color: 'var(--color-text-secondary)' }}>
                  = <b style={{ color: 'var(--color-text-primary)' }}>{Math.round(catSelSum).toLocaleString('de-DE')} €</b>/Mon
                  {' · '}<b style={{ color: 'var(--color-text-primary)' }}>{Math.round(catSelSum * 12).toLocaleString('de-DE')} €</b>/Jahr ({cats.length} kombiniert)
                </span>
                <button type="button" onClick={() => setCats([])} style={{ fontSize: 11.5, padding: '3px 8px', cursor: 'pointer', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-sm)', background: 'var(--color-surface)', color: 'var(--color-text-muted)' }}>zurücksetzen</button>
              </>
            )}
          </div>
        )}
      </div>

      {query.isError && (
        <p style={{ fontSize: 13, color: 'var(--color-danger, #C72626)' }}>Konnte Firmenkosten nicht laden.</p>
      )}

      {/* B2: Resizable Scroll-Box (byte-treu .rowscroll). height (NICHT maxHeight) macht sie wirklich
          vertikal ziehbar - ein maxHeight-Deckel verhinderte das Vergroessern ueber 460px (bei 45
          Zeilen "lief" der Inhalt am Clip aus). Default jetzt '60vh' (fenster-relativ, mehr initial
          sichtbar; Fachregel), ziehbar von 160 bis 85vh; eine gezogene px-Höhe wird persistiert
          (firmListH). Sauberer Scroll (kein Fade), thead bleibt beim Scrollen oben. */}
      <div
        ref={scrollBoxRef}
        // Nur scharf schalten, wenn der pointerdown DIREKT auf der Box liegt (Resize-Griff/Box-Fläche,
        // e.target === el) - NICHT bei Klicks in die Tabellen-Inputs (Kind-Elemente). Sonst könnte ein
        // Input-Klick + zwischenzeitliche Viewport-/Tastatur-Änderung die responsive 60vh-Höhe
        // fälschlich als feste px persistieren (Codex-Hinweis).
        onPointerDown={(e) => { const el = scrollBoxRef.current; dragStartH.current = el && e.target === el ? el.getBoundingClientRect().height : null }}
        onPointerUp={() => {
          const el = scrollBoxRef.current
          if (!el || dragStartH.current == null) return
          const h = Math.round(el.getBoundingClientRect().height)
          if (Math.abs(h - dragStartH.current) > 2) setFirmListH(h) // nur echte Resize-Drags der Box
          dragStartH.current = null
        }}
        style={{ height: firmListH ?? '60vh', minHeight: 160, maxHeight: '85vh', overflowY: 'auto', resize: 'vertical', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-sm)' }}>
      <table style={{ width: '100%', borderCollapse: 'collapse' }}>
        <thead style={{ position: 'sticky', top: 0, zIndex: 1, background: 'var(--color-surface)' }}>
          <tr>
            <th style={{ ...th, textAlign: 'center', width: 36 }} title="Alle sichtbaren an-/abwählen">
              <input type="checkbox" aria-label="Alle sichtbaren Firmenkosten an-/abwählen" checked={allActive} disabled={activeWriting}
                ref={(el) => { if (el) el.indeterminate = someActive }} onChange={toggleAll} />
            </th>
            <th style={{ ...th, cursor: 'pointer' }} onClick={() => sortBy('name')}>Anbieter{arrow('name')}</th>
            <th style={{ ...th, width: 130, cursor: 'pointer' }} onClick={() => sortBy('cat')}>Kategorie{arrow('cat')}</th>
            <th style={{ ...th, textAlign: 'center', width: 60, cursor: 'pointer' }} title="Zahlungsrhythmus (M/Q/J/1×) - Klick auf Badge: Monatsverlauf" onClick={() => sortBy('rhythmus')}>Rhythmus{arrow('rhythmus')}</th>
            <th style={{ ...th, textAlign: 'center', width: 44, cursor: 'pointer' }} title="Vorsteuer abzugsfähig (Referenz)" onClick={() => sortBy('vst')}>VSt{arrow('vst')}</th>
            <th style={{ ...yearTh(year === '24'), cursor: 'pointer' }} onClick={() => sortBy('m24')}>2024 €{arrow('m24')}</th>
            <th style={{ ...yearTh(year === '25'), cursor: 'pointer' }} onClick={() => sortBy('m25')}>2025 €{arrow('m25')}</th>
            <th style={{ ...yearTh(year === '26'), cursor: 'pointer' }} onClick={() => sortBy('m26')}>2026 €{arrow('m26')}</th>
            <th style={{ ...th, textAlign: 'right', width: 70, cursor: 'pointer' }} title="Letzte Abbuchung (grün=frisch, rot=über 6 Mon.)" onClick={() => sortBy('last')}>Zuletzt{arrow('last')}</th>
            <th style={{ ...th, textAlign: 'center', width: 36 }} />
          </tr>
        </thead>
        <tbody>
          {sorted.map((it) => <FirmRow key={it.id} item={it} year={year} onShowInfo={setInfoMkey} expanded={expandedId === it.id} onToggleExpand={toggleExpand} jump={jumpById.get(it.id)} flash={flashId === it.id} onJumpTo={jumpTo} activeWriting={activeWriting} />)}
          {/* Hinzufuegen-Zeile immer am Tabellenende - auch bei aktiver Sortierung (nur bei aktivem
              Filter verborgen, byte-treu Original: kein Anlegen in gefilterter Teilansicht). */}
          {!filtered && <AddFirmRow year={year} />}
        </tbody>
        {items.length > 0 && (
          <tfoot style={{ position: 'sticky', bottom: 0, zIndex: 1, background: 'var(--color-surface)' }}>
            {/* C3: Summe /Mon je Jahr (sf24/sf25/sf26 = aktive Posten je Jahr, byte-treu - filter-
                unabhaengig). Aktives Jahr hervorgehoben wie die Spalten-Header. */}
            {/* Zwei Summenzeilen (Layout C): je Zelle GENAU EINE Zahl, sauber in Spalten ausgerichtet,
                kein Umbruch. Obere Reihe Monat, untere Jahr (x12). FILTER-treu (visSums = sichtbare aktive
                Posten -> klickst du "Produktion", zeigen beide Zeilen dessen Summe). */}
            <tr style={{ fontWeight: 700, borderTop: '2px solid var(--color-border-strong)' }}>
              <td colSpan={5} style={{ padding: '6px 8px 1px', fontSize: 12, color: 'var(--color-text-secondary)' }}>
                Summe {filtered ? 'Auswahl ' : ''}/ Monat
                <span style={{ color: 'var(--color-text-muted)', fontWeight: 400 }}> · {visibleActive} aktiv</span>
              </td>
              {(['24', '25', '26'] as YearKey[]).map((y) => (
                <td key={y} style={{ padding: '6px 8px 1px', fontSize: 13, textAlign: 'right', whiteSpace: 'nowrap', fontFamily: 'var(--font-mono, monospace)',
                  color: y === year ? 'var(--color-accent-text)' : 'var(--color-text-primary)' }}>
                  {fmt0(visSums[y])}
                </td>
              ))}
              <td colSpan={2} />
            </tr>
            <tr style={{ fontWeight: 700 }}>
              <td colSpan={5} style={{ padding: '1px 8px 6px', fontSize: 11.5, fontWeight: 400, color: 'var(--color-text-muted)' }}>
                Summe {filtered ? 'Auswahl ' : ''}/ Jahr (×12)
              </td>
              {(['24', '25', '26'] as YearKey[]).map((y) => (
                <td key={y} style={{ padding: '1px 8px 6px', fontSize: 11.5, fontWeight: 400, textAlign: 'right', whiteSpace: 'nowrap', fontFamily: 'var(--font-mono, monospace)', color: 'var(--color-text-muted)' }}>
                  {fmt0(visSums[y] * 12)}
                </td>
              ))}
              <td colSpan={2} />
            </tr>
          </tfoot>
        )}
      </table>
      </div>
      <div style={{ fontSize: 10, color: 'var(--color-text-muted)', margin: '3px 2px 0', textAlign: 'right' }}>↕ unten rechts ziehen, um die Höhe zu ändern</div>

      {!query.isLoading && items.length === 0 && (
        <div style={{ border: '1px dashed var(--color-border-strong)', background: 'var(--color-surface-raised)', padding: '20px 16px', textAlign: 'center', margin: '12px 0 0' }}>
          <div style={{ fontSize: 14, fontWeight: 700, color: 'var(--color-text-primary)' }}>Noch keine Firmen-Fixkosten</div>
          <p style={{ fontSize: 12.5, color: 'var(--color-text-secondary)', lineHeight: 1.5, margin: '6px auto 0', maxWidth: 460 }}>
            Trag oben in der ersten Zeile deinen ersten betrieblichen Posten ein - z.B. <b>Miete Büro</b> oder <b>Steuerberater</b>. Daraus berechnen wir deine Break-Even-Schwellen.
          </p>
        </div>
      )}
      {items.length > 0 && visible.length === 0 && (
        <p style={{ fontSize: 13, color: 'var(--color-text-muted)', margin: '10px 2px 0' }}>
          Keine Treffer für die aktuellen Filter.
        </p>
      )}
      </>
      )}

      {infoMkey && <InfoModal mkey={infoMkey} onClose={() => setInfoMkey(null)} />}
    </div>
  )
}
