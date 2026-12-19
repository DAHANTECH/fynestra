import { Link, useSearchParams } from 'react-router-dom'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { useIsMutating, useQueryClient } from '@tanstack/react-query'
import { ChevronRight, ExternalLink, Package, RefreshCw, Upload, Download, FolderPlus, FolderOpen, Check, X, Search, Pencil } from 'lucide-react'
import { PageContainer } from '@/components/layout/PageContainer'
import { useAppStore } from '@/app/store/appStore'
import { useSteuerpaketPreviewQuery, useZahlungshistorieQuery, type SteuerpaketPeriodOption } from '@/lib/api/steuerpaket'
import { KlärungKurzinfo, KlärungMaske } from './KlaerungMaske'
import { klaerungMonatAusSuche, uvaSeiteLink } from '@/lib/period'
import { useTaxPackageSourceReadinessQuery } from '@/lib/api/taxPackageSources'
import {
  useTaxPackageRunsQuery,
  useUpsertTaxPackageRun,
  useDeleteTaxPackageRun,
  downloadTaxPackageBundle,
  exportTaxPackageBundleToDriveSync,
  uploadTaxPackageBundleToDrive,
  type TaxPackageRun,
  type TaxPackageType,
  type TaxPackagePeriodKind,
  type TaxPackageStatus,
} from '@/lib/api/taxPackageRuns'
import { useVatLedgerQuery, useTaxClassificationQuery, type OssByCountryItem } from '@/lib/api/taxReport'
import { startGoogleDriveOAuth, useIntegrationsQuery, useSaveCredential } from '@/lib/api/integrations'
import {
  useSyncDocumentSource,
  useCreateDocumentFyrstCsvDraft,
  useCommitDocumentFyrstCsvDraft,
  useDocumentFyrstSource,
  useImportDocumentFyrstSource,
  useScanDriveInboxApi,
  useGmailScan,
  useGmailImport,
  type DocumentSourceSyncResponse,
  type DocumentFyrstImportDraftResponse,
  type GmailScanHit,
  type GmailImportItem,
  type GmailImportResponse,
} from '@/lib/api/documents'
import { useSteuerpaketGeneratorStatus, useSteuerpaketGeneratorLauf } from '@/lib/api/steuerpaketGenerator'
import { generatorZeitraum, bestätigungPasst, generatorErgebnistext, generatorStatusfarbe } from './generatorLauf'
import { kennzahlAnzeige, eigenerRechnerGesperrt, GENERATOR_SPERRE } from '@/pages/uva/paritaet'
import { useGeneratorStatusQuery } from '@/lib/api/ustvaParitaet'
import { ProtokollUpload } from '@/components/tax/ProtokollUpload'

// API-Quellen mit echtem Sync-Endpunkt (POST /documents/sources/{source}/sync).
// fyrst_csv laeuft ueber den CSV-Upload, gmail/tank_inbox haben keinen Auto-Sync.
type SyncSourceId = 'paypal' | 'stripe' | 'woocommerce'
function isSyncSource(id: string): id is SyncSourceId {
  return id === 'paypal' || id === 'stripe' || id === 'woocommerce'
}

