import { useState, type CSSProperties } from 'react'
import { PageContainer } from '@/components/layout/PageContainer'
import { MetricCard } from '@/components/ui/MetricCard'
import {
  useFahrten, useAbgleich, useTankPatch, useFahrtenImport, useBankKandidaten, useBankImport,
  type AbgleichZeile, type ImportArt, type TankPatch,
} from '@/lib/api/fahrten'
import { formatiere, pauschaleText, sichtbareTankungen, statusStil, vormonat } from './abgleichAnzeige'
import { fehlerText, kannUebernehmen, vorschauText } from './csvVorschau'
import fahrtenMuster from './fahrten_beispiel.csv?raw'
import tankMuster from './tankbuchungen_beispiel.csv?raw'

const feld: CSSProperties = { border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)',
  padding: '4px 8px', background: 'var(--color-surface)', color: 'var(--color-text-primary)', maxWidth: '100%' }
const zelle = 'px-3 py-2 text-left align-top'

function TankZeile({ zeile }: { zeile: AbgleichZeile }) {
  const t = zeile.tankbuchung
  const mutation = useTankPatch()
  const speichern = (patch: TankPatch) => mutation.mutate({ id: t.id, patch })
  return <tr style={{ borderBottom: '1px solid var(--color-border)' }}>
    <td className={zelle}>{t.datum}<br />{t.uhrzeit || 'Uhrzeit fehlt'}</td>
    <td className={zelle}><span className="break-words">{t.ort || 'Ort fehlt'}</span><br />{formatiere(t.betrag)} {t.waehrung}</td>
    <td className={zelle}>
      <span className="rounded px-2 py-1 text-xs" style={statusStil[zeile.status]}>{zeile.status}</span>
      <p className="mt-2 max-w-xs">{zeile.grund}</p>
      {zeile.fahrt && <p className="mt-1">{zeile.fahrt.start} → {zeile.fahrt.ziel}<br />Fenster: {zeile.fahrt.fenster}</p>}
      <p className="mt-1 text-xs">Seit letzter Tankung: {zeile.km_seit == null ? 'nicht ermittelbar' : `${formatiere(zeile.km_seit)} km`}</p>
    </td>
    <td className={zelle}>
      <div className="flex flex-col gap-2 min-w-48 max-w-xs">
        <label>Fahrtbezug<br /><select style={feld} value={t.klassifikation} disabled={mutation.isPending}
          onChange={e => speichern({ klassifikation: e.target.value as TankPatch['klassifikation'], erledigt: false })}>
          <option value="privat">Privat</option><option value="betrieblich">Betrieblich</option>
        </select></label>
        <label>Fahrt bestätigen<br /><select style={feld} value={zeile.bestaetigt ? t.bestaetigte_fahrt_id || '' : ''}
          disabled={mutation.isPending} onChange={e => speichern({ bestaetigte_fahrt_id: e.target.value || null, erledigt: false })}>
          <option value="">Keine Bestätigung</option>
          {zeile.kandidaten.map(f => <option key={f.id} value={f.id}>{f.datum} {f.abfahrt || '?'}: {f.start} → {f.ziel}</option>)}
        </select></label>
        <label className="flex items-center gap-2"><input type="checkbox" checked={!!t.erledigt}
          disabled={mutation.isPending || (t.klassifikation === 'betrieblich' && !zeile.bestaetigt)}
          onChange={e => speichern({ erledigt: e.target.checked })} />Erledigt</label>
        {mutation.isError && <p role="alert" style={{ color: 'var(--color-danger)' }}>{fehlerText(mutation.error)}</p>}
      </div>
    </td>
  </tr>
}

