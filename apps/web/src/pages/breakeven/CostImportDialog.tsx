import { useRef, useState } from 'react'
import { Upload, X, FileText, AlertTriangle, FolderOpen, RefreshCw, Sparkles } from 'lucide-react'
import {
  useFirmImportPreview, useFirmImportCommit,
  usePrivImportPreview, usePrivImportCommit,
  useBreakevenImportSourceQuery, useFirmImportSourceDraft, usePrivImportSourceDraft,
  useClassifyImport, useBankAnalyzeUpload, useBankAnalyzeSource,
  type ImportYear, type ImportRowStatus, type ImportSourceKind, type BankAnalysis, type BankGroup,
} from '@/lib/api/breakeven'
import type { YearKey } from '@/lib/breakeven/engine'
import BankAnalysisView from './BankAnalysisView'

// Fixkosten-Quellen-Import (G3 Slice 1 Firma, Slice 2 Privat): Datei waehlen (CSV) -> stateless
// Vorschau (parsen + Duplikate erkennen) -> je Zeile pruefen/abwaehlen/Betrag korrigieren -> Commit
// der bestaetigten Zeilen. Die DB (breakeven_firm_cost/breakeven_priv_cost) bleibt einzige
// Verarbeitungswahrheit; dieser Dialog haelt nur lokalen Vorschau-/Auswahl-State bis zum Commit.
//
// EIN Dialog fuer beide Listen (kind='firm'|'priv'), keine Doppel-Komponente: Firma hat Ziel-Jahr +
// Kategorie-Spalte, Privat ist jahreslos + nur Name/Betrag. Die Mutations-Hooks sind inert bis zum
// Aufruf (kein Extra-Fetch durch das nicht genutzte Paar). Anti-slop: neutrale 1px-Linien, scharfe
// Ecken an Info-Containern, border-radius nur an interaktiven Elementen. Token-basiert, echte Umlaute.

type Kind = 'firm' | 'priv'

interface EditRow {
  name: string
  category?: string
  amount: number
  vst?: boolean
  once?: boolean
  row_status: ImportRowStatus
  include: boolean
  // Ziel-Liste je Zeile (KI-Vorschlag Slice 4, editierbar). Default = Dialog-kind. Der Commit splittet
  // nach diesem Feld auf Firma/Privat - so kann eine gemischte Datei in beide Listen importiert werden.
  target: 'firm' | 'priv'
}

const YEARS: ImportYear[] = ['24', '25', '26']

