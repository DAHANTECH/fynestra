import {
  useFirmCostsQuery, usePrivCostsQuery, useBreakevenSettingQuery,
} from '@/lib/api/breakeven'
import type { YearKey } from '@/lib/breakeven/engine'
import { rhythmusBefunde, summeAbweichung, type RhythmusBefund } from '@/lib/breakeven/costAudit'
import { firmCtrlGroups, privLebensbereichGroups } from './breakevenView'
import TableExportMenu from './TableExportMenu'

// Kosten-Audit-Ueberblick (byte-treu renderOverview): read-only Gruppierung der AKTIVEN Fixkosten -
// Firma nach Kontrollierbarkeit (ctrl), Privat nach Lebensbereich. Auf-/Zuklappen uebernimmt der
// Bearbeiten/Ueberblick-Schalter in index.tsx. Das Export-Dropdown ist die gemeinsame TableExportMenu-
// Komponente (table='audit'), dieselbe wie an den Firma-/Privat-Tabellen.

const fmtEur = (n: number) => (Number.isFinite(n) ? Math.round(n).toLocaleString('de-DE') + ' €' : '-')
const f0 = (n: number) => Math.round(n).toLocaleString('de-DE')

// F5: Gesamtsumme je Spalte (Firma / Privat).
function TotalRow({ label, sum }: { label: string; sum: number }) {
  return (
    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginTop: 6, paddingTop: 4, borderTop: '1.5px solid var(--color-border)' }}>
      <span style={{ fontSize: 11, fontWeight: 700, color: 'var(--color-text-primary)' }}>{label}</span>
      <span style={{ fontSize: 12, fontWeight: 700, fontFamily: 'var(--font-mono, monospace)', color: 'var(--color-text-primary)' }}>{fmtEur(sum)}</span>
    </div>
  )
}

function OverviewGroup({ head, sum, rows }: { head: string; sum: number; rows: Array<{ name: string; v: number }> }) {
  return (
    <div style={{ marginBottom: 8 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 3 }}>
        <span style={{ fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)' }}>{head}</span>
        <span style={{ fontSize: 11, fontWeight: 700, fontFamily: 'var(--font-mono, monospace)', color: 'var(--color-text-primary)' }}>{fmtEur(sum)}</span>
      </div>
      {rows.map((r, i) => (
        <div key={i} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 11, padding: '1px 0', color: 'var(--color-text-muted)' }}>
          <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{r.name}</span>
          <span style={{ fontFamily: 'var(--font-mono, monospace)' }}>{f0(r.v)}</span>
        </div>
      ))}
    </div>
  )
}

const YEARS: YearKey[] = ['24', '25', '26']

// Rhythmus-Prüfung: meldet Posten, deren gespeicherter Monatswert nicht zum echten Zahlungsmuster
// passt. Bewusst ohne Automatik - ein unterjährig gestarteter Posten (Miete ab Mai) ist zu Recht
// auffällig, ohne falsch zu sein. Deshalb beide Zahlen zeigen und den Menschen entscheiden lassen.
function RhythmusPruefung({ befunde }: { befunde: RhythmusBefund[] }) {
  if (befunde.length === 0) return null
  const summe = summeAbweichung(befunde)
  return (
    <div style={{ marginTop: 20, paddingTop: 12, borderTop: '1px solid var(--color-border)' }}>
      <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--color-text-primary)', marginBottom: 4 }}>
        Rhythmus-Prüfung ({befunde.length})
      </div>
      <div style={{ fontSize: 12, color: 'var(--color-text-muted)', lineHeight: 1.5, marginBottom: 10 }}>
        Bei diesen Posten weicht der gespeicherte Monatswert vom Durchschnitt der echten Zahlungen ab.
        Die Jahressicht rechnet den Monatswert mal zwölf, deshalb wirkt sich das voll auf den Break-Even
        aus - zusammen <b style={{ color: 'var(--color-text-secondary)' }}>{fmtEur(summe)}</b> im Jahr.
        Eine Abweichung ist nicht automatisch ein Fehler: Ein Posten, der erst mitten im Jahr beginnt,
        gehört zu Recht hierher. Geändert wird in der Ansicht <b>Bearbeiten</b>.
      </div>
      {befunde.map((b) => (
        <div key={`${b.id}-${b.jahr}`} style={{ display: 'flex', justifyContent: 'space-between', gap: 12, fontSize: 11, padding: '2px 0', color: 'var(--color-text-muted)' }}>
          <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
            {b.name}
            <span style={{ marginLeft: 6, fontSize: 10 }}>
              {b.monateMitZahlung}/{b.monateErfasst} Monate
            </span>
          </span>
          <span style={{ fontFamily: 'var(--font-mono, monospace)', whiteSpace: 'nowrap' }}>
            {f0(b.gespeichert)} statt {f0(b.ausReihe)}
            {b.faktor !== null && ` · ${b.faktor.toFixed(1)}×`}
          </span>
        </div>
      ))}
    </div>
  )
}

