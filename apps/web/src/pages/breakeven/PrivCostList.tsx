import { useMemo, useRef, useState } from 'react'
import { useIsMutating, useQueryClient } from '@tanstack/react-query'
import {
  usePrivCostsQuery, useAddPrivCost, useUpdatePrivCost, useDeletePrivCost, useBreakevenSettingQuery,
  useSetPrivActiveBulk, useReorderPrivCosts, PRIV_ACTIVE_MUTATION_KEY, PRIV_KEY, type PrivCost, type PrivCostDataBody,
} from '@/lib/api/breakeven'
import { kvMon, type YearKey } from '@/lib/breakeven/engine'
import { PRIV_LAST } from '@/lib/breakeven/breakevenData'
import TableExportMenu from './TableExportMenu'
import { fmtLast, lastFreshness } from '@/lib/breakeven/monthMatrix'
import { privLebensbereich, PRIV_BEREICH_LABELS, type PrivBereich } from './breakevenView'
import { useRowEditor, parseNum, parseNumKeep } from './rowEditor'
import HoverButton from './HoverButton'
import Sparkline from './Sparkline'
import { BarChart3 } from 'lucide-react'
import { usePersistedState } from './usePersistedState'
import { FilterBar } from '@/components/filters/FilterBar'

// Private Ausgaben: reiche native Liste (Cluster 7) gegen /api/breakeven/priv-costs (Migration 030),
// byte-treu zu renderPriv im Original. Posten / €/Monat / €/Jahr (editierbar, /12) / Zuletzt
// (PRIV_LAST per Name-Join) / Aktiv. Dazu die KV/PV-Pflichtzeile (kvMon, nicht editierbar),
// Subtotals (Lebenshaltung exkl. KV/PV, Privat gesamt inkl. KV/PV, Gruppen mit " - "-Praefix) und
// eine Summenzeile. Gleiche Editier-Disziplin wie FirmCostList (useRowEditor).
// Sortierung + Master-Toggle + Drag&Drop folgen in Cluster 7b.

const f0 = (n: number) => Math.round(n).toLocaleString('de-DE')
const fmtEur = (n: number) => f0(n) + ' €'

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
const freshColor: Record<string, string> = {
  fresh: 'var(--color-success, #16794a)', mid: 'var(--color-text-muted)', old: 'var(--color-danger, #C72626)', '': 'var(--color-text-muted)',
}

// amt = €/Monat (Roh-String, kanonisch fuers PUT), amtYear = €/Jahr (eigener Roh-String, damit
// Zwischenstaende beim Tippen/Leeren erhalten bleiben und das Feld NICHT auf 0 snappt). Beide
// Felder spiegeln sich gegenseitig - aber nur bei GUELTIGER Eingabe (byte-treu: ePrivYear
// ignoriert leer/NaN, statt amt auf 0 zu setzen).
interface PrivForm { name: string; amt: string; amtYear: string; active: boolean }

function toForm(it: PrivCost): PrivForm {
  return { name: it.name, amt: String(it.amt), amtYear: String(Math.round(it.amt * 12)), active: it.active }
}

/** Gueltige, nicht-negative Zahl-Eingabe (nicht leer, endlich, >= 0)? Steuert das Spiegeln
 *  zwischen €/Monat und €/Jahr - bei ungueltig/leer wird das jeweils andere Feld NICHT veraendert. */
function validNum(s: string): boolean {
  const t = s.trim().replace(',', '.')
  if (t === '') return false
  const n = Number(t)
  return Number.isFinite(n) && n >= 0
}

