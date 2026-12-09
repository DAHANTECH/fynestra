// CSV-Import-Wizard fuer den Ausgaben-Bereich.
// 3-Schritt-Flow: Upload -> Mapping + Vorschau -> Bericht.
import { useState, useRef, useCallback } from 'react'
import { Upload, X, AlertCircle, CheckCircle, Info } from 'lucide-react'
import type { VendorRow } from '@/lib/api/types'
import { useCreateVendor, useUpdateVendor } from '@/lib/api/vendors'
import {
  IMPORT_FIELDS, parseCsv, autoSuggestMapping, mapAndValidateRow,
  findDuplicate, buildVendorWrite,
  type CsvParseResult, type ColumnMapping, type MappedRow,
} from './vendorImportLogic'

type Step = 'upload' | 'mapping' | 'importing' | 'done'
type DupMode = 'update' | 'skip'

interface ImportResult {
  imported: number
  updated: number
  skipped: number
  errors: { row: number; name: string; reasons: string[] }[]
}

interface Props {
  onClose: () => void
  existingVendors: VendorRow[]
  categories: { id: string; name: string }[]
  year: number
}

const OVERLAY: React.CSSProperties = {
  position: 'fixed', inset: 0, background: 'var(--color-overlay-scrim)', zIndex: 60,
  display: 'flex', alignItems: 'center', justifyContent: 'center',
}
const MODAL: React.CSSProperties = {
  width: 'min(780px, 96vw)', maxHeight: '90vh', overflow: 'auto',
  background: 'var(--color-surface)', borderRadius: 'var(--radius-lg)',
  boxShadow: '0 8px 32px rgba(0,0,0,0.18)', zIndex: 70, padding: '1.5rem',
  display: 'flex', flexDirection: 'column', gap: '1.25rem',
}
const SECTION_LABEL: React.CSSProperties = {
  fontSize: 10, fontWeight: 700, textTransform: 'uppercase',
  letterSpacing: '0.08em', color: 'var(--color-text-muted)',
}
function Btn({ onClick, disabled, variant = 'primary', children }: {
  onClick: () => void; disabled?: boolean; variant?: 'primary' | 'secondary'; children: React.ReactNode
}) {
  return (
    <button type="button" onClick={onClick} disabled={disabled}
      style={{
        display: 'inline-flex', alignItems: 'center', gap: 6,
        height: 36, padding: '0 16px', fontSize: 13, fontWeight: 600, cursor: disabled ? 'not-allowed' : 'pointer',
        borderRadius: 'var(--radius-md)', border: variant === 'secondary' ? '1px solid var(--color-border)' : 'none',
        background: variant === 'primary' ? 'var(--color-cta-bg)' : 'var(--color-surface)',
        color: variant === 'primary' ? 'var(--color-cta-fg)' : 'var(--color-text-secondary)',
        opacity: disabled ? 0.55 : 1,
      }}>
      {children}
    </button>
  )
}

