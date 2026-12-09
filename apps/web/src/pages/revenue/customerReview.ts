import type { CustomerRow } from '@/lib/api/customers'
import type { CustomerDuplicateCandidate } from '@/lib/api/customerDuplicates'
import { getCustomerShaState } from './customerSha'

export type CustomerReviewFocus = 'all' | 'open' | 'duplicate' | 'sha' | 'critical'

export interface CustomerReviewSummary {
  customerId: string
  customerName: string
  hasDuplicateReview: boolean
  hasShaReview: boolean
  critical: boolean
  open: boolean
  duplicateCount: number
  maxDuplicateConfidence: number
  urgencyScore: number
  urgencyLabel: string
  detailLabel: string
  lastRelevantDate: string | null
  shaStatusLabel: string
}

export interface CustomerReviewGuidance {
  recommendation: string
  nextAction: string
}

export function getCustomerReviewSummary(
  customer: CustomerRow,
  duplicateCandidates: CustomerDuplicateCandidate[] = [],
): CustomerReviewSummary {
  const shaState = getCustomerShaState(customer)
  const duplicateCount = duplicateCandidates.length
  const maxDuplicateConfidence = duplicateCandidates.reduce((max, candidate) => Math.max(max, candidate.confidence), 0)
  const confidenceWeight = Math.min(
    maxDuplicateConfidence <= 1 ? Math.round(maxDuplicateConfidence * 100) : Math.round(maxDuplicateConfidence),
    99,
  )
  const hasDuplicateReview = duplicateCount > 0
  const hasShaReview = shaState.needsReview
  const critical = hasDuplicateReview && hasShaReview
  const open = hasDuplicateReview || hasShaReview
  const lastRelevantDate = customer.last_order_date || customer.first_order_date || null

  let urgencyScore = 0
  let urgencyLabel = 'Kein Prüffall'
  let detailLabel = 'Keine offenen Datenqualitätsfälle'

  if (critical) {
    urgencyScore = 400 + duplicateCount * 10 + confidenceWeight
    urgencyLabel = 'Kritisch'
    detailLabel = `${duplicateCount} Dubletten + ${shaState.statusLabel}`
  } else if (hasDuplicateReview) {
    urgencyScore = 300 + duplicateCount * 10 + confidenceWeight
    urgencyLabel = 'Dubletten prüfen'
    detailLabel = `${duplicateCount} mögliche Dubletten`
  } else if (shaState.hasConflict) {
    urgencyScore = 220
    urgencyLabel = 'Produktversion-Widerspruch'
    detailLabel = shaState.statusLabel
  } else if (shaState.missingButExpected) {
    urgencyScore = 180
    urgencyLabel = 'Produktversion fehlt'
    detailLabel = shaState.statusLabel
  }

  return {
    customerId: customer.id,
    customerName: customer.name,
    hasDuplicateReview,
    hasShaReview,
    critical,
    open,
    duplicateCount,
    maxDuplicateConfidence,
    urgencyScore,
    urgencyLabel,
    detailLabel,
    lastRelevantDate,
    shaStatusLabel: shaState.statusLabel,
  }
}

export function matchesCustomerReviewFocus(summary: CustomerReviewSummary, focus: CustomerReviewFocus) {
  if (focus === 'all') return true
  if (focus === 'open') return summary.open
  if (focus === 'duplicate') return summary.hasDuplicateReview
  if (focus === 'sha') return summary.hasShaReview
  if (focus === 'critical') return summary.critical
  return true
}

function compareNullableDateDesc(a: string | null, b: string | null) {
  if (a === b) return 0
  if (!a) return 1
  if (!b) return -1
  return b.localeCompare(a)
}

export function compareCustomerReviewSummaries(a: CustomerReviewSummary, b: CustomerReviewSummary) {
  return (
    b.urgencyScore - a.urgencyScore ||
    compareNullableDateDesc(a.lastRelevantDate, b.lastRelevantDate) ||
    b.duplicateCount - a.duplicateCount ||
    a.customerName.localeCompare(b.customerName, 'de')
  )
}

export function adjacentReviewCustomerId(customerIds: string[], currentCustomerId: string, direction: -1 | 1) {
  const currentIndex = customerIds.indexOf(currentCustomerId)
  if (currentIndex === -1) return null
  const nextIndex = currentIndex + direction
  if (nextIndex < 0 || nextIndex >= customerIds.length) return null
  return customerIds[nextIndex] ?? null
}

export function customerReviewGuidance(summary: CustomerReviewSummary): CustomerReviewGuidance {
  if (summary.critical) {
    return {
      recommendation: 'Zuerst den führenden Kontakt für die Dubletten festlegen und danach die Produktversion im Kaufprofil bestätigen.',
      nextAction: 'Im Review-Block den Hauptkontakt bestimmen und anschließend die richtige Produktversion setzen.',
    }
  }
  if (summary.hasDuplicateReview) {
    return {
      recommendation: 'Die verdächtigen Kontakte auf identische E-Mail, Adresse und Kaufhistorie prüfen und dann zusammenführen oder getrennt lassen.',
      nextAction: 'Im Review-Block direkt für die nächste Dublette entscheiden.',
    }
  }
  if (summary.shaStatusLabel.includes('Automatik')) {
    return {
      recommendation: 'Automatisch erkannte und manuelle Produktversion gegeneinander prüfen und nur die fachlich richtige Version stehen lassen.',
      nextAction: 'Die Produktversion im Kaufprofil oben anpassen und speichern.',
    }
  }
  if (summary.hasShaReview) {
    return {
      recommendation: 'Die Produktversion aus Kaufdatum, Produkt und CRM-Hinweisen ableiten und im Kaufprofil nachtragen.',
      nextAction: 'Die Produktversion im Kaufprofil oben auswählen und danach zum nächsten Fall weitergehen.',
    }
  }
  return {
    recommendation: 'Keine offene Review-Aktion.',
    nextAction: 'Zum nächsten Prüffall wechseln oder das Profil normal bearbeiten.',
  }
}