function CsvImport({ art }: { art: ImportArt }) {
  const [file, setFile] = useState<File>()
  const vorschau = useFahrtenImport(art, true)
  const importieren = useFahrtenImport(art, false)
  const laeuft = vorschau.isPending || importieren.isPending
  const ergebnis = importieren.data || vorschau.data
  const muster = art === 'fahrten' ? fahrtenMuster : tankMuster
  return <div className="flex flex-col gap-3 min-w-0">
    <h3 className="font-medium">{art === 'fahrten' ? 'Fahrtenbericht' : 'Tankbuchungen'}</h3>
    <label>CSV-Datei (UTF-8, höchstens 5 MB)<br /><input type="file" accept=".csv" disabled={laeuft}
      className="max-w-full" onChange={e => { setFile(e.target.files?.[0]); vorschau.reset(); importieren.reset() }} /></label>
    <a className="underline" download={`${art}_beispiel.csv`} href={`data:text/csv;charset=utf-8,${encodeURIComponent(muster)}`}>Musterdatei herunterladen</a>
    <div className="flex flex-wrap gap-2">
      <button style={feld} disabled={!file || laeuft} onClick={() => file && vorschau.mutate(file)}>Vorschau</button>
      <button style={feld} disabled={!file || !kannUebernehmen(vorschau.data, laeuft) || importieren.isSuccess}
        onClick={() => file && importieren.mutate(file)}>Übernehmen</button>
    </div>
    {(vorschau.isError || importieren.isError) && <p role="alert" style={{ color: 'var(--color-danger)' }}>{fehlerText(importieren.error || vorschau.error)}</p>}
    {ergebnis && <>
      <p role="status">{importieren.isSuccess ? 'Import abgeschlossen: ' : ''}{vorschauText(ergebnis)}</p>
      {ergebnis.warnungen.map(w => <p key={w} role="status">{w}</p>)}
      {ergebnis.zaehler.fehler > 0 && <p>Nur gültige neue Zeilen werden übernommen. Fehlerhafte Zeilen bleiben unverändert.</p>}
      <div className="overflow-auto max-h-64"><table className="w-full text-sm"><thead><tr>
        <th className={zelle}>Zeile</th><th className={zelle}>Status</th><th className={zelle}>Datum / Grund</th>
      </tr></thead><tbody>{ergebnis.zeilen.map(z => <tr key={z.zeile}>
        <td className={zelle}>{z.zeile}</td><td className={zelle}>{z.status}</td>
        <td className={zelle}>{z.grund || String(z.daten?.datum || '')}</td>
      </tr>)}</tbody></table></div>
    </>}
  </div>
}

function BankImport({ monat }: { monat: string }) {
  const [offen, setOffen] = useState(false)
  const [auswahl, setAuswahl] = useState<string[]>([])
  const kandidaten = useBankKandidaten(monat, offen)
  const mutation = useBankImport()
  return <div className="mt-5 flex flex-col gap-3">
    <button style={feld} className="self-start" onClick={() => setOffen(!offen)} aria-expanded={offen}>Tankungen aus Bankbewegungen übernehmen</button>
    {offen && <>
      {kandidaten.isLoading && <p role="status">Bankbewegungen werden geladen…</p>}
      {kandidaten.isError && <p role="alert">{fehlerText(kandidaten.error)}</p>}
      {kandidaten.data?.length === 0 && <p>Keine neuen Tankbuchungen im gewählten Monat erkannt.</p>}
      <div className="max-h-64 overflow-auto">{kandidaten.data?.map(k => <label key={k.bank_transaction_id} className="flex items-center gap-2 py-1">
        <input type="checkbox" checked={auswahl.includes(k.bank_transaction_id)} disabled={mutation.isPending}
          onChange={e => setAuswahl(ids => e.target.checked ? [...ids, k.bank_transaction_id] : ids.filter(id => id !== k.bank_transaction_id))} />
        {k.datum} {k.uhrzeit || 'Uhrzeit fehlt'} · {k.ort || 'Ort fehlt'} · {formatiere(k.betrag)} {k.waehrung}
      </label>)}</div>
      <button style={feld} className="self-start" disabled={!auswahl.length || auswahl.length > 500 || mutation.isPending}
        onClick={() => mutation.mutate(auswahl, { onSuccess: () => setAuswahl([]) })}>Auswahl übernehmen ({auswahl.length}/500)</button>
    </>}
    {mutation.isError && <p role="alert">{fehlerText(mutation.error)}</p>}
    {mutation.data && <p role="status">{mutation.data.neu} Tankbuchungen übernommen, {mutation.data.dublette} bereits vorhanden.</p>}
  </div>
}

