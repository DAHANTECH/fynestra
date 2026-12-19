import { useMemo, useRef, useState, type CSSProperties } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { Download, MapPin, Upload } from 'lucide-react'
import {
  importiereNachweise, ladeBrevoExport, useKundenansichtQuery,
  type KundenansichtFilter, type NachweisImport,
} from '@/lib/api/kundenansicht'
import {
  GRUNDLAGE_LABEL, GRUNDLAGE_REIHENFOLGE, STÄDTE, kartenPunkte, pixelJeKm, projiziere, prüfeUmkreis, punktRadius,
} from './kundenansichtLogik'

const KARTEN_BREITE = 420

const feld: CSSProperties = {
  height: 32, padding: '0 8px', borderRadius: 8, border: '1px solid var(--color-border)',
  background: 'var(--color-surface)', color: 'var(--color-text-primary)', fontSize: 13,
}
const karte: CSSProperties = {
  background: 'var(--color-surface)', border: '1px solid var(--color-border)', borderRadius: 12,
}
const nebenKnopf: CSSProperties = {
  ...feld, display: 'inline-flex', alignItems: 'center', gap: 6, cursor: 'pointer',
}

function Kennzahl({ titel, wert, hinweis }: { titel: string; wert: number; hinweis?: string }) {
  return (
    <div style={{ ...karte, padding: '8px 12px', minWidth: 0 }} title={hinweis}>
      <div style={{ fontSize: 11, color: 'var(--color-text-muted)', whiteSpace: 'nowrap' }}>{titel}</div>
      <div style={{ fontSize: 18, fontWeight: 750, fontVariantNumeric: 'tabular-nums' }}>{wert.toLocaleString('de-DE')}</div>
    </div>
  )
}

