import type { IntegrationStatus } from '@/lib/api/integrations'
import type { ReceiptItem } from '@/lib/api/types'

export type ReceiptSourceSearchService = 'gmail' | 'google_drive' | 'hubspot'

export interface ReceiptSourceSearchQuery {
  id: string
  label: string
  query: string
  openUrl: string | null
}

export interface ReceiptSourceSearchPlan {
  service: ReceiptSourceSearchService
  label: string
  connectorStatus: 'ready' | 'configured' | 'error' | 'missing'
  connectorLabel: string
  helperText: string
  queries: ReceiptSourceSearchQuery[]
  launchHomeUrl: string
  inAppSearchAvailable: boolean
  inAppSearchLabel: string
}

function quote(value: string): string {
  return `"${value}"`
}

function formatAmountToken(value: number | null | undefined): string | null {
  if (value === null || value === undefined || !Number.isFinite(value)) return null
  return Math.abs(value).toLocaleString('de-DE', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
    useGrouping: false,
  })
}

function normalizeStem(value: string): string {
  return value
    .replace(/\.[A-Za-z0-9]+$/u, '')
    .replace(/[_-]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

function currentFileStem(receipt: ReceiptItem): string | null {
  if (!receipt.file_path) return null
  const parts = receipt.file_path.split(/[\\/]/)
  const filename = parts[parts.length - 1] || ''
  return normalizeStem(filename)
}

function originalPathStem(receipt: ReceiptItem): string | null {
  const originalPath = receipt.upload_context?.original_path
  if (!originalPath) return null
  const parts = originalPath.split(/[\\/]/)
  const filename = parts[parts.length - 1] || ''
  return normalizeStem(filename)
}

function uniqueQueries(candidates: Array<Omit<ReceiptSourceSearchQuery, 'openUrl'> & { rawUrl?: string | null }>): ReceiptSourceSearchQuery[] {
  const seen = new Set<string>()
  const queries: ReceiptSourceSearchQuery[] = []
  for (const candidate of candidates) {
    const normalized = candidate.query.trim()
    if (!normalized) continue
    const key = `${candidate.id}:${normalized.toLowerCase()}`
    if (seen.has(key)) continue
    seen.add(key)
    queries.push({
      id: candidate.id,
      label: candidate.label,
      query: normalized,
      openUrl: candidate.rawUrl ?? null,
    })
  }
  return queries
}

function connectorMeta(service: ReceiptSourceSearchService, integrations: IntegrationStatus[]): {
  connectorStatus: ReceiptSourceSearchPlan['connectorStatus']
  connectorLabel: string
  helperText: string
} {
  const integration = integrations.find((item) => item.service === service)
  if (!integration?.configured) {
    return {
      connectorStatus: 'missing',
      connectorLabel: 'Connector nicht konfiguriert',
      helperText: 'Direkte Browser-Suche ist möglich, aber FYNESTRA hat noch keinen eigenen Zugriff auf diese Quelle.',
    }
  }
  if (integration.status === 'error') {
    return {
      connectorStatus: 'error',
      connectorLabel: 'Connector fehlerhaft',
      helperText: integration.last_message || 'Zugangsdaten prüfen und Verbindung erneut testen.',
    }
  }
  if (integration.status === 'ok') {
    return {
      connectorStatus: 'ready',
      connectorLabel: 'Connector bereit',
      helperText: 'Quelle ist angebunden. Browser-Launcher und echte Trefferliste koennen von hier aus genutzt werden.',
    }
  }
  return {
    connectorStatus: 'configured',
    connectorLabel: 'Connector konfiguriert',
    helperText: 'Zugangsdaten sind gespeichert. Fuer echte Trefferlisten fehlt noch ein erfolgreicher Verbindungstest oder OAuth.',
  }
}

export function buildReceiptSourceSearchPlans(
  receipt: ReceiptItem,
  integrations: IntegrationStatus[],
): ReceiptSourceSearchPlan[] {
  const party = receipt.vendor_name || receipt.booking_context?.counterparty || null
  const invoiceNumber = receipt.invoice_number || null
  const amountToken = formatAmountToken(receipt.gross_amount ?? receipt.booking_context?.amount)
  const fileStem = originalPathStem(receipt) || currentFileStem(receipt)
  const bookingDate = receipt.document_date || receipt.booking_context?.booking_date || null

  const gmailQueries = uniqueQueries([
    invoiceNumber ? {
      id: 'invoice',
      label: 'Rechnungsnummer',
      query: `has:attachment ${quote(invoiceNumber)}`,
      rawUrl: `https://mail.google.com/mail/u/0/#search/${encodeURIComponent(`has:attachment ${quote(invoiceNumber)}`)}`,
    } : null,
    party ? {
      id: 'party',
      label: 'Absender',
      query: `has:attachment ${quote(party)}${amountToken ? ` ${quote(amountToken)}` : ''}`,
      rawUrl: `https://mail.google.com/mail/u/0/#search/${encodeURIComponent(`has:attachment ${quote(party)}${amountToken ? ` ${quote(amountToken)}` : ''}`)}`,
    } : null,
    fileStem ? {
      id: 'file',
      label: 'Dateiname',
      query: `has:attachment ${quote(fileStem)}${bookingDate ? ` ${quote(bookingDate)}` : ''}`,
      rawUrl: `https://mail.google.com/mail/u/0/#search/${encodeURIComponent(`has:attachment ${quote(fileStem)}${bookingDate ? ` ${quote(bookingDate)}` : ''}`)}`,
    } : null,
  ].filter(Boolean) as Array<Omit<ReceiptSourceSearchQuery, 'openUrl'> & { rawUrl?: string | null }>)

  const driveQueries = uniqueQueries([
    invoiceNumber ? {
      id: 'invoice',
      label: 'Rechnungsnummer',
      query: quote(invoiceNumber),
      rawUrl: `https://drive.google.com/drive/search?q=${encodeURIComponent(quote(invoiceNumber))}`,
    } : null,
    party ? {
      id: 'party',
      label: 'Lieferant + Betrag',
      query: `${quote(party)}${amountToken ? ` ${quote(amountToken)}` : ''}`,
      rawUrl: `https://drive.google.com/drive/search?q=${encodeURIComponent(`${quote(party)}${amountToken ? ` ${quote(amountToken)}` : ''}`)}`,
    } : null,
    fileStem ? {
      id: 'file',
      label: 'Dateiname',
      query: quote(fileStem),
      rawUrl: `https://drive.google.com/drive/search?q=${encodeURIComponent(quote(fileStem))}`,
    } : null,
  ].filter(Boolean) as Array<Omit<ReceiptSourceSearchQuery, 'openUrl'> & { rawUrl?: string | null }>)

  const hubspotQueries = uniqueQueries([
    party ? {
      id: 'party',
      label: 'Firma / Kontakt',
      query: party,
      rawUrl: null,
    } : null,
    invoiceNumber ? {
      id: 'invoice',
      label: 'Rechnungsnummer',
      query: invoiceNumber,
      rawUrl: null,
    } : null,
    fileStem ? {
      id: 'file',
      label: 'Dateiname',
      query: fileStem,
      rawUrl: null,
    } : null,
  ].filter(Boolean) as Array<Omit<ReceiptSourceSearchQuery, 'openUrl'> & { rawUrl?: string | null }>)

  const gmailIntegration = integrations.find((item) => item.service === 'gmail')
  const driveIntegration = integrations.find((item) => item.service === 'google_drive')

  const plans: ReceiptSourceSearchPlan[] = [
    {
      service: 'gmail',
      label: 'Gmail',
      ...connectorMeta('gmail', integrations),
      queries: gmailQueries,
      launchHomeUrl: 'https://mail.google.com/',
      inAppSearchAvailable: Boolean(gmailIntegration?.configured),
      inAppSearchLabel: gmailIntegration?.configured
        ? 'Echte Trefferliste kann geladen werden.'
        : 'Fuer eine In-App-Trefferliste braucht FYNESTRA eine konfigurierte Gmail-Integration.',
    },
    {
      service: 'google_drive',
      label: 'Google Drive',
      ...connectorMeta('google_drive', integrations),
      queries: driveQueries,
      launchHomeUrl: 'https://drive.google.com/drive/my-drive',
      inAppSearchAvailable: Boolean(driveIntegration?.configured && driveIntegration.oauth_authorized),
      inAppSearchLabel: driveIntegration?.configured && driveIntegration.oauth_authorized
        ? 'Echte Trefferliste kann geladen werden.'
        : 'Fuer eine In-App-Trefferliste braucht FYNESTRA eine verbundene Google-Drive-OAuth-Session.',
    },
    {
      service: 'hubspot',
      label: 'HubSpot',
      ...connectorMeta('hubspot', integrations),
      queries: hubspotQueries,
      launchHomeUrl: 'https://app.hubspot.com/',
      inAppSearchAvailable: false,
      inAppSearchLabel: 'HubSpot bleibt in diesem Slice beim Browser-Launcher, damit Belegsuche und CRM-Suche nicht vermischt werden.',
    },
  ]

  return plans.filter((plan) => plan.queries.length > 0)
}
