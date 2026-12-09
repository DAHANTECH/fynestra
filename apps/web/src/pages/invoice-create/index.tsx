import { apiClient, apiUrl } from '@/lib/api/client'
import { useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQueryClient } from '@tanstack/react-query'
import {
  ArrowLeft, CheckCircle2, Copy, Download, ExternalLink, FileCode2, FileText, Mail, Plus, Trash2, X,
} from 'lucide-react'
import { PageContainer } from '@/components/layout/PageContainer'
import { createCustomer, patchCustomer, useCustomersQuery } from '@/lib/api/customers'
import { invalidiereSteuerSichten } from '@/lib/api/taxReport'
import {
  useCreateInvoice,
  useInvoiceDetailQuery,
  useInvoiceEmailDraftDefaultsQuery,
  useInvoicePaymentOptionsQuery,
  useInvoiceProductsQuery,
  useNextInvoiceNumber,
} from '@/lib/api/invoices'
import type { InvoiceProductOption } from '@/lib/api/invoices'
import {
  WORLD_COUNTRIES,
  formatVatRate,
  invoiceCustomerKindFromVatId,
  normalizeCountryCode,
  resolveInvoiceVat,
  resolveProductInvoiceVatRate,
  resolveVatRateForRegimeChange,
  vatRateOptions,
  type InvoiceCustomerKind,
} from '@/lib/tax/invoiceVat'
import { fmtEur } from '@/lib/format'
import {
  buildInvoiceBody,
  canCreateInvoice,
  composeInvoiceNotes,
  netPriceFromInput,
  summarizeDraft,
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
  return new Date().toISOString().slice(0, 10)
}

