import { useState } from 'react'
import { AlertTriangle, ChevronDown, ChevronRight, Printer } from 'lucide-react'
import {
  useBeleglisteQuery,
  useVorsteuerBeleglisteQuery,
  type BelegItem,
  type PeriodParams,
  type VorsteuerBelegItem,
} from '@/lib/api/taxReport'
import type { UvaSelectionId } from './types'
import { periodLabel } from './uvaCalculations'
import { buildPrintHtml, printHtml } from './uvaPrint'

const eur = (n: number | null) =>
  n == null ? '-' : new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(n)
const dt = (s: string) => (s ? s.split('-').reverse().join('.') : '-')

// '2026-Q1' -> {year, quarter}; '2026-04' -> {year, month}. Dieselbe Periodenlogik wie das Backend.
function periodParams(id: UvaSelectionId): PeriodParams {
  const [year, part] = id.split('-')
  if (part.startsWith('Q')) return { year: Number(year), quarter: Number(part.slice(1)) }
  return { year: Number(year), month: Number(part) }
}

// abziehbare Vorsteuer = die Toepfe, die in KZ 66 (inland), 67 (§13b) und 61 (i.g. Erwerb)
// einfliessen (review_auslands_ust / privat_ausgeschlossen sind NICHT abziehbar).
const VORSTEUER_ABZIEHBAR = new Set(['vorsteuer_inland', 'reverse_charge_13b', 'igerwerb_kz61'])

