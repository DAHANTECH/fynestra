import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { periodLabel, uvaPeriodeAusSuche, zeitraumParams } from '@/lib/period'
import {
  useEinnahmenKlaerungQuery, useKlassifizierenMutation, useTaxRateOptionenQuery,
  type LueckeBeleg, type LueckeLage,
} from '@/lib/api/einnahmenKlaerung'
import { buildLueckeMeldung, formatiere, musterBetrag } from './luecke'

/**
 * Einnahmen-Klärung: welche Ausgangsumsätze noch keine steuerliche Behandlung tragen.
 *
 * Die Liste bleibt read-only. Für die bearbeitbaren Belege (nicht in den gegen Konto 240
 * abgestimmten Jahren 2023-2025) bietet die Lage-Spalte eine Einordnung an - das Backend
 * lehnt einen Schreibversuch auf ein abgestimmtes Jahr unabhängig von dieser UI hart ab
 * (`_lade_bearbeitbaren_beleg`, 409).
 */

/**
 * Einordnen-Zelle für einen bearbeitbaren Beleg: Button -> Kandidatenliste laden -> wählen
 * -> bestätigen. Für abgestimmte Jahre wird gar nicht erst geöffnet - kein Frontend-Zustand,
 * der eine harte Backend-Sperre nachbilden müsste.
 */
function EinordnenZelle({ beleg }: { beleg: LueckeBeleg }) {
  const [offen, setOffen] = useState(false)
  const [gewaehlt, setGewaehlt] = useState('')
  const { data: optionen, isLoading, isError } = useTaxRateOptionenQuery(beleg.id, offen)
  const mutation = useKlassifizierenMutation()

  if (beleg.fibu_abgestimmt) {
    return <span>abgestimmtes Jahr</span>
  }

  // ⛔ `schreibbar=false` trotz `fibu_abgestimmt=false` hat zwei verschiedene Ursachen mit
  // verschiedener Behebung (`sperrgrund`) - kein Einordnen-Element anbieten, das der
  // Schreibpfad ohnehin ablehnen würde, aber auch keinen Grund behaupten, der für die
  // Hälfte der Fälle sachlich falsch ist (Codex-Review 26.08.2026, Runde 3/6, P2).
  if (!beleg.schreibbar) {
    return (
      <span>
        {beleg.sperrgrund === 'at_herkunft'
          ? 'nicht hier klassifizierbar (AT-Herkunft, gehört in den AT-Ledger)'
          : 'nicht hier klassifizierbar (Warenherkunft noch nicht geklärt)'}
      </span>
    )
  }

  if (mutation.isSuccess) {
    return <span style={{ color: 'var(--status-active-fg)' }}>eingeordnet</span>
  }

  if (!offen) {
    return (
      <button
        type="button"
        onClick={() => setOffen(true)}
        style={{
          padding: '2px 8px', fontSize: 11, borderRadius: 'var(--radius-md)',
          border: '1px solid var(--color-border)', background: 'transparent',
          color: 'var(--color-text-primary)', cursor: 'pointer',
        }}
      >
        Einordnen
      </button>
    )
  }

  return (
    <div className="flex items-center gap-2">
      {isLoading && <span style={{ color: 'var(--color-text-muted)' }}>Optionen laden…</span>}
      {isError && <span style={{ color: 'var(--color-danger)' }}>Optionen nicht ladbar</span>}
      {/* ⛔ Ohne diesen Fall zeigte die Zelle ein Dropdown mit nur "wählen…" und einen
          dauerhaft deaktivierten Button, ohne zu sagen warum (adversarialer Review
          26.08.2026, P3) - kann vorkommen, wenn kein tax_rate am Beleg-Datum gültig ist. */}
      {optionen && optionen.length === 0 && (
        <span style={{ color: 'var(--color-text-muted)' }}>
          Keine gültige Steuerbehandlung für Land/Datum gefunden
        </span>
      )}
      {optionen && optionen.length > 0 && (
        <>
          <select
            value={gewaehlt}
            onChange={e => setGewaehlt(e.target.value)}
            style={{
              fontSize: 11, padding: '2px 4px', borderRadius: 'var(--radius-md)',
              border: '1px solid var(--color-border)', background: 'var(--color-surface)',
              color: 'var(--color-text-primary)',
            }}
          >
            <option value="">wählen…</option>
            {optionen.map(o => (
              <option key={o.id} value={o.id}>{o.label}</option>
            ))}
          </select>
          <button
            type="button"
            disabled={!gewaehlt || mutation.isPending}
            onClick={() => mutation.mutate({ belegId: beleg.id, taxRateId: gewaehlt })}
            style={{
              padding: '2px 8px', fontSize: 11, borderRadius: 'var(--radius-md)',
              border: '1px solid var(--color-border)',
              background: gewaehlt ? 'var(--color-primary-600)' : 'transparent',
              color: gewaehlt ? 'var(--color-on-primary, #fff)' : 'var(--color-text-muted)',
              cursor: gewaehlt && !mutation.isPending ? 'pointer' : 'default',
            }}
          >
            {mutation.isPending ? 'Speichert…' : 'Bestätigen'}
          </button>
        </>
      )}
      {mutation.isError && (
        <span style={{ color: 'var(--color-danger)' }}>
          {mutation.error instanceof Error ? mutation.error.message : 'Fehler'}
        </span>
      )}
    </div>
  )
}

