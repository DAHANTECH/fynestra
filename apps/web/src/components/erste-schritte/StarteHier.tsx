import { useEffect, useState, type CSSProperties } from 'react'
import { appStorage } from '@/lib/storage'
import { Link } from 'react-router-dom'
import { CheckCircle2, Circle } from 'lucide-react'
import { useModulAktiv } from '@/app/modules/useModulZustand'
import { useErsteSchritte, type ErsteSchritteStatus } from '@/lib/api/ersteSchritte'

const schlüssel = 'fynestra.starteHier.'
const knopf: CSSProperties = {
  border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', padding: '6px 12px',
  background: 'var(--color-surface)', color: 'var(--color-text-primary)',
}

function pflichtschritte(status: ErsteSchritteStatus, sicherung: boolean) {
  return [status.firmenprofil, status.bankumsaetze > 0, status.ausgabebelege > 0,
    status.rechnungen > 0 || status.kunden > 0, status.fixkosten > 0, sicherung]
}

export function startseitenSichtbarkeit(
  status: ErsteSchritteStatus | undefined,
  speicher: { ausgeblendet: boolean; aktiv: boolean; sicherung: boolean },
  lädt = false,
  fehler = false,
) {
  const leer = !!status && status.bankumsaetze === 0 && status.ausgabebelege === 0
  const sichtbar = !!status && !lädt && !fehler && !speicher.ausgeblendet
    && !pflichtschritte(status, speicher.sicherung).every(Boolean) && (leer || speicher.aktiv)
  return { sichtbar, aktivieren: sichtbar && leer && !speicher.aktiv }
}

function gespeichert(name: string) {
  try { return appStorage.getItem(schlüssel + name) === '1' } catch { return false }
}

function speichern(name: string, wert: boolean) {
  try {
    if (wert) appStorage.setItem(schlüssel + name, '1')
    else appStorage.removeItem(schlüssel + name)
  } catch { /* Die Checkliste bleibt auch ohne Browserspeicher nutzbar. */ }
}

