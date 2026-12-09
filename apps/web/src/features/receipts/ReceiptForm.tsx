import { useState, FormEvent } from 'react'
import { apiClient } from '@/lib/api/client'
import type { ReceiptItem, ReceiptCreate, VendorRow } from '@/lib/api/types'
import type { ReceiptBookingContext, ReceiptInitialValues } from './receiptContext'

interface Props {
  vendors: VendorRow[]
  onSaved: (receipt: ReceiptItem) => void
  onClose: () => void
  initialValues?: ReceiptInitialValues
  bookingContext?: ReceiptBookingContext | null
}

const inputStyle: React.CSSProperties = {
  width: '100%', padding: '0.4rem 0.6rem',
  border: '1px solid var(--color-border)',
  borderRadius: 'var(--radius-md)',
  background: 'var(--color-surface)',
  color: 'var(--color-text-primary)',
  fontSize: 13, boxSizing: 'border-box',
}

export function ReceiptForm({ vendors, onSaved, onClose, initialValues, bookingContext }: Props) {
  const [vendorId,   setVendorId]   = useState('')
  const [date,       setDate]       = useState(initialValues?.document_date ?? '')
  const [invoiceNr,  setInvoiceNr]  = useState('')
  const [gross,      setGross]      = useState(initialValues?.gross_amount ?? '')
  const [vat,        setVat]        = useState('')
  const [notes,      setNotes]      = useState(initialValues?.notes ?? '')
  const [saving,     setSaving]     = useState(false)
  const [error,      setError]      = useState<string | null>(null)

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (saving) return   // In-Flight Guard: kein Doppel-Submit
    setSaving(true)
    setError(null)

    const body: ReceiptCreate = {}
    if (vendorId)          body.vendor_id      = vendorId
    if (date)              body.document_date  = date
    if (invoiceNr.trim())  body.invoice_number = invoiceNr.trim()
    if (notes.trim())      body.notes          = notes.trim()
    if (bookingContext?.bookingId) body.booking_id = bookingContext.bookingId

    const grossVal = parseFloat(gross.replace(',', '.'))
    const vatVal   = parseFloat(vat.replace(',', '.'))
    if (gross && !isNaN(grossVal)) body.gross_amount = grossVal
    if (vat   && !isNaN(vatVal))   body.vat_amount   = vatVal

    try {
      const receipt = await apiClient.post<ReceiptItem>('/receipts', body)
      onSaved(receipt)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : 'Fehler beim Speichern')
    } finally {
      setSaving(false)
    }
  }

  return (
    <>
      <div onClick={onClose} style={{ position: 'fixed', inset: 0, background: 'var(--color-overlay-scrim)', zIndex: 40 }} />
      <div style={{
        position: 'fixed', top: '50%', left: '50%',
        transform: 'translate(-50%,-50%)',
        background: 'var(--color-surface)', borderRadius: 10,
        boxShadow: '0 8px 32px rgba(0,0,0,0.18)',
        zIndex: 50, padding: '1.5rem', width: 420, maxWidth: '95vw',
      }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: '1.25rem' }}>
          <h3 style={{ margin: 0, fontSize: 16 }}>Neuer Beleg</h3>
          <button onClick={onClose} style={{ background: 'none', border: 'none', fontSize: 18, cursor: 'pointer', color: 'var(--color-text-muted)' }}>
            ✕
          </button>
        </div>

        <form onSubmit={handleSubmit}>
          <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem' }}>
            {bookingContext && (
              <div style={{
                border: '1px solid var(--color-border)',
                borderRadius: 'var(--radius-md)',
                background: 'var(--color-surface-muted)',
                padding: '0.65rem 0.75rem',
                fontSize: 12,
                color: 'var(--color-text-secondary)',
              }}>
                <div style={{ fontWeight: 600, color: 'var(--color-text-primary)', marginBottom: 3 }}>
                  Aus Kontobewegung übernommen
                </div>
                <div style={{ overflowWrap: 'anywhere', lineHeight: 1.45 }}>
                  {bookingContext.bookingDate || 'ohne Datum'} · {bookingContext.counterparty || 'ohne Gegenpartei'} · {bookingContext.bookingAmount || 'ohne Betrag'} EUR
                </div>
                <div style={{ marginTop: 3, color: 'var(--color-text-muted)', overflowWrap: 'anywhere' }}>
                  Buchungs-ID: {bookingContext.bookingId}
                </div>
              </div>
            )}

            <label style={{ fontSize: 13 }}>
              <span style={{ display: 'block', fontWeight: 500, marginBottom: 3 }}>Lieferant</span>
              <select value={vendorId} onChange={e => setVendorId(e.target.value)} style={inputStyle}>
                <option value="">— kein Lieferant —</option>
                {vendors.filter(v => v.status === 'active').map(v => (
                  <option key={v.id} value={v.id}>{v.name}</option>
                ))}
              </select>
            </label>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem' }}>
              <label style={{ fontSize: 13 }}>
                <span style={{ display: 'block', fontWeight: 500, marginBottom: 3 }}>Datum</span>
                <input type="date" value={date} onChange={e => setDate(e.target.value)} style={inputStyle} />
              </label>
              <label style={{ fontSize: 13 }}>
                <span style={{ display: 'block', fontWeight: 500, marginBottom: 3 }}>Rechnungs-Nr.</span>
                <input type="text" value={invoiceNr} onChange={e => setInvoiceNr(e.target.value)}
                  placeholder="RE-2026-001" style={inputStyle} />
              </label>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0.75rem' }}>
              <label style={{ fontSize: 13 }}>
                <span style={{ display: 'block', fontWeight: 500, marginBottom: 3 }}>Brutto (€)</span>
                <input type="text" value={gross} onChange={e => setGross(e.target.value)}
                  placeholder="119,00" style={inputStyle} />
              </label>
              <label style={{ fontSize: 13 }}>
                <span style={{ display: 'block', fontWeight: 500, marginBottom: 3 }}>MwSt (€)</span>
                <input type="text" value={vat} onChange={e => setVat(e.target.value)}
                  placeholder="19,00" style={inputStyle} />
              </label>
            </div>

            <label style={{ fontSize: 13 }}>
              <span style={{ display: 'block', fontWeight: 500, marginBottom: 3 }}>Notizen</span>
              <textarea value={notes} onChange={e => setNotes(e.target.value)} rows={2}
                placeholder="Optional..." style={{ ...inputStyle, resize: 'vertical' }} />
            </label>

            <p style={{ fontSize: 11, color: 'var(--color-text-muted)', margin: 0 }}>
              Status: <em>Ausstehend</em> · Datei-Upload erfolgt über die Belege-Zentrale
            </p>
          </div>

          {error && (
            <p style={{ color: 'var(--color-danger)', fontSize: 13, marginTop: '0.5rem' }}>{error}</p>
          )}

          <div style={{ display: 'flex', gap: '0.5rem', justifyContent: 'flex-end', marginTop: '1.25rem' }}>
            <button type="button" onClick={onClose}
              style={{ padding: '0.5rem 1rem', border: '1px solid var(--color-border)', borderRadius: 6, background: 'var(--color-surface)', cursor: 'pointer', fontSize: 14 }}>
              Abbrechen
            </button>
            <button type="submit" disabled={saving}
              style={{ padding: '0.5rem 1.25rem', border: 'none', borderRadius: 6, background: 'var(--color-cta-bg)', color: 'var(--color-cta-fg)', cursor: saving ? 'wait' : 'pointer', fontSize: 14, fontWeight: 600 }}>
              {saving ? 'Speichert...' : 'Anlegen'}
            </button>
          </div>
        </form>
      </div>
    </>
  )
}
