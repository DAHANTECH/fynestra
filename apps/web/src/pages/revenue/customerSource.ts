import type { CustomerRow } from '@/lib/api/customers'

export type CustomerSourceBucket = 'buyer' | 'mixed' | 'seed' | 'contact'
export type CustomerSourceFilter = 'all' | CustomerSourceBucket
export type PurchaseHistoryFilter = 'all' | 'with' | 'without'

type Tone = 'neutral' | 'good' | 'warn'

function normalizedSource(source: string | null | undefined) {
  return (source || '').trim().toLowerCase()
}

function sourceIncludes(source: string | null | undefined, token: string) {
  return normalizedSource(source).includes(token)
}

export function customerHasPurchaseHistory(customer: CustomerRow) {
  return Boolean(
    (customer.order_count || 0) > 0 ||
    (customer.order_history ?? []).some(order => order.paid) ||
    (customer.revenue_netto || 0) > 0 ||
    (customer.revenue_brutto || 0) > 0 ||
    customer.first_order_date ||
    customer.last_order_date
  )
}

export function customerHasSeedSource(customer: CustomerRow) {
  return sourceIncludes(customer.external_source, 'partner_seed')
}

export function customerSourceBucket(customer: CustomerRow): CustomerSourceBucket {
  const hasSeed = customerHasSeedSource(customer)
  const hasPurchaseHistory = customerHasPurchaseHistory(customer)
  if (hasSeed && hasPurchaseHistory) return 'mixed'
  if (hasSeed) return 'seed'
  if (hasPurchaseHistory) return 'buyer'
  return 'contact'
}

export function customerSourceLabel(bucket: CustomerSourceBucket) {
  switch (bucket) {
    case 'buyer':
      return 'Käufer'
    case 'mixed':
      return 'Seed + Käufe'
    case 'seed':
      return 'Seed'
    case 'contact':
      return 'Kontakt'
  }
}

export function customerSourceTone(bucket: CustomerSourceBucket): Tone {
  switch (bucket) {
    case 'buyer':
      return 'good'
    case 'seed':
      return 'warn'
    case 'mixed':
    case 'contact':
      return 'neutral'
  }
}

export function customerSourceDetail(customer: CustomerRow) {
  const labels: string[] = []
  const source = normalizedSource(customer.external_source)
  if (sourceIncludes(source, 'woocommerce')) labels.push('WooCommerce')
  if (sourceIncludes(source, 'partner_seed')) labels.push('Kontakt-Seed')
  if (sourceIncludes(source, 'hubspot')) labels.push('HubSpot')
  if (sourceIncludes(source, 'typeform')) labels.push('Typeform')
  if (sourceIncludes(source, 'lexoffice')) labels.push('lexoffice')
  if (sourceIncludes(source, 'csv_import')) labels.push('CSV-Import')
  if (sourceIncludes(source, 'manual')) labels.push('Manuell')
  if (sourceIncludes(source, 'vision_klassifikation')) labels.push('Klassifikation')

  if (labels.length > 0) {
    return labels.filter((label, index) => labels.indexOf(label) === index).join(' + ')
  }
  return customerHasPurchaseHistory(customer) ? 'Einkaufshistorie vorhanden' : 'Kontakt ohne Kaufhistorie'
}

export function matchesCustomerSourceFilter(customer: CustomerRow, filter: CustomerSourceFilter) {
  return filter === 'all' ? true : customerSourceBucket(customer) === filter
}

export function matchesPurchaseHistoryFilter(customer: CustomerRow, filter: PurchaseHistoryFilter) {
  const hasPurchaseHistory = customerHasPurchaseHistory(customer)
  if (filter === 'with') return hasPurchaseHistory
  if (filter === 'without') return !hasPurchaseHistory
  return true
}
