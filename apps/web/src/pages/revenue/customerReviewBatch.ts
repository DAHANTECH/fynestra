import type { CustomerRow } from '@/lib/api/customers'
import type { CustomerDuplicateCandidate } from '@/lib/api/customerDuplicates'
import type { CustomerReviewSummary } from './customerReview'
import { isSimpleQuickShaCandidate } from './customerQuickSha'
import { getQuickDuplicateCandidate } from './customerQuickDuplicate'

export interface ReviewQueueBatchItem {
  customer: CustomerRow
  summary: CustomerReviewSummary
  duplicateCandidates?: CustomerDuplicateCandidate[]
}

export interface ReviewQueueBatchDuplicateDecision {
  customer: CustomerRow
  candidate: CustomerDuplicateCandidate
}

export interface ReviewQueueBatchSelection {
  selected: ReviewQueueBatchItem[]
  eligibleSha: ReviewQueueBatchItem[]
  eligibleDuplicateKeep: ReviewQueueBatchDuplicateDecision[]
  blocked: ReviewQueueBatchItem[]
}

export function canBatchKeepDuplicateSeparate(item: ReviewQueueBatchItem) {
  if (item.summary.critical) return false
  if (!item.summary.hasDuplicateReview) return false
  if (item.summary.duplicateCount !== 1) return false
  return Boolean(getQuickDuplicateCandidate(item.duplicateCandidates ?? []))
}

export function collectReviewQueueBatchSelection(
  items: ReviewQueueBatchItem[],
  selectedIds: Set<string>,
): ReviewQueueBatchSelection {
  const selected = items.filter(item => selectedIds.has(item.customer.id))
  const eligibleSha = selected.filter(item => isSimpleQuickShaCandidate(item.customer, item.summary))
  const eligibleDuplicateKeep = selected.flatMap(item => {
    if (!canBatchKeepDuplicateSeparate(item)) return []
    const candidate = getQuickDuplicateCandidate(item.duplicateCandidates ?? [])
    return candidate ? [{ customer: item.customer, candidate }] : []
  })
  const blocked = selected.filter(item => {
    const shaEligible = eligibleSha.some(entry => entry.customer.id === item.customer.id)
    const duplicateEligible = eligibleDuplicateKeep.some(entry => entry.customer.id === item.customer.id)
    return !shaEligible && !duplicateEligible
  })

  return {
    selected,
    eligibleSha,
    eligibleDuplicateKeep,
    blocked,
  }
}