const LAGEN: { wert: LueckeLage; label: string }[] = [
  { wert: 'alle', label: 'Alle' },
  { wert: 'bearbeitbar', label: 'Bearbeitbar' },
  { wert: 'nicht_schreibbar', label: 'Nicht klassifizierbar' },
  { wert: 'fibu_abgestimmt', label: 'Abgestimmte Jahre' },
]

/**
 * ⛔ `hinweis` trägt die Materialität. Sie kann zwei Teile haben: bekannte Nettobeträge und
 * die Bruttobeträge der Belege, von denen kein Netto bekannt ist. Beide in eine Zahl zu
 * werfen hiesse, einen Bruttobetrag als Netto auszugeben.
 */
function Kennzahl({ label, wert, hinweis }: { label: string; wert: string; hinweis?: string }) {
  return (
    <div style={{ minWidth: 150 }}>
      <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{label}</div>
      <div className="text-lg font-semibold" style={{ color: 'var(--color-text-primary)' }}>{wert}</div>
      {hinweis && (
        <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{hinweis}</div>
      )}
    </div>
  )
}

export default function Page() {
  const [lage, setLage] = useState<LueckeLage>('alle')
  // Vom UVA-Tab übergebener Zeitraum (?periode=): Liste und Kopfzahlen nur für dieses Fenster.
  const [searchParams] = useSearchParams()
  const zeitraum = uvaPeriodeAusSuche(searchParams)
  const fenster = zeitraum ? zeitraumParams(zeitraum) : null
  const { data, isLoading, isError, error } = useEinnahmenKlaerungQuery(lage, fenster ?? undefined)

  if (isLoading) {
    return (
      <div style={{ padding: 24, color: 'var(--color-text-muted)', fontSize: 13 }}>
        Ausgangslücke wird geladen...
      </div>
    )
  }
  if (isError || !data) {
    return (
      <div style={{ padding: 24, color: 'var(--color-danger)', fontSize: 13 }}>
        Ausgangslücke konnte nicht geladen werden:{' '}
        {error instanceof Error ? error.message : 'Unbekannter Fehler'}
      </div>
    )
  }

  const meldung = buildLueckeMeldung(data)
  // ⛔ Die Muster kommen fertig gerechnet aus dem Backend - siehe musterBetrag(). Diese Seite
  // bildet keine eigene Geldsumme.
  const muster = data.muster

  return (
    <div style={{ padding: 24 }}>
      <h1 className="text-xl font-semibold" style={{ color: 'var(--color-text-primary)', letterSpacing: '-.2px' }}>
        Einnahmen-Klärung
      </h1>
      <div className="text-xs mt-1" style={{ color: 'var(--color-text-muted)', maxWidth: 780, lineHeight: 1.6 }}>
        Ausgangsumsätze ohne steuerliche Behandlung - dieselben Belege, die die UStVA-Prüfung
        als offene Ausgangslücke führt. Bearbeitbare Belege lassen sich hier einordnen;
        abgestimmte Jahre (2023-2025) bleiben read-only.
      </div>
      {fenster && (
        <div className="text-xs mt-3 flex flex-wrap items-center gap-3" style={{ color: 'var(--color-text-primary)' }}>
          <span>
            Gefiltert auf{' '}
            <strong>
              {periodLabel({ scoped: true, year: fenster.year ?? null, quarter: fenster.quarter ?? null, month: fenster.month ?? null, von: null, bis: null })}
            </strong>
            , übergeben aus der USt-Voranmeldung.
          </span>
          <Link to="/einnahmen-klaerung" style={{ color: 'var(--color-primary-600)' }}>Alle Perioden zeigen</Link>
        </div>
      )}

      <div
        className="flex flex-wrap gap-8 mt-5 pb-5"
        style={{ borderBottom: '1px solid var(--color-border)' }}
      >
        <Kennzahl label="Offen gesamt" wert={String(data.gesamt.count)} hinweis={formatiere.gruppe(data.gesamt)} />
        <Kennzahl label="Bearbeitbar" wert={String(data.bearbeitbar.count)} hinweis={formatiere.gruppe(data.bearbeitbar)} />
        <Kennzahl label="Nicht klassifizierbar" wert={String(data.nicht_schreibbar.count)} hinweis={formatiere.gruppe(data.nicht_schreibbar)} />
        <Kennzahl label="Abgestimmte Jahre" wert={String(data.fibu_abgestimmt.count)} hinweis={formatiere.gruppe(data.fibu_abgestimmt)} />
        <Kennzahl label={`Vor ${data.regime_grenze}`} wert={String(data.historisch.count)} hinweis="keine offene Arbeit" />
      </div>

      <div className="mt-5" style={{ maxWidth: 900 }}>
        <div
          className="text-sm"
          style={{ color: meldung.alsGeklaert ? 'var(--status-active-fg)' : 'var(--color-text-secondary)', lineHeight: 1.6 }}
        >
          {meldung.zusammenfassung}
        </div>
        {meldung.zeilen.map(zeile => (
          <div
            key={zeile}
            className="text-xs mt-2"
            style={{ color: 'var(--status-paused-fg)', lineHeight: 1.6 }}
          >
            {zeile}
          </div>
        ))}
      </div>

      <div className="flex gap-2 mt-6 mb-2">
        {LAGEN.map(({ wert, label }) => (
          <button
            key={wert}
            type="button"
            onClick={() => setLage(wert)}
            style={{
              padding: '6px 12px',
              fontSize: 12,
              borderRadius: 'var(--radius-md)',
              border: '1px solid var(--color-border)',
              background: lage === wert ? 'var(--color-surface-2, #fbfaf9)' : 'transparent',
              color: lage === wert ? 'var(--color-text-primary)' : 'var(--color-text-muted)',
              cursor: 'pointer',
            }}
          >
            {label}
          </button>
        ))}
      </div>

      {muster.length > 0 && (
        <div className="mt-4 mb-5" style={{ maxWidth: 900 }}>
          {/* ⛔ Diese Summen beziehen sich auf die ANGEZEIGTE Auswahl, die Kennzahlen ganz
              oben auf den Gesamtbestand. Steht die Überschrift nicht dabei, liest man beide
              Blöcke als dieselbe Grundmenge und wundert sich über die Differenz. */}
          <div className="text-xs font-semibold mb-2" style={{ color: 'var(--color-text-primary)' }}>
            Nach Klärungsmuster{lage === 'alle' ? '' : ' (nur die angezeigte Auswahl)'}
          </div>
          {muster.map(zeile => (
            <div
              key={zeile.bucket}
              className="flex items-baseline justify-between py-1 text-xs"
              style={{ color: 'var(--color-text-secondary)' }}
            >
              <span>{zeile.label}</span>
              <span style={{ whiteSpace: 'nowrap', paddingLeft: 16 }}>
                {zeile.count} · {musterBetrag(zeile)}
              </span>
            </div>
          ))}
        </div>
      )}

      {data.belege.length === 0 ? (
        <div className="text-xs mt-4" style={{ color: 'var(--color-text-muted)' }}>
          In dieser Lage steht kein Beleg offen.
        </div>
      ) : (
        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--color-border)', color: 'var(--color-text-muted)' }}>
                <th style={{ textAlign: 'left', padding: '8px 12px 8px 0', fontWeight: 500 }}>Datum</th>
                <th style={{ textAlign: 'left', padding: '8px 12px 8px 0', fontWeight: 500 }}>Kunde</th>
                <th style={{ textAlign: 'left', padding: '8px 12px 8px 0', fontWeight: 500 }}>Land</th>
                <th style={{ textAlign: 'right', padding: '8px 12px 8px 0', fontWeight: 500 }}>Betrag</th>
                <th style={{ textAlign: 'right', padding: '8px 12px 8px 0', fontWeight: 500 }}>USt</th>
                <th style={{ textAlign: 'right', padding: '8px 12px 8px 0', fontWeight: 500 }}>Satz</th>
                <th style={{ textAlign: 'left', padding: '8px 12px 8px 0', fontWeight: 500 }}>Muster</th>
                <th style={{ textAlign: 'left', padding: '8px 0', fontWeight: 500 }}>Lage</th>
              </tr>
            </thead>
            <tbody>
              {data.belege.map(beleg => (
                <tr key={beleg.id} style={{ borderBottom: '1px solid var(--color-border)' }}>
                  <td style={{ padding: '8px 12px 8px 0', color: 'var(--color-text-secondary)', whiteSpace: 'nowrap' }}>
                    {beleg.datum ?? '-'}
                  </td>
                  <td style={{ padding: '8px 12px 8px 0', color: 'var(--color-text-primary)' }}>
                    {beleg.kunde ?? '-'}
                    {beleg.rechnungsnummer && (
                      <span style={{ color: 'var(--color-text-muted)' }}> · {beleg.rechnungsnummer}</span>
                    )}
                  </td>
                  <td style={{ padding: '8px 12px 8px 0', color: 'var(--color-text-secondary)' }}>
                    {beleg.land ?? '-'}
                    {/* ⛔ Weicht das Land am Beleg vom Kundenstamm ab, nach dem gruppiert
                        wurde, ist die Einordnung fraglich. Eine der beiden Angaben
                        stillschweigend zu bevorzugen wäre eine geratene Steuersemantik.
                        Ein fehlendes billing_land ist KEINE Abweichung (Land-Autoritäts-
                        Messung 26.08.2026) - land_abweichung feuert nur, wenn ein
                        beleg_land tatsächlich vorliegt, also ist es hier nie leer. */}
                    {beleg.land_abweichung && (
                      <span style={{ color: 'var(--status-paused-fg)' }}>
                        {' '}(Beleg: {beleg.beleg_land})
                      </span>
                    )}
                  </td>
                  <td style={{ padding: '8px 12px 8px 0', textAlign: 'right', color: 'var(--color-text-primary)', whiteSpace: 'nowrap' }}>
                    {formatiere.betrag(beleg)}
                  </td>
                  <td style={{ padding: '8px 12px 8px 0', textAlign: 'right', color: 'var(--color-text-secondary)', whiteSpace: 'nowrap' }}>
                    {formatiere.ust(beleg.ust)}
                  </td>
                  <td style={{ padding: '8px 12px 8px 0', textAlign: 'right', color: 'var(--color-text-secondary)', whiteSpace: 'nowrap' }}>
                    {formatiere.satz(beleg.satz)}
                  </td>
                  <td style={{ padding: '8px 12px 8px 0', color: 'var(--color-text-secondary)' }}>
                    {beleg.bucket_label}
                  </td>
                  <td style={{ padding: '8px 0', color: 'var(--color-text-muted)' }}>
                    <EinordnenZelle beleg={beleg} />
                    {beleg.zur_pruefung && (
                      <div style={{ fontSize: 11, marginTop: 2 }}>zur Prüfung markiert</div>
                    )}
                    {!beleg.in_sperre && (
                      <div style={{ fontSize: 11, marginTop: 2 }}>zählt nicht für die Paketsperre</div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
