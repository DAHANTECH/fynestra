import { useRef, useState, type DragEvent } from 'react'
import { UploadCloud } from 'lucide-react'

// Ablagefeld für eine Datei (Ziehen oder Klick), nach dem Muster der Kontoauszug-Ablage im
// Belege-Modul. Prüft Typ und Größe; was gültig ist, geht an onDatei, sonst eine Meldung an onFehler.
export function DateiAblage({
  label,
  hinweis,
  datei,
  disabled = false,
  nurPdf = true,
  maxBytes = 20 * 1024 * 1024,
  onDatei,
  onFehler,
}: {
  label: string
  hinweis?: string
  datei: File | null
  disabled?: boolean
  nurPdf?: boolean
  maxBytes?: number
  onDatei: (datei: File) => void
  onFehler: (meldung: string) => void
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [ziehen, setZiehen] = useState(false)

  function annehmen(kandidat: File | undefined) {
    if (!kandidat) return
    if (nurPdf && kandidat.type !== 'application/pdf' && !kandidat.name.toLowerCase().endsWith('.pdf')) {
      onFehler('Nur PDF-Dateien werden angenommen.')
      return
    }
    if (kandidat.size > maxBytes) {
      onFehler(`Die Datei ist größer als ${Math.round(maxBytes / 1024 / 1024)} MB.`)
      return
    }
    onDatei(kandidat)
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault()
    setZiehen(false)
    if (!disabled) annehmen(event.dataTransfer.files?.[0])
  }

  return (
    <div
      role="button"
      tabIndex={disabled ? -1 : 0}
      aria-disabled={disabled}
      aria-label={label}
      onClick={() => !disabled && inputRef.current?.click()}
      onKeyDown={(event) => {
        if (!disabled && (event.key === 'Enter' || event.key === ' ')) {
          event.preventDefault()
          inputRef.current?.click()
        }
      }}
      onDragOver={(event) => {
        event.preventDefault()
        if (!disabled) setZiehen(true)
      }}
      onDragLeave={() => setZiehen(false)}
      onDrop={onDrop}
      className="flex items-center gap-3 px-4 py-3"
      style={{
        border: `1px solid ${ziehen ? 'var(--color-text-primary)' : 'var(--color-border)'}`,
        borderRadius: 'var(--radius-md)',
        background: 'var(--color-surface)',
        cursor: disabled ? 'not-allowed' : 'pointer',
        opacity: disabled ? 0.6 : 1,
      }}
    >
      <UploadCloud size={18} style={{ color: 'var(--color-text-muted)', flexShrink: 0 }} />
      <div className="flex flex-col min-w-0">
        <span className="text-sm font-medium" style={{ color: 'var(--color-text-primary)' }}>
          {datei ? datei.name : label}
        </span>
        {hinweis && (
          <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{hinweis}</span>
        )}
      </div>
      <input
        ref={inputRef}
        type="file"
        accept={nurPdf ? 'application/pdf,.pdf' : undefined}
        hidden
        onChange={(event) => {
          annehmen(event.target.files?.[0])
          event.target.value = ''
        }}
      />
    </div>
  )
}
