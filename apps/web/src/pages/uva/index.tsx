import { useGeneratorStatusQuery } from '@/lib/api/ustvaParitaet'
import { eigenerRechnerGesperrt, GENERATOR_SPERRE, istMonatszeitraum } from './paritaet'
import { ParitaetAbgleich } from './ParitaetAbgleich'
import { uvaProfileError } from './uvaExport'
import { useCompanyProfileQuery } from '@/lib/api/companyProfile'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import {
  AlertTriangle,
  CalendarDays,
  CheckCircle2,
  ChevronDown,
  Download,
  FileSpreadsheet,
  FileText,
  Printer,
  Send,
} from 'lucide-react'
import { useSearchParams } from 'react-router-dom'
import { PageContainer } from '@/components/layout/PageContainer'
import { uvaPeriodeAusSuche, zeitraumParams } from '@/lib/period'
import { useSteuerpaketPreviewQuery, useZahlungshistorieQuery } from '@/lib/api/steuerpaket'
import { useTaxClassificationQuery } from '@/lib/api/taxReport'
import { frischeAntwort, sperrLageAus } from './sperrHandlung'
import { SperrHinweis } from './SperrHinweis'
import type { UvaEvidenceStatus, UvaLineGroup, UvaSelectionId } from './types'
import { buildUvaSelectionFromPreview, periodLabel, withQuarterCoveredMonths } from './uvaCalculations'
import { uvaEvidenceItems, uvaSourceReference } from './uvaData'
import { buildUvaElsterXml, buildUvaExcelXml, encodeElsterXml, getUvaElsterXmlPeriod, uvaElsterXmlFilename, uvaExcelFilename } from './uvaExport'
import { buildPrintHtml, printHtml } from './uvaPrint'
import { Zahlungshistorie } from './Zahlungshistorie'
import { Einzelbelege } from './Einzelbelege'
import { ProtokollUpload } from '@/components/tax/ProtokollUpload'
import { protokollPeriode, saveExportSnapshot } from '@/lib/api/ustvaProtokoll'

const eur = (n: number) =>
  new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(n)

const num = (n: number) =>
  new Intl.NumberFormat('de-DE', { minimumFractionDigits: 0, maximumFractionDigits: 2 }).format(n)

const lineGroupOrder: UvaLineGroup[] = [
  'Steuerpflichtige Umsätze',
  'Steuerfreie Umsätze',
  'Reverse-Charge',
  'Abziehbare Vorsteuer',
  'Andere Steuerbeträge',
  'Anrechenbare Vorauszahlungen',
]

function HeaderButton({
  icon,
  label,
  onClick,
  title,
  disabled = false,
}: {
  icon: ReactNode
  label: string
  onClick: () => void
  title: string
  disabled?: boolean
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      className="inline-flex items-center gap-2 h-9 px-3 rounded-[var(--radius-sm)] text-sm font-semibold"
      style={{
        border: '1px solid var(--color-border)',
        background: 'var(--color-surface)',
        color: disabled ? 'var(--color-text-muted)' : 'var(--color-text-primary)',
        cursor: disabled ? 'not-allowed' : 'pointer',
        opacity: disabled ? 0.65 : 1,
      }}
      title={title}
    >
      {icon}
      {label}
    </button>
  )
}

