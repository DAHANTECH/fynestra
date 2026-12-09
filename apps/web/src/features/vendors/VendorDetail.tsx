import { useEffect, useRef, useMemo } from 'react'
import { Link } from 'react-router-dom'
import { useAppStore } from '@/app/store/appStore'
import { ROUTES } from '@/app/routes'
import { useExpensesQuery } from '@/lib/api/expenses'
import type { VendorRow } from '@/lib/api/types'

const RHYTHM_LABEL: Record<string, string> = {
  monthly: 'monatlich', yearly: 'jährlich', biannual: 'halbjährlich', onetime: 'einmalig',
}
const MONTH_NAME = ['Jan','Feb','Mär','Apr','Mai','Jun',
                    'Jul','Aug','Sep','Okt','Nov','Dez']

function fmt(n: number) {
  return n.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €'
}

function parseMonth(date: string): string {
  // 'YYYY-MM-DD' → 'Apr 2026'
  const [yr, mo] = date.split('-')
  return `${MONTH_NAME[parseInt(mo, 10) - 1]} ${yr}`
}

interface Props {
  vendor: VendorRow
  onClose: () => void
  onEdit?: (vendor: VendorRow) => void
}

export function VendorDetail({ vendor, onClose, onEdit }: Props) {
  const { selectedYear } = useAppStore()
  const { data: expenses = [], isLoading, isError } = useExpensesQuery({
    vendor_id: vendor.id,
    year: selectedYear,
    limit: 100,
  })
  const closeButtonRef = useRef<HTMLButtonElement>(null)

  // P2.2: Escape-Key schließt den Drawer
  useEffect(() => {
    const handler = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', handler)
    return () => document.removeEventListener('keydown', handler)
  }, [onClose])

  // P2.2: Initialer Focus auf Close-Button
  useEffect(() => { closeButtonRef.current?.focus() }, [])

  const istTotal = expenses.reduce((s, e) => s + e.amount_netto, 0)

  // Plan-vs-Ist: volle Beträge ohne biz_share-Gewichtung.
  const planYear = vendor.yearly_cost_brutto  // Jahresplan (ungewichtet)
  const rawDiff  = istTotal - planYear
  // Near-zero-Toleranz - Cent-Artefakte (+-0,05 EUR) als annähernd 0 behandeln
  const diff     = Math.abs(rawDiff) < 0.05 ? 0 : rawDiff

  // P2.2-Fix: isPartial nur für monthly/biannual sinnvoll
  // yearly/onetime haben naturgemäß wenige Buchungsmonate — das ist kein Teilzeitraum
  const isPartial = useMemo(() => {
    if (expenses.length === 0) return false
    const months = new Set(expenses.map(e => e.month))
    if (vendor.rhythm === 'yearly' || vendor.rhythm === 'onetime') return false
    if (vendor.rhythm === 'biannual') return months.size < 2
    return months.size < 12   // monthly: vollständig wenn 12 Monate
  }, [expenses, vendor.rhythm])

  const coveredLabel = useMemo(() => {
    if (expenses.length === 0) return ''
    const months = Array.from(new Set(expenses.map(e => e.month))).sort((a, b) => a - b)
    if (months.length === 1) return MONTH_NAME[months[0] - 1]
    return `${MONTH_NAME[months[0] - 1]}–${MONTH_NAME[months[months.length - 1] - 1]}`
  }, [expenses])

  // P2.9-Fix: Plan-Label rhythmus-adaptiv
  const planLabel = vendor.rhythm === 'onetime'
    ? 'Planwert (Einmalbetrag)'
    : 'Planwert (Jahr)'

  return (
    <>
      <div onClick={onClose} style={{
        position: 'fixed', inset: 0, background: 'var(--color-overlay-scrim)', zIndex: 40,
      }} />
      {/* P2.3: responsive Breite — kein Überlauf auf kleinen Screens */}
      <div
        role="dialog"
        aria-modal="true"
        aria-label={`Ausgabe: ${vendor.name}`}
        style={{
          position: 'fixed', top: 0, right: 0, bottom: 0,
          width: 'min(440px, 100vw)',
          background: 'var(--color-surface)',
          boxShadow: '-4px 0 24px rgba(0,0,0,0.12)',
          zIndex: 50, overflow: 'auto', padding: '1.5rem',
        }}
      >
        {/* Header */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '1.5rem' }}>
          <div>
            <h2 style={{ margin: 0, fontSize: 18, color: 'var(--color-text-primary)' }}>
              {vendor.name}
            </h2>
            {vendor.category_name && (
              <div style={{ fontSize: 12, color: 'var(--color-text-muted)', marginTop: 2 }}>
                {vendor.category_name}
              </div>
            )}
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
            {onEdit && (
              <button onClick={() => onEdit(vendor)} style={{
                background: 'var(--color-surface)', border: '1px solid var(--color-border)',
                borderRadius: 'var(--radius-md)', padding: '4px 10px', fontSize: 12,
                cursor: 'pointer', color: 'var(--color-text-primary)',
              }}>
                Bearbeiten
              </button>
            )}
            <button ref={closeButtonRef} onClick={onClose} aria-label="Drawer schließen" style={{
              background: 'none', border: 'none', fontSize: 20,
              cursor: 'pointer', color: 'var(--color-text-muted)', padding: '0 4px',
            }}>✕</button>
          </div>
        </div>

        {/* Meta — Plan-Stammdaten aus Legacy-API */}
        <div style={{ fontSize: 10, color: 'var(--color-text-muted)', marginBottom: '0.4rem', textTransform: 'uppercase', letterSpacing: '0.06em' }}>
          Plan-Stammdaten
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem', marginBottom: '1.5rem' }}>
          {[
            { label: 'Rhythmus',  value: RHYTHM_LABEL[vendor.rhythm] ?? vendor.rhythm },
            { label: 'Preis',     value: `${fmt(vendor.price_netto)}${vendor.has_override ? ' *' : ''}` },
            { label: 'Monatlich', value: fmt(vendor.monthly_cost_brutto) },
            { label: 'Jährlich',  value: fmt(vendor.yearly_cost_brutto) },
            { label: 'Status',    value: vendor.status },
          ].map(({ label, value }) => (
            <div key={label} style={{ background: 'var(--color-surface-raised)', borderRadius: 6, padding: '0.6rem 0.75rem' }}>
              <div style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>{label}</div>
              <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--color-text-primary)' }}>{value}</div>
            </div>
          ))}
        </div>

        {/* Ausgaben-Sektion */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginBottom: '0.75rem' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span style={{ fontSize: 14, fontWeight: 600, color: 'var(--color-text-primary)' }}>
              Buchungen {selectedYear}
            </span>
            {expenses.length > 0 && !isLoading && (
              <span style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>
                · erfasste Ist-Buchungen
              </span>
            )}
          </div>
          {/* Link zum Matching-Modul - zeigt alle offenen Zuordnungen (nicht nur diesen Posten). */}
          <Link to={ROUTES.documents} onClick={onClose}
            style={{ fontSize: 11, color: 'var(--color-accent-text)', textDecoration: 'none', whiteSpace: 'nowrap' }}
            title="Alle offenen Buchungen im Matching-Modul - nicht gefiltert auf diesen Posten">
            Alle Belege & Matching
          </Link>
        </div>

        {isLoading && (
          <p style={{ color: 'var(--color-text-muted)', fontSize: 14 }}>Lädt...</p>
        )}

        {isError && (
          <p style={{ color: 'var(--color-danger)', fontSize: 13 }}>
            Fehler beim Laden der v2-Expenses. Läuft apps/api auf Port 8001?
          </p>
        )}

        {!isLoading && !isError && expenses.length === 0 && (
          <p style={{ color: 'var(--color-text-muted)', fontSize: 14 }}>
            Keine Buchungen für {selectedYear} erfasst.
            <br />
            <span style={{ fontSize: 12 }}>
              Vendor in diesem Jahr nicht aktiv oder noch kein Import.
            </span>
          </p>
        )}

        {!isLoading && !isError && expenses.length > 0 && (
          <>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
              <thead>
                <tr style={{ borderBottom: '1px solid var(--color-border)', color: 'var(--color-text-muted)', textAlign: 'left' }}>
                  <th style={{ padding: '0.35rem 0.5rem' }}>Datum</th>
                  <th style={{ padding: '0.35rem 0.5rem', textAlign: 'right' }}>Betrag</th>
                  <th style={{ padding: '0.35rem 0.5rem' }}>Notiz</th>
                </tr>
              </thead>
              <tbody>
                {expenses.map(e => (
                  <tr key={e.id} style={{ borderBottom: '1px solid var(--color-border)' }}>
                    <td style={{ padding: '0.35rem 0.5rem', color: 'var(--color-text-muted)', whiteSpace: 'nowrap' }}>
                      {parseMonth(e.date)}
                    </td>
                    <td style={{ padding: '0.35rem 0.5rem', textAlign: 'right', fontWeight: 500, fontVariantNumeric: 'tabular-nums' }}>
                      {fmt(e.amount_netto)}
                    </td>
                    <td style={{ padding: '0.35rem 0.5rem', color: 'var(--color-text-muted)', fontSize: 11, maxWidth: 160, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
                        title={e.notes ?? undefined}>
                      {e.notes
                        ? e.notes.replace(/^[^|]+\|\s*/, '').slice(0, 40)  // Gegenpartei-Prefix entfernen
                        : '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr style={{ borderTop: '2px solid var(--color-border)', fontWeight: 700 }}>
                  <td style={{ padding: '0.4rem 0.5rem' }}>Gesamt {selectedYear}</td>
                  <td style={{ padding: '0.4rem 0.5rem', textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>
                    {fmt(istTotal)}
                  </td>
                  <td />
                </tr>
              </tfoot>
            </table>

          </>
        )}

        {/* Plan-vs-Ist - auch ohne Buchungen sichtbar wenn Planwert vorhanden */}
        {!isLoading && !isError && (planYear > 0 || istTotal > 0) && (
        <div style={{
          marginTop: '1rem',
          padding: '0.75rem',
          background: 'var(--color-surface-raised)',
          borderRadius: 'var(--radius-card)',
          border: '1px solid var(--color-border)',
          fontSize: 13,
        }}>
          <div style={{ fontSize: 10, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.06em', marginBottom: '0.5rem' }}>
            Plan vs. Ist {selectedYear}
          </div>
          <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 4 }}>
            <span style={{ color: 'var(--color-text-muted)' }}>{planLabel}</span>
            <span style={{ fontVariantNumeric: 'tabular-nums', fontWeight: 500, whiteSpace: 'nowrap' }}>{fmt(planYear)}</span>
          </div>
          <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6 }}>
            <span style={{ color: 'var(--color-text-muted)' }}>
              Ist{coveredLabel ? ` · ${coveredLabel}` : ''}
            </span>
            <span style={{ fontVariantNumeric: 'tabular-nums', fontWeight: 500, whiteSpace: 'nowrap' }}>{fmt(istTotal)}</span>
          </div>
          <div style={{ display: 'flex', justifyContent: 'space-between', borderTop: '1px solid var(--color-border)', paddingTop: 6 }}>
            <span style={{ color: 'var(--color-text-muted)' }}>
              Differenz
              {isPartial && <span style={{ fontSize: 10, marginLeft: 4, color: 'var(--color-text-muted)' }}>(Teilzeitraum)</span>}
            </span>
            <span style={{
              fontVariantNumeric: 'tabular-nums', fontWeight: 700, whiteSpace: 'nowrap',
              color: diff === 0 ? 'var(--color-text-muted)' : (diff > 0 ? 'var(--color-danger)' : (isPartial ? 'var(--color-text-secondary)' : 'var(--status-active-fg)'))
            }}>
              {diff === 0 ? '≈ 0,00 €' : `${diff > 0 ? '+' : ''}${fmt(diff)}`}
            </span>
          </div>
          {isPartial && (
            <p style={{ fontSize: 10, color: 'var(--color-text-muted)', marginTop: 4, marginBottom: 0 }}>
              Erfasste Buchungen decken nur {coveredLabel} - vollständiger Jahresvergleich nach Erfassung aller Monate.
            </p>
          )}
        </div>
        )}
      </div>
    </>
  )
}
