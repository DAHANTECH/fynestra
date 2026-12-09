import { useEffect, useState } from 'react'
import { AlertTriangle, CheckCircle2, ExternalLink } from 'lucide-react'
import { DateiAblage } from '@/components/ui/DateiAblage'
import {
  eingangText,
  ProtokollAbgelehnt,
  useProtokollStandQuery,
  useProtokollUpload,
  type ProtokollPeriode,
  type ProtokollStand,
} from '@/lib/api/ustvaProtokoll'

// Übertragungsprotokoll des Zeitraums: Stand anzeigen, PDF ablegen, "Übernehmen". FYNESTRA liest
// das Protokoll, gleicht es mit der Sollfassung ab und legt es im Drive-Monatsordner ab. Genutzt
// im UVA-Tab und auf der Steuerpaket-Seite (deshalb geteilte Komponente, kein Modul-Import).
export function ProtokollUpload({ periode }: { periode: ProtokollPeriode | null }) {
  const stand = useProtokollStandQuery(periode)
  const upload = useProtokollUpload()
  const [datei, setDatei] = useState<File | null>(null)
  const [fehler, setFehler] = useState<string | null>(null)
  const { reset } = upload

  useEffect(() => {
    setDatei(null)
    setFehler(null)
    reset()
  }, [periode?.year, periode?.kind, periode?.index, reset])

  if (!periode) return null

  function übernehmen() {
    if (!periode || !datei) return
    setFehler(null)
    upload.mutate({ periode, datei }, { onSuccess: () => setDatei(null) })
  }

  const abgelehnt = upload.error instanceof ProtokollAbgelehnt ? upload.error : null
  const sonstigerFehler = upload.error && !abgelehnt ? upload.error.message : null

  return (
    <section className="flex flex-col gap-3 pt-4" style={{ borderTop: '1px solid var(--color-border)' }}>
      <div className="flex flex-col gap-1">
        <span className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
          Übertragungsprotokoll
        </span>
        <StandZeile stand={stand.data} laden={stand.isLoading} />
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div className="flex-1 min-w-[240px]">
          <DateiAblage
            label="Protokoll aus Mein ELSTER hierher ziehen oder klicken"
            hinweis="PDF, höchstens 20 MB"
            datei={datei}
            disabled={upload.isPending}
            onDatei={(neu) => { setDatei(neu); setFehler(null); upload.reset() }}
            onFehler={setFehler}
          />
        </div>
        <button
          type="button"
          onClick={übernehmen}
          disabled={!datei || upload.isPending}
          className="h-9 px-4 rounded-[var(--radius-sm)] text-sm font-semibold"
          style={{
            border: '1px solid var(--color-border)',
            background: 'var(--color-text-primary)',
            color: 'var(--color-surface)',
            cursor: !datei || upload.isPending ? 'not-allowed' : 'pointer',
            opacity: !datei || upload.isPending ? 0.5 : 1,
          }}
        >
          {upload.isPending ? 'Wird übernommen …' : 'Übernehmen'}
        </button>
      </div>

      {fehler && <Meldung ton="warnung">{fehler}</Meldung>}
      {sonstigerFehler && <Meldung ton="warnung">{sonstigerFehler}</Meldung>}
      {upload.data && (
        <Meldung ton="ok">
          {upload.data.status === 'bereits übernommen'
            ? 'Dieses Protokoll ist bereits übernommen; nichts wurde geändert.'
            : upload.data.status === 'link folgt'
              ? 'Übernommen. Drive synchronisiert die Datei noch; der Link folgt beim nächsten Aufruf.'
              : 'Übernommen: Protokoll liegt im Drive-Ordner, Frist und Paket stehen auf eingereicht.'}
        </Meldung>
      )}
      {abgelehnt && (
        <div className="flex flex-col gap-2">
          <Meldung ton="warnung">{abgelehnt.message}</Meldung>
          {abgelehnt.abweichungen.length > 0 && (
            <div style={{ overflowX: 'auto' }}>
              <table className="text-sm" style={{ borderCollapse: 'collapse', minWidth: 360 }}>
                <thead>
                  <tr style={{ borderBottom: '1px solid var(--color-border)', color: 'var(--color-text-muted)' }}>
                    <th className="text-left py-1 pr-6 font-semibold">Feld</th>
                    <th className="text-right py-1 pr-6 font-semibold">Soll (FYNESTRA)</th>
                    <th className="text-right py-1 font-semibold">Ist (Protokoll)</th>
                  </tr>
                </thead>
                <tbody>
                  {abgelehnt.abweichungen.map((a) => (
                    <tr key={a.feld} style={{ borderBottom: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}>
                      <td className="py-1 pr-6">{a.feld}</td>
                      <td className="py-1 pr-6 text-right" style={{ fontVariantNumeric: 'tabular-nums' }}>{a.soll ?? 'fehlt'}</td>
                      <td className="py-1 text-right" style={{ fontVariantNumeric: 'tabular-nums' }}>{a.ist ?? 'fehlt'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </section>
  )
}

function StandZeile({ stand, laden }: { stand: ProtokollStand | undefined; laden: boolean }) {
  const text = { color: 'var(--color-text-muted)' }
  if (laden) return <span className="text-xs" style={text}>Stand wird geladen …</span>
  if (!stand || stand.status === 'fehlt') {
    return <span className="text-xs" style={text}>Für diesen Zeitraum ist noch kein Protokoll übernommen.</span>
  }
  return (
    <span className="text-xs flex flex-wrap items-center gap-x-2" style={text}>
      <span>Transferticket {stand.transferticket}</span>
      <span>· Eingang {eingangText(stand.eingang_server_at)}</span>
      {stand.drive_link ? (
        <a
          href={stand.drive_link}
          target="_blank"
          rel="noreferrer"
          className="inline-flex items-center gap-1"
          style={{ color: 'var(--color-text-primary)' }}
        >
          · In Drive öffnen <ExternalLink size={12} />
        </a>
      ) : (
        <span>· Drive-Link folgt</span>
      )}
    </span>
  )
}

function Meldung({ ton, children }: { ton: 'ok' | 'warnung'; children: React.ReactNode }) {
  const Icon = ton === 'ok' ? CheckCircle2 : AlertTriangle
  return (
    <div className="flex items-start gap-2 text-sm" style={{ color: 'var(--color-text-primary)' }}>
      <Icon size={16} className="mt-0.5 shrink-0"
        style={{ color: ton === 'ok' ? 'var(--color-success)' : 'var(--color-warning)' }} />
      <span>{children}</span>
    </div>
  )
}
