// Zentrale API-Typen — einmal definiert, überall importiert.
// Kein Kopieren in Pages.

export type VendorStatus = 'active' | 'cancelled' | 'paused'
export type VendorRhythm = 'monthly' | 'yearly' | 'biannual' | 'onetime'
export type CostType = 'BETRIEBSAUSG' | 'PRIVATAUSG' | 'GEMISCHT'
export type AusgabenTyp = 'abo' | 'einmalig' | 'steuer'

export interface VendorRow {
  id: string
  name: string
  category_name: string | null
  category_id: string | null
  cost_type: CostType | null    // direkt aus category JOIN
  status: VendorStatus
  rhythm: VendorRhythm          // effektiver Rhythmus (nach Override)
  price_netto: number           // effektiver Preis (nach Override)
  monthly_cost: number          // abgeleitet: eff_price × biz_share × Rhythmus-Faktor
  yearly_cost: number           // abgeleitet: direkt aus eff_price (kein Rundungsfehler)
  biz_share: number             // 0.0-1.0; < 1.0 = gemischte Nutzung
  has_override: boolean         // true wenn price_override oder rhythm_override gesetzt
  // Buchhaltungsfelder (Migration 007 - alle optional, noch nicht befüllt)
  email: string | null
  ust_idnr: string | null
  iban: string | null
  strasse: string | null
  plz: string | null
  ort: string | null
  land: string | null
  notes: string | null
  url: string | null
  // Ist-Jahressumme: biz_share-gewichtet, nur BETRIEBSAUSG, jahresspezifisch
  ist_jahr: number
  // Brutto-Varianten (ungewichtet) - fuer die betrieblich<->brutto-Umschaltung.
  // monthly/yearly_cost_brutto: voller Abopreis ohne biz_share.
  // ist_jahr_brutto: voller real gebuchter Jahresbetrag (ohne biz_share, ohne
  // cost_type-Filter); daher immer >= ist_jahr.
  monthly_cost_brutto: number
  yearly_cost_brutto: number
  ist_jahr_brutto: number
  ausgaben_typ: AusgabenTyp
  last_expense_date: string | null
}

// Schreib-Schema fuer Anlegen/Bearbeiten (Slice 2 - CRUD).
// Spiegelt VendorWrite im Backend. abgeleitete Felder (monthly_cost,
// yearly_cost, ist_jahr, has_override, category_name, cost_type) werden
// NICHT geschrieben - sie sind Server-berechnet.
export interface VendorWrite {
  name: string
  category_id: string | null
  status: VendorStatus
  rhythm: VendorRhythm
  price_netto: number
  biz_share: number
  email: string | null
  ust_idnr: string | null
  iban: string | null
  strasse: string | null
  plz: string | null
  ort: string | null
  land: string | null
  notes: string | null
  url: string | null
  ausgaben_typ: AusgabenTyp
}

// ---- Expenses (v2) ----
export interface ExpenseItem {
  id: string
  vendor_id: string
  vendor_name: string | null
  category_id: string | null
  category_name: string | null
  amount_netto: number
  vat_rate: number
  date: string          // YYYY-MM-DD, echte Buchung (keine Prognose in v2)
  month: number
  year: number
  notes: string | null  // Banktext / Verwendungszweck
  import_key: string | null
  legacy_id: string | null
  created_at: string
}

// ---- Receipts ----
export type ReceiptStatus = 'pending' | 'verified' | 'linked'
export type EditableReceiptStatus = 'pending' | 'verified'
export type ReceiptDocumentType = 'rechnungseingang' | 'rechnungsausgang' | 'sonstige' | 'kasse'

export interface ReceiptUploadContext {
  source: 'receipt_inbox' | 'google_drive_import'
  original_path: string | null
  review_receipt_id?: string | null
}

export interface ReceiptBookingContext {
  booking_id: string
  expense_id: string | null
  booking_date: string | null
  counterparty: string
  purpose: string
  amount: number
  status: BookingStatus
}

export interface ReceiptItem {
  id: string
  vendor_id: string | null
  vendor_name: string | null
  document_type?: ReceiptDocumentType | null
  file_path: string | null      // null = kein Upload (Phase 5E)
  mime_type: string | null
  invoice_number: string | null
  document_date: string | null  // YYYY-MM-DD
  gross_amount: number | null
  vat_amount: number | null
  status: ReceiptStatus
  notes: string | null
  created_at: string
  upload_context?: ReceiptUploadContext | null
  booking_context?: ReceiptBookingContext | null
  booking_link_status?: 'linked' | 'not_linked_no_expense' | null
}

export interface ReceiptCreate {
  vendor_id?: string
  document_type?: ReceiptDocumentType | null
  document_date?: string        // YYYY-MM-DD
  invoice_number?: string
  gross_amount?: number
  vat_amount?: number
  notes?: string
  booking_id?: string
  // file_path / mime_type bewusst nicht — kein Upload in Phase 5E
}

