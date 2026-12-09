import { useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { CheckCircle2, AlertTriangle, CircleDashed, ArrowRight, ExternalLink } from 'lucide-react'
import { PageContainer } from '@/components/layout/PageContainer'
import { useAppStore } from '@/app/store/appStore'
import { useTaxClassificationQuery } from '@/lib/api/taxReport'
import {
  useFilingsQuery, buildFilingIndex, filingKey, nachweisHref,
  type Filing, type FilingPeriod,
} from '@/lib/api/taxFiling'
import { useFristenQuelleQuery, type QuellFrist } from '@/lib/api/fristenQuelle'
import { buildPeriodParams } from '@/lib/period'
import type { Verdikt } from '@/pages/tax-package/ustvaForm'
import { buildCockpitRow, buildCockpitSummary, type CockpitGran, type CockpitRow } from './cockpit'
import { uvaQuellStatus, quellFristErledigt } from './uvaQuellStatus'

const eur = (n: number) =>
  new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR', minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n)

/** Kurzes Datum DD.MM.YYYY. */
function fmtKurz(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

/** Cockpit-Periode -> Schlüssel früherer tax_filing-Markierungen (nur noch für Nachweis-Links). */
function cockpitPeriod(gran: CockpitGran, periode: number, year: number): FilingPeriod {
  return { country: 'DE', kind: 'uva', periodYear: year, periodKind: gran, periodIndex: periode }
}

/**
 * Status-Kontext, durch die Cockpit-Ebenen gereicht. Der Abgabe-Status kommt nur aus der
 * einzigen Fristenquelle fristen.yaml (gepflegt im DATEV-Repo, hier nur gelesen).
 */
interface StatusCtl {
  /** Fristen aus fristen.yaml; null, solange/wenn die Quelle nicht lesbar ist. */
  fristen: QuellFrist[] | null
  /** Erstabfrage der Quelle läuft noch (sonst sähe "-" wie ein fertiger Stand aus). */
  laedt: boolean
  /** Frühere tax_filing-Markierungen: nur noch Quelle für bereits erfasste Nachweis-Links. */
  altNachweise: Map<string, Filing>
}

// Wortwahl je Granularitaet (reine Praesentation - die ZAHL kommt aus summary.erwartet,
// damit der Nenner nicht an zweiter Stelle hartkodiert wird).
const PERIODEN_WORT: Record<CockpitGran, string> = { quartal: 'Quartale', monat: 'Monate' }

type TaxQuery = ReturnType<typeof useTaxClassificationQuery>

const VERDIKT_STYLE: Record<Verdikt, { color: string; icon: typeof CheckCircle2; titel: string }> = {
  einreichbar:      { color: 'var(--color-success)',    icon: CheckCircle2,  titel: 'Datenstand einreichbar' },
  offen:            { color: 'var(--color-warning)',    icon: AlertTriangle, titel: 'Noch nicht abgabereif' },
  leer:             { color: 'var(--color-text-muted)', icon: CircleDashed,  titel: 'Keine Belege erfasst' },
  nicht_periodisch: { color: 'var(--color-text-muted)', icon: CircleDashed,  titel: 'Kein Voranmeldungszeitraum' },
}

function PeriodCard({ row, year, statusCtl }: { row: CockpitRow; year: number; statusCtl: StatusCtl }) {
  const sty = VERDIKT_STYLE[row.verdikt]
  const Icon = sty.icon
  const deeplink = `/steuerpaket`
  // Abgabe-Status aus fristen.yaml (derselbe Stand wie im Steuerkalender).
  const quell = statusCtl.fristen ? uvaQuellStatus(statusCtl.fristen, row.gran, row.periode, year) : null
  const erledigt = quellFristErledigt(quell?.haupt ?? null)
  const altNachweis = statusCtl.altNachweise.get(filingKey(cockpitPeriod(row.gran, row.periode, year)))?.nachweis_ref ?? null
  const altHref = altNachweis ? nachweisHref(altNachweis) : null
  return (
    <div
      style={{
        display: 'flex', flexDirection: 'column', gap: 10,
        padding: '16px 18px',
        borderRadius: 'var(--radius-card)',
        border: `1px solid ${erledigt ? 'var(--color-success)' : sty.color}`,
        background: 'var(--color-surface)',
      }}
    >
      <div className="flex items-center gap-2.5">
        <Icon size={20} style={{ color: sty.color, flexShrink: 0 }} />
        <span className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
          {row.label} {year}
        </span>
        <span className="text-[13px] ml-auto" style={{ color: 'var(--color-text-muted)' }}>{sty.titel}</span>
      </div>

      {/* Zahllast - nur bei 'einreichbar' belastbar; bei 'offen' ausdruecklich vorlaeufig. */}
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
          {row.verdikt === 'leer'
            ? 'Zahllast'
            : row.zahllastBelastbar
              ? (row.zahllast >= 0 ? 'Zahllast (an das Finanzamt)' : 'Erstattung')
              : 'Zahllast (vorläufig, untererfasst)'}
        </span>
        <span
          className="text-base font-semibold tabular-nums"
          style={{ color: row.verdikt === 'leer' ? 'var(--color-text-muted)' : (row.zahllastBelastbar ? 'var(--color-text-primary)' : 'var(--color-warning)') }}
        >
          {row.verdikt === 'leer' ? '-' : eur(row.zahllast)}
        </span>
      </div>

      {row.verdikt === 'offen' && (
        <ul className="list-disc pl-5 flex flex-col gap-0.5 text-[12px]" style={{ color: 'var(--color-text-muted)' }}>
          {row.gruende.map((g, i) => <li key={i}>{g}</li>)}
        </ul>
      )}
      {row.verdikt === 'leer' && (
        <p className="text-[12px]" style={{ color: 'var(--color-text-muted)' }}>
          Keine Belege in dieser Periode - entweder Nullmeldung oder fehlender Import.
        </p>
      )}

      {/* Abgabe-Status aus fristen.yaml. Unabhängig von der Datenreife: die Steuerberaterin
          kann eine Periode eingereicht haben, auch wenn lokal noch Belege offen sind. */}
      <div className="pt-1 flex flex-col gap-1" style={{ borderTop: '1px solid var(--color-border)' }}>
        {quell === null ? (
          <span className="text-[12px]" style={{ color: 'var(--color-text-muted)' }}>
            {statusCtl.laedt ? 'Abgabe-Status wird aus fristen.yaml geladen...' : '-'}
          </span>
        ) : quell.haupt ? (
          <span
            className="inline-flex items-center gap-1 text-[12px] font-medium"
            style={{ color: erledigt ? 'var(--color-success)' : 'var(--color-text-secondary)' }}
          >
            {erledigt ? <CheckCircle2 size={13} /> : <CircleDashed size={13} />}
            {erledigt ? 'Erledigt' : `Status: ${quell.haupt.status}`} laut fristen.yaml (fällig {fmtKurz(quell.haupt.faellig)})
          </span>
        ) : (
          <span className="text-[12px]" style={{ color: 'var(--color-text-muted)' }}>
            Kein Eintrag {quell.id} in fristen.yaml
          </span>
        )}
        {quell && quell.teile.length > 0 && (
          <ul className="flex flex-col gap-0.5 text-[12px]" style={{ color: 'var(--color-text-muted)' }}>
            {quell.teile.map((t) => (
              <li key={t.id} className="flex gap-1.5">
                {quellFristErledigt(t) ? <CheckCircle2 size={12} style={{ color: 'var(--color-success)', marginTop: 2, flexShrink: 0 }} /> : <CircleDashed size={12} style={{ marginTop: 2, flexShrink: 0 }} />}
                <span>{t.titel} ({t.status})</span>
              </li>
            ))}
          </ul>
        )}
        {altNachweis && (
          altHref ? (
            <a href={altHref} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 text-[12px] self-start" style={{ color: 'var(--color-primary-600)' }}>
              Nachweis (frühere Markierung) <ExternalLink size={11} />
            </a>
          ) : (
            <span className="text-[12px]" style={{ color: 'var(--color-text-muted)' }}>Nachweis (frühere Markierung): {altNachweis}</span>
          )
        )}
      </div>

      <Link
        to={deeplink}
        className="inline-flex items-center gap-1.5 text-[13px] mt-1 self-start"
        style={{ color: 'var(--color-primary-600)' }}
      >
        Im Steuerpaket öffnen
        <ArrowRight size={14} />
      </Link>
    </div>
  )
}

function CardSkeleton() {
  return (
    <div style={{ height: 140, borderRadius: 'var(--radius-card)', border: '1px solid var(--color-border)', background: 'var(--color-surface)' }}>
      <div className="animate-pulse h-full w-full" style={{ opacity: 0.4 }} />
    </div>
  )
}

/**
 * Praesentationsreine Sicht (KEINE eigenen Hooks): bekommt die fertigen Perioden-Queries
 * und rendert Jahres-Zusammenfassung + Periodenraster. Die Datenbeschaffung liegt bewusst
 * in den granularitaets-spezifischen Wrappern (QuartalsCockpit/MonatsCockpit), damit jede
 * Komponente eine FESTE Hook-Anzahl hat (Rules-of-Hooks-konform), ohne Trick.
 */
function CockpitView({ gran, year, queries, statusCtl }: { gran: CockpitGran; year: number; queries: TaxQuery[]; statusCtl: StatusCtl }) {
  const allLoaded = queries.every(qr => qr.data !== undefined)
  const rows = queries
    .map((qr, i) => (qr.data ? buildCockpitRow(gran, i + 1, qr.data) : null))
    .filter((r): r is CockpitRow => r !== null)
  const summary = allLoaded ? buildCockpitSummary(rows, gran) : null
  const wort = PERIODEN_WORT[gran]
  const gridClass = gran === 'quartal'
    ? 'grid grid-cols-1 lg:grid-cols-2 gap-4'
    : 'grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4'

  return (
    <>
      {/* Jahres-Zusammenfassung - Zahllast NUR der einreichbaren Perioden (ehrlich, nicht untererfasst). */}
      {summary && (
        <div className="flex flex-wrap items-center gap-x-8 gap-y-2 px-4 py-3 mb-5 rounded-[var(--radius-card)]"
          style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}>
          <div className="flex flex-col gap-0.5">
            <span style={{ fontSize: 10.5, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>Abgabereif</span>
            <span className="text-base font-bold tabular-nums" style={{ color: 'var(--color-text-primary)' }}>
              {summary.einreichbar} / {summary.erwartet} {wort}
            </span>
          </div>
          <div className="flex flex-col gap-0.5">
            <span style={{ fontSize: 10.5, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
              Zahllast {summary.alleEinreichbar ? 'gesamt' : `der einreichbaren ${wort}`}
            </span>
            <span className="text-base font-bold tabular-nums" style={{ color: 'var(--color-text-primary)' }}>
              {eur(summary.zahllastEinreichbar)}
            </span>
          </div>
          {!summary.alleEinreichbar && (
            <span className="text-[12px]" style={{ color: 'var(--color-text-muted)' }}>
              Offene oder leere {wort} sind nicht in der Summe enthalten.
            </span>
          )}
        </div>
      )}

      {queries.some(qr => qr.isError) && (
        <div className="rounded-[var(--radius-card)] px-4 py-3 text-sm mb-4"
          style={{ background: 'var(--color-surface)', color: 'var(--color-danger)', border: '1px solid var(--color-border)' }}>
          Mindestens eine Periode konnte nicht geladen werden (Backend nicht erreichbar).
        </div>
      )}

      <div className={gridClass}>
        {queries.map((qr, i) => {
          const periode = i + 1
          if (qr.isLoading) return <CardSkeleton key={periode} />
          if (qr.isError || !qr.data) {
            const fallbackLabel = gran === 'quartal' ? `Q${periode}` : `Monat ${periode}`
            return (
              <div key={periode} style={{ padding: '16px 18px', borderRadius: 'var(--radius-card)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-muted)', fontSize: 13 }}>
                {fallbackLabel} {year} - nicht geladen.
              </div>
            )
          }
          return <PeriodCard key={periode} row={buildCockpitRow(gran, periode, qr.data)} year={year} statusCtl={statusCtl} />
        })}
      </div>
    </>
  )
}

// Vier feste Perioden-Queries (Q1-Q4). Feste Anzahl + Reihenfolge -> Rules-of-Hooks-konform.
function QuartalsCockpit({ year, statusCtl }: { year: number; statusCtl: StatusCtl }) {
  const q1 = useTaxClassificationQuery(buildPeriodParams('quartal', year, 1, 1))
  const q2 = useTaxClassificationQuery(buildPeriodParams('quartal', year, 2, 1))
  const q3 = useTaxClassificationQuery(buildPeriodParams('quartal', year, 3, 1))
  const q4 = useTaxClassificationQuery(buildPeriodParams('quartal', year, 4, 1))
  return <CockpitView gran="quartal" year={year} queries={[q1, q2, q3, q4]} statusCtl={statusCtl} />
}

// Zwoelf feste Perioden-Queries (Jan-Dez). Feste Anzahl + Reihenfolge -> Rules-of-Hooks-konform
// (explizit ausgeschrieben statt Schleife, konsistent mit QuartalsCockpit).
function MonatsCockpit({ year, statusCtl }: { year: number; statusCtl: StatusCtl }) {
  const m1  = useTaxClassificationQuery(buildPeriodParams('monat', year, 1, 1))
  const m2  = useTaxClassificationQuery(buildPeriodParams('monat', year, 1, 2))
  const m3  = useTaxClassificationQuery(buildPeriodParams('monat', year, 1, 3))
  const m4  = useTaxClassificationQuery(buildPeriodParams('monat', year, 1, 4))
  const m5  = useTaxClassificationQuery(buildPeriodParams('monat', year, 1, 5))
  const m6  = useTaxClassificationQuery(buildPeriodParams('monat', year, 1, 6))
  const m7  = useTaxClassificationQuery(buildPeriodParams('monat', year, 1, 7))
  const m8  = useTaxClassificationQuery(buildPeriodParams('monat', year, 1, 8))
  const m9  = useTaxClassificationQuery(buildPeriodParams('monat', year, 1, 9))
  const m10 = useTaxClassificationQuery(buildPeriodParams('monat', year, 1, 10))
  const m11 = useTaxClassificationQuery(buildPeriodParams('monat', year, 1, 11))
  const m12 = useTaxClassificationQuery(buildPeriodParams('monat', year, 1, 12))
  return <CockpitView gran="monat" year={year} queries={[m1, m2, m3, m4, m5, m6, m7, m8, m9, m10, m11, m12]} statusCtl={statusCtl} />
}

export default function Page() {
  const selectedYear = useAppStore(s => s.selectedYear)
  // Granularitaet lokal; initial aus ?gran (Symmetrie zu tax-package), Default Quartal.
  const [searchParams] = useSearchParams()
  const [gran, setGran] = useState<CockpitGran>(searchParams.get('gran') === 'monat' ? 'monat' : 'quartal')

  // Abgabe-Status nur aus der einzigen Fristenquelle fristen.yaml (gelesen, nie geschrieben).
  // Frühere tax_filing-Markierungen dienen nur noch als Quelle bereits erfasster Nachweis-Links.
  const quelleQuery = useFristenQuelleQuery()
  const filingsQuery = useFilingsQuery(selectedYear)
  const altNachweise = useMemo(() => buildFilingIndex(filingsQuery.data?.filings ?? []), [filingsQuery.data])
  const statusCtl: StatusCtl = { fristen: quelleQuery.data?.fristen ?? null, laedt: quelleQuery.isPending, altNachweise }

  return (
    <PageContainer
      title="Abgeben & Abschluss"
      description={`Datenreife der Umsatzsteuer-Voranmeldungen ${selectedYear} (${gran === 'quartal' ? 'quartalsweise' : 'monatlich'})`}
    >
      {/* Ehrlicher Rahmen: Datenstand, NICHT Abgabe-Status (ADR-015). */}
      <div className="rounded-[var(--radius-card)] px-4 py-3 text-[13px] leading-relaxed mb-5"
        style={{ background: 'var(--color-surface)', color: 'var(--color-text-muted)', border: '1px solid var(--color-border)' }}>
        Diese Übersicht zeigt den <strong style={{ color: 'var(--color-text-primary)' }}>Datenstand</strong> der
        Umsatzsteuer-Voranmeldungen des Jahres - ob die erfassten Belege je {gran === 'quartal' ? 'Quartal' : 'Monat'} abgabereif
        sind. Die eigentliche Abgabe und der Jahresabschluss laufen über die Steuerberaterin; FYNESTRA reicht nicht selbst
        ein. Der <strong style={{ color: 'var(--color-text-primary)' }}>Abgabe-Status</strong> je Periode kommt aus der
        einzigen Fristenquelle fristen.yaml (DATEV-Ablage) - derselbe Stand wie im Steuerkalender. Gepflegt wird er dort.
      </div>

      {/* Granularitaets-Umschalter (Quartal/Monat) - gleiche Optik wie im Steuerpaket. */}
      <div className="flex flex-wrap items-center gap-2 mb-5">
        <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>Sicht:</span>
        {(['quartal', 'monat'] as const).map(g => {
          const active = gran === g
          return (
            <button
              key={g}
              type="button"
              onClick={() => setGran(g)}
              className="text-sm px-3 py-1 rounded-md cursor-pointer"
              style={{
                border: `1px solid ${active ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
                background: active
                  ? 'color-mix(in srgb, var(--color-primary-500) 10%, transparent)'
                  : 'var(--color-surface)',
                color: 'var(--color-text-primary)',
                fontWeight: active ? 600 : 400,
              }}
            >
              {g === 'quartal' ? 'Quartal' : 'Monat'}
            </button>
          )
        })}
        <span className="text-sm tabular-nums px-1" style={{ color: 'var(--color-text-muted)' }}>
          {selectedYear} <span className="text-xs">(Jahr via Topbar)</span>
        </span>
      </div>

      {quelleQuery.isError && (
        <div className="text-[13px] mb-3" style={{ color: 'var(--color-danger)' }}>
          {quelleQuery.data
            ? `Aktualisierung von fristen.yaml fehlgeschlagen (${(quelleQuery.error as Error | null)?.message}), angezeigt wird der zuletzt gelesene Stand.`
            : `Abgabe-Status nicht verfügbar: fristen.yaml nicht lesbar (${(quelleQuery.error as Error | null)?.message}).`}
        </div>
      )}
      {quelleQuery.data && quelleQuery.data.fehler.length > 0 && (
        <div className="text-[13px] mb-3" style={{ color: 'var(--color-warning)' }}>
          fristen.yaml enthält {quelleQuery.data.fehler.length} ungültige Einträge, die hier fehlen (Details im Steuerkalender).
        </div>
      )}
      {filingsQuery.isError && (
        <div className="text-[13px] mb-3" style={{ color: 'var(--color-text-muted)' }}>
          Frühere Nachweis-Links konnten nicht geladen werden.
        </div>
      )}

      {gran === 'quartal'
        ? <QuartalsCockpit year={selectedYear} statusCtl={statusCtl} />
        : <MonatsCockpit year={selectedYear} statusCtl={statusCtl} />}
    </PageContainer>
  )
}
