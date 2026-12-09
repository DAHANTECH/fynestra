import { useState, useEffect, useMemo, useRef } from 'react'
import { Plus, Trash2, X } from 'lucide-react'
import { useQueryClient } from '@tanstack/react-query'
import { createCustomer, patchCustomer, useCustomersQuery } from '@/lib/api/customers'
import { invalidiereSteuerSichten } from '@/lib/api/taxReport'
import { useCreateInvoice, useUpdateInvoice, useNextInvoiceNumber, useInvoiceProductsQuery } from '@/lib/api/invoices'
import type { PositionInput, InvoiceDetail, InvoiceProductOption } from '@/lib/api/invoices'
import {
  WORLD_COUNTRIES,
  invoiceCustomerKindFromVatId,
  normalizeCountryCode,
  resolveInvoiceVat,
  resolveProductInvoiceVatRate,
  resolveVatRateForRegimeChange,
  vatRateOptions,
  type InvoiceCustomerKind,
} from '@/lib/tax/invoiceVat'
import { calcPositionTotals, calcPositionSummary, fmtEur } from './invoiceView'

const EMPTY_POS: PositionInput = {
  description: '',
  quantity: 1,
  unit_price_netto: 0,
  ust_rate: 0.19,
}

const CUSTOM_PRODUCT_VALUE = '__custom__'

export function invoiceProductSelectValue(description: string, products: InvoiceProductOption[] = []): string {
  return products.find(product => product.name === description)?.id ?? CUSTOM_PRODUCT_VALUE
}

export function invoiceDescriptionFromSelection(currentDescription: string, nextValue: string, products: InvoiceProductOption[] = []): string {
  const selected = products.find(product => product.id === nextValue)
  if (selected) return selected.name
  if (nextValue === CUSTOM_PRODUCT_VALUE) {
    return products.some(product => product.name === currentDescription) ? '' : currentDescription
  }
  return currentDescription
}

function invoicePositionPatchFromSelection(currentDescription: string, nextValue: string, products: InvoiceProductOption[], vatRate: number): Partial<PositionInput> {
  const selected = products.find(product => product.id === nextValue)
  if (selected) {
    return {
      description: selected.name,
      unit_price_netto: selected.default_price_netto,
      ust_rate: vatRate,
    }
  }
  return { description: invoiceDescriptionFromSelection(currentDescription, nextValue, products) }
}

export function invoiceNotesWithTaxNote(existingNotes: string | null | undefined, taxNote: string): string {
  const lines = (existingNotes || '')
    .split(/\r?\n/)
    .map(line => line.trim())
    .filter(Boolean)
    .filter(line => !line.startsWith('Steuerhinweis:'))
  const paymentTerm = lines[0]?.startsWith('Zahlbar') ? lines.shift() : 'Zahlbar sofort, rein netto'
  return [paymentTerm, taxNote, ...lines].filter(Boolean).join('\n\n')
}

function todayIso(): string {
  const d = new Date()
  return d.toISOString().slice(0, 10)
}

interface InvoiceFormProps {
  onClose: () => void
  onCreated: () => void
  editInvoice?: InvoiceDetail
}