export interface ReceiptUpdate {
  vendor_id?: string | null
  document_type?: ReceiptDocumentType | null
  document_date?: string | null
  invoice_number?: string | null
  gross_amount?: number | null
  vat_amount?: number | null
  notes?: string | null
  status?: EditableReceiptStatus
  rename_filename?: string | null
}

export type ReceiptSourceSearchService = 'gmail' | 'google_drive'

export interface ReceiptSourceSearchHit {
  id: string
  title: string
  subtitle: string | null
  matched_on: string
  occurred_at: string | null
  open_url: string | null
  mime_type: string | null
  import_supported: boolean
  import_reason: string | null
}

export interface ReceiptSourceSearchResult {
  service: ReceiptSourceSearchService
  scope_label: string
  scope_terms: string[]
  warning: string | null
  hits: ReceiptSourceSearchHit[]
}

export interface ReceiptSourceImportResponse {
  imported_receipt: ReceiptItem
  note: string
}

export interface ReceiptBookingLinkResponse {
  receipt: ReceiptItem
  note: string
}

// ---- Bookings ----
export type BookingStatus = 'matched' | 'unmatched' | 'ignored'
export type BookingMatchSuggestionKind = 'payment_context' | 'receipt_candidate' | 'order_context'
export type BookingMatchSuggestionSource = 'paypal' | 'stripe' | 'receipt' | 'woocommerce'
export type BookingMatchReviewStatus = 'confirmed' | 'rejected'

export interface BookingMatchSuggestion {
  id: string
  kind: BookingMatchSuggestionKind
  confidence: number
  label: string
  detail: string
  source: BookingMatchSuggestionSource
  amount_delta: number | null
  payment_source: 'paypal' | 'stripe' | null
  payment_external_id: string | null
  payment_occurred_at: string | null
  payment_gross_amount: number | null
  payment_fee_amount: number | null
  payment_net_amount: number | null
  receipt_id: string | null
  receipt_invoice_number: string | null
  receipt_document_date: string | null
  receipt_gross_amount: number | null
  receipt_file_path: string | null
  actionable: boolean
  order_id: string | null
  order_external_id: string | null
  order_number: string | null
  order_date: string | null
  order_status: string | null
  order_total_brutto: number | null
  order_currency: string | null
  review_status?: BookingMatchReviewStatus | null
  review_note?: string | null
  reviewed_at?: string | null
}

export interface BookingItem {
  id: string
  date: string           // ISO 8601 'YYYY-MM-DD'
  counterparty: string   // Gegenpartei; 'ABRECHNUNG KARTE' bei Kartenzahlungen
  purpose: string        // Verwendungszweck; bei Karte oft Merchant-Info
  amount: number
  status: BookingStatus
  source_file: string    // Name der importierten CSV-Datei
  vendor_name: string | null   // nur bei status='matched'
  expense_cost_type?: CostType | null
  has_expense: boolean
  expense_id: string | null
  expense_amount_netto: number | null
  receipt_id: string | null
  receipt_status: ReceiptStatus | null
  receipt_document_type?: ReceiptDocumentType | null
  receipt_file_path: string | null
  receipt_invoice_number: string | null
  receipt_document_date: string | null
  receipt_gross_amount: number | null
  receipt_vat_amount: number | null
  open_receipt_task_id?: string | null
  open_receipt_task_note?: string | null
  matching_review_status?: BookingMatchReviewStatus | null
  matching_reviewed_at?: string | null
  matching_suggestions?: BookingMatchSuggestion[]
}

export interface BookingFilters {
  status?: BookingStatus | ''
  search?: string
  year?: number
}

// ---- Metrics ----
export type MetricFormat = 'currency' | 'number' | 'percent'

export interface MetricItem {
  key: string
  label: string
  value: number
  subtitle?: string
  format: MetricFormat
}

export interface OverviewResponse {
  year: number
  /** Vendor-basierte Planwerte: laufende Kosten aus Stammdaten, jahresunabhängig */
  plan_metrics: MetricItem[]
  /** Ist-Werte: alle erfassten Betriebsausgaben (cost_type=BETRIEBSAUSG), jahresspezifisch */
  actual_metrics: MetricItem[]
  /** Systemzustand: offene Buchungen etc. */
  operational_metrics: MetricItem[]
  /** Konservativer Plan-vs-Ist-Vergleich: Vendors die Jahresbudget bereits überschritten */
  comparison_metrics: MetricItem[]
  /** Monatliche biz_share-gewichtete Betriebsausgaben (fuer Chart) */
  monthly_ist: Array<{ month: number; ist_biz: number }>
}
