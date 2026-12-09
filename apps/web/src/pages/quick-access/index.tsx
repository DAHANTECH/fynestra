import { Link } from 'react-router-dom'
import {
  BarChart3, Building2, Calendar, Calculator, FilePlus2, FileSpreadsheet,
  FileText, Folder, LayoutDashboard, Package, Receipt, Users,
} from 'lucide-react'
import { PageContainer } from '@/components/layout/PageContainer'

const groups = [
  {
    title: 'Überblick',
    items: [
      { to: '/dashboard', label: 'Finanz-Cockpit', sub: 'Konto, Steuer, Fixkosten', Icon: LayoutDashboard },
      { to: '/reports', label: 'Auswertungen', sub: 'Klassifikation und USt-Auswertungen', Icon: BarChart3 },
    ],
  },
  {
    title: 'Buchhaltung',
    items: [
      { to: '/expenses', label: 'Ausgaben', sub: 'Vendor-Fixkosten und Betriebsausgaben', Icon: Building2 },
      { to: '/revenue', label: 'Kunden & Rechnungen', sub: 'Kundenstamm und Ausgangsrechnungen', Icon: Users },
      { to: '/rechnung-erstellen', label: 'Rechnung erstellen', sub: 'Neue Ausgangsrechnung', Icon: FilePlus2 },
      { to: '/documents', label: 'Belege', sub: 'Belegarchiv, Erfassung, Klärung, Export', Icon: Folder },
      { to: '/receipts', label: 'Belegprüfung', sub: 'Einzelbelege prüfen', Icon: FileText },
      { to: '/bookings', label: 'Bankbewegungen', sub: 'FYRST-Import und Zuordnung', Icon: Receipt },
    ],
  },
  {
    title: 'Steuern & Abgabe',
    items: [
      { to: '/tax-calendar', label: 'Steuerkalender', sub: 'Fristen und Nachweise', Icon: Calendar },
      { to: '/umsatzsteuer-voranmeldung', label: 'USt-Voranmeldung', sub: 'Voranmeldungsdaten', Icon: FileSpreadsheet },
      { to: '/steuerpaket', label: 'Steuerpaket vorbereiten', sub: 'Arbeitslisten und Exporte', Icon: Package },
      { to: '/tax', label: 'Abgeben & Abschluss', sub: 'Datenreife und Abgabe-Status', Icon: Receipt },
      { to: '/euer', label: 'EÜR', sub: 'Einnahmenüberschussrechnung', Icon: FileText },
      { to: '/bwa', label: 'Betriebswirtschaftliche Auswertung', sub: 'BWA', Icon: BarChart3 },
    ],
  },
  {
    title: 'Tools',
    items: [
      { to: '/calculator', label: 'Finanzrechner', sub: 'Rücklagen, Budget, Steuerprogression', Icon: Calculator },
    ],
  },
] as const

export default function QuickAccessPage() {
  return (
    <PageContainer title="Schnellzugriff" description="Alle wichtigen FYNESTRA-Funktionen an einem Ort">
      <div className="grid gap-4 grid-cols-1 lg:grid-cols-2">
        {groups.map(group => (
          <section
            key={group.title}
            className="rounded-[var(--radius-card)] p-4"
            style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
          >
            <div className="text-[11px] uppercase tracking-widest font-semibold mb-3" style={{ color: 'var(--color-text-muted)' }}>
              {group.title}
            </div>
            <div className="grid gap-2">
              {group.items.map(({ to, label, sub, Icon }) => (
                <Link
                  key={to}
                  to={to}
                  className="flex items-start gap-3 rounded-md p-3 no-underline"
                  style={{ color: 'var(--color-text-primary)', border: '1px solid var(--color-border)', background: 'var(--color-surface-raised)' }}
                >
                  <span
                    className="shrink-0 inline-flex items-center justify-center rounded-md"
                    style={{ width: 30, height: 30, color: 'var(--color-primary-600)', background: 'color-mix(in srgb, var(--color-primary-500) 12%, transparent)' }}
                  >
                    <Icon size={16} />
                  </span>
                  <span className="min-w-0">
                    <span className="block text-sm font-semibold">{label}</span>
                    <span className="block text-xs mt-0.5" style={{ color: 'var(--color-text-muted)' }}>{sub}</span>
                  </span>
                </Link>
              ))}
            </div>
          </section>
        ))}
      </div>
    </PageContainer>
  )
}
