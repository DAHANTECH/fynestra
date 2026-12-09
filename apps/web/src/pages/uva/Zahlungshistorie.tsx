import { useState } from 'react'
import { AlertTriangle, CheckCircle2, ChevronDown, ChevronRight, Clock, FileCheck } from 'lucide-react'
import { useZahlungshistorieQuery, type ZahlungsStatus } from '@/lib/api/steuerpaket'
import type { UvaSelectionId } from './types'
import { periodLabel } from './uvaCalculations'

const eur = (n: number | null) =>
  n == null ? '-' : new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(n)
const dt = (s?: string | null) => (s ? s.split('-').reverse().join('.') : '-')

const STATUS: Record<ZahlungsStatus, { label: string; bg: string; fg: string; icon: typeof CheckCircle2 }> = {
  bezahlt:     { label: 'bezahlt',     bg: 'var(--status-active-bg)', fg: 'var(--status-active-fg)', icon: CheckCircle2 },
  eingereicht: { label: 'eingereicht', bg: 'var(--color-bg-subtle)',  fg: 'var(--color-text-muted)', icon: FileCheck },
  vorlaeufig:  { label: 'vorlaeufig',  bg: 'var(--status-linked-bg)', fg: 'var(--status-linked-fg)', icon: Clock },
}

function StatusBadge({ status }: { status: ZahlungsStatus }) {
  const s = STATUS[status]
  const Icon = s.icon
  return (
    <span className="inline-flex items-center gap-1.5 h-6 px-2.5 rounded-full text-xs font-semibold"
      style={{ background: s.bg, color: s.fg }}>
      <Icon size={13} />
      {s.label}
    </span>
  )
}

function SummenKachel({ label, value, sub }: { label: string; value: number | null; sub: string }) {
  return (
    <section
      className="rounded-[var(--radius-card)] p-5 flex flex-col gap-2"
      style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', boxShadow: 'var(--shadow-card)' }}
    >
      <span className="text-sm font-semibold" style={{ color: 'var(--color-text-muted)' }}>{label}</span>
      <strong className="text-3xl tabular-nums" style={{ color: 'var(--color-text-primary)' }}>{eur(value)}</strong>
      <span className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>{sub}</span>
    </section>
  )
}

