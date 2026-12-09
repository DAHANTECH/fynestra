import { useCallback, useEffect, useRef, useState } from 'react'
import { FileText, CheckCircle2, AlertTriangle, Upload } from 'lucide-react'
import { PageContainer } from '@/components/layout/PageContainer'
import {
  useClassificationQueue, useVendorDecision, uploadInvoice, voucherFileUrl, type QueueVendor,
} from '@/lib/api/classification'

const EU = new Set(['AT', 'BE', 'BG', 'HR', 'CY', 'CZ', 'DK', 'EE', 'FI', 'FR', 'GR', 'HU',
  'IE', 'IT', 'LV', 'LT', 'LU', 'MT', 'NL', 'PL', 'PT', 'RO', 'SK', 'SI', 'ES', 'SE'])

// Auswahlliste: gaengige auslaendische Lieferanten-Laender (kein DE - Inland laeuft ueber
// die "deutsche USt ausgewiesen?"-Frage). EU -> KZ 46/47, Drittland -> KZ 84/85.
const COUNTRIES: { code: string; label: string }[] = [
  { code: 'IE', label: 'Irland' }, { code: 'ES', label: 'Spanien' }, { code: 'FR', label: 'Frankreich' },
  { code: 'LU', label: 'Luxemburg' }, { code: 'NL', label: 'Niederlande' }, { code: 'PL', label: 'Polen' },
  { code: 'IT', label: 'Italien' }, { code: 'AT', label: 'Österreich' },
  { code: 'US', label: 'USA' }, { code: 'GB', label: 'Großbritannien' }, { code: 'CH', label: 'Schweiz' },
  { code: 'IL', label: 'Israel' }, { code: 'SG', label: 'Singapur' }, { code: 'AU', label: 'Australien' },
  { code: 'NZ', label: 'Neuseeland' }, { code: 'AE', label: 'VAE' }, { code: 'IN', label: 'Indien' },
  { code: 'BD', label: 'Bangladesch' }, { code: 'CA', label: 'Kanada' }, { code: 'JP', label: 'Japan' },
  { code: 'CN', label: 'China' },
]

function regionOf(land: string | null): 'EU' | 'Drittland' | 'DE' | 'unbekannt' {
  if (!land) return 'unbekannt'
  const v = land.toUpperCase()
  if (v === 'DE') return 'DE'
  if (EU.has(v)) return 'EU'
  return 'Drittland'
}
function kzLabel(land: string): string | null {
  const r = regionOf(land)
  if (r === 'EU') return '§13b EU · KZ 46/47'
  if (r === 'Drittland') return '§13b Drittland · KZ 84/85'
  return null
}
const eur = (n: number) =>
  new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(n)

type UstShown = 'ja' | 'nein' | null

