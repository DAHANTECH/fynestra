// Inline-Edit-Komponenten für die Ausgaben-Tabelle.
// InlineNumberCell: click-to-edit für numerische Felder (Preis, Geschäftsanteil).
// InlineSelectCell: kompaktes Select, das sofort bei Änderung speichert.
import { useState, useRef, useEffect } from 'react'

const INPUT_STYLE: React.CSSProperties = {
  fontFamily: 'inherit',
  fontSize: 13,
  color: 'var(--color-text-primary)',
  background: 'var(--color-surface)',
  border: '1px solid var(--color-primary-500)',
  borderRadius: 'var(--radius-sm)',
  padding: '1px 5px',
  outline: 'none',
}

// ----------------------------------------------------------------
// InlineNumberCell
// Zeigt displayText; bei Klick erscheint ein Number-Input mit editValue.
// Enter/Blur speichert, Escape verwirft. Bei Fehler: rote Border, kein Speichern.
// ----------------------------------------------------------------
interface InlineNumberCellProps {
  displayText: string
  editValue: number
  onSave: (newValue: number) => Promise<unknown>
  validate: (raw: string) => string | null  // null = ok, string = Fehlermeldung
  parse: (raw: string) => number
  inputWidth?: number
  inputStep?: string
  inputMin?: number
  inputMax?: number
  title?: string
  // Wenn gesetzt: zeigt diesen Text als Label über dem Input.
  // Verhindert Irrtümer wenn displayText und editValue unterschiedliche Zahlen zeigen
  // (z.B. Plan/Jahr = 240 € zeigt, aber editValue = price_netto = 20 €).
  editLabel?: string
}

type CellStatus = 'idle' | 'saving' | 'error'

export function InlineNumberCell({
  displayText, editValue, onSave, validate, parse,
  inputWidth = 90, inputStep, inputMin, inputMax, title, editLabel,
}: InlineNumberCellProps) {
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  const [status, setStatus] = useState<CellStatus>('idle')
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (editing) inputRef.current?.select()
  }, [editing])

  function startEdit() {
    setDraft(String(editValue))
    setEditing(true)
    setErrorMsg(null)
    setStatus('idle')
  }

  async function commit() {
    const err = validate(draft)
    if (err) { setErrorMsg(err); setStatus('error'); return }
    const parsed = parse(draft)
    // Kein unnötiger Request wenn Wert gleich
    if (Math.abs(parsed - editValue) < 1e-9) { setEditing(false); return }
    setStatus('saving')
    try {
      await onSave(parsed)
      setEditing(false)
      setStatus('idle')
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : 'Speichern fehlgeschlagen.'
      setErrorMsg(msg)
      setStatus('error')
    }
  }

  function discard() {
    setEditing(false)
    setStatus('idle')
    setErrorMsg(null)
  }

  function handleKeyDown(e: React.KeyboardEvent) {
    if (e.key === 'Enter') { e.preventDefault(); commit() }
    if (e.key === 'Escape') { e.preventDefault(); discard() }
  }

  if (!editing) {
    return (
      <button
        type="button"
        onClick={startEdit}
        onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); startEdit() } }}
        title={title ?? 'Klicken zum Bearbeiten'}
        aria-label={title ?? 'Klicken zum Bearbeiten'}
        style={{
          background: 'none', border: 'none', cursor: 'pointer', fontFamily: 'inherit',
          fontSize: 'inherit', fontWeight: 'inherit', fontVariantNumeric: 'tabular-nums',
          borderRadius: 'var(--radius-sm)', padding: '2px 3px', margin: '-2px -3px',
          color: status === 'error' ? 'var(--color-danger)' : 'inherit',
          textAlign: 'left',
        }}
      >
        {displayText}
      </button>
    )
  }

  return (
    <div style={{ position: 'relative', display: 'inline-block' }}>
      {editLabel && (
        <div style={{ fontSize: 10, color: 'var(--color-text-muted)', marginBottom: 2, whiteSpace: 'nowrap' }}>
          {editLabel}
        </div>
      )}
      <input
        ref={inputRef}
        type="number"
        value={draft}
        disabled={status === 'saving'}
        onChange={e => { setDraft(e.target.value); setErrorMsg(null); setStatus('idle') }}
        onBlur={commit}
        onKeyDown={handleKeyDown}
        step={inputStep}
        min={inputMin}
        max={inputMax}
        style={{
          ...INPUT_STYLE,
          width: inputWidth,
          borderColor: status === 'error' ? 'var(--color-danger)' : 'var(--color-primary-500)',
          opacity: status === 'saving' ? 0.6 : 1,
        }}
      />
      {errorMsg && (
        <div style={{
          position: 'absolute', top: '100%', left: 0, zIndex: 20,
          background: 'var(--color-danger)', color: '#fff',
          fontSize: 11, borderRadius: 'var(--radius-sm)',
          padding: '2px 7px', marginTop: 2, whiteSpace: 'nowrap', pointerEvents: 'none',
        }}>
          {errorMsg}
        </div>
      )}
    </div>
  )
}

// ----------------------------------------------------------------
// InlineSelectCell
// Kompaktes Select das bei Änderung sofort speichert (kein extra Klick).
// renderDisplay: optional - zeigt dieses Element statt plain-text wenn kein Saving.
// ----------------------------------------------------------------
interface SelectOption {
  value: string
  label: string
}

interface InlineSelectCellProps {
  value: string
  options: SelectOption[]
  onSave: (newValue: string) => Promise<unknown>
  renderDisplay?: (value: string) => React.ReactNode
  selectWidth?: number
  title?: string
}

export function InlineSelectCell({
  value, options, onSave, renderDisplay, selectWidth = 120, title,
}: InlineSelectCellProps) {
  const [status, setStatus] = useState<CellStatus>('idle')

  async function handleChange(e: React.ChangeEvent<HTMLSelectElement>) {
    const newVal = e.target.value
    if (newVal === value) return
    setStatus('saving')
    try {
      await onSave(newVal)
      setStatus('idle')
    } catch {
      setStatus('error')
    }
  }

  if (renderDisplay && status !== 'saving') {
    // Badge-Modus: Badge als visueller Anker, unsichtbares Select darüber für Interaktion.
    // :focus-within auf dem Wrapper macht den Focus-Ring sichtbar (Accessibility).
    return (
      <div
        style={{ position: 'relative', display: 'inline-flex', alignItems: 'center' }}
        className="inline-badge-select"
      >
        <style>{`.inline-badge-select:focus-within { outline: 2px solid var(--color-primary-500); outline-offset: 2px; border-radius: 4px; }`}</style>
        {renderDisplay(value)}
        <select
          value={value}
          onChange={handleChange}
          title={title ?? 'Klicken zum Ändern'}
          aria-label={title ?? 'Wert ändern'}
          style={{
            position: 'absolute', inset: 0, width: '100%', height: '100%',
            opacity: 0, cursor: 'pointer',
          }}
        >
          {options.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
      </div>
    )
  }

  return (
    <select
      value={value}
      onChange={handleChange}
      disabled={status === 'saving'}
      title={title ?? 'Klicken zum Ändern'}
      style={{
        ...INPUT_STYLE,
        width: selectWidth,
        cursor: 'pointer',
        opacity: status === 'saving' ? 0.6 : 1,
        borderColor: status === 'error' ? 'var(--color-danger)' : 'var(--color-border)',
        padding: '2px 5px',
      }}
    >
      {options.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
    </select>
  )
}
