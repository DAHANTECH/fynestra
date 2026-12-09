import type { CustomerRow } from '@/lib/api/customers'

type CustomerShaLike = Pick<CustomerRow,
  'sha_version' | 'sha_version_auto' | 'sha_version_override' | 'products' | 'order_history' | 'product_types'
>

function hasProductType(customer: CustomerShaLike, kinds: string[]) {
  const matches = (product: string) => kinds.includes(customer.product_types?.[product] ?? '')
  return (customer.order_history ?? []).some(order => order.paid && order.products.some(matches))
    || (customer.products ?? []).some(matches)
}

export function customerHasShaPurchase(customer: CustomerShaLike) {
  if (customer.sha_version || customer.sha_version_auto || customer.sha_version_override) return true
  return hasProductType(customer, ['versioned', 'unversioned'])
}

export function customerHasVersionedProductPurchase(customer: CustomerShaLike) {
  if (customer.sha_version || customer.sha_version_auto || customer.sha_version_override) return true
  return hasProductType(customer, ['versioned'])
}

export function effectiveCustomerShaVersion(customer: CustomerShaLike) {
  return customer.sha_version_override || customer.sha_version_auto || customer.sha_version || null
}

export function getCustomerShaState(customer: CustomerShaLike) {
  const automaticVersion = customer.sha_version_auto || null
  const manualVersion = customer.sha_version_override || null
  const effectiveVersion = effectiveCustomerShaVersion(customer)
  const hasShaPurchase = customerHasShaPurchase(customer)
  const hasVersionedProductPurchase = customerHasVersionedProductPurchase(customer)
  const hasConflict = Boolean(manualVersion && automaticVersion && manualVersion !== automaticVersion)
  const missingButExpected = Boolean(!effectiveVersion && hasVersionedProductPurchase)
  const needsReview = hasConflict || missingButExpected

  let sourceLabel = 'Nicht erkannt'
  if (manualVersion && automaticVersion) {
    sourceLabel = manualVersion === automaticVersion ? 'Manuell bestätigt' : 'Manuell überschreibt Automatik'
  } else if (manualVersion) {
    sourceLabel = 'Manuell gesetzt'
  } else if (automaticVersion) {
    sourceLabel = 'Automatisch erkannt'
  }

  let statusLabel = 'Kein zugeordnetes Produkt erkannt'
  if (hasConflict) {
    statusLabel = `Prüfen: Automatik ${automaticVersion}, manuell ${manualVersion}`
  } else if (missingButExpected) {
    statusLabel = 'Prüfen: Produktkauf ohne Version'
  } else if (effectiveVersion) {
    statusLabel = 'Plausibel'
  } else if (hasShaPurchase) {
    statusLabel = 'Produkt erkannt'
  }

  const tone: 'warn' | 'good' | 'neutral' = needsReview
    ? 'warn'
    : effectiveVersion
      ? 'good'
      : 'neutral'

  return {
    automaticVersion,
    manualVersion,
    effectiveVersion,
    hasShaPurchase,
    hasVersionedProductPurchase,
    hasConflict,
    missingButExpected,
    needsReview,
    sourceLabel,
    statusLabel,
    tone,
  }
}