export function Zahlungshistorie({
  year,
  selectedPeriod,
  selectableIds,
  onSelect,
  selectionStatus,
}: {
  year: number
  selectedPeriod: UvaSelectionId
  selectableIds: Set<string>
  onSelect: (id: UvaSelectionId) => void
  // Status der aktuell gewaehlten Periode (final/vorlaeufig + Quelle) - dient als Legende
  // im Akkordeon-Kopf der Zahlungshistorie. null, solange keine Periode geladen ist.
  selectionStatus?: { isFinal: boolean; sourceLabel: string } | null
}) {
  const [open, setOpen] = useState(false)
  // year = laufendes Jahr; bestimmt nur, fuer welches Jahr die offenen Monate (Live-Rollup)
  // berechnet werden. Gemeldete Quartale liefert der Endpoint jahresuebergreifend.
  const query = useZahlungshistorieQuery(year)
  if (query.isLoading || query.isError || !query.data) return null
  const { entries, summe_bezahlt, summe_eingereicht, summe_vorlaeufig } = query.data
  if (entries.length === 0) return null

  return (
    <section className="rounded-[var(--radius-card)] overflow-hidden"
      style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', boxShadow: 'var(--shadow-card)' }}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center justify-between gap-3 p-5 text-left"
        style={{ background: 'transparent', border: 'none', cursor: 'pointer' }}
        aria-expanded={open}
      >
        <span className="flex items-center gap-2">
          {open ? <ChevronDown size={18} /> : <ChevronRight size={18} />}
          <span className="text-base font-semibold" style={{ color: 'var(--color-text-primary)' }}>Zahlungshistorie</span>
          <span className="text-sm" style={{ color: 'var(--color-text-muted)' }}>· {entries.length} Zeitraeume</span>
        </span>
        <span className="text-sm" style={{ color: 'var(--color-text-muted)' }}>{open ? 'ausblenden' : 'anzeigen'}</span>
      </button>

      {open && (
        <>
          {selectionStatus && (
            <div className="flex flex-wrap items-center gap-3 px-5 pt-5" style={{ borderTop: '1px solid var(--color-border)' }}>
              <span
                className="inline-flex items-center gap-2 h-8 px-3 rounded-full text-sm font-semibold"
                style={{
                  background: selectionStatus.isFinal ? 'var(--status-active-bg)' : 'var(--status-linked-bg)',
                  color: selectionStatus.isFinal ? 'var(--status-active-fg)' : 'var(--status-linked-fg)',
                }}
              >
                {selectionStatus.isFinal ? <CheckCircle2 size={15} /> : <AlertTriangle size={15} />}
                {selectionStatus.isFinal ? 'Eingereicht / final' : 'Vorläufig - nicht eingereicht'}
              </span>
              <span className="text-sm" style={{ color: 'var(--color-text-muted)' }}>{selectionStatus.sourceLabel}</span>
            </div>
          )}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 p-5" style={selectionStatus ? undefined : { borderTop: '1px solid var(--color-border)' }}>
            <SummenKachel label="Bereits bezahlt" value={summe_bezahlt} sub="Geleistete Zahlungen an das Finanzamt" />
            <SummenKachel label="Eingereicht gesamt" value={summe_eingereicht} sub="Gemeldete Zahllast aller Perioden" />
            <SummenKachel label="Offen (vorlaeufig)" value={summe_vorlaeufig} sub="Arbeitsstand, noch nicht gemeldet" />
          </div>

          <div className="overflow-x-auto" style={{ borderTop: '1px solid var(--color-border)' }}>
            <table className="w-full min-w-[680px]" style={{ borderCollapse: 'collapse' }}>
              <thead>
                <tr style={{ borderBottom: '1px solid var(--color-border)' }}>
                  {['Zeitraum', 'Zahllast (Kz.83)', 'Status', 'Eingereicht', 'Bezahlt am'].map((h, i) => (
                    <th key={h} className="text-xs font-semibold uppercase tracking-[0.06em] px-4 py-3"
                      style={{ color: 'var(--color-text-muted)', textAlign: i === 1 ? 'right' : 'left' }}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {entries.map((e) => {
                  const sel = e.period_label === selectedPeriod
                  const selectable = selectableIds.has(e.period_label)
                  return (
                    <tr key={e.period_label}
                      onClick={selectable ? () => onSelect(e.period_label as UvaSelectionId) : undefined}
                      className={selectable ? 'cursor-pointer' : ''}
                      style={{ borderBottom: '1px solid var(--color-border)', background: sel ? 'var(--color-bg-subtle)' : 'transparent' }}
                      onMouseEnter={(ev) => { if (selectable && !sel) ev.currentTarget.style.background = 'rgba(0,0,0,.02)' }}
                      onMouseLeave={(ev) => { if (selectable && !sel) ev.currentTarget.style.background = 'transparent' }}>
                      <td className="px-4 py-3 text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>{periodLabel(e.period_label)}</td>
                      <td className="px-4 py-3 text-sm tabular-nums" style={{ textAlign: 'right', color: (e.zahllast ?? 0) < 0 ? 'var(--color-success)' : 'var(--color-text-primary)' }}>{eur(e.zahllast)}</td>
                      <td className="px-4 py-3"><StatusBadge status={e.status} /></td>
                      <td className="px-4 py-3 text-sm" style={{ color: 'var(--color-text-muted)' }}>{dt(e.eingereicht_am)}</td>
                      <td className="px-4 py-3 text-sm" style={{ color: 'var(--color-text-muted)' }}>{dt(e.bezahlt_am)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  )
}