export default function KostenAuditOverview(
  { year, jumpPct, onYear }: { year: YearKey; jumpPct: number; onYear: (y: YearKey) => void },
) {
  const firmQ = useFirmCostsQuery()
  const privQ = usePrivCostsQuery()
  const settingQ = useBreakevenSettingQuery()

  if (firmQ.isError || privQ.isError || settingQ.isError) {
    return <div style={{ fontSize: 13, color: 'var(--color-danger, #C72626)' }}>Konnte Kosten-Audit nicht laden.</div>
  }
  if (!firmQ.data || !privQ.data || !settingQ.data) {
    return <div style={{ fontSize: 13, color: 'var(--color-text-muted)' }}>Kosten-Audit wird berechnet…</div>
  }

  const setting = settingQ.data
  const firm = firmQ.data.items
  const priv = privQ.data.items
  const firmGroups = firmCtrlGroups(firm, year, 'active')
  const privGroups = privLebensbereichGroups(priv, setting.kinder, 'active')

  return (
    <div>
      {/* Kopf: Jahres-Label + Umschalter (gleicher globaler year-State wie der Seitenkopf, keine zweite
          Wahrheit) - macht im Ueberblick jederzeit sichtbar, fuer welches Planjahr die Summen gelten. */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap', marginBottom: 10 }}>
        <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, flexWrap: 'wrap' }}>
          <span style={{ fontSize: 14, fontWeight: 700, color: 'var(--color-text-primary)' }}>Fixkosten-Überblick</span>
          <span style={{ fontSize: 11.5, color: 'var(--color-text-muted)' }}>
            Planjahr <b style={{ color: 'var(--color-text-secondary)' }}>20{year}</b>
            {' · '}{year === '26' ? 'laufendes Jahr (Ist, Teiljahr)' : 'abgeschlossenes Jahr'}
          </span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <div style={{ display: 'inline-flex', border: '1px solid var(--color-border-strong)', borderRadius: 'var(--radius-sm)', overflow: 'hidden' }}>
            {YEARS.map((y, i) => (
              <button key={y} type="button" onClick={() => onYear(y)}
                aria-pressed={year === y} title={`Planjahr 20${y} anzeigen`}
                style={{ padding: '4px 12px', fontSize: 12, fontWeight: year === y ? 600 : 400, cursor: 'pointer',
                  border: 0, borderLeft: i > 0 ? '1px solid var(--color-border)' : 0,
                  background: year === y ? 'var(--color-primary-500)' : 'var(--color-surface)',
                  color: year === y ? 'var(--color-cta-fg)' : 'var(--color-text-secondary)' }}>
                20{y}
              </button>
            ))}
          </div>
          <TableExportMenu table="audit" year={year} jumpPct={jumpPct} />
        </div>
      </div>
      {/* D: Onboarding-Satz fuer Erstnutzer - erklaert die read-only Gruppierung + wo man aendert. */}
      <div style={{ fontSize: 12, color: 'var(--color-text-muted)', lineHeight: 1.5, marginBottom: 14 }}>
        Nur-Lese-Überblick deiner aktiven Fixkosten, gruppiert: <b>Firma</b> nach Kontrollierbarkeit (steuerbar vs. fix), <b>Privat</b> nach Lebensbereich. So siehst du auf einen Blick, wohin dein Geld fliesst und welche Kostenblöcke am schwersten wiegen - geändert wird in der Ansicht <b>Bearbeiten</b>, hier nur angeschaut.
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 18 }}>
        <div>
          <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--color-text-primary)', marginBottom: 6 }}>Firma (nach Kontrollierbarkeit)</div>
          {firmGroups.map((g) => <OverviewGroup key={g.key} head={g.label} sum={g.sum} rows={g.rows} />)}
          <TotalRow label="Firma gesamt" sum={firmGroups.reduce((s, g) => s + g.sum, 0)} />
        </div>
        <div>
          <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--color-text-primary)', marginBottom: 6 }}>Privat (nach Lebensbereich)</div>
          {privGroups.map((g) => <OverviewGroup key={g.key} head={g.label} sum={g.sum} rows={g.rows} />)}
          <TotalRow label="Privat gesamt" sum={privGroups.reduce((s, g) => s + g.sum, 0)} />
        </div>
      </div>
      <RhythmusPruefung befunde={rhythmusBefunde(firm, year)} />
    </div>
  )
}
