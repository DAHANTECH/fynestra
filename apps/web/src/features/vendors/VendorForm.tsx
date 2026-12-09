import { useEffect, useRef, useState } from 'react'
import { useAppStore } from '@/app/store/appStore'
import { useCategoriesQuery } from '@/lib/api/categories'
import { useCreateVendor, useUpdateVendor } from '@/lib/api/vendors'
import { ApiError } from '@/lib/api/client'
import type { VendorRow, VendorWrite, VendorStatus, VendorRhythm, AusgabenTyp } from '@/lib/api/types'

const AUSGABEN_TYP_OPTIONS: { value: AusgabenTyp; label: string; hint: string }[] = [
  { value: 'abo',      label: 'Abonnement',        hint: 'Wiederkehrend (Abo, Miete, Vertrag)' },
  { value: 'einmalig', label: 'Einmalig',           hint: 'Einmalige Zahlung (Rechnung, Kauf)' },
  { value: 'steuer',   label: 'Steuer & Abgaben',  hint: 'Finanzamt, Krankenkasse, Beiträge' },
]

const STATUS_OPTIONS: { value: VendorStatus; label: string }[] = [
  { value: 'active',    label: 'Aktiv' },
  { value: 'cancelled', label: 'Inaktiv' },
]
const RHYTHM_OPTIONS: { value: VendorRhythm; label: string }[] = [
  { value: 'monthly',  label: 'monatlich' },
  { value: 'yearly',   label: 'jährlich' },
  { value: 'biannual', label: 'halbjährlich' },
  { value: 'onetime',  label: 'einmalig' },
]

// Interner Formularzustand: alle Felder als String, biz_share als Prozent (0-100).
// Erst beim Speichern in VendorWrite (biz_share 0-1, Zahlen) konvertiert.
interface FormState {
  name: string
  ausgaben_typ: AusgabenTyp
  category_id: string
  status: VendorStatus
  rhythm: VendorRhythm
  price_netto: string
  email: string
  ust_idnr: string
  iban: string
  strasse: string
  plz: string
  ort: string
  land: string
  notes: string
  url: string
}

function initialState(vendor?: VendorRow): FormState {
  return {
    name:          vendor?.name ?? '',
    ausgaben_typ:  vendor?.ausgaben_typ ?? 'abo',
    category_id:   vendor?.category_id ?? '',
    status:        vendor?.status ?? 'active',
    rhythm:        vendor?.rhythm ?? 'monthly',
    price_netto:   vendor ? String(vendor.price_netto) : '',
    email:         vendor?.email ?? '',
    ust_idnr:      vendor?.ust_idnr ?? '',
    iban:          vendor?.iban ?? '',
    strasse:       vendor?.strasse ?? '',
    plz:           vendor?.plz ?? '',
    ort:           vendor?.ort ?? '',
    land:          vendor?.land ?? 'DE',
    notes:         vendor?.notes ?? '',
    url:           vendor?.url ?? '',
  }
}

interface Props {
  /** vendor gesetzt = Bearbeiten, sonst Anlegen */
  vendor?: VendorRow
  onClose: () => void
}

const labelStyle: React.CSSProperties = {
  fontSize: 11, color: 'var(--color-text-muted)', display: 'block', marginBottom: 3,
}
const inputStyle: React.CSSProperties = {
  width: '100%', boxSizing: 'border-box',
  border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)',
  background: 'var(--color-surface)', color: 'var(--color-text-primary)',
  fontSize: 13, height: 34, padding: '0 10px',
}
const sectionLabel: React.CSSProperties = {
  fontSize: 10, color: 'var(--color-text-muted)', textTransform: 'uppercase',
  letterSpacing: '0.06em', margin: '1.25rem 0 0.5rem',
}

