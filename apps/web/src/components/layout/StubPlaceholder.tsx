interface StubPlaceholderProps {
  title: string
  subtitle?: string
  // Ehrlicher Hinweis (Option b): warum das Modul noch kein echtes Modul ist.
  note?: string
}

// Einheitlicher, ehrlicher Platzhalter fuer noch nicht migrierte/real
// tragfaehige Module. Taeuscht keine Reife vor - benennt den Ist-Zustand.
export function StubPlaceholder({ title, subtitle, note }: StubPlaceholderProps) {
  return (
    <div style={{ maxWidth: 800 }}>
      <h1 style={{
        fontSize: 20, fontWeight: 700,
        color: 'var(--color-text-primary)', marginBottom: 8,
      }}>
        {title}
      </h1>
      {subtitle && (
        <p style={{ fontSize: 14, color: 'var(--color-text-muted)', marginBottom: 24 }}>
          {subtitle}
        </p>
      )}
      <div style={{
        padding: '32px 24px',
        border: '1px dashed var(--color-border)',
        borderRadius: 'var(--radius-card)',
        textAlign: 'center',
        color: 'var(--color-text-muted)',
        fontSize: 13,
      }}>
        {note ?? 'Dieses Modul ist noch nicht migriert. Es existiert im alten HTML-Monolithen vollständig.'}
      </div>
    </div>
  )
}