function herunterladen(blob: Blob, dateiname: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = dateiname
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

export default function Kundenansicht() {
  const queryClient = useQueryClient()
  const [filter, setFilter] = useState<KundenansichtFilter>({})
  const [zentrumLand, setZentrumLand] = useState<'DE' | 'AT' | 'CH'>('DE')
  const [zentrumPlz, setZentrumPlz] = useState('')
  const [radius, setRadius] = useState('')
  const [umkreisFehler, setUmkreisFehler] = useState<string | null>(null)
  const [meldung, setMeldung] = useState<string | null>(null)
  const [exportLäuft, setExportLäuft] = useState(false)
  const [importLäuft, setImportLäuft] = useState(false)
  const dateiRef = useRef<HTMLInputElement>(null)
  const query = useKundenansichtQuery(filter)
  const daten = query.data

  const punkte = useMemo(() => kartenPunkte(daten?.kunden ?? []), [daten])
  const höhe = projiziere(0, 0, KARTEN_BREITE).hoehe

  function umkreisAnwenden() {
    const fehler = prüfeUmkreis(zentrumLand, zentrumPlz, radius)
    setUmkreisFehler(fehler)
    if (fehler) return
    const r = Number(radius.replace(',', '.'))
    setFilter(f => (zentrumPlz.trim()
      ? { ...f, zentrumLand, zentrumPlz: zentrumPlz.trim(), radiusKm: r }
      : { ...f, zentrumLand: undefined, zentrumPlz: undefined, radiusKm: undefined }))
  }

  async function exportieren() {
    // Der Server bestimmt die Empfänger beim Klick neu; die Zähler kommen aus derselben Antwort
    // wie die Datei, nicht aus der angezeigten (möglicherweise älteren) Ansicht.
    setExportLäuft(true)
    setMeldung(null)
    try {
      const ergebnis = await ladeBrevoExport(filter)
      herunterladen(ergebnis.blob, 'brevo-empfaenger.csv')
      setMeldung(`${ergebnis.exportiert.toLocaleString('de-DE')} Kontakte exportiert; ${ergebnis.grundlageFehlt.toLocaleString('de-DE')} ohne belegte Grundlage nicht enthalten.`)
    } catch (fehler) {
      setMeldung(fehler instanceof Error ? fehler.message : 'Export fehlgeschlagen.')
    } finally {
      setExportLäuft(false)
    }
  }

  async function importieren(datei: File | undefined) {
    if (!datei) return
    setImportLäuft(true)
    setMeldung(null)
    try {
      const r: NachweisImport = await importiereNachweise(datei)
      setMeldung(`Nachweise: ${r.neu} neu, ${r.aktualisiert} aktualisiert, ${r.gleich_geblieben} unverändert`
        + (r.abgelehnt ? `, ${r.abgelehnt} Zeilen abgelehnt (${r.fehler.slice(0, 3).join(' ')}${r.abgelehnt > 3 ? ' …' : ''})` : '') + '.')
      await queryClient.invalidateQueries({ queryKey: ['kundenansicht'] })
    } catch (fehler) {
      setMeldung(fehler instanceof Error ? fehler.message : 'Import fehlgeschlagen.')
    } finally {
      setImportLäuft(false)
      if (dateiRef.current) dateiRef.current.value = ''
    }
  }

  const zentrumPunkt = daten?.zentrum ? projiziere(daten.zentrum.lat, daten.zentrum.lon, KARTEN_BREITE) : null

  return (
    <div style={{ display: 'grid', gap: 12, padding: '4px 0' }}>
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
        <select aria-label="Land" style={feld} value={filter.land ?? ''}
          onChange={e => setFilter(f => ({ ...f, land: e.target.value || undefined }))}>
          <option value="">Alle Länder</option>
          {(daten?.laender ?? []).map(l => <option key={l} value={l}>{l === 'UNBEKANNT' ? 'Ohne Land' : l}</option>)}
        </select>
        <select aria-label="Produkt" style={{ ...feld, maxWidth: 260 }} value={filter.produkt ?? ''}
          onChange={e => setFilter(f => ({ ...f, produkt: e.target.value || undefined }))}>
          <option value="">Alle Produkte</option>
          {(daten?.produkte ?? []).map(p => <option key={p} value={p}>{p}</option>)}
        </select>
        <form style={{ display: 'inline-flex', gap: 6, alignItems: 'center' }}
          onSubmit={e => { e.preventDefault(); umkreisAnwenden() }}>
          <MapPin size={15} style={{ color: 'var(--color-text-muted)' }} aria-hidden />
          <select aria-label="Land des Mittelpunkts" style={feld} value={zentrumLand}
            onChange={e => setZentrumLand(e.target.value as 'DE' | 'AT' | 'CH')}>
            <option value="DE">DE</option><option value="AT">AT</option><option value="CH">CH</option>
          </select>
          <input aria-label="PLZ des Mittelpunkts" placeholder="PLZ" inputMode="numeric" style={{ ...feld, width: 72 }}
            value={zentrumPlz} onChange={e => setZentrumPlz(e.target.value)} />
          <input aria-label="Radius in km" placeholder="km" inputMode="decimal" style={{ ...feld, width: 60 }}
            value={radius} onChange={e => setRadius(e.target.value)} />
          <button type="submit" style={nebenKnopf}>Umkreis</button>
        </form>
        <div style={{ flex: 1 }} />
        <input ref={dateiRef} type="file" accept=".csv,.txt" hidden onChange={e => importieren(e.target.files?.[0])} />
        <button type="button" style={{ ...nebenKnopf, border: 'none', background: 'transparent', color: 'var(--color-text-muted)' }}
          disabled={importLäuft} onClick={() => dateiRef.current?.click()}
          title="CSV mit den Spalten email;status;quelle;datum. Status: einwilligung oder widerspruch. Ohne Quelle und Datum wird nichts übernommen.">
          <Upload size={14} /> {importLäuft ? 'Importiere …' : 'Nachweise importieren'}
        </button>
        <button type="button" onClick={exportieren} disabled={exportLäuft || query.isLoading}
          title="Nur Kontakte mit nachgewiesener Einwilligung oder belegter Bestandskundenausnahme. Kein Upload zu Brevo, kein Versand."
          style={{ ...feld, display: 'inline-flex', alignItems: 'center', gap: 6, cursor: 'pointer', border: 'none',
            background: 'var(--color-primary-600)', color: 'var(--color-cta-fg)', fontWeight: 700 }}>
          <Download size={15} /> {exportLäuft ? 'Exportiere …' : 'Empfängerliste für Brevo'}
        </button>
      </div>

      {umkreisFehler && <div role="alert" style={{ fontSize: 12, color: 'var(--color-danger)' }}>{umkreisFehler}</div>}
      {meldung && <div role="status" style={{ fontSize: 12, color: 'var(--color-text-secondary, var(--color-text-muted))' }}>{meldung}</div>}
      {query.isError && <div role="alert" style={{ fontSize: 13, color: 'var(--color-danger)' }}>{(query.error as Error).message}</div>}

      {daten && (
        <>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: 8 }}>
            <Kennzahl titel="Kunden" wert={daten.gesamt} />
            <Kennzahl titel="B2B mit USt-IdNr" wert={daten.b2b_mit_ustidnr} hinweis="B2B heißt: formal gültige USt-IdNr vorhanden." />
            <Kennzahl titel="Exportbereit" wert={daten.exportbereit} hinweis="Kunden mit belegter Grundlage; die Datei enthält jede E-Mail-Adresse einmal." />
            {GRUNDLAGE_REIHENFOLGE.filter(g => g !== 'einwilligung' && g !== 'bestandskunde_7_3').map(g => (
              <Kennzahl key={g} titel={GRUNDLAGE_LABEL[g]} wert={daten.grundlagen[g] ?? 0} />
            ))}
            <Kennzahl titel="Ohne Kartenpunkt" wert={daten.ohne_koordinate} hinweis="Keine PLZ aus DE, AT oder CH in den lokalen Geodaten." />
          </div>

          {daten.grundlagen.bestandskunde_7_3 === 0 && (
            <div style={{ fontSize: 12, color: 'var(--color-text-muted)' }}
              title="Gleichartige Waren und der Hinweis auf das Widerspruchsrecht bei der Erhebung stehen in keiner Kundenquelle.">
              § 7 Abs. 3 UWG ist aus den Daten nicht belegbar; exportiert wird nur mit nachgewiesener Einwilligung ({daten.einwilligungsnachweise.toLocaleString('de-DE')} Nachweise, {daten.widersprüche.toLocaleString('de-DE')} Widersprüche).
            </div>
          )}

          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'flex-start' }}>
            <div style={{ ...karte, padding: 8, flex: '1 1 300px', maxWidth: KARTEN_BREITE }}>
              <svg viewBox={`0 0 ${KARTEN_BREITE} ${höhe}`} width="100%" role="img"
                aria-label={`Karte: ${daten.mit_koordinate} Kunden an ${punkte.length} Postleitzahlen`}>
                <rect x={0} y={0} width={KARTEN_BREITE} height={höhe} fill="var(--color-surface-muted, var(--color-surface))" />
                {STÄDTE.map(stadt => {
                  const { x, y } = projiziere(stadt.lat, stadt.lon, KARTEN_BREITE)
                  return (
                    <g key={stadt.name} aria-hidden>
                      <rect x={x - 1.5} y={y - 1.5} width={3} height={3} fill="var(--color-text-muted)" />
                      <text x={x + 4} y={y + 3} fontSize={9} fill="var(--color-text-muted)">{stadt.name}</text>
                    </g>
                  )
                })}
                {filter.radiusKm && zentrumPunkt && (
                  <circle cx={zentrumPunkt.x} cy={zentrumPunkt.y} r={filter.radiusKm * pixelJeKm(KARTEN_BREITE)}
                    fill="none" stroke="var(--color-primary-600)" strokeDasharray="4 3" />
                )}
                {punkte.map(p => {
                  const { x, y } = projiziere(p.lat, p.lon, KARTEN_BREITE)
                  return (
                    <circle key={p.schlüssel} cx={x} cy={y} r={punktRadius(p.anzahl)}
                      fill="var(--color-primary-600)" fillOpacity={0.55}>
                      <title>{`${p.land} ${p.plz}: ${p.anzahl} ${p.anzahl === 1 ? 'Kunde' : 'Kunden'}`}</title>
                    </circle>
                  )
                })}
              </svg>
              <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, fontSize: 11, color: 'var(--color-text-muted)', marginTop: 4 }}>
                <span>{daten.je_land.map(l => `${l.land === 'UNBEKANNT' ? 'ohne Land' : l.land} ${l.anzahl}`).join(' · ')}</span>
                <a href="https://www.geonames.org/" target="_blank" rel="noreferrer" style={{ color: 'inherit', whiteSpace: 'nowrap' }}>PLZ: GeoNames, CC BY 4.0</a>
              </div>
            </div>

            <div style={{ ...karte, overflow: 'auto', maxHeight: 520, flex: '999 1 420px', minWidth: 0 }}>
              <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12 }}>
                <thead style={{ position: 'sticky', top: 0, background: 'var(--color-surface)' }}>
                  <tr style={{ textAlign: 'left', color: 'var(--color-text-muted)' }}>
                    {['Name', 'PLZ', 'Ort', 'Land', 'USt-IdNr', 'Produkte', filter.radiusKm ? 'km' : null, 'Grundlage']
                      .filter(Boolean).map(h => <th key={h} style={{ padding: '6px 8px', fontWeight: 600 }}>{h}</th>)}
                  </tr>
                </thead>
                <tbody>
                  {daten.kunden.map(k => (
                    <tr key={k.id} style={{ borderTop: '1px solid var(--color-border)' }}>
                      <td style={{ padding: '5px 8px' }} title={k.email ?? undefined}>{k.name}</td>
                      <td style={{ padding: '5px 8px', fontVariantNumeric: 'tabular-nums' }}>{k.plz ?? '-'}</td>
                      <td style={{ padding: '5px 8px' }}>{k.ort ?? '-'}</td>
                      <td style={{ padding: '5px 8px' }}>{k.land ?? '-'}</td>
                      <td style={{ padding: '5px 8px' }}>{k.ust_idnr ? `${k.ust_idnr}${k.b2b ? '' : ' (ungültig)'}` : '-'}</td>
                      <td style={{ padding: '5px 8px', maxWidth: 220, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
                        title={k.produkte.join(', ')}>{k.produkte.join(', ') || '-'}</td>
                      {filter.radiusKm ? <td style={{ padding: '5px 8px', fontVariantNumeric: 'tabular-nums' }}>{k.entfernung_km?.toLocaleString('de-DE') ?? '-'}</td> : null}
                      <td style={{ padding: '5px 8px', whiteSpace: 'nowrap' }} title={k.grundlage_text}>{GRUNDLAGE_LABEL[k.grundlage]}</td>
                    </tr>
                  ))}
                  {daten.kunden.length === 0 && (
                    <tr><td colSpan={8} style={{ padding: 12, color: 'var(--color-text-muted)' }}>Keine Kunden für diese Auswahl.</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  )
}