// ---- Step 1: Upload ----
function UploadStep({ onParsed }: { onParsed: (r: CsvParseResult) => void }) {
  const [error, setError] = useState<string | null>(null)
  const [dragging, setDragging] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  function handleFile(file: File) {
    setError(null)
    if (!file.name.endsWith('.csv') && !file.name.endsWith('.txt') && file.type !== 'text/csv') {
      setError('Bitte eine CSV-Datei auswählen.')
      return
    }
    // Encoding-Erkennung: UTF-8 mit strict=fatal zuerst; Fallback auf Windows-1252
    // (Standard-Encoding für deutsche Excel-CSV-Exporte). FileReader.readAsText(file,'utf-8')
    // würde ungültige Bytes still ersetzen (U+FFFD) statt zu werfen - dadurch gehen
    // Umlaute in Kategorie-Namen verloren ohne sichtbaren Fehler.
    file.arrayBuffer().then(buffer => {
      const bytes = new Uint8Array(buffer)
      let text: string
      try {
        text = new TextDecoder('utf-8', { fatal: true }).decode(bytes)
      } catch {
        // UTF-8 fehlgeschlagen (z.B. Windows-1252-Export aus deutschem Excel)
        text = new TextDecoder('windows-1252').decode(bytes)
      }
      const result = parseCsv(text)
      if (result.headers.length === 0) { setError('CSV leer oder nicht lesbar.'); return }
      if (result.totalRows === 0) { setError('CSV enthält keine Datenzeilen.'); return }
      onParsed(result)
    }).catch(() => setError('Datei konnte nicht gelesen werden.'))
  }

  return (
    <div>
      <div
        role="button"
        tabIndex={0}
        aria-label="CSV-Datei hochladen - klicken oder per Drag-and-Drop"
        onClick={() => inputRef.current?.click()}
        onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); inputRef.current?.click() } }}
        onDragOver={e => { e.preventDefault(); setDragging(true) }}
        onDragLeave={() => setDragging(false)}
        onDrop={e => { e.preventDefault(); setDragging(false); const f = e.dataTransfer.files[0]; if (f) handleFile(f) }}
        style={{
          border: `2px dashed ${dragging ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
          borderRadius: 'var(--radius-md)', padding: '2.5rem', textAlign: 'center', cursor: 'pointer',
          background: dragging ? 'color-mix(in srgb, var(--color-primary-500) 5%, transparent)' : undefined,
          transition: 'border-color 0.15s',
        }}>
        <Upload size={28} style={{ color: 'var(--color-primary-500)', marginBottom: 8 }} />
        <div style={{ fontWeight: 600, fontSize: 14, marginBottom: 4 }}>CSV hierher ziehen</div>
        <div style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>oder klicken zum Auswählen - Semikolon, Komma oder Tab als Trennzeichen</div>
        <input ref={inputRef} type="file" accept=".csv,.txt" style={{ display: 'none' }} onChange={e => { const f = e.target.files?.[0]; if (f) handleFile(f) }} />
      </div>
      {error && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginTop: 8, color: 'var(--color-danger)', fontSize: 13 }}>
          <AlertCircle size={14} />{error}
        </div>
      )}
      <div style={{ marginTop: 12, fontSize: 12, color: 'var(--color-text-muted)', lineHeight: 1.5 }}>
        Exportiere zunächst deine Kostenliste aus Excel oder LexOffice als CSV. Danach kannst du deine Spalten unseren Feldern zuordnen - das Format ist egal.
      </div>
    </div>
  )
}

// ---- Step 2: Mapping + Vorschau ----
function MappingStep({
  csv, mapping, setMapping, categories, existingVendors, dupMode, setDupMode, onBack, onImport,
}: {
  csv: CsvParseResult
  mapping: ColumnMapping
  setMapping: (m: ColumnMapping) => void
  categories: { id: string; name: string }[]
  existingVendors: VendorRow[]
  dupMode: DupMode
  setDupMode: (d: DupMode) => void
  onBack: () => void
  onImport: (rows: MappedRow[]) => void
}) {
  const preview = csv.rows.slice(0, 8).map((r, i) => mapAndValidateRow(r, i, mapping, categories))
  const allRows = csv.rows.map((r, i) => mapAndValidateRow(r, i, mapping, categories))
  const validCount = allRows.filter(r => r.errors.length === 0).length
  const invalidCount = allRows.length - validCount
  const dupCount = allRows.filter(r => r.errors.length === 0 && findDuplicate(r, existingVendors)).length

  const noName = !mapping.name

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '1rem' }}>
      {/* Mapping-Grid */}
      <div>
        <div style={SECTION_LABEL}>Spalten zuordnen</div>
        <div style={{ marginTop: 8, display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '6px 16px' }}>
          {IMPORT_FIELDS.map(f => (
            <div key={f.key} style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <label style={{ fontSize: 12, fontWeight: f.required ? 600 : 400, minWidth: 140, color: 'var(--color-text-secondary)', flexShrink: 0 }}>
                {f.label}{f.required && <span style={{ color: 'var(--color-danger)' }}> *</span>}
              </label>
              <select
                value={mapping[f.key] ?? ''}
                onChange={e => setMapping({ ...mapping, [f.key]: e.target.value || undefined })}
                style={{ fontFamily: 'inherit', fontSize: 12, padding: '3px 6px', flex: 1, minWidth: 0, borderRadius: 'var(--radius-sm)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}>
                <option value="">— nicht zuordnen —</option>
                {csv.headers.map(h => <option key={h} value={h}>{h}</option>)}
              </select>
            </div>
          ))}
        </div>
      </div>

      {/* Optionen */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 16, flexWrap: 'wrap' }}>
        <div style={SECTION_LABEL}>Duplikate (gleicher Name + IBAN):</div>
        {(['update', 'skip'] as DupMode[]).map(m => (
          <label key={m} style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: 12, cursor: 'pointer' }}>
            <input type="radio" name="dupMode" value={m} checked={dupMode === m} onChange={() => setDupMode(m)} />
            {m === 'update' ? 'Aktualisieren' : 'Überspringen'}
          </label>
        ))}
      </div>

      {/* Vorschau */}
      {!noName && preview.length > 0 && (
        <div>
          <div style={SECTION_LABEL}>Vorschau (erste {preview.length} Zeilen)</div>
          <div style={{ marginTop: 6, overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
              <thead>
                <tr style={{ background: 'var(--color-surface-raised)' }}>
                  <th style={{ padding: '4px 8px', textAlign: 'left', color: 'var(--color-text-muted)', fontWeight: 600 }}>Status</th>
                  <th style={{ padding: '4px 8px', textAlign: 'left' }}>Name</th>
                  <th style={{ padding: '4px 8px', textAlign: 'left' }}>Preis</th>
                  <th style={{ padding: '4px 8px', textAlign: 'left' }}>Kategorie</th>
                  <th style={{ padding: '4px 8px', textAlign: 'left' }}>Duplikat</th>
                </tr>
              </thead>
              <tbody>
                {preview.map((r, i) => {
                  const dup = r.errors.length === 0 ? findDuplicate(r, existingVendors) : null
                  return (
                    <tr key={i} style={{ borderTop: '1px solid var(--color-border)', background: r.errors.length ? 'var(--status-cancelled-bg)' : undefined }}>
                      <td style={{ padding: '3px 8px' }}>
                        {r.errors.length > 0
                          ? <span title={r.errors.join('\n')} style={{ color: 'var(--color-danger)', cursor: 'help' }}><AlertCircle size={13} /></span>
                          : r.warnings.length > 0
                            ? <span title={r.warnings.join('\n')} style={{ color: 'var(--color-warning)', cursor: 'help' }}><Info size={13} /></span>
                            : <CheckCircle size={13} style={{ color: 'var(--color-success)' }} />
                        }
                      </td>
                      <td style={{ padding: '3px 8px', color: 'var(--color-text-primary)' }}>{r.name || <em style={{ color: 'var(--color-text-muted)' }}>leer</em>}</td>
                      <td style={{ padding: '3px 8px', fontVariantNumeric: 'tabular-nums' }}>{r.price_netto !== null ? r.price_netto.toLocaleString('de-DE', { minimumFractionDigits: 2 }) + ' €' : '—'}</td>
                      <td style={{ padding: '3px 8px', color: 'var(--color-text-muted)' }}>{r.category_name || '—'}</td>
                      <td style={{ padding: '3px 8px', fontSize: 11 }}>
                        {dup
                          ? <span style={{ color: dup.match === 'exact' ? 'var(--color-warning)' : 'var(--color-text-muted)' }}>
                              {dup.match === 'exact' ? 'Treffer' : 'Namenstreffer'}
                            </span>
                          : null}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Import-Zusammenfassung */}
      <div style={{ fontSize: 13, color: 'var(--color-text-muted)', display: 'flex', gap: 16, flexWrap: 'wrap' }}>
        <span><strong style={{ color: 'var(--color-text-primary)' }}>{allRows.length}</strong> Zeilen gesamt</span>
        <span><strong style={{ color: 'var(--color-success)' }}>{validCount}</strong> gültig</span>
        {invalidCount > 0 && <span><strong style={{ color: 'var(--color-danger)' }}>{invalidCount}</strong> fehlerhaft (werden übersprungen)</span>}
        {dupCount > 0 && <span><strong style={{ color: 'var(--color-warning)' }}>{dupCount}</strong> Duplikate ({dupMode === 'update' ? 'werden aktualisiert' : 'werden übersprungen'})</span>}
      </div>

      <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
        <Btn variant="secondary" onClick={onBack}>Zurück</Btn>
        <Btn onClick={() => onImport(allRows)} disabled={noName || validCount === 0}>
          {validCount} Posten importieren
        </Btn>
      </div>
    </div>
  )
}

// ---- Haupt-Komponente ----
export function VendorImport({ onClose, existingVendors, categories, year }: Props) {
  const [step, setStep] = useState<Step>('upload')
  const [csv, setCsv] = useState<CsvParseResult | null>(null)
  const [mapping, setMapping] = useState<ColumnMapping>({})
  const [dupMode, setDupMode] = useState<DupMode>('update')
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null)
  const [result, setResult] = useState<ImportResult | null>(null)

  const { mutateAsync: createAsync } = useCreateVendor(year)
  const { mutateAsync: updateAsync } = useUpdateVendor(year)

  function handleParsed(r: CsvParseResult) {
    setCsv(r)
    setMapping(autoSuggestMapping(r.headers))
    setStep('mapping')
  }

  const runImport = useCallback(async (rows: MappedRow[]) => {
    setStep('importing')
    const validRows = rows.filter(r => r.errors.length === 0)
    setProgress({ done: 0, total: validRows.length })

    const report: ImportResult = { imported: 0, updated: 0, skipped: 0, errors: [] }
    // Intra-Import-Duplikate: gerade neu angelegte Posten auch als Basis prüfen.
    const importedInThisRun: VendorRow[] = []

    for (let i = 0; i < validRows.length; i++) {
      const r = validRows[i]
      const dup = findDuplicate(r, [...existingVendors, ...importedInThisRun])
      try {
        if (dup) {
          if (dupMode === 'skip') {
            report.skipped++
          } else {
            // exact-Match: aktualisieren; name-only: auch aktualisieren (Nutzer hat gewählt)
            const body = buildVendorWrite(r, categories, dup.vendor)
            await updateAsync({ id: dup.vendor.id, body })
            report.updated++
          }
        } else {
          const body = buildVendorWrite(r, categories)
          const created = await createAsync(body)
          // Neu angelegten Posten für Intra-Import-Duplikat-Prüfung merken.
          if (created) importedInThisRun.push(created)
          report.imported++
        }
      } catch (e: unknown) {
        const msg = e instanceof Error ? e.message : 'Unbekannter Fehler'
        report.errors.push({ row: r.rawIndex + 2, name: r.name, reasons: [msg] })
        report.skipped++
      }
      setProgress({ done: i + 1, total: validRows.length })
    }

    // Fehlerhafte Zeilen aus der ursprünglichen Menge ergänzen
    rows.filter(r => r.errors.length > 0).forEach(r => {
      report.skipped++
      report.errors.push({ row: r.rawIndex + 2, name: r.name || '(leer)', reasons: r.errors })
    })

    setResult(report)
    setStep('done')
  }, [dupMode, existingVendors, categories, createAsync, updateAsync])

  const title = step === 'upload' ? 'CSV importieren' : step === 'mapping' ? 'Spalten zuordnen' : step === 'importing' ? 'Importiert...' : 'Import abgeschlossen'

  return (
    <div
      style={OVERLAY}
      // Backdrop-Klick sperren wenn Import läuft - verhindert stilles Schließen mit laufendem Batch.
      onClick={e => e.target === e.currentTarget && step !== 'importing' && onClose()}
    >
      <div style={MODAL}>
        {/* Header */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <h2 style={{ margin: 0, fontSize: 17, color: 'var(--color-text-primary)' }}>{title}</h2>
          <button type="button"
            onClick={() => step !== 'importing' && onClose()}
            disabled={step === 'importing'}
            aria-label={step === 'importing' ? 'Bitte warten - Import läuft' : 'Schließen'}
            title={step === 'importing' ? 'Import läuft - bitte warten' : 'Schließen'}
            style={{ background: 'none', border: 'none', cursor: step === 'importing' ? 'not-allowed' : 'pointer', color: 'var(--color-text-muted)', padding: 4, opacity: step === 'importing' ? 0.4 : 1 }}>
            <X size={18} />
          </button>
        </div>

        {step === 'upload' && <UploadStep onParsed={handleParsed} />}

        {step === 'mapping' && csv && (
          <MappingStep
            csv={csv} mapping={mapping} setMapping={setMapping}
            categories={categories} existingVendors={existingVendors}
            dupMode={dupMode} setDupMode={setDupMode}
            onBack={() => setStep('upload')}
            onImport={runImport}
          />
        )}

        {step === 'importing' && progress && (
          <div style={{ padding: '1.5rem 0', textAlign: 'center' }}>
            <div style={{ fontSize: 14, color: 'var(--color-text-secondary)', marginBottom: 12 }}>
              {progress.done} von {progress.total} Zeilen importiert...
            </div>
            <div style={{ height: 6, background: 'var(--color-border)', borderRadius: 3, overflow: 'hidden' }}>
              <div style={{ height: '100%', background: 'var(--color-primary-500)', width: `${(progress.done / progress.total) * 100}%`, transition: 'width 0.1s' }} />
            </div>
          </div>
        )}

        {step === 'done' && result && (
          <div>
            <div style={{ display: 'flex', gap: 24, marginBottom: 16, flexWrap: 'wrap' }}>
              <div style={{ textAlign: 'center' }}>
                <div style={{ fontSize: 28, fontWeight: 700, color: 'var(--color-success)' }}>{result.imported}</div>
                <div style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>neu importiert</div>
              </div>
              {result.updated > 0 && (
                <div style={{ textAlign: 'center' }}>
                  <div style={{ fontSize: 28, fontWeight: 700, color: 'var(--color-accent-text)' }}>{result.updated}</div>
                  <div style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>aktualisiert</div>
                </div>
              )}
              {result.skipped > 0 && (
                <div style={{ textAlign: 'center' }}>
                  <div style={{ fontSize: 28, fontWeight: 700, color: 'var(--color-text-muted)' }}>{result.skipped}</div>
                  <div style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>übersprungen</div>
                </div>
              )}
            </div>

            {result.errors.length > 0 && (
              <div style={{ marginBottom: 16 }}>
                <div style={SECTION_LABEL}>Übersprungene Zeilen</div>
                <div style={{ marginTop: 6, maxHeight: 160, overflow: 'auto', fontSize: 12 }}>
                  {result.errors.map((e, i) => (
                    <div key={i} style={{ padding: '4px 0', borderTop: i > 0 ? '1px solid var(--color-border)' : undefined }}>
                      <strong>Zeile {e.row} - {e.name}:</strong>{' '}
                      <span style={{ color: 'var(--color-text-muted)' }}>{e.reasons.join('; ')}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
              <Btn variant="secondary" onClick={() => { setStep('upload'); setCsv(null); setMapping({}); setResult(null) }}>Weiteren Import</Btn>
              <Btn onClick={onClose}>Fertig</Btn>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