function ExportMenu({
  items,
  title,
  disabled = false,
}: {
  title?: string
  items: { label: string; icon: ReactNode; onClick: () => void }[]
  disabled?: boolean
}) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement | null>(null)
  useEffect(() => {
    if (!open) return
    const onDoc = (event: MouseEvent) => {
      if (ref.current && !ref.current.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [open])

  return (
    <div ref={ref} className="relative">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        disabled={disabled}
        className="inline-flex items-center gap-2 h-9 px-3 rounded-[var(--radius-sm)] text-sm font-semibold"
        style={{
          border: '1px solid var(--color-border)',
          background: 'var(--color-surface)',
          color: disabled ? 'var(--color-text-muted)' : 'var(--color-text-primary)',
          cursor: disabled ? 'not-allowed' : 'pointer',
          opacity: disabled ? 0.65 : 1,
        }}
        aria-haspopup="menu"
        aria-expanded={open}
        title={title ?? "UVA-Sicht als PDF, CSV oder Excel exportieren"}
      >
        <Download size={16} />
        Export
        <ChevronDown size={15} />
      </button>
      {open && !disabled && (
        <div
          role="menu"
          className="absolute right-0 mt-1 z-30 min-w-[180px] rounded-[var(--radius-sm)] overflow-hidden"
          style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', boxShadow: 'var(--shadow-card)' }}
        >
          {items.map((item) => (
            <button
              key={item.label}
              type="button"
              role="menuitem"
              onClick={() => { setOpen(false); item.onClick() }}
              className="w-full flex items-center gap-2 px-3 h-10 text-sm font-semibold text-left"
              style={{ background: 'transparent', color: 'var(--color-text-primary)', cursor: 'pointer' }}
              onMouseEnter={(ev) => { ev.currentTarget.style.background = 'rgba(0,0,0,.02)' }}
              onMouseLeave={(ev) => { ev.currentTarget.style.background = 'transparent' }}
            >
              {item.icon}
              {item.label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

// Status nur über die Icon-Farbe; Kacheln bleiben neutral (Anti-Slop: kein farbiger Rand/Hintergrund).
const evidenceStyles: Record<UvaEvidenceStatus, { icon: ReactNode; tone: string }> = {
  ok: { icon: <CheckCircle2 size={16} />, tone: 'var(--color-success)' },
  warning: { icon: <AlertTriangle size={16} />, tone: 'var(--color-warning)' },
  missing: { icon: <AlertTriangle size={16} />, tone: 'var(--color-danger)' },
}

export default function UvaPage() {
  const [searchParams] = useSearchParams()
  // Vom Steuerpaket übergebener Zeitraum (?periode=), sonst der bisherige Start.
  const [selectedPeriod, setSelectedPeriod] = useState<UvaSelectionId>(() => uvaPeriodeAusSuche(searchParams) ?? '2026-Q1')
  const [showEmptyLines, setShowEmptyLines] = useState(false)
  const [confirmed, setConfirmed] = useState(false)

  const generatorStatus = useGeneratorStatusQuery()
  const generatorSperre = eigenerRechnerGesperrt(generatorStatus)
  const generatorSperreRef = useRef(generatorSperre)
  generatorSperreRef.current = generatorSperre
  const companyQuery = useCompanyProfileQuery()
  const company = companyQuery.data?.profile
  const profileError = companyQuery.isError
    ? 'Das Firmenprofil konnte nicht geladen werden. Der Download ist gesperrt.'
    : uvaProfileError(company, companyQuery.isFetching)
  const previewQuery = useSteuerpaketPreviewQuery(selectedPeriod, true, true)
  const preview = previewQuery.data
  const selection = useMemo(
    () => (preview ? buildUvaSelectionFromPreview(selectedPeriod, preview) : null),
    [selectedPeriod, preview],
  )
  // Paketsperre der gewählten Periode (prüfe_offene_punkte): dieselbe Regel, die den Bau des
  // Steuerpakets stoppt. Solange sie lädt oder fehlschlägt, bleibt die ELSTER-Datei gesperrt.
  const sperrQuery = useTaxClassificationQuery(zeitraumParams(selectedPeriod) ?? undefined)
  const sperre = sperrLageAus(selectedPeriod, sperrQuery)
  // Verlässt jemand die Seite, während der Klick noch prüft, entsteht keine Datei mehr.
  const seiteAktiv = useRef(true)
  useEffect(() => {
    seiteAktiv.current = true
    return () => { seiteAktiv.current = false }
  }, [])
  const elsterXmlPeriod = selection ? getUvaElsterXmlPeriod(selection, sperre, company) : null
  const isFinal = selection?.truthStatus === 'final'
  const visibleLines = (selection?.lines ?? []).filter(
    (line) => showEmptyLines || line.baseAmount !== 0 || line.taxAmount !== 0,
  )

  // Waehlbare Perioden dynamisch aus dem Preview (available_periods ist period-unabhaengig
  // immer vollstaendig) - nicht mehr hart auf 2026 verdrahtet, daher auch Vorjahre erreichbar.
  // ABER begrenzt auf Jahre ab der ersten eingereichten UVA: davor liegen nur alte
  // WooCommerce-Bestellungen (bis 2016) ohne deutsche UVA-Relevanz - kein 11-Jahre-Selektor.
  const rawPeriods = useMemo(() => withQuarterCoveredMonths(preview?.available_periods ?? []), [preview])
  const minRelevantYear = useMemo(() => {
    const finalYears = rawPeriods.filter((p) => p.authority_final).map((p) => p.year)
    return finalYears.length ? Math.min(...finalYears) : Math.max(0, ...rawPeriods.map((p) => p.year))
  }, [rawPeriods])
  const allPeriods = useMemo(
    () => rawPeriods.filter((p) => p.available && p.year >= minRelevantYear),
    [rawPeriods, minRelevantYear],
  )
  const years = useMemo(
    () => [...new Set(allPeriods.map((p) => p.year))].sort((a, b) => b - a),
    [allPeriods],
  )
  const currentYear = Number(selectedPeriod.slice(0, 4))
  const periodOptions = useMemo(() => {
    const inYear = allPeriods.filter((p) => p.year === currentYear && p.available)
    const months = inYear.filter((p) => p.kind === 'month').sort((a, b) => (a.month ?? 0) - (b.month ?? 0))
    const quarters = inYear.filter((p) => p.kind === 'quarter').sort((a, b) => (a.quarter ?? 0) - (b.quarter ?? 0))
    return [...months, ...quarters]
  }, [allPeriods, currentYear])
  const selectableIds = useMemo(
    () => new Set(allPeriods.filter((p) => p.available).map((p) => p.id)),
    [allPeriods],
  )

  function selectYear(year: number) {
    const inYear = allPeriods.filter((p) => p.year === year && p.available)
    const newestQuarter = inYear.filter((p) => p.kind === 'quarter').sort((a, b) => (b.quarter ?? 0) - (a.quarter ?? 0))[0]
    const newestMonth = inYear.filter((p) => p.kind === 'month').sort((a, b) => (b.month ?? 0) - (a.month ?? 0))[0]
    const target = newestQuarter ?? newestMonth
    if (target) setSelectedPeriod(target.id)
  }

  // Zahlungshistorie laeuft period-UNABHAENGIG (eigener Anker) - dient zugleich als Recovery-
  // Quelle: liefert die gewaehlte Periode 404 (z.B. Default nicht im Datenbestand), springt die
  // Auswahl auf die neueste real verfuegbare Periode zurueck statt in einer Sackgasse zu enden.
  const historyYear = years[0] ?? new Date().getFullYear()
  const historieQuery = useZahlungshistorieQuery(historyYear)
  useEffect(() => {
    if (previewQuery.isError && historieQuery.data?.entries.length) {
      const newest = historieQuery.data.entries[0].period_label
      if (newest && newest !== selectedPeriod) setSelectedPeriod(newest)
    }
  }, [previewQuery.isError, historieQuery.data, selectedPeriod])

  function triggerDownload(blob: Blob, filename: string) {
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = filename
    document.body.appendChild(link)
    link.click()
    link.remove()
    URL.revokeObjectURL(url)
  }

  function downloadCsv() {
    if (!selection || profileError || generatorSperreRef.current) return
    const csvField = (value: string | number | null | undefined) => {
      const text = value == null ? '' : String(value)
      return `"${text.replace(/"/g, '""')}"`
    }
    const amount = (value: number) => value.toFixed(2).replace('.', ',')
    const rows: Array<Array<string | number>> = [
      ['Fynestra UStVA', selection.label],
      ['Status', selection.truthLabel],
      ['Quelle', selection.truthSourceLabel],
      ['Abgabefrist', selection.filingDueLabel],
      ['Umsatzsteuer (Summe) Kz.37', amount(selection.outputTax)],
      ['Vorsteuer Kz.66', amount(selection.invoiceInputTax)],
      ['Einfuhrumsatzsteuer Kz.62', amount(selection.importInputTax)],
      ['Vorsteuer § 13b Kz.67', amount(selection.reverseChargeInputTax)],
      ['Vorsteuer i.g. Erwerb Kz.61', amount(selection.igErwerbInputTax)],
      ['Vorsteuer gesamt', amount(selection.inputTax)],
      [selection.payable < 0 ? 'Vorsteuerueberhang' : 'Zahllast', amount(selection.payable)],
      [],
      ['Zeile', 'Gruppe', 'Bezeichnung', 'Bemessungsgrundlage', 'Basis-Kz', 'Steuer-Kz', 'Steuerbetrag'],
      ...visibleLines.map((line) => [
        line.lineNumber,
        line.group,
        line.label,
        amount(line.baseAmount),
        line.basePosition ?? '',
        line.taxPosition ?? '',
        amount(line.taxAmount),
      ]),
    ]
    const csv = rows.map((row) => row.map(csvField).join(';')).join('\n')
    triggerDownload(new Blob([`﻿${csv}`], { type: 'text/csv;charset=utf-8' }), `fynestra-uva-${selection.id}.csv`)
  }

  function downloadExcel() {
    if (!selection || profileError || generatorSperreRef.current) return
    const xml = buildUvaExcelXml(selection, visibleLines)
    triggerDownload(new Blob([xml], { type: 'application/vnd.ms-excel;charset=utf-8' }), uvaExcelFilename(selection))
  }

  function printPdf() {
    if (!selection || profileError || generatorSperreRef.current) return
    const html = buildPrintHtml({
      title: `Umsatzsteuer-Voranmeldung - ${selection.label}`,
      subtitle: selection.truthSourceLabel,
      meta: [
        { label: 'Status', value: selection.truthLabel },
        { label: 'Umsatzsteuer (Summe) Kz.37', value: eur(selection.outputTax) },
        { label: 'Vorsteuer gesamt', value: eur(selection.inputTax) },
        { label: selection.payable < 0 ? 'Vorsteuerueberhang' : 'Zahllast', value: eur(selection.payable) },
        { label: 'Abgabefrist', value: selection.filingDueLabel },
      ],
      tables: [
        {
          head: ['Zeile', 'Bezeichnung', 'Bemessung', 'Steuer'],
          rows: visibleLines.map((line) => [
            String(line.lineNumber),
            line.label,
            line.baseAmount ? `${num(line.baseAmount)} €` : '0 €',
            eur(line.taxAmount),
          ]),
        },
      ],
      note: 'Fynestra uebermittelt nicht direkt; vor der Abgabe in Mein ELSTER plausibilisieren.',
    })
    printHtml(html)
  }

  async function downloadElsterXml() {
    if (!selection || profileError || generatorSperreRef.current) return
    // Beim Klick Sperre UND Zahlen frisch vom Server holen und die Datei aus genau diesen Antworten
    // bauen: weder eine gecachte Freigabe noch gecachte Kennzahlen gehen in die Datei. Ein
    // abgebrochener Refetch liefert den alten Cache ohne Fehler zurück - gezählt wird deshalb nur
    // eine Antwort, die nach dem Klick abgeschlossen wurde.
    const seit = Date.now()
    const [sperrAntwort, vorschauAntwort, profilAntwort, generatorAntwort] = await Promise.all([
      sperrQuery.refetch(), previewQuery.refetch(), companyQuery.refetch(), generatorStatus.refetch(),
    ])
    if (!seiteAktiv.current || !frischeAntwort(generatorAntwort, seit) || eigenerRechnerGesperrt(generatorAntwort)) return
    const sperrDaten = frischeAntwort(sperrAntwort, seit)
    const vorschau = frischeAntwort(vorschauAntwort, seit)
    const profilDaten = frischeAntwort(profilAntwort, seit)
    if (!sperrDaten || !vorschau || !profilDaten) {
      window.alert('Sperre, Zahlen und Firmenprofil ließen sich nicht frisch prüfen (abgebrochen oder fehlgeschlagen). '
        + 'Die ELSTER-Datei entsteht nur aus einer frischen Prüfung; bitte erneut klicken.')
      return
    }
    const frischeAuswahl = buildUvaSelectionFromPreview(selectedPeriod, vorschau)
    const result = buildUvaElsterXml(
      frischeAuswahl,
      sperrLageAus(selectedPeriod, { isError: false, isFetching: false, data: sperrDaten }),
      new Date(),
      profilDaten.profile,
    )
    if (!result.ok) {
      window.alert(result.reason)
      return
    }
    // Deklaration im XML und Bytes der Datei müssen dieselbe Kodierung tragen - Mein ELSTER
    // verlangt ISO-8859-15 (siehe encodeElsterXml).
    const kodiert = encodeElsterXml(result.xml)
    if (!kodiert.ok) {
      window.alert(kodiert.reason)
      return
    }
    // Momentaufnahme der übermittelten Fassung: Sollfassung für den späteren Abgleich mit dem
    // Übertragungsprotokoll. Ohne sie wäre der Abgleich nicht möglich, deshalb kein Download ohne sie.
    const periode = protokollPeriode(frischeAuswahl.id)
    if (periode) {
      try {
        await saveExportSnapshot({
          period_year: periode.year,
          period_kind: periode.kind,
          period_index: periode.index,
          berichtigt: false,
          kennzahlen: result.kennzahlen,
          xml: result.xml,
        })
      } catch (fehler) {
        window.alert(
          `Die Momentaufnahme der XML ließ sich nicht speichern (${fehler instanceof Error ? fehler.message : String(fehler)}). `
            + 'Ohne sie kann FYNESTRA das Übertragungsprotokoll später nicht abgleichen; der Download ist abgebrochen.',
        )
        return
      }
    }
    // Kein Abbruch mehr nach gespeicherter Momentaufnahme: sonst stünde eine Sollfassung ohne
    // ausgelieferte Datei für den Protokoll-Abgleich (Codex Runde 3).
    triggerDownload(
      new Blob([kodiert.bytes], { type: 'application/xml;charset=ISO-8859-15' }),
      uvaElsterXmlFilename(frischeAuswahl),
    )
  }

  return (
    <PageContainer
      title="Umsatzsteuer-Voranmeldung"
      description="Deutsche UStVA aus dem Steuerpaket-Preview: eingereichte Monate und Quartale aus der gemeldeten Meldung, offene Perioden als Live-Rollup."
      actions={
        <>
          <HeaderButton
            icon={<FileText size={16} />}
            label="ELSTER XML"
            onClick={downloadElsterXml}
            title={generatorSperre ? GENERATOR_SPERRE : profileError ?? (elsterXmlPeriod?.ok ? elsterXmlPeriod.note : (elsterXmlPeriod?.reason ?? 'Keine Daten'))}
            disabled={generatorSperre || !selection || !!profileError || !elsterXmlPeriod?.ok}
          />
          <ExportMenu
            title={generatorSperre ? GENERATOR_SPERRE : undefined}
            disabled={generatorSperre || !selection || !!profileError}
            items={[
              { label: 'PDF (drucken)', icon: <Printer size={16} />, onClick: printPdf },
              { label: 'CSV', icon: <Download size={16} />, onClick: downloadCsv },
              { label: 'Excel', icon: <FileSpreadsheet size={16} />, onClick: downloadExcel },
            ]}
          />
        </>
      }
    >
      <div className="flex flex-col gap-5 pb-24">
        {generatorSperre && (
          <p role="alert" className="text-sm font-semibold" style={{ color: 'var(--color-danger)' }}>
            {GENERATOR_SPERRE} ELSTER-XML, Excel, CSV und Drucken sind gesperrt.
          </p>
        )}
        {generatorStatus.data?.generator_eingerichtet === true && istMonatszeitraum(selectedPeriod) && (
          <ParitaetAbgleich monat={selectedPeriod} />
        )}
        {profileError && <p role="status" className="text-sm">{profileError}</p>}
        {years.length > 1 && (
          <div className="flex items-center gap-2">
            <span className="text-xs font-semibold uppercase tracking-[0.06em]" style={{ color: 'var(--color-text-muted)' }}>Jahr</span>
            {years.map((y) => (
              <button
                type="button"
                key={y}
                onClick={() => selectYear(y)}
                className="h-9 px-3 rounded-[var(--radius-sm)] text-sm font-semibold"
                style={{
                  border: '1px solid var(--color-border)',
                  background: currentYear === y ? 'var(--color-text-primary)' : 'var(--color-surface)',
                  color: currentYear === y ? '#fff' : 'var(--color-text-primary)',
                }}
              >
                {y}
              </button>
            ))}
          </div>
        )}

        <div className="flex flex-wrap gap-2">
          {periodOptions.map((option) => (
            <button
              type="button"
              key={option.id}
              onClick={() => setSelectedPeriod(option.id)}
              className="h-9 px-3 rounded-[var(--radius-sm)] text-sm font-semibold"
              style={{
                border: '1px solid var(--color-border)',
                background: selectedPeriod === option.id ? 'var(--color-primary-600)' : 'var(--color-surface)',
                color: selectedPeriod === option.id ? '#fff' : 'var(--color-text-primary)',
              }}
            >
              {periodLabel(option.id)}
            </button>
          ))}
        </div>

        {elsterXmlPeriod && !elsterXmlPeriod.ok && elsterXmlPeriod.sperre && (
          <SperrHinweis
            zeitraum={selectedPeriod}
            periodeLabel={periodLabel(selectedPeriod)}
            grund={elsterXmlPeriod.reason}
            sperre={elsterXmlPeriod.sperre}
            onErneutPruefen={() => { void sperrQuery.refetch(); void previewQuery.refetch() }}
          />
        )}

        <Zahlungshistorie
          year={historyYear}
          selectedPeriod={selectedPeriod}
          selectableIds={selectableIds}
          onSelect={setSelectedPeriod}
          selectionStatus={selection ? { isFinal, sourceLabel: selection.truthSourceLabel } : null}
        />

        <ProtokollUpload periode={protokollPeriode(selectedPeriod)} />

        {previewQuery.isLoading && (
          <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>UVA-Daten werden geladen …</p>
        )}

        {previewQuery.isError && (
          <div
            className="flex items-start gap-2 py-3 text-sm font-medium"
            style={{ color: 'var(--color-text-primary)' }}
          >
            <AlertTriangle size={16} className="mt-0.5 shrink-0" style={{ color: 'var(--color-warning)' }} />
            <span>Für {periodLabel(selectedPeriod)} liegen keine UStVA-Daten vor. Bitte eine andere Periode wählen.</span>
          </div>
        )}

        {selection && (
          <>
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
              {[
                ['Umsatzsteuer', selection.filedValuesUnknown ? 'nicht bekannt' : eur(selection.outputTax), selection.filedValuesUnknown ? 'Formular fehlt' : 'Kz.37 - Summe Umsatzsteuer'],
                ['Vorsteuer', selection.filedValuesUnknown ? 'nicht bekannt' : eur(selection.inputTax), selection.filedValuesUnknown ? 'Formular fehlt' : [
                  `Kz.66 ${eur(selection.invoiceInputTax)}`,
                  selection.importInputTax ? `Kz.62 ${eur(selection.importInputTax)}` : '',
                  selection.reverseChargeInputTax ? `Kz.67 ${eur(selection.reverseChargeInputTax)}` : '',
                  selection.igErwerbInputTax ? `Kz.61 ${eur(selection.igErwerbInputTax)}` : '',
                ].filter(Boolean).join(' + ')],
                [selection.payable < 0 ? 'Vorsteuerüberhang' : 'Zahllast', eur(selection.payable), selection.filedValuesUnknown ? 'aus der Zahlung laut Kontoauszug' : 'Umsatzsteuer minus Vorsteuer'],
              ].map(([label, value, sub]) => (
                <section
                  key={label}
                  className="rounded-[var(--radius-card)] p-5 flex flex-col gap-2"
                  style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', boxShadow: 'var(--shadow-card)' }}
                >
                  <span className="text-sm font-semibold" style={{ color: 'var(--color-text-muted)' }}>{label}</span>
                  <strong className="text-3xl tabular-nums" style={{ color: label === 'Vorsteuerüberhang' ? 'var(--color-success)' : 'var(--color-text-primary)' }}>{value}</strong>
                  <span className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>{sub}</span>
                </section>
              ))}
            </div>

            <section className="grid grid-cols-1 xl:grid-cols-4 gap-3">
              {uvaEvidenceItems.map((item) => {
                const styles = evidenceStyles[item.status]
                return (
                  <article
                    key={item.label}
                    className="p-4 min-h-[116px] flex flex-col gap-3"
                    style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
                  >
                    <div className="flex items-center justify-between gap-3">
                      <span className="text-xs font-bold uppercase tracking-[0.14em]" style={{ color: 'var(--color-text-muted)' }}>{item.label}</span>
                      <span style={{ color: styles.tone }}>{styles.icon}</span>
                    </div>
                    <p className="text-sm leading-5 font-medium break-words" style={{ color: 'var(--color-text-primary)' }}>{item.value}</p>
                  </article>
                )
              })}
            </section>

            <section className="rounded-[var(--radius-card)] overflow-hidden" style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', boxShadow: 'var(--shadow-card)' }}>
              <header className="flex flex-col xl:flex-row xl:items-center justify-between gap-4 p-5" style={{ borderBottom: '1px solid var(--color-border)' }}>
                <div>
                  <span className="text-[10px] uppercase tracking-[0.18em] font-semibold" style={{ color: 'var(--color-primary-600)' }}>UStVA-Kennzahlen</span>
                  <h2 className="text-xl font-semibold mt-2" style={{ color: 'var(--color-text-primary)' }}>{selection.label}</h2>
                  <p className="text-sm mt-1" style={{ color: 'var(--color-text-muted)' }}>
                    Kz.81, Kz.66, Kz.62, Kz.67 und Kz.61 getrennt; die Zahllast ist die maßgebliche Kz.83-Zahl der Periode.
                  </p>
                </div>

                <div className="flex flex-col sm:flex-row sm:items-center gap-3">
                  <label className="inline-flex items-center gap-2 text-sm font-semibold cursor-pointer" style={{ color: 'var(--color-text-primary)' }}>
                    <input type="checkbox" checked={showEmptyLines} onChange={(event) => setShowEmptyLines(event.target.checked)} />
                    Leere Positionen anzeigen
                  </label>
                  <label className="inline-flex items-center gap-2 h-10 px-3 rounded-[var(--radius-sm)] min-w-[210px]" style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)' }}>
                    <CalendarDays size={16} style={{ color: 'var(--color-text-muted)' }} />
                    <select
                      className="w-full bg-transparent outline-none text-sm font-semibold"
                      style={{ color: 'var(--color-text-primary)' }}
                      value={selectedPeriod}
                      onChange={(event) => setSelectedPeriod(event.target.value as UvaSelectionId)}
                    >
                      {periodOptions.map((option) => <option key={option.id} value={option.id}>{periodLabel(option.id)}</option>)}
                    </select>
                  </label>
                </div>
              </header>

              <div className="m-4 rounded-[var(--radius-sm)] px-3 py-2 text-sm" style={{ background: 'var(--color-bg-subtle)', border: '1px solid var(--color-border)' }}>
                <span className="font-semibold" style={{ color: 'var(--color-text-muted)' }}>Abgabefrist: </span>
                <strong className="tabular-nums" style={{ color: 'var(--color-text-primary)' }}>{selection.filingDueLabel}</strong>
              </div>

              {(selection.filedAsQuarterLabel || selection.filedValuesUnknown || selection.correctionHints.length > 0) && (
                <div className="mx-5 mb-4 flex flex-col gap-1.5 text-sm" style={{ color: 'var(--color-text-primary)' }}>
                  {selection.filedValuesUnknown && (
                    <p>
                      <strong>Eingereicht, Formular fehlt:</strong>{' '}
                      bekannt ist nur die Zahllast aus der Zahlung laut Kontoauszug. Umsatzsteuer und Vorsteuer der Meldung liegen nicht vor.
                    </p>
                  )}
                  {selection.filedAsQuarterLabel && (
                    <p>
                      <strong>Eingereicht als Quartal {selection.filedAsQuarterLabel}:</strong>{' '}
                      angezeigt werden die Werte der Quartalsmeldung, keine Monatswerte.
                    </p>
                  )}
                  {selection.correctionHints.map((hint) => (
                    <p key={hint.label} className="flex items-start gap-2">
                      <AlertTriangle size={15} className="mt-0.5 shrink-0" style={{ color: 'var(--color-warning)' }} />
                      <span className="tabular-nums">
                        <strong>Berichtigung prüfen:</strong> {hint.label} eingereicht {eur(hint.filed)}, Live-Rechnung {eur(hint.live)}
                      </span>
                    </p>
                  ))}
                </div>
              )}

              <div className="overflow-x-auto">
                <div className="min-w-[820px]">
                  <div className="grid grid-cols-[48px_minmax(280px,1fr)_110px_150px_120px_120px] gap-3 px-5 py-4 text-sm font-bold" style={{ color: 'var(--color-text-muted)', borderBottom: '1px solid var(--color-border)' }}>
                    <span>Zeile</span>
                    <span>Bezeichnung</span>
                    <span>Position</span>
                    <span>Bemessung</span>
                    <span>Steuer-Kz</span>
                    <span>Steuer</span>
                  </div>

                  {lineGroupOrder.map((group) => {
                    const groupLines = visibleLines.filter((line) => line.group === group)
                    if (!groupLines.length) return null
                    const groupTaxTotal = groupLines.reduce((total, line) => total + line.taxAmount, 0)

                    return (
                      <section key={group}>
                        <header className="flex items-center justify-between gap-4 px-5 py-4" style={{ borderBottom: '1px solid var(--color-border)' }}>
                          <h3 className="text-base font-semibold" style={{ color: 'var(--color-text-primary)' }}>{group}</h3>
                          <strong className="tabular-nums" style={{ color: 'var(--color-text-primary)' }}>{eur(groupTaxTotal)}</strong>
                        </header>

                        {groupLines.map((line) => (
                          <div
                            key={line.id}
                            className="grid grid-cols-[48px_minmax(280px,1fr)_110px_150px_120px_120px] gap-3 px-5 py-3 text-left items-center"
                            style={{ background: 'var(--color-surface)', color: 'var(--color-text-primary)', borderBottom: '1px solid var(--color-border)' }}
                          >
                            <span>{line.lineNumber}</span>
                            <span className="font-semibold">{line.label}</span>
                            <strong>{line.basePosition ?? ''}</strong>
                            <span className="tabular-nums">{line.baseAmount ? `${num(line.baseAmount)} €` : '0 €'}</span>
                            <strong>{line.taxPosition ?? ''}</strong>
                            <span className="tabular-nums">{eur(line.taxAmount)}</span>
                          </div>
                        ))}
                      </section>
                    )
                  })}
                </div>
              </div>

              <div className="p-5">
                <Einzelbelege selectedPeriod={selectedPeriod} isFinal={isFinal} gesperrt={generatorSperre} />
              </div>
            </section>
          </>
        )}

        <aside
          className="flex items-start gap-3 rounded-[var(--radius-card)] p-4 min-w-0"
          style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
        >
          <CheckCircle2 size={18} style={{ color: 'var(--color-success)' }} />
          <p className="text-sm break-words min-w-0" style={{ color: 'var(--color-text-muted)' }}>
            <strong style={{ color: 'var(--color-text-primary)' }}>Datenbasis und Quellenhierarchie:</strong>{' '}
            {uvaSourceReference.primary}. Eingereichte Perioden: {uvaSourceReference.authority}. Offene Perioden: {uvaSourceReference.live}.
            <span className="block mt-2">
              Der ELSTER-XML-Export erzeugt einen Anmeldungssteuern-Block für den Formulardaten-Upload in Mein ELSTER. Vor der Abgabe muss die Datei in Mein ELSTER plausibilisiert werden; Fynestra übermittelt nicht direkt.
            </span>
          </p>
        </aside>

        {selection && (
          <footer className="sticky bottom-0 z-20 flex flex-col lg:flex-row lg:items-center justify-between gap-4 rounded-[var(--radius-card)] p-4 min-w-0" style={{ background: 'var(--color-surface)', color: 'var(--color-text-primary)', border: '1px solid var(--color-border)', boxShadow: 'var(--shadow-card)' }}>
            <label className="inline-flex items-center gap-2 text-sm font-semibold cursor-pointer" style={{ color: 'var(--color-text-primary)' }}>
              <input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
              Ich habe die Daten geprüft und verstehe, dass dieser Entwurf nicht übermittelt wird.
            </label>
            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-end gap-3 min-w-0">
              <strong className="tabular-nums break-words">{selection.payable < 0 ? 'Erstattung' : 'Zahllast'}: {eur(selection.payable)}</strong>
              <button type="button" disabled className="inline-flex items-center justify-center gap-2 min-h-10 px-4 py-2 rounded-[var(--radius-sm)] font-semibold cursor-not-allowed whitespace-normal text-center" style={{ background: 'var(--color-border)', color: 'var(--color-text-muted)' }}>
                Nicht übermittelnd
                <Send size={16} />
              </button>
            </div>
          </footer>
        )}
      </div>
    </PageContainer>
  )
}