function PrivRow({ item, activeWriting, reorderPending, dragging, over, expanded, onDragStart, onDragEnd, onDragOver, onDrop, onEditName, onToggleExpand }: {
  item: PrivCost; activeWriting: boolean; reorderPending: boolean
  dragging: boolean; over: boolean; expanded: boolean
  onDragStart: () => void; onDragEnd: () => void; onDragOver: () => void; onDrop: () => void
  onEditName: (id: string | null) => void; onToggleExpand: () => void
}) {
  const update = useUpdatePrivCost()
  const del = useDeletePrivCost()
  // Aktiv-Toggle ueber das fokussierte Bulk-Endpoint (ids:[id]) - schreibt NUR active, nie die
  // Datenfelder. activeWriting (useIsMutating) deckt eigenen + fremden active-Write ab -> Zeile
  // disabled + useRowEditor-Resync beim Settle (Rollback bei Fehlschlag), wie Firma.
  const setActive = useSetPrivActiveBulk()
  const pending = update.isPending || del.isPending || activeWriting
  const { form, set, onFocus, onBlur } = useRowEditor<PrivForm>(toForm(item), pending)
  const qc = useQueryClient()
  // B1b Live-Echtzeit: jede Feld-Aenderung schreibt sofort optimistisch in den priv-Cache -> Summen/
  // Geldfluss/Schwellen/Kosten-Audit/Dashboard aktualisieren beim Tippen UND per Spinner-Pfeil, nicht
  // erst on-blur. Server-PUT bleibt onBlur; baseRef (bei Focus erfasst) ist die No-op-Vergleichsbasis,
  // weil der Cache optimistisch ist (sonst saehe der Blur-Commit die Aenderung faelschlich als No-op).
  const baseRef = useRef(item)
  const onFocusCapture = () => { baseRef.current = item; onFocus() }
  const liveSet = (patch: Partial<Pick<PrivCost, 'name' | 'amt'>>) =>
    qc.setQueryData<{ items: PrivCost[] }>(PRIV_KEY, (old) =>
      (old ? { items: old.items.map((it) => (it.id === item.id ? { ...it, ...patch } : it)) } : old))
  // Zuletzt-Referenz wird ueber den ORIGINAL-Namen gejoint (Priv hat keinen mkey - byte-treu
  // PRIV_LAST[name]); ein umbenannter Custom-Posten hat dann keine Historie.
  const last = PRIV_LAST[item.name] || ''
  const fresh = lastFreshness(last)

  // restoreData: optimistisch geschriebene Datenfelder im Cache auf den bei Focus erfassten Servertand
  // (baseRef) zuruecksetzen - noetig, wenn der Blur-Commit no-oppt (leerer/unveraenderter Endwert nach
  // gueltigem Zwischenstand), sonst bliebe ein Zwischenwert divergent im Cache ohne Refetch (Codex-P2).
  const restoreData = () => liveSet({ name: baseRef.current.name, amt: baseRef.current.amt })
  // Voll-Zeilen-Edit: nur Datenfelder (name/amt). active laeuft ueber setActive (kein Lost-Update).
  const commit = (f: PrivForm): boolean => {
    const name = f.name.trim()
    if (!name) { restoreData(); return false }
    const body: PrivCostDataBody = { name, amt: parseNumKeep(f.amt, baseRef.current.amt) }
    if (body.name === baseRef.current.name && body.amt === baseRef.current.amt) { restoreData(); return false }
    update.mutate({ id: item.id, body })
    return true
  }
  // Spiegelung €/Monat <-> €/Jahr: das jeweils GETIPPTE Feld behaelt seinen Roh-String; das andere
  // wird nur bei gueltiger Eingabe nachgezogen (leer/NaN laesst es unangetastet -> kein 0-Snap).
  // Bei gueltiger Eingabe zusaetzlich liveSet -> optimistischer Cache-Write (Live-Echtzeit).
  const onMon = (v: string) => { set('amt', v); if (validNum(v)) { set('amtYear', String(Math.round(parseNum(v) * 12))); liveSet({ amt: parseNum(v) }) } }
  const onYear = (v: string) => { set('amtYear', v); if (validNum(v)) { set('amt', String(parseNum(v) / 12)); liveSet({ amt: parseNum(v) / 12 }) } }

  return (
    <>
    <tr
      onDragOver={(e) => { e.preventDefault(); onDragOver() }}
      onDrop={(e) => { e.preventDefault(); onDrop() }}
      style={{
        opacity: dragging ? 0.4 : form.active ? 1 : 0.5,
        borderTop: over && !dragging ? '2px solid var(--color-primary-500)' : undefined,
      }}>
      <td style={{ padding: 2, textAlign: 'center', width: 22 }}>
        <span draggable={!reorderPending} onDragStart={onDragStart} onDragEnd={onDragEnd}
          title={reorderPending ? 'Umsortierung läuft…' : 'Ziehen zum Umsortieren'} aria-label="Zeile umsortieren"
          style={{ cursor: reorderPending ? 'wait' : 'grab', color: 'var(--color-text-muted)', userSelect: 'none', fontSize: 13, opacity: reorderPending ? 0.4 : 1 }}>↕</span>
      </td>
      <td style={{ padding: 2, textAlign: 'center', width: 36 }}>
        <input type="checkbox" checked={form.active} title="Aktiv (zählt in die Summe)" disabled={pending}
          aria-label={`Aktiv: ${item.name}`}
          onChange={(e) => { set('active', e.target.checked); setActive.mutate({ ids: [item.id], active: e.target.checked }) }} />
      </td>
      <td style={{ padding: 2 }}>
        <input style={cell} value={form.name} placeholder="Name" disabled={pending}
          onFocus={() => { onFocusCapture(); onEditName(item.id) }} onChange={(e) => { set('name', e.target.value); if (e.target.value.trim() !== '') liveSet({ name: e.target.value }) }} onBlur={() => { onEditName(null); onBlur(() => commit(form)) }} />
      </td>
      <td style={{ padding: 2, width: 104 }}>
        <input type="number" min={0} step="1" style={num} value={form.amt} disabled={pending} title="€ pro Monat"
          onFocus={onFocusCapture} onChange={(e) => onMon(e.target.value)} onBlur={() => onBlur(() => commit(form))}
          aria-label="Euro pro Monat" />
      </td>
      <td style={{ padding: 2, width: 104 }}>
        <input type="number" min={0} step="1" style={num} value={form.amtYear} disabled={pending}
          title="€ pro Jahr (wird auf /Monat umgerechnet)" aria-label="Euro pro Jahr"
          onFocus={onFocusCapture} onChange={(e) => onYear(e.target.value)} onBlur={() => onBlur(() => commit(form))} />
      </td>
      <td style={{ padding: '2px 8px', textAlign: 'right', width: 72, fontSize: 11, color: freshColor[fresh] }}
        title={last ? `letzte Abbuchung ${last}` : 'keine Referenz'}>
        {last ? fmtLast(last) : '-'}
      </td>
      {/* Monatsverlauf-Toggle (einheitlich mit Firma): zeigt die per-Zeile-Sparkline mit echten
          Monatswerten (month_amounts) bzw. der Flachverteilung als Fallback. */}
      <td style={{ padding: 2, textAlign: 'center', width: 90 }}>
        <HoverButton
          type="button"
          onClick={onToggleExpand}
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
      </td>
      <td style={{ padding: 2, textAlign: 'center', width: 36 }}>
        <button type="button" title="Zeile löschen" disabled={pending}
          onClick={() => del.mutate(item.id)}
          style={{ border: 'none', background: 'none', cursor: 'pointer', color: 'var(--color-text-muted)', fontSize: 15 }}>
          ✕
        </button>
      </td>
    </tr>
    {expanded && (
      <tr>
        <td colSpan={8} style={{ padding: 0, borderBottom: '1px solid var(--color-border)' }}>
          {/* Privat hat keinen mkey/Rhythmus -> mkey:'' (kein Legacy-Join), m25/m26 = amt (Flach-
              Fallback). Echte Bankdaten kommen aus month_amounts (Resolver-Vorrang). */}
          <Sparkline item={{ mkey: '', once: false, freqOverride: '', month_amounts: item.month_amounts, m25: item.amt, m26: item.amt }} />
        </td>
      </tr>
    )}
    </>
  )
}

