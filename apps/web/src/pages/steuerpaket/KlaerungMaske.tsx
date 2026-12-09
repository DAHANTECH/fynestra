import { useState, type CSSProperties } from 'react'
import { Check, ChevronRight, Pencil, Plus, Trash2, X } from 'lucide-react'
import {
  BELEGFAKT_TEXTFELDER, KLÄRUNG_STATUS, KLÄRUNG_TEXTFELDER,
  desMonats, geänderteFelder, klärungKurzinfo, kurzinfoText,
  useBelegfaktÄndern, useKlärungAnlegen, useKlärungLöschen, useKlärungenQuery, useKlärungÄndern,
  type Belegfakt, type Klärung, type KlärungStatus,
} from '@/lib/api/taxPackageKlaerung'

// Nutzerentscheidungen je Monat (Migration 102). Ein Punkt OFFEN mit Versandhindernis sperrt den
// Paketbau; die Regel wertet der Server aus (sperrt_versand), die Maske zeigt sie nur an.

const MONATE = ['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August', 'September',
  'Oktober', 'November', 'Dezember']

function knopf(opts: { primär?: boolean; aus?: boolean } = {}): CSSProperties {
  return {
    border: `1px solid ${opts.primär ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
    background: opts.primär ? 'var(--color-primary-500)' : 'var(--color-surface)',
    color: opts.primär ? 'var(--color-on-primary)' : 'var(--color-text-primary)',
    padding: '5px 10px', borderRadius: 6, fontSize: 12, fontWeight: 600, fontFamily: 'inherit',
    cursor: opts.aus ? 'not-allowed' : 'pointer', opacity: opts.aus ? 0.45 : 1,
    display: 'inline-flex', alignItems: 'center', gap: 5, whiteSpace: 'nowrap',
  }
}

const symbolKnopf: CSSProperties = {
  background: 'none', border: 'none', padding: 3, cursor: 'pointer',
  color: 'var(--color-text-muted)', display: 'inline-flex',
}

const eingabe: CSSProperties = {
  width: '100%', boxSizing: 'border-box', fontFamily: 'inherit', fontSize: 12, padding: '5px 7px',
  border: '1px solid var(--color-border)', borderRadius: 4, background: 'var(--color-surface)',
  color: 'var(--color-text-primary)',
}

const th: CSSProperties = {
  textAlign: 'left', fontSize: 10.5, fontWeight: 600, textTransform: 'uppercase',
  letterSpacing: '.04em', color: 'var(--color-text-muted)', padding: '6px 8px',
  borderBottom: '1px solid var(--color-border)', whiteSpace: 'nowrap',
}

const td: CSSProperties = {
  fontSize: 12, padding: '8px', borderBottom: '1px solid var(--color-border-subtle)',
  verticalAlign: 'top', color: 'var(--color-text-primary)', whiteSpace: 'pre-wrap',
}

function fehlerText(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}

export function KlärungKurzinfo({ year, month, aktiv, onUmschalten }: {
  year: number
  month: number
  aktiv: boolean
  onUmschalten: () => void
}) {
  const { data, isError } = useKlärungenQuery(year)
  const info = klärungKurzinfo(desMonats(data?.klärungen, month), desMonats(data?.belegfakten, month))
  return (
    <button
      type="button"
      onClick={onUmschalten}
      aria-expanded={aktiv}
      style={{
        marginTop: 8, width: '100%', display: 'flex', justifyContent: 'space-between',
        alignItems: 'center', gap: 6, background: 'none', border: 'none', padding: 0,
        cursor: 'pointer', fontFamily: 'inherit', fontSize: 11.5, textAlign: 'left',
        fontWeight: info.sperrend > 0 ? 600 : 400,
        color: info.sperrend > 0 ? 'var(--color-danger)' : 'var(--color-text-muted)',
      }}
    >
      <span>{isError ? 'Klärungsbedarf: nicht geladen' : kurzinfoText(info)}</span>
      <ChevronRight size={12} style={{ flexShrink: 0, transform: aktiv ? 'rotate(90deg)' : undefined }} />
    </button>
  )
}

interface Entwurf {
  punkt: string
  sachverhalt: string
  nächster_schritt: string
  status_zusatz: string
  entschieden_am: string | null
}

interface NeuEntwurf {
  punkt: string
  status: KlärungStatus
  versandhindernis: boolean
  sachverhalt: string
  nächster_schritt: string
}

const LEER_NEU: NeuEntwurf = { punkt: '', status: 'OFFEN', versandhindernis: true, sachverhalt: '', nächster_schritt: '' }

export function KlärungMaske({ year, month, onSchließen }: {
  year: number
  month: number
  onSchließen: () => void
}) {
  const { data, isLoading, error } = useKlärungenQuery(year)
  const anlegen = useKlärungAnlegen(year)
  const ändern = useKlärungÄndern(year)
  const löschen = useKlärungLöschen(year)
  const [fehler, setFehler] = useState<string | null>(null)
  const [bearbeitet, setBearbeitet] = useState<string | null>(null)
  const [entwurf, setEntwurf] = useState<Entwurf | null>(null)
  const [neu, setNeu] = useState<NeuEntwurf | null>(null)
  const [belegfaktenOffen, setBelegfaktenOffen] = useState(false)

  const klärungen = desMonats(data?.klärungen, month)
  const belegfakten = desMonats(data?.belegfakten, month)
  const info = klärungKurzinfo(klärungen, belegfakten)
  const beschäftigt = anlegen.isPending || ändern.isPending || löschen.isPending
  const rückmeldung = { onError: (e: unknown) => setFehler(fehlerText(e)), onSuccess: () => setFehler(null) }

  const änderungSenden = (k: Klärung, änderung: Parameters<typeof ändern.mutate>[0]['änderung']) =>
    ändern.mutate({ id: k.id, änderung }, rückmeldung)

  const bearbeitungStarten = (k: Klärung) => {
    setBearbeitet(k.id)
    setEntwurf({
      punkt: k.punkt, sachverhalt: k.sachverhalt, nächster_schritt: k.nächster_schritt,
      status_zusatz: k.status_zusatz, entschieden_am: k.entschieden_am,
    })
  }

  const bearbeitungSpeichern = (k: Klärung) => {
    if (!entwurf) return
    const änderung = geänderteFelder(k, entwurf, [...KLÄRUNG_TEXTFELDER, 'entschieden_am'])
    if (Object.keys(änderung).length === 0) { setBearbeitet(null); return }
    ändern.mutate({ id: k.id, änderung }, {
      onError: (e: unknown) => setFehler(fehlerText(e)),
      onSuccess: () => { setFehler(null); setBearbeitet(null); setEntwurf(null) },
    })
  }

  const neuSpeichern = () => {
    if (!neu) return
    anlegen.mutate({ period_year: year, period_index: month, ...neu }, {
      onError: (e: unknown) => setFehler(fehlerText(e)),
      onSuccess: () => { setFehler(null); setNeu(null) },
    })
  }

  return (
    <section style={{ marginTop: 16, paddingTop: 16, borderTop: '1px solid var(--color-border)' }}>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 12, flexWrap: 'wrap', marginBottom: 4 }}>
        <h3 style={{ margin: 0, fontSize: 14, fontWeight: 600, color: 'var(--color-text-primary)' }}>
          Klärungsbedarf {MONATE[month - 1]} {year}
        </h3>
        <span style={{ fontSize: 12, color: info.sperrend > 0 ? 'var(--color-danger)' : 'var(--color-text-muted)' }}>
          {kurzinfoText(info)}
        </span>
        <span style={{ flex: 1 }} />
        <button type="button" style={knopf({ aus: neu !== null })} disabled={neu !== null}
          onClick={() => setNeu({ ...LEER_NEU })}>
          <Plus size={13} /> Punkt hinzufügen
        </button>
        <button type="button" style={symbolKnopf} onClick={onSchließen} aria-label="Klärungsbedarf schließen">
          <X size={15} />
        </button>
      </div>
      <p style={{ margin: '0 0 10px', fontSize: 11.5, color: 'var(--color-text-muted)' }}>
        Ein offener Punkt mit Versandhindernis sperrt den Paketbau dieses Monats. Jede Änderung wird protokolliert.
      </p>
      {fehler && <p role="alert" style={{ margin: '0 0 10px', fontSize: 12, color: 'var(--color-danger)' }}>{fehler}</p>}
      {isLoading && <p style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>Lade Klärungsbedarf …</p>}
      {error && <p style={{ fontSize: 12, color: 'var(--color-danger)' }}>Klärungsbedarf nicht geladen: {fehlerText(error)}</p>}

      {!isLoading && !error && (
        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 760 }}>
            <thead>
              <tr>
                <th style={{ ...th, width: '18%' }}>Punkt</th>
                <th style={{ ...th, width: 150 }}>Status</th>
                <th style={{ ...th, width: 110 }}>Versandhindernis</th>
                <th style={th}>Sachverhalt</th>
                <th style={th}>Nächster Schritt</th>
                <th style={{ ...th, width: 56 }} aria-label="Aktionen" />
              </tr>
            </thead>
            <tbody>
              {klärungen.length === 0 && neu === null && (
                <tr><td colSpan={6} style={{ ...td, color: 'var(--color-text-muted)' }}>
                  Für diesen Monat sind keine Klärungspunkte erfasst.
                </td></tr>
              )}
              {klärungen.map(k => bearbeitet === k.id && entwurf ? (
                <tr key={k.id}>
                  <td style={td}>
                    <input style={eingabe} value={entwurf.punkt} aria-label="Punkt"
                      onChange={e => setEntwurf({ ...entwurf, punkt: e.target.value })} />
                  </td>
                  <td style={td}>
                    <span style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>entschieden am</span>
                    <input type="date" style={eingabe} value={entwurf.entschieden_am ?? ''} aria-label="Entschieden am"
                      onChange={e => setEntwurf({ ...entwurf, entschieden_am: e.target.value || null })} />
                    <span style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>Zusatz</span>
                    <input style={eingabe} value={entwurf.status_zusatz} aria-label="Statuszusatz"
                      onChange={e => setEntwurf({ ...entwurf, status_zusatz: e.target.value })} />
                  </td>
                  <td style={td} />
                  <td style={td}>
                    <textarea style={{ ...eingabe, minHeight: 72 }} value={entwurf.sachverhalt} aria-label="Sachverhalt"
                      onChange={e => setEntwurf({ ...entwurf, sachverhalt: e.target.value })} />
                  </td>
                  <td style={td}>
                    <textarea style={{ ...eingabe, minHeight: 72 }} value={entwurf.nächster_schritt} aria-label="Nächster Schritt"
                      onChange={e => setEntwurf({ ...entwurf, nächster_schritt: e.target.value })} />
                  </td>
                  <td style={{ ...td, whiteSpace: 'nowrap' }}>
                    <button type="button" style={symbolKnopf} disabled={beschäftigt} aria-label="Speichern"
                      onClick={() => bearbeitungSpeichern(k)}><Check size={15} /></button>
                    <button type="button" style={symbolKnopf} aria-label="Abbrechen"
                      onClick={() => { setBearbeitet(null); setEntwurf(null) }}><X size={15} /></button>
                  </td>
                </tr>
              ) : (
                <tr key={k.id}>
                  <td style={{ ...td, fontWeight: 600 }}>{k.punkt}</td>
                  <td style={td}>
                    <select style={eingabe} value={k.status} disabled={beschäftigt} aria-label={`Status ${k.punkt}`}
                      onChange={e => änderungSenden(k, { status: e.target.value as KlärungStatus })}>
                      {KLÄRUNG_STATUS.map(s => <option key={s} value={s}>{s}</option>)}
                    </select>
                    {k.status_text !== k.status && (
                      <div style={{ marginTop: 4, fontSize: 11, color: 'var(--color-text-muted)' }}>{k.status_text}</div>
                    )}
                  </td>
                  <td style={td}>
                    <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12,
                      color: k.sperrt_versand ? 'var(--color-danger)' : 'var(--color-text-muted)',
                      fontWeight: k.sperrt_versand ? 600 : 400 }}>
                      <input type="checkbox" checked={k.versandhindernis} disabled={beschäftigt || k.status !== 'OFFEN'}
                        onChange={e => änderungSenden(k, { versandhindernis: e.target.checked })} />
                      {k.sperrt_versand ? 'sperrt' : k.status === 'OFFEN' ? 'nein' : 'nur bei OFFEN'}
                    </label>
                  </td>
                  <td style={td}>{k.sachverhalt}</td>
                  <td style={td}>{k.nächster_schritt}</td>
                  <td style={{ ...td, whiteSpace: 'nowrap' }}>
                    <button type="button" style={symbolKnopf} disabled={beschäftigt || bearbeitet !== null}
                      aria-label={`${k.punkt} bearbeiten`} onClick={() => bearbeitungStarten(k)}><Pencil size={14} /></button>
                    <button type="button" style={symbolKnopf} disabled={beschäftigt}
                      aria-label={`${k.punkt} löschen`}
                      onClick={() => {
                        if (window.confirm(`Punkt "${k.punkt}" löschen? Er bleibt im Protokoll erhalten.`)) {
                          löschen.mutate(k.id, rückmeldung)
                        }
                      }}><Trash2 size={14} /></button>
                  </td>
                </tr>
              ))}
              {neu && (
                <tr>
                  <td style={td}>
                    <input style={eingabe} value={neu.punkt} placeholder="Punkt" aria-label="Neuer Punkt" autoFocus
                      onChange={e => setNeu({ ...neu, punkt: e.target.value })} />
                  </td>
                  <td style={td}>
                    <select style={eingabe} value={neu.status} aria-label="Status des neuen Punkts"
                      onChange={e => setNeu({ ...neu, status: e.target.value as KlärungStatus })}>
                      {KLÄRUNG_STATUS.map(s => <option key={s} value={s}>{s}</option>)}
                    </select>
                  </td>
                  <td style={td}>
                    <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 12 }}>
                      <input type="checkbox" checked={neu.versandhindernis} disabled={neu.status !== 'OFFEN'}
                        onChange={e => setNeu({ ...neu, versandhindernis: e.target.checked })} />
                      sperrt
                    </label>
                  </td>
                  <td style={td}>
                    <textarea style={{ ...eingabe, minHeight: 60 }} value={neu.sachverhalt} aria-label="Sachverhalt des neuen Punkts"
                      onChange={e => setNeu({ ...neu, sachverhalt: e.target.value })} />
                  </td>
                  <td style={td}>
                    <textarea style={{ ...eingabe, minHeight: 60 }} value={neu.nächster_schritt} aria-label="Nächster Schritt des neuen Punkts"
                      onChange={e => setNeu({ ...neu, nächster_schritt: e.target.value })} />
                  </td>
                  <td style={{ ...td, whiteSpace: 'nowrap' }}>
                    <button type="button" style={symbolKnopf} disabled={beschäftigt || !neu.punkt.trim()}
                      aria-label="Neuen Punkt speichern" onClick={neuSpeichern}><Check size={15} /></button>
                    <button type="button" style={symbolKnopf} aria-label="Neuen Punkt verwerfen"
                      onClick={() => setNeu(null)}><X size={15} /></button>
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {belegfakten.length > 0 && (
        <div style={{ marginTop: 16 }}>
          <button type="button" onClick={() => setBelegfaktenOffen(!belegfaktenOffen)} aria-expanded={belegfaktenOffen}
            style={{ background: 'none', border: 'none', padding: 0, cursor: 'pointer', fontFamily: 'inherit',
              fontSize: 13, fontWeight: 600, color: 'var(--color-text-primary)', display: 'inline-flex',
              alignItems: 'center', gap: 6 }}>
            <ChevronRight size={13} style={{ transform: belegfaktenOffen ? 'rotate(90deg)' : undefined }} />
            Belegfakten ({belegfakten.length})
          </button>
          {belegfaktenOffen && <BelegfaktTabelle year={year} belegfakten={belegfakten} onFehler={setFehler} />}
        </div>
      )}
    </section>
  )
}

function BelegfaktTabelle({ year, belegfakten, onFehler }: {
  year: number
  belegfakten: Belegfakt[]
  onFehler: (f: string | null) => void
}) {
  const ändern = useBelegfaktÄndern(year)
  const [bearbeitet, setBearbeitet] = useState<string | null>(null)
  const [entwurf, setEntwurf] = useState<Pick<Belegfakt, 'einordnung' | 'steuerfreigabe' | 'prüfhinweis'> | null>(null)

  const speichern = (b: Belegfakt) => {
    if (!entwurf) return
    const änderung = geänderteFelder(b, entwurf, BELEGFAKT_TEXTFELDER)
    if (Object.keys(änderung).length === 0) { setBearbeitet(null); return }
    ändern.mutate({ id: b.id, änderung }, {
      onError: (e: unknown) => onFehler(fehlerText(e)),
      onSuccess: () => { onFehler(null); setBearbeitet(null); setEntwurf(null) },
    })
  }

  return (
    <div style={{ overflowX: 'auto', marginTop: 8 }}>
      <table style={{ width: '100%', borderCollapse: 'collapse', minWidth: 980 }}>
        <thead>
          <tr>
            <th style={th}>Datum</th>
            <th style={th}>Aussteller</th>
            <th style={th}>Rechnung</th>
            <th style={th}>Brutto</th>
            <th style={th}>Steuer</th>
            <th style={th}>Einordnung</th>
            <th style={th}>Steuerfreigabe</th>
            <th style={th}>Prüfhinweis</th>
            <th style={{ ...th, width: 56 }} aria-label="Aktionen" />
          </tr>
        </thead>
        <tbody>
          {belegfakten.map(b => {
            const inBearbeitung = bearbeitet === b.id && entwurf
            return (
              <tr key={b.id}>
                <td style={{ ...td, whiteSpace: 'nowrap' }}>{b.rechnungsdatum}</td>
                <td style={td}>{b.aussteller}</td>
                <td style={td}>
                  {b.rechnungsnummer}
                  <div style={{ fontSize: 10.5, color: 'var(--color-text-muted)' }}>{b.beleg_id}</div>
                </td>
                <td style={{ ...td, whiteSpace: 'nowrap' }}>{b.brutto} {b.währung}</td>
                <td style={{ ...td, whiteSpace: 'nowrap' }}>{b.steuer_im_dokument ?? '-'} {b.steuer_im_dokument ? b.steuerwährung : ''}</td>
                {inBearbeitung ? (
                  <>
                    {BELEGFAKT_TEXTFELDER.map(f => (
                      <td key={f} style={td}>
                        <textarea style={{ ...eingabe, minHeight: 56 }} value={entwurf[f]} aria-label={f}
                          onChange={e => setEntwurf({ ...entwurf, [f]: e.target.value })} />
                      </td>
                    ))}
                    <td style={{ ...td, whiteSpace: 'nowrap' }}>
                      <button type="button" style={symbolKnopf} disabled={ändern.isPending} aria-label="Speichern"
                        onClick={() => speichern(b)}><Check size={15} /></button>
                      <button type="button" style={symbolKnopf} aria-label="Abbrechen"
                        onClick={() => { setBearbeitet(null); setEntwurf(null) }}><X size={15} /></button>
                    </td>
                  </>
                ) : (
                  <>
                    <td style={td}>{b.einordnung}</td>
                    <td style={td}>{b.steuerfreigabe}</td>
                    <td style={td}>{b.prüfhinweis}</td>
                    <td style={td}>
                      <button type="button" style={symbolKnopf} disabled={bearbeitet !== null}
                        aria-label={`Belegfakt ${b.rechnungsnummer ?? b.beleg_id} bearbeiten`}
                        onClick={() => {
                          setBearbeitet(b.id)
                          setEntwurf({ einordnung: b.einordnung, steuerfreigabe: b.steuerfreigabe, prüfhinweis: b.prüfhinweis })
                        }}><Pencil size={14} /></button>
                    </td>
                  </>
                )}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
