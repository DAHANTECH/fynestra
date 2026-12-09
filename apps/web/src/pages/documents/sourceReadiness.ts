import type { IntegrationStatus } from '@/lib/api/integrations'
import type { DocumentSourceSyncStatusItem } from '@/lib/api/documents'
import type { BookingItem } from '@/lib/api/types'

export type DocumentSourceId =
  | 'fyrst_csv'
  | 'woocommerce'
  | 'stripe'
  | 'paypal'
  | 'gmail'
  | 'google_drive'
  | 'hubspot'

export type DocumentSourceStatus =
  | 'ready'
  | 'manual_ready'
  | 'needs_credentials'
  | 'configured_no_import'
  | 'connection_error'

export type DocumentSourceActionKind =
  | 'fyrst_upload'
  | 'open_settings'
  | 'test_connection'
  | 'start_google_drive_oauth'
  | 'scan_drive_inbox'
  | 'sync_source'

export interface DocumentSourceAction {
  kind: DocumentSourceActionKind
  label: string
  title: string
  enabled: boolean
  service?: Exclude<DocumentSourceId, 'fyrst_csv'>
}

export interface DocumentSourceReadiness {
  id: DocumentSourceId
  label: string
  kind: 'bank_csv' | 'api' | 'mail' | 'drive' | 'crm'
  role: string
  status: DocumentSourceStatus
  configured: boolean
  oauthAuthorized?: boolean
  testedOk?: boolean
  testedError?: boolean
  lastTestedAt?: string | null
  lastMessage?: string | null
  lastSyncAt?: string | null
  lastSyncStatus?: DocumentSourceSyncStatusItem['status']
  lastSyncMessage?: string | null
  lastSyncItemCount?: number
  lastSyncImportedCount?: number
  lastSyncUpdatedCount?: number
  lastSyncFeeCount?: number
  count: number
  volume: number
  months: number[]
  coverage: string
  capabilityBadges: string[]
  primaryAction: DocumentSourceAction
  secondaryAction?: DocumentSourceAction | null
  nextStep: string
}