function AddPrivRow() {
  const add = useAddPrivCost()
  const [draft, setDraft] = useState({ name: '', amt: '' })
  const submit = () => {
    if (add.isPending || !draft.name.trim()) return // Doppel-Submit-Schutz
    add.mutate(
      { name: draft.name.trim(), amt: parseNum(draft.amt), active: true },
      { onSuccess: () => setDraft({ name: '', amt: '' }) },
    )
  }
  const onEnter = (e: React.KeyboardEvent) => { if (e.key === 'Enter') submit() }
  return (
    <tr>
      <td style={{ padding: 2 }} />
      <td style={{ padding: 2 }} />
      <td style={{ padding: 2 }}>
        <input style={cell} value={draft.name} placeholder="+ Privaten Posten hinzufügen (z.B. 'Auto - Wäsche' für die Auto-Gruppe)" disabled={add.isPending}
          onChange={(e) => setDraft({ ...draft, name: e.target.value })} onKeyDown={onEnter} />
      </td>
      <td style={{ padding: 2 }}>
        <input type="number" min={0} step="1" style={num} value={draft.amt} placeholder="€/M" disabled={add.isPending}
          onChange={(e) => setDraft({ ...draft, amt: e.target.value })} onKeyDown={onEnter} aria-label="Euro pro Monat" />
      </td>
      <td style={{ padding: 2 }} />
      <td style={{ padding: 2 }} />
      <td style={{ padding: 2 }} />
      <td style={{ padding: 2, textAlign: 'center' }}>
        <HoverButton type="button" onClick={submit} disabled={!draft.name.trim() || add.isPending} title="Hinzufügen"
          style={{ padding: '6px 10px', fontSize: 13, borderRadius: 'var(--radius-md)', cursor: 'pointer',
            border: '1px solid var(--color-primary-500)', background: 'var(--color-primary-500)', color: 'var(--color-cta-fg)' }}
          hoverStyle={{ filter: 'brightness(1.08)' }}>
          +
        </HoverButton>
      </td>
    </tr>
  )
}

