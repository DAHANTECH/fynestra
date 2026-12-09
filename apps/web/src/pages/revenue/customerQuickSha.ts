import type { CustomerRow } from '@/lib/api/customers'
import type { CustomerReviewSummary } from './customerReview'
import { getCustomerShaState } from './customerSha'

export function isSimpleQuickShaCandidate(customer: CustomerRow, reviewSummary: CustomerReviewSummary) {
  const shaState = getCustomerShaState(customer)
  return shaState.missingButExpected && !reviewSummary.hasDuplicateReview && !reviewSummary.critical
}

export function quickShaFormIsDirty(initialValue: string, nextValue: string) {
  return initialValue !== nextValue
}

export function canSaveQuickSha(initialValue: string, nextValue: string) {
  return quickShaFormIsDirty(initialValue, nextValue) && Boolean(nextValue.trim())
}