function MiniTable({
  head,
  rows,
}: {
  head: string[]
  rows: Array<Array<{ v: string; align?: 'right'; muted?: boolean }>>
}) {
  if (rows.length === 0) {
    return <p className="text-sm px-4 py-3" style={{ color: 'var(--color-text-placeholder)' }}>Keine Belege in diesem Zeitraum.</p>
  }
  return (
    <div className="overflow-x-auto" style={{ maxHeight: 320 }}>
      <table className="w-full min-w-[560px]" style={{ borderCollapse: 'collapse' }}>
        <thead>
          <tr style={{ borderBottom: '1px solid var(--color-border)' }}>
            {head.map((h, i) => (
              <th key={h} className="text-xs font-semibold uppercase tracking-[0.06em] px-4 py-2.5"
                style={{ color: 'var(--color-text-muted)', textAlign: i >= head.length - 2 ? 'right' : 'left', position: 'sticky', top: 0, background: 'var(--color-surface)' }}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((cells, ri) => (
            <tr key={ri} style={{ borderBottom: '1px solid var(--color-border)' }}>
              {cells.map((c, ci) => (
                <td key={ci} className="px-4 py-2.5 text-sm"
                  style={{ textAlign: c.align ?? 'left', color: c.muted ? 'var(--color-text-muted)' : 'var(--color-text-primary)', whiteSpace: c.align === 'right' ? 'nowrap' : 'normal' }}>{c.v}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function Einzelbelege({ selectedPeriod, isFinal, gesperrt = false }: { selectedPeriod: UvaSelectionId; isFinal: boolean; gesperrt?: boolean }) {
  const [open, setOpen] = useState(false)
  const params = periodParams(selectedPeriod)
  const income = useBeleglisteQuery(params, open)
  const vorsteuer = useVorsteuerBeleglisteQuery(params, open)

  const ausgang: BelegItem[] = (income.data?.belege ?? []).filter((b) => b.status === 'de_ustva')
  const vst: VorsteuerBelegItem[] = (vorsteuer.data?.belege ?? []).filter((b) => VORSTEUER_ABZIEHBAR.has(b.status))
  const loading = income.isLoading || vorsteuer.isLoading
  const error = income.isError || vorsteuer.isError
  // Druck aus dem eigenen UStVA-Rechner ist gesperrt, solange der Generator maßgeblich ist.
  const canPrint = open && !loading && !error && !gesperrt

  function handlePrint() {
    if (gesperrt) return
    const html = buildPrintHtml({
      title: `UStVA Einzelbelege - ${periodLabel(selectedPeriod)}`,
      subtitle: 'Aktueller Belegstand der Periode aus den Live-Beleglisten (kann von der eingereichten Meldung abweichen).',
      tables: [
        {
          title: `Deutsche Ausgangsumsaetze (${ausgang.length})`,
          head: ['Datum', 'Kunde', 'Netto', 'USt'],
          rows: ausgang.map((b) => [dt(b.date), b.customer_name ?? '-', eur(b.netto), eur(b.ust_amount)]),
        },
        {
          title: `Abziehbare Vorsteuer Kz.66/61/67 (${vst.length})`,
          head: ['Datum', 'Lieferant', 'Netto', 'Vorsteuer'],
          rows: vst.map((b) => [dt(b.date), b.vendor_name ?? '-', eur(b.netto), eur(b.vorsteuer_gewichtet)]),
        },
      ],
      note: 'Erzeugt aus Fynestra. Vor der Abgabe in Mein ELSTER plausibilisieren.',
    })
    printHtml(html)
  }

  return (
    <section className="mt-4" style={{ borderTop: '1px solid var(--color-border)', paddingTop: 16 }}>
      <div className="flex items-center justify-between gap-3">
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          className="inline-flex items-center gap-2 text-sm font-semibold"
          style={{ color: 'var(--color-text-primary)', background: 'transparent', border: 'none', cursor: 'pointer' }}
          aria-expanded={open}
        >
          {open ? <ChevronDown size={16} /> : <ChevronRight size={16} />}
          Einzelbelege {open ? 'ausblenden' : 'anzeigen'}
        </button>
        {canPrint && (
          <button
            type="button"
            onClick={handlePrint}
            className="inline-flex items-center gap-2 h-9 px-3 rounded-[var(--radius-sm)] text-sm font-semibold"
            style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', cursor: 'pointer' }}
            title="Einzelbeleg-Tabellen drucken oder als PDF speichern"
          >
            <Printer size={16} />
            Drucken
          </button>
        )}
      </div>

      {open && (
        <div className="mt-3 flex flex-col gap-5">
          {isFinal && (
            <div className="flex items-start gap-2 px-3 py-2 text-sm" style={{ background: 'var(--color-bg-subtle)', color: 'var(--color-text-muted)' }}>
              <AlertTriangle size={15} className="mt-0.5 shrink-0" style={{ color: 'var(--color-warning)' }} />
              Aktueller Belegstand der Periode - kann von der eingereichten Meldung abweichen (z.B. nachtraeglich stornierte Bestellungen).
            </div>
          )}

          {loading && <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>Belege werden geladen …</p>}

          {error && (
            <div className="flex items-start gap-2 px-3 py-2 text-sm" style={{ background: 'var(--color-bg-subtle)', color: 'var(--color-text-primary)' }}>
              <AlertTriangle size={15} className="mt-0.5 shrink-0" style={{ color: 'var(--color-danger)' }} />
              Belege konnten nicht geladen werden. Bitte erneut versuchen.
            </div>
          )}

          {!loading && !error && (
            <>
              <div>
                <h4 className="text-sm font-semibold mb-2" style={{ color: 'var(--color-text-primary)' }}>Deutsche Ausgangsumsaetze · {ausgang.length}</h4>
                <MiniTable
                  head={['Datum', 'Kunde', 'Netto', 'USt']}
                  rows={ausgang.map((b) => [
                    { v: dt(b.date) },
                    { v: b.customer_name ?? '-' },
                    { v: eur(b.netto), align: 'right' },
                    { v: eur(b.ust_amount), align: 'right' },
                  ])}
                />
              </div>

              <div>
                <h4 className="text-sm font-semibold mb-2" style={{ color: 'var(--color-text-primary)' }}>Abziehbare Vorsteuer (Kz.66/61/67) · {vst.length}</h4>
                <MiniTable
                  head={['Datum', 'Lieferant', 'Netto', 'Vorsteuer']}
                  rows={vst.map((b) => [
                    { v: dt(b.date) },
                    { v: b.vendor_name ?? '-' },
                    { v: eur(b.netto), align: 'right' },
                    { v: eur(b.vorsteuer_gewichtet), align: 'right' },
                  ])}
                />
              </div>
            </>
          )}
        </div>
      )}
    </section>
  )
}