// Zusammenfassungs-/Subtotal-Zeile (nicht editierbar). variant steuert die Hervorhebung.
function SummaryRow({ label, mon, lock, bold }: { label: string; mon: number; lock?: boolean; bold?: boolean }) {
  return (
    <tr style={{ fontWeight: bold ? 800 : 400, borderTop: bold ? '2px solid var(--color-border)' : undefined }}>
      <td />
      <td style={{ padding: '4px 2px', textAlign: 'center' }}>{lock ? '🔒' : ''}</td>
      <td style={{ padding: '4px 8px', fontSize: 13, color: 'var(--color-text-primary)' }}>{label}</td>
      <td style={{ padding: '4px 8px', fontSize: 12, textAlign: 'right', fontFamily: 'var(--font-mono, monospace)', color: 'var(--color-text-primary)' }}>{fmtEur(mon)}</td>
      <td style={{ padding: '4px 8px', fontSize: 12, textAlign: 'right', fontFamily: 'var(--font-mono, monospace)', color: 'var(--color-text-muted)' }}>{fmtEur(mon * 12)}</td>
      <td colSpan={3} style={{ padding: 2, textAlign: 'right', fontSize: 11, color: 'var(--color-text-muted)' }}>/ Jahr</td>
    </tr>
  )
}

