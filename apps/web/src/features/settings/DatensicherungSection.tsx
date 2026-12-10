import { useEffect, useRef, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { ApiError, DEMO_MESSAGE, isDemo } from '@/lib/api/client'
import { einspielen, exportieren, sicherungsstatusKey, useSicherungsstatus, useVerwerfen, useVormerken, type Sicherungsbericht } from '@/lib/api/datensicherung'

export function passwortIstGueltig(passwort: string, wiederholung: string): boolean {
  return Array.from(passwort).length >= 12 && passwort === wiederholung
}

function zeitpunkt(wert?: string | null): string {
  return wert ? new Date(wert).toLocaleString('de-DE') : 'Nicht verfügbar'
}

export function SicherungsberichtAnzeige({ bericht }: { bericht: Sicherungsbericht }) {
  const kennzahlen = [
    ['Erstellt am', zeitpunkt(bericht.erstellt_am)], ['Umgebung', bericht.app_env],
    ['Schema-Version', bericht.schema_version], ['Anzahl Dateien', bericht.anzahl_dateien],
    ['Anzahl Tabellen', bericht.anzahl_tabellen], ['Zeilen gesamt', bericht.zeilen_hauptdatenbank],
  ]
  return <div className="flex flex-col gap-2 text-sm">
    <p className="font-semibold">Prüfergebnis: {bericht.ok ? 'ok' : 'Abweichungen'}</p>
    {bericht.abweichungen.length > 0 && <ul className="list-disc pl-5">{bericht.abweichungen.map((text, i) => <li key={i}>{text}</li>)}</ul>}
    {bericht.hinweise.length > 0 && <ul className="list-disc pl-5">{bericht.hinweise.map((text, i) => <li key={i}>{text}</li>)}</ul>}
    <dl className="grid grid-cols-2 gap-2">
      {kennzahlen.map(([label, wert]) => <div key={label} className="min-w-0">
        <dt className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{label}</dt>
        <dd className="break-words">{wert ?? 'Nicht verfügbar'}</dd>
      </div>)}
    </dl>
    {bericht.tabellen && <details>
      <summary className="cursor-pointer">Tabellenliste</summary>
      <table className="w-full text-xs mt-2">
        <thead><tr><th className="text-left">Name</th><th className="text-right">Zeilen</th></tr></thead>
        <tbody>{Object.entries(bericht.tabellen).map(([name, zeilen]) => <tr key={name}>
          <td className="break-all py-1">{name}</td><td className="text-right">{zeilen}</td>
        </tr>)}</tbody>
      </table>
    </details>}
  </div>
}

const feldStyle = { background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }
const knopfKlasse = 'px-3 py-1.5 rounded-md text-xs font-medium disabled:opacity-40'

export function DatensicherungSection({ onToast }: { onToast: (msg: string, type?: 'success' | 'error') => void }) {
  const toastRef = useRef(onToast)
  toastRef.current = onToast
  const qc = useQueryClient()
  const status = useSicherungsstatus()
  const vormerkung = useVormerken()
  const verwerfen = useVerwerfen()
  const [passwort, setPasswort] = useState('')
  const [wiederholung, setWiederholung] = useState('')
  const [eingangsPasswort, setEingangsPasswort] = useState('')
  const [datei, setDatei] = useState<File | null>(null)
  const [laufend, setLaufend] = useState<'export' | 'prüfung' | null>(null)
  const [bestaetigt, setBestaetigt] = useState(false)
  const [andereUmgebung, setAndereUmgebung] = useState(false)
  const sperre = useRef(false)
  const dateifeld = useRef<HTMLInputElement>(null)
  const bericht = status.data?.bericht
  const zustand = status.data?.zustand
  const busy = laufend !== null || vormerkung.isPending || verwerfen.isPending || status.isFetching

  useEffect(() => { setBestaetigt(false); setAndereUmgebung(false) }, [bericht])
  useEffect(() => {
    if (status.error) toastRef.current(status.error instanceof ApiError ? status.error.message : 'Sicherungsstatus konnte nicht geladen werden.', 'error')
  }, [status.error])

  const ausfuehren = async (aktion: () => Promise<void>) => {
    if (isDemo) { onToast(DEMO_MESSAGE, 'error'); return }
    if (sperre.current || busy) return
    sperre.current = true
    try { await aktion() } catch (error) {
      onToast(error instanceof ApiError ? error.message : 'Datensicherung fehlgeschlagen.', 'error')
    } finally { sperre.current = false; setLaufend(null) }
  }

  const herunterladen = () => ausfuehren(async () => {
    if (!passwortIstGueltig(passwort, wiederholung)) return
    setLaufend('export')
    try {
      const { blob, dateiname } = await exportieren(passwort)
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      try {
        link.href = url; link.download = dateiname
        document.body.appendChild(link)
        link.click()
      } finally {
        link.remove()
        setTimeout(() => URL.revokeObjectURL(url), 1000)
      }
      onToast('Sicherung zum Download bereitgestellt.')
    } finally { setPasswort(''); setWiederholung('') }
  })

  const pruefen = () => ausfuehren(async () => {
    if (!datei || !eingangsPasswort || zustand === 'vorgemerkt') return
    setLaufend('prüfung'); setBestaetigt(false); setAndereUmgebung(false)
    qc.setQueryData(sicherungsstatusKey, { zustand: 'keiner', fruehere_staende: status.data?.fruehere_staende ?? [] })
    try {
      const neuerBericht = await einspielen(datei, eingangsPasswort)
      qc.setQueryData(sicherungsstatusKey, { zustand: 'geprueft', bericht: neuerBericht, fruehere_staende: status.data?.fruehere_staende ?? [] })
      onToast('Prüfung abgeschlossen. Bitte den Bericht prüfen.')
    } finally {
      setEingangsPasswort('')
      // Auch fehlgeschlagene Uploads können den bisherigen Prüfstand ersetzt haben.
      await qc.invalidateQueries({ queryKey: sicherungsstatusKey })
    }
  })

  const verwerfenKlick = () => ausfuehren(async () => {
    await verwerfen.mutateAsync()
    setBestaetigt(false); setAndereUmgebung(false); setEingangsPasswort(''); setDatei(null)
    if (dateifeld.current) dateifeld.current.value = ''
    onToast('Wiederherstellung verworfen.')
  })

  return <div className="flex flex-col gap-4" style={{ maxWidth: 720 }}>
    <section className="flex flex-col gap-2">
      <h2 className="text-sm font-semibold">Sicherung herunterladen</h2>
      <p className="text-xs" style={{ color: 'var(--color-text-muted)' }}>Die Datei enthält alle Daten der App. Den Speicherort kannst du über die Download-Einstellungen deines Browsers frei wählen.</p>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <label className="flex flex-col gap-1 text-xs">Passwort (mindestens 12 Zeichen)
          <input type="password" autoComplete="new-password" aria-describedby="sicherung-passwort-hinweis" value={passwort} disabled={busy} onChange={e => setPasswort(e.target.value)} className="w-full px-2 py-1.5 rounded-md text-sm" style={feldStyle} />
        </label>
        <label className="flex flex-col gap-1 text-xs">Passwort wiederholen
          <input type="password" autoComplete="new-password" value={wiederholung} disabled={busy} onChange={e => setWiederholung(e.target.value)} className="w-full px-2 py-1.5 rounded-md text-sm" style={feldStyle} />
        </label>
      </div>
      <p id="sicherung-passwort-hinweis" className="text-xs font-medium">Ohne dieses Passwort lässt sich die Sicherung nicht mehr öffnen. Bewahre es im Passwortmanager auf.</p>
      <div><button type="button" className={knopfKlasse} style={feldStyle} disabled={busy || (!isDemo && !passwortIstGueltig(passwort, wiederholung))} onClick={herunterladen}>{laufend === 'export' ? 'Sicherung wird erstellt …' : 'Sicherung herunterladen'}</button></div>
    </section>

    <section className="flex flex-col gap-2 pt-4" style={{ borderTop: '1px solid var(--color-border)' }}>
      <h2 className="text-sm font-semibold">Sicherung einspielen</h2>
      {status.isLoading && <p className="text-sm">Sicherungsstatus wird geladen …</p>}
      {status.isError && <p role="alert" className="text-sm">Sicherungsstatus konnte nicht geladen werden. <button type="button" className={knopfKlasse} style={feldStyle} disabled={busy} onClick={() => void status.refetch()}>Erneut versuchen</button></p>}
      {zustand === 'vorgemerkt' && <p role="status" className="text-sm font-semibold">Wiederherstellung ist vorgemerkt und wird beim nächsten Start der App ausgeführt.</p>}
      {zustand === 'fehlgeschlagen' && <p role="alert" className="text-sm" style={{ color: 'var(--color-danger)' }}>{status.data?.fehler || 'Wiederherstellung fehlgeschlagen.'}</p>}
      <label className="flex flex-col gap-1 text-xs">Sicherungsdatei (.fbk)
        <input ref={dateifeld} type="file" accept=".fbk" disabled={busy || zustand === 'vorgemerkt'} onChange={e => setDatei(e.target.files?.[0] ?? null)} className="text-sm w-full" />
      </label>
      <label className="flex flex-col gap-1 text-xs">Passwort der Sicherung
        <input type="password" autoComplete="off" value={eingangsPasswort} disabled={busy || zustand === 'vorgemerkt'} onChange={e => setEingangsPasswort(e.target.value)} className="w-full px-2 py-1.5 rounded-md text-sm" style={feldStyle} />
      </label>
      <div><button type="button" className={knopfKlasse} style={feldStyle} disabled={busy || status.isError || zustand === 'vorgemerkt' || (!isDemo && (!datei || !eingangsPasswort))} onClick={pruefen}>{laufend === 'prüfung' ? 'Sicherung wird geprüft …' : 'Prüfen'}</button></div>
      {bericht && <SicherungsberichtAnzeige bericht={bericht} />}
      {bericht && !bericht.umgebung_passt && <div className="flex flex-col gap-2 text-sm">
        <p role="alert">Die Umgebung oder der Hauptdatenbankpfad stimmt nicht mit dieser App überein.</p>
        {zustand === 'geprueft' && bericht.ok && <label className="flex items-start gap-2"><input type="checkbox" checked={andereUmgebung} disabled={busy} onChange={e => setAndereUmgebung(e.target.checked)} />Trotzdem einspielen</label>}
      </div>}
      {zustand === 'geprueft' && bericht?.ok && <>
        <label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={bestaetigt} disabled={busy} onChange={e => setBestaetigt(e.target.checked)} />Ich habe die Kennzahlen geprüft. Die aktuellen Daten werden beim nächsten Start ersetzt; der bisherige Stand bleibt im Datenordner erhalten.</label>
        <div><button type="button" className={knopfKlasse} style={feldStyle} disabled={busy || status.isError || !bestaetigt || (!bericht.umgebung_passt && !andereUmgebung)} onClick={() => ausfuehren(async () => {
          if (!bestaetigt || (!bericht.umgebung_passt && !andereUmgebung)) return
          await vormerkung.mutateAsync(andereUmgebung)
          onToast('Wiederherstellung für den nächsten Start vorgemerkt.')
        })}>Für den nächsten Start vormerken</button></div>
      </>}
      {zustand && zustand !== 'keiner' && <div><button type="button" className={knopfKlasse} style={feldStyle} disabled={busy} onClick={verwerfenKlick}>{zustand === 'vorgemerkt' ? 'Vormerkung verwerfen' : 'Verwerfen'}</button></div>}
    </section>
    {!!status.data?.fruehere_staende.length && <section className="flex flex-col gap-2">
      <h2 className="text-sm font-semibold">Frühere Stände</h2>
      <ul className="text-xs flex flex-col gap-1">{status.data.fruehere_staende.map(stand => <li key={stand.name} className="break-words">{stand.name} · {zeitpunkt(stand.zeitpunkt)}</li>)}</ul>
    </section>}
  </div>
}
