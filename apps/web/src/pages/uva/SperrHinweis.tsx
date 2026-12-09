import { Link } from 'react-router-dom'
import { AlertTriangle, ArrowRight, RefreshCw } from 'lucide-react'
import { sperrHandlungen } from './sperrHandlung'
import type { SperrLage } from './uvaExport'

/**
 * Sichtbare Meldung, warum die ELSTER-Datei einer offenen Periode gesperrt ist: je Grund der
 * Paketsperre der Satz aus dem Backend, was zu tun ist, und ein Knopf zur Arbeitsseite mit
 * Periodenfilter, sofern es in FYNESTRA eine gibt.
 */
export function SperrHinweis({
  zeitraum,
  periodeLabel,
  grund,
  sperre,
  onErneutPruefen,
}: {
  zeitraum: string
  periodeLabel: string
  grund: string
  sperre: SperrLage
  onErneutPruefen: () => void
}) {
  const handlungen = sperre.zustand === 'geladen' ? sperrHandlungen(sperre.befund.gruende, zeitraum) : []

  return (
    <section
      aria-label="ELSTER-Datei gesperrt"
      className="p-4 flex flex-col gap-3 min-w-0"
      style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
    >
      <div className="flex items-start gap-2">
        <AlertTriangle size={18} className="mt-0.5 shrink-0" style={{ color: 'var(--color-warning)' }} />
        <div className="min-w-0">
          <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
            ELSTER-Datei für {periodeLabel} gesperrt
          </h2>
          <p className="text-sm mt-1" style={{ color: 'var(--color-text-muted)' }}>{grund}</p>
        </div>
      </div>

      {handlungen.length > 0 && (
        <ol className="flex flex-col" style={{ borderTop: '1px solid var(--color-border)' }}>
          {handlungen.map((h, i) => (
            <li
              key={i}
              className="py-3 flex flex-col md:flex-row md:items-start gap-3"
              style={{ borderBottom: '1px solid var(--color-border)' }}
            >
              <div className="min-w-0 flex-1">
                <p className="text-sm font-medium break-words" style={{ color: 'var(--color-text-primary)' }}>{h.text}</p>
                <p className="text-sm mt-1" style={{ color: 'var(--color-text-muted)' }}>{h.todo}</p>
              </div>
              {h.knopf && (
                <Link
                  to={h.knopf.pfad}
                  className="inline-flex items-center gap-1.5 h-9 px-3 shrink-0 self-start rounded-[var(--radius-sm)] text-sm font-semibold"
                  style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', textDecoration: 'none' }}
                >
                  {h.knopf.label}
                  <ArrowRight size={15} />
                </Link>
              )}
            </li>
          ))}
        </ol>
      )}

      {/* Nach dem Beheben auf einer anderen Seite oder nach einem Fehler: Sperre neu prüfen. */}
      {sperre.zustand !== 'lädt' && (
        <button
          type="button"
          onClick={onErneutPruefen}
          className="inline-flex items-center gap-2 h-9 px-3 self-start rounded-[var(--radius-sm)] text-sm font-semibold"
          style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
        >
          <RefreshCw size={15} />
          Erneut prüfen
        </button>
      )}
    </section>
  )
}
