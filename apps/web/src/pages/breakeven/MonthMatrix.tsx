import { useMemo, useState } from 'react'
import { useFirmCostsQuery, useToggleFirmFreq } from '@/lib/api/breakeven'
import { isOneOff } from '@/lib/breakeven/freq'
import { buildMonthMatrix, buildMonthMatrixPrintHtml, type MatrixItem, type MonthYear, type MtSort } from '@/lib/breakeven/monthMatrix'
import { costJumps, jumpTitle } from '@/lib/breakeven/costJumps'
import RhythmusBadge from './RhythmusBadge'
import BudgetBadge from './BudgetBadge'
import PrinterIcon from './PrinterIcon'

// Monats-Matrix (Anbieter x Monate) - byte-treu zu renderMonthTable (OHNE Kostensprung-Marker,
// die kommen in D5). Eigene Controls (Jahr 2025/2026, Suche, Typ-Filter, Sortierung) - getrennt
// von den Jahr-Tabellen-Filtern (byte-treu: ST.mtSearch/mtType vs ST.firmFilter/firmType).

const f0 = (n: number) => Math.round(n).toLocaleString('de-DE')

const chip = (active: boolean): React.CSSProperties => ({
  fontSize: 11, fontWeight: active ? 600 : 500, padding: '3px 11px', borderRadius: 20, cursor: 'pointer',
  border: `1px solid ${active ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
  background: active ? 'var(--color-primary-500)' : 'var(--color-surface)',
  color: active ? 'var(--color-cta-fg)' : 'var(--color-text-muted)',
})
const cellInput: React.CSSProperties = {
  padding: '6px 8px', fontSize: 13, border: '1px solid var(--color-border)',
  background: 'var(--color-surface)', color: 'var(--color-text-primary)', borderRadius: 'var(--radius-sm)',
}
const mth: React.CSSProperties = { fontSize: 10, fontWeight: 600, color: 'var(--color-text-muted)', padding: '4px 6px', textAlign: 'right' }
const mtd = (kind: 'z' | 'pk' | 'jump' | ''): React.CSSProperties => ({
  fontSize: 11, padding: '4px 6px', textAlign: 'right',
  color: kind === 'z' ? 'var(--color-text-muted)' : kind === 'jump' ? 'var(--color-warning)' : kind === 'pk' ? 'var(--color-accent-text)' : 'var(--color-text-primary)',
  fontWeight: kind === 'pk' || kind === 'jump' ? 700 : 400,
  background: kind === 'jump' ? 'color-mix(in srgb, var(--color-warning) 18%, transparent)' : kind === 'pk' ? 'var(--color-primary-50)' : 'transparent',
  boxShadow: kind === 'jump' ? 'inset 0 0 0 1px var(--color-warning)' : undefined,
  cursor: kind === 'jump' ? 'help' : undefined,
})

const TYPES: Array<{ key: '' | 'mon' | 'jahr' | 'once'; label: string }> = [
  { key: '', label: 'Alle' }, { key: 'mon', label: 'Monatlich' }, { key: 'jahr', label: 'Jährlich' }, { key: 'once', label: 'Einmalig' },
]

export default function MonthMatrix({ jumpPct }: { jumpPct: number }) {
  const query = useFirmCostsQuery()
  const toggle = useToggleFirmFreq()
  const [year, setYear] = useState<MonthYear>('25')
  // month_amounts (echte Reihen) + mval (Jahres-Monatswert m{year}) mitgeben -> resolveMonthly
  // kann real -> legacy -> flach aufloesen (jeder Posten bekommt eine Reihe statt leerer Balken).
  const items: MatrixItem[] = useMemo(
    () => (query.data?.items ?? []).map((it) => ({
      id: it.id, name: it.name, category: it.category, active: it.active, once: it.once,
      freq_override: it.freq_override, mkey: it.mkey, month_amounts: it.month_amounts, mval: it[`m${year}`],
    })),
    [query.data, year],
  )
  const [search, setSearch] = useState('')
  const [type, setType] = useState<'' | 'mon' | 'jahr' | 'once'>('')
  const [sort, setSort] = useState<MtSort>('sum')
  const [dir, setDir] = useState<1 | -1>(-1)
  // 1a: Nur-Aktive-Toggle auch in der Monatsansicht (Fachregel - fehlte hier). Eigener State,
  // byte-treu zum bestehenden Muster getrennter Monats-Controls; wirkt via buildMonthMatrix auch
  // auf Spalten-/Gesamtsummen (nicht nur dimmen).
  const [onlyActive, setOnlyActive] = useState(false)

  const mx = useMemo(() => buildMonthMatrix(items, { year, search, type, sort, dir, onlyActive }), [items, year, search, type, sort, dir, onlyActive])
  // Kostensprung-Marker nur in der 2026-Matrix (byte-treu: Spruenge sind 2026-basiert).
  const jumpCi = useMemo(() => {
    const map = new Map<string, number>()
    if (year === '26') for (const j of costJumps(items, jumpPct)) map.set(j.id, j.ci)
    return map
  }, [items, jumpPct, year])

  // Einmalig-Toggle: Klick aufs Badge fixiert/loest "einmalig" - schreibt jetzt freq_override
  // (EINE Wahrheit mit der Jahres-Tabelle, kein separates once-Flag mehr): einmalig -> '' (auto),
  // sonst -> 'once'. Fokussierter PATCH /freq (nur diese Spalte), isPending serialisiert die Toggles.
  const toggleOnce = (it: MatrixItem) => {
    if (toggle.isPending) return
    toggle.mutate({ id: it.id, freq_override: isOneOff(it.once, it.freq_override) ? '' : 'once' })
  }

  const sortBy = (k: MtSort) => {
    if (sort === k) setDir((d) => (d * -1) as 1 | -1)
    else { setSort(k); setDir(k === 'name' || k === 'type' ? 1 : -1) }
  }
  // A2: neutraler Doppelpfeil an sortierbaren Spalten, aktive Richtung als ▲/▼ (byte-treu zum
  // Sortier-Indikator der Jahres-Tabelle FirmCostList).
  const arrow = (k: MtSort) => (sort === k ? (dir > 0 ? ' ▲' : ' ▼') : ' ⇅')

  // 1b: aktuelle (gefilterte) Monatsmatrix drucken / als PDF speichern - aus dieser Ansicht heraus
  // (Fachregel). window.open MUSS synchron im Click-Handler stehen (User-Gesture), sonst blockt
  // der Browser das Popup. Druckt EXAKT die sichtbare Matrix (mx) inkl. der aktiven Filter (Untertitel).
  const printMatrix = () => {
    const parts: string[] = []
    if (onlyActive) parts.push('nur aktive')
    if (type) parts.push(`Typ: ${TYPES.find((t) => t.key === type)?.label ?? type}`)
    if (search.trim()) parts.push(`Suche: ${search.trim()}`)
    const note = parts.length ? `Gefiltert: ${parts.join(' · ')}` : 'Alle Posten'
    const w = window.open('', '_blank')
    if (!w) return // Popup geblockt - nutzer-initiiert, kein stiller Fehlerpfad
    w.document.write(buildMonthMatrixPrintHtml(mx, { year, filterNote: note }))
    w.document.close()
    w.focus()
    w.print()
  }

  return (
    <div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', marginBottom: 10 }}>
        <div style={{ display: 'flex', gap: 6 }}>
          {/* Jahresauswahl für die verfügbaren Monatsmatrizen. */}
          {(['24', '25', '26'] as MonthYear[]).map((y) => (
            <button key={y} type="button" style={chip(year === y)} onClick={() => setYear(y)}>20{y}</button>
          ))}
        </div>
        <div style={{ position: 'relative' }}>
          <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Suchen..."
            style={{ ...cellInput, width: 180, paddingRight: search ? 26 : 8 }} aria-label="Monatsmatrix suchen" />
          {search && (
            <button type="button" onClick={() => setSearch('')} aria-label="Suche leeren"
              style={{ position: 'absolute', right: 6, top: '50%', transform: 'translateY(-50%)', border: 'none', background: 'none', cursor: 'pointer', color: 'var(--color-text-muted)', fontSize: 14 }}>✕</button>
          )}
        </div>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
          {TYPES.map((t) => <button key={t.key} type="button" style={chip(type === t.key)} onClick={() => setType(t.key)}>{t.label}</button>)}
          {/* 1a: Nur-Aktive-Toggle (gekuendigte ausblenden) - wie in der Jahresansicht. */}
          <span style={{ width: 1, alignSelf: 'stretch', background: 'var(--color-border)', margin: '0 4px' }} />
          <button type="button" style={chip(onlyActive)} onClick={() => setOnlyActive((v) => !v)}
            title="Nur aktive Posten zeigen (gekündigte ausblenden)">Nur aktive</button>
        </div>
        {/* 1b: Diese Monatsansicht drucken / als PDF speichern - aus dieser Ansicht heraus. */}
        <button type="button" style={{ ...chip(false), marginLeft: 'auto', display: 'inline-flex', alignItems: 'center', gap: 5 }}
          onClick={printMatrix} title="Diese Monatsansicht drucken oder als PDF speichern">
          <PrinterIcon /> Drucken
        </button>
      </div>

      <div style={{ overflowX: 'auto' }}>
        <table style={{ borderCollapse: 'collapse', width: '100%', minWidth: year === '26' ? 520 : 760 }}>
          <thead>
            <tr>
              {/* A3: explizit nach aktiv/inaktiv sortierbar (gekündigte ans Ende oder nach oben holen). */}
              <th style={{ ...mth, textAlign: 'center', textTransform: 'uppercase', cursor: 'pointer', width: 44 }}
                title="Nach aktiv/inaktiv sortieren" onClick={() => sortBy('active')}>Aktiv{arrow('active')}</th>
              <th style={{ fontSize: 11, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)', padding: '4px 6px', textAlign: 'left', cursor: 'pointer' }}
                onClick={() => sortBy('name')}>Anbieter{arrow('name')}</th>
              {/* A2: Typ jetzt sortierbar (nach Rhythmus freq.t). */}
              <th style={{ ...mth, textAlign: 'center', textTransform: 'uppercase', cursor: 'pointer' }}
                title="Nach Rhythmus sortieren" onClick={() => sortBy('type')}>Typ{arrow('type')}</th>
              {mx.months.map((m) => <th key={m} style={mth}>{m}</th>)}
              <th style={{ ...mth, textTransform: 'uppercase', cursor: 'pointer' }} onClick={() => sortBy('sum')}>Summe 20{year}{arrow('sum')}</th>
            </tr>
          </thead>
          <tbody>
            {mx.rows.length === 0 && (
              <tr><td colSpan={mx.months.length + 4} style={{ padding: 8, fontSize: 13, color: 'var(--color-text-muted)' }}>Keine Treffer.</td></tr>
            )}
            {mx.rows.map((r) => (
              <tr key={r.item.id} style={{ opacity: r.active ? 1 : 0.5 }}>
                {/* A3: Aktiv-Status explizit (nicht nur über die Opacity) - Punkt + a11y-Label. */}
                <td style={{ padding: '4px 6px', textAlign: 'center' }} title={r.active ? 'aktiv' : 'gekündigt/inaktiv'}>
                  <span role="img" aria-label={r.active ? 'aktiv' : 'inaktiv'}
                    style={{ display: 'inline-block', width: 8, height: 8, borderRadius: '50%', verticalAlign: 'middle',
                      background: r.active ? 'var(--color-primary-500)' : 'transparent', border: r.active ? 'none' : '1px solid var(--color-text-muted)' }} />
                </td>
                <td style={{ fontSize: 12, padding: '4px 6px', color: 'var(--color-text-primary)', whiteSpace: 'nowrap', maxWidth: 200, overflow: 'hidden', textOverflow: 'ellipsis' }} title={r.name}>{r.name}<BudgetBadge mkey={r.item.mkey} /></td>
                <td style={{ padding: '4px 6px', textAlign: 'center' }}>
                  <button type="button" onClick={() => toggleOnce(r.item)} disabled={toggle.isPending}
                    title={isOneOff(r.item.once, r.item.freq_override) ? 'Als einmalig fixiert - Klick: zurück zu automatisch' : (r.freq.cat === 'once' ? 'Automatisch erkannt: Einmalkauf - Klick: manuell fixieren' : 'Klick: als einmalige Ausgabe markieren')}
                    style={{ border: 'none', background: 'none', cursor: 'pointer', padding: 0 }}>
                    <RhythmusBadge freq={r.freq} />
                  </button>
                </td>
                {r.arr.map((v, i) => {
                  const isJump = jumpCi.get(r.item.id) === i && v > 0
                  const kind = isJump ? 'jump' : v <= 0 ? 'z' : (r.median > 0 && v > r.median * 1.3 ? 'pk' : '')
                  const jt = isJump ? jumpTitle({ id: r.item.id, name: r.name, cur: v, med: r.median, ci: i, mon: `${mx.months[i]} 2026`, pct: Math.round((v / r.median - 1) * 100) }) : undefined
                  return <td key={i} style={mtd(kind)} title={jt}>{v > 0 ? f0(v) : '·'}</td>
                })}
                <td style={{ ...mtd(''), fontWeight: 700 }}>{f0(r.sum)}</td>
              </tr>
            ))}
          </tbody>
          {mx.rows.length > 0 && (
            <tfoot>
              <tr style={{ borderTop: '2px solid var(--color-border)', fontWeight: 700 }}>
                <td />
                <td style={{ fontSize: 11, padding: '4px 6px', color: 'var(--color-text-muted)' }}>Summe /Mon</td>
                <td />
                {mx.colSums.map((c, i) => <td key={i} style={{ ...mtd(''), fontWeight: 600 }}>{c > 0 ? f0(c) : '·'}</td>)}
                <td style={{ ...mtd(''), fontWeight: 700 }}>{f0(mx.grand)}</td>
              </tr>
            </tfoot>
          )}
        </table>
      </div>
    </div>
  )
}