export function VendorForm({ vendor, onClose }: Props) {
  const isEdit = Boolean(vendor)
  const { selectedYear } = useAppStore()
  const { data: categories = [] } = useCategoriesQuery()
  const createMut = useCreateVendor(selectedYear)
  const updateMut = useUpdateVendor(selectedYear)
  const pending = createMut.isPending || updateMut.isPending

  const [form, setForm] = useState<FormState>(() => initialState(vendor))
  const [errors, setErrors] = useState<Partial<Record<keyof FormState, string>>>({})
  const [serverError, setServerError] = useState<string | null>(null)
  const firstFieldRef = useRef<HTMLInputElement>(null)

  // Escape schließt (wie VendorDetail). Während des Speicherns blockiert.
  useEffect(() => {
    const handler = (e: KeyboardEvent) => { if (e.key === 'Escape' && !pending) onClose() }
    document.addEventListener('keydown', handler)
    return () => document.removeEventListener('keydown', handler)
  }, [onClose, pending])

  useEffect(() => { firstFieldRef.current?.focus() }, [])

  const set = (key: keyof FormState, value: string) =>
    setForm(prev => {
      const next = { ...prev, [key]: value }
      // Typ-Koercion: Typ-Wechsel setzt passende Defaults fuer abhängige Felder.
      if (key === 'ausgaben_typ') {
        if (value === 'einmalig') next.rhythm = 'onetime'
        if (value === 'steuer')   { next.rhythm = 'yearly' }
        if (value === 'abo')      next.rhythm = prev.rhythm === 'onetime' ? 'monthly' : prev.rhythm
      }
      return next
    })

  function validate(): boolean {
    const next: Partial<Record<keyof FormState, string>> = {}
    if (!form.name.trim()) next.name = 'Name ist Pflicht.'

    const price = Number(form.price_netto || '0')
    if (Number.isNaN(price) || price < 0) next.price_netto = 'Ungültiger Preis (>= 0).'

    setErrors(next)
    return Object.keys(next).length === 0
  }

  function toPayload(): VendorWrite {
    const trim = (s: string) => { const t = s.trim(); return t === '' ? null : t }
    return {
      name:        form.name.trim(),
      category_id: form.category_id || null,
      status:      form.status,
      rhythm:      form.rhythm,
      price_netto: Number(form.price_netto || '0'),
      // toFixed(6) glaettet Float-Rauschen (7/100 = 0.07000000000000001),
      // erhaelt aber fraktionale Anteile (12,5% -> 0.125).
      // Bestandseinträge: gespeicherten Wert beibehalten (nicht überschreiben).
      // Neue Einträge: 1.0 (vollständig, kein Anteil konfigurierbar).
      biz_share:   vendor ? vendor.biz_share : 1.0,
      email:       trim(form.email),
      ust_idnr:    trim(form.ust_idnr),
      iban:        trim(form.iban),
      strasse:     trim(form.strasse),
      plz:         trim(form.plz),
      ort:         trim(form.ort),
      land:        trim(form.land),
      notes:       trim(form.notes),
      url:         trim(form.url),
      ausgaben_typ: form.ausgaben_typ,
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setServerError(null)
    if (!validate()) return

    const body = toPayload()
    try {
      if (isEdit && vendor) {
        await updateMut.mutateAsync({ id: vendor.id, body })
      } else {
        await createMut.mutateAsync(body)
      }
      onClose()
    } catch (err) {
      setServerError(err instanceof ApiError ? err.message : 'Speichern fehlgeschlagen.')
    }
  }

  // Bereich-Selector: Betrieblich / Privat / Alle - filtert die Kategorie-Auswahl
  // und zeigt dem User sofort ob es eine Firma- oder Privatausgabe ist.
  type BereichFilter = 'BETRIEBSAUSG' | 'PRIVATAUSG'
  const [bereichFilter, setBereichFilter] = useState<BereichFilter>(() => {
    if (!vendor) return 'BETRIEBSAUSG'  // Default: betrieblich bei Neuanlage
    // Direkt aus der Zeile ableiten (vendor.cost_type ist da, auch bevor
    // useCategoriesQuery geladen hat) - Privat nur bei expliziter Privatausgabe.
    return vendor.cost_type === 'PRIVATAUSG' ? 'PRIVATAUSG' : 'BETRIEBSAUSG'
  })

  // Kategorien des gewaehlten Bereichs PLUS gemischte (gehoeren zu beiden Bereichen,
  // z.B. Homeoffice-Anteil); die aktuell gesetzte Kategorie bleibt immer waehlbar,
  // damit ein Edit sie nicht still verliert.
  const categoryOptions = [...categories]
    .filter(c => c.cost_type === bereichFilter || c.cost_type === 'GEMISCHT' || c.id === form.category_id)
    .sort((a, b) => a.name.localeCompare(b.name, 'de'))

  return (
    <>
      <div onClick={() => !pending && onClose()} style={{
        position: 'fixed', inset: 0, background: 'var(--color-overlay-scrim)', zIndex: 40,
      }} />
      <form
        onSubmit={handleSubmit}
        role="dialog"
        aria-modal="true"
        aria-label={isEdit ? `Ausgabe bearbeiten: ${vendor?.name}` : 'Neue Ausgabe'}
        style={{
          position: 'fixed', top: 0, right: 0, bottom: 0,
          width: 'min(480px, 100vw)',
          background: 'var(--color-surface)',
          boxShadow: '-4px 0 24px rgba(0,0,0,0.12)',
          zIndex: 50, overflow: 'auto', padding: '1.5rem',
          display: 'flex', flexDirection: 'column',
        }}
      >
        {/* Header */}
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '0.5rem' }}>
          <h2 style={{ margin: 0, fontSize: 18, color: 'var(--color-text-primary)' }}>
            {isEdit ? 'Ausgabe bearbeiten' : 'Neue Ausgabe'}
          </h2>
          <button type="button" onClick={() => !pending && onClose()} aria-label="Schließen" style={{
            background: 'none', border: 'none', fontSize: 20,
            cursor: 'pointer', color: 'var(--color-text-muted)', padding: '0 4px',
          }}>✕</button>
        </div>

        {serverError && (
          <div role="alert" style={{
            background: 'var(--status-cancelled-bg)', color: 'var(--status-cancelled-fg)',
            border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)',
            padding: '0.5rem 0.75rem', fontSize: 12, marginBottom: '0.75rem',
          }}>
            {serverError}
          </div>
        )}

        {/* --- Ausgaben-Typ --- */}
        <div style={{ marginBottom: '1rem' }}>
          <label style={{ ...labelStyle, marginBottom: '0.4rem', display: 'block' }}>Art der Ausgabe *</label>
          <div style={{ display: 'flex', gap: 8 }}>
            {AUSGABEN_TYP_OPTIONS.map(opt => (
              <button
                key={opt.value}
                type="button"
                onClick={() => set('ausgaben_typ', opt.value)}
                title={opt.hint}
                style={{
                  flex: 1, padding: '8px 6px', borderRadius: 'var(--radius-md)',
                  border: `2px solid ${form.ausgaben_typ === opt.value ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
                  background: form.ausgaben_typ === opt.value ? 'color-mix(in srgb, var(--color-primary-500) 10%, transparent)' : 'transparent',
                  cursor: 'pointer', fontSize: 12, fontWeight: form.ausgaben_typ === opt.value ? 700 : 400,
                  color: form.ausgaben_typ === opt.value ? 'var(--color-primary-700)' : 'var(--color-text-secondary)',
                  textAlign: 'center', lineHeight: 1.3,
                }}>
                {opt.label}
              </button>
            ))}
          </div>
          <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginTop: 4 }}>
            {AUSGABEN_TYP_OPTIONS.find(o => o.value === form.ausgaben_typ)?.hint}
          </div>
        </div>

        {/* --- Basis --- */}
        <div style={{ ...sectionLabel, marginTop: '0.25rem' }}>Basis</div>

        <div style={{ marginBottom: '0.75rem' }}>
          <label style={labelStyle} htmlFor="vf-name">Name *</label>
          <input
            id="vf-name" ref={firstFieldRef} type="text" value={form.name}
            onChange={e => set('name', e.target.value)}
            style={{ ...inputStyle, borderColor: errors.name ? 'var(--color-danger)' : 'var(--color-border)' }}
          />
          {errors.name && <div style={{ fontSize: 11, color: 'var(--color-danger)', marginTop: 2 }}>{errors.name}</div>}
        </div>

        {/* Bereich: Betrieblich oder Privat - filtert die Kategorien darunter */}
        <div style={{ marginBottom: '0.75rem' }}>
          <label style={{ ...labelStyle, marginBottom: '0.4rem', display: 'block' }}>Bereich *</label>
          <div style={{ display: 'flex', gap: 6 }}>
            {([
              { value: 'BETRIEBSAUSG', label: 'Betrieblich', hint: 'Firma - steuerlich absetzbar' },
              { value: 'PRIVATAUSG',   label: 'Privat',      hint: 'Privatausgabe - nicht absetzbar' },
            ] as const).map(opt => (
              <button key={opt.value} type="button" onClick={() => {
                setBereichFilter(opt.value)
                // Wenn die aktuelle Kategorie nicht mehr passt, zurücksetzen
                const cur = categories.find(c => c.id === form.category_id)
                // Gemischte Kategorien passen zu beiden Bereichen -> nicht zuruecksetzen.
                if (cur && cur.cost_type !== opt.value && cur.cost_type !== 'GEMISCHT') {
                  set('category_id', '')
                }
              }}
                title={opt.hint}
                style={{
                  flex: 1, padding: '7px 6px', borderRadius: 'var(--radius-md)',
                  border: `2px solid ${bereichFilter === opt.value ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
                  background: bereichFilter === opt.value ? 'color-mix(in srgb, var(--color-primary-500) 10%, transparent)' : 'transparent',
                  cursor: 'pointer', fontSize: 12, fontWeight: bereichFilter === opt.value ? 700 : 400,
                  color: bereichFilter === opt.value ? 'var(--color-primary-700)' : 'var(--color-text-secondary)',
                  textAlign: 'center',
                }}>
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem', marginBottom: '0.75rem' }}>
          <div>
            <label style={labelStyle} htmlFor="vf-category">Kategorie</label>
            <select id="vf-category" value={form.category_id}
              onChange={e => set('category_id', e.target.value)}
              style={{ ...inputStyle, cursor: 'pointer' }}>
              <option value="">— keine —</option>
              {categoryOptions.map(c => (
                <option key={c.id} value={c.id}>{c.name}</option>
              ))}
            </select>
            {categoryOptions.length === 0 && (
              <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginTop: 3 }}>
                Keine Kategorien für diesen Bereich vorhanden.
              </div>
            )}
          </div>
          <div>
            <label style={labelStyle} htmlFor="vf-status">Status</label>
            <select id="vf-status" value={form.status}
              onChange={e => set('status', e.target.value)}
              style={{ ...inputStyle, cursor: 'pointer' }}>
              {STATUS_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </div>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem', marginBottom: '0.75rem' }}>
          <div>
            <label style={labelStyle} htmlFor="vf-rhythm">Rhythmus</label>
            <select id="vf-rhythm" value={form.rhythm}
              onChange={e => set('rhythm', e.target.value)}
              style={{ ...inputStyle, cursor: 'pointer' }}>
              {RHYTHM_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
            </select>
          </div>
          <div>
            <label style={labelStyle} htmlFor="vf-price">Netto-Preis (€)</label>
            <input id="vf-price" type="number" min={0} step="0.01" value={form.price_netto}
              onChange={e => set('price_netto', e.target.value)}
              style={{ ...inputStyle, borderColor: errors.price_netto ? 'var(--color-danger)' : 'var(--color-border)' }} />
            {errors.price_netto && <div style={{ fontSize: 11, color: 'var(--color-danger)', marginTop: 2 }}>{errors.price_netto}</div>}
          </div>
        </div>

        {/* --- Buchhaltung --- */}
        <div style={sectionLabel}>Buchhaltung</div>

        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem', marginBottom: '0.75rem' }}>
          <div>
            <label style={labelStyle} htmlFor="vf-email">E-Mail</label>
            <input id="vf-email" type="email" value={form.email}
              onChange={e => set('email', e.target.value)} style={inputStyle} />
          </div>
          <div>
            <label style={labelStyle} htmlFor="vf-ustid">USt-IdNr.</label>
            <input id="vf-ustid" type="text" value={form.ust_idnr}
              onChange={e => set('ust_idnr', e.target.value)} style={inputStyle} />
          </div>
        </div>

        <div style={{ marginBottom: '0.75rem' }}>
          <label style={labelStyle} htmlFor="vf-iban">IBAN</label>
          <input id="vf-iban" type="text" value={form.iban}
            onChange={e => set('iban', e.target.value)} style={inputStyle} />
        </div>

        <div style={{ marginBottom: '0.75rem' }}>
          <label style={labelStyle} htmlFor="vf-strasse">Straße</label>
          <input id="vf-strasse" type="text" value={form.strasse}
            onChange={e => set('strasse', e.target.value)} style={inputStyle} />
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: '1fr 2fr 1fr', gap: '0.75rem', marginBottom: '0.75rem' }}>
          <div>
            <label style={labelStyle} htmlFor="vf-plz">PLZ</label>
            <input id="vf-plz" type="text" value={form.plz}
              onChange={e => set('plz', e.target.value)} style={inputStyle} />
          </div>
          <div>
            <label style={labelStyle} htmlFor="vf-ort">Ort</label>
            <input id="vf-ort" type="text" value={form.ort}
              onChange={e => set('ort', e.target.value)} style={inputStyle} />
          </div>
          <div>
            <label style={labelStyle} htmlFor="vf-land">Land</label>
            <input id="vf-land" type="text" value={form.land}
              onChange={e => set('land', e.target.value)} style={inputStyle} />
          </div>
        </div>

        {/* --- Notiz --- */}
        <div style={sectionLabel}>Sonstiges</div>

        <div style={{ marginBottom: '0.75rem' }}>
          <label style={labelStyle} htmlFor="vf-url">Website</label>
          <input id="vf-url" type="text" value={form.url}
            onChange={e => set('url', e.target.value)} style={inputStyle} />
        </div>

        <div style={{ marginBottom: '0.75rem' }}>
          <label style={labelStyle} htmlFor="vf-notes">Notiz</label>
          <textarea id="vf-notes" value={form.notes} rows={3}
            onChange={e => set('notes', e.target.value)}
            style={{ ...inputStyle, height: 'auto', padding: '8px 10px', resize: 'vertical', fontFamily: 'inherit' }} />
        </div>

        {/* Aktionen */}
        <div style={{ display: 'flex', gap: '0.5rem', marginTop: 'auto', paddingTop: '1rem' }}>
          <button type="submit" disabled={pending} style={{
            background: 'var(--color-cta-bg)', color: 'var(--color-cta-fg)', border: 'none',
            borderRadius: 'var(--radius-md)', padding: '0 16px', height: 36,
            fontSize: 13, fontWeight: 600, cursor: pending ? 'default' : 'pointer',
            opacity: pending ? 0.6 : 1,
          }}>
            {pending ? 'Speichert…' : (isEdit ? 'Änderungen speichern' : 'Ausgabe anlegen')}
          </button>
          <button type="button" onClick={() => !pending && onClose()} disabled={pending} style={{
            background: 'var(--color-surface)', color: 'var(--color-text-primary)',
            border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)',
            padding: '0 16px', height: 36, fontSize: 13, cursor: pending ? 'default' : 'pointer',
          }}>
            Abbrechen
          </button>
        </div>
      </form>
    </>
  )
}
