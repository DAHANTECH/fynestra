import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import {
  ArrowLeft, CheckCircle2, Download, FileText, Plus, Trash2,
} from 'lucide-react'
import { PageContainer } from '@/components/layout/PageContainer'
import { createCustomer, patchCustomer, useCustomerQuery, useCustomersQuery } from '@/lib/api/customers'
import { invalidiereSteuerSichten } from '@/lib/api/taxReport'
import { useInvoiceProductsQuery } from '@/lib/api/invoices'
import {
  useSteuerfaelleQuery, useEntwuerfeQuery, useSpeichereEntwurf, useLoescheEntwurf,
  useFinalisiereEntwurf, useVersandVorgabenQuery, ladeEntwurf, ladeVersandEntwurf,
  eigeneRechnungPdfUrl, eigeneRechnungXmlUrl, Rechnungsfehler,
  type Rechnungsentwurf, type EigeneRechnung, type Steuerfall,
} from '@/lib/api/eigeneRechnungen'
import type { InvoiceProductOption } from '@/lib/api/invoices'
import {
  WORLD_COUNTRIES,
  formatVatRate,
  invoiceCustomerKindFromVatId,
  normalizeCountryCode,
  resolveInvoiceVat,
  type InvoiceCustomerKind,
} from '@/lib/tax/invoiceVat'
import { fmtEur } from '@/lib/format'
import {
  buildEntwurfBody,
  steuerfallAusVatBasis,
  canCreateInvoice,
  summarizeDraft,
  zeilenBrutto,
  fmtEinzelpreis,
  aufNullSatz,
  zurueckZuInland,
  INLAND_SAETZE,
  type DraftPosition,
  type PriceMode,
} from './invoiceCreateView'

type InvoiceCreateStep = 'form' | 'draft' | 'delivery'
type CustomerMode = 'existing' | 'new'

const EMPTY_POS: DraftPosition = {
  description: '',
  quantity: 1,
  unit_price: 0,
  ust_rate: 0.19,
}
const CUSTOM_PRODUCT_VALUE = '__custom__'
function todayIso(): string {
  // Lokales Datum: toISOString() liefert UTC und nach Mitternacht den Vortag.
  const heute = new Date()
  return `${heute.getFullYear()}-${String(heute.getMonth() + 1).padStart(2, '0')}-${String(heute.getDate()).padStart(2, '0')}`
}

function fieldsetStyle(): CSSProperties {
  return {
    background: 'var(--color-surface)',
    border: '1px solid var(--color-border)',
    borderRadius: 'var(--radius-card)',
    padding: 18,
  }
}

const inputStyle: CSSProperties = {
  width: '100%',
  fontFamily: 'inherit',
  fontSize: 14,
  padding: '8px 10px',
  border: '1px solid var(--color-border)',
  borderRadius: 'var(--radius-md)',
  background: 'var(--color-surface)',
  color: 'var(--color-text-primary)',
}

const labelStyle: CSSProperties = {
  display: 'block',
  marginBottom: 5,
  fontSize: 11,
  fontWeight: 700,
  color: 'var(--color-text-muted)',
  textTransform: 'uppercase',
  letterSpacing: '0.04em',
}

function IconButton({
  children,
  onClick,
  disabled,
  title,
  variant = 'neutral',
}: {
  children: React.ReactNode
  onClick?: () => void
  disabled?: boolean
  title?: string
  variant?: 'neutral' | 'primary' | 'danger'
}) {
  const color = variant === 'primary'
    ? 'var(--color-primary-600)'
    : variant === 'danger'
      ? 'var(--color-danger)'
      : 'var(--color-text-muted)'
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      title={title}
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        justifyContent: 'center',
        gap: 6,
        minHeight: 32,
        padding: '6px 10px',
        border: '1px solid var(--color-border)',
        borderRadius: 'var(--radius-md)',
        background: disabled ? 'var(--color-surface-raised)' : 'var(--color-surface)',
        color: disabled ? 'var(--color-text-muted)' : color,
        cursor: disabled ? 'default' : 'pointer',
        fontSize: 13,
        fontWeight: 700,
      }}
    >
      {children}
    </button>
  )
}

function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

function productSelectValue(description: string, products: InvoiceProductOption[]) {
  return products.find(product => product.name === description)?.id ?? CUSTOM_PRODUCT_VALUE
}