function fieldsetStyle(): CSSProperties {
  return {
    background: 'var(--color-surface)',
    border: '1px solid var(--color-border)',
    borderRadius: 'var(--radius-card)',
    padding: 18,
    boxShadow: '0 1px 2px rgba(0,0,0,0.04)',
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
  const [invoiceNumber, setInvoiceNumber] = useState('')
  const [title, setTitle] = useState('Rechnung')
  const [paymentTerm, setPaymentTerm] = useState('Zahlbar sofort, rein netto')
  const [notes, setNotes] = useState('Vielen Dank für die gute Zusammenarbeit.')
  const [positions, setPositions] = useState<DraftPosition[]>([{ ...EMPTY_POS }])
  const [mailOpen, setMailOpen] = useState(false)
  const [mailTo, setMailTo] = useState('')
  const [mailSubject, setMailSubject] = useState('')
  const [mailBody, setMailBody] = useState('')
  const [mailError, setMailError] = useState<string | null>(null)
  const [copied, setCopied] = useState<string | null>(null)

  const dateYear = Number(date.slice(0, 4)) || new Date().getFullYear()
  const { data: customers = [] } = useCustomersQuery({ status: 'active', limit: 1000 })
  const { data: productData = [] } = useInvoiceProductsQuery()
  const { data: nextNr } = useNextInvoiceNumber(dateYear)
  const createMut = useCreateInvoice()
  const queryClient = useQueryClient()
  const { data: invoice } = useInvoiceDetailQuery(invoiceId)
  const { data: paymentOptions } = useInvoicePaymentOptionsQuery(invoiceId)
  const { data: mailDefaults } = useInvoiceEmailDraftDefaultsQuery(invoiceId)

  const selectedCustomer = customers.find(c => c.id === customerId)
  const productOptions = useMemo(() => productData, [productData])
  const vatDecision = useMemo(() => resolveInvoiceVat(address.land, customerKind), [address.land, customerKind])
  const vatDecisionKey = `${vatDecision.countryCode}:${vatDecision.customerKind}:${vatDecision.basis}:${vatDecision.rate}`
  const previousVatDecisionRef = useRef(vatDecision)
  const vatOptions = useMemo(() => vatRateOptions(vatDecision), [vatDecision])
  const summary = useMemo(() => summarizeDraft(positions, priceMode), [positions, priceMode])
  const customerReady = customerMode === 'new' ? newCustomer.name.trim() : customerId
  const reverseChargeNeedsVatId = vatDecision.basis === 'eu-b2b-reverse-charge'
  const buyerVatIdReady = !reverseChargeNeedsVatId || Boolean(buyerVatId.trim())
  const canSubmit = canCreateInvoice({ customerId: customerReady, date, positions }) && buyerVatIdReady
  const recipientName = customerMode === 'new'
    ? newCustomer.name.trim()
    : selectedCustomer?.display_name || selectedCustomer?.name || ''
  const recipientAddress = [
    recipientName,
    address.strasse,
    `${address.plz} ${address.ort}`.trim(),
    address.land,
  ].filter(Boolean).join('\n')

  useEffect(() => {
    if (nextNr?.suggestion && !invoiceNumber) setInvoiceNumber(nextNr.suggestion)
  }, [nextNr?.suggestion, invoiceNumber])

  useEffect(() => {
    if (!mailDefaults) return
    setMailTo(mailDefaults.to_email ?? '')
    setMailSubject(mailDefaults.subject)
    setMailBody(mailDefaults.body)
  }, [mailDefaults])

  useEffect(() => {
    if (customerMode !== 'existing') {
      setBuyerVatId('')
      return
    }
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
    const previousDecision = previousVatDecisionRef.current
    if (previousDecision.basis === vatDecision.basis && previousDecision.rate === vatDecision.rate) {
      previousVatDecisionRef.current = vatDecision
      return
    }
    setPositions(prev => prev.map(position => {
      const matchingProduct = productOptions.find(product => product.name === position.description)
      const nextRate = resolveVatRateForRegimeChange(
        position.ust_rate,
        previousDecision,
        vatDecision,
        matchingProduct?.ust_rate,
      )
      if (nextRate === null) return position
      const netPrice = priceMode === 'brutto'
        ? netPriceFromInput(position.unit_price, position.ust_rate, 'brutto')
        : position.unit_price
      return {
        ...position,
        unit_price: priceMode === 'brutto' ? Math.round(netPrice * (1 + nextRate) * 100) / 100 : position.unit_price,
        ust_rate: nextRate,
      }
    }))
    previousVatDecisionRef.current = vatDecision
  }, [productOptions, vatDecisionKey, vatDecision.rate])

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
    const rate = resolveProductInvoiceVatRate(product.ust_rate, vatDecision)
    const unitPrice = priceMode === 'brutto'
      ? Math.round(product.default_price_netto * (1 + rate) * 100) / 100
      : product.default_price_netto
    updatePos(i, {
      description: product.name,
      unit_price: unitPrice,
      ust_rate: rate,
    })
  }

  function openDraftPreview() {
    if (!canSubmit) return
    setStep('draft')
  }

  async function createFinalInvoice() {
    if (!canSubmit) return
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
      setCustomerId(createdCustomer.id)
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
    const body = buildInvoiceBody({
      customerId: invoiceCustomerId,
      date,
      invoiceNumber,
      title,
      notes: composeInvoiceNotes(paymentTerm, notes, vatDecision.invoiceNote),
      positions,
      mode: priceMode,
    })
    const created = await createMut.mutateAsync(body)
    setInvoiceId(created.id)
    setStep('delivery')
  }

  async function copyText(id: string, value: string) {
    await navigator.clipboard.writeText(value)
    setCopied(id)
    window.setTimeout(() => setCopied(current => (current === id ? null : current)), 1600)
  }

  async function downloadEmailDraft() {
    if (!invoiceId) return
    setMailError(null)
    try {
      const response = await apiClient.response(`/invoices/${invoiceId}/email-draft.eml`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ to_email: mailTo, subject: mailSubject, body: mailBody }),
      })
      if (!response.ok) throw new Error(await response.text())
      const blob = await response.blob()
      downloadBlob(blob, `Rechnung_${invoice?.invoice_number ?? invoiceId}.eml`)
    } catch {
      setMailError('E-Mail-Entwurf konnte nicht erstellt werden.')
    }
  }

  function backToInvoiceList() {
    navigate('/revenue?tab=rechnungen')
  }

  const pdfUrl = invoiceId ? apiUrl(`/invoices/${invoiceId}/pdf`) : ''
  const eInvoiceUrl = invoiceId ? apiUrl(`/invoices/${invoiceId}/zugferd.xml`) : ''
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
      {step === 'form' ? (
        <div style={{ display: 'grid', gap: 16 }}>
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
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 18 }}>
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
                            background: customerMode === mode ? 'var(--color-primary-600)' : 'transparent',
                            color: customerMode === mode ? 'var(--color-cta-fg)' : 'var(--color-text-secondary)',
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
                  <label style={labelStyle}>Rechnungsnummer</label>
                  <input value={invoiceNumber} onChange={e => setInvoiceNumber(e.target.value)} placeholder={nextNr?.suggestion ?? 'Wird automatisch vergeben'} style={inputStyle} />
                </div>
                <div>
                  <label style={labelStyle}>Datum</label>
                  <input type="date" value={date} onChange={e => { setDate(e.target.value); setInvoiceNumber('') }} style={inputStyle} />
                </div>
                <div>
                  <label style={labelStyle}>Lieferung oder Leistung</label>
                  <input value="Kein Lieferdatum" readOnly style={{ ...inputStyle, color: 'var(--color-text-muted)' }} />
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
            <div style={{ display: 'grid', gridTemplateColumns: '0.85fr 1.1fr 1.1fr 1.4fr', gap: 12, alignItems: 'end' }}>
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
                        background: customerKind === value ? 'var(--color-primary-600)' : 'transparent',
                        color: customerKind === value ? 'var(--color-cta-fg)' : 'var(--color-text-secondary)',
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
                    borderColor: reverseChargeNeedsVatId && !buyerVatId.trim() ? 'var(--color-danger, #dc2626)' : 'var(--color-border)',
                  }}
                />
              </div>
              <div style={{ display: 'grid', gap: 4, padding: '9px 11px', borderRadius: 'var(--radius-md)', background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
                <strong style={{ fontSize: 13, color: 'var(--color-text-primary)' }}>{vatDecision.label}</strong>
                <span style={{ fontSize: 12, color: 'var(--color-text-muted)', lineHeight: 1.35 }}>{vatDecision.hint}</span>
                {reverseChargeNeedsVatId && !buyerVatId.trim() && (
                  <span style={{ fontSize: 12, color: 'var(--color-danger, #dc2626)', fontWeight: 800 }}>
                    Für EU-B2B Reverse Charge ist die Käufer-USt-IdNr. erforderlich.
                  </span>
                )}
              </div>
            </div>
          </section>

          <section style={fieldsetStyle()}>
            <div style={{ display: 'grid', gap: 8 }}>
              {positions.map((pos, i) => (
                <div key={i} style={{ display: 'grid', gridTemplateColumns: '34px minmax(260px, 1fr) 90px 120px 96px 96px 34px', gap: 8, alignItems: 'center' }}>
                  <div style={{ width: 28, height: 28, borderRadius: 999, background: 'var(--color-text-primary)', color: 'var(--color-surface)', display: 'grid', placeItems: 'center', fontSize: 12, fontWeight: 800 }}>{i + 1}</div>
                  <div style={{ display: 'grid', gap: 6 }}>
                    <select
                      value={productSelectValue(pos.description, productOptions)}
                      onChange={e => selectProduct(i, e.target.value)}
                      style={{ ...inputStyle, cursor: 'pointer' }}
                      aria-label={`Produkt fuer Position ${i + 1}`}
                    >
                      {productOptions.map(product => (
                        <option key={product.id} value={product.id}>{product.name}</option>
                      ))}
                      <option value={CUSTOM_PRODUCT_VALUE}>Freitext / eigener Artikel</option>
                    </select>
                    <input value={pos.description} onChange={e => updatePos(i, { description: e.target.value })} placeholder="Bezeichnung auf der Rechnung" style={inputStyle} />
                  </div>
                  <input type="number" min={0.001} step={0.001} value={pos.quantity} onChange={e => updatePos(i, { quantity: Number(e.target.value) || 1 })} style={{ ...inputStyle, textAlign: 'right' }} />
                  <input type="number" min={0} step={0.01} value={pos.unit_price} onChange={e => updatePos(i, { unit_price: Number(e.target.value) || 0 })} style={{ ...inputStyle, textAlign: 'right' }} />
                  <select value={pos.ust_rate} onChange={e => updatePos(i, { ust_rate: Number(e.target.value) })} style={{ ...inputStyle, cursor: 'pointer' }}>
                    {vatOptions.map(option => (
                      <option key={option.value} value={option.value}>{option.label}</option>
                    ))}
                  </select>
                  <div style={{ textAlign: 'right', fontWeight: 800, fontVariantNumeric: 'tabular-nums' }}>{fmtEur(summarizeDraft([pos], priceMode).brutto)}</div>
                  <IconButton title="Position löschen" variant="danger" disabled={positions.length === 1} onClick={() => setPositions(prev => prev.filter((_, idx) => idx !== i))}>
                    <Trash2 size={15} />
                  </IconButton>
                </div>
              ))}
            </div>
            <div style={{ display: 'flex', justifyContent: 'center', gap: 10, marginTop: 16 }}>
              <IconButton variant="primary" onClick={() => setPositions(prev => [...prev, { ...EMPTY_POS, ust_rate: vatDecision.rate }])}>
                <Plus size={16} /> Artikel
              </IconButton>
              <IconButton onClick={() => setPositions(prev => [...prev, { ...EMPTY_POS, description: 'Freitext', ust_rate: vatDecision.rate }])}>
                <FileText size={16} /> Freitext
              </IconButton>
            </div>
            <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 18 }}>
              <div style={{ minWidth: 310, background: 'var(--color-surface-raised)', borderRadius: 'var(--radius-card)', padding: 16 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13, color: 'var(--color-text-muted)' }}><span>Summe (Netto)</span><strong>{fmtEur(summary.netto)}</strong></div>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 13, color: 'var(--color-text-muted)' }}><span>USt.</span><strong>{fmtEur(summary.ust)}</strong></div>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 24, fontWeight: 900, borderTop: '1px solid var(--color-border)', paddingTop: 8, marginTop: 8 }}><span>Gesamtbetrag</span><span>{fmtEur(summary.brutto)}</span></div>
              </div>
            </div>
          </section>

          <section style={fieldsetStyle()}>
            <div style={{ display: 'grid', gap: 12 }}>
              <div>
                <label style={labelStyle}>Zahlungsbedingung</label>
                <input value={paymentTerm} onChange={e => setPaymentTerm(e.target.value)} style={inputStyle} />
              </div>
              <div>
                <label style={labelStyle}>Nachbemerkung</label>
                <input value={notes} onChange={e => setNotes(e.target.value)} style={inputStyle} />
              </div>
              <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, 1fr)', gap: 14 }}>
                {[
                  ['PayPal.Me', 'QR-Code falls PayPal.Me im Firmenprofil hinterlegt ist'],
                  ['Überweisung', 'EPC-QR-Code aus IBAN/BIC im Firmenprofil'],
                  ['Beleg übersetzen', 'Noch nicht aktiv'],
                ].map(([h, t], idx) => (
                  <div key={h} style={{ background: 'var(--color-surface-raised)', borderRadius: 'var(--radius-card)', padding: 16, border: '1px solid var(--color-border)' }}>
                    <div style={{ fontWeight: 800, marginBottom: 4 }}>{h}</div>
                    <div style={{ fontSize: 12, color: 'var(--color-text-muted)' }}>{t}</div>
                    <div style={{ marginTop: 12, display: 'flex', justifyContent: 'flex-end' }}>
                      <span style={{ width: 38, height: 20, borderRadius: 999, background: idx < 2 ? 'var(--color-primary-600)' : 'var(--color-border)', display: 'inline-block' }} />
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </section>

          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 12 }}>
            <button
              type="button"
              onClick={openDraftPreview}
              disabled={!canSubmit}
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
              Vorschau prüfen
            </button>
          </div>
        </div>
      ) : step === 'draft' ? (
        <div style={{ display: 'grid', gap: 16 }}>
          <section style={{ ...fieldsetStyle(), borderColor: 'var(--color-primary-600)' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'start', gap: 18, marginBottom: 18 }}>
              <div>
                <div style={{ fontSize: 12, fontWeight: 900, color: 'var(--color-primary-600)', textTransform: 'uppercase', letterSpacing: '0.06em' }}>Entwurf</div>
                <h2 style={{ margin: '4px 0 4px', fontSize: 24, fontWeight: 900 }}>Noch nicht gespeichert</h2>
                <div style={{ color: 'var(--color-text-muted)', fontSize: 13 }}>Prüfe Kundendaten, Positionen und Summe. Erst der Button "Rechnung final erstellen" legt die Rechnung an.</div>
              </div>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
                <IconButton onClick={() => setStep('form')}>
                  <ArrowLeft size={16} /> Bearbeiten
                </IconButton>
                <IconButton onClick={backToInvoiceList} title="Entwurf verwerfen und zurück zur Rechnungsliste">
                  <X size={16} /> Verwerfen
                </IconButton>
                <IconButton variant="primary" disabled={createMut.isPending} onClick={() => { void createFinalInvoice() }}>
                  <CheckCircle2 size={16} /> {createMut.isPending ? 'Erstellt...' : 'Rechnung final erstellen'}
                </IconButton>
              </div>
            </div>
            {createMut.isError && <div style={{ color: 'var(--color-danger)', fontSize: 13, marginBottom: 12 }}>Rechnung konnte nicht gespeichert werden.</div>}
            <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0, 1.35fr) minmax(280px, 0.65fr)', gap: 18 }}>
              <div style={{ display: 'grid', gap: 14 }}>
                <div>
                  <div style={{ fontSize: 11, color: 'var(--color-text-muted)', fontWeight: 800, textTransform: 'uppercase', letterSpacing: '0.05em' }}>Empfänger:in</div>
                  <div style={{ whiteSpace: 'pre-line', lineHeight: 1.55, marginTop: 5 }}>
                    {recipientAddress || 'Noch keine Empfaengeradresse erfasst'}
                  </div>
                </div>
                <div style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)', overflow: 'hidden' }}>
                  <div style={{ display: 'grid', gridTemplateColumns: '1fr 80px 110px 90px 110px', gap: 8, background: 'var(--color-surface-raised)', padding: '8px 12px', fontSize: 11, color: 'var(--color-text-muted)', fontWeight: 800, textTransform: 'uppercase' }}>
                    <span>Position</span><span style={{ textAlign: 'right' }}>Menge</span><span style={{ textAlign: 'right' }}>Einzel</span><span style={{ textAlign: 'right' }}>USt</span><span style={{ textAlign: 'right' }}>Brutto</span>
                  </div>
                  {positions.map((pos, i) => (
                    <div key={i} style={{ display: 'grid', gridTemplateColumns: '1fr 80px 110px 90px 110px', gap: 8, padding: '10px 12px', borderTop: '1px solid var(--color-border)', alignItems: 'center' }}>
                      <span style={{ fontWeight: 700 }}>{pos.description}</span>
                      <span style={{ textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>{pos.quantity}</span>
                      <span style={{ textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>{fmtEur(pos.unit_price)}</span>
                      <span style={{ textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>{formatVatRate(pos.ust_rate)}</span>
                      <span style={{ textAlign: 'right', fontVariantNumeric: 'tabular-nums', fontWeight: 800 }}>{fmtEur(summarizeDraft([pos], priceMode).brutto)}</span>
                    </div>
                  ))}
                </div>
                <div style={{ color: 'var(--color-text-muted)', fontSize: 13, lineHeight: 1.5 }}>
                  <strong style={{ color: 'var(--color-text-primary)' }}>{paymentTerm}</strong>
                  {notes.trim() && <><br />{notes.trim()}</>}
                </div>
              </div>
              <aside style={{ background: 'var(--color-surface-raised)', borderRadius: 'var(--radius-card)', padding: 16, alignSelf: 'start', display: 'grid', gap: 12 }}>
                <div>
                  <div style={labelStyle}>Rechnungsnummer</div>
                  <div style={{ fontWeight: 900 }}>{invoiceNumber || nextNr?.suggestion || 'Wird beim Speichern vergeben'}</div>
                </div>
                <div>
                  <div style={labelStyle}>Datum</div>
                  <div style={{ fontWeight: 800 }}>{date}</div>
                </div>
                <div style={{ display: 'grid', gap: 7, borderTop: '1px solid var(--color-border)', paddingTop: 12 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', color: 'var(--color-text-muted)' }}><span>Netto</span><strong>{fmtEur(summary.netto)}</strong></div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', color: 'var(--color-text-muted)' }}><span>USt.</span><strong>{fmtEur(summary.ust)}</strong></div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 22, fontWeight: 900, borderTop: '1px solid var(--color-border)', paddingTop: 9 }}><span>Brutto</span><span>{fmtEur(summary.brutto)}</span></div>
                </div>
                <div style={{ fontSize: 12, lineHeight: 1.45, color: 'var(--color-text-muted)' }}>
                  {vatDecision.invoiceNote}
                </div>
              </aside>
            </div>
          </section>
        </div>
      ) : (
        <div style={{ display: 'grid', gridTemplateColumns: mailOpen ? '1fr minmax(360px, 460px)' : '1fr', gap: 18 }}>
          <div style={{ display: 'grid', gap: 12 }}>
            <div style={{ display: 'flex', justifyContent: 'flex-end', alignItems: 'center' }}>
              <div style={{ display: 'flex', gap: 8 }}>
                <a href={pdfUrl} download style={{ textDecoration: 'none' }}>
                  <IconButton variant="primary"><Download size={16} /> PDF</IconButton>
                </a>
                <a href={eInvoiceUrl} download style={{ textDecoration: 'none' }}>
                  <IconButton variant="primary" title="E-Rechnung als ZUGFeRD/Factur-X XML herunterladen">
                    <FileCode2 size={16} /> E-Rechnung
                  </IconButton>
                </a>
                <IconButton variant="primary" onClick={() => setMailOpen(true)}>
                  <Mail size={16} /> E-Mail-Entwurf
                </IconButton>
              </div>
            </div>
            <div style={{ ...fieldsetStyle(), minHeight: 720, padding: 0, overflow: 'hidden' }}>
              {pdfUrl ? (
                <iframe title="Rechnung PDF Vorschau" src={pdfUrl} style={{ width: '100%', height: 760, border: 'none', background: 'var(--color-surface)' }} />
              ) : null}
            </div>
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: 12 }}>
              {paymentOptions?.options.map(option => (
                <div key={option.kind} style={{ ...fieldsetStyle(), background: option.enabled ? 'var(--color-surface)' : 'var(--color-surface-raised)' }}>
                  <div style={{ fontWeight: 900 }}>{option.label}</div>
                  <div style={{ color: 'var(--color-text-muted)', fontSize: 13, marginTop: 4 }}>{option.enabled ? option.subtitle : option.warning}</div>
                  {option.url && <div style={{ color: 'var(--color-primary-600)', fontSize: 12, marginTop: 10, overflow: 'hidden', textOverflow: 'ellipsis' }}>{option.url}</div>}
                  {option.enabled && (
                    <div style={{ display: 'flex', gap: 8, marginTop: 12, flexWrap: 'wrap' }}>
                      {option.payload && (
                        <IconButton title="Zahlungsdaten kopieren" onClick={() => { void copyText(`${option.kind}-payload`, option.payload ?? '') }}>
                          <Copy size={15} /> {copied === `${option.kind}-payload` ? 'Kopiert' : 'Daten'}
                        </IconButton>
                      )}
                      {option.url && (
                        <>
                          <IconButton title="Link kopieren" onClick={() => { void copyText(`${option.kind}-url`, option.url ?? '') }}>
                            <Copy size={15} /> {copied === `${option.kind}-url` ? 'Kopiert' : 'Link'}
                          </IconButton>
                          <a href={option.url} target="_blank" rel="noreferrer" style={{ textDecoration: 'none' }}>
                            <IconButton title="Link öffnen"><ExternalLink size={15} /> Öffnen</IconButton>
                          </a>
                        </>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>

          {mailOpen && (
            <aside style={{ ...fieldsetStyle(), alignSelf: 'start', position: 'sticky', top: 16 }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 18 }}>
                <h2 style={{ fontSize: 22, fontWeight: 900 }}>E-Mail Versand</h2>
                <IconButton title="Schließen" onClick={() => setMailOpen(false)}><X size={16} /></IconButton>
              </div>
              <div style={{ display: 'grid', gap: 14 }}>
                <div>
                  <label style={labelStyle}>Empfänger:in</label>
                  <input type="email" value={mailTo} onChange={e => setMailTo(e.target.value)} placeholder="E-Mail-Adresse" style={inputStyle} />
                </div>
                <div>
                  <label style={labelStyle}>Vorlage</label>
                  <select style={{ ...inputStyle, cursor: 'pointer' }} defaultValue="standard">
                    <option value="standard">Standard-Vorlage</option>
                  </select>
                </div>
                <div>
                  <label style={labelStyle}>Betreff</label>
                  <input value={mailSubject} onChange={e => setMailSubject(e.target.value)} style={inputStyle} />
                </div>
                <textarea value={mailBody} onChange={e => setMailBody(e.target.value)} style={{ ...inputStyle, minHeight: 260, resize: 'vertical', lineHeight: 1.55 }} />
                <div>
                  <div style={{ fontSize: 18, fontWeight: 900, marginBottom: 8 }}>Anhang</div>
                  <div style={{ display: 'grid', gap: 7, color: 'var(--color-text-muted)' }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <FileText size={18} /> {mailDefaults?.filename ?? `Rechnung_${invoice?.invoice_number ?? invoiceId}.pdf`}
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                      <FileCode2 size={18} /> {mailDefaults?.e_invoice_filename ?? `E-Rechnung_${invoice?.invoice_number ?? invoiceId}.xml`}
                    </div>
                  </div>
                </div>
                {mailError && <div style={{ color: 'var(--color-danger)', fontSize: 13 }}>{mailError}</div>}
                <button
                  type="button"
                  onClick={downloadEmailDraft}
                  disabled={!mailTo || !mailSubject || !mailBody}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    gap: 8,
                    border: 'none',
                    borderRadius: 'var(--radius-md)',
                    background: mailTo && mailSubject && mailBody ? 'var(--color-primary-600)' : 'var(--color-border)',
                    color: 'var(--color-surface)',
                    padding: '11px 16px',
                    fontWeight: 900,
                    cursor: mailTo && mailSubject && mailBody ? 'pointer' : 'default',
                  }}
                >
                  <Download size={17} /> E-Mail-Entwurf herunterladen
                </button>
              </div>
            </aside>
          )}
        </div>
      )}
    </PageContainer>
  )
}
