import { useMemo } from 'react'
import { PageContainer } from '@/components/layout/PageContainer'
import { useBelegpruefungFaelle } from '@/lib/api/belegpruefung'
import { statusReihenfolge } from './fallAnzeige'
import Arbeitsansicht from './Arbeitsansicht'

/**
 * Direkter Einstieg in die Arbeitsansicht statt einer Zwischenseite mit
 * Statistik-Tabelle zum Anklicken - der Nutzer landet sofort im Prüfen
 * (Fachregel: "direkt im Prüfen drin, das ist das, was man
 * braucht"). Die vorherige Tabellenansicht + Klick-zum-Öffnen-Fluss ist damit
 * entfallen, ebenso die reine Statistik-Kennzahlen-Zwischenseite - die
 * Kennzahlen stehen jetzt in der Kopfzeile der Arbeitsansicht.
 */
export default function BelegpruefungSeite() {
  const faelle = useBelegpruefungFaelle({})

  const sortiert = useMemo(
    () => [...(faelle.data ?? [])].sort(statusReihenfolge),
    [faelle.data],
  )

  return (
    // fullBleed: die frühere `max-w-none`-Klasse auf dem Kind-Element blieb
    // wirkungslos, weil PageContainers eigene Wurzel bereits auf 1200px begrenzt
    // war - die Arbeitsansicht wuchs dadurch nie mit der Browserbreite mit
    // (Fachregel).
    <PageContainer title="Belegprüfung" fullBleed>
      {faelle.isLoading && (
        <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>Wird geladen…</p>
      )}

      {faelle.isError && (
        <p className="text-sm" style={{ color: 'var(--color-danger)' }}>
          Die Fälle konnten nicht geladen werden: {(faelle.error as Error).message}
        </p>
      )}

      {faelle.data && sortiert.length === 0 && (
        <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>
          Keine Fälle vorhanden. Übernommen wird über
          {' '}<code>scripts/import_belegpruefung.py</code>.
        </p>
      )}

      {sortiert.length > 0 && (
        <Arbeitsansicht reihe={sortiert} startId={sortiert[0].id} />
      )}
    </PageContainer>
  )
}