// Einheitlicher Button-Stil fuer die Paket-Karten-Aktionen (DE/AT). Echte Buttons mit
// 1px-Rahmen + radius (interaktiv -> anti-slop-konform), nicht die alten unscheinbaren
// Text-Links. 'primary' = Haupt-Aktion (Paket erstellen) in Akzentfarbe.
function cardBtnStyle(opts: { variant?: 'primary' | 'default'; disabled?: boolean; busy?: boolean } = {}): React.CSSProperties {
  const primary = opts.variant === 'primary'
  return {
    border: `1px solid ${primary ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
    background: primary ? 'var(--color-primary-500)' : 'var(--color-surface)',
    color: primary ? '#fff' : 'var(--color-text-primary)',
    padding: '6px 11px', borderRadius: 6, fontSize: 12, fontWeight: 600,
    cursor: opts.disabled ? 'not-allowed' : opts.busy ? 'wait' : 'pointer',
    fontFamily: 'inherit', opacity: opts.disabled ? 0.45 : opts.busy ? 0.7 : 1,
    whiteSpace: 'nowrap',
    display: 'inline-flex', alignItems: 'center', gap: 6,
  }
}

// S6: Drive-Status je Kachel - abgeleitet aus dem persistierten package_ref (folder_url).
// "Auf Drive" = via FYNESTRA erstellt/exportiert und der Ordner-Link wurde gespeichert. Ein Live-Check,
// ob der Ordner auf Drive noch existiert, folgt erst nach dem drive.file-OAuth-Consent (S4).
function DriveStatusBadge({ folderUrl }: { folderUrl: string | null | undefined }) {
  const onDrive = !!folderUrl
  return (
    <span
      title={onDrive
        ? 'Paket-Ordner in Google Drive vorhanden (zuletzt von FYNESTRA erstellt/exportiert).'
        : 'Noch kein Paket in Google Drive erstellt.'}
      style={{
        display: 'inline-flex', alignItems: 'center', gap: 5,
        fontSize: 10.5, fontWeight: 600, padding: '2px 8px', borderRadius: 5,
        background: onDrive ? 'var(--status-linked-bg)' : 'var(--color-surface-raised)',
        color: onDrive ? 'var(--status-linked-fg)' : 'var(--color-text-placeholder)',
      }}
    >
      ☁ {onDrive ? 'Auf Drive' : 'Nicht erstellt'}
    </span>
  )
}

type ReceiptCoverageStatus = 'vollstaendig' | 'vollstaendig_mit_warnungen' | 'unvollstaendig' | string

function receiptCoverageText(status: ReceiptCoverageStatus, missingCount: number) {
  if (status === 'unvollstaendig') {
    return `Unvollstaendig: ${missingCount} Belege fehlen`
  }
  if (status === 'vollstaendig_mit_warnungen') {
    return 'Vollstaendig mit Warnungen'
  }
  return 'Vollstaendig'
}

function receiptCoverageColor(status: ReceiptCoverageStatus) {
  if (status === 'unvollstaendig') return 'var(--color-error)'
  if (status === 'vollstaendig_mit_warnungen') return 'var(--color-warning)'
  return 'var(--status-active-fg)'
}

// Inline-Konfiguration einer Drive-Ordner-URL direkt am Quellen-Eintrag im Cockpit.
// Liest/schreibt dasselbe credential-Feld wie die Einstellungen (GET/PUT /integrations)
// -> automatisch bidirektional, keine zweite Wahrheit. Status: konfiguriert (URL gesetzt)
// + Drive verbunden (google_drive-OAuth autorisiert). Bewusste Grenze: der PUT ignoriert
// leere Werte (kann nur SETZEN, nicht leeren) -> Speichern ist nur bei nicht-leerer URL aktiv;
// das vollstaendige Loeschen bleibt in den Einstellungen (Reset).
function DriveFolderConfig({ service, field, label, hint }: {
  service: string; field: string; label: string; hint: string
}) {
  const integrationsQ = useIntegrationsQuery()
  const save = useSaveCredential()
  const data = integrationsQ.data
  const current = data?.find(i => i.service === service)?.fields.find(f => f.key === field)?.value ?? ''
  const drive = data?.find(i => i.service === 'google_drive')
  const driveConnected = !!drive?.oauth_authorized
  const [editing, setEditing] = useState(false)
  const [val, setVal] = useState('')
  const [err, setErr] = useState<string | null>(null)

  const trimmed = val.trim()
  const canSave = trimmed.length > 0 && trimmed !== current && !save.isPending

  const startEdit = () => { setVal(current); setErr(null); setEditing(true) }
  const cancel = () => { setEditing(false); setErr(null) }
  const onSave = async () => {
    if (!canSave) return
    setErr(null)
    try {
      await save.mutateAsync({ service, fields: { [field]: trimmed } })
      setEditing(false)
    } catch (e) {
      setErr(e instanceof Error ? e.message : 'Speichern fehlgeschlagen.')
    }
  }

  const pill = (active: boolean, text: string, title?: string) => (
    <span title={title} style={{
      display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 10.5, fontWeight: 600,
      padding: '2px 8px', borderRadius: 5,
      background: active ? 'var(--status-linked-bg)' : 'var(--color-surface-raised)',
      color: active ? 'var(--status-linked-fg)' : 'var(--color-text-placeholder)',
    }}>{text}</span>
  )

  return (
    <div style={{ marginTop: 6, paddingLeft: 19, fontSize: 12 }}>
      {!editing ? (
        <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5, color: 'var(--color-text-muted)' }}>
            <FolderOpen size={12} />{label}
          </span>
          {pill(!!current, current ? 'konfiguriert' : 'kein Ordner')}
          {pill(driveConnected, driveConnected ? 'Drive verbunden' : 'Drive nicht verbunden',
            driveConnected
              ? 'Google Drive ist autorisiert.'
              : 'Google Drive nicht autorisiert - in den Einstellungen verbinden.')}
          <button
            onClick={startEdit}
            title={`${label} bearbeiten`}
            aria-label={`${label} bearbeiten`}
            style={{ ...cardBtnStyle({ variant: 'default' }), padding: '4px 7px' }}
          >
            <Pencil size={12} />
          </button>
        </div>
      ) : (
        <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 6 }}>
          <input
            value={val}
            onChange={e => setVal(e.target.value)}
            placeholder="https://drive.google.com/drive/folders/..."
            autoFocus
            onKeyDown={e => {
              if (e.key === 'Enter') void onSave()
              if (e.key === 'Escape') cancel()
            }}
            style={{
              flex: 1, minWidth: 220, fontSize: 12, padding: '5px 8px',
              border: '1px solid var(--color-border)', borderRadius: 5,
              background: 'var(--color-surface)', color: 'var(--color-text-primary)',
            }}
          />
          <button
            onClick={() => void onSave()}
            disabled={!canSave}
            title="Speichern"
            aria-label="Speichern"
            style={{ ...cardBtnStyle({ variant: 'primary', disabled: !canSave, busy: save.isPending }), padding: '5px 8px' }}
          >
            <Check size={13} />
          </button>
          <button
            onClick={cancel}
            title="Abbrechen"
            aria-label="Abbrechen"
            style={{ ...cardBtnStyle({ variant: 'default' }), padding: '5px 8px' }}
          >
            <X size={13} />
          </button>
        </div>
      )}
      {err && <div style={{ color: 'var(--color-danger, #c0392b)', marginTop: 4 }}>{err}</div>}
      {!current && !editing && (
        <div style={{ color: 'var(--color-text-placeholder)', fontSize: 11, marginTop: 3 }}>{hint}</div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Formatierung
// ---------------------------------------------------------------------------
const eur = (n: number | null | undefined) =>
  n != null
    ? new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(n)
    : '-'

function currentQuarterZeitraum(): string {
  const d = new Date()
  return `${d.getFullYear()}-Q${Math.floor(d.getMonth() / 3) + 1}`
}

// ---------------------------------------------------------------------------
// Typen
// ---------------------------------------------------------------------------
type ActiveTab = 'uva' | 'de' | 'at' | 'oss'
type DeMode = 'quartal' | 'monat'

// ---------------------------------------------------------------------------
// Hilfsfunktionen
// ---------------------------------------------------------------------------
function getRechnerKz(output: Record<string, unknown>, key: string): number | null {
  const v = output[key]
  return typeof v === 'number' ? v : null
}

function periodMonthLabel(month: number, year: number): string {
  const KURZMON = ['Jan', 'Feb', 'Mrz', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez']
  return `${KURZMON[month - 1]} ${year}`
}

function quarterLabel(q: number, year: number): string {
  return `Q${q} ${year}`
}

function quarterDueDates(q: number, year: number): string {
  const dueYear = q === 4 ? year + 1 : year
  return `fällig 10. ${['Apr','Jul','Okt','Jan'][q - 1]} ${dueYear}`
}

function monthDueDates(month: number, year: number): string {
  const MONATE = ['Jan','Feb','Mrz','Apr','Mai','Jun','Jul','Aug','Sep','Okt','Nov','Dez']
  const nextMonth = month === 12 ? 0 : month
  const nextYear = month === 12 ? year + 1 : year
  return `fällig 10. ${MONATE[nextMonth]} ${nextYear}`
}

// ---------------------------------------------------------------------------
// Haupt-Komponente
// ---------------------------------------------------------------------------
export default function SteuerpaketPage() {
  const year = useAppStore(s => s.selectedYear)
  const setYear = useAppStore(s => s.setYear)
  // Sprung aus der ELSTER-Sperre des UVA-Tabs (?klaerung=JJJJ-MM): Tab Deutschland, Einzelmonate,
  // Klärungsbedarf dieses Monats. Das Jahr bleibt global (eine Year-Wahrheit) und wird gesetzt.
  const [searchParams] = useSearchParams()
  const [klärungZiel] = useState(() => klaerungMonatAusSuche(searchParams))
  useEffect(() => {
    if (klärungZiel) setYear(klärungZiel.year)
  }, [klärungZiel, setYear])
  const [datenbasisOpen, setDatenbasisOpen] = useState(false)
  const [verlaufOpen, setVerlaufOpen] = useState(false)
  const [activeTab, setActiveTab] = useState<ActiveTab>(() => (klärungZiel ? 'de' : 'uva'))
  // UVA-Default ist Quartal: Unternehmen ist Quartalszahler, eingereichte Meldungen
  // liegen quartalsweise vor (ustva_authority). Monat bleibt als Detail-Umschalter.
  const [uvaMode, setUvaMode] = useState<DeMode>('quartal')
  // Zeitraum-Initial = laufendes Quartal: hat real Belege, der erste Preview-Request
  // ist also gueltig (kein 404). Falls das nicht zum gewaehlten Jahr/Modus passt,
  // korrigiert der Effect unten auf die juengste verfuegbare Periode.
  const [selectedZeitraum, setSelectedZeitraum] = useState(() => currentQuarterZeitraum())
  const [deMode, setDeMode] = useState<DeMode>(() => (klärungZiel ? 'monat' : 'quartal'))

  const previewQ = useSteuerpaketPreviewQuery(selectedZeitraum, activeTab === 'uva')
  const sourcesQ = useTaxPackageSourceReadinessQuery(year)
  const runsQ = useTaxPackageRunsQuery(year)
  const upsertRun = useUpsertTaxPackageRun()
  const deleteRun = useDeleteTaxPackageRun()

  const preview = previewQ.data
  const uvaPeriods = (preview?.available_periods ?? []).filter(
    p => p.year === year && (uvaMode === 'quartal' ? p.kind === 'quarter' : p.kind === 'month'),
  )

  // Beim Granularitaets-Wechsel die juengste VERFUEGBARE Periode des Ziel-Modus aus
  // den bereits geladenen available_periods waehlen (enthalten Monate UND Quartale).
  // Gibt es keine, bleibt der bisherige (valide) Zeitraum bestehen - nie ein
  // ungepruefter Rate-Request, also kein 404 (Codex). Der Effect unten korrigiert
  // nach, sobald ein passendes Preview verfuegbar ist.
  const handleUvaModeChange = (m: DeMode) => {
    setUvaMode(m)
    const loaded = (preview?.available_periods ?? []).filter(
      p => p.year === year && p.available && (m === 'quartal' ? p.kind === 'quarter' : p.kind === 'month'),
    )
    if (loaded.length > 0) setSelectedZeitraum(loaded[0].id)
  }

  // Auto-Korrektur (kein Q1/Jan-Hardcode): zeigt selectedZeitraum nach Laden, Jahr-
  // oder Modus-Wechsel auf keine verfuegbare Periode des aktiven Modus, auf die
  // juengste verfuegbare springen (Backend liefert available_periods absteigend sortiert).
  useEffect(() => {
    if (activeTab !== 'uva' || !preview) return
    const candidates = preview.available_periods.filter(
      p => p.year === year && p.available && (uvaMode === 'quartal' ? p.kind === 'quarter' : p.kind === 'month'),
    )
    if (candidates.length === 0) return
    if (candidates.some(p => p.id === selectedZeitraum)) return
    setSelectedZeitraum(candidates[0].id)
  }, [activeTab, preview, uvaMode, year, selectedZeitraum])

  // Liefert der Start-Zeitraum (laufendes Quartal) kein Preview (404, etwa zu Quartalsbeginn ohne
  // Daten), fehlen auch die available_periods für die Auto-Korrektur oben und die Seite bliebe auf
  // "Daten konnten nicht geladen werden" stehen. Dann wie im UVA-Tab auf die jüngste Periode der
  // Zahlungshistorie springen (period-unabhängige Quelle).
  const historieQ = useZahlungshistorieQuery(year)
  useEffect(() => {
    if (activeTab !== 'uva' || !previewQ.isError) return
    const neueste = historieQ.data?.entries[0]?.period_label
    if (neueste && neueste !== selectedZeitraum) setSelectedZeitraum(neueste)
  }, [activeTab, previewQ.isError, historieQ.data, selectedZeitraum])

  // CSS-Custom-Properties werden direkt inline gesetzt; kein Wrapper nötig - alle
  // Farbtoken kommen aus tokens.css/theme.css und sind direkt via var(--color-*) verfügbar.
  const S = {} as React.CSSProperties

  return (
    <PageContainer title="Steuerpaket">
      <div style={S}>
        {/* Header */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-end', marginBottom: 18 }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Package size={20} style={{ color: 'var(--color-primary-500)' }} />
              <h1 style={{ fontSize: 22, fontWeight: 650, letterSpacing: '-.01em', color: 'var(--color-text-primary)' }}>
                Steuerpaket
              </h1>
            </div>
            <div style={{ color: 'var(--color-text-muted)', fontSize: 13, marginTop: 2 }}>
              UStVA vorbereiten - selbst ans Finanzamt (ELSTER) oder an die Steuerberatung.
            </div>
          </div>
          <div style={{ textAlign: 'right' }}>
            <div style={{ fontSize: 11, textTransform: 'uppercase', letterSpacing: '.08em', color: 'var(--color-text-placeholder)', fontWeight: 600 }}>
              Jahr
            </div>
            <div style={{ fontWeight: 600, fontSize: 15, marginTop: 2, color: 'var(--color-text-primary)' }}>
              {year}
            </div>
          </div>
        </div>

        {/* Datenbasis Akkordeon */}
        <DatenbasisAkkordeon
          open={datenbasisOpen}
          onToggle={() => setDatenbasisOpen(v => !v)}
          sourcesQ={sourcesQ}
          year={year}
        />

        {/* Pakettypen Tabs */}
        <div style={{
          display: 'grid', gridTemplateColumns: 'repeat(4,1fr)',
          border: '1px solid var(--color-border)', background: 'var(--color-surface)',
          marginTop: 18, borderRadius: 8, overflow: 'hidden',
        }}>
          {([
            ['uva', '🇩🇪 Voranmeldung', 'selbst via ELSTER\nquartalsweise', true],
            ['de', '🇩🇪 Deutschland', 'an die Steuerberatung\nquartalsweise', true],
            ['at', '🇦🇹 Österreich', 'an die Steuerberatung\nquartalsweise', false],
            ['oss', '🇪🇺 OSS / EU', 'an BZSt\nquartalsweise', false],
          ] as const).map(([tab, name, meta, live]) => (
            <button
              key={tab}
              onClick={() => setActiveTab(tab as ActiveTab)}
              style={{
                padding: '13px 15px', borderRight: '1px solid var(--color-border)',
                cursor: 'pointer', background: activeTab === tab ? 'var(--color-primary-50)' : 'var(--color-surface)',
                boxShadow: activeTab === tab ? 'inset 0 -2px 0 var(--color-primary-500)' : 'none',
                border: 'none', textAlign: 'left', fontFamily: 'inherit',
              }}
            >
              <div style={{ fontWeight: 600, fontSize: 14, display: 'flex', alignItems: 'center', gap: 7, color: 'var(--color-text-primary)' }}>
                <span style={{
                  width: 7, height: 7, borderRadius: '50%', display: 'inline-block',
                  background: live ? 'var(--color-success)' : 'var(--color-text-placeholder)',
                  flexShrink: 0,
                }} />
                {name}
              </div>
              <div style={{ color: 'var(--color-text-muted)', fontSize: 12, marginTop: 3, whiteSpace: 'pre-line' }}>
                {meta}
              </div>
            </button>
          ))}
        </div>

        {/* Panel-Inhalt */}
        {activeTab === 'uva' && (
          <UvaPanel
            preview={preview ?? null}
            loading={previewQ.isLoading}
            error={previewQ.isError}
            periods={uvaPeriods}
            mode={uvaMode}
            onModeChange={handleUvaModeChange}
            selectedZeitraum={selectedZeitraum}
            onSelectZeitraum={setSelectedZeitraum}
            runs={runsQ.data?.runs ?? []}
            onUpsert={upsertRun.mutate}
            upsertLoading={upsertRun.isPending}
          />
        )}
        {activeTab === 'de' && (
          <DePanel
            year={year}
            runs={runsQ.data?.runs ?? []}
            loading={runsQ.isLoading}
            mode={deMode}
            onModeChange={setDeMode}
            initialKlärungMonat={klärungZiel?.month ?? null}
            onUpsert={upsertRun.mutate}
            onDelete={deleteRun.mutate}
            upsertLoading={upsertRun.isPending}
            deleteLoading={deleteRun.isPending}
          />
        )}
        {activeTab === 'at' && (
          <AtPanel
            year={year}
            runs={runsQ.data?.runs ?? []}
            onUpsert={upsertRun.mutate}
            onDelete={deleteRun.mutate}
            upsertLoading={upsertRun.isPending}
            deleteLoading={deleteRun.isPending}
          />
        )}
        {activeTab === 'oss' && <OssPanel year={year} runs={runsQ.data?.runs ?? []} />}

        {/* Legende */}
        <div style={{ display: 'flex', gap: 18, flexWrap: 'wrap', marginTop: 22, fontSize: 11.5 }}>
          <LegendItem color="ok" label="Eingereicht beim Finanzamt (Wahrheit)" />
          <LegendItem color="warn" label="Ausstehend - bereit, noch nicht eingereicht" />
          <LegendItem color="info" label="Vorläufig - Datenstand noch nicht final" />
        </div>

        {/* S10: Verlauf aller erfassten Paket-Laeufe (tax_package_run) */}
        <RunHistoryAkkordeon
          open={verlaufOpen}
          onToggle={() => setVerlaufOpen(v => !v)}
          runsQ={runsQ}
          year={year}
        />
      </div>
    </PageContainer>
  )
}

// ---------------------------------------------------------------------------
// S10: Run-History (Verlauf) - alle erfassten tax_package_run-Laeufe
// ---------------------------------------------------------------------------
function RunHistoryAkkordeon({
  open,
  onToggle,
  runsQ,
  year,
}: {
  open: boolean
  onToggle: () => void
  runsQ: ReturnType<typeof useTaxPackageRunsQuery>
  year: number
}) {
  const runs = runsQ.data?.runs ?? []
  // Neueste zuerst (updated_at, sonst created_at). ISO-Strings -> localeCompare reicht.
  const sorted = [...runs].sort((a, b) =>
    (b.updated_at ?? b.created_at).localeCompare(a.updated_at ?? a.created_at))

  const TYPE_LABEL: Record<TaxPackageType, string> = {
    de_paket: 'DE-Paket (Steuerberatung)',
    de_ustva: 'UStVA (ELSTER)',
    at_uva: 'AT-UVA',
    oss: 'OSS (BZSt)',
    jahresabschluss: 'Jahresabschluss',
  }
  const MON = ['Jan', 'Feb', 'Mrz', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez']
  const periodLabel = (r: TaxPackageRun) =>
    r.period_kind === 'quartal'
      ? `Q${r.period_index} ${r.period_year}`
      : r.period_kind === 'monat'
      ? `${MON[r.period_index - 1] ?? r.period_index} ${r.period_year}`
      : `${r.period_year}`
  const STATUS_INFO: Record<TaxPackageStatus, { label: string; bg: string; fg: string }> = {
    prepared: { label: 'Vorbereitet', bg: 'var(--status-paused-bg)', fg: 'var(--status-paused-fg)' },
    submitted: { label: 'Eingereicht', bg: 'var(--status-active-bg)', fg: 'var(--status-active-fg)' },
    paid: { label: 'Bezahlt', bg: 'var(--status-linked-bg)', fg: 'var(--status-linked-fg)' },
  }
  const fmt = (iso: string | null) => (iso ? new Date(iso).toLocaleDateString('de-DE') : null)
  const dateLine = (r: TaxPackageRun) => {
    const parts: string[] = []
    if (r.prepared_at) parts.push(`erstellt ${fmt(r.prepared_at)}`)
    if (r.submitted_at) parts.push(`eingereicht ${fmt(r.submitted_at)}`)
    if (r.paid_at) parts.push(`bezahlt ${fmt(r.paid_at)}`)
    return parts.join(' · ')
  }

  return (
    <div style={{
      border: '1px solid var(--color-border)', background: 'var(--color-surface)',
      marginTop: 18, borderRadius: 8,
    }}>
      <div
        onClick={onToggle}
        style={{ display: 'flex', alignItems: 'center', gap: 12, padding: '13px 16px', cursor: 'pointer', userSelect: 'none' }}
      >
        <ChevronRight
          size={14}
          style={{
            transition: 'transform .18s', color: 'var(--color-text-placeholder)',
            transform: open ? 'rotate(90deg)' : 'rotate(0deg)',
          }}
        />
        <span style={{ fontWeight: 600, fontSize: 14, color: 'var(--color-text-primary)' }}>Verlauf {year}</span>
        <span style={{ color: 'var(--color-text-muted)', fontSize: 12.5 }}>
          · {runsQ.isLoading ? 'wird geladen...' : `${sorted.length} ${sorted.length === 1 ? 'Lauf' : 'Läufe'} erfasst`}
        </span>
      </div>

      {open && (
        <div style={{ padding: '4px 16px 18px', borderTop: '1px solid var(--color-border)' }}>
          {runsQ.isLoading ? (
            <div style={{ color: 'var(--color-text-muted)', fontSize: 13, padding: '12px 0' }}>Wird geladen...</div>
          ) : runsQ.isError ? (
            <div style={{ color: 'var(--color-status-error, #c0392b)', fontSize: 13, padding: '12px 0' }}>
              Verlauf konnte nicht geladen werden - bitte erneut versuchen. (Das heisst nicht, dass keine Läufe erfasst sind.)
            </div>
          ) : sorted.length === 0 ? (
            <p style={{ fontSize: 12.5, color: 'var(--color-text-muted)', marginTop: 14, lineHeight: 1.6 }}>
              Noch keine Paket-Läufe für {year} erfasst. Sobald du ein Paket erstellst (Drive/ZIP) oder als
              eingereicht/abgeschickt markierst, erscheint es hier mit Status und Datum.
            </p>
          ) : (
            sorted.map(r => {
              const st = STATUS_INFO[r.status] ?? { label: r.status, bg: 'var(--color-surface-raised)', fg: 'var(--color-text-muted)' }
              const dl = dateLine(r)
              return (
                <div key={r.id} style={{ padding: '10px 0', borderBottom: '1px solid var(--color-border)' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 11 }}>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ fontWeight: 550, fontSize: 13.5, color: 'var(--color-text-primary)' }}>
                        {TYPE_LABEL[r.package_type] ?? r.package_type} · {periodLabel(r)}
                      </div>
                      {(dl || r.note) && (
                        <div style={{ color: 'var(--color-text-placeholder)', fontSize: 11.5, marginTop: 2 }}>
                          {dl}{dl && r.note ? ' · ' : ''}{r.note ?? ''}
                        </div>
                      )}
                    </div>
                    {r.package_ref && (
                      <a
                        href={r.package_ref}
                        target="_blank"
                        rel="noopener noreferrer"
                        style={{
                          fontSize: 11.5, fontWeight: 550, color: 'var(--color-accent)',
                          textDecoration: 'none', display: 'inline-flex', alignItems: 'center', gap: 4, flexShrink: 0,
                        }}
                      >
                        <ExternalLink size={11} />Drive
                      </a>
                    )}
                    <span style={{
                      display: 'inline-flex', alignItems: 'center', fontSize: 10.5, fontWeight: 600,
                      padding: '2px 8px', borderRadius: 5, flexShrink: 0,
                      background: st.bg, color: st.fg,
                    }}>
                      {st.label}
                    </span>
                  </div>
                </div>
              )
            })
          )}
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Gmail-Beleg-Scan (Option C, Slice 5) - read-only Trefferliste, kein Auto-Import
// ---------------------------------------------------------------------------
type GmailScanMode = 'jahr' | 'quartal' | 'monat' | 'retrospektiv'

function gmailStatusFarbe(status: string): { bg: string; fg: string } {
  if (status === 'neu') return { bg: 'var(--status-active-bg)', fg: 'var(--status-active-fg)' }
  if (status === 'manuell') return { bg: 'var(--status-paused-bg)', fg: 'var(--status-paused-fg)' }
  return { bg: 'var(--color-surface-raised)', fg: 'var(--color-text-placeholder)' } // dublette
}

// Ergebnis je uebernommenem Treffer: klares deutsches Label + Farbe (statt rohem Status-String).
// duplicate_candidate = semantischer Dedup-Treffer, NICHT hochgeladen -> Nutzer muss pruefen.
function gmailImportErg(status: string): { text: string; color: string } {
  switch (status) {
    case 'importiert': return { text: '✓ übernommen', color: 'var(--status-linked-fg, #2e7d32)' }
    case 'dublette': return { text: '• Dublette - übersprungen', color: 'var(--color-text-muted)' }
    case 'duplicate_candidate': return { text: '⚠ möglicher Doppelbeleg - bitte prüfen', color: 'var(--color-warning)' }
    case 'nicht_referenzierbar': return { text: '• nicht auffindbar', color: 'var(--color-warning)' }
    case 'fehler': return { text: '• Fehler', color: 'var(--color-danger, #c0392b)' }
    default: return { text: `• ${status}`, color: 'var(--color-warning)' }
  }
}

function GmailScanSection({ year }: { year: number }) {
  const qc = useQueryClient()
  const scan = useGmailScan()
  const imp = useGmailImport()
  const [mode, setMode] = useState<GmailScanMode>('quartal')
  const [idx, setIdx] = useState(1)
  // Auswahl + bereits-uebernommen-Status (lokal, statt nach jedem Import erneut per IMAP zu scannen).
  const [sel, setSel] = useState<Set<string>>(new Set())
  const [uebernommen, setUebernommen] = useState<Map<string, GmailImportResponse['results'][number]>>(new Map())
  const MON = ['Jan', 'Feb', 'Mrz', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez']

  const keyOf = (h: { gmail_message_id: string; attachment_idx: number }) => `${h.gmail_message_id}-${h.attachment_idx}`

  // Bei jeder neuen/geaenderten Suche Auswahl + Uebernahme-Status verwerfen (sonst stale unter neuer Periode).
  const verwerfen = () => { scan.reset(); imp.reset(); setSel(new Set()); setUebernommen(new Map()) }
  useEffect(() => { verwerfen() }, [year])  // eslint-disable-line react-hooks/exhaustive-deps
  const wechsleMode = (m: GmailScanMode) => { setMode(m); setIdx(1); verwerfen() }
  const wechsleIdx = (n: number) => { setIdx(n); verwerfen() }

  const run = () => {
    setSel(new Set()); setUebernommen(new Map()); imp.reset()
    if (mode === 'retrospektiv') scan.mutate({ mode: 'retrospektiv' })
    else if (mode === 'jahr') scan.mutate({ mode: 'jahr', year })
    else if (mode === 'quartal') scan.mutate({ mode: 'quartal', year, quarter: idx })
    else scan.mutate({ mode: 'monat', year, month: idx })
  }

  const res = scan.data
  const hits: GmailScanHit[] = res?.hits ?? []
  // Uebernehmbar = neuer Treffer mit Dateinamen-Vorschlag, noch nicht in dieser Sitzung uebernommen.
  // Waehrend eines (Re-)Scans nichts auswaehlbar: sonst werden gerade importierte Zeilen im
  // Pending-Fenster (alte scan.data sichtbar, uebernommen schon geleert) faelschlich wieder waehlbar.
  const istUebernehmbar = (h: GmailScanHit) =>
    !scan.isPending && h.status === 'neu' && !!h.vorschlag_dateiname && !uebernommen.has(keyOf(h))
  // Legacy-Doppel-Risiko gilt fuer JEDEN zurueckliegenden Zeitraum (Alt-Importe stehen nicht in
  // processed_message), nicht nur retrospektiv. Nur der laufende Monat ist sicher.
  const jetzt = new Date()
  const istLaufenderMonat = mode === 'monat' && year === jetzt.getFullYear() && idx === jetzt.getMonth() + 1
  const uebernehmbareKeys = hits.filter(istUebernehmbar).map(keyOf)
  const alleGewaehlt = uebernehmbareKeys.length > 0 && uebernehmbareKeys.every(k => sel.has(k))

  const toggle = (k: string) => setSel(s => { const n = new Set(s); n.has(k) ? n.delete(k) : n.add(k); return n })
  const toggleAlle = () => setSel(alleGewaehlt ? new Set() : new Set(uebernehmbareKeys))

  const uebernehmen = () => {
    const items: GmailImportItem[] = hits
      .filter(h => sel.has(keyOf(h)) && istUebernehmbar(h))
      .map(h => ({
        gmail_message_id: h.gmail_message_id,
        attachment_idx: h.attachment_idx,
        ziel_dateiname: h.vorschlag_dateiname as string,
        beleg_typ: h.beleg_typ,
        rechnungsdatum: h.rechnungsdatum,
      }))
    if (!items.length) return
    imp.mutate(items, {
      onSuccess: (data) => {
        setUebernommen(prev => {
          const m = new Map(prev)
          for (const r of data.results) m.set(`${r.gmail_message_id}-${r.attachment_idx}`, r)
          return m
        })
        setSel(new Set())
        // Belege liegen jetzt in der Inbox -> Quellenabdeckung/Sync-Status koennen sich aendern.
        qc.invalidateQueries({ queryKey: ['tax-package-source-readiness'] })
        qc.invalidateQueries({ queryKey: ['document-source-sync-status'] })
      },
    })
  }

  const impRes = imp.data
  return (
    <div style={{ margin: '18px 0 6px' }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8 }}>
        <span style={{ fontSize: 11, textTransform: 'uppercase', letterSpacing: '.08em', color: 'var(--color-text-placeholder)', fontWeight: 600 }}>
          Gmail durchsuchen
        </span>
        <button
          onClick={run}
          disabled={scan.isPending}
          style={cardBtnStyle({ busy: scan.isPending })}
          title="Gmail nach Belegen des Zeitraums durchsuchen (read-only, kein Import)"
        >
          <Search size={13} />{scan.isPending ? 'Suche läuft…' : 'Durchsuchen'}
        </button>
      </div>

      {/* Periodenwahl */}
      <div style={{ display: 'inline-flex', border: '1px solid var(--color-border)', borderRadius: 8, overflow: 'hidden', marginBottom: mode === 'quartal' || mode === 'monat' ? 8 : 0 }}>
        {(['monat', 'quartal', 'jahr', 'retrospektiv'] as const).map(m => (
          <button
            key={m}
            onClick={() => wechsleMode(m)}
            style={{
              background: mode === m ? 'var(--color-primary-50)' : 'var(--color-surface)',
              border: 'none', borderRight: '1px solid var(--color-border)',
              padding: '6px 12px', fontSize: 12.5, cursor: 'pointer', fontFamily: 'inherit',
              color: mode === m ? 'var(--color-text-primary)' : 'var(--color-text-muted)',
              fontWeight: mode === m ? 600 : 400,
              boxShadow: mode === m ? 'inset 0 -2px 0 var(--color-primary-500)' : 'none',
            }}
          >
            {m === 'monat' ? 'Monat' : m === 'quartal' ? 'Quartal' : m === 'jahr' ? `Jahr ${year}` : 'Retrospektiv'}
          </button>
        ))}
      </div>
      {(mode === 'quartal' || mode === 'monat') && (
        <div style={{ display: 'grid', gridTemplateColumns: `repeat(${mode === 'quartal' ? 4 : 6},1fr)`, gap: 6 }}>
          {Array.from({ length: mode === 'quartal' ? 4 : 12 }, (_, i) => i + 1).map(n => (
            <button
              key={n}
              onClick={() => wechsleIdx(n)}
              style={{
                border: `1px solid ${n === idx ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
                background: 'var(--color-surface)', borderRadius: 6, padding: '6px 0', fontSize: 12,
                cursor: 'pointer', fontFamily: 'inherit', fontWeight: n === idx ? 600 : 400,
                color: n === idx ? 'var(--color-text-primary)' : 'var(--color-text-muted)',
              }}
            >
              {mode === 'quartal' ? `Q${n}` : MON[n - 1]}
            </button>
          ))}
        </div>
      )}

      {scan.isError && (
        <div style={{ fontSize: 12.5, color: 'var(--color-danger, #c0392b)', marginTop: 8 }}>
          {scan.error instanceof Error ? scan.error.message : 'Scan fehlgeschlagen.'}
        </div>
      )}

      {res && (
        <div style={{ marginTop: 10 }}>
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, marginBottom: 6 }}>
            <span style={{ fontSize: 12.5, color: 'var(--color-text-muted)' }}>
              {res.counts.gesamt} Treffer · {res.counts.neu} neu · {res.counts.dublette} Dublette · {res.counts.manuell} manuell
            </span>
            {uebernehmbareKeys.length > 0 && (
              <div style={{ display: 'inline-flex', alignItems: 'center', gap: 8, flexShrink: 0 }}>
                <button
                  onClick={toggleAlle}
                  style={{ background: 'none', border: 'none', cursor: 'pointer', fontFamily: 'inherit',
                    fontSize: 11.5, color: 'var(--color-text-muted)', textDecoration: 'underline', padding: 0 }}
                  title="Alle uebernehmbaren Treffer aus-/abwaehlen"
                >
                  {alleGewaehlt ? 'Auswahl aufheben' : `Alle ${uebernehmbareKeys.length} wählen`}
                </button>
                <button
                  onClick={uebernehmen}
                  disabled={sel.size === 0 || imp.isPending}
                  style={cardBtnStyle({ variant: 'primary', disabled: sel.size === 0 || imp.isPending, busy: imp.isPending })}
                  title="Ausgewählte Belege in die Belege-Inbox auf Google Drive übernehmen"
                >
                  <Upload size={13} />{imp.isPending ? 'Übernehme…' : `${sel.size} übernehmen`}
                </button>
              </div>
            )}
          </div>
          {res.truncated && (
            <div style={{ fontSize: 12, color: 'var(--color-warning)', marginBottom: 6 }}>
              ⚠ Trefferliste gekappt - nicht vollständig. Zeitraum enger wählen.
            </div>
          )}
          {!res.pdf_text_verfuegbar && (
            <div style={{ fontSize: 11.5, color: 'var(--color-text-placeholder)', marginBottom: 6 }}>
              Hinweis: PDF-Detailauslesung (Datum/Betrag) inaktiv (pdfplumber nicht installiert) - Treffer landen in „manuell".
            </div>
          )}
          {!istLaufenderMonat && uebernehmbareKeys.length > 0 && (
            <div style={{ fontSize: 11.5, color: 'var(--color-warning)', marginBottom: 6 }}>
              ⚠ Zurückliegender Zeitraum: Belege, die früher schon anderswo abgelegt wurden (Alt-Importe
              vor dieser Funktion), werden noch nicht erkannt - hier können Doppel entstehen. Für den
              laufenden Monatsabschluss ist die Übernahme sicher.
            </div>
          )}
          {imp.isError && (
            <div style={{ fontSize: 12.5, color: 'var(--color-danger, #c0392b)', marginBottom: 6 }}>
              {imp.error instanceof Error ? imp.error.message : 'Übernahme fehlgeschlagen.'}
            </div>
          )}
          {impRes && (
            <div style={{ fontSize: 12, color: 'var(--color-text-muted)', marginBottom: 6 }}>
              Übernommen: {impRes.counts.importiert} · Dublette {impRes.counts.dublette}
              {impRes.counts.duplicate_candidate > 0 ? ` · zu prüfen ${impRes.counts.duplicate_candidate}` : ''}
              {impRes.counts.nicht_referenzierbar > 0 ? ` · nicht auffindbar ${impRes.counts.nicht_referenzierbar}` : ''}
              {impRes.counts.fehler > 0 ? ` · Fehler ${impRes.counts.fehler}` : ''}
            </div>
          )}
          {hits.length === 0 ? (
            <div style={{ fontSize: 13, color: 'var(--color-text-muted)', padding: '8px 0' }}>Keine Beleg-Anhänge im Zeitraum gefunden.</div>
          ) : (
            hits.map(h => {
              const k = keyOf(h)
              const c = gmailStatusFarbe(h.status)
              const erg = uebernommen.get(k)
              const waehlbar = istUebernehmbar(h)
              return (
                <div key={k} style={{ padding: '8px 0', borderBottom: '1px solid var(--color-border)' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                    {waehlbar ? (
                      <input
                        type="checkbox"
                        checked={sel.has(k)}
                        onChange={() => toggle(k)}
                        style={{ flexShrink: 0, cursor: 'pointer', width: 15, height: 15 }}
                        title="Für Übernahme auswählen"
                      />
                    ) : (
                      <span style={{ width: 15, flexShrink: 0 }} />
                    )}
                    <span style={{ display: 'inline-flex', fontSize: 10.5, fontWeight: 600, padding: '2px 8px', borderRadius: 5, background: c.bg, color: c.fg, flexShrink: 0 }}>
                      {h.status}{h.beleg_typ ? ` · ${h.beleg_typ}` : ''}
                    </span>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ fontSize: 13, color: 'var(--color-text-primary)', fontWeight: 550, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{h.betreff}</div>
                      <div style={{ fontSize: 11.5, color: 'var(--color-text-placeholder)' }}>
                        {h.absender}{h.rechnungsdatum ? ` · ${h.rechnungsdatum}` : h.mail_datum ? ` · Mail ${h.mail_datum}` : ''}
                        {h.betrag != null ? ` · ${eur(h.betrag)}` : ''}
                      </div>
                      {h.vorschlag_dateiname && (
                        <div style={{ fontSize: 11, color: 'var(--color-text-muted)', fontFamily: 'monospace', marginTop: 2 }}>{h.vorschlag_dateiname}</div>
                      )}
                      {erg && (() => {
                        const e = gmailImportErg(erg.status)
                        return (
                          <div style={{ fontSize: 11, marginTop: 2, color: e.color }}>
                            {e.text}{erg.status !== 'importiert' && erg.detail ? `: ${erg.detail}` : ''}
                          </div>
                        )
                      })()}
                    </div>
                  </div>
                </div>
              )
            })
          )}
          <div style={{ fontSize: 11, color: 'var(--color-text-placeholder)', marginTop: 8 }}>
            Übernahme schreibt die ausgewählten PDFs in die Belege-Inbox auf Google Drive und markiert sie
            als verarbeitet (Dublette-Schutz). „manuell" und „Dublette" sind nicht auswählbar.
          </div>
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Datenbasis-Akkordeon
// ---------------------------------------------------------------------------
function DatenbasisAkkordeon({
  open,
  onToggle,
  sourcesQ,
  year,
}: {
  open: boolean
  onToggle: () => void
  sourcesQ: ReturnType<typeof useTaxPackageSourceReadinessQuery>
  year: number
}) {
  const sources = sourcesQ.data?.sources ?? []
  const needsAction = sources.filter(s => s.ui_status === 'manual_ready' || s.ui_status === 'needs_credentials').length
  const ok = sources.filter(s => s.ui_status === 'configured' || s.ui_status === 'manual_ready').length

  const syncSource = useSyncDocumentSource()
  const createDraft = useCreateDocumentFyrstCsvDraft()
  const commitDraft = useCommitDocumentFyrstCsvDraft()
  const importSource = useImportDocumentFyrstSource()
  const driveInboxScan = useScanDriveInboxApi()
  const fileRef = useRef<HTMLInputElement | null>(null)
  const gmailRef = useRef<HTMLDivElement | null>(null)
  // Kontoauszug-Quelle (Drive-Ordner/lokaler Ordner) als Import-Quelle statt manuellem Upload.
  const [showSource, setShowSource] = useState(false)
  const sourceQ = useDocumentFyrstSource(showSource)
  const [importingRef, setImportingRef] = useState<string | null>(null)

  // Letztes Sync-Ergebnis je Quelle (id -> Response oder Fehlertext) fuer die Inline-Meldung.
  const [syncResults, setSyncResults] = useState<Record<string, { status: string; message: string }>>({})
  const [runningSource, setRunningSource] = useState<string | null>(null)
  const [bulkRunning, setBulkRunning] = useState(false)
  // Kontoauszug-CSV-Importflow: Draft -> Vorschau -> Commit.
  const [draft, setDraft] = useState<DocumentFyrstImportDraftResponse | null>(null)
  const [draftError, setDraftError] = useState<string | null>(null)
  const [committed, setCommitted] = useState<string | null>(null)

  const recordSync = (id: string, res: DocumentSourceSyncResponse) => {
    setSyncResults(prev => ({ ...prev, [id]: { status: res.status, message: res.message } }))
  }

  const runSync = async (id: SyncSourceId) => {
    setRunningSource(id)
    try {
      const res = await syncSource.mutateAsync({ source: id, year })
      recordSync(id, res)
    } catch (err) {
      setSyncResults(prev => ({
        ...prev,
        [id]: { status: 'error', message: err instanceof Error ? err.message : 'Sync fehlgeschlagen.' },
      }))
    } finally {
      setRunningSource(null)
    }
  }

  // Belege-Inbox per Drive-API scannen (kein lokaler Mount) und ins Beleg-Inbox importieren.
  const runDriveInbox = async () => {
    setRunningSource('tank_inbox')
    try {
      const res = await driveInboxScan.mutateAsync({})
      const imported = res.created_count ?? 0
      const dup = res.duplicate_count ?? 0
      const rej = Math.max(0, (res.rejected_count ?? 0) - dup)
      const status = imported > 0 ? (rej > 0 ? 'partial' : 'success') : (rej > 0 ? 'error' : 'noop')
      setSyncResults(prev => ({ ...prev, tank_inbox: {
        status,
        message: `${imported} Belege importiert${dup ? `, ${dup} Dubletten` : ''}${rej ? `, ${rej} nicht lesbar` : ''}.`,
      }}))
    } catch (err) {
      setSyncResults(prev => ({
        ...prev,
        tank_inbox: { status: 'error', message: err instanceof Error ? err.message : 'Belege-Inbox-Scan fehlgeschlagen.' },
      }))
    } finally {
      setRunningSource(null)
    }
  }

  // S9: alle konfigurierten Quellen nacheinander abrufen (kein Parallel-Hammer auf dieselbe
  // DB-Verbindung): API-Umsatzquellen (sync) + die Belege-Inbox (Drive-Scan). Gmail bleibt
  // bewusst manuell (Scan + Auswahl), der Kontoauszug ist Upload - beide nicht im Bulk.
  const runAll = async () => {
    const targets = sources.filter(s => isSyncSource(s.id) && s.action_enabled)
    const inbox = sources.find(s => s.id === 'tank_inbox' && s.action_enabled)
    if (targets.length === 0 && !inbox) return
    setBulkRunning(true)
    try {
      for (const s of targets) {
        if (!isSyncSource(s.id)) continue
        setRunningSource(s.id)
        try {
          const res = await syncSource.mutateAsync({ source: s.id, year })
          recordSync(s.id, res)
        } catch (err) {
          setSyncResults(prev => ({
            ...prev,
            [s.id]: { status: 'error', message: err instanceof Error ? err.message : 'Sync fehlgeschlagen.' },
          }))
        }
      }
      if (inbox) await runDriveInbox()
    } finally {
      setRunningSource(null)
      setBulkRunning(false)
    }
  }

  const onCsvSelected = async (file: File | undefined) => {
    if (!file) return
    setDraftError(null)
    setCommitted(null)
    setDraft(null)
    try {
      const res = await createDraft.mutateAsync({ file, year })
      setDraft(res)
    } catch (err) {
      setDraftError(err instanceof Error ? err.message : 'CSV konnte nicht gelesen werden.')
    }
  }

  const onCommitDraft = async () => {
    if (!draft) return
    setDraftError(null)
    try {
      const res = await commitDraft.mutateAsync({ draftId: draft.draft.id })
      setCommitted(
        `${res.inserted_count} Buchungen importiert` +
          (res.already_committed_count ? `, ${res.already_committed_count} bereits vorhanden` : '') + '.',
      )
      setDraft(null)
    } catch (err) {
      setDraftError(err instanceof Error ? err.message : 'Import fehlgeschlagen.')
    }
  }

  const onImportFromSource = async (ref: string) => {
    setDraftError(null)
    setCommitted(null)
    setDraft(null)
    setImportingRef(ref)
    try {
      const res = await importSource.mutateAsync({ ref, year })
      setDraft(res)
    } catch (err) {
      setDraftError(err instanceof Error ? err.message : 'Kontoauszug aus der Quelle konnte nicht gelesen werden.')
    } finally {
      setImportingRef(null)
    }
  }

  const syncableCount = sources.filter(s => (isSyncSource(s.id) || s.id === 'tank_inbox') && s.action_enabled).length
  // Alle DB-mutierenden Abrufe serialisieren (kein paralleler Sync/Scan/CSV-Import -> keine
  // SQLite-busy-Races): API-Sync, Drive-Inbox-Scan UND der Kontoauszug-CSV-Flow.
  const anyServerBusy = bulkRunning || syncSource.isPending || driveInboxScan.isPending
    || createDraft.isPending || commitDraft.isPending || importSource.isPending

  const uiStatusDot = (status: string) => {
    if (status === 'configured') return 'var(--color-success)'
    if (status === 'manual_ready' || status === 'connection_error') return 'var(--color-warning)'
    return 'var(--color-text-placeholder)'
  }

  // Aktions-Button je Quelle: API-Quellen -> echter Sync; fyrst_csv -> CSV-Picker oeffnen;
  // Belege-Inbox-Drive-Ordner (aus der Backend-Quellenliste) zum Oeffnen.
  // Jede abrufbare Quelle bekommt ihren quelltyp-spezifischen Icon-Button. tank_inbox scannt
  // die Belege-Inbox per Drive-API (nicht verbunden -> sichtbarer 422-Fehler, kein toter Klick).
  const showAction = (s: { id: string; action_enabled: boolean }) =>
    s.action_enabled && (
      isSyncSource(s.id) || s.id === 'fyrst_csv' || s.id === 'gmail' || s.id === 'tank_inbox'
    )

  return (
    <div style={{
      border: '1px solid var(--color-border)', background: 'var(--color-surface)',
      marginTop: 18, borderRadius: 8,
    }}>
      <div
        onClick={onToggle}
        style={{
          display: 'flex', alignItems: 'center', gap: 12,
          padding: '13px 16px', cursor: 'pointer', userSelect: 'none',
        }}
      >
        <ChevronRight
          size={14}
          style={{
            transition: 'transform .18s', color: 'var(--color-text-placeholder)',
            transform: open ? 'rotate(90deg)' : 'rotate(0deg)',
          }}
        />
        <span style={{ fontWeight: 600, fontSize: 14, color: 'var(--color-text-primary)' }}>
          Datenbasis {year}
        </span>
        {sourcesQ.isLoading ? (
          <span style={{ color: 'var(--color-text-muted)', fontSize: 12.5 }}>Wird geladen...</span>
        ) : (
          <span style={{ color: 'var(--color-text-muted)', fontSize: 12.5 }}>
            · <strong style={{ color: 'var(--color-text-primary)' }}>{ok}/{sources.length} Quellen aktuell</strong>
            {needsAction > 0 && (
              <span style={{ color: 'var(--color-warning)' }}> · {needsAction} Aktion erforderlich</span>
            )}
          </span>
        )}
        {/* Fortschrittspunkte */}
        <div style={{ display: 'flex', gap: 3, marginLeft: 'auto' }}>
          {sources.slice(0, 7).map((s, i) => (
            <div
              key={i}
              style={{
                width: 13, height: 8,
                background: s.ui_status === 'configured'
                  ? 'var(--color-primary-500)'
                  : s.ui_status === 'manual_ready' || s.ui_status === 'connection_error'
                    ? 'var(--color-warning)'
                    : 'var(--color-border)',
              }}
            />
          ))}
        </div>
      </div>

      {open && (
        <div style={{ padding: '4px 16px 18px', borderTop: '1px solid var(--color-border)' }}>
          <p style={{ fontSize: 12.5, color: 'var(--color-text-muted)', marginTop: 14 }}>
            Grundlage für alle Pakete (DE, Voranmeldung, AT, OSS). Der Kontoauszug ist die Wahrheit.
          </p>

          {/* Versteckter Datei-Input - getriggert vom Kontoauszug-Button in der Quellen-Liste. */}
          <input
            ref={fileRef}
            type="file"
            accept=".csv"
            style={{ display: 'none' }}
            disabled={createDraft.isPending}
            onChange={e => {
              const f = e.target.files?.[0]
              e.target.value = '' // erlaubt erneutes Auswaehlen derselben Datei
              void onCsvSelected(f)
            }}
          />

          {draftError && (
            <div style={{ fontSize: 12.5, color: 'var(--color-danger, #c0392b)', margin: '0 0 12px' }}>
              {draftError}
            </div>
          )}
          {committed && (
            <div style={{ fontSize: 12.5, color: 'var(--color-success)', margin: '0 0 12px' }}>
              ✓ {committed}
            </div>
          )}

          {draft && (
            <div style={{
              border: '1px solid var(--color-border)', background: 'var(--color-surface)',
              padding: '14px 16px', margin: '0 0 14px', borderRadius: 8,
            }}>
              <div style={{ fontWeight: 600, fontSize: 13, color: 'var(--color-text-primary)', marginBottom: 6 }}>
                Import-Vorschau · {draft.draft.filename}
              </div>
              <div style={{ fontSize: 12.5, color: 'var(--color-text-muted)', marginBottom: 4 }}>
                {draft.draft.row_count} Zeilen · {draft.draft.importable_count} importierbar
                {draft.draft.duplicate_count > 0 && ` · ${draft.draft.duplicate_count} Dubletten`}
                {draft.draft.out_of_year_count > 0 && ` · ${draft.draft.out_of_year_count} ausserhalb ${year}`}
                {draft.draft.error_count > 0 && ` · ${draft.draft.error_count} Fehler`}
              </div>
              {draft.note && (
                <div style={{ fontSize: 12, color: 'var(--color-text-placeholder)', marginBottom: 10 }}>{draft.note}</div>
              )}
              {draft.storage && draft.storage.storage_status && (
                <div style={{
                  fontSize: 12, marginBottom: 10,
                  color: draft.storage.storage_status === 'failed'
                    ? 'var(--color-text-primary)' : 'var(--color-text-muted)',
                }}>
                  {draft.storage.storage_status === 'failed' ? '⚠ ' : ''}
                  {draft.storage.storage_message
                    ?? (draft.storage.storage_status === 'archived' ? 'Kontoauszug abgelegt.' : '')}
                  {draft.storage.storage_target === 'drive' && draft.storage.drive_file_url && (
                    <>
                      {' '}
                      <a href={draft.storage.drive_file_url} target="_blank" rel="noreferrer"
                         style={{ color: 'var(--color-primary-600)' }}>in Drive öffnen</a>
                    </>
                  )}
                </div>
              )}
              <div style={{ display: 'flex', gap: 8 }}>
                <button
                  onClick={() => void onCommitDraft()}
                  disabled={anyServerBusy || draft.draft.importable_count === 0}
                  style={cardBtnStyle({
                    variant: 'primary',
                    disabled: anyServerBusy || draft.draft.importable_count === 0,
                    busy: commitDraft.isPending,
                  })}
                >
                  <Check size={13} />{commitDraft.isPending ? 'Importiere...' : `${draft.draft.importable_count} importieren`}
                </button>
                <button
                  onClick={() => { setDraft(null); setDraftError(null) }}
                  disabled={commitDraft.isPending}
                  style={cardBtnStyle({ disabled: commitDraft.isPending })}
                >
                  <X size={13} />Verwerfen
                </button>
              </div>
            </div>
          )}

          {/* Kanonische Buchhaltungs-Ordner auf Drive (Belege-Inbox, Belegdatenbank, Kontoauszug-SSOT) */}
          {(sourcesQ.data?.drive_folders?.length ?? 0) > 0 && (
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center', margin: '4px 0 2px' }}>
              <span style={{ fontSize: 11, textTransform: 'uppercase', letterSpacing: '.08em', color: 'var(--color-text-placeholder)', fontWeight: 600 }}>
                Drive-Ordner
              </span>
              {sourcesQ.data!.drive_folders!.map(f => (
                <a
                  key={f.url}
                  href={f.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  style={{
                    display: 'inline-flex', alignItems: 'center', gap: 5, fontSize: 12, fontWeight: 550,
                    color: 'var(--color-accent)', textDecoration: 'none',
                    border: '1px solid var(--color-border)', background: 'var(--color-surface)',
                    padding: '4px 9px', borderRadius: 6,
                  }}
                >
                  <FolderOpen size={12} />{f.label}
                </a>
              ))}
            </div>
          )}

          {/* Gmail-Beleg-Scan (read-only Trefferliste) */}
          <div ref={gmailRef}>
            <GmailScanSection year={year} />
          </div>

          {/* Quellen-Liste */}
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', margin: '18px 0 6px' }}>
            <span style={{ fontSize: 11, textTransform: 'uppercase', letterSpacing: '.08em', color: 'var(--color-text-placeholder)', fontWeight: 600 }}>
              Quellen
            </span>
            {syncableCount > 0 && (
              <button
                onClick={() => void runAll()}
                disabled={anyServerBusy}
                style={cardBtnStyle({ disabled: anyServerBusy, busy: bulkRunning })}
                title="Alle abrufbaren Quellen nacheinander: API-Umsaetze + Belege-Inbox-Scan"
              >
                <RefreshCw size={13} />{bulkRunning ? 'Synchronisiere...' : `Alle synchronisieren (${syncableCount})`}
              </button>
            )}
          </div>

          {sourcesQ.isLoading && (
            <div style={{ color: 'var(--color-text-muted)', fontSize: 13, padding: '12px 0' }}>
              Wird geladen...
            </div>
          )}

          {([
            { key: 'umsatz', label: 'Umsatz- & Kontoquellen' },
            { key: 'beleg', label: 'Belegquellen (Nachweise)' },
            // A4 (fail-soft): Auffang-Gruppe fuer Quellen, deren Backend-category fehlt oder
            // unbekannt ist. Ohne sie entfernt eine skewe/teil-deployte Backend-Antwort solche
            // Quellen LAUTLOS aus der ganzen Liste (fail-closed - die "verschwundenen Quellen").
            // Ehrliche Beschriftung (kein erfundenes Kategorie-Mapping), damit die Quelle sichtbar
            // bleibt und der Backend-Skew erkennbar ist.
            { key: '__rest__', label: 'Weitere Quellen (Kategorie fehlt - Backend pruefen)' },
          ] as const).map(group => {
            // Gruppierung kommt vom Backend-Feld source.category (P3 #4). Strikt nach category -
            // ABER unbekannte/fehlende category fallen in die __rest__-Auffanggruppe statt zu
            // verschwinden (A4: Skew darf die Liste nicht leeren).
            const KNOWN_CATS: string[] = ['umsatz', 'beleg']
            const groupSources = group.key === '__rest__'
              ? sources.filter(s => !KNOWN_CATS.includes(s.category))
              : sources.filter(s => s.category === group.key)
            if (groupSources.length === 0) return null
            return (
              <div key={group.key}>
                <div style={{
                  fontSize: 10.5, textTransform: 'uppercase', letterSpacing: '.07em',
                  color: 'var(--color-text-placeholder)', fontWeight: 600, margin: '12px 0 2px',
                }}>
                  {group.label}
                </div>
                {groupSources.map(s => (
            <div key={s.id} style={{ padding: '10px 0', borderBottom: '1px solid var(--color-border)' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 11 }}>
                <div style={{
                  width: 8, height: 8, borderRadius: '50%', flexShrink: 0,
                  background: uiStatusDot(s.ui_status),
                }} />
                <div style={{ flex: 1 }}>
                  <div style={{ fontWeight: 550, fontSize: 13.5, color: 'var(--color-text-primary)' }}>{s.label}</div>
                  <div style={{ color: 'var(--color-text-placeholder)', fontSize: 11.5 }}>{s.coverage}</div>
                  {/* Kontoauszug hat zwei Wege - Klartext-Legende, damit die zwei Icons ohne Hover verstaendlich sind */}
                  {s.id === 'fyrst_csv' && (
                    <div style={{
                      color: 'var(--color-text-placeholder)', fontSize: 11, marginTop: 3,
                      display: 'flex', flexWrap: 'wrap', columnGap: 12, rowGap: 2,
                    }}>
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                        <Download size={11} /> aus Drive-/lokaler Quelle laden
                      </span>
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                        <Upload size={11} /> Datei hochladen, zugleich Drive-Ablage
                      </span>
                    </div>
                  )}
                </div>
                {showAction(s) && (
                  <div style={{ display: 'flex', gap: 7, flexShrink: 0 }}>
                    {/* Kontoauszug: sekundaerer Icon-Button "aus Drive-/lokaler Quelle laden" */}
                    {s.id === 'fyrst_csv' && (
                      <button
                        onClick={() => setShowSource(v => !v)}
                        title={showSource ? 'Quelle schliessen' : 'Kontoauszug aus Drive-/lokaler Quelle laden (vorhandene CSV importieren)'}
                        aria-label={showSource ? 'Quelle schliessen' : 'Kontoauszug aus Drive-/lokaler Quelle laden'}
                        style={{ ...cardBtnStyle({ variant: 'default' }), padding: '6px 8px' }}
                      >
                        <Download size={14} />
                      </button>
                    )}
                    {/* Primaere Abruf-Aktion je Quelltyp - icon-only (Brand), Aktion im title/aria-label */}
                    <button
                      onClick={() => {
                        if (isSyncSource(s.id)) void runSync(s.id)
                        else if (s.id === 'fyrst_csv') fileRef.current?.click()
                        else if (s.id === 'gmail') gmailRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
                        else if (s.id === 'tank_inbox') void runDriveInbox()
                      }}
                      disabled={anyServerBusy}
                      title={runningSource === s.id
                        ? 'Läuft…'
                        : s.id === 'fyrst_csv'
                        ? 'Kontoauszug-Datei hochladen - wird zugleich in Drive abgelegt (falls Ordner konfiguriert)'
                        : s.action_label}
                      aria-label={s.id === 'fyrst_csv' ? 'Kontoauszug-Datei hochladen' : s.action_label}
                      style={{
                        ...cardBtnStyle({
                          variant: 'primary',
                          disabled: anyServerBusy,
                          busy: runningSource === s.id,
                        }),
                        padding: '6px 8px',
                      }}
                    >
                      {s.id === 'gmail' ? <Search size={14} />
                        : s.id === 'tank_inbox' ? <RefreshCw size={14} />
                        : isSyncSource(s.id) ? <RefreshCw size={14} />
                        : <Upload size={14} />}
                    </button>
                  </div>
                )}
              </div>

              {/* Drive-Ordner inline konfigurierbar (bidirektional mit Einstellungen) */}
              {s.id === 'fyrst_csv' && (
                <DriveFolderConfig
                  service="fyrst_csv"
                  field="drive_folder_url"
                  label="Drive-Ordner Kontoauszug"
                  hint="Drive-Ordner-URL hinterlegen, damit Kontoauszüge aus Drive geladen und beim Upload dorthin abgelegt werden."
                />
              )}
              {s.id === 'tank_inbox' && (
                <DriveFolderConfig
                  service="receipt_upload"
                  field="upload_target_folder_url"
                  label="Drive-Ordner Belege-Inbox"
                  hint="Drive-Ordner-URL hinterlegen, damit die Belege-Inbox per Drive gescannt werden kann."
                />
              )}

              {/* Kontoauszug-Quelle: Drive-/lokale CSVs zum Importieren, direkt unter der Zeile */}
              {s.id === 'fyrst_csv' && showSource && (
                <div style={{ marginTop: 8, paddingLeft: 19, fontSize: 12.5 }}>
                  {sourceQ.isLoading && <div style={{ color: 'var(--color-text-muted)' }}>Quelle wird gelesen...</div>}
                  {sourceQ.isError && (
                    <div style={{ color: 'var(--color-text-primary)' }}>
                      ⚠ {sourceQ.error instanceof Error ? sourceQ.error.message : 'Quelle konnte nicht gelesen werden.'}
                    </div>
                  )}
                  {sourceQ.data && sourceQ.data.source_type === null && (
                    <div style={{ color: 'var(--color-text-placeholder)' }}>{sourceQ.data.note}</div>
                  )}
                  {sourceQ.data && sourceQ.data.source_type && sourceQ.data.files.length === 0 && (
                    <div style={{ color: 'var(--color-text-placeholder)' }}>Keine CSV in der Quelle gefunden.</div>
                  )}
                  {sourceQ.data?.files.map(f => (
                    <div key={f.ref} style={{
                      display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12,
                      padding: '7px 0', borderBottom: '1px solid var(--color-border)',
                    }}>
                      <span style={{ color: 'var(--color-text-primary)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                        {f.name}
                        {f.modified_time && (
                          <span style={{ color: 'var(--color-text-placeholder)', marginLeft: 6 }}>{f.modified_time.slice(0, 10)}</span>
                        )}
                      </span>
                      <button
                        onClick={() => void onImportFromSource(f.ref)}
                        disabled={anyServerBusy}
                        title="Diesen Kontoauszug importieren"
                        style={cardBtnStyle({
                          variant: 'primary',
                          disabled: anyServerBusy,
                          busy: importingRef === f.ref,
                        })}
                      >
                        {importingRef === f.ref ? 'Lese...' : 'Importieren'}
                      </button>
                    </div>
                  ))}
                </div>
              )}
              {syncResults[s.id] && (
                <div style={{
                  fontSize: 11.5, marginTop: 5, paddingLeft: 19,
                  color: syncResults[s.id].status === 'error'
                    ? 'var(--color-danger, #c0392b)'
                    : syncResults[s.id].status === 'noop'
                    ? 'var(--color-text-muted)'
                    : 'var(--color-success)',
                }}>
                  {syncResults[s.id].message}
                </div>
              )}
              {s.month_grid && (
                <div style={{ display: 'flex', gap: 3, marginTop: 6, paddingLeft: 19 }}>
                  {s.month_grid.map((status, idx) => {
                    const MN = ['J','F','M','A','M','J','J','A','S','O','N','D']
                    const MNLong = ['Jan','Feb','Mrz','Apr','Mai','Jun','Jul','Aug','Sep','Okt','Nov','Dez']
                    const bg = status === 'has'
                      ? 'var(--status-linked-bg)'
                      : status === 'miss'
                      ? 'var(--status-paused-bg)'
                      : 'var(--color-surface-raised)'
                    const border = status === 'has'
                      ? 'var(--status-linked-fg)'
                      : status === 'miss'
                      ? 'var(--status-paused-fg)'
                      : 'var(--color-border)'
                    const color = status === 'has'
                      ? 'var(--status-linked-fg)'
                      : status === 'miss'
                      ? 'var(--status-paused-fg)'
                      : 'var(--color-text-placeholder)'
                    return (
                      <div
                        key={idx}
                        title={MNLong[idx]}
                        style={{
                          width: 17, height: 17, fontSize: 9, fontWeight: 600,
                          display: 'flex', alignItems: 'center', justifyContent: 'center',
                          background: bg, border: `1px solid ${border}`,
                          borderRadius: 3, color,
                        }}
                      >
                        {MN[idx]}
                      </div>
                    )
                  })}
                </div>
              )}
            </div>
                ))}
              </div>
            )
          })}
          {sources.some(s => s.month_grid) && (
            <div style={{ display: 'flex', gap: 12, marginTop: 8, fontSize: 11, color: 'var(--color-text-muted)', flexWrap: 'wrap' }}>
              <span>Monats-Abdeckung {year}:</span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                <span style={{ width: 10, height: 10, display: 'inline-block', background: 'var(--status-linked-bg)', border: '1px solid var(--status-linked-fg)', borderRadius: 2 }} />
                vorhanden
              </span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                <span style={{ width: 10, height: 10, display: 'inline-block', background: 'var(--status-paused-bg)', border: '1px solid var(--status-paused-fg)', borderRadius: 2 }} />
                fehlt
              </span>
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                <span style={{ width: 10, height: 10, display: 'inline-block', background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)', borderRadius: 2 }} />
                noch offen
              </span>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// UVA Panel (Self-ELSTER Herzstück)
// ---------------------------------------------------------------------------
function parseZeitraum(z: string): { year: number; kind: 'quartal' | 'monat'; index: number } | null {
  const qMatch = z.match(/^(\d{4})-Q([1-4])$/)
  if (qMatch) return { year: parseInt(qMatch[1]), kind: 'quartal', index: parseInt(qMatch[2]) }
  const mMatch = z.match(/^(\d{4})-(\d{2})$/)
  if (mMatch) {
    const index = parseInt(mMatch[2])
    if (index < 1 || index > 12) return null
    return { year: parseInt(mMatch[1]), kind: 'monat', index }
  }
  return null
}

function UvaPanel({
  preview,
  loading,
  error,
  periods,
  mode,
  onModeChange,
  selectedZeitraum,
  onSelectZeitraum,
  runs,
  onUpsert,
  upsertLoading,
}: {
  preview: ReturnType<typeof useSteuerpaketPreviewQuery>['data'] | null
  loading: boolean
  error: boolean
  periods: SteuerpaketPeriodOption[]
  mode: DeMode
  onModeChange: (m: DeMode) => void
  selectedZeitraum: string
  onSelectZeitraum: (z: string) => void
  runs: TaxPackageRun[]
  onUpsert: ReturnType<typeof useUpsertTaxPackageRun>['mutate']
  upsertLoading: boolean
}) {
  const today = new Date().toISOString().slice(0, 10)
  const [einreichDatum, setEinreichDatum] = useState(today)
  // Wie auf der UStVA-Seite: Werte des eigenen Rechners nicht weitergeben, sobald der Generator maßgeblich ist.
  const rechnerGesperrt = eigenerRechnerGesperrt(useGeneratorStatusQuery())
  useEffect(() => { setEinreichDatum(today) }, [selectedZeitraum]) // eslint-disable-line react-hooks/exhaustive-deps

  const parsedPeriod = parseZeitraum(selectedZeitraum)
  const uvstaRun = parsedPeriod
    ? runs.find(r =>
        r.package_type === 'de_ustva' &&
        r.period_year === parsedPeriod.year &&
        r.period_kind === parsedPeriod.kind &&
        r.period_index === parsedPeriod.index,
      )
    : undefined
  const selectedPeriod = periods.find(p => p.id === selectedZeitraum)
  // Finalitaet kommt aus dem GELADENEN Preview (period-spezifische Backend-Wahrheit
  // fuer selectedZeitraum), nicht aus selectedPeriod - sonst entstuende eine zweite
  // Wahrheit, die divergieren kann (z.B. Quartals-Zeitraum im Monats-Grid nicht
  // gefunden -> finale Meldung faelschlich als vorlaeufig). truth_status haengt hart
  // an der ustva_authority-Existenz (build_authority_output_overlay).
  const isFinal = preview?.truth_status === 'final'
  const auth = preview?.authority
  const rc = preview?.rechner_cases?.[0]?.output as Record<string, unknown> | undefined

  // KZ-Werte: authority wenn eingereicht, sonst rechner_case
  const kz81 = isFinal ? auth?.kz81_base : getRechnerKz(rc ?? {}, 'einnahmen_netto')
  const kzUst = isFinal ? auth?.kz81_tax : getRechnerKz(rc ?? {}, 'ausgangs_ust')
  const kz66 = isFinal ? auth?.kz66_vorsteuer : getRechnerKz(rc ?? {}, 'vorsteuer_kz66')
  const kz83 = isFinal ? auth?.kz83_zahllast : getRechnerKz(rc ?? {}, 'ust_zahllast')

  const MONATE_SHORT = ['Jan','Feb','Mrz','Apr','Mai','Jun','Jul','Aug','Sep','Okt','Nov','Dez']
  const year = selectedZeitraum.slice(0, 4)

  // Grid je nach Granularitaet: 4 Quartale oder 12 Monate des Jahres (auch ohne Daten)
  const cells = mode === 'quartal'
    ? [1, 2, 3, 4].map(qn => {
        const id = `${year}-Q${qn}`
        return { id, label: `Q${qn}`, period: periods.find(p => p.id === id) }
      })
    : Array.from({ length: 12 }, (_, i) => {
        const id = `${year}-${String(i + 1).padStart(2, '0')}`
        return { id, label: MONATE_SHORT[i], period: periods.find(p => p.id === id) }
      })
  const gridCols = mode === 'quartal' ? 4 : 6

  const badgeStyle = (final: boolean | undefined, available: boolean | undefined) => {
    if (!available) return { bg: 'var(--color-border)', fg: 'var(--color-text-placeholder)', label: 'Offen' }
    if (final) return { bg: 'var(--status-active-bg)', fg: 'var(--status-active-fg)', label: 'Eingereicht' }
    return { bg: 'var(--status-linked-bg)', fg: 'var(--status-linked-fg)', label: 'Vorläufig' }
  }

  return (
    <div style={{
      background: 'var(--color-surface)', border: '1px solid var(--color-border)',
      marginTop: 18, borderRadius: 8,
    }}>
      <div style={{ padding: '15px 18px', borderBottom: '1px solid var(--color-border)' }}>
        <div style={{ fontWeight: 600, fontSize: 15, color: 'var(--color-text-primary)' }}>
          Voranmeldung selbst einreichen
        </div>
        <div style={{ color: 'var(--color-text-muted)', fontSize: 12.5, marginTop: 2 }}>
          Zeitraum wählen, Werte prüfen, ELSTER-XML laden oder kopieren - ohne auf die Steuerberatung zu warten.
        </div>
      </div>

      <div style={{ padding: 18 }}>
        {/* Granularitaets-Umschalter (Quartalszahler-Default: Quartale) */}
        <div style={{
          display: 'inline-flex', border: '1px solid var(--color-border)',
          marginBottom: 16, borderRadius: 8, overflow: 'hidden',
        }}>
          {(['quartal', 'monat'] as const).map(m => (
            <button
              key={m}
              onClick={() => onModeChange(m)}
              style={{
                background: mode === m ? 'var(--color-primary-50)' : 'var(--color-surface)',
                border: 'none', borderRight: '1px solid var(--color-border)',
                padding: '7px 14px', fontSize: 13, cursor: 'pointer',
                color: mode === m ? 'var(--color-text-primary)' : 'var(--color-text-muted)',
                fontWeight: mode === m ? 600 : 400,
                boxShadow: mode === m ? 'inset 0 -2px 0 var(--color-primary-500)' : 'none',
                fontFamily: 'inherit',
              }}
            >
              {m === 'quartal' ? 'Quartale' : 'Einzelmonate'}
            </button>
          ))}
        </div>

        {/* Perioden-Grid */}
        <div style={{ display: 'grid', gridTemplateColumns: `repeat(${gridCols},1fr)`, gap: 8 }}>
          {cells.map(({ id, label, period }) => {
            const badge = badgeStyle(period?.authority_final, period?.available)
            const isSelected = id === selectedZeitraum
            return (
              <button
                key={id}
                onClick={() => period?.available && onSelectZeitraum(id)}
                disabled={!period?.available}
                style={{
                  border: `1px solid ${isSelected ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
                  boxShadow: isSelected ? 'inset 0 0 0 1px var(--color-primary-500)' : 'none',
                  padding: 10, cursor: period?.available ? 'pointer' : 'default',
                  background: 'var(--color-surface)', borderRadius: 6,
                  textAlign: 'left', fontFamily: 'inherit',
                  opacity: period?.available ? 1 : 0.5,
                }}
              >
                <div style={{ fontWeight: 600, fontSize: 13, color: 'var(--color-text-primary)' }}>{label}</div>
                <div style={{ fontVariantNumeric: 'tabular-nums', fontSize: 12, color: 'var(--color-text-muted)', marginTop: 5 }}>
                  {period?.record_count != null ? `${period.record_count} Belege` : '-'}
                </div>
                {/* Zahllast KZ 83 - nur fuer finale Perioden (echter Wert aus ustva_authority).
                    Vorlaeufige Perioden zeigen bewusst keine Zahllast (kein geschaetzter Wert). */}
                {period?.zahllast_final && period?.zahllast != null && (
                  <div
                    style={{ fontVariantNumeric: 'tabular-nums', fontSize: 12.5, fontWeight: 600, color: 'var(--color-text-primary)', marginTop: 4 }}
                    title="An das Finanzamt zu zahlen (KZ 83) - aus der eingereichten Meldung."
                  >
                    {eur(period.zahllast)}{' '}
                    <span style={{ fontWeight: 400, fontSize: 10, color: 'var(--color-text-placeholder)', fontFamily: 'monospace' }}>KZ 83</span>
                  </div>
                )}
                <div style={{
                  display: 'inline-block', fontSize: 10.5, fontWeight: 600,
                  padding: '2px 7px', borderRadius: 5, marginTop: 8,
                  background: badge.bg, color: badge.fg,
                }}>
                  {badge.label}
                </div>
              </button>
            )
          })}
        </div>

        {/* Detail */}
        {loading && (
          <div style={{ padding: '24px 0', color: 'var(--color-text-muted)', fontSize: 13 }}>
            Wird geladen...
          </div>
        )}
        {error && (
          <div style={{ padding: '24px 0', color: 'var(--color-danger)', fontSize: 13 }}>
            Daten konnten nicht geladen werden.
          </div>
        )}
        {!loading && !error && preview && (
          <div style={{
            display: 'grid', gridTemplateColumns: '1.1fr 1fr', gap: 24,
            marginTop: 18, paddingTop: 18, borderTop: '1px solid var(--color-border)',
          }}>
            {/* KZ-Werte */}
            <div>
              <div style={{
                fontSize: 11, textTransform: 'uppercase', letterSpacing: '.08em',
                color: 'var(--color-text-placeholder)', fontWeight: 600, marginBottom: 12,
              }}>
                {selectedPeriod
                  ? (selectedPeriod.kind === 'quarter'
                      ? quarterLabel(selectedPeriod.quarter!, selectedPeriod.year)
                      : periodMonthLabel(selectedPeriod.month!, selectedPeriod.year))
                  : selectedZeitraum}
                {' - '}
                {isFinal ? 'eingereichte Werte' : 'vorläufige Werte'}
              </div>

              {/* Faktentreue-Hinweis */}
              {!isFinal && (
                <div style={{
                  background: 'var(--status-linked-bg)', color: 'var(--status-linked-fg)',
                  fontSize: 12, padding: '7px 11px', borderRadius: 6, marginBottom: 12,
                }}>
                  Vorläufig - Live-Aggregat über alle steuerpflichtigen Bemessungen (inkl. §13b und i.g.-Erwerb), nicht satzgenau nach Kennzahl aufgeschlüsselt. Noch nicht gegen die eingereichte Meldung abgestimmt; erst nach vollständiger Belegklärung einreichen.
                </div>
              )}
              {isFinal && (
                <div style={{
                  background: 'var(--status-active-bg)', color: 'var(--status-active-fg)',
                  fontSize: 12, padding: '7px 11px', borderRadius: 6, marginBottom: 12,
                }}>
                  Eingereicht{auth?.filed_at ? ` am ${auth.filed_at.split('-').reverse().join('.')}` : ''} und final. Quelle: ustva_authority.
                </div>
              )}

              {/* KZ-Tabelle */}
              <dl style={{
                display: 'grid', gridTemplateColumns: '1fr auto',
                rowGap: 10, columnGap: 16, alignItems: 'baseline',
              }}>
                <dt
                  style={{ color: 'var(--color-text-muted)', fontSize: 13.5 }}
                  title={isFinal
                    ? 'Bemessungsgrundlage der mit 19 % steuerpflichtigen Umsaetze - ELSTER-Kennzahl 81 aus der eingereichten Meldung.'
                    : 'Vorlaeufiges Live-Aggregat ueber alle steuerpflichtigen Bemessungen (inkl. §13b und i.g.-Erwerb). Noch nicht satzgenau auf KZ 81 aufgeschluesselt.'}
                >
                  Steuerpflichtige Bemessung{' '}
                  <span style={{ color: 'var(--color-text-placeholder)', fontSize: 11, fontFamily: 'monospace' }}>
                    {isFinal ? 'KZ 81' : 'vorläufig'}
                  </span>
                </dt>
                <dd style={{ fontVariantNumeric: 'tabular-nums', textAlign: 'right', fontWeight: 600, fontFamily: 'monospace', color: 'var(--color-text-primary)', fontSize: 13.5 }}>
                  {eur(kz81)}
                </dd>

                <dt
                  style={{ color: 'var(--color-text-muted)', fontSize: 13.5 }}
                  title={isFinal
                    ? 'Umsatzsteuer aus den mit 19 % steuerpflichtigen Umsaetzen (zu KZ 81).'
                    : 'Vorlaeufige Umsatzsteuer ueber alle steuerpflichtigen Bemessungen.'}
                >
                  Umsatzsteuer
                </dt>
                <dd style={{ fontVariantNumeric: 'tabular-nums', textAlign: 'right', fontWeight: 600, fontFamily: 'monospace', color: 'var(--color-text-primary)', fontSize: 13.5 }}>
                  {eur(kzUst)}
                </dd>

                <dt style={{ color: 'var(--color-text-muted)', fontSize: 13.5 }}>
                  Abziehbare Vorsteuer{' '}
                  <span style={{ color: 'var(--color-text-placeholder)', fontSize: 11, fontFamily: 'monospace' }}>KZ 66</span>
                </dt>
                <dd style={{ fontVariantNumeric: 'tabular-nums', textAlign: 'right', fontWeight: 600, fontFamily: 'monospace', color: 'var(--color-text-primary)', fontSize: 13.5 }}>
                  {eur(kz66)}
                </dd>

                {/* Zahllast-Zeile hervorgehoben */}
                <div style={{ gridColumn: '1 / 3', borderTop: '1px solid var(--color-border)', marginTop: 3, paddingTop: 10, display: 'grid', gridTemplateColumns: '1fr auto' }}>
                  <dt style={{ fontWeight: 600, color: 'var(--color-text-primary)', fontSize: 15 }}>
                    An das Finanzamt zu zahlen{' '}
                    <span style={{ color: 'var(--color-text-placeholder)', fontSize: 11, fontFamily: 'monospace', fontWeight: 400 }}>KZ 83</span>
                  </dt>
                  <dd style={{
                    fontVariantNumeric: 'tabular-nums', textAlign: 'right', fontWeight: 700,
                    fontFamily: 'monospace', color: 'var(--color-primary-500)', fontSize: 15,
                  }}>
                    {eur(kz83)}
                  </dd>
                </div>
              </dl>

              {/* Quellen-Hinweis */}
              <div style={{
                fontSize: 11.5, color: 'var(--color-text-muted)',
                marginTop: 14, paddingTop: 12, borderTop: '1px solid var(--color-border)',
              }}>
                Datenquelle: <strong style={{ color: 'var(--color-text-primary)' }}>
                  {preview.truth_label}
                </strong>
              </div>
            </div>

            {/* Aktionen */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8, alignSelf: 'start' }}>
              {/* Der ELSTER-XML-Export existiert und funktioniert - er liegt im UVA-Modul,
                  das die Auswahl des Voranmeldezeitraums führt. Hier stand vorher "folgt",
                  obwohl der Weg da war. Der hier gewählte Zeitraum wird mitgegeben. */}
              <Link
                to={uvaSeiteLink(selectedZeitraum)}
                style={{
                  border: '1px solid var(--color-border)', background: 'var(--color-surface)',
                  padding: '9px 13px', borderRadius: 7, fontSize: 13, fontWeight: 550,
                  textAlign: 'left', color: 'var(--color-text-primary)', textDecoration: 'none',
                  display: 'block',
                }}
              >
                ELSTER-XML herunterladen
                <span style={{ display: 'block', fontSize: 11.5, fontWeight: 400, color: 'var(--color-text-muted)', marginTop: 1 }}>
                  im Modul USt-Voranmeldung - Upload auf mein.elster.de
                </span>
              </Link>

              {rechnerGesperrt && (
                <p role="note" style={{ margin: 0, fontSize: 12, color: 'var(--color-danger)' }}>
                  {GENERATOR_SPERRE} Kopieren und Drucken sind gesperrt.
                </p>
              )}

              {/* Werte kopieren */}
              {kz81 != null && !rechnerGesperrt && (
                <button
                  onClick={() => {
                    const text = isFinal
                      ? `KZ 81: ${eur(kz81)}\nKZ 66: ${eur(kz66)}\nKZ 83: ${eur(kz83)}`
                      : `Vorläufig - nicht final, nicht zur ELSTER-Abgabe\nSteuerpflichtige Bemessung gesamt: ${eur(kz81)}\nVorsteuer (KZ 66): ${eur(kz66)}\nZahllast (KZ 83): ${eur(kz83)}`
                    navigator.clipboard.writeText(text).catch(() => {})
                  }}
                  style={{
                    border: '1px solid var(--color-border)', background: 'var(--color-surface)',
                    padding: '9px 13px', borderRadius: 7, fontSize: 13, fontWeight: 550,
                    cursor: 'pointer', textAlign: 'left', color: 'var(--color-text-primary)',
                    fontFamily: 'inherit',
                  }}
                >
                  Werte kopieren
                  <span style={{ display: 'block', fontSize: 11.5, fontWeight: 400, color: 'var(--color-text-muted)', marginTop: 1 }}>
                    {isFinal ? 'KZ 81 / 66 / 83 in Zwischenablage' : 'Vorläufige Werte in Zwischenablage'}
                  </span>
                </button>
              )}

              {/* Vorschau / Drucken / Drive */}
              <div style={{ display: 'flex', gap: 8 }}>
                {['Vorschau', 'Drucken'].map(label => (
                  <button
                    key={label}
                    disabled={rechnerGesperrt}
                    title={rechnerGesperrt ? GENERATOR_SPERRE : undefined}
                    onClick={() => !rechnerGesperrt && label === 'Drucken' && window.print()}
                    style={{
                      flex: 1, border: '1px solid var(--color-border)', background: 'var(--color-surface)',
                      padding: '7px 11px', borderRadius: 7, fontSize: 12.5, fontWeight: 550,
                      cursor: 'pointer', fontFamily: 'inherit', color: 'var(--color-text-primary)',
                    }}
                  >
                    {label}
                  </button>
                ))}
                <button
                  style={{
                    flex: 1, border: '1px solid var(--color-border)', background: 'var(--color-surface)',
                    padding: '7px 11px', borderRadius: 7, fontSize: 12.5, fontWeight: 550,
                    cursor: 'not-allowed', fontFamily: 'inherit', color: 'var(--color-text-muted)',
                    opacity: 0.7,
                  }}
                  title="Drive-Integration folgt"
                >
                  Drive
                </button>
              </div>

              {/* Einreich-Status der Self-UVA via PUT /tax-package-runs (de_ustva) */}
              {!isFinal && !uvstaRun && parsedPeriod && (
                <div style={{ marginTop: 6, display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                  <input
                    type="date"
                    value={einreichDatum}
                    max={today}
                    onChange={e => setEinreichDatum(e.target.value)}
                    style={{
                      fontSize: 12, padding: '5px 8px', borderRadius: 5,
                      border: '1px solid var(--color-border)', background: 'var(--color-surface)',
                      color: 'var(--color-text-primary)', fontFamily: 'inherit',
                    }}
                  />
                  <button
                    disabled={upsertLoading || !einreichDatum}
                    onClick={() => {
                      if (!einreichDatum || !parsedPeriod) return
                      onUpsert({
                        package_type: 'de_ustva',
                        period_year: parsedPeriod.year,
                        period_kind: parsedPeriod.kind,
                        period_index: parsedPeriod.index,
                        status: 'submitted',
                        submitted_at_override: einreichDatum,
                        note: `Eingereicht am ${einreichDatum}`,
                      })
                    }}
                    style={{
                      fontSize: 12, padding: '5px 10px', borderRadius: 5,
                      border: '1px solid var(--color-border)', background: 'var(--color-surface)',
                      cursor: upsertLoading ? 'default' : 'pointer', fontFamily: 'inherit',
                      color: 'var(--color-text-primary)', opacity: upsertLoading ? 0.6 : 1,
                      fontWeight: 550,
                    }}
                  >
                    Als eingereicht markieren
                  </button>
                </div>
              )}
              {!isFinal && uvstaRun?.status === 'submitted' && (
                <div style={{ marginTop: 6, fontSize: 11.5, color: 'var(--status-active-fg)' }}>
                  ✓ Eingereicht {uvstaRun.submitted_at
                    ? `am ${new Date(uvstaRun.submitted_at).toLocaleDateString('de-DE')}`
                    : ''}
                </div>
              )}
              <div style={{ marginTop: 10 }}>
                <ProtokollUpload periode={parsedPeriod} />
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// DE Panel (Steuerpaket an die deutsche Steuerberatung)
// ---------------------------------------------------------------------------
function DePanel({
  year,
  runs,
  loading,
  mode,
  onModeChange,
  initialKlärungMonat,
  onUpsert,
  onDelete,
  upsertLoading,
  deleteLoading,
}: {
  initialKlärungMonat: number | null
  year: number
  runs: TaxPackageRun[]
  loading: boolean
  mode: DeMode
  onModeChange: (m: DeMode) => void
  onUpsert: ReturnType<typeof useUpsertTaxPackageRun>['mutate']
  onDelete: ReturnType<typeof useDeleteTaxPackageRun>['mutate']
  upsertLoading: boolean
  deleteLoading: boolean
}) {
  const quarters = [1, 2, 3, 4]
  // Monat, dessen Klärungsbedarf unter dem Raster aufgeklappt ist (null = keiner).
  const [klärungMonat, setKlärungMonat] = useState<number | null>(initialKlärungMonat)

  const getQuarterRun = (q: number) =>
    runs.find(r =>
      r.package_type === 'de_paket' &&
      r.period_year === year &&
      r.period_kind === 'quartal' &&
      r.period_index === q,
    )

  const getMonthRun = (m: number) =>
    runs.find(r =>
      r.package_type === 'de_paket' &&
      r.period_year === year &&
      r.period_kind === 'monat' &&
      r.period_index === m,
    )

  const stepsDone = (run: TaxPackageRun | undefined) => {
    if (!run) return 0
    if (run.status === 'paid') return 4
    if (run.status === 'submitted') return 3
    if (run.status === 'prepared') return 1
    return 0
  }

  const statusLabel = (run: TaxPackageRun | undefined) => {
    if (!run) return 'Ausstehend'
    if (run.status === 'paid') return 'Bezahlt'
    if (run.status === 'submitted') return `Eingereicht am ${run.submitted_at ? new Date(run.submitted_at).toLocaleDateString('de-DE') : '-'}`
    return 'Erstellt'
  }

  return (
    <div style={{
      background: 'var(--color-surface)', border: '1px solid var(--color-border)',
      marginTop: 18, borderRadius: 8,
    }}>
      <div style={{ padding: '15px 18px', borderBottom: '1px solid var(--color-border)' }}>
        <div style={{ fontWeight: 600, fontSize: 15, color: 'var(--color-text-primary)' }}>
          Steuerpaket an die Steuerberatung
        </div>
        <div style={{ color: 'var(--color-text-muted)', fontSize: 12.5, marginTop: 2 }}>
          Volles Paket mit Belegen + 3 Excel an die deutsche Steuerberatung. Zeitraum frei wählbar.
        </div>
      </div>

      <div style={{ padding: 18 }}>
        {/* Modus-Segmented */}
        <div style={{
          display: 'inline-flex', border: '1px solid var(--color-border)',
          marginBottom: 16, borderRadius: 8, overflow: 'hidden',
        }}>
          {(['quartal', 'monat'] as const).map(m => (
            <button
              key={m}
              onClick={() => onModeChange(m)}
              style={{
                background: mode === m ? 'var(--color-primary-50)' : 'var(--color-surface)',
                border: 'none', borderRight: '1px solid var(--color-border)',
                padding: '7px 14px', fontSize: 13, cursor: 'pointer',
                color: mode === m ? 'var(--color-text-primary)' : 'var(--color-text-muted)',
                fontWeight: mode === m ? 600 : 400,
                boxShadow: mode === m ? 'inset 0 -2px 0 var(--color-primary-500)' : 'none',
                fontFamily: 'inherit',
              }}
            >
              {m === 'quartal' ? 'Quartale' : 'Einzelmonate'}
            </button>
          ))}
        </div>

        {loading && (
          <div style={{ color: 'var(--color-text-muted)', fontSize: 13 }}>Wird geladen...</div>
        )}

        {mode === 'quartal' && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4,1fr)', gap: 12 }}>
            {quarters.map(q => {
              const run = getQuarterRun(q)
              const done = stepsDone(run)
              return (
                <DeCard
                  key={q}
                  title={quarterLabel(q, year)}
                  subtitle={quarterDueDates(q, year)}
                  stepsDone={done}
                  meta={statusLabel(run)}
                  run={run}
                  onMarkSubmitted={date => onUpsert({
                    package_type: 'de_paket',
                    period_year: year,
                    period_kind: 'quartal',
                    period_index: q,
                    status: 'submitted',
                    package_ref: run?.package_ref ?? null,
                    submitted_at_override: date,
                    note: `Eingereicht am ${date}`,
                  })}
                  onUnmark={() => onDelete({
                    package_type: 'de_paket',
                    period_year: year,
                    period_kind: 'quartal',
                    period_index: q,
                  })}
                  upsertLoading={upsertLoading}
                  deleteLoading={deleteLoading}
                  periodYear={year}
                  periodKind="quartal"
                  periodIndex={q}
                />
              )
            })}
          </div>
        )}

        {mode === 'monat' && (
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4,1fr)', gap: 12 }}>
            {Array.from({ length: 12 }, (_, i) => {
              const m = i + 1
              const run = getMonthRun(m)
              const done = stepsDone(run)
              const MONATE_SHORT = ['Jan','Feb','Mrz','Apr','Mai','Jun','Jul','Aug','Sep','Okt','Nov','Dez']
              return (
                <DeCard
                  key={m}
                  title={`${MONATE_SHORT[i]} ${year}`}
                  subtitle={monthDueDates(m, year)}
                  stepsDone={done}
                  meta={statusLabel(run)}
                  run={run}
                  onMarkSubmitted={date => onUpsert({
                    package_type: 'de_paket',
                    period_year: year,
                    period_kind: 'monat',
                    period_index: m,
                    status: 'submitted',
                    submitted_at_override: date,
                    note: `Eingereicht am ${date}`,
                  })}
                  onUnmark={() => onDelete({
                    package_type: 'de_paket',
                    period_year: year,
                    period_kind: 'monat',
                    period_index: m,
                  })}
                  upsertLoading={upsertLoading}
                  deleteLoading={deleteLoading}
                  periodYear={year}
                  periodKind="monat"
                  periodIndex={m}
                >
                  <KlärungKurzinfo year={year} month={m} aktiv={klärungMonat === m}
                    onUmschalten={() => setKlärungMonat(klärungMonat === m ? null : m)} />
                </DeCard>
              )
            })}
          </div>
        )}
        {mode === 'monat' && klärungMonat !== null && (
          <KlärungMaske year={year} month={klärungMonat} onSchließen={() => setKlärungMonat(null)} />
        )}
      </div>
    </div>
  )
}

function GeneratorAktionen({ periodKind, periodYear, periodIndex }: {
  periodKind: TaxPackagePeriodKind; periodYear: number; periodIndex: number
}) {
  const status = useSteuerpaketGeneratorStatus()
  const lauf = useSteuerpaketGeneratorLauf()
  const läuft = useIsMutating({ mutationKey: ['steuerpaket-generator-lauf'] }) > 0
    || Boolean(status.data?.echtlauf_aktiv)
  const startsperre = useRef(false)
  const zeitraum = generatorZeitraum(periodKind, periodYear, periodIndex)
  const [bestätigungszeitraum, setBestätigungszeitraum] = useState<string | null>(null)
  const [eingabe, setEingabe] = useState('')
  useEffect(() => { setBestätigungszeitraum(null); setEingabe('') }, [zeitraum])
  const grund = status.isError ? 'Generatorstatus konnte nicht geladen werden.'
    : !status.data ? 'Generatorstatus wird geladen…'
    : !status.data.generator_eingerichtet ? 'Steuerpaket-Generator nicht eingerichtet.'
    : !zeitraum ? 'Generator unterstützt nur Monate und Quartale.'
    : status.data.grund
  const probeGesperrt = läuft || status.isError || !status.data?.generator_eingerichtet || !zeitraum
  const echtGesperrt = probeGesperrt || !status.data?.echtlauf_moeglich
  const bestätigt = bestätigungszeitraum === zeitraum && bestätigungPasst(zeitraum, eingabe)
  const antwort = lauf.data?.zeitraum === zeitraum ? lauf.data : undefined
  const fehler = lauf.variables?.zeitraum === zeitraum ? lauf.error : null

  function starten(art: 'probelauf' | 'echtlauf') {
    if (startsperre.current || probeGesperrt || !zeitraum || (art === 'echtlauf' && (echtGesperrt || !bestätigt))) return
    startsperre.current = true
    setBestätigungszeitraum(null)
    lauf.mutate({ zeitraum, art, bestaetigung: eingabe }, {
      onSettled: () => { startsperre.current = false; void status.refetch() },
    })
    setEingabe('')
  }

  return (
    <div style={{ flexBasis: '100%', minWidth: 0, fontSize: 12, overflowWrap: 'anywhere' }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 7 }}>
        <button disabled={probeGesperrt} onClick={() => starten('probelauf')}
          style={cardBtnStyle({ disabled: probeGesperrt, busy: läuft })}>Probelauf</button>
        <button disabled={echtGesperrt} onClick={() => { setBestätigungszeitraum(zeitraum); setEingabe('') }}
          style={cardBtnStyle({ variant: 'primary', disabled: echtGesperrt, busy: läuft })}>Steuerpaket erstellen</button>
      </div>
      {grund && <p style={{ color: 'var(--color-text-muted)' }}>{grund}</p>}
      {läuft && <p role="status">Generator läuft, dauert einige Minuten.</p>}
      {bestätigungszeitraum !== null && bestätigungszeitraum === zeitraum && (
        <div style={{ marginTop: 8 }}>
          <p>Erstellt das Steuerpaket {zeitraum} mit dem Generator und legt es in Google Drive ab. Kein Versand, keine ELSTER-Abgabe.</p>
          <label style={{ display: 'block' }}>
            Zum Bestätigen {zeitraum} eintippen
            <input value={eingabe} onChange={event => setEingabe(event.target.value)} disabled={läuft}
              style={{ display: 'block', width: '100%', boxSizing: 'border-box', margin: '6px 0', padding: 6,
                border: '1px solid var(--color-border)', borderRadius: 6,
                background: 'var(--color-surface)', color: 'var(--color-text-primary)' }} />
          </label>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 7 }}>
            <button disabled={echtGesperrt || !bestätigt} onClick={() => starten('echtlauf')}
              style={cardBtnStyle({ variant: 'primary', disabled: echtGesperrt || !bestätigt })}>Jetzt erstellen</button>
            <button onClick={() => { setBestätigungszeitraum(null); setEingabe('') }}
              style={cardBtnStyle()}>Abbrechen</button>
          </div>
        </div>
      )}
      {fehler && <p role="alert" style={{ color: 'var(--color-danger)' }}>{fehler.message}</p>}
      {antwort && !lauf.isPending && (
        <div style={{ marginTop: 8 }} aria-live="polite">
          <span style={{ display: 'inline-block', padding: '2px 6px', borderRadius: 5,
            border: '1px solid var(--color-border)', color: generatorStatusfarbe[antwort.ergebnis] }}>
            {generatorErgebnistext(antwort)}
          </span>
          {antwort.kennzahlen && <dl>
            {Object.entries(antwort.kennzahlen).sort(([a], [b]) => Number(a) - Number(b)).map(([kz, wert]) => (
              <div key={kz} style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                <dt>Kz {kz}</dt><dd style={{ margin: 0 }}>{wert === null ? 'fehlt' : kennzahlAnzeige(wert)}</dd>
              </div>
            ))}
          </dl>}
          <details style={{ marginTop: 6 }}>
            <summary>Ausgabe (Exit {antwort.exit_code})</summary>
            <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', maxHeight: 280, overflow: 'auto' }}>{antwort.ausgabe.join('\n')}</pre>
          </details>
        </div>
      )}
    </div>
  )
}

function DeCard({
  title,
  subtitle,
  stepsDone,
  meta,
  run,
  onMarkSubmitted,
  onUnmark,
  upsertLoading,
  deleteLoading,
  periodYear,
  periodKind,
  periodIndex,
  packageType = 'de_paket',
  allowUnmarkFromPaid = false,
  children,
}: {
  title: string
  subtitle: string
  stepsDone: number
  meta: string
  run: TaxPackageRun | undefined
  onMarkSubmitted: (date: string) => void
  onUnmark: () => void
  upsertLoading: boolean
  deleteLoading: boolean
  periodYear: number
  periodKind: TaxPackagePeriodKind
  periodIndex: number
  packageType?: TaxPackageType
  // Zurücknehmen ('zurücknehmen'-Link) war bisher nur für status='submitted' verfügbar - bei
  // 'paid' verschwand der Button ersatzlos (DE-Bestandsverhalten, hier bewusst NICHT verändert).
  // AT braucht das auch für 'paid' (Codex-Review P2-6); per Prop statt generisch, damit DE keine
  // neue, ungeprüfte Fähigkeit unterschiebt bekommt.
  allowUnmarkFromPaid?: boolean
  children?: ReactNode
}) {
  const today = new Date().toISOString().slice(0, 10)
  const qc = useQueryClient()
  const [bundleLoading, setBundleLoading] = useState(false)
  const [bundleError, setBundleError] = useState<string | null>(null)
  const [driveLoading, setDriveLoading] = useState(false)
  const [driveResult, setDriveResult] = useState<{
    folderUrl: string
    fileName: string
    receiptCoverageStatus: string
    missingReceiptCount: number
    coverageManifestPath: string | null
  } | null>(null)
  const [driveError, setDriveError] = useState<string | null>(null)
  const [showDateInput, setShowDateInput] = useState(false)
  const [showNote, setShowNote] = useState(false)
  const [einreichDatum, setEinreichDatum] = useState(today)
  const notiz = run?.note?.trim() ?? ''
  const notizId = `notiz-${packageType}-${periodYear}-${periodKind}-${periodIndex}`
  // Beim Jahreswechsel wird dieselbe Karte wiederverwendet (key = Monat/Quartal ohne Jahr).
  // Ohne Reset stuende die Notiz einer fremden Periode aufgeklappt da (Codex-P2).
  useEffect(() => { setShowNote(false) }, [packageType, periodYear, periodKind, periodIndex])

  async function handleDownload() {
    setBundleLoading(true)
    setBundleError(null)
    try {
      const result = await downloadTaxPackageBundle({
        package_type: packageType,
        period_year: periodYear,
        period_kind: periodKind,
        period_index: periodIndex,
        confirmed: true,
      })
      const url = URL.createObjectURL(result.blob)
      const a = document.createElement('a')
      a.href = url
      a.download = result.filename
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
    } catch (e) {
      setBundleError(e instanceof Error ? e.message : 'Fehler beim Erstellen des Pakets')
    } finally {
      setBundleLoading(false)
    }
  }

  async function handleDriveUpload() {
    setDriveLoading(true)
    setDriveError(null)
    setDriveResult(null)
    try {
      const result = await exportTaxPackageBundleToDriveSync({
        package_type: packageType,
        period_year: periodYear,
        period_kind: periodKind,
        period_index: periodIndex,
        confirmed: true,
        drive_upload_confirmed: true,
        persist_package_ref: true,
      })
      // Monats-Split gibt es nur beim DE-Quartalspaket (3 Monatsordner); andere Pakete
      // (z.B. AT-Quartal) sind ein einzelner Ordner - dort den echten Ordnernamen zeigen.
      const fileName = packageType === 'de_paket' && periodKind === 'quartal'
        ? `${periodYear}-Q${periodIndex}: ${result.exportedFolders.length} Monatsordner erstellt`
        : result.folderName
      setDriveResult({
        folderUrl: result.folderUrl,
        fileName,
        receiptCoverageStatus: result.receiptCoverageStatus,
        missingReceiptCount: result.missingReceiptCount,
        coverageManifestPath: result.coverageManifestPath,
      })
      // Persistierter Lauf upserted -> Verlauf/Drive-Status nachladen (sonst stale bis Reload).
      qc.invalidateQueries({ queryKey: ['tax-package-runs'] })
    } catch (e) {
      setDriveError(e instanceof Error ? e.message : 'Fehler beim Drive-Export')
    } finally {
      setDriveLoading(false)
    }
  }

  const isSubmitted = run?.status === 'submitted' || run?.status === 'paid'
  const canUnmark = run?.status === 'submitted' || (allowUnmarkFromPaid && run?.status === 'paid')
  // Drive-Ordner: aus dem aktuellen Upload (Session) oder dem persistierten package_ref
  // (folder_url) nach Reload. Null = Paket noch nicht in Drive erstellt.
  const driveFolderUrl = driveResult?.folderUrl ?? run?.package_ref ?? null

  return (
    <div style={{
      border: '1px solid var(--color-border)',
      background: isSubmitted
        ? 'color-mix(in srgb, var(--color-success) 7%, var(--color-surface))'
        : 'var(--color-surface)',
      padding: 13, borderRadius: 8,
    }}>
      <div style={{ fontWeight: 600, fontSize: 13.5, color: 'var(--color-text-primary)', display: 'flex', alignItems: 'center', gap: 5 }}>
        {isSubmitted && <span style={{ color: 'var(--color-success)', fontSize: 12 }}>✓</span>}
        {title}
      </div>
      <div style={{ color: 'var(--color-text-muted)', fontSize: 11.5, marginTop: 1 }}>{subtitle}</div>

      {/* Schritt-Fortschritt */}
      <div style={{ display: 'flex', gap: 4, margin: '11px 0 4px' }}>
        {[0, 1, 2, 3].map(i => (
          <div
            key={i}
            style={{
              flex: 1, height: 3,
              background: i < stepsDone
                ? 'var(--color-success)'
                : i === stepsDone && stepsDone > 0
                  ? 'var(--color-warning)'
                  : 'var(--color-border)',
            }}
          />
        ))}
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '.04em', marginBottom: 8 }}>
        <span>Erstellt</span><span>Senden</span>
      </div>

      <div style={{ fontSize: 11.5, color: 'var(--color-text-muted)' }}>{meta}</div>
      {children}

      {/* Perioden-Notiz aus tax_package_run.note - bisher nur im Verlauf sichtbar. Zugeklappt,
          damit die Karte kompakt bleibt; ohne Notiz erscheint der Auslöser gar nicht. */}
      {notiz && (
        <div style={{ marginTop: 7 }}>
          <button
            onClick={() => setShowNote(v => !v)}
            aria-expanded={showNote}
            aria-controls={notizId}
            title={showNote ? 'Notiz einklappen' : 'Notiz zu dieser Periode anzeigen'}
            style={{
              background: 'none', border: 'none', padding: 0, cursor: 'pointer', fontFamily: 'inherit',
              fontSize: 11, color: 'var(--color-text-muted)',
              display: 'inline-flex', alignItems: 'center', gap: 4,
            }}
          >
            <ChevronRight
              size={12}
              style={{ transition: 'transform .18s', transform: showNote ? 'rotate(90deg)' : 'rotate(0deg)' }}
            />
            Notiz
          </button>
          {showNote && (
            <div
              id={notizId}
              style={{
                marginTop: 5, fontSize: 11.5, lineHeight: 1.45, whiteSpace: 'pre-wrap',
                overflowWrap: 'anywhere', color: 'var(--color-text-muted)',
              }}
            >
              {notiz}
            </div>
          )}
        </div>
      )}

      <div style={{ marginTop: 8 }}>
        <DriveStatusBadge folderUrl={driveFolderUrl} />
      </div>

      {/* Karten-Aktionen als echte Buttons. Workflow wie im Monolith: 'Paket erstellen'
          erzeugt den entpackten Ordner im Drive-Sync-Mount, 'Drive oeffnen' oeffnet diesen Ordner. */}
      <div style={{ display: 'flex', gap: 7, marginTop: 10, flexWrap: 'wrap' }}>
        {packageType === 'de_paket' ? (
          <GeneratorAktionen periodKind={periodKind} periodYear={periodYear} periodIndex={periodIndex} />
        ) : (
        <button
          disabled={driveLoading}
          onClick={handleDriveUpload}
          title="Paket mit Belegen + Excel in Google Drive erstellen"
          style={cardBtnStyle({ variant: 'primary', busy: driveLoading })}
        >
          <FolderPlus size={13} />{driveLoading ? 'Erstellt…' : 'Erstellen'}
        </button>
        )}
        <button
          disabled={!driveFolderUrl}
          onClick={() => driveFolderUrl && window.open(driveFolderUrl, '_blank', 'noopener,noreferrer')}
          title={driveFolderUrl ? 'Drive-Ordner oeffnen' : 'Erst Paket erstellen'}
          style={cardBtnStyle({ disabled: !driveFolderUrl })}
        >
          <FolderOpen size={13} />Drive
        </button>
        {/* Das DE-Paket baut nur noch der Generator; das ZIP käme aus dem eigenen Rechner. */}
        {packageType !== 'de_paket' && (
        <button
          disabled={bundleLoading}
          onClick={handleDownload}
          title="Paket stattdessen als ZIP herunterladen"
          style={cardBtnStyle({ busy: bundleLoading })}
        >
          <Download size={13} />{bundleLoading ? 'ZIP…' : 'ZIP'}
        </button>
        )}
        {(!run || run.status === 'prepared') && (
          <button
            disabled={upsertLoading}
            onClick={() => setShowDateInput(v => !v)}
            style={cardBtnStyle({ busy: upsertLoading })}
          >
            <Check size={13} />Eingereicht
          </button>
        )}
      </div>

      {/* Einreich-Datum erfassen (an die Steuerberatung versendet am ___) - echter Wert,
          nicht automatisch heute. Persistiert via submitted_at_override. */}
      {showDateInput && (!run || run.status === 'prepared') && (
        <div style={{ marginTop: 7, display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
          <input
            type="date"
            value={einreichDatum}
            max={today}
            onChange={e => setEinreichDatum(e.target.value)}
            style={{
              fontSize: 11.5, padding: '4px 6px', borderRadius: 5,
              border: '1px solid var(--color-border)', background: 'var(--color-surface)',
              color: 'var(--color-text-primary)', fontFamily: 'inherit',
            }}
          />
          <button
            disabled={upsertLoading || !einreichDatum}
            onClick={() => { if (einreichDatum) { onMarkSubmitted(einreichDatum); setShowDateInput(false) } }}
            style={{
              fontSize: 11.5, padding: '4px 9px', borderRadius: 5,
              border: '1px solid var(--color-border)', background: 'var(--color-surface)',
              cursor: upsertLoading ? 'default' : 'pointer', fontFamily: 'inherit',
              color: 'var(--color-text-primary)', opacity: upsertLoading ? 0.6 : 1, fontWeight: 550,
            }}
          >
            Eingereicht
          </button>
        </div>
      )}
      {bundleError && (
        <div style={{ marginTop: 4, fontSize: 10.5, color: 'var(--color-error)' }}>{bundleError}</div>
      )}
      {driveError && <DriveConnectHint error={driveError} />}
      {driveResult && (
        <div style={{ marginTop: 4, fontSize: 10.5, color: receiptCoverageColor(driveResult.receiptCoverageStatus) }}>
          ✓ <a href={driveResult.folderUrl} target="_blank" rel="noopener noreferrer" style={{ color: 'inherit' }}>{driveResult.fileName}</a>
          {' · '}
          {receiptCoverageText(driveResult.receiptCoverageStatus, driveResult.missingReceiptCount)}
          {driveResult.coverageManifestPath ? ` · Manifest: ${driveResult.coverageManifestPath}` : ''}
        </div>
      )}
      {canUnmark && (
        <div style={{ marginTop: 6, fontSize: 11.5, color: 'var(--status-active-fg)', display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <span>✓ Eingereicht {run.submitted_at ? `am ${new Date(run.submitted_at).toLocaleDateString('de-DE')}` : ''}</span>
          <button
            disabled={deleteLoading}
            onClick={onUnmark}
            title="Einreich-Markierung zuruecknehmen (z.B. bei falschem Datum)"
            style={{
              background: 'none', border: 'none', padding: 0, cursor: deleteLoading ? 'default' : 'pointer',
              color: 'var(--color-text-muted)', fontFamily: 'inherit', fontSize: 11, textDecoration: 'underline',
              opacity: deleteLoading ? 0.6 : 1,
            }}
          >
            zurücknehmen
          </button>
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Drive-Fehler + Inline-Verbinden-Button. Statt nur den Fehlertext ("Schreibscope
// drive.file fehlt. Bitte Drive neu verbinden.") zu zeigen, kann der Nutzer direkt hier
// den OAuth-Consent oeffnen (Wiederverwendung des bestehenden Settings-Flows, return_to
// fuehrt nach dem Consent zurueck ins Cockpit).
// ---------------------------------------------------------------------------
function DriveConnectHint({ error }: { error: string }) {
  const [connecting, setConnecting] = useState(false)
  return (
    <div style={{ marginTop: 4, fontSize: 10.5, color: 'var(--color-error)' }}>
      {error}{' '}
      <button
        disabled={connecting}
        onClick={async () => {
          setConnecting(true)
          try { await startGoogleDriveOAuth('/steuerpaket') } catch { setConnecting(false) }
        }}
        style={{
          background: 'none', border: 'none', padding: 0, cursor: connecting ? 'default' : 'pointer',
          color: 'var(--color-accent)', fontWeight: 600, fontFamily: 'inherit', fontSize: 'inherit',
          textDecoration: 'underline', opacity: connecting ? 0.6 : 1,
        }}
      >
        {connecting ? 'Öffne Google…' : 'Drive verbinden'}
      </button>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Wiederverwendbare Bundle-Aktionen (ZIP + Drive) - für AT und OSS
// ---------------------------------------------------------------------------
function BundleActions({
  packageType,
  periodYear,
  periodKind,
  periodIndex,
  persistedFolderUrl,
}: {
  packageType: TaxPackageType
  periodYear: number
  periodKind: TaxPackagePeriodKind
  periodIndex: number
  // package_ref (folder_url) eines bereits erstellten Laufs - haelt "Drive oeffnen"
  // auch nach Reload aktiv, wenn driveResult (Session) weg ist.
  persistedFolderUrl?: string | null
}) {
  const qc = useQueryClient()
  const [bundleLoading, setBundleLoading] = useState(false)
  const [bundleError, setBundleError] = useState<string | null>(null)
  const [driveLoading, setDriveLoading] = useState(false)
  const [driveResult, setDriveResult] = useState<{ folderUrl: string; fileName: string } | null>(null)
  const [driveError, setDriveError] = useState<string | null>(null)

  async function handleDownload() {
    setBundleLoading(true)
    setBundleError(null)
    try {
      const result = await downloadTaxPackageBundle({
        package_type: packageType,
        period_year: periodYear,
        period_kind: periodKind,
        period_index: periodIndex,
        confirmed: true,
      })
      const url = URL.createObjectURL(result.blob)
      const a = document.createElement('a')
      a.href = url
      a.download = result.filename
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
    } catch (e) {
      setBundleError(e instanceof Error ? e.message : 'Fehler beim Erstellen')
    } finally {
      setBundleLoading(false)
    }
  }

  async function handleDriveUpload() {
    setDriveLoading(true)
    setDriveError(null)
    setDriveResult(null)
    try {
      const result = await uploadTaxPackageBundleToDrive({
        package_type: packageType,
        period_year: periodYear,
        period_kind: periodKind,
        period_index: periodIndex,
        confirmed: true,
        drive_upload_confirmed: true,
        persist_package_ref: true,
      })
      setDriveResult({ folderUrl: result.folderUrl, fileName: result.fileName })
      // Persistierter Lauf upserted -> Verlauf/Drive-Status nachladen (sonst stale bis Reload).
      qc.invalidateQueries({ queryKey: ['tax-package-runs'] })
    } catch (e) {
      setDriveError(e instanceof Error ? e.message : 'Fehler beim Drive-Upload')
    } finally {
      setDriveLoading(false)
    }
  }

  const driveFolderUrl = driveResult?.folderUrl ?? persistedFolderUrl ?? null

  return (
    <>
      <div style={{ marginTop: 8 }}>
        <DriveStatusBadge folderUrl={driveFolderUrl} />
      </div>
      <div style={{ display: 'flex', gap: 7, marginTop: 8, flexWrap: 'wrap' }}>
        <button
          disabled={driveLoading}
          onClick={handleDriveUpload}
          title="Paket in Google Drive erstellen"
          style={cardBtnStyle({ variant: 'primary', busy: driveLoading })}
        >
          <FolderPlus size={13} />{driveLoading ? 'Erstellt…' : 'Erstellen'}
        </button>
        <button
          disabled={!driveFolderUrl}
          onClick={() => driveFolderUrl && window.open(driveFolderUrl, '_blank', 'noopener,noreferrer')}
          title={driveFolderUrl ? 'Drive-Ordner oeffnen' : 'Erst Paket erstellen'}
          style={cardBtnStyle({ disabled: !driveFolderUrl })}
        >
          <FolderOpen size={13} />Drive
        </button>
        <button
          disabled={bundleLoading}
          onClick={handleDownload}
          title="Paket stattdessen als ZIP herunterladen"
          style={cardBtnStyle({ busy: bundleLoading })}
        >
          <Download size={13} />{bundleLoading ? 'ZIP…' : 'ZIP'}
        </button>
      </div>
      {bundleError && <div style={{ marginTop: 4, fontSize: 10.5, color: 'var(--color-error)' }}>{bundleError}</div>}
      {driveError && <DriveConnectHint error={driveError} />}
      {driveResult && (
        <div style={{ marginTop: 4, fontSize: 10.5, color: 'var(--status-active-fg)' }}>
          ✓ <a href={driveResult.folderUrl} target="_blank" rel="noopener noreferrer" style={{ color: 'inherit' }}>{driveResult.fileName}</a>
        </div>
      )}
    </>
  )
}

// ---------------------------------------------------------------------------
// AT Panel - Österreich Ausgangsseite aus vat_entry (KZ 022)
// ---------------------------------------------------------------------------
function AtPanel({
  year,
  runs,
  onUpsert,
  onDelete,
  upsertLoading,
  deleteLoading,
}: {
  year: number
  runs: TaxPackageRun[]
  onUpsert: ReturnType<typeof useUpsertTaxPackageRun>['mutate']
  onDelete: ReturnType<typeof useDeleteTaxPackageRun>['mutate']
  upsertLoading: boolean
  deleteLoading: boolean
}) {
  const q1 = useVatLedgerQuery({ year, quarter: 1 })
  const q2 = useVatLedgerQuery({ year, quarter: 2 })
  const q3 = useVatLedgerQuery({ year, quarter: 3 })
  const q4 = useVatLedgerQuery({ year, quarter: 4 })
  const getAtRun = (q: number) =>
    runs.find(r => r.package_type === 'at_uva' && r.period_year === year && r.period_kind === 'quartal' && r.period_index === q)

  const stepsDoneAt = (run: TaxPackageRun | undefined) => {
    if (!run) return 0
    if (run.status === 'paid') return 4
    if (run.status === 'submitted') return 3
    if (run.status === 'prepared') return 1
    return 0
  }

  const quarters = [
    { label: `Q1 ${year}`, q: q1 },
    { label: `Q2 ${year}`, q: q2 },
    { label: `Q3 ${year}`, q: q3 },
    { label: `Q4 ${year}`, q: q4 },
  ]
  const loading = q1.isLoading || q2.isLoading || q3.isLoading || q4.isLoading
  const hasError = q1.isError || q2.isError || q3.isError || q4.isError

  const atOf = (qr: typeof q1) =>
    qr.data?.jurisdictions.find(j => j.jurisdiction === 'AT') ?? null

  const jahresSumme = quarters.reduce(
    (acc, { q }) => {
      const at = atOf(q)
      return at
        ? { bemessung: acc.bemessung + at.bemessung, steuer: acc.steuer + at.steuer, count: acc.count + at.count }
        : acc
    },
    { bemessung: 0, steuer: 0, count: 0 },
  )
  const hatDaten = !loading && !hasError && jahresSumme.count > 0

  return (
    <div style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', marginTop: 18, borderRadius: 8 }}>
      {/* Header */}
      <div style={{ padding: '15px 18px', borderBottom: '1px solid var(--color-border)', display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
        <div>
          <div style={{ fontWeight: 600, fontSize: 15, color: 'var(--color-text-primary)' }}>Österreich - AT-UVA</div>
          <div style={{ color: 'var(--color-text-muted)', fontSize: 12.5, marginTop: 2 }}>Ausgangsseite KZ 022 - quartalsweise</div>
        </div>
        {hatDaten ? (
          <div style={{ textAlign: 'right' }}>
            <div style={{ fontSize: 11, textTransform: 'uppercase', letterSpacing: '.08em', color: 'var(--color-text-placeholder)', fontWeight: 600 }}>Gesamt {year}</div>
            <div style={{ fontWeight: 650, fontSize: 15, color: 'var(--color-text-primary)', fontVariantNumeric: 'tabular-nums', marginTop: 2 }}>{eur(jahresSumme.bemessung)}</div>
            <div style={{ fontSize: 12, color: 'var(--color-text-muted)', fontVariantNumeric: 'tabular-nums' }}>USt {eur(jahresSumme.steuer)}</div>
          </div>
        ) : hasError ? (
          <div style={{ fontSize: 11.5, color: 'var(--color-status-error, #c0392b)', textAlign: 'right' }}>Jahressumme nicht verfügbar</div>
        ) : null}
      </div>

      <div style={{ padding: 18 }}>
        {/* Hinweis-Banner */}
        <div style={{
          background: 'var(--color-surface-raised, #f8f9fa)',
          border: '1px solid var(--color-border)',
          borderRadius: 6, padding: '9px 13px', fontSize: 12.5,
          color: 'var(--color-text-muted)', marginBottom: 16,
          display: 'flex', gap: 8, alignItems: 'flex-start',
        }}>
          <span style={{ flexShrink: 0, marginTop: 1 }}>ⓘ</span>
          <span>
            <b style={{ color: 'var(--color-text-primary)' }}>Nur Ausgangsseite (Abgleich), AT-Vorsteuer folgt in Stufe 2.</b>{' '}
            Den Versand des Quartals an die österreichische Steuerberatung kannst du je Quartal mit Datum als
            "Eingereicht" markieren. Die Behörden-Abgabe selbst läuft extern -{' '}
            <a href="https://finanzonline.bmf.gv.at/" target="_blank" rel="noreferrer" style={{ color: 'var(--color-accent-text, var(--color-primary-700))', textDecoration: 'none', display: 'inline-flex', alignItems: 'center', gap: 3 }}>
              <ExternalLink size={11} />FinanzOnline - UVA einreichen
            </a>
          </span>
        </div>

        {/* Quartalsraster - DeCard-Mechanik (Erstellen -> drive-sync-export, Drive, ZIP,
            Eingereicht-Markierung) wie beim DE-Paket, KZ022-Kennzahlen als Kartenzusatz. */}
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4,1fr)', gap: 12 }}>
          {quarters.map(({ label, q }, idx) => {
            const at = atOf(q)
            const qIndex = idx + 1
            const run = getAtRun(qIndex)
            return (
              <DeCard
                key={label}
                packageType="at_uva"
                allowUnmarkFromPaid
                title={label}
                subtitle=""
                stepsDone={stepsDoneAt(run)}
                meta=""
                run={run}
                onMarkSubmitted={date => onUpsert({
                  package_type: 'at_uva',
                  period_year: year,
                  period_kind: 'quartal',
                  period_index: qIndex,
                  status: 'submitted',
                  submitted_at_override: date,
                  note: `An die österreichische Steuerberatung eingereicht am ${date}`,
                })}
                onUnmark={() => onDelete({
                  package_type: 'at_uva',
                  period_year: year,
                  period_kind: 'quartal',
                  period_index: qIndex,
                })}
                upsertLoading={upsertLoading}
                deleteLoading={deleteLoading}
                periodYear={year}
                periodKind="quartal"
                periodIndex={qIndex}
              >
                {q.isLoading ? (
                  <div style={{ color: 'var(--color-text-placeholder)', fontSize: 12 }}>Lädt…</div>
                ) : q.isError ? (
                  <div style={{ color: 'var(--color-status-error, #c0392b)', fontSize: 12 }}>Fehler beim Laden</div>
                ) : at ? (
                  <>
                    <div>
                      <div style={{ fontSize: 10.5, textTransform: 'uppercase', letterSpacing: '.06em', color: 'var(--color-text-placeholder)', fontWeight: 600 }}>
                        Bemessung
                        <span style={{ marginLeft: 5, fontFamily: 'monospace', letterSpacing: 0, textTransform: 'none', fontWeight: 400 }}>KZ 022</span>
                      </div>
                      <div style={{ fontWeight: 650, fontSize: 15, fontVariantNumeric: 'tabular-nums', marginTop: 2, color: 'var(--color-text-primary)' }}>{eur(at.bemessung)}</div>
                    </div>
                    <div style={{ marginTop: 8 }}>
                      <div style={{ fontSize: 10.5, textTransform: 'uppercase', letterSpacing: '.06em', color: 'var(--color-text-placeholder)', fontWeight: 600 }}>USt 20 %</div>
                      <div style={{ fontWeight: 600, fontSize: 13, fontVariantNumeric: 'tabular-nums', marginTop: 2, color: 'var(--color-text-primary)' }}>{eur(at.steuer)}</div>
                    </div>
                    <div style={{ marginTop: 6, fontSize: 11, color: 'var(--color-text-muted)' }}>{at.count} Ledger-Einträge</div>
                  </>
                ) : (
                  <div style={{ color: 'var(--color-text-placeholder)', fontSize: 12 }}>Kein AT-Umsatz</div>
                )}
              </DeCard>
            )
          })}
        </div>

        {/* Klärungspunkte */}
        <div style={{ marginTop: 16, fontSize: 12, color: 'var(--color-text-muted)', lineHeight: 1.6 }}>
          <b style={{ color: 'var(--color-text-primary)', fontSize: 12 }}>Dokumentierte Grenzen (Stufe 2):</b>{' '}
          (1) AT-Vorsteuer noch nicht erfasst - zeigt USt-Schuld, nicht Netto-Zahllast.{' '}
          (2) Zahlungsrhythmus: Quartalsmeldung, obwohl ust_rhythm=m in company_profile - mit der Steuerberatung klären.{' '}
          (3) Neue WooCommerce-Synchronisationen aktualisieren Versandherkunft und AT-Ledger automatisch. Vorhandene Buchungen müssen vor einer Korrektur geprüft werden.
        </div>
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// OSS Panel - EU-B2C via BZSt (KZ 45, nachrichtlich)
// ---------------------------------------------------------------------------
function OssLaendertabelle({ rows }: { rows: OssByCountryItem[] }) {
  if (rows.length === 0) return null
  return (
    <div style={{ marginTop: 18 }}>
      <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--color-text-primary)', marginBottom: 8, textTransform: 'uppercase', letterSpacing: '.05em' }}>
        Pro-Land-Aufschlüsselung
      </div>
      <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
        <thead>
          <tr style={{ borderBottom: '1px solid var(--color-border)' }}>
            <th style={{ textAlign: 'left', padding: '5px 8px 5px 0', fontWeight: 600, color: 'var(--color-text-muted)', fontSize: 11.5 }}>Zielland</th>
            <th style={{ textAlign: 'right', padding: '5px 8px', fontWeight: 600, color: 'var(--color-text-muted)', fontSize: 11.5 }}>Bemessung</th>
            <th style={{ textAlign: 'right', padding: '5px 8px', fontWeight: 600, color: 'var(--color-text-muted)', fontSize: 11.5 }}>USt Bestimmungsland</th>
            <th style={{ textAlign: 'right', padding: '5px 0 5px 8px', fontWeight: 600, color: 'var(--color-text-muted)', fontSize: 11.5 }}>Belege</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.land} style={{ borderBottom: '1px solid var(--color-border-subtle, #f0f0f0)' }}>
              <td style={{ padding: '6px 8px 6px 0', fontVariantNumeric: 'tabular-nums' }}>
                <span style={{ fontWeight: 600, letterSpacing: '.03em' }}>{row.land}</span>
              </td>
              <td style={{ textAlign: 'right', padding: '6px 8px', fontVariantNumeric: 'tabular-nums' }}>{eur(row.bemessung_eur)}</td>
              <td style={{ textAlign: 'right', padding: '6px 8px', fontVariantNumeric: 'tabular-nums' }}>{eur(row.ust_bestimmungsland_eur)}</td>
              <td style={{ textAlign: 'right', padding: '6px 0 6px 8px', fontVariantNumeric: 'tabular-nums' }}>{row.anzahl_belege}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

type OssMode = 'jahr' | 'quartal' | 'monat'

function OssPanel({ year, runs }: { year: number; runs: TaxPackageRun[] }) {
  // Persistierte OSS-Laeufe je Quartal -> Drive-Status/„Drive oeffnen" ueberleben Reload.
  const getOssRun = (q: number) =>
    runs.find(r => r.package_type === 'oss' && r.period_year === year && r.period_kind === 'quartal' && r.period_index === q)
  // Periodenfilter: OSS wird quartalsweise gemeldet, der Backend-Endpunkt
  // (/tax-report/classification) unterstuetzt year/quarter/month bereits.
  const [ossMode, setOssMode] = useState<OssMode>('jahr')
  const [ossIndex, setOssIndex] = useState(1) // Quartal 1-4 oder Monat 1-12
  const onOssModeChange = (m: OssMode) => {
    setOssMode(m)
    setOssIndex(1) // Index auf gueltigen Start zuruecksetzen (Monat 12 waere fuer Quartal ungueltig)
  }

  const periodParams =
    ossMode === 'quartal'
      ? { year, quarter: ossIndex }
      : ossMode === 'monat'
      ? { year, month: ossIndex }
      : { year }
  const classQ = useTaxClassificationQuery(periodParams)
  const oss = classQ.data?.ustva?.oss
  const ossByCountry = classQ.data?.oss_by_country ?? []

  const MONATE_KURZ = ['Jan', 'Feb', 'Mrz', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez']
  const periodLabel =
    ossMode === 'quartal'
      ? `Q${ossIndex} ${year}`
      : ossMode === 'monat'
      ? `${MONATE_KURZ[ossIndex - 1]} ${year}`
      : `${year}`

  return (
    <div style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', marginTop: 18, borderRadius: 8 }}>
      {/* Header */}
      <div style={{ padding: '15px 18px', borderBottom: '1px solid var(--color-border)' }}>
        <div style={{ fontWeight: 600, fontSize: 15, color: 'var(--color-text-primary)' }}>OSS / EU - One-Stop-Shop (BZSt)</div>
        <div style={{ color: 'var(--color-text-muted)', fontSize: 12.5, marginTop: 2 }}>
          EU-B2C-Umsätze quartalsweise - separate BZSt-OSS-Meldung (nicht DE-UStVA)
        </div>
      </div>

      <div style={{ padding: 18 }}>
        {/* Hinweis-Banner */}
        <div style={{
          background: 'var(--color-surface-raised, #f8f9fa)',
          border: '1px solid var(--color-border)',
          borderRadius: 6, padding: '9px 13px', fontSize: 12.5,
          color: 'var(--color-text-muted)', marginBottom: 16,
          display: 'flex', gap: 8, alignItems: 'flex-start',
        }}>
          <span style={{ flexShrink: 0, marginTop: 1 }}>ⓘ</span>
          <span>
            <b style={{ color: 'var(--color-text-primary)' }}>Nachrichtlich - nicht in dt. UStVA-Zahllast.</b>{' '}
            OSS-Umsätze (KZ 45) werden separat quartalsweise beim BZSt gemeldet. FYNESTRA zeigt den Abgleich -{' '}
            <a href="https://www.bzst.de/DE/Unternehmen/Umsatzsteuer/One-Stop-Shop-OSS/one_stop_shop_oss_node.html" target="_blank" rel="noreferrer" style={{ color: 'var(--color-accent-text, var(--color-primary-700))', textDecoration: 'none', display: 'inline-flex', alignItems: 'center', gap: 3 }}>
              <ExternalLink size={11} />BZSt OSS-Portal - Meldung einreichen
            </a>
          </span>
        </div>

        {/* Periodenfilter: Jahr / Quartal / Monat */}
        <div style={{ marginBottom: 14 }}>
          <div style={{
            display: 'inline-flex', border: '1px solid var(--color-border)',
            borderRadius: 8, overflow: 'hidden', marginBottom: ossMode === 'jahr' ? 0 : 10,
          }}>
            {(['jahr', 'quartal', 'monat'] as const).map(m => (
              <button
                key={m}
                onClick={() => onOssModeChange(m)}
                style={{
                  background: ossMode === m ? 'var(--color-primary-50)' : 'var(--color-surface)',
                  border: 'none', borderRight: '1px solid var(--color-border)',
                  padding: '7px 14px', fontSize: 13, cursor: 'pointer',
                  color: ossMode === m ? 'var(--color-text-primary)' : 'var(--color-text-muted)',
                  fontWeight: ossMode === m ? 600 : 400,
                  boxShadow: ossMode === m ? 'inset 0 -2px 0 var(--color-primary-500)' : 'none',
                  fontFamily: 'inherit',
                }}
              >
                {m === 'jahr' ? 'Gesamtjahr' : m === 'quartal' ? 'Quartale' : 'Einzelmonate'}
              </button>
            ))}
          </div>
          {ossMode !== 'jahr' && (
            <div style={{
              display: 'grid',
              gridTemplateColumns: `repeat(${ossMode === 'quartal' ? 4 : 6},1fr)`,
              gap: 6,
            }}>
              {Array.from({ length: ossMode === 'quartal' ? 4 : 12 }, (_, i) => i + 1).map(idx => {
                const selected = idx === ossIndex
                const label = ossMode === 'quartal' ? `Q${idx}` : MONATE_KURZ[idx - 1]
                return (
                  <button
                    key={idx}
                    onClick={() => setOssIndex(idx)}
                    style={{
                      border: `1px solid ${selected ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
                      boxShadow: selected ? 'inset 0 0 0 1px var(--color-primary-500)' : 'none',
                      background: 'var(--color-surface)', borderRadius: 6,
                      padding: '7px 0', fontSize: 12.5, cursor: 'pointer', fontFamily: 'inherit',
                      fontWeight: selected ? 600 : 400,
                      color: selected ? 'var(--color-text-primary)' : 'var(--color-text-muted)',
                    }}
                  >
                    {label}
                  </button>
                )
              })}
            </div>
          )}
        </div>

        {/* KPIs */}
        {classQ.isLoading ? (
          <div style={{ color: 'var(--color-text-placeholder)', fontSize: 13 }}>Lädt…</div>
        ) : classQ.isError ? (
          <div style={{ color: 'var(--color-status-error, #c0392b)', fontSize: 13 }}>Fehler beim Laden der OSS-Klassifikation.</div>
        ) : oss && oss.count > 0 ? (
          <>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3,1fr)', gap: 12 }}>
              <div style={{ border: '1px solid var(--color-border)', borderRadius: 8, padding: 14 }}>
                <div style={{ fontSize: 10.5, textTransform: 'uppercase', letterSpacing: '.06em', color: 'var(--color-text-placeholder)', fontWeight: 600 }}>
                  Bemessung
                  <span style={{ marginLeft: 5, fontFamily: 'monospace', letterSpacing: 0, textTransform: 'none', fontWeight: 400 }}>KZ 45</span>
                </div>
                <div style={{ fontWeight: 650, fontSize: 18, fontVariantNumeric: 'tabular-nums', marginTop: 4, color: 'var(--color-text-primary)' }}>{eur(oss.bemessung)}</div>
              </div>
              <div style={{ border: '1px solid var(--color-border)', borderRadius: 8, padding: 14 }}>
                <div style={{ fontSize: 10.5, textTransform: 'uppercase', letterSpacing: '.06em', color: 'var(--color-text-placeholder)', fontWeight: 600 }}>USt Bestimmungsland</div>
                <div style={{ fontWeight: 650, fontSize: 18, fontVariantNumeric: 'tabular-nums', marginTop: 4, color: 'var(--color-text-primary)' }}>{eur(oss.ust_bestimmungsland)}</div>
              </div>
              <div style={{ border: '1px solid var(--color-border)', borderRadius: 8, padding: 14 }}>
                <div style={{ fontSize: 10.5, textTransform: 'uppercase', letterSpacing: '.06em', color: 'var(--color-text-placeholder)', fontWeight: 600 }}>Belege (OSS)</div>
                <div style={{ fontWeight: 650, fontSize: 18, fontVariantNumeric: 'tabular-nums', marginTop: 4, color: 'var(--color-text-primary)' }}>{oss.count}</div>
              </div>
            </div>
            <OssLaendertabelle rows={ossByCountry} />
          </>
        ) : (
          <div style={{ color: 'var(--color-text-muted)', fontSize: 13 }}>Kein OSS-Umsatz in {periodLabel}.</div>
        )}

        {/* Quartalspakete */}
        <div style={{ marginTop: 18 }}>
          <div style={{ fontSize: 11, textTransform: 'uppercase', letterSpacing: '.08em', color: 'var(--color-text-placeholder)', fontWeight: 600, marginBottom: 10 }}>
            OSS-Pakete erstellen
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4,1fr)', gap: 12 }}>
            {[1, 2, 3, 4].map(q => (
              <div key={q} style={{ border: '1px solid var(--color-border)', borderRadius: 8, padding: 12 }}>
                <div style={{ fontWeight: 600, fontSize: 13, color: 'var(--color-text-primary)', marginBottom: 2 }}>Q{q} {year}</div>
                <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginBottom: 2 }}>{quarterDueDates(q, year)}</div>
                <BundleActions packageType="oss" periodYear={year} periodKind="quartal" periodIndex={q} persistedFolderUrl={getOssRun(q)?.package_ref} />
              </div>
            ))}
          </div>
        </div>

        {/* Grenzen */}
        <div style={{ marginTop: 16, fontSize: 12, color: 'var(--color-text-muted)', lineHeight: 1.6 }}>
          <b style={{ color: 'var(--color-text-primary)', fontSize: 12 }}>Dokumentierte Grenzen:</b>{' '}
          Periodenfilter zeigt aktuell {periodLabel} (Jahr, Quartal oder Monat umschaltbar).
          Meldung erfolgt über das{' '}
          <a href="https://www.bzst.de/DE/Unternehmen/Umsatzsteuer/One-Stop-Shop-OSS/one_stop_shop_oss_node.html" target="_blank" rel="noreferrer" style={{ color: 'var(--color-accent-text, var(--color-primary-700))', textDecoration: 'none' }}>
            BZSt-OSS-Portal
          </a>, nicht über FYNESTRA.
        </div>
      </div>
    </div>
  )
}


// ---------------------------------------------------------------------------
// Legende
// ---------------------------------------------------------------------------
function LegendItem({ color, label }: { color: 'ok' | 'warn' | 'info'; label: string }) {
  const colorMap = {
    ok: { bg: 'var(--status-active-bg)', fg: 'var(--status-active-fg)' },
    warn: { bg: 'var(--status-paused-bg)', fg: 'var(--status-paused-fg)' },
    info: { bg: 'var(--status-linked-bg)', fg: 'var(--status-linked-fg)' },
  }
  const { bg, fg } = colorMap[color]
  return (
    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: 'var(--color-text-muted)' }}>
      <span style={{
        display: 'inline-block', fontSize: 10.5, fontWeight: 600,
        padding: '2px 7px', borderRadius: 5, background: bg, color: fg,
        margin: 0,
      }}>
        {color === 'ok' ? 'Eingereicht' : color === 'warn' ? 'Ausstehend' : 'Vorläufig'}
      </span>
      {label}
    </span>
  )
}