export function ClassificationWorkspace() {
  const { data, isLoading, isError, error } = useClassificationQueue()
  const decide = useVendorDecision()

  const vendors = data?.open_vendors ?? []
  const [selectedIdx, setSelectedIdx] = useState(0)
  const current: QueueVendor | undefined = vendors[selectedIdx]

  const [ustShown, setUstShown] = useState<UstShown>(null)
  const [land, setLand] = useState('')
  const [bust, setBust] = useState(0)            // PDF-Reload nach Upload
  const [uploading, setUploading] = useState(false)
  const [uploadErr, setUploadErr] = useState<string | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const listRef = useRef<HTMLDivElement>(null)

  // Auswahl gueltig halten, wenn die Liste durch eine Entscheidung schrumpft. Der erledigte
  // Lieferant faellt raus, der naechste rueckt auf denselben Index - selectedIdx bleibt also
  // sinnvoll und wird nur am Ende geklemmt.
  useEffect(() => {
    const n = vendors.length
    if (n === 0) { if (selectedIdx !== 0) setSelectedIdx(0); return }
    if (selectedIdx > n - 1) setSelectedIdx(n - 1)
  }, [vendors.length])  // eslint-disable-line react-hooks/exhaustive-deps

  // Beim Wechsel des aktuellen Lieferanten alle Eingaben zuruecksetzen. Bewusst KEINE
  // §13b-Vorbelegung fuer unklare/Junk-Lieferanten - eine Entscheidung muss aktiv getroffen
  // werden (verhindert versehentliches Durchklicken). Nur ein bereits gesetztes Auslandsland
  // wird uebernommen (kam aus einer fruheren, kuratierten Zuordnung).
  useEffect(() => {
    if (!current) { setUstShown(null); setLand(''); setBust(0); setUploadErr(null); return }
    const r = regionOf(current.land)
    // Junk-Lieferanten NIE vorbelegen, auch wenn sie ein (stale/importiertes) Auslandsland
    // tragen - sonst koennte ein nicht identifizierbarer Sammelposten per Enter/Klick sofort
    // als §13b klassifiziert werden (genau der Fehlklick, den dieser Slice verhindern soll).
    if (!current.junk && (r === 'EU' || r === 'Drittland')) { setUstShown('nein'); setLand(current.land!.toUpperCase()) }
    else { setUstShown(null); setLand('') }
    setBust(0); setUploadErr(null)
  }, [current?.vendor_id])  // eslint-disable-line react-hooks/exhaustive-deps

  // Ausgewaehlte Zeile in den sichtbaren Bereich scrollen (Pfeiltasten-Navigation).
  useEffect(() => {
    const el = listRef.current?.querySelector('[data-selected="true"]') as HTMLElement | null
    el?.scrollIntoView({ block: 'nearest' })
  }, [selectedIdx, vendors.length])

  const region = ustShown === 'nein' && land ? regionOf(land) : 'unbekannt'
  const isForeign = ustShown === 'nein' && (region === 'EU' || region === 'Drittland')
  const canSubmit = ustShown === 'ja' || isForeign

  const submitPrimary = useCallback(() => {
    if (!current || decide.isPending) return
    if (ustShown === 'ja') {
      // Inland (deutsche USt ausgewiesen) -> kein §13b, zur manuellen Klaerung markieren.
      decide.mutate({ vendor_id: current.vendor_id, action: 'review' })
    } else if (ustShown === 'nein' && (regionOf(land) === 'EU' || regionOf(land) === 'Drittland')) {
      decide.mutate({ vendor_id: current.vendor_id, action: 'classify', land })
    }
  }, [current, decide, ustShown, land])

  // Tastatur: Hoch/Runter (bzw. Links/Rechts) navigiert die Liste, Enter loest die
  // Primaeraktion aus - aber nur wenn eine gueltige Entscheidung vorliegt (canSubmit).
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      const t = e.target as HTMLElement | null
      const tag = t?.tagName
      const typing = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || !!t?.isContentEditable
      const n = vendors.length
      if (n === 0) return
      if (e.key === 'ArrowDown' || e.key === 'ArrowRight') {
        if (typing) return
        e.preventDefault(); setSelectedIdx((i) => Math.min(i + 1, n - 1))
      } else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') {
        if (typing) return
        e.preventDefault(); setSelectedIdx((i) => Math.max(i - 1, 0))
      } else if (e.key === 'Enter') {
        if (tag === 'BUTTON') return  // fokussierter Button: native onClick uebernimmt
        e.preventDefault(); submitPrimary()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [vendors.length, submitPrimary])

  async function onUpload(extId: string, file: File | undefined) {
    if (!file) return
    setUploading(true); setUploadErr(null)
    try {
      await uploadInvoice(extId, file)
      setBust((b) => b + 1)   // iframe laedt die jetzt lokale Datei neu
    } catch (e) {
      setUploadErr((e as Error).message)
    } finally {
      setUploading(false)
      if (fileRef.current) fileRef.current.value = ''
    }
  }

  const total = data?.total_belege ?? 0
  const resolved = data?.resolved_belege ?? 0
  const pct = total ? Math.round((100 * resolved) / total) : 0

  return (
    <>
      {isLoading && <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>Lade Warteschlange…</p>}
      {isError && <p className="text-sm" style={{ color: 'var(--color-danger)' }}>Fehler: {(error as Error)?.message}</p>}

      {data && (
        <div className="flex flex-col gap-4">
          {/* Fortschritt */}
          <div className="flex items-center gap-3">
            <span className="text-xs tabular-nums" style={{ color: 'var(--color-text-muted)' }}>
              {resolved} / {total} geklärt
            </span>
            <div style={{ flex: 1, maxWidth: 360, height: 6, borderRadius: 3, background: 'var(--color-border)' }}>
              <div style={{ width: `${pct}%`, height: '100%', borderRadius: 3, background: 'var(--color-primary-500)' }} />
            </div>
            <span className="text-xs tabular-nums" style={{ color: 'var(--color-text-muted)' }}>
              {data.open_belege} Belege offen · {vendors.length} Lieferanten
            </span>
          </div>

          {vendors.length === 0 ? (
            <div className="flex flex-col items-center justify-center gap-2 text-center"
                 style={{ padding: '48px 16px', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)', background: 'var(--color-surface)' }}>
              <CheckCircle2 size={28} style={{ color: 'var(--color-success)' }} />
              <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>Alle §13b-Lieferanten geklärt.</div>
              <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>Nichts mehr in der Warteschlange.</div>
            </div>
          ) : (
            <div className="grid gap-0" style={{ gridTemplateColumns: 'minmax(220px,0.55fr) minmax(330px,0.9fr) minmax(420px,1.3fr)', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)', overflow: 'hidden', background: 'var(--color-surface)', height: 'calc(100vh - 260px)', minHeight: 540 }}>
              {/* SPALTE 1: Liste aller offenen Lieferanten */}
              <div ref={listRef} style={{ borderRight: '1px solid var(--color-border)', overflow: 'auto', display: 'flex', flexDirection: 'column' }}>
                <div className="text-[11px] uppercase tracking-wide font-semibold" style={{ padding: '10px 14px', color: 'var(--color-text-muted)', borderBottom: '1px solid var(--color-border)', position: 'sticky', top: 0, background: 'var(--color-surface)', zIndex: 1 }}>
                  Noch {vendors.length} Lieferanten offen
                </div>
                {vendors.map((v, i) => {
                  const sel = i === selectedIdx
                  return (
                    <button
                      key={v.vendor_id}
                      data-selected={sel}
                      onClick={() => setSelectedIdx(i)}
                      style={{
                        textAlign: 'left', padding: '9px 14px', border: 'none',
                        borderBottom: '1px solid var(--color-border)', cursor: 'pointer',
                        background: sel ? 'var(--color-primary-50, #eef4ff)' : 'transparent',
                        borderLeft: `3px solid ${sel ? 'var(--color-primary-500)' : 'transparent'}`,
                        display: 'flex', flexDirection: 'column', gap: 2,
                      }}
                    >
                      <span className="flex items-center gap-1.5" style={{ minWidth: 0 }}>
                        {v.junk && <AlertTriangle size={12} style={{ color: 'var(--color-warning)', flexShrink: 0 }} />}
                        <span className="text-[13px] font-semibold truncate" style={{ color: 'var(--color-text-primary)' }}>{v.name}</span>
                      </span>
                      <span className="text-[11px] tabular-nums" style={{ color: 'var(--color-text-muted)' }}>
                        {v.belege} {v.belege === 1 ? 'Beleg' : 'Belege'} · {eur(v.netto)}
                      </span>
                    </button>
                  )
                })}
              </div>

              {/* SPALTE 2: Entscheidung */}
              {current && (
                <div style={{ padding: 20, borderRight: '1px solid var(--color-border)', overflow: 'auto' }}>
                  <div className="text-lg font-semibold" style={{ color: 'var(--color-text-primary)', letterSpacing: '-.2px' }}>{current.name}</div>
                  <div className="flex gap-5 mt-3">
                    <Meta k="Belege" v={String(current.belege)} />
                    <Meta k="Netto gesamt" v={eur(current.netto)} />
                    <Meta k="Aktuelles Land" v={current.land || '—'} />
                  </div>
                  {current.sample && (
                    <div className="mt-2 text-xs" style={{ color: 'var(--color-text-muted)' }}>
                      Muster-Beleg: {current.sample.invoice_number || '—'} · {current.sample.date} · {current.sample.brutto != null ? eur(current.sample.brutto) : '—'}
                    </div>
                  )}

                  {current.junk && (
                    <div className="mt-4 flex items-start gap-2" style={{ padding: '10px 12px', borderRadius: 'var(--radius-md)', background: 'var(--color-warning-bg, #fdf3e7)', border: '1px solid var(--color-warning, #d9822b)' }}>
                      <AlertTriangle size={15} style={{ color: 'var(--color-warning)', marginTop: 1, flexShrink: 0 }} />
                      <span className="text-xs" style={{ color: 'var(--color-text-muted)', lineHeight: 1.5 }}>
                        <strong style={{ color: 'var(--color-text-primary)' }}>Kein klar identifizierbarer Lieferant</strong> (Sammelposten / Kartenabrechnung / Fragment-Name). Hier <strong>nicht</strong> raten - im Zweifel „Unklar → später" statt §13b.
                      </span>
                    </div>
                  )}

                  <div className="mt-4 flex items-start gap-2" style={{ padding: '10px 12px', borderRadius: 'var(--radius-md)', background: 'var(--color-surface-2, #fbfaf9)', border: '1px solid var(--color-border)' }}>
                    <FileText size={15} style={{ color: 'var(--color-text-muted)', marginTop: 1, flexShrink: 0 }} />
                    <span className="text-xs" style={{ color: 'var(--color-text-muted)', lineHeight: 1.5 }}>
                      Gebucht wurde netto (Satz ausgewiesen, 0 € USt). Das ist <strong>entweder</strong> §13b (ausländischer Lieferant ohne deutsche USt) <strong>oder</strong> ein Inlands-Buchungsfehler (deutsche USt stand auf der Rechnung). Die Rechnung rechts entscheidet.
                    </span>
                  </div>

                  <label className="block mt-5 mb-2 text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                    Wurde auf der Rechnung deutsche USt ausgewiesen?
                  </label>
                  <div className="flex gap-2">
                    <ChoiceBtn active={ustShown === 'ja'} onClick={() => setUstShown('ja')}
                               label="Ja - deutsche USt" sub="Inland, kein §13b" />
                    <ChoiceBtn active={ustShown === 'nein'} onClick={() => setUstShown('nein')}
                               label="Nein" sub="§13b - Land wählen" />
                  </div>

                  {ustShown === 'nein' && (
                    <>
                      <label className="block mt-4 mb-2 text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                        In welchem Land sitzt der Lieferant?
                      </label>
                      <select
                        value={land}
                        onChange={(e) => setLand(e.target.value)}
                        style={{ width: '100%', padding: '10px 12px', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', fontSize: 14, background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
                      >
                        <option value="">— Land wählen —</option>
                        {COUNTRIES.map((c) => (
                          <option key={c.code} value={c.code}>{c.label} ({c.code}) · {EU.has(c.code) ? 'EU' : 'Drittland'}</option>
                        ))}
                      </select>
                      {isForeign && (
                        <div className="mt-3 text-xs" style={{ padding: '10px 12px', border: '1px dashed var(--color-border)', borderRadius: 'var(--radius-md)', color: 'var(--color-text-muted)' }}>
                          Daraus abgeleitet: <strong style={{ color: 'var(--color-text-primary)' }}>{kzLabel(land)}</strong>
                        </div>
                      )}
                    </>
                  )}

                  {ustShown === 'ja' && (
                    <div className="mt-3 text-xs" style={{ padding: '10px 12px', border: '1px dashed var(--color-border)', borderRadius: 'var(--radius-md)', color: 'var(--color-text-muted)' }}>
                      <strong style={{ color: 'var(--color-text-primary)' }}>Inland - kein §13b.</strong> Wird zur manuellen Klärung markiert
                      (needs_review). Solche Belege im §13b-Muster sind meist ein Buchungsfehler (USt = 0 trotz deutscher USt auf der Rechnung) -
                      die Vorsteuer-Korrektur passiert separat (belegtransaktion trägt keine Inlands-VSt-Kennziffer).
                    </div>
                  )}

                  {decide.isError && (
                    <div className="mt-3 text-xs" style={{ color: 'var(--color-danger)' }}>{(decide.error as Error)?.message}</div>
                  )}

                  <div className="flex gap-2 mt-5">
                    <button
                      disabled={!canSubmit || decide.isPending}
                      onClick={submitPrimary}
                      style={{ flex: 1, padding: '11px 16px', border: 'none', borderRadius: 'var(--radius-md)', fontSize: 14, fontWeight: 600, cursor: canSubmit ? 'pointer' : 'not-allowed', opacity: canSubmit ? 1 : 0.5, background: 'var(--color-cta-bg)', color: 'var(--color-cta-fg)' }}
                    >
                      {decide.isPending ? 'Speichere…' : ustShown === 'ja' ? 'Als Inland markieren & weiter' : 'Übernehmen & weiter'}
                    </button>
                    <button
                      disabled={decide.isPending}
                      onClick={() => decide.mutate({ vendor_id: current.vendor_id, action: 'review' })}
                      title="Unklar / privat - als manuell zu klären markieren (kein §13b)"
                      style={{ padding: '11px 14px', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', fontSize: 13, fontWeight: 600, cursor: 'pointer', background: 'var(--color-surface)', color: 'var(--color-text-muted)' }}
                    >
                      Unklar → später
                    </button>
                  </div>
                </div>
              )}

              {/* SPALTE 3: Original-Rechnung */}
              <div style={{ background: 'var(--color-surface-2, #fbfaf9)', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
                <div className="flex items-center justify-between gap-2 text-xs" style={{ padding: '8px 14px', color: 'var(--color-text-muted)', borderBottom: '1px solid var(--color-border)', flexShrink: 0 }}>
                  <span className="flex items-center gap-2"><FileText size={14} /> {bust > 0 ? 'Angehängte Rechnung (lokal)' : 'Beleg · aus LexOffice'}</span>
                  {current?.sample && (
                    <span className="flex items-center gap-2">
                      {uploadErr && <span style={{ color: 'var(--color-danger)' }}>{uploadErr}</span>}
                      <input ref={fileRef} type="file" accept="application/pdf" style={{ display: 'none' }}
                             onChange={(e) => onUpload(current.sample!.external_id, e.target.files?.[0])} />
                      <button
                        disabled={uploading}
                        onClick={() => fileRef.current?.click()}
                        title="Falls der gezeigte Beleg nur eine Bestellübersicht ist: zugehörige PDF-Rechnung anhängen"
                        style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '5px 10px', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-sm)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', fontSize: 12, fontWeight: 600, cursor: uploading ? 'wait' : 'pointer' }}
                      >
                        <Upload size={13} /> {uploading ? 'Lade hoch…' : 'Rechnungsbeleg anhängen'}
                      </button>
                    </span>
                  )}
                </div>
                {current?.sample ? (
                  <iframe
                    key={`${current.sample.external_id}-${bust}`}
                    title="Rechnung"
                    src={`${voucherFileUrl(current.sample.external_id)}?v=${bust}`}
                    style={{ width: '100%', flex: 1, minHeight: 0, border: 'none', background: '#fff' }}
                  />
                ) : (
                  <div className="text-xs" style={{ padding: 16, color: 'var(--color-text-muted)' }}>Kein Muster-Beleg verfügbar.</div>
                )}
              </div>
            </div>
          )}
        </div>
      )}
    </>
  )
}

export default function Page() {
  return (
    <PageContainer
      title="Belegklärung · Reverse-Charge (§13b)"
      description="Pro Lieferant klären, ob deutsche USt ausgewiesen wurde (Inland) oder nicht (§13b, dann Land für EU/Drittland). Gilt für alle offenen Belege des Lieferanten. Tastatur: ↑/↓ wählt, Enter übernimmt. (Zu diesen Belegen gibt es keine Bankbewegung - gezeigt wird die Rechnung.)"
    >
      <ClassificationWorkspace />
    </PageContainer>
  )
}

function Meta({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex flex-col">
      <span className="text-[11px] uppercase tracking-wide" style={{ color: 'var(--color-text-muted)' }}>{k}</span>
      <span className="text-sm font-semibold tabular-nums" style={{ color: 'var(--color-text-primary)' }}>{v}</span>
    </div>
  )
}

function ChoiceBtn({ active, onClick, label, sub }: { active: boolean; onClick: () => void; label: string; sub: string }) {
  return (
    <button
      onClick={onClick}
      style={{
        flex: 1, padding: '10px 12px', borderRadius: 'var(--radius-md)', cursor: 'pointer',
        textAlign: 'left', display: 'flex', flexDirection: 'column', gap: 2,
        border: `1px solid ${active ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
        background: active ? 'var(--color-primary-50, #eef4ff)' : 'var(--color-surface)',
      }}
    >
      <span className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>{label}</span>
      <span className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>{sub}</span>
    </button>
  )
}