export default function InvoiceCreatePage() {
  const navigate = useNavigate()
  const [step, setStep] = useState<InvoiceCreateStep>('form')
  const [invoiceId, setInvoiceId] = useState<string | null>(null)
  const [priceMode, setPriceMode] = useState<PriceMode>('netto')
  const [customerKind, setCustomerKind] = useState<InvoiceCustomerKind>('b2c')
  const [customerMode, setCustomerMode] = useState<CustomerMode>('existing')
  const [customerId, setCustomerId] = useState('')
  const [newCustomer, setNewCustomer] = useState({ name: '', email: '', phone: '', contact_person: '' })
  const [buyerVatId, setBuyerVatId] = useState('')
  const [address, setAddress] = useState({ strasse: '', plz: '', ort: '', land: 'DE' })
  const [date, setDate] = useState(todayIso())
  const [draft, setDraft] = useState<Rechnungsentwurf | null>(null)
  const [invoice, setInvoice] = useState<EigeneRechnung | null>(null)
  const [chosenSteuerfall, setChosenSteuerfall] = useState<Steuerfall | null>(null)
  const [befunde, setBefunde] = useState<string[]>([])
  const [busy, setBusy] = useState(false)
  const actionLock = useRef(false)
  const [hinweis, setHinweis] = useState<string | null>(null)
  const [pdfSha256, setPdfSha256] = useState<string | null>(null)
  const [title, setTitle] = useState('Rechnung')
  const [zahlungszielTage, setZahlungszielTage] = useState(14)
  const [notes, setNotes] = useState('Vielen Dank für die gute Zusammenarbeit.')
  const [positions, setPositions] = useState<DraftPosition[]>([{ ...EMPTY_POS }])
  const [mailTo, setMailTo] = useState('')
  const [mailSubject, setMailSubject] = useState('')
  const [mailBody, setMailBody] = useState('')
  const [mailError, setMailError] = useState<string | null>(null)

  const { data: customers = [] } = useCustomersQuery({ status: 'active', limit: 1000 })
  const { data: customerDetail } = useCustomerQuery(customerId)
  const { data: productData = [] } = useInvoiceProductsQuery()
  const { data: steuerfaelle = [], isError: steuerfaelleError } = useSteuerfaelleQuery()
  const { data: entwuerfe = [], isError: entwuerfeError } = useEntwuerfeQuery()
  const saveMut = useSpeichereEntwurf()
  const deleteMut = useLoescheEntwurf()
  const finalMut = useFinalisiereEntwurf()
  const queryClient = useQueryClient()
  const { data: mailDefaults, isError: mailDefaultsError } = useVersandVorgabenQuery(invoiceId)
  const selectedCustomer = customerDetail ?? customers.find(c => c.id === customerId)
  const productOptions = useMemo(() => productData, [productData])
  const vatDecision = useMemo(() => resolveInvoiceVat(address.land, customerKind), [address.land, customerKind])
  const steuerfall = chosenSteuerfall ?? steuerfallAusVatBasis(vatDecision.basis)
  const steuerfallOption = steuerfaelle.find(option => option.id === steuerfall)
  const vatOptions = (steuerfall === 'inland' ? INLAND_SAETZE : [0]).map(value => ({ value, label: formatVatRate(value) }))
  const summary = useMemo(() => summarizeDraft(positions, priceMode), [positions, priceMode])
  const zeilen = useMemo(() => zeilenBrutto(positions, priceMode), [positions, priceMode])
  const customerReady = customerMode === 'new' ? newCustomer.name.trim() : customerId
  const reverseChargeNeedsVatId = steuerfall === 'igl'
  const canSubmit = canCreateInvoice({ customerId: customerReady, date, positions }) && !!steuerfallOption && !steuerfallOption.gesperrt && Number.isInteger(zahlungszielTage) && zahlungszielTage >= 0 && zahlungszielTage <= 365
  useEffect(() => {
    if (!mailDefaults) return
    setMailTo(mailDefaults.an ?? '')
    setMailSubject(mailDefaults.betreff)
    setMailBody(mailDefaults.text)
  }, [mailDefaults])

  useEffect(() => {
    if (customerMode !== 'existing') {
      setBuyerVatId('')
      return
    }
    if (!selectedCustomer) return
    setAddress({
      strasse: selectedCustomer?.strasse ?? '',
      plz: selectedCustomer?.plz ?? '',
      ort: selectedCustomer?.ort ?? '',
      land: normalizeCountryCode(selectedCustomer?.land),
    })
    setCustomerKind(invoiceCustomerKindFromVatId(selectedCustomer?.ust_idnr))
    setBuyerVatId(selectedCustomer?.ust_idnr ?? '')
  }, [customerMode, selectedCustomer?.id, selectedCustomer?.ust_idnr])

  useEffect(() => {
    setPositions(prev => steuerfall === 'inland' ? zurueckZuInland(prev, priceMode) : aufNullSatz(prev, priceMode))
  }, [steuerfall])

  function showError(error: unknown) {
    setBefunde(error instanceof Rechnungsfehler ? error.befunde : [error instanceof Error ? error.message : 'Speichern fehlgeschlagen.'])
  }

  async function openDraft(id: string) {
    if (actionLock.current) return
    actionLock.current = true
    setBusy(true)
    setBefunde([])
    try {
      const saved = await ladeEntwurf(id)
      setDraft(saved)
      setCustomerMode('existing')
      setCustomerId(saved.customer_id)
      setChosenSteuerfall(saved.steuerfall)
      setDate(saved.leistungsdatum ?? '')
      setTitle(saved.titel ?? '')
      setNotes(saved.notiz ?? '')
      setZahlungszielTage(saved.zahlungsziel_tage)
      setPriceMode('netto')
      setPositions(saved.positionen.map(p => ({ ...p, unit_price: p.unit_price_netto })))
    } catch (error) { showError(error) }
    finally { setBusy(false); actionLock.current = false }
  }

  async function deleteDraft(id: string) {
    if (actionLock.current) return
    actionLock.current = true
    setBusy(true)
    setBefunde([])
    try {
      await deleteMut.mutateAsync(id)
      if (draft?.id === id) setDraft(null)
    } catch (error) { showError(error) }
    finally { setBusy(false); actionLock.current = false }
  }

  function updatePos(i: number, patch: Partial<DraftPosition>) {
    setPositions(prev => prev.map((p, idx) => (idx === i ? { ...p, ...patch } : p)))
  }

  function selectProduct(i: number, productId: string) {
    if (productId === CUSTOM_PRODUCT_VALUE) {
      setPositions(prev => prev.map((p, idx) => {
        if (idx !== i) return p
        const isKnown = productOptions.some(product => product.name === p.description)
        return { ...p, description: isKnown ? '' : p.description }
      }))
      return
    }
    const product = productOptions.find(item => item.id === productId)
    if (!product) return
    const rate = steuerfall === 'inland' ? product.ust_rate : 0
    const unitPrice = priceMode === 'brutto'
      ? Math.round(product.default_price_netto * (1 + rate) * 100) / 100
      : product.default_price_netto
    const inlandRate = INLAND_SAETZE.includes(product.ust_rate) ? product.ust_rate : 0.19
    updatePos(i, {
      description: product.name,
      einheit: product.unit,
      unit_price: unitPrice,
      ust_rate: rate,
      // Steuerfrei gewählt: Inlandssatz des Artikels merken, damit ein Rückwechsel ihn nutzt.
      inland_vorher: rate === 0 && steuerfall !== 'inland'
        ? { ust_rate: inlandRate, unit_price: priceMode === 'brutto' ? Math.round(product.default_price_netto * (1 + inlandRate) * 100) / 100 : product.default_price_netto, modus: priceMode, netto: unitPrice }
        : undefined,
    })
  }

  async function saveDraft() {
    if (!canSubmit || actionLock.current) return
    actionLock.current = true
    setBusy(true)
    setBefunde([])
    try {
      let invoiceCustomerId = customerId
      if (customerMode === 'new') {
        const createdCustomer = await createCustomer({
          name: newCustomer.name.trim(),
          display_name: newCustomer.name.trim(),
          email: newCustomer.email.trim() || undefined,
          phone: newCustomer.phone.trim() || undefined,
          contact_person: newCustomer.contact_person.trim() || undefined,
          ust_idnr: buyerVatId.trim() || undefined,
          strasse: address.strasse.trim() || undefined,
          plz: address.plz.trim() || undefined,
          ort: address.ort.trim() || undefined,
          land: normalizeCountryCode(address.land),
          status: 'active',
          testimonial_status: 'unknown',
        })
        invoiceCustomerId = createdCustomer.id
        queryClient.setQueryData(['customers', createdCustomer.id, undefined], createdCustomer)
        setCustomerId(createdCustomer.id)
        setCustomerMode('existing')
      } else if (selectedCustomer) {
        const nextAddress = {
          strasse: address.strasse.trim() || undefined,
          plz: address.plz.trim() || undefined,
          ort: address.ort.trim() || undefined,
          land: normalizeCountryCode(address.land),
          ust_idnr: buyerVatId.trim() || null,
        }
        const addressChanged = nextAddress.strasse !== (selectedCustomer.strasse || undefined)
          || nextAddress.plz !== (selectedCustomer.plz || undefined)
          || nextAddress.ort !== (selectedCustomer.ort || undefined)
          || nextAddress.land !== normalizeCountryCode(selectedCustomer.land)
          || nextAddress.ust_idnr !== (selectedCustomer.ust_idnr || undefined)
        if (addressChanged) {
          await patchCustomer(selectedCustomer.id, nextAddress)
          // Land und USt-IdNr bestimmen Einnahmen-Klärung und Sperre der Belege dieses Kunden.
          invalidiereSteuerSichten(queryClient)
        }
      }
      void queryClient.invalidateQueries({ queryKey: ['customers'] })
      const body = buildEntwurfBody({
        customerId: invoiceCustomerId, steuerfall, leistungsdatum: date,
        title, notes, zahlungszielTage, positions, mode: priceMode,
      })
      const saved = await saveMut.mutateAsync({ id: draft?.id, body })
      setDraft(saved)
      setStep('draft')
    } catch (error) { showError(error) }
    finally { setBusy(false); actionLock.current = false }
  }

  async function finalizeDraft() {
    if (!draft || draft.befunde.length || actionLock.current) return
    actionLock.current = true
    setBusy(true)
    setBefunde([])
    try {
      const result = await finalMut.mutateAsync(draft.id)
      setInvoice(result.rechnung)
      setInvoiceId(result.rechnung.id)
      setHinweis(result.hinweis)
      setStep('delivery')
    } catch (error) { showError(error) }
    finally { setBusy(false); actionLock.current = false }
  }

  async function downloadEmailDraft() {
    if (!invoiceId || actionLock.current) return
    actionLock.current = true
    setBusy(true)
    setMailError(null)
    setPdfSha256(null)
    try {
      const result = await ladeVersandEntwurf(invoiceId, { an: mailTo, betreff: mailSubject, text: mailBody })
      downloadBlob(result.blob, `${invoice?.nummer ?? invoiceId}.eml`)
      setPdfSha256(result.pdfSha256)
    } catch (error) {
      setMailError(error instanceof Error ? error.message : 'E-Mail-Entwurf konnte nicht erstellt werden.')
    } finally { setBusy(false); actionLock.current = false }
  }

  function backToInvoiceList() {
    navigate('/revenue?tab=rechnungen')
  }

  const pdfUrl = invoiceId ? eigeneRechnungPdfUrl(invoiceId) : ''
  const eInvoiceUrl = invoiceId ? eigeneRechnungXmlUrl(invoiceId) : ''
  const stepLabel = step === 'form'
    ? 'Neue Rechnung erfassen'
    : step === 'draft'
      ? 'Entwurf prüfen'
      : 'Vorschau und Versand'

  return (
    <PageContainer title="Rechnung erstellen" description="Ausgangsrechnung erstellen, prüfen und als E-Mail-Entwurf vorbereiten">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, marginBottom: 14, flexWrap: 'wrap' }}>
        <IconButton onClick={backToInvoiceList} title="Zurück zur Rechnungsliste">
          <ArrowLeft size={16} /> Zurück zu Rechnungen
        </IconButton>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, color: 'var(--color-text-muted)', fontSize: 13, fontWeight: 800 }}>
          <FileText size={16} />
          <span>{stepLabel}</span>
        </div>
      </div>
      {befunde.length > 0 && <ul role="alert" style={{ color: 'var(--color-warning)' }}>{befunde.map((text, i) => <li key={i}>{text}</li>)}</ul>}
      {step === 'form' ? (
        <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: 16 }}>
          {entwuerfeError && <p role="alert">Offene Entwürfe konnten nicht geladen werden.</p>}
          {entwuerfe.length > 0 && <section style={fieldsetStyle()}>
            <h2 style={{ fontSize: 16, marginBottom: 8 }}>Offene Entwürfe</h2>
            {entwuerfe.map(entwurf => <div key={entwurf.id} style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 12, padding: '6px 0' }}>
              <span style={{ flex: 1 }}>{entwurf.customer_name}</span>
              <strong>{fmtEur(entwurf.brutto)}</strong>
              <span style={{ color: 'var(--color-text-muted)', fontSize: 12 }}>Geändert: {entwurf.updated_at}</span>
              <IconButton disabled={busy} onClick={() => { void openDraft(entwurf.id) }}>Öffnen</IconButton>
              <button type="button" disabled={busy} onClick={() => { void deleteDraft(entwurf.id) }} style={{ border: 'none', background: 'var(--color-surface)', color: 'var(--color-danger)', cursor: 'pointer' }}>Löschen</button>
            </div>)}
          </section>}
          <fieldset disabled={busy} style={{ border: 0, padding: 0, margin: 0, minWidth: 0, display: 'grid', gridTemplateColumns: 'minmax(0, 1fr)', gap: 16 }}>
          <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
            <div style={{ display: 'inline-flex', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', overflow: 'hidden' }}>
              {(['brutto', 'netto'] as PriceMode[]).map(mode => (
                <button
                  key={mode}
                  type="button"
                  onClick={() => setPriceMode(mode)}
                  style={{
                    border: 'none',
                    borderRight: mode === 'brutto' ? '1px solid var(--color-border)' : 'none',
                    background: priceMode === mode ? 'var(--color-surface-raised)' : 'var(--color-surface)',
                    color: priceMode === mode ? 'var(--color-text-primary)' : 'var(--color-text-muted)',
                    fontWeight: 800,
                    padding: '9px 16px',
                    cursor: 'pointer',
                    textTransform: 'capitalize',
                  }}
                >
                  {mode}
                </button>
              ))}
            </div>
          </div>

          <section style={fieldsetStyle()}>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 320px), 1fr))', gap: 18 }}>
              <div style={{ display: 'grid', gap: 12 }}>
                <div>
                  <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, marginBottom: 6 }}>
                    <label style={{ ...labelStyle, marginBottom: 0 }}>Kunde</label>
                    <div style={{ display: 'inline-flex', gap: 2, padding: 2, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)' }}>
                      {([
                        ['existing', 'Bestehend'],
                        ['new', 'Neu'],
                      ] as const).map(([mode, label]) => (
                        <button
                          key={mode}
                          type="button"
                          onClick={() => setCustomerMode(mode)}
                          style={{
                            height: 28,
                            padding: '0 10px',
                            border: 'none',
                            borderRadius: 'var(--radius-sm)',
                            background: customerMode === mode ? 'var(--color-surface-raised)' : 'var(--color-surface)',
                            color: 'var(--color-text-secondary)',
                            fontFamily: 'inherit',
                            fontSize: 12,
                            fontWeight: 800,
                            cursor: 'pointer',
                          }}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  </div>
                  {customerMode === 'existing' ? (
                    <select value={customerId} onChange={e => setCustomerId(e.target.value)} style={{ ...inputStyle, cursor: 'pointer' }}>
                      <option value="">Bitte wählen...</option>
                      {selectedCustomer && !customers.some(c => c.id === selectedCustomer.id) && <option value={selectedCustomer.id}>{selectedCustomer.display_name || selectedCustomer.name}</option>}
                      {customers.map(c => <option key={c.id} value={c.id}>{c.display_name || c.name}</option>)}
                    </select>
                  ) : (
                    <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1.2fr) minmax(0, 0.8fr)', gap: 8 }}>
                      <input value={newCustomer.name} onChange={e => setNewCustomer(prev => ({ ...prev, name: e.target.value }))} placeholder="Name oder Firma" style={inputStyle} />
                      <input value={newCustomer.contact_person} onChange={e => setNewCustomer(prev => ({ ...prev, contact_person: e.target.value }))} placeholder="Kontaktperson" style={inputStyle} />
                      <input type="email" value={newCustomer.email} onChange={e => setNewCustomer(prev => ({ ...prev, email: e.target.value }))} placeholder="E-Mail" style={inputStyle} />
                      <input value={newCustomer.phone} onChange={e => setNewCustomer(prev => ({ ...prev, phone: e.target.value }))} placeholder="Telefon" style={inputStyle} />
                    </div>
                  )}
                </div>
                <div>
                  <label style={labelStyle}>Rechnungsadresse</label>
                  <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1fr) 90px minmax(0, 0.8fr) 72px', gap: 8 }}>
                    <input value={address.strasse} onChange={e => setAddress(prev => ({ ...prev, strasse: e.target.value }))} placeholder="Straße und Hausnummer" style={{ ...inputStyle, gridColumn: '1 / span 4' }} />
                    <input value={address.plz} onChange={e => setAddress(prev => ({ ...prev, plz: e.target.value }))} placeholder="PLZ" style={inputStyle} />
                    <input value={address.ort} onChange={e => setAddress(prev => ({ ...prev, ort: e.target.value }))} placeholder="Ort" style={{ ...inputStyle, gridColumn: '2 / span 2' }} />
                    <select value={address.land || 'DE'} onChange={e => setAddress(prev => ({ ...prev, land: e.target.value }))} style={{ ...inputStyle, cursor: 'pointer' }} aria-label="Land">
                      {WORLD_COUNTRIES.map(country => (
                        <option key={country.code} value={country.code}>{country.code}</option>
                      ))}
                    </select>
                  </div>
                </div>
              </div>
              <div style={{ display: 'grid', gap: 12, alignContent: 'start' }}>
                <div>
                  <label htmlFor="leistungsdatum" style={labelStyle}>Leistungsdatum</label>
                  <input id="leistungsdatum" type="date" required value={date} onChange={e => setDate(e.target.value)} style={inputStyle} />
                </div>
              </div>
            </div>
          </section>

          <section style={fieldsetStyle()}>
            <div style={{ display: 'grid', gap: 12 }}>
              <div>
                <label style={labelStyle}>Belegtitel</label>
                <input value={title} onChange={e => setTitle(e.target.value)} style={inputStyle} />
              </div>
              <div>
                <label style={labelStyle}>Einleitungstext</label>
                <input value="Unsere Lieferungen/Leistungen stellen wir Ihnen wie folgt in Rechnung." readOnly style={{ ...inputStyle, color: 'var(--color-text-muted)' }} />
              </div>
            </div>
          </section>

          <section style={fieldsetStyle()}>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 190px), 1fr))', gap: 12, alignItems: 'end' }}>
              <div>
                <label style={labelStyle}>Kundentyp</label>
                <div style={{ display: 'inline-flex', gap: 2, padding: 2, borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)' }}>
                  {([
                    ['b2c', 'B2C'],
                    ['b2b', 'B2B'],
                  ] as const).map(([value, label]) => (
                    <button
                      key={value}
                      type="button"
                      onClick={() => setCustomerKind(value)}
                      style={{
                        height: 32,
                        minWidth: 58,
                        padding: '0 10px',
                        border: 'none',
                        borderRadius: 'var(--radius-sm)',
                        background: customerKind === value ? 'var(--color-surface-raised)' : 'var(--color-surface)',
                        color: 'var(--color-text-secondary)',
                        fontFamily: 'inherit',
                        fontSize: 13,
                        fontWeight: 850,
                        cursor: 'pointer',
                      }}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <label style={labelStyle}>Rechnungsland</label>
                <select
                  value={address.land || vatDecision.countryCode}
                  onChange={e => setAddress(prev => ({ ...prev, land: e.target.value }))}
                  style={{ ...inputStyle, cursor: 'pointer' }}
                >
                  {WORLD_COUNTRIES.map(country => (
                    <option key={country.code} value={country.code}>{country.code} · {country.name}</option>
                  ))}
                </select>
              </div>
              <div>
                <label style={labelStyle}>Käufer-USt-IdNr.</label>
                <input
                  value={buyerVatId}
                  onChange={e => setBuyerVatId(e.target.value)}
                  placeholder={customerKind === 'b2b' ? 'z.B. ATU...' : 'Optional'}
                  style={{
                    ...inputStyle,
                    borderColor: reverseChargeNeedsVatId && !buyerVatId.trim() ? 'var(--color-danger)' : 'var(--color-border)',
                  }}
                />
              </div>
              <div>
                <label htmlFor="steuerfall" style={labelStyle}>Steuerfall</label>
                <select id="steuerfall" value={steuerfall} onChange={e => setChosenSteuerfall(e.target.value as Steuerfall)} style={inputStyle}>
                  {steuerfaelle.map(option => <option key={option.id} value={option.id} disabled={option.gesperrt} title={option.gesperrt ? option.hinweis ?? 'Steuerfall gesperrt' : undefined}>{option.label}</option>)}
                </select>
                {steuerfallOption?.hinweis && <div style={{ fontSize: 12, marginTop: 5, color: 'var(--color-text-muted)' }}>{steuerfallOption.hinweis}</div>}
                {steuerfaelleError && <div role="alert">Steuerfälle konnten nicht geladen werden.</div>}
              </div>
            </div>
          </section>

          <section style={fieldsetStyle()}>
            <div style={{ display: 'grid', gap: 8, overflowX: 'auto' }}>
              {positions.map((pos, i) => (
                <div key={i} style={{ minWidth: 850, display: 'grid', gridTemplateColumns: '34px minmax(260px, 1fr) 90px 120px 96px 96px 34px', gap: 8, alignItems: 'center' }}>
                  <div style={{ width: 28, height: 28, borderRadius: 999, background: 'var(--color-text-primary)', color: 'var(--color-surface)', display: 'grid', placeItems: 'center', fontSize: 12, fontWeight: 800 }}>{i + 1}</div>
                  <div style={{ display: 'grid', gap: 6 }}>
                    <select
                      value={productSelectValue(pos.description, productOptions)}
                      onChange={e => selectProduct(i, e.target.value)}
                      style={{ ...inputStyle, cursor: 'pointer' }}
                      aria-label={`Produkt für Position ${i + 1}`}
                    >
                      {productOptions.map(product => (
                        <option key={product.id} value={product.id}>{product.name}</option>
                      ))}
                      <option value={CUSTOM_PRODUCT_VALUE}>Freitext / eigener Artikel</option>
                    </select>
                    <input value={pos.description} onChange={e => updatePos(i, { description: e.target.value })} placeholder="Bezeichnung auf der Rechnung" style={inputStyle} />
                  </div>
                  <input aria-label={`Menge für Position ${i + 1}`} type="number" min={0.001} step={0.001} value={pos.quantity} onChange={e => updatePos(i, { quantity: Number(e.target.value) || 1 })} style={{ ...inputStyle, textAlign: 'right' }} />
                  <input aria-label={`Einzelpreis für Position ${i + 1}`} type="number" min={0} step="any" value={pos.unit_price} onChange={e => updatePos(i, { unit_price: Number(e.target.value) || 0 })} style={{ ...inputStyle, textAlign: 'right' }} />
                  <select aria-label={`Umsatzsteuer für Position ${i + 1}`} value={pos.ust_rate} onChange={e => updatePos(i, { ust_rate: Number(e.target.value) })} style={{ ...inputStyle, cursor: 'pointer' }}>
                    {vatOptions.map(option => (
                      <option key={option.value} value={option.value}>{option.label}</option>
                    ))}
                  </select>
                  <div style={{ textAlign: 'right', fontWeight: 800, fontVariantNumeric: 'tabular-nums' }}>{fmtEur(zeilen[i] ?? 0)}</div>
                  <IconButton title="Position löschen" variant="danger" disabled={positions.length === 1} onClick={() => setPositions(prev => prev.filter((_, idx) => idx !== i))}>
                    <Trash2 size={15} />
                  </IconButton>
                </div>
              ))}
            </div>
            <div style={{ display: 'flex', justifyContent: 'center', gap: 10, marginTop: 16 }}>
              <IconButton variant="primary" onClick={() => setPositions(prev => [...prev, { ...EMPTY_POS, ust_rate: steuerfall === 'inland' ? 0.19 : 0 }])}>
                <Plus size={16} /> Artikel
              </IconButton>
              <IconButton onClick={() => setPositions(prev => [...prev, { ...EMPTY_POS, description: 'Freitext', ust_rate: steuerfall === 'inland' ? 0.19 : 0 }])}>
                <FileText size={16} /> Freitext
              </IconButton>
            </div>
            <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 18 }}>
              <div style={{ width: 'min(310px, 100%)', background: 'var(--color-surface-raised)', borderRadius: 'var(--radius-card)', padding: 16 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13, color: 'var(--color-text-muted)' }}><span>Summe (Netto)</span><strong>{fmtEur(summary.netto)}</strong></div>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13, color: 'var(--color-text-muted)' }}><span>USt.</span><strong>{fmtEur(summary.ust)}</strong></div>
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: 12, fontSize: 'clamp(15px, 4vw, 24px)', fontWeight: 900, borderTop: '1px solid var(--color-border)', paddingTop: 8, marginTop: 8, whiteSpace: 'nowrap' }}><span>Gesamtbetrag</span><span>{fmtEur(summary.brutto)}</span></div>
              </div>
            </div>
          </section>

          <section style={fieldsetStyle()}>
            <div style={{ display: 'grid', gap: 12 }}>
              <div>
                <label style={labelStyle} htmlFor="zahlungsziel">Zahlungsziel (Tage)</label>
                <input id="zahlungsziel" type="number" min={0} max={365} step={1} required value={Number.isNaN(zahlungszielTage) ? '' : zahlungszielTage} onChange={e => setZahlungszielTage(e.target.value === '' ? NaN : Number(e.target.value))} style={inputStyle} />
              </div>
              <div>
                <label style={labelStyle}>Nachbemerkung</label>
                <input value={notes} onChange={e => setNotes(e.target.value)} style={inputStyle} />
              </div>

            </div>
          </section>

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 12 }}>
            <button
              type="button"
              onClick={() => { void saveDraft() }}
              disabled={!canSubmit || busy}
              style={{
                border: 'none',
                borderRadius: 'var(--radius-md)',
                background: canSubmit ? 'var(--color-primary-600)' : 'var(--color-border)',
                color: 'var(--color-surface)',
                padding: '10px 18px',
                fontWeight: 900,
                cursor: canSubmit ? 'pointer' : 'default',
              }}
            >
              {busy ? 'Speichert...' : 'Entwurf speichern'}
            </button>
          </div>
        </fieldset>
        </div>
      ) : step === 'draft' && draft ? (
        <section style={fieldsetStyle()}>
          <h2 style={{ fontSize: 24, margin: '0 0 12px' }}>{draft.titel || 'Entwurf'}</h2>
          <p>{draft.customer_name} · Leistungsdatum: {draft.leistungsdatum}</p>
          <div style={{ overflowX: 'auto', margin: '16px 0' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left' }}>
              <thead><tr><th>Position</th><th>Menge</th><th>Einheit</th><th>Einzelpreis netto</th><th>USt.</th></tr></thead>
              <tbody>{draft.positionen.map((pos, i) => <tr key={i} style={{ borderTop: '1px solid var(--color-border)' }}>
                <td style={{ padding: '10px 0' }}>{pos.description}</td><td>{pos.quantity}</td><td>{pos.einheit}</td><td>{fmtEinzelpreis(pos.unit_price_netto)}</td><td>{formatVatRate(pos.ust_rate)}</td>
              </tr>)}</tbody>
            </table>
          </div>
          <div style={{ display: 'flex', gap: 24, flexWrap: 'wrap', marginBottom: 16 }}>
            <span>Netto: <strong>{fmtEur(draft.netto)}</strong></span><span>USt.: <strong>{fmtEur(draft.ust)}</strong></span><span>Brutto: <strong>{fmtEur(draft.brutto)}</strong></span>
          </div>
          <p>Zahlungsziel: {draft.zahlungsziel_tage} Tage</p>
          {draft.notiz && <p style={{ whiteSpace: 'pre-wrap' }}>{draft.notiz}</p>}
          {draft.befunde.length > 0 && <ul style={{ color: 'var(--color-warning)' }}>{draft.befunde.map((text, i) => <li key={i}>{text}</li>)}</ul>}
          <div style={{ display: 'flex', gap: 8, marginTop: 16 }}>
            <IconButton disabled={busy} onClick={() => { setBefunde([]); setStep('form') }}><ArrowLeft size={16} /> Bearbeiten</IconButton>
            <button type="button" disabled={busy || draft.befunde.length > 0} title={draft.befunde.join('; ') || undefined} onClick={() => { void finalizeDraft() }} style={{ ...inputStyle, width: 'auto', display: 'inline-flex', gap: 6, alignItems: 'center', background: busy || draft.befunde.length ? 'var(--color-border)' : 'var(--color-primary-600)', color: 'var(--color-cta-fg)', fontWeight: 800 }}>
              <CheckCircle2 size={16} /> {busy ? 'Finalisiert...' : 'Finalisieren'}
            </button>
          </div>
        </section>
      ) : (
        <section style={{ ...fieldsetStyle(), display: 'grid', gap: 16 }}>
          <h2 style={{ fontSize: 32, margin: 0 }}>{invoice?.nummer}</h2>
          {hinweis && <p style={{ margin: 0, color: 'var(--color-warning)' }}>{hinweis}</p>}
          <div style={{ display: 'flex', gap: 16 }}>
            <a href={pdfUrl} download style={{ color: 'var(--color-primary-600)' }}>PDF</a>
            <a href={eInvoiceUrl} download style={{ color: 'var(--color-primary-600)' }}>E-Rechnung XML</a>
          </div>
          <form onSubmit={e => { e.preventDefault(); void downloadEmailDraft() }} style={{ display: 'grid', gap: 12 }}>
            <h3 style={{ margin: 0 }}>Versand-Entwurf</h3>
            {mailDefaultsError && <p role="alert">Versand-Vorgaben konnten nicht geladen werden.</p>}
            <label style={labelStyle}>An<input type="email" required value={mailTo} onChange={e => setMailTo(e.target.value)} style={inputStyle} /></label>
            <label style={labelStyle}>Betreff<input required value={mailSubject} onChange={e => setMailSubject(e.target.value)} style={inputStyle} /></label>
            <label style={labelStyle}>Text<textarea required value={mailBody} onChange={e => setMailBody(e.target.value)} style={{ ...inputStyle, minHeight: 200, resize: 'vertical' }} /></label>
            {mailError && <p role="alert" style={{ color: 'var(--color-danger)' }}>{mailError}</p>}
            <button type="submit" disabled={busy || !mailTo.trim() || !mailSubject.trim() || !mailBody.trim()} style={{ ...inputStyle, width: 'fit-content', background: 'var(--color-primary-600)', color: 'var(--color-cta-fg)', fontWeight: 800 }}>
              <Download size={16} style={{ verticalAlign: 'middle' }} /> E-Mail-Entwurf (.eml) herunterladen
            </button>
          </form>
          {pdfSha256 && <div style={{ fontSize: 12, overflowWrap: 'anywhere' }}>PDF SHA-256: {pdfSha256}</div>}
        </section>
      )}
    </PageContainer>
  )
}
