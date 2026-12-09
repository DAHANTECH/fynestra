// Reine Rechen- und Filterlogik fuer die Lieferanten-Datenbank.
// Keine React-Abhaengigkeit -> isoliert testbar (vendorMath.test.ts).
import type { VendorRow, VendorStatus } from '@/lib/api/types'

// 'biz' = betrieblich-gewichtet, nur BETRIEBSAUSG (Steuer-Sicht)
// 'gesamt' = voller Betrag, alle Kategorien, ungewichtet (Cash-Sicht)
// Interne Benennung stimmt mit UI-Label "Gesamt" überein - kein Bezeichnungs-Split mehr.
export type Weighting = 'biz' | 'gesamt'
export type Bereich = 'firma' | 'privat' | 'gemischt' | 'ohne'

// Kategorie-Schluessel fuer Filter/Counts: echte category_id, oder Sentinel
// fuer Lieferanten ohne Kategorie (cost_type dann null).
export const NO_CATEGORY = '__none__'

export function bereichOf(v: VendorRow): Bereich {
  switch (v.cost_type) {
    case 'BETRIEBSAUSG': return 'firma'
    case 'PRIVATAUSG':   return 'privat'
    case 'GEMISCHT':     return 'gemischt'
    default:             return 'ohne'
  }
}

export interface CostFields {
  planMonthly: number
  planYearly: number
  istYearly: number
}

// Waehlt je nach Gewichtung die betrieblich-gewichteten oder die Gesamt-Felder.
export function vendorCost(v: VendorRow, w: Weighting): CostFields {
  return w === 'gesamt'
    ? { planMonthly: v.monthly_cost_brutto, planYearly: v.yearly_cost_brutto, istYearly: v.ist_jahr_brutto }
    : { planMonthly: v.monthly_cost,        planYearly: v.yearly_cost,        istYearly: v.ist_jahr }
}

function round2(n: number): number {
  return Math.round((n + Number.EPSILON) * 100) / 100
}

// Summiert Plan (Monat/Jahr) und Ist (Jahr) ueber eine Lieferantenmenge.
// Auf 2 Nachkommastellen gerundet (vermeidet Float-Rauschen in der Anzeige).
//
// 'biz' summiert NUR Betriebsausgaben (cost_type==='BETRIEBSAUSG'), biz_share-gewichtet.
// 'gesamt' summiert alle (volle Sicht, ungewichtet) - was Cash rausgeht.
export function sumCosts(vendors: VendorRow[], w: Weighting): CostFields {
  const scope = w === 'biz' ? vendors.filter(v => v.cost_type === 'BETRIEBSAUSG') : vendors
  const acc = scope.reduce((a, v) => {
    const c = vendorCost(v, w)
    a.planMonthly += c.planMonthly
    a.planYearly  += c.planYearly
    a.istYearly   += c.istYearly
    return a
  }, { planMonthly: 0, planYearly: 0, istYearly: 0 })
  return { planMonthly: round2(acc.planMonthly), planYearly: round2(acc.planYearly), istYearly: round2(acc.istYearly) }
}

export interface VendorFilterState {
  cats: Set<string>          // category_id oder NO_CATEGORY; leer = alle
  bereich: Set<Bereich>      // leer = alle
  status: Set<VendorStatus>  // leer = alle
  search: string
}

export function emptyFilter(): VendorFilterState {
  return { cats: new Set(), bereich: new Set(), status: new Set(), search: '' }
}

// Leere Achse = kein Filter (alle passieren). Nicht-leere Achse = nur Mitglieder.
export function matchesVendor(v: VendorRow, f: VendorFilterState): boolean {
  if (f.cats.size && !f.cats.has(v.category_id ?? NO_CATEGORY)) return false
  if (f.bereich.size && !f.bereich.has(bereichOf(v))) return false
  if (f.status.size && !f.status.has(v.status)) return false
  if (f.search.trim()) {
    const q = f.search.trim().toLowerCase()
    const hay = (v.name + ' ' + (v.category_name ?? '')).toLowerCase()
    if (!hay.includes(q)) return false
  }
  return true
}

export function filterVendors(vendors: VendorRow[], f: VendorFilterState): VendorRow[] {
  return vendors.filter(v => matchesVendor(v, f))
}

// Zaehlt Lieferanten je Schluessel. Genutzt fuer Chip-Counts (jeweils ueber die
// Menge, die durch die ANDEREN Achsen gefiltert ist - ehrliches "was bleibt waehlbar").
export function countBy<T extends string>(vendors: VendorRow[], key: (v: VendorRow) => T): Map<T, number> {
  const m = new Map<T, number>()
  for (const v of vendors) {
    const k = key(v)
    m.set(k, (m.get(k) ?? 0) + 1)
  }
  return m
}