export function StarteHier({ startseite = false }: { startseite?: boolean }) {
  const { data, isPending, isError } = useErsteSchritte()
  const fahrtenAktiv = useModulAktiv('fahrten')
  const [speicher, setSpeicher] = useState(() => ({
    ausgeblendet: gespeichert('ausgeblendet'), aktiv: gespeichert('aktiv'), sicherung: gespeichert('sicherung'),
  }))
  const sichtbarkeit = startseitenSichtbarkeit(data, speicher, isPending, isError)
  useEffect(() => {
    if (startseite && sichtbarkeit.aktivieren) {
      speichern('aktiv', true)
      setSpeicher(vorher => ({ ...vorher, aktiv: true }))
    }
  }, [startseite, sichtbarkeit.aktivieren])

  function ändern(name: keyof typeof speicher, wert: boolean) {
    speichern(name, wert)
    setSpeicher(vorher => ({ ...vorher, [name]: wert }))
  }

  if (startseite && !sichtbarkeit.sichtbar) return null

  const pflicht = data ? pflichtschritte(data, speicher.sicherung) : []
  const schritte = data ? [
    { titel: 'Firmenprofil anlegen', wozu: 'Damit deine Firmendaten für Rechnungen bereitstehen.', links: [['/settings', 'Zu den Einstellungen']], fertig: pflicht[0] },
    { titel: 'Bankumsätze importieren', wozu: 'Damit du Ein- und Ausgänge im Blick hast.', links: [['/import#bankumsaetze', 'Bankumsätze importieren']], fertig: pflicht[1] },
    { titel: 'Ausgabebelege importieren', wozu: 'Damit Betriebsausgaben und Vorsteuer erfasst sind.', links: [['/import#ausgabebelege', 'Ausgabebelege importieren']], fertig: pflicht[2] },
    { titel: 'Ausgangsrechnungen und Kunden', wozu: 'Damit du Rechnungen schreiben und Kunden wiederfinden kannst.', links: [['/rechnung-erstellen', 'Rechnung erstellen'], ['/import#kunden', 'Kunden importieren']], fertig: pflicht[3] },
    { titel: 'Fixkosten eintragen', wozu: 'Damit du deinen monatlichen Bedarf siehst.', links: [['/breakeven', 'Zu den Fixkosten']], fertig: pflicht[4] },
    ...(fahrtenAktiv ? [{ titel: 'Fahrten erfassen (optional)', wozu: 'Damit du betriebliche Fahrten nachvollziehen kannst.', links: [['/fahrten', 'Zu den Fahrten']], fertig: data.fahrten > 0 }] : []),
    { titel: 'Erste Sicherung herunterladen', wozu: 'Damit du deine Daten wiederherstellen kannst.', links: [['/settings?tab=backup', 'Sicherung herunterladen'], ['https://github.com/DAHANTECH/fynestra/blob/main/docs/DATENSICHERUNG.md', 'Anleitung zur Datensicherung']], fertig: speicher.sicherung, sicherung: true },
  ] : []

  const erledigt = pflicht.filter(Boolean).length
  const nächster = schritte.findIndex(schritt => !schritt.fertig)

  return <section className="mb-4 p-4 text-sm rounded-[var(--radius-card)]" aria-label="Starte hier"
    style={{ color: 'var(--color-text-primary)', background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}>
    <div className="flex flex-wrap items-start justify-between gap-3 mb-3">
      <div>
        <h2 className="text-base font-semibold">Starte hier</h2>
        <p style={{ color: 'var(--color-text-muted)' }}>So kommen deine Zahlen in FYNESTRA. Jeder Schritt hakt sich von selbst ab, sobald die Daten da sind.</p>
      </div>
      {startseite ? <button style={knopf} onClick={() => ändern('ausgeblendet', true)}>Ausblenden</button>
        : <button style={knopf} onClick={() => { ändern('ausgeblendet', false); ändern('aktiv', true) }}>Auf der Startseite wieder anzeigen</button>}
    </div>
    {isError ? <p role="alert">Der Einstiegsstatus konnte nicht geladen werden. Bitte versuche es später erneut.</p>
      : isPending || !data ? <p role="status">Einstiegsstatus wird geladen.</p>
        : <>
          <div className="flex items-center gap-3 mb-4">
            <div className="h-1.5 flex-1 rounded-full overflow-hidden" style={{ background: 'var(--color-border)' }}>
              <div className="h-full rounded-full" style={{ width: `${Math.round(100 * erledigt / pflicht.length)}%`, background: 'var(--color-cta-bg)' }} />
            </div>
            <p className="shrink-0" role="status" style={{ color: 'var(--color-text-secondary)' }}>{erledigt} von {pflicht.length} erledigt</p>
          </div>
          <ol className="grid gap-3 grid-cols-1 md:grid-cols-2 xl:grid-cols-3">
            {schritte.map((schritt, i) => {
              const aktuell = i === nächster
              return <li key={schritt.titel} className="flex gap-3 p-3 rounded-[var(--radius-md)]"
                style={{ border: `1px solid ${aktuell ? 'var(--color-cta-bg)' : 'var(--color-border)'}`, background: 'var(--color-surface-raised)', opacity: schritt.fertig ? 0.65 : 1 }}>
                <span className="shrink-0 mt-0.5" style={{ color: schritt.fertig ? 'var(--color-accent-text)' : 'var(--color-text-muted)' }}>
                  {schritt.fertig ? <CheckCircle2 size={18} role="img" aria-label={`${schritt.titel}: erledigt`} /> : <Circle size={18} role="img" aria-label={`${schritt.titel}: offen`} />}
                </span>
                <div className="flex flex-col gap-1 min-w-0">
                  <h3 className="font-medium">{i + 1}. {schritt.titel}</h3>
                  <p style={{ color: 'var(--color-text-muted)' }}>{schritt.wozu}</p>
                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1 mt-1">
                    {schritt.links.map(([ziel, text], j) => {
                      const stil: CSSProperties = aktuell && j === 0
                        ? { background: 'var(--color-cta-bg)', color: 'var(--color-cta-fg)', borderRadius: 'var(--radius-md)', padding: '4px 10px', fontWeight: 600, maxWidth: '100%' }
                        : { color: 'var(--color-accent-text)', textDecoration: 'underline' }
                      return ziel.startsWith('https:')
                        ? <a key={ziel} href={ziel} target="_blank" rel="noreferrer" style={stil}>{text}</a>
                        : <Link key={ziel} to={ziel} style={stil}>{text}</Link>
                    })}
                    {'sicherung' in schritt && <label className="flex items-center gap-1">
                      <input type="checkbox" checked={speicher.sicherung} onChange={event => ändern('sicherung', event.target.checked)} />erledigt
                    </label>}
                  </div>
                </div>
              </li>
            })}
          </ol>
        </>}
  </section>
}