export default function FahrtenSeite() {
  const [monat, setMonat] = useState(vormonat)
  const [alle, setAlle] = useState(false)
  const fahrten = useFahrten(monat)
  const abgleich = useAbgleich(monat)
  const p = fahrten.data?.pauschale
  return <PageContainer title="Fahrten und Tankbelege">
    <div className="flex flex-col gap-6" style={{ color: 'var(--color-text-primary)' }}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-xl font-semibold">Fahrten und Tankbelege</h1>
        <label>Monat <input type="month" value={monat} style={feld} onChange={e => { if (/^\d{4}-(0[1-9]|1[0-2])$/.test(e.target.value)) setMonat(e.target.value) }} /></label>
      </div>
      <p>Tankungen sind bei Kilometerpauschale privat und werden nicht als Ausgabe gebucht.</p>
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
        <MetricCard title="Betriebliche Kilometer" value={formatiere(p?.km)} />
        <MetricCard title="Kilometerpauschale" value={pauschaleText(p)} subtitle={p ? `${formatiere(p.satz)} EUR/km` : undefined} />
        <MetricCard title="Tankungen gesamt" value={abgleich.data?.zeilen.length ?? 'nicht geladen'} />
        <MetricCard title="Davon ungeklärt" value={abgleich.data?.ungeklaert ?? 'nicht geladen'} />
      </div>
      <section>
        <div className="flex flex-wrap justify-between gap-3 mb-3"><h2 className="font-semibold">{alle ? 'Alle Tankungen' : 'Ungeklärte Tankungen'}</h2>
          <label><input type="checkbox" checked={alle} onChange={e => setAlle(e.target.checked)} /> Alle Tankungen</label></div>
        {abgleich.isLoading && <p role="status">Abgleich wird geladen…</p>}
        {abgleich.isError && <p role="alert">{fehlerText(abgleich.error)}</p>}
        {abgleich.data && <>
          {!sichtbareTankungen(abgleich.data.zeilen, alle).length && <p>{abgleich.data.zeilen.length ? 'Keine ungeklärten Tankungen.' : 'Keine Tankbuchungen erfasst.'}</p>}
          <div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr>
            {['Datum / Uhrzeit', 'Ort / Betrag', 'Abgleich / Fahrt', 'Bearbeitung'].map(s => <th key={s} className={zelle}>{s}</th>)}
          </tr></thead><tbody>{sichtbareTankungen(abgleich.data.zeilen, alle).map(z => <TankZeile key={z.tankbuchung.id} zeile={z} />)}</tbody></table></div>
        </>}
      </section>
      <section><h2 className="font-semibold mb-3">Fahrten des Monats</h2>
        {fahrten.isLoading && <p role="status">Fahrten werden geladen…</p>}
        {fahrten.isError && <p role="alert">{fehlerText(fahrten.error)}</p>}
        {fahrten.data && <>
          {!fahrten.data.fahrten.length && <p>Keine Fahrten erfasst.</p>}
          <div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr>
            {['Datum / Zeit', 'Strecke', 'Kilometer', 'Zweck', 'Betrieblich'].map(s => <th key={s} className={zelle}>{s}</th>)}
          </tr></thead><tbody>{fahrten.data.fahrten.map(f => <tr key={f.id} style={{ borderBottom: '1px solid var(--color-border)' }}>
            <td className={zelle}>{f.datum}<br />{f.abfahrt || '?'} bis {f.ankunft || '?'}</td>
            <td className={zelle}>{f.start} → {f.ziel}</td><td className={zelle}>{formatiere(f.km)}</td>
            <td className={zelle}>{f.zweck}</td><td className={zelle}>{f.betrieblich ? 'Ja' : 'Nein'}</td>
          </tr>)}</tbody><tfoot><tr><th colSpan={2} className={zelle}>Erfasste Kilometer gesamt</th>
            <td className={zelle}>{fahrten.data.fahrten.length ? formatiere(fahrten.data.km_gesamt) : 'nicht erfasst'}</td></tr></tfoot></table></div>
        </>}
      </section>
      <section style={{ borderTop: '1px solid var(--color-border)', paddingTop: 16 }}><h2 className="font-semibold mb-3">Import</h2>
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6"><CsvImport art="fahrten" /><CsvImport art="tankbuchungen" /></div>
        <BankImport key={monat} monat={monat} />
      </section>
    </div>
  </PageContainer>
}