export default function PrivCostList({ year }: { year: YearKey }) {
  const query = usePrivCostsQuery()
  const settingQ = useBreakevenSettingQuery()
  const items = query.data?.items ?? []
  const kinder = settingQ.data?.kinder ?? 0
  const kv = kvMon(kinder)

  // Lebenshaltung = aktive Posten (exkl. KV/PV); Privat gesamt = + KV/PV (byte-treu privMon).
  const living = useMemo(() => items.reduce((s, it) => s + (it.active ? it.amt : 0), 0), [items])
  const pM = kv + living
  const anyActive = items.some((it) => it.active)

  // Gruppen-Subtotals: aktive Posten mit " - " im Namen, gruppiert nach Praefix, ab 2 Posten
  // (byte-treu). Absteigend nach Gruppensumme.
  const groups = useMemo(() => {
    const sum: Record<string, number> = {}
    const cnt: Record<string, number> = {}
    for (const it of items) {
      if (!it.active) continue
      const ix = it.name.indexOf(' - ')
      if (ix > 0) {
        const g = it.name.slice(0, ix).trim()
        sum[g] = (sum[g] || 0) + it.amt
        cnt[g] = (cnt[g] || 0) + 1
      }
    }
    return Object.keys(sum).filter((g) => cnt[g] >= 2).sort((a, b) => sum[b] - sum[a]).map((g) => ({ g, mon: sum[g] }))
  }, [items])

  // Serialisierung aller active-Writes (Master + Einzelzeilen, gleicher Key) - wie Firma.
  const activeWriting = useIsMutating({ mutationKey: PRIV_ACTIVE_MUTATION_KEY }) > 0
  const bulk = useSetPrivActiveBulk()

  // Sortierung (byte-treu sortPriv): name lowercase, last via PRIV_LAST[name], amt numerisch.
  type SortKey = '' | 'name' | 'amt' | 'last'
  const [sortKey, setSortKey] = usePersistedState<SortKey>('privSortKey', '', (v) => (['', 'name', 'amt', 'last'] as unknown[]).includes(v))
  const [sortDir, setSortDir] = usePersistedState<1 | -1>('privSortDir', 1, (v) => v === 1 || v === -1)
  // 2a: Lebensbereich-Filter (Wohnen/Auto/Lebenshaltung) - dieselbe Keyword-Logik wie das Kosten-
  // Audit (privLebensbereich, EINE Wahrheit). KV/PV ist KEIN Tabellen-Posten (fix kvMon), daher
  // nicht filterbar. '' = alle.
  const [bereich, setBereich] = usePersistedState<'' | PrivBereich>('privBereich', '', (v) => v === '' || v === 'wohnen' || v === 'auto' || v === 'leben')
  // Suchfeld (einheitlich mit Firma): filtert die sichtbaren Posten nach Name.
  const [search, setSearch] = useState('')
  // 2a: die gerade per Name editierte Zeile bleibt sichtbar, auch wenn ihr (live optimistisch
  // geschriebener) Name nicht mehr zum aktiven Bereich passt - sonst verschwaende das fokussierte
  // Eingabefeld mitten im Umbenennen (Codex-P2). Gesetzt bei Name-Focus, geleert bei Blur.
  const [editingId, setEditingId] = useState<string | null>(null)
  // Aufgeklappter Monatsverlauf (eine Zeile zugleich), wie FirmCostList.
  const [expandedId, setExpandedId] = useState<string | null>(null)
  // Sichtbare Posten: optional auf den gewaehlten Lebensbereich gefiltert (+ editierte Zeile gepinnt).
  // Summen/Subtotals oben bleiben aufs Gesamtbild bezogen (nur die Zeilen werden gefiltert).
  const visible = useMemo(() => {
    const q = search.toLowerCase().trim()
    if (!q && !bereich) return items
    return items.filter((it) => {
      if (it.id === editingId) return true   // gerade editierte Zeile bleibt sichtbar (Codex-P2)
      if (q && !it.name.toLowerCase().includes(q)) return false
      if (bereich && privLebensbereich(it.name) !== bereich) return false
      return true
    })
  }, [items, bereich, search, editingId])
  const visibleActiveSum = useMemo(() => visible.reduce((s, it) => s + (it.active ? it.amt : 0), 0), [visible])
  const sortBy = (k: SortKey) => {
    if (sortKey === k) setSortDir((d) => (d * -1) as 1 | -1)
    else { setSortKey(k); setSortDir(k === 'name' ? 1 : -1) }
  }
  const arrow = (k: SortKey) => (sortKey === k ? (sortDir > 0 ? ' ▲' : ' ▼') : ' ⇅')
  // S2b: inaktive (abgewaehlte) Posten rutschen IMMER ans Ende (Fachregel), unabhaengig von der
  // Spalten-Sortierung - active = primaerer Schluessel; innerhalb der Gruppe gilt die Sortierung bzw.
  // die Eingabe-/Drag-Reihenfolge (sortKey='', stabiles Array.sort).
  const sorted = useMemo(() => {
    const v = (it: PrivCost): string | number =>
      sortKey === 'name' ? it.name.toLowerCase()
        : sortKey === 'last' ? (PRIV_LAST[it.name] || '')
          : it.amt
    return [...visible].sort((a, b) => {
      if (a.active !== b.active) return a.active ? -1 : 1
      if (!sortKey) return 0
      const x = v(a), y = v(b)
      return x < y ? -1 * sortDir : x > y ? 1 * sortDir : 0
    })
  }, [visible, sortKey, sortDir])

  // Master-"Alle aktiv" (byte-treu tAllPriv): wirkt auf die SICHTBAREN Zeilen - bei aktivem 2a-
  // Bereichs-Filter nur die gefilterten. Sonst (de)aktivierte ein Klick aus z.B. der Auto-Ansicht
  // still die versteckten Wohnen/Lebenshaltung-Posten (Codex-P2; konsistent zu FirmCostList/visible).
  const activeCount = visible.filter((it) => it.active).length
  const allActive = visible.length > 0 && activeCount === visible.length
  const someActive = activeCount > 0 && activeCount < visible.length
  const toggleAll = () => { if (!activeWriting && visible.length) bulk.mutate({ ids: visible.map((it) => it.id), active: !allActive }) }

  // Drag&Drop-Umsortierung (byte-treu dPrivDrop): auf der aktuell ANGEZEIGTEN Reihenfolge (sorted);
  // ein Drop hebt die Sortierung auf (manuelle Reihenfolge) und persistiert position via Reorder.
  const reorder = useReorderPrivCosts()
  const [dragId, setDragId] = useState<string | null>(null)
  const [overId, setOverId] = useState<string | null>(null)
  const onDrop = (targetId: string) => {
    const src = dragId
    setDragId(null); setOverId(null)
    // Serialisierung: kein Reorder, solange ein Reorder ODER ein active-Bulk-Write laeuft - sonst
    // koennte der langsamere Request nach dem anderen committen und dessen Stand ueberschreiben
    // (Race Drag-Drop vs. Aktiv-Toggle, Codex-P2).
    if (reorder.isPending || activeWriting) return
    // 2a: Umsortieren nur ohne aktiven Bereichs- ODER Such-Filter - sonst betraefe reorder.mutate nur
    // die sichtbare Teilliste und zerstoerte die Position der ausgeblendeten Posten (Lost-Order).
    if (bereich || search.trim()) return
    if (!src || src === targetId) return
    const arr = [...sorted]
    const srcIdx = arr.findIndex((x) => x.id === src)
    const tgtIdx = arr.findIndex((x) => x.id === targetId)
    if (srcIdx < 0 || tgtIdx < 0) return
    const [x] = arr.splice(srcIdx, 1)
    const to = srcIdx < tgtIdx ? tgtIdx - 1 : tgtIdx
    arr.splice(to, 0, x)
    setSortKey('') // manuelle Reihenfolge -> Sortierung aufheben (byte-treu)
    reorder.mutate(arr.map((it) => it.id))
  }

  return (
    <div>
      {/* Die Monats-/Jahres-Summe steht jetzt einheitlich oben im Eltern-Container (index.tsx),
          damit sie beim Firma/Privat-Wechsel nicht springt - hier Titel + Export/Druck dieser Tabelle. */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap', margin: '0 0 8px' }}>
        <h2 style={{ fontSize: 15, fontWeight: 600, margin: 0, color: 'var(--color-text-primary)' }}>Private Fixkosten</h2>
        <TableExportMenu table="priv" year={year} />
      </div>

      {/* Filter im Revenue-Stil (geteilte FilterBar), einheitlich mit Firma + Kunden/Rechnungen:
          Suche + Bereich-Dropdown (Wohnen/Auto/Lebenshaltung, dieselbe Einteilung wie das Kosten-Audit).
          KV/PV ist fix (kvMon) und kein Tabellen-Posten, daher nicht im Filter. */}
      <div style={{ marginBottom: 10 }}>
        <FilterBar
          filters={[
            { type: 'search', key: 'search', placeholder: 'Posten suchen…' },
            { type: 'select', key: 'bereich', label: 'Bereich: Alle', options: (Object.keys(PRIV_BEREICH_LABELS) as PrivBereich[]).map((b) => ({ value: b, label: PRIV_BEREICH_LABELS[b] })) },
          ]}
          values={{ search, bereich }}
          onChange={(key, value) => {
            if (key === 'search') setSearch(value)
            else if (key === 'bereich') setBereich(value as '' | PrivBereich)
          }}
        />
      </div>
      {query.isError && (
        <p style={{ fontSize: 13, color: 'var(--color-danger, #C72626)' }}>Konnte private Ausgaben nicht laden.</p>
      )}
      <table style={{ width: '100%', borderCollapse: 'collapse' }}>
        <thead>
          <tr>
            <th style={{ ...th, width: 22 }} title="Ziehen zum Umsortieren" />
            <th style={{ ...th, textAlign: 'center', width: 36 }} title="Alle Posten an-/abwählen">
              <input type="checkbox" aria-label="Alle privaten Posten an-/abwählen" checked={allActive} disabled={activeWriting}
                ref={(el) => { if (el) el.indeterminate = someActive }} onChange={toggleAll} />
            </th>
            <th style={{ ...th, cursor: 'pointer' }} onClick={() => sortBy('name')}>Posten{arrow('name')}</th>
            <th style={{ ...th, textAlign: 'right', width: 104, cursor: 'pointer' }} onClick={() => sortBy('amt')}>€ / Monat{arrow('amt')}</th>
            <th style={{ ...th, textAlign: 'right', width: 104 }}>€ / Jahr</th>
            <th style={{ ...th, textAlign: 'right', width: 72, cursor: 'pointer' }} title="Letzte Abbuchung" onClick={() => sortBy('last')}>Zuletzt{arrow('last')}</th>
            <th style={{ ...th, textAlign: 'center', width: 90 }} title="Monatsverlauf">Verlauf</th>
            <th style={{ ...th, textAlign: 'center', width: 36 }} />
          </tr>
        </thead>
        <tbody>
          {/* KV/PV-Pflichtzeile (byte-treu): gesetzliche Kranken-/Pflegeversicherung, berechnet
              (kvMon, abhaengig von der Kinderzahl), nicht editierbar - daher das Schloss-Icon. */}
          <SummaryRow label="KV/PV" mon={kv} lock />
          {sorted.map((it) => (
            <PrivRow key={it.id} item={it} activeWriting={activeWriting} reorderPending={reorder.isPending}
              dragging={dragId === it.id} over={overId === it.id} onEditName={setEditingId}
              expanded={expandedId === it.id} onToggleExpand={() => setExpandedId((p) => (p === it.id ? null : it.id))}
              onDragStart={() => setDragId(it.id)} onDragEnd={() => { setDragId(null); setOverId(null) }}
              onDragOver={() => setOverId(it.id)} onDrop={() => onDrop(it.id)} />
          ))}
          <AddPrivRow />
          {/* 2a: bei aktivem Filter (Bereich ODER Suche) ein gefiltertes Subtotal passend zu den
              sichtbaren Zeilen + 'Alle aktiv'; die Gesamt-Subtotals (Lebenshaltung/Gruppen) beziehen
              sich aufs Gesamtbild und wuerden bei aktivem Filter verwirren (Codex-P2). */}
          {(bereich || search.trim())
            ? <SummaryRow label={`${bereich ? PRIV_BEREICH_LABELS[bereich] : 'Treffer'} (sichtbar, aktiv)`} mon={visibleActiveSum} />
            : anyActive && <SummaryRow label="Lebenshaltung (exkl. KV/PV)" mon={living} />}
          <SummaryRow label="Privat gesamt" mon={pM} bold />
          {!bereich && !search.trim() && groups.map(({ g, mon }) => <SummaryRow key={g} label={`${g} gesamt`} mon={mon} />)}
        </tbody>
        <tfoot>
          <tr style={{ borderTop: '1px solid var(--color-border)' }}>
            <td />
            <td />
            <td style={{ padding: '6px 8px', fontSize: 12, fontWeight: 700, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Summe</td>
            <td style={{ padding: '6px 8px', fontSize: 12, fontWeight: 700, textAlign: 'right', fontFamily: 'var(--font-mono, monospace)' }}>{fmtEur(pM)}</td>
            <td style={{ padding: '6px 8px', fontSize: 12, fontWeight: 700, textAlign: 'right', fontFamily: 'var(--font-mono, monospace)' }}>{fmtEur(pM * 12)}</td>
            <td colSpan={3} />
          </tr>
        </tfoot>
      </table>
      {!query.isLoading && items.length === 0 && (
        <div style={{ border: '1px dashed var(--color-border-strong)', background: 'var(--color-surface-raised)', padding: '20px 16px', textAlign: 'center', margin: '12px 0 0' }}>
          <div style={{ fontSize: 14, fontWeight: 700, color: 'var(--color-text-primary)' }}>Noch keine privaten Fixkosten</div>
          <p style={{ fontSize: 12.5, color: 'var(--color-text-secondary)', lineHeight: 1.5, margin: '6px auto 0', maxWidth: 460 }}>
            Trag oben deinen ersten Lebenshaltungs-Posten ein - z.B. <b>Miete Wohnung</b> oder <b>Strom</b>. Die gesetzliche KV/PV ist bereits fix enthalten.
          </p>
        </div>
      )}
    </div>
  )
}