const MONTH_LABELS = ['Jan', 'Feb', 'Mär', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez']

function bookingMonth(booking: BookingItem, year: number): number | null {
  const match = booking.date.match(/^(\d{4})-(\d{2})-/)
  if (!match || Number(match[1]) !== year) return null
  const month = Number(match[2])
  return month >= 1 && month <= 12 ? month : null
}

export function formatReadinessMonths(months: number[]): string {
  if (months.length === 0) return 'keine Monate'
  if (months.length === 12) return 'alle Monate'
  return months.map((month) => MONTH_LABELS[month - 1] ?? String(month)).join(', ')
}

function integrationByService(integrations: IntegrationStatus[]): Map<string, IntegrationStatus> {
  return new Map(integrations.map((integration) => [integration.service, integration]))
}

function integrationFieldFilled(integration: IntegrationStatus | undefined, key: string): boolean {
  return Boolean(integration?.fields.find((field) => field.key === key)?.filled)
}

function integrationStatus(service: string, integrations: Map<string, IntegrationStatus>): {
  status: DocumentSourceStatus
  configured: boolean
  oauthAuthorized: boolean
  testedOk: boolean
  testedError: boolean
  lastTestedAt: string | null
  lastMessage: string | null
} {
  const integration = integrations.get(service)
  if (!integration?.configured) {
    return {
      status: 'needs_credentials',
      configured: false,
      oauthAuthorized: false,
      testedOk: false,
      testedError: false,
      lastTestedAt: null,
      lastMessage: null,
    }
  }
  if (integration.status === 'error') {
    return {
      status: 'connection_error',
      configured: true,
      oauthAuthorized: Boolean(integration.oauth_authorized),
      testedOk: false,
      testedError: true,
      lastTestedAt: integration.last_tested_at ?? null,
      lastMessage: integration.last_message ?? null,
    }
  }
  return {
    status: 'configured_no_import',
    configured: true,
    oauthAuthorized: Boolean(integration.oauth_authorized),
    testedOk: integration.status === 'ok',
    testedError: false,
    lastTestedAt: integration.last_tested_at ?? null,
    lastMessage: integration.last_message ?? null,
  }
}

function sourceCoverage(count: number, volume: number, months: number[]): string {
  if (count === 0) return 'Noch keine Bewegungen im gewählten Jahr.'
  return `${count} Bewegungen · ${formatReadinessMonths(months)} · ${volume.toLocaleString('de-DE', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })} EUR Volumen`
}

export function buildDocumentSourceReadiness(
  bookings: BookingItem[],
  integrations: IntegrationStatus[],
  year: number,
  syncStatuses: DocumentSourceSyncStatusItem[] = [],
): DocumentSourceReadiness[] {
  const bankMovements = bookings.filter((booking) => bookingMonth(booking, year) !== null)
  const bankMonths = Array.from(new Set(bankMovements.map((booking) => bookingMonth(booking, year)).filter(Boolean) as number[]))
    .sort((a, b) => a - b)
  const bankVolume = bankMovements.reduce((sum, booking) => sum + Math.abs(booking.amount), 0)
  const byIntegration = integrationByService(integrations)
  const bySyncStatus = new Map(syncStatuses.map((status) => [status.source, status]))
  const apiSources: Array<{
    id: DocumentSourceId
    service: string
    label: string
    kind: DocumentSourceReadiness['kind']
    role: string
    capabilityBadges: string[]
  }> = [
    {
      id: 'woocommerce',
      service: 'woocommerce',
      label: 'WooCommerce',
      kind: 'api',
      role: 'Verkäufe und Bestellungen für Zahlungsabgleich',
      capabilityBadges: ['Credentials', 'Verbindungstest', 'Order-Kontext'],
    },
    {
      id: 'stripe',
      service: 'stripe',
      label: 'Stripe',
      kind: 'api',
      role: 'Auszahlungen und Gebühren für Netto-Matching',
      capabilityBadges: ['Credentials', 'Verbindungstest', 'Fee-Kontext'],
    },
    {
      id: 'paypal',
      service: 'paypal',
      label: 'PayPal',
      kind: 'api',
      role: 'Auszahlungen und Gebühren für Netto-Matching',
      capabilityBadges: ['Credentials', 'Verbindungstest', 'Fee-Kontext'],
    },
    {
      id: 'gmail',
      service: 'gmail',
      label: 'Gmail',
      kind: 'mail',
      role: 'Belegsuche in E-Mail-Quellen',
      capabilityBadges: ['Credentials', 'Verbindungstest', 'In-App-Suche in Belegzuordnung'],
    },
    {
      id: 'google_drive',
      service: 'google_drive',
      label: 'Google Drive',
      kind: 'drive',
      role: 'Inbox-Ordner und Bulk-Belege',
      capabilityBadges: ['Credentials', 'OAuth', 'In-App-Suche und Import in Belegzuordnung'],
    },
    {
      id: 'hubspot',
      service: 'hubspot',
      label: 'HubSpot',
      kind: 'crm',
      role: 'Kontakt- und Deal-Kontext für Zuordnung',
      capabilityBadges: ['Credentials', 'Verbindungstest', 'nur Kontextquelle'],
    },
  ]

  return [
    {
      id: 'fyrst_csv',
      label: 'Bankkonto',
      kind: 'bank_csv',
      role: 'Source of Truth für Kontobewegungen',
      status: bankMovements.length > 0 ? 'ready' : 'manual_ready',
      configured: true,
      oauthAuthorized: false,
      testedOk: true,
      testedError: false,
      lastTestedAt: null,
      lastMessage: null,
      lastSyncAt: null,
      lastSyncStatus: null,
      lastSyncMessage: null,
      lastSyncItemCount: 0,
      lastSyncImportedCount: 0,
      lastSyncUpdatedCount: 0,
      lastSyncFeeCount: 0,
      count: bankMovements.length,
      volume: bankVolume,
      months: bankMonths,
      coverage: sourceCoverage(bankMovements.length, bankVolume, bankMonths),
      capabilityBadges: ['manueller Upload', 'Bankbasis', 'Source of Truth'],
      primaryAction: {
        kind: 'fyrst_upload',
        label: bankMovements.length > 0 ? 'CSV prüfen' : 'CSV hochladen',
        title: bankMovements.length > 0
          ? 'Neue oder fehlende Kontoauszug-Monate als CSV prüfen'
          : 'Ersten Kontoauszug als CSV hochladen',
        enabled: true,
      },
      nextStep: bankMovements.length > 0
        ? 'Neue oder fehlende Kontoauszug-Monate als CSV prüfen und übernehmen.'
        : 'Ersten Kontoauszug als CSV hochladen.',
    },
    ...apiSources.map((source) => {
      const status = integrationStatus(source.service, byIntegration)
      const integration = byIntegration.get(source.service)
      const syncStatus = bySyncStatus.get(source.id)
      const driveLocalInboxConfigured = source.id === 'google_drive'
        && integrationFieldFilled(integration, 'local_receipt_inbox_path')
      const driveOauthCredentialsConfigured = source.id === 'google_drive'
        && integrationFieldFilled(integration, 'client_id')
        && integrationFieldFilled(integration, 'client_secret')
      const baseSettingsAction: DocumentSourceAction = {
        kind: 'open_settings',
        label: status.configured ? 'Einstellungen' : 'Zugangsdaten',
        title: status.configured
          ? `${source.label}-Einstellungen öffnen`
          : `${source.label}-Zugangsdaten in den Einstellungen hinterlegen`,
        enabled: true,
        service: source.id as Exclude<DocumentSourceId, 'fyrst_csv'>,
      }
      const testAction: DocumentSourceAction = {
        kind: 'test_connection',
        label: status.testedOk ? 'Erneut testen' : 'Verbindung testen',
        title: `${source.label}-Verbindung mit den gespeicherten Zugangsdaten testen`,
        enabled: status.configured,
        service: source.id as Exclude<DocumentSourceId, 'fyrst_csv'>,
      }
      const driveConnectAction: DocumentSourceAction = {
        kind: 'start_google_drive_oauth',
        label: status.oauthAuthorized ? 'Drive neu verbinden' : 'Drive verbinden',
        title: status.oauthAuthorized
          ? 'Google-Drive-OAuth erneut starten'
          : 'Google-Drive-OAuth starten',
        enabled: driveOauthCredentialsConfigured,
        service: 'google_drive',
      }
      const driveScanAction: DocumentSourceAction = {
        kind: 'scan_drive_inbox',
        label: 'Inbox scannen',
        title: 'Lokalen synchronisierten Google-Drive-Inbox-Ordner serverseitig scannen',
        enabled: true,
        service: 'google_drive',
      }
      const syncAction: DocumentSourceAction = {
        kind: 'sync_source',
        label: 'Aktualisieren',
        title: `${source.label}-Daten abrufen und als Belege-Matching-Kontext speichern`,
        enabled: status.configured,
        service: source.id as Exclude<DocumentSourceId, 'fyrst_csv'>,
      }

      let coverage = 'Keine Zugangsdaten für diese Quelle hinterlegt.'
      let nextStep = `${source.label}-Zugangsdaten in den Einstellungen hinterlegen.`
      let sourceStatus = status.status
      const hasSourceSync = source.id === 'paypal' || source.id === 'stripe' || source.id === 'woocommerce'
      if (status.configured && status.testedOk) {
        if (source.id === 'google_drive' && !status.oauthAuthorized) {
          coverage = 'Client-ID und Secret gespeichert; für die In-App-Suche fehlt noch die Google-OAuth-Autorisierung.'
          nextStep = 'Google Drive per OAuth verbinden, dann in der Belegzuordnung nach Dateien suchen.'
        } else if (source.id === 'gmail') {
          coverage = 'Verbindung ist getestet; die echte In-App-Suche steht in der Belegzuordnung bereit.'
          nextStep = 'Gmail in der Belegzuordnung für die konkrete Belegsuche nutzen.'
        } else if (source.id === 'google_drive') {
          coverage = 'Verbindung und OAuth sind vorhanden; Drive-Suche und Import stehen in der Belegzuordnung bereit.'
          nextStep = 'Google Drive in der Belegzuordnung für Trefferliste und Import nutzen.'
        } else if (source.id === 'hubspot') {
          coverage = 'Verbindung ist getestet; HubSpot bleibt Kontextquelle und kein steuerlicher Belegimport.'
          nextStep = 'HubSpot nur für Kontakt- und Deal-Kontext verwenden.'
        } else if (hasSourceSync) {
          coverage = syncStatus?.last_synced_at
            ? `${syncStatus.item_count} Ereignisse zuletzt abgerufen, ${syncStatus.imported_count} neu, ${syncStatus.updated_count} aktualisiert, ${syncStatus.fee_count} mit Gebühren.`
            : 'Verbindung ist getestet; Datenabruf für Matching-Kontext ist bereit.'
          nextStep = `${source.label} aktualisieren und Gebühren-/Zahlungskontext für den Abgleich nutzen.`
        } else {
          coverage = 'Verbindung ist getestet; ein Documents-Importer für diese Quelle ist im aktuellen Repo noch nicht aktiv.'
          nextStep = 'Quelle ist technisch verbunden, aber noch nicht als Belege-Importer im Documents-Modul verdrahtet.'
        }
      } else if (status.configured && status.testedError) {
        coverage = status.lastMessage || 'Verbindungstest fehlgeschlagen.'
        nextStep = 'Fehler beheben und Verbindung erneut testen.'
      } else if (status.configured) {
        if (source.id === 'google_drive' && !status.oauthAuthorized) {
          coverage = 'Client-ID und Secret sind gespeichert; OAuth-Autorisierung fehlt noch.'
          nextStep = 'Google Drive per OAuth verbinden und danach die Verbindung testen.'
        } else if (source.id === 'gmail') {
          coverage = 'Zugangsdaten sind gespeichert; Verbindungstest und spätere In-App-Suche sind möglich.'
          nextStep = 'Gmail-Verbindung testen und dann in der Belegzuordnung nutzen.'
        } else if (source.id === 'google_drive') {
          coverage = 'Zugangsdaten und OAuth sind vorhanden; die Verbindung wurde noch nicht getestet.'
          nextStep = 'Google-Drive-Verbindung testen und danach in der Belegzuordnung nutzen.'
        } else if (source.id === 'hubspot') {
          coverage = 'Zugangsdaten sind gespeichert; HubSpot kann als Kontextquelle getestet werden.'
          nextStep = 'HubSpot-Verbindung testen; danach bleibt es eine reine Kontextquelle.'
        } else if (hasSourceSync) {
          coverage = syncStatus?.message || 'Zugangsdaten sind gespeichert; Datenabruf und Verbindungstest sind möglich.'
          nextStep = `${source.label} aktualisieren oder Verbindung testen.`
        } else {
          coverage = 'Zugangsdaten sind gespeichert; die Verbindung kann getestet werden, ein Documents-Importer fehlt aber noch.'
          nextStep = 'Quelle testen; der Importpfad fuer Documents ist noch nicht aktiv.'
        }
      }

      if (syncStatus?.status === 'error') {
        coverage = syncStatus.message || coverage
        nextStep = 'Sync-Fehler prüfen, Zugangsdaten oder externe API-Verfügbarkeit kontrollieren und erneut aktualisieren.'
      }

      if (source.id === 'google_drive') {
        sourceStatus = status.configured && status.testedError ? 'connection_error' : 'manual_ready'
        if (driveLocalInboxConfigured && !status.oauthAuthorized) {
          coverage = 'Lokaler Drive-Inbox-Pfad ist gespeichert; OAuth ist nur für fallbezogene Drive-Suche nötig.'
          nextStep = driveOauthCredentialsConfigured
            ? 'Inbox scannen oder Google Drive per OAuth verbinden.'
            : 'Inbox scannen; OAuth Client-ID und Secret nur für direkte Drive-Suche hinterlegen.'
        } else if (!status.configured) {
          coverage = 'Lokaler Drive-Inbox-Scan nutzt gespeicherte Settings oder bekannte Standardordner; OAuth ist nur für fallbezogene Drive-Suche nötig.'
          nextStep = 'Drive-Inbox-Pfad in den Einstellungen speichern oder bekannte lokale Standardordner scannen.'
        } else if (status.configured && !status.oauthAuthorized) {
          coverage = 'Drive-Einstellungen sind gespeichert; OAuth fehlt noch für die fallbezogene Drive-Suche.'
          nextStep = driveOauthCredentialsConfigured
            ? 'Inbox scannen oder Google Drive per OAuth verbinden.'
            : 'OAuth Client-ID und Secret hinterlegen, falls direkte Drive-Suche genutzt werden soll.'
        } else if (status.configured && status.oauthAuthorized) {
          coverage = 'Lokaler Drive-Inbox-Scan ist bereit; OAuth-Drive-Suche steht zusätzlich in der Belegzuordnung bereit.'
          nextStep = 'Inbox scannen oder Drive in der Belegzuordnung für konkrete Treffer nutzen.'
        }
      }

      const primaryAction = !status.configured
        ? source.id === 'google_drive'
          ? driveScanAction
          : baseSettingsAction
        : source.id === 'google_drive' && !status.oauthAuthorized
          ? driveScanAction
          : source.id === 'google_drive'
            ? driveScanAction
            : hasSourceSync
              ? syncAction
              : testAction
      const secondaryAction = source.id === 'google_drive'
        ? status.configured && !status.oauthAuthorized
          ? driveConnectAction
          : baseSettingsAction
        : hasSourceSync && status.configured
          ? testAction
          : status.configured ? baseSettingsAction : null

      return {
        id: source.id,
        label: source.label,
        kind: source.kind,
        role: source.role,
        status: sourceStatus,
        configured: status.configured,
        oauthAuthorized: status.oauthAuthorized,
        testedOk: status.testedOk,
        testedError: status.testedError,
        lastTestedAt: status.lastTestedAt,
        lastMessage: status.lastMessage,
        lastSyncAt: syncStatus?.last_synced_at ?? null,
        lastSyncStatus: syncStatus?.status ?? null,
        lastSyncMessage: syncStatus?.message ?? null,
        lastSyncItemCount: syncStatus?.item_count ?? 0,
        lastSyncImportedCount: syncStatus?.imported_count ?? 0,
        lastSyncUpdatedCount: syncStatus?.updated_count ?? 0,
        lastSyncFeeCount: syncStatus?.fee_count ?? 0,
        count: 0,
        volume: 0,
        months: [],
        coverage,
        capabilityBadges: source.capabilityBadges,
        primaryAction,
        secondaryAction,
        nextStep,
      }
    }),
  ]
}