export default function CostImportDialog({ kind, year, onClose }: { kind: Kind; year: YearKey; onClose: () => void }) {
  const isFirm = kind === 'firm'
  const fileRef = useRef<HTMLInputElement>(null)
  const [targetYear, setTargetYear] = useState<ImportYear>(year)
  const [mode, setMode] = useState<'upload' | 'source'>('upload')
  const [filename, setFilename] = useState('')
  const [sourceFormat, setSourceFormat] = useState<'csv' | 'xlsx' | 'pdf' | 'md'>('csv')
  const [sourceKind, setSourceKind] = useState<ImportSourceKind>('upload')
  const [rows, setRows] = useState<EditRow[]>([])
  // G4 Slice 1: Ist die gewaehlte Datei ein Kontobewegungs-Export, zeigen wir statt der Grid-Vorschau
  // den Read-only Zahlungsanalyse-Viewer (volle Kostenkontrolle). Uebernahme als Fixkosten folgt (Slice 2).
  const [bankAnalysis, setBankAnalysis] = useState<BankAnalysis | null>(null)
  const [warnings, setWarnings] = useState<string[]>([])
  const [error, setError] = useState<string | null>(null)
  const [kiInfo, setKiInfo] = useState<string | null>(null)
  const [result, setResult] = useState<{ inserted: number; updated: number } | null>(null)

  // Beide Hook-Paare instanziieren (Rules of Hooks); Mutations feuern erst beim Aufruf -> kein
  // Extra-Request durch das nicht genutzte Paar.
  const firmPreview = useFirmImportPreview()
  const firmCommit = useFirmImportCommit()
  const privPreview = usePrivImportPreview()
  const privCommit = usePrivImportCommit()
  const firmSourceDraft = useFirmImportSourceDraft()
  const privSourceDraft = usePrivImportSourceDraft()
  const classify = useClassifyImport()
  const bankUpload = useBankAnalyzeUpload()
  const bankSource = useBankAnalyzeSource()
  // Quelle-Liste nur laden, wenn der Ordner-/Drive-Modus aktiv ist (sonst kein Fetch).
  const sourceQ = useBreakevenImportSourceQuery(mode === 'source')
  const previewPending = (isFirm ? firmPreview.isPending : privPreview.isPending)
    || firmSourceDraft.isPending || privSourceDraft.isPending
    || bankUpload.isPending || bankSource.isPending
  // Mixed-Commit ruft BEIDE Commits (firm + priv) - beide tracken, sonst bleibt der Button waehrend
  // eines firmCommit aus einem priv-Dialog aktiv (Doppel-Submit, Codex P2).
  const commitPending = firmCommit.isPending || privCommit.isPending
  // Load-Sequence: jede neue Datei/Quelle erhoeht den Zaehler; eine laufende KI-Antwort wird nur
  // angewendet, wenn seither nichts Neues geladen wurde (Stale-Response-Schutz, Codex P3).
  const loadSeq = useRef(0)

  const resetLoad = (name: string) => {
    loadSeq.current += 1
    setError(null)
    setResult(null)
    setFilename(name)
    setBankAnalysis(null)
    setKiInfo(null)
  }

  const onPickFile = async (file: File | undefined) => {
    if (!file) return
    resetLoad(file.name)
    const seq = loadSeq.current
    try {
      // Zuerst pruefen, ob es ein Kontobewegungs-Export ist (volle Kostenkontrolle statt Grid-Vorschau).
      const ba = await bankUpload.mutateAsync({ file })
      // Stale-Response-Schutz (Codex P3): wurde inzwischen eine andere Datei geladen, verwerfen.
      if (loadSeq.current !== seq) return
      if (ba.kind === 'bank') { setBankAnalysis(ba); setRows([]); setWarnings([]); return }
      const res = isFirm
        ? await firmPreview.mutateAsync({ file, year: targetYear })
        : await privPreview.mutateAsync({ file })
      if (loadSeq.current !== seq) return
      setRows(res.rows.map((r) => ({ ...r, include: true, target: kind })))
      setWarnings(res.warnings)
      setSourceFormat(res.source_format)
      setSourceKind(res.source_kind)
    } catch (e) {
      if (loadSeq.current !== seq) return
      setRows([])
      setWarnings([])
      setError(e instanceof Error ? e.message : 'Datei konnte nicht gelesen werden.')
    }
  }

  // Datei aus der Drive-/lokalen Quelle waehlen -> serverseitig lesen + Vorschau (wie Upload).
  const onPickSourceFile = async (ref: string, name: string) => {
    resetLoad(name)
    const seq = loadSeq.current
    try {
      const ba = await bankSource.mutateAsync({ ref })
      if (loadSeq.current !== seq) return
      if (ba.kind === 'bank') { setBankAnalysis(ba); setRows([]); setWarnings([]); return }
      const res = isFirm
        ? await firmSourceDraft.mutateAsync({ ref })
        : await privSourceDraft.mutateAsync({ ref })
      if (loadSeq.current !== seq) return
      setRows(res.rows.map((r) => ({ ...r, include: true, target: kind })))
      setWarnings(res.warnings)
      setSourceFormat(res.source_format)
      setSourceKind(res.source_kind)
    } catch (e) {
      if (loadSeq.current !== seq) return
      setRows([])
      setWarnings([])
      setError(e instanceof Error ? e.message : 'Datei konnte nicht aus der Quelle gelesen werden.')
    }
  }

  // G4 Slice 2: ausgewaehlte wiederkehrende Posten aus der Bank-Analyse als Fixkosten-Kandidaten in
  // die bestehende Vorschau uebernehmen (monatsnormierter Betrag). Danach laeuft der normale Flow:
  // Firma/Privat-Pruefung (KI optional) + Commit. Default-Ziel Privat (konservativ, wie KI-Default).
  const onAdoptRecurring = (groups: BankGroup[]) => {
    if (!groups.length) return
    setRows(groups.map((g) => ({
      // Namen auf 80 Zeichen kappen (Commit-Body ImportRow.name = max_length 80; DATEV-Empfaenger
      // koennen laenger sein -> sonst 422 erst beim Import, Codex P2).
      name: g.name.slice(0, 80),
      category: '',
      amount: Math.max(0, Math.round(g.amount_monthly * 100) / 100),
      vst: false,
      once: false,
      row_status: 'new' as ImportRowStatus,
      include: true,
      target: 'priv',
    })))
    setWarnings([])
    setSourceFormat('csv')   // zugrunde liegende Quelle ist die CSV-Kontobewegungsdatei
    setSourceKind(mode === 'source' ? (sourceQ.data?.source_type ?? 'upload') : 'upload')
    setBankAnalysis(null)    // von der Analyse-Ansicht in die editierbare Fixkosten-Vorschau wechseln
    setKiInfo('Aus den wiederkehrenden Kontobewegungen übernommen (Betrag = Monatswert). Bitte je Zeile Firma/Privat prüfen, dann importieren.')
  }

  const patchRow = (i: number, patch: Partial<EditRow>) =>
    setRows((rs) => rs.map((r, idx) => (idx === i ? { ...r, ...patch } : r)))

  const selected = rows.filter((r) => r.include && r.name.trim() && r.amount >= 0)
  const dupCount = rows.filter((r) => r.row_status === 'duplicate').length

  // KI-Vorschlag Firma/Privat (Slice 4): klassifiziert die aktuellen Zeilen, setzt je Zeile target +
  // ggf. Kategorie. NUR Vorschlag - der Nutzer kann jede Zeile danach noch umstellen.
  const onClassify = async () => {
    if (!rows.length) return
    setError(null)
    setKiInfo(null)
    const seq = loadSeq.current
    const sentNames = rows.map((r) => r.name)
    try {
      const res = await classify.mutateAsync(rows.map((r) => ({ name: r.name, category: r.category ?? '' })))
      // Stale-Response-Schutz (Codex P3): wurde inzwischen eine andere Datei/Quelle geladen, gehoeren
      // die Vorschlaege zu einer alten Zeilenmenge -> komplett verwerfen.
      if (loadSeq.current !== seq) return
      // INDEX-aligned anwenden (Codex P2): die Vorschlaege kommen in Eingabe-Reihenfolge. Ein Map nach
      // Name wuerde bei doppelten Namen (z.B. zweimal "Miete") nur den letzten Vorschlag auf ALLE
      // gleichnamigen Zeilen anwenden -> falsches Ziel. Name-Sanity-Guard zusaetzlich.
      setRows((rs) => rs.map((r, idx) => {
        const s = res.suggestions[idx]
        if (!s || sentNames[idx] !== r.name) return r
        return { ...r, target: s.target, category: r.category || s.category || '' }
      }))
      setKiInfo(res.used_ki
        ? 'KI-Vorschlag angewendet - bitte je Zeile prüfen (du kannst Firma/Privat noch umstellen).'
        : 'Kein Claude-Schlüssel hinterlegt (Einstellungen → Datenanbindung). Alles konservativ auf Privat gesetzt.')
    } catch (e) {
      // Stale-Failure-Schutz (Codex P3): Fehler einer alten Datei nicht auf die neue Vorschau setzen.
      if (loadSeq.current !== seq) return
      setError(e instanceof Error ? e.message : 'KI-Vorschlag fehlgeschlagen.')
    }
  }

  const onCommit = async () => {
    if (!selected.length) return
    setError(null)
    try {
      // Mixed-Commit: nach Ziel splitten -> Firma-Zeilen in breakeven_firm_cost, Privat-Zeilen in
      // breakeven_priv_cost. So landet eine gemischte Datei (KI-/manuell zugeordnet) in beiden Listen.
      const firmRows = selected.filter((r) => r.target === 'firm')
      const privRows = selected.filter((r) => r.target === 'priv')
      let inserted = 0
      let updated = 0
      if (firmRows.length) {
        const res = await firmCommit.mutateAsync({
          target_year: targetYear, source_format: sourceFormat, source_kind: sourceKind, filename,
          rows: firmRows.map((r) => ({
            name: r.name, category: r.category ?? '', amount: r.amount, vst: !!r.vst, once: !!r.once,
          })),
        })
        inserted += res.inserted
        updated += res.updated
      }
      if (privRows.length) {
        const res = await privCommit.mutateAsync({
          audit_year: targetYear, source_format: sourceFormat, source_kind: sourceKind, filename,
          rows: privRows.map((r) => ({ name: r.name, amount: r.amount })),
        })
        inserted += res.inserted
        updated += res.updated
      }
      setResult({ inserted, updated })
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Import fehlgeschlagen.')
    }
  }

  const overlay: React.CSSProperties = {
    position: 'fixed', inset: 0, zIndex: 80, background: 'var(--color-overlay-scrim)',
    display: 'flex', alignItems: 'flex-start', justifyContent: 'center', padding: '5vh 16px',
  }
  const card: React.CSSProperties = {
    background: 'var(--color-surface)', border: '1px solid var(--color-border-strong)',
    width: '100%', maxWidth: 760, maxHeight: '90vh', display: 'flex', flexDirection: 'column',
    boxShadow: 'var(--shadow-card)',
  }
  const btnPri: React.CSSProperties = {
    padding: '8px 16px', border: 0, borderRadius: 'var(--radius-sm)', background: 'var(--color-primary-500)',
    color: 'var(--color-cta-fg)', fontSize: 13, fontWeight: 600, cursor: 'pointer',
  }
  const btnGhost: React.CSSProperties = {
    padding: '8px 14px', border: '1px solid var(--color-border-strong)', borderRadius: 'var(--radius-sm)',
    background: 'var(--color-surface)', color: 'var(--color-text-primary)', fontSize: 13, fontWeight: 600, cursor: 'pointer',
  }
  const yb = (active: boolean): React.CSSProperties => ({
    padding: '4px 12px', fontSize: 12, fontWeight: active ? 600 : 400, cursor: 'pointer',
    border: `1px solid ${active ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
    borderRadius: 'var(--radius-sm)',
    background: active ? 'var(--color-primary-500)' : 'var(--color-surface)',
    color: active ? 'var(--color-cta-fg)' : 'var(--color-text-primary)',
  })
  const th: React.CSSProperties = {
    fontSize: 10.5, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)',
    fontWeight: 600, padding: '6px 8px', borderBottom: '1px solid var(--color-border)', textAlign: 'left',
  }
  const td: React.CSSProperties = { padding: '5px 8px', borderBottom: '1px solid var(--color-border)' }

  // Mixed-Routing (Slice 4): Zeilen koennen je nach Ziel in beide Listen gehen -> neutraler Titel.
  const title = 'Fixkosten importieren'

  return (
    <div style={overlay} onClick={onClose} role="presentation">
      <div style={card} role="dialog" aria-modal="true" aria-label={title} onClick={(e) => e.stopPropagation()}>
        {/* Kopf */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '14px 16px', borderBottom: '1px solid var(--color-border)' }}>
          <Upload size={17} aria-hidden style={{ color: 'var(--color-primary-500)' }} />
          <h2 style={{ fontSize: 15, fontWeight: 700, margin: 0, flex: 1, color: 'var(--color-text-primary)' }}>{title}</h2>
          <button type="button" onClick={onClose} aria-label="Schließen" style={{ ...btnGhost, padding: 6, lineHeight: 0 }}>
            <X size={16} aria-hidden />
          </button>
        </div>

        {/* Body (scrollbar) */}
        <div style={{ padding: 16, overflowY: 'auto', display: 'flex', flexDirection: 'column', gap: 14 }}>
          {result ? (
            <p style={{ fontSize: 13, lineHeight: 1.6, margin: 0, color: 'var(--color-text-primary)' }}>
              Import abgeschlossen: <b>{result.inserted}</b> neu angelegt, <b>{result.updated}</b> aktualisiert
              {' '}(Firma-Beträge im Jahr 20{targetYear}, Privat jahreslos).
            </p>
          ) : (
            <>
              <p style={{ fontSize: 12.5, lineHeight: 1.5, margin: 0, color: 'var(--color-text-secondary)' }}>
                Lade eine <b>CSV</b>, <b>Excel (.xlsx)</b> oder - experimentell, per KI - eine <b>PDF</b>/<b>Markdown</b>-Datei mit
                deinen Fixkosten hoch. In der Vorschau ordnest du jede Zeile <b>Firma</b> oder <b>Privat</b> zu (die KI kann das
                vorschlagen). Erst nach deiner Prüfung wird etwas übernommen.
              </p>

              {/* Quelle-Modus: Datei hochladen ODER aus dem konfigurierten Drive-/lokalen Ordner waehlen */}
              <div style={{ display: 'inline-flex', border: '1px solid var(--color-border-strong)', borderRadius: 'var(--radius-sm)', overflow: 'hidden', alignSelf: 'flex-start' }}>
                {([['upload', 'Datei hochladen'], ['source', 'Aus Ordner / Drive']] as const).map(([m, label], i) => (
                  <button key={m} type="button" onClick={() => setMode(m)}
                    style={{ padding: '6px 14px', fontSize: 12.5, fontWeight: 600, cursor: 'pointer', border: 0,
                      borderLeft: i === 1 ? '1px solid var(--color-border)' : 0,
                      background: mode === m ? 'var(--color-primary-500)' : 'var(--color-surface)',
                      color: mode === m ? 'var(--color-cta-fg)' : 'var(--color-text-secondary)' }}>
                    {label}
                  </button>
                ))}
              </div>

              {/* Ziel-Jahr fuer FIRMA-Beträge (Privat ist jahreslos). Immer sichtbar, da jede Datei nach
                  Zuordnung Firma-Zeilen enthalten kann. */}
              <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--color-text-muted)' }}>Firma-Beträge gelten für Planjahr</span>
                {YEARS.map((y) => (
                  <button key={y} type="button" style={yb(targetYear === y)} onClick={() => setTargetYear(y)}>20{y}</button>
                ))}
                <span style={{ flex: 1 }} />
                {mode === 'upload' && (
                  <>
                    <input ref={fileRef} type="file" accept=".csv,.xlsx,.pdf,.md,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/pdf,text/markdown" style={{ display: 'none' }}
                      onChange={(e) => onPickFile(e.target.files?.[0] ?? undefined)} />
                    <button type="button" style={btnGhost} onClick={() => fileRef.current?.click()}>
                      <FileText size={14} aria-hidden style={{ verticalAlign: -2, marginRight: 5 }} />
                      {filename ? 'Andere Datei' : 'Datei wählen'}
                    </button>
                  </>
                )}
                {mode === 'source' && (
                  <button type="button" style={btnGhost} onClick={() => sourceQ.refetch()} disabled={sourceQ.isFetching}>
                    <RefreshCw size={13} aria-hidden style={{ verticalAlign: -2, marginRight: 5 }} />
                    Aktualisieren
                  </button>
                )}
              </div>

              {/* Quelle-Dateiliste (Drive/lokal). Ehrlicher Hinweis, wenn keine Quelle konfiguriert ist. */}
              {mode === 'source' && (
                <div style={{ border: '1px solid var(--color-border)' }}>
                  {sourceQ.isLoading ? (
                    <div style={{ padding: 12, fontSize: 12.5, color: 'var(--color-text-muted)' }}>Quelle wird geladen...</div>
                  ) : sourceQ.isError ? (
                    <div style={{ padding: 12, fontSize: 12.5, color: 'var(--color-danger, #C72626)' }}>
                      {sourceQ.error instanceof Error ? sourceQ.error.message : 'Quelle konnte nicht geladen werden.'}
                    </div>
                  ) : !sourceQ.data?.source_type ? (
                    <div style={{ padding: 12, fontSize: 12.5, color: 'var(--color-text-muted)', lineHeight: 1.5 }}>
                      Keine Quelle konfiguriert. Lege in <b>Einstellungen → Datenanbindung → Fixkosten-Quellen</b> einen
                      Google-Drive- oder lokalen Ordner fest.
                    </div>
                  ) : sourceQ.data.files.length === 0 ? (
                    <div style={{ padding: 12, fontSize: 12.5, color: 'var(--color-text-muted)' }}>
                      Keine CSV-/Excel-Dateien im {sourceQ.data.source_type === 'drive' ? 'Drive-Ordner' : 'lokalen Ordner'} gefunden.
                    </div>
                  ) : (
                    <div style={{ maxHeight: 220, overflowY: 'auto' }}>
                      {sourceQ.data.files.map((f) => (
                        <button key={f.ref} type="button" onClick={() => onPickSourceFile(f.ref, f.name)}
                          style={{ display: 'flex', alignItems: 'center', gap: 8, width: '100%', textAlign: 'left', padding: '8px 12px',
                            border: 0, borderBottom: '1px solid var(--color-border)', background: filename === f.name ? 'var(--color-primary-50)' : 'var(--color-surface)',
                            cursor: 'pointer', fontSize: 12.5, color: 'var(--color-text-primary)' }}>
                          <FolderOpen size={14} aria-hidden style={{ flex: '0 0 auto', color: 'var(--color-text-muted)' }} />
                          <span style={{ flex: 1 }}>{f.name}</span>
                          {f.modified_time && (
                            <span style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>
                              {new Date(f.modified_time).toLocaleDateString('de-DE')}
                            </span>
                          )}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {filename && (
                <div style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>
                  Datei: <b style={{ color: 'var(--color-text-primary)' }}>{filename}</b>
                  {previewPending && ' - wird gelesen...'}
                </div>
              )}

              {error && (
                <div style={{ display: 'flex', gap: 8, alignItems: 'flex-start', fontSize: 12.5, color: 'var(--color-danger, #C72626)' }}>
                  <AlertTriangle size={15} aria-hidden style={{ flex: '0 0 auto', marginTop: 1 }} />
                  <span>{error}</span>
                </div>
              )}

              {warnings.map((w, i) => (
                <div key={i} style={{ fontSize: 11.5, color: 'var(--color-warning)' }}>{w}</div>
              ))}

              {bankAnalysis && <BankAnalysisView key={filename} analysis={bankAnalysis} onAdopt={onAdoptRecurring} />}

              {rows.length > 0 && kiInfo && (
                <div style={{ display: 'flex', gap: 8, alignItems: 'flex-start', fontSize: 11.5, color: 'var(--color-text-secondary)', background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)', padding: '8px 10px' }}>
                  <Sparkles size={14} aria-hidden style={{ flex: '0 0 auto', marginTop: 1, color: 'var(--color-primary-500)' }} />
                  <span>{kiInfo}</span>
                </div>
              )}

              {rows.length > 0 && (
                <div style={{ border: '1px solid var(--color-border)' }}>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap', padding: '8px 10px', borderBottom: '1px solid var(--color-border)', fontSize: 11.5, color: 'var(--color-text-muted)' }}>
                    <span>{rows.length} Zeile(n) erkannt{dupCount > 0 ? `, davon ${dupCount} bereits vorhanden (werden aktualisiert)` : ''}</span>
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 10 }}>
                      <button type="button" onClick={onClassify} disabled={classify.isPending}
                        title="KI schlägt je Zeile Firma (betrieblich) oder Privat vor - nur ein Vorschlag, du prüfst jede Zeile"
                        style={{ display: 'inline-flex', alignItems: 'center', gap: 5, padding: '4px 10px', fontSize: 11.5, fontWeight: 600, cursor: classify.isPending ? 'default' : 'pointer', border: '1px solid var(--color-primary-500)', borderRadius: 'var(--radius-sm)', background: 'var(--color-primary-50)', color: 'var(--color-accent-text)', opacity: classify.isPending ? 0.6 : 1 }}>
                        <Sparkles size={12} aria-hidden /> {classify.isPending ? 'KI prüft...' : 'KI: Firma/Privat'}
                      </button>
                      <span>{selected.length} ausgewählt</span>
                    </span>
                  </div>
                  <div style={{ maxHeight: 320, overflowY: 'auto' }}>
                    <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                      <thead>
                        <tr>
                          <th style={th}></th>
                          <th style={th}>Name</th>
                          <th style={th}>Ziel</th>
                          <th style={th}>Kategorie</th>
                          <th style={{ ...th, textAlign: 'right' }}>Betrag/Mon</th>
                          <th style={th}>Status</th>
                        </tr>
                      </thead>
                      <tbody>
                        {rows.map((r, i) => (
                          <tr key={i} style={{ opacity: r.include ? 1 : 0.45 }}>
                            <td style={td}>
                              <input type="checkbox" checked={r.include} aria-label={`${r.name} importieren`}
                                onChange={(e) => patchRow(i, { include: e.target.checked })}
                                style={{ accentColor: 'var(--color-primary-500)', cursor: 'pointer' }} />
                            </td>
                            <td style={{ ...td, fontSize: 12.5, color: 'var(--color-text-primary)' }}>{r.name}</td>
                            <td style={td}>
                              {/* Ziel-Liste je Zeile (KI-Vorschlag, editierbar) - Commit splittet danach. */}
                              <select value={r.target} aria-label={`Ziel für ${r.name}`}
                                onChange={(e) => patchRow(i, { target: e.target.value as 'firm' | 'priv' })}
                                style={{ fontSize: 12, padding: '3px 4px', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-sm)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', cursor: 'pointer' }}>
                                <option value="firm">Firma</option>
                                <option value="priv">Privat</option>
                              </select>
                            </td>
                            <td style={{ ...td, fontSize: 12, color: 'var(--color-text-muted)' }}>{r.category || '-'}</td>
                            <td style={{ ...td, textAlign: 'right' }}>
                              <input type="number" min={0} step="0.01" value={r.amount}
                                aria-label={`Betrag für ${r.name}`}
                                onChange={(e) => patchRow(i, { amount: Math.max(0, Number(e.target.value) || 0) })}
                                style={{ width: 92, textAlign: 'right', fontSize: 12.5, padding: '3px 6px', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-sm)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', fontFamily: 'var(--font-mono, monospace)' }} />
                            </td>
                            <td style={{ ...td, fontSize: 11 }}>
                              {r.row_status === 'duplicate'
                                ? <span style={{ color: 'var(--color-warning)' }}>aktualisieren</span>
                                : <span style={{ color: 'var(--color-success, #16794a)' }}>neu</span>}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              )}
            </>
          )}
        </div>

        {/* Fuss */}
        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', padding: '12px 16px', borderTop: '1px solid var(--color-border)' }}>
          {result ? (
            <button type="button" style={btnPri} onClick={onClose}>Fertig</button>
          ) : bankAnalysis ? (
            <>
              <span style={{ flex: 1, fontSize: 11.5, color: 'var(--color-text-muted)', alignSelf: 'center' }}>
                Wiederkehrende Posten oben auswählen und übernehmen - oder schließen.
              </span>
              <button type="button" style={btnGhost} onClick={onClose}>Schließen</button>
            </>
          ) : (
            <>
              <button type="button" style={btnGhost} onClick={onClose}>Abbrechen</button>
              <button type="button"
                style={{ ...btnPri, opacity: selected.length && !commitPending ? 1 : 0.5, cursor: selected.length && !commitPending ? 'pointer' : 'not-allowed' }}
                disabled={!selected.length || commitPending} onClick={onCommit}>
                {commitPending ? 'Importiere...' : `${selected.length} Posten importieren`}
              </button>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
