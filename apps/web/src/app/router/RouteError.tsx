import { useRouteError } from 'react-router-dom'

// Route-Fehlergrenze: faengt Render-Fehler der Seiten - insbesondere fehlgeschlagene
// dynamische Imports (lazy()), die nach einem Server-Neustart/Update auftreten
// ("Failed to fetch dynamically imported module"). Statt der Roh-Meldung von React Router
// eine verstaendliche Karte mit "Neu laden" (holt den aktuellen Chunk).
export function RouteError() {
  const error = useRouteError()
  const msg = error instanceof Error ? error.message : String(error ?? 'Unbekannter Fehler')
  const istChunkFehler = /dynamically imported module|Importing a module script failed|Failed to fetch|ChunkLoadError/i.test(msg)

  return (
    <div style={{ padding: '32px 4px', maxWidth: 560 }}>
      <div style={{ fontSize: 15, fontWeight: 600, color: 'var(--color-text-primary)', marginBottom: 8 }}>
        {istChunkFehler ? 'Diese Ansicht konnte nicht geladen werden' : 'Es ist ein Fehler aufgetreten'}
      </div>
      <div style={{ fontSize: 13, color: 'var(--color-text-muted)', marginBottom: 18, lineHeight: 1.55 }}>
        {istChunkFehler
          ? 'Das Modul wurde nicht gefunden - das passiert meist direkt nach einem Update des Servers. Ein Neuladen holt die aktuelle Version.'
          : 'Bitte die Seite neu laden. Bleibt der Fehler bestehen, liegt ein echter Programmfehler vor.'}
      </div>
      <button
        onClick={() => window.location.reload()}
        style={{
          fontSize: 13, fontWeight: 600, padding: '8px 16px', borderRadius: 6, cursor: 'pointer',
          color: 'var(--color-on-primary, #fff)', background: 'var(--color-primary-600)', border: 'none',
        }}
      >
        Neu laden
      </button>
      <details style={{ marginTop: 18 }}>
        <summary style={{ fontSize: 12, color: 'var(--color-text-placeholder)', cursor: 'pointer' }}>
          Technische Details
        </summary>
        <pre style={{
          fontSize: 11, color: 'var(--color-text-muted)', whiteSpace: 'pre-wrap', wordBreak: 'break-word',
          marginTop: 8, fontFamily: 'monospace',
        }}>{msg}</pre>
      </details>
    </div>
  )
}