export function InvoiceForm({ onClose, onCreated, editInvoice }: InvoiceFormProps) {
  const isEditMode = !!editInvoice

  const [customerKind, setCustomerKind] = useState<InvoiceCustomerKind>('b2c')
  const [customerMode, setCustomerMode] = useState<'existing' | 'new'>('existing')
  const [customerId, setCustomerId] = useState(() => editInvoice?.customer_id ?? '')
  const [newCustomer, setNewCustomer] = useState({
    name: '',
    email: '',
    phone: '',
    contact_person: '',
  })
  const [buyerVatId, setBuyerVatId] = useState('')
  const [date, setDate] = useState(() => editInvoice?.date ?? todayIso())
  const [invoiceNumber, setInvoiceNumber] = useState(() => editInvoice?.invoice_number ?? '')
  const [description, setDescription] = useState(() => editInvoice?.description ?? '')
  const [positions, setPositions] = useState<PositionInput[]>(() =>
    editInvoice?.positions.map(p => ({
      description: p.description,
      quantity: p.quantity,
      unit_price_netto: p.unit_price_netto,
      ust_rate: p.ust_rate,
    })) ?? [{ ...EMPTY_POS }]
  )
  const [address, setAddress] = useState({
    strasse: '',
    plz: '',
    ort: '',
    land: '',
  })
  const [error, setError] = useState<string | null>(null)

  // Jahr aus dem aktuell gesetzten Datum ableiten (fuer korrekte Nr.-Vorschau)
  const dateYear = date ? parseInt(date.slice(0, 4), 10) : new Date().getFullYear()

  const { data: customersData = [] } = useCustomersQuery({ limit: 500 })
  const { data: productData = [] } = useInvoiceProductsQuery()
  const { data: nextNr } = useNextInvoiceNumber(dateYear)
  const createMut = useCreateInvoice()
  const queryClient = useQueryClient()
  const updateMut = useUpdateInvoice()
  const productOptions = productData
  const vatDecision = useMemo(() => resolveInvoiceVat(address.land, customerKind), [address.land, customerKind])
  const vatDecisionKey = `${vatDecision.countryCode}:${vatDecision.customerKind}:${vatDecision.basis}:${vatDecision.rate}`
  const previousVatDecisionRef = useRef(vatDecision)
  const vatOptions = useMemo(() => vatRateOptions(vatDecision), [vatDecision])

  // Rechnungsnummer vorbelegen sobald Vorschlag geladen oder Jahr wechselt (nur Create-Modus)
  useEffect(() => {
    if (!isEditMode && nextNr?.suggestion) {
      setInvoiceNumber(nextNr.suggestion)
    }
  }, [nextNr?.suggestion, isEditMode])

  const selectedCustomer = customersData.find(c => c.id === customerId)

  useEffect(() => {
    if (customerMode === 'new') {
      setBuyerVatId('')
      return
    }
    if (!selectedCustomer) {
      setAddress({ strasse: '', plz: '', ort: '', land: '' })
      setCustomerKind('b2c')
      setBuyerVatId('')
      return
    }
    setAddress({
      strasse: selectedCustomer.strasse ?? '',
      plz: selectedCustomer.plz ?? '',
      ort: selectedCustomer.ort ?? '',
      land: normalizeCountryCode(selectedCustomer.land),
    })
    setCustomerKind(invoiceCustomerKindFromVatId(selectedCustomer.ust_idnr))
    setBuyerVatId(selectedCustomer.ust_idnr ?? '')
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
      return {
        ...position,
        ust_rate: nextRate,
      }
    }))
    previousVatDecisionRef.current = vatDecision
  }, [productOptions, vatDecisionKey, vatDecision.rate])

  function updatePos(i: number, patch: Partial<PositionInput>) {
    setPositions(prev => prev.map((p, idx) => idx === i ? { ...p, ...patch } : p))
  }

  function addPos() {
    setPositions(prev => [...prev, { ...EMPTY_POS, ust_rate: vatDecision.rate }])
  }

  function removePos(i: number) {
    setPositions(prev => prev.length > 1 ? prev.filter((_, idx) => idx !== i) : prev)
  }

  function updateProductSelection(i: number, value: string) {
    const selectedProduct = productOptions.find(product => product.id === value)
    updatePos(i, invoicePositionPatchFromSelection(
      positions[i]?.description ?? '',
      value,
      productOptions,
      resolveProductInvoiceVatRate(selectedProduct?.ust_rate ?? vatDecision.rate, vatDecision),
    ))
  }

  const summary = calcPositionSummary(positions)
  const customerReady = customerMode === 'new' ? newCustomer.name.trim() : Boolean(customerId)
  const reverseChargeNeedsVatId = vatDecision.basis === 'eu-b2b-reverse-charge'
  const buyerVatIdReady = !reverseChargeNeedsVatId || Boolean(buyerVatId.trim())
  const canSubmit = customerReady && date && positions.every(p => p.description.trim() && p.quantity > 0) && buyerVatIdReady

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setError(null)
    if (!canSubmit) return

    try {
      let invoiceCustomerId = customerId
      if (!isEditMode && customerMode === 'new') {
        const created = await createCustomer({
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
        invoiceCustomerId = created.id
        setCustomerId(created.id)
      }
      if (customerMode === 'existing' && selectedCustomer) {
        const nextAddress = {
          strasse: address.strasse.trim(),
          plz: address.plz.trim(),
          ort: address.ort.trim(),
          land: normalizeCountryCode(address.land),
          ust_idnr: buyerVatId.trim() || null,
        }
        const changed =
          (selectedCustomer.strasse ?? '') !== (nextAddress.strasse ?? '') ||
          (selectedCustomer.plz ?? '') !== (nextAddress.plz ?? '') ||
          (selectedCustomer.ort ?? '') !== (nextAddress.ort ?? '') ||
          normalizeCountryCode(selectedCustomer.land) !== nextAddress.land ||
          (selectedCustomer.ust_idnr ?? '') !== (nextAddress.ust_idnr ?? '')
        if (changed) {
          await patchCustomer(selectedCustomer.id, nextAddress)
          // Land und USt-IdNr bestimmen Einnahmen-Klärung und Sperre der Belege dieses Kunden.
          invalidiereSteuerSichten(queryClient)
        }
      }
      const body = {
        customer_id: invoiceCustomerId,
        date,
        invoice_number: invoiceNumber || undefined,
        description: description || undefined,
        notes: invoiceNotesWithTaxNote(isEditMode ? editInvoice?.notes : undefined, vatDecision.invoiceNote),
        positions,
      }
      if (isEditMode && editInvoice) {
        await updateMut.mutateAsync({ invoiceId: editInvoice.id, body })
      } else {
        await createMut.mutateAsync(body)
      }
      onCreated()
    } catch (exc) {
      const message = exc instanceof Error ? exc.message : ''
      setError(message || 'Rechnung konnte nicht gespeichert werden. Bitte Backend-Verbindung prüfen.')
    }
  }

  const isPending = createMut.isPending || updateMut.isPending

  const inputStyle: React.CSSProperties = {
    fontFamily: 'inherit', fontSize: 13,
    padding: '6px 10px', borderRadius: 'var(--radius-md)',
    border: '1px solid var(--color-border)',
    background: 'var(--color-surface)',
    color: 'var(--color-text-primary)', width: '100%',
  }
  const labelStyle: React.CSSProperties = {
    fontSize: 11, fontWeight: 600, color: 'var(--color-text-muted)',
    textTransform: 'uppercase', letterSpacing: '0.04em', display: 'block', marginBottom: 4,
  }

  return (
    <div style={{
      position: 'fixed', inset: 0, zIndex: 1000,
      background: 'rgba(0,0,0,0.45)', display: 'flex', alignItems: 'center', justifyContent: 'center',
    }} onClick={e => { if (e.target === e.currentTarget) onClose() }}>
      <div style={{
        background: 'var(--color-surface)', borderRadius: 'var(--radius-card)',
        border: '1px solid var(--color-border)', width: '100%', maxWidth: 720,
        maxHeight: '90vh', overflow: 'auto', boxShadow: '0 8px 32px rgba(0,0,0,0.18)',
      }}>
        {/* Header */}
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '16px 20px', borderBottom: '1px solid var(--color-border)' }}>
          <h2 style={{ fontSize: 16, fontWeight: 700 }}>
            {isEditMode ? `Rechnung bearbeiten${editInvoice?.invoice_number ? ` - ${editInvoice.invoice_number}` : ''}` : 'Neue Ausgangsrechnung'}
          </h2>
          <button type="button" onClick={onClose} style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--color-text-muted)', display: 'flex' }}><X size={18} /></button>
        </div>

        <form onSubmit={handleSubmit} style={{ padding: 20 }}>
          {/* Zeile 1: Kunde, Datum, Rechnungsnummer */}
          <div style={{ display: 'grid', gridTemplateColumns: '2fr 1fr 1fr', gap: 12, marginBottom: 16 }}>
            <div>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8, marginBottom: 5 }}>
                <label style={{ ...labelStyle, marginBottom: 0 }}>Kunde *</label>
                {!isEditMode && (
                  <div style={{ display: 'inline-flex', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-sm)', padding: 2, background: 'var(--color-surface-raised)' }}>
                    {([
                      ['existing', 'Bestehend'],
                      ['new', 'Neu'],
                    ] as const).map(([value, label]) => (
                      <button
                        key={value}
                        type="button"
                        onClick={() => setCustomerMode(value)}
                        style={{
                          border: 'none',
                          borderRadius: 'var(--radius-sm)',
                          background: customerMode === value ? 'var(--color-primary-600)' : 'transparent',
                          color: customerMode === value ? 'var(--color-cta-fg)' : 'var(--color-text-secondary)',
                          cursor: 'pointer',
                          fontFamily: 'inherit',
                          fontSize: 11,
                          fontWeight: 700,
                          height: 24,
                          padding: '0 9px',
                        }}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                )}
              </div>
              {customerMode === 'existing' || isEditMode ? (
                <select value={customerId} onChange={e => setCustomerId(e.target.value)}
                  style={{ ...inputStyle, cursor: 'pointer' }} required>
                  <option value="">Bitte wählen...</option>
                  {customersData.map(c => (
                    <option key={c.id} value={c.id}>{c.name}</option>
                  ))}
                </select>
              ) : (
                <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
                  <input
                    type="text"
                    value={newCustomer.name}
                    onChange={e => setNewCustomer(prev => ({ ...prev, name: e.target.value }))}
                    placeholder="Name / Firma"
                    style={inputStyle}
                    required
                  />
                  <input
                    type="email"
                    value={newCustomer.email}
                    onChange={e => setNewCustomer(prev => ({ ...prev, email: e.target.value }))}
                    placeholder="E-Mail"
                    style={inputStyle}
                  />
                  <input
                    type="tel"
                    value={newCustomer.phone}
                    onChange={e => setNewCustomer(prev => ({ ...prev, phone: e.target.value }))}
                    placeholder="Telefon"
                    style={inputStyle}
                  />
                  <input
                    type="text"
                    value={newCustomer.contact_person}
                    onChange={e => setNewCustomer(prev => ({ ...prev, contact_person: e.target.value }))}
                    placeholder="Kontaktperson"
                    style={inputStyle}
                  />
                </div>
              )}
            </div>
            <div>
              <label style={labelStyle}>Datum *</label>
              <input type="date" value={date} onChange={e => setDate(e.target.value)}
                style={inputStyle} required />
            </div>
            <div>
              <label style={labelStyle}>Rechnungsnummer</label>
              <input type="text" value={invoiceNumber} onChange={e => setInvoiceNumber(e.target.value)}
                placeholder={nextNr?.suggestion ?? '2026-001'}
                style={inputStyle} />
            </div>
          </div>

          {/* Beschreibung */}
          <div style={{ marginBottom: 20 }}>
            <label style={labelStyle}>Betreff / Beschreibung</label>
            <input type="text" value={description} onChange={e => setDescription(e.target.value)}
              placeholder="z.B. Webentwicklung April 2026"
              style={inputStyle} />
          </div>

          {/* Rechnungsadresse */}
          <div style={{ marginBottom: 20 }}>
            <label style={labelStyle}>Rechnungsadresse</label>
            <div style={{ display: 'grid', gridTemplateColumns: '2fr 0.8fr 1.2fr 0.7fr', gap: 8 }}>
              <input type="text" value={address.strasse} onChange={e => setAddress(prev => ({ ...prev, strasse: e.target.value }))}
                placeholder="Straße und Hausnummer" style={inputStyle} />
              <input type="text" value={address.plz} onChange={e => setAddress(prev => ({ ...prev, plz: e.target.value }))}
                placeholder="PLZ" style={inputStyle} />
              <input type="text" value={address.ort} onChange={e => setAddress(prev => ({ ...prev, ort: e.target.value }))}
                placeholder="Ort" style={inputStyle} />
              <select value={address.land || 'DE'} onChange={e => setAddress(prev => ({ ...prev, land: e.target.value }))}
                style={{ ...inputStyle, cursor: 'pointer' }} aria-label="Land">
                {WORLD_COUNTRIES.map(country => (
                  <option key={country.code} value={country.code}>{country.code}</option>
                ))}
              </select>
            </div>
          </div>

          <div style={{ marginBottom: 20, display: 'grid', gridTemplateColumns: '0.75fr 1fr 1fr 1.5fr', gap: 10, alignItems: 'end' }}>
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
                      height: 30,
                      minWidth: 54,
                      border: 'none',
                      borderRadius: 'var(--radius-sm)',
                      background: customerKind === value ? 'var(--color-primary-600)' : 'transparent',
                      color: customerKind === value ? 'var(--color-cta-fg)' : 'var(--color-text-secondary)',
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
                type="text"
                value={buyerVatId}
                onChange={e => setBuyerVatId(e.target.value)}
                placeholder={customerKind === 'b2b' ? 'z.B. ATU...' : 'Optional'}
                style={{
                  ...inputStyle,
                  borderColor: reverseChargeNeedsVatId && !buyerVatId.trim() ? 'var(--color-danger, #dc2626)' : 'var(--color-border)',
                }}
              />
            </div>
            <div style={{ padding: '8px 10px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface-raised)', minHeight: 50 }}>
              <div style={{ fontSize: 12, fontWeight: 800, color: 'var(--color-text-primary)' }}>{vatDecision.label}</div>
              <div style={{ fontSize: 11.5, color: 'var(--color-text-muted)', lineHeight: 1.35, marginTop: 2 }}>{vatDecision.hint}</div>
              {reverseChargeNeedsVatId && !buyerVatId.trim() && (
                <div style={{ fontSize: 11.5, color: 'var(--color-danger, #dc2626)', fontWeight: 800, marginTop: 4 }}>
                  Für EU-B2B Reverse Charge ist die Käufer-USt-IdNr. erforderlich.
                </div>
              )}
            </div>
          </div>

          {/* Positionen */}
          <div style={{ marginBottom: 16 }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8 }}>
              <span style={{ ...labelStyle, marginBottom: 0 }}>Positionen</span>
              <button type="button" onClick={addPos}
                style={{ display: 'flex', alignItems: 'center', gap: 4, fontSize: 12, fontWeight: 600, color: 'var(--color-primary-600)', background: 'none', border: 'none', cursor: 'pointer' }}>
                <Plus size={14} /> Position hinzufügen
              </button>
            </div>

            {/* Tabellen-Header */}
            <div style={{ display: 'grid', gridTemplateColumns: '2.3fr 70px 100px 80px 80px 28px', gap: 6, marginBottom: 4 }}>
              {['Beschreibung', 'Menge', 'Preis netto', 'USt.', 'Brutto', ''].map((h, i) => (
                <div key={i} style={{ fontSize: 10, fontWeight: 600, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em', textAlign: i >= 2 ? 'right' : 'left', paddingRight: i >= 2 && i < 5 ? 6 : 0 }}>{h}</div>
              ))}
            </div>

            {positions.map((p, i) => {
              const tot = calcPositionTotals(p)
              return (
                <div key={i} style={{ display: 'grid', gridTemplateColumns: '2.3fr 70px 100px 80px 80px 28px', gap: 6, marginBottom: 6, alignItems: 'start' }}>
                  <div style={{ display: 'grid', gap: 4 }}>
                    <select
                      value={invoiceProductSelectValue(p.description, productOptions)}
                      onChange={e => updateProductSelection(i, e.target.value)}
                      aria-label={`Produkt für Position ${i + 1}`}
                      style={{ ...inputStyle, fontSize: 12, cursor: 'pointer' }}
                    >
                      <option value={CUSTOM_PRODUCT_VALUE}>Freitext / individuell</option>
                      {productOptions.map(product => (
                        <option key={product.id} value={product.id}>
                          {product.name}{product.default_price_netto ? ` · ${fmtEur(product.default_price_netto)}` : ''}
                        </option>
                      ))}
                    </select>
                    <input
                      type="text"
                      value={p.description}
                      onChange={e => updatePos(i, { description: e.target.value })}
                      placeholder="Bezeichnung auf der Rechnung"
                      style={{ ...inputStyle, fontSize: 12 }}
                      required
                    />
                  </div>
                  <input type="number" value={p.quantity} min={0.001} step={0.001}
                    onChange={e => updatePos(i, { quantity: parseFloat(e.target.value) || 1 })}
                    style={{ ...inputStyle, fontSize: 12, textAlign: 'right' }} />
                  <input type="number" value={p.unit_price_netto} min={0} step={0.01}
                    onChange={e => updatePos(i, { unit_price_netto: parseFloat(e.target.value) || 0 })}
                    style={{ ...inputStyle, fontSize: 12, textAlign: 'right' }} />
                  <select value={p.ust_rate}
                    onChange={e => updatePos(i, { ust_rate: parseFloat(e.target.value) })}
                    style={{ ...inputStyle, fontSize: 12, cursor: 'pointer' }}>
                    {vatOptions.map(option => (
                      <option key={option.value} value={option.value}>{option.label}</option>
                    ))}
                  </select>
                  <div style={{ fontSize: 12, textAlign: 'right', fontVariantNumeric: 'tabular-nums', fontWeight: 600, paddingRight: 4 }}>
                    {fmtEur(tot.brutto)}
                  </div>
                  <button type="button" onClick={() => removePos(i)} disabled={positions.length === 1}
                    style={{ background: 'none', border: 'none', cursor: positions.length === 1 ? 'default' : 'pointer', color: positions.length === 1 ? 'var(--color-border)' : 'var(--color-danger, #dc2626)', display: 'flex', alignItems: 'center' }}>
                    <Trash2 size={14} />
                  </button>
                </div>
              )
            })}
          </div>

          {/* Summen */}
          <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: 20 }}>
            <div style={{ width: 240, background: 'var(--color-surface-raised)', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', padding: '10px 14px' }}>
              {[
                { label: 'Netto', val: summary.netto },
                { label: 'USt.', val: summary.ust },
              ].map(row => (
                <div key={row.label} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, color: 'var(--color-text-muted)', marginBottom: 4 }}>
                  <span>{row.label}</span>
                  <span style={{ fontVariantNumeric: 'tabular-nums' }}>{fmtEur(row.val)}</span>
                </div>
              ))}
              <div style={{ display: 'flex', justifyContent: 'space-between', gap: 16, fontSize: 14, fontWeight: 700, borderTop: '1px solid var(--color-border)', paddingTop: 10, marginTop: 8 }}>
                <span>Gesamtbetrag</span>
                <span style={{ fontVariantNumeric: 'tabular-nums' }}>{fmtEur(summary.brutto)}</span>
              </div>
            </div>
          </div>

          {error && (
            <div style={{ fontSize: 12, color: 'var(--color-danger, #dc2626)', marginBottom: 12, padding: '8px 12px', background: 'var(--color-surface-raised)', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-danger, #dc2626)' }}>
              {error}
            </div>
          )}

          {/* Aktions-Buttons */}
          <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8 }}>
            <button type="button" onClick={onClose}
              style={{ fontSize: 13, padding: '7px 16px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)', cursor: 'pointer' }}>
              Abbrechen
            </button>
            <button type="submit" disabled={!canSubmit || isPending}
              style={{ fontSize: 13, fontWeight: 600, padding: '7px 18px', borderRadius: 'var(--radius-md)', border: 'none', background: canSubmit ? 'var(--color-primary-600)' : 'var(--color-border)', color: '#fff', cursor: canSubmit ? 'pointer' : 'default' }}>
              {isPending ? 'Speichert...' : isEditMode ? 'Änderungen speichern' : 'Rechnung erstellen'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
