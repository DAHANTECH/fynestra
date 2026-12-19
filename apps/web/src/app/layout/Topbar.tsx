import { useAppStore } from '@/app/store/appStore'
import { AppearancePod } from './AppearancePod'
import { useLocation, useNavigate } from 'react-router-dom'
import { MODULES } from '@/app/modules/registry'
import { useCompanyProfileQuery } from '@/lib/api/companyProfile'
import { isDemo } from '@/lib/api/client'
import { MapPin, ReceiptText, Users } from 'lucide-react'

const YEARS = [2023, 2024, 2025, 2026, 2027]

function resolveOwnerName(profile: { inhaber?: string | null; company_name?: string | null } | null | undefined) {
  const owner = profile?.inhaber?.trim()
  if (owner) return owner
  const company = profile?.company_name?.trim()
  const ownerFromCompany = company?.match(/\bInh\.\s*(.+)$/i)?.[1]?.trim()
  return ownerFromCompany || company || ''
}

export function Topbar() {
  const { selectedYear, setYear } = useAppStore()
  const companyProfile = useCompanyProfileQuery()
  const location = useLocation()
  const navigate = useNavigate()
  const params = new URLSearchParams(location.search)
  const tabParam = params.get('tab')
  // Die statische Demo hat keine Aufzeichnung der Kundenansicht: Reiter dort nicht anbieten.
  const revenueTab = tabParam === 'rechnungen' || (tabParam === 'kundenansicht' && !isDemo) ? tabParam : 'kunden'
  const route = location.pathname.replace(/^\/+/, '') || 'dashboard'
  const currentModule = MODULES.find(module => module.route === route)
  const isRevenue = currentModule?.id === 'revenue'
  const isFinanceCockpit = currentModule?.id === 'dashboard' || currentModule?.id === 'finanz-cockpit'
  const ownerName = resolveOwnerName(companyProfile.data?.profile)
  const welcomeLabel = ownerName ? `Willkommen, ${ownerName}` : 'Willkommen'

  function setRevenueTab(tab: 'kunden' | 'rechnungen' | 'kundenansicht') {
    const next = new URLSearchParams(location.search)
    if (tab === 'kunden') next.delete('tab')
    else next.set('tab', tab)
    navigate({ pathname: '/revenue', search: next.toString() ? `?${next.toString()}` : '' })
  }

  return (
    <header
      className="flex items-center justify-between gap-3 shrink-0 px-5"
      style={{
        height: 'var(--topbar-height)',
        background: 'var(--color-topbar-bg)',
        borderBottom: '1px solid var(--color-topbar-border)',
      }}
    >
      <div className="min-w-0 flex-1">
        {isRevenue ? (
          <div
            role="tablist"
            aria-label="Kunden und Rechnungen"
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 3,
              padding: 3,
              borderRadius: 'var(--radius-card)',
              border: '1px solid var(--color-border)',
              background: 'var(--color-surface)',
              boxShadow: '0 1px 2px rgba(15, 23, 42, 0.04)',
            }}
          >
            {[
              { id: 'kunden' as const, title: 'Kunden', subtitle: 'Kundenstamm', Icon: Users },
              { id: 'rechnungen' as const, title: 'Rechnungen', subtitle: 'Ausgangsrechnungen', Icon: ReceiptText },
              { id: 'kundenansicht' as const, title: 'Karte & Empfänger', subtitle: 'Umkreis, Produkt, Brevo', Icon: MapPin },
            ].filter(item => !(isDemo && item.id === 'kundenansicht')).map(item => {
              const active = revenueTab === item.id
              const Icon = item.Icon
              return (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  id={`tab-${item.id}`}
                  aria-controls={`tabpanel-${item.id}`}
                  aria-selected={active}
                  onClick={() => setRevenueTab(item.id)}
                  style={{
                    minHeight: 40,
                    display: 'grid',
                    gridTemplateColumns: '18px minmax(0, 1fr)',
                    alignItems: 'center',
                    columnGap: 8,
                    padding: '4px 12px',
                    borderRadius: 'var(--radius-md)',
                    border: 'none',
                    background: active ? 'var(--color-primary-600)' : 'transparent',
                    color: active ? 'var(--color-text-primary)' : 'var(--color-text-muted)',
                    cursor: 'pointer',
                    textAlign: 'left',
                    minWidth: item.id === 'kunden' ? 142 : 190,
                  }}
                >
                  <Icon size={16} style={{ color: active ? 'var(--color-cta-fg)' : 'var(--color-text-muted)' }} />
                  <span style={{ display: 'grid', gap: 1, minWidth: 0 }}>
                    <span style={{ fontSize: 13, fontWeight: 850, lineHeight: 1.05, color: active ? 'var(--color-cta-fg)' : 'var(--color-text-primary)' }}>{item.title}</span>
                    <span style={{ fontSize: 11, lineHeight: 1.05, color: active ? 'color-mix(in srgb, var(--color-cta-fg) 82%, transparent)' : 'var(--color-text-muted)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{item.subtitle}</span>
                  </span>
                </button>
              )
            })}
          </div>
        ) : isFinanceCockpit ? (
          <div
            aria-label="Aktueller Bereich"
            style={{
              display: 'grid',
              gap: 2,
              alignContent: 'center',
              minHeight: 42,
              padding: '4px 0',
              color: 'var(--color-text-primary)',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, minWidth: 0, flexWrap: 'wrap' }}>
              <span style={{ fontSize: 15, fontWeight: 750, lineHeight: 1.05 }}>Finanzcockpit</span>
              <span style={{ fontSize: 15, fontWeight: 750, lineHeight: 1.05, color: 'var(--color-text-primary)' }}>-</span>
              <span style={{ fontSize: 15, lineHeight: 1.05, color: 'var(--color-text-primary)', fontWeight: 750 }}>
                {welcomeLabel}
              </span>
            </div>
            <span style={{ fontSize: 11, lineHeight: 1.05, color: 'var(--color-text-muted)' }}>
              Tracke und manage deine Finanzen
            </span>
          </div>
        ) : currentModule ? (
          <div
            aria-label="Aktueller Bereich"
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              minHeight: 38,
              padding: '4px 0',
              color: 'var(--color-text-primary)',
            }}
          >
            <span style={{ fontSize: 15, fontWeight: 750, lineHeight: 1.1 }}>{currentModule.label}</span>
          </div>
        ) : null}
      </div>

      <div className="flex items-center justify-end gap-3 shrink-0">
        {/* Jahres-Selektor (funktional, kein Appearance-Control) */}
        <select
          value={selectedYear}
          onChange={e => setYear(Number(e.target.value))}
          className="text-sm px-2 py-1 rounded-md cursor-pointer"
          style={{
            border: '1px solid var(--color-border)',
            background: 'var(--color-surface)',
            color: 'var(--color-text-primary)',
          }}
        >
          {YEARS.map(y => <option key={y} value={y}>{y}</option>)}
        </select>

        {/* Appearance Pod: Akzent + Hell/Dunkel + Sidebar-Stil */}
        <AppearancePod />
      </div>
    </header>
  )
}
