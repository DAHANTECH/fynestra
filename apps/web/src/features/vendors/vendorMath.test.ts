import { describe, it, expect } from 'vitest'
import type { VendorRow } from '@/lib/api/types'
import {
  bereichOf, vendorCost, sumCosts, filterVendors, countBy,
  emptyFilter, NO_CATEGORY, type VendorFilterState,
} from './vendorMath'

// Fixture-Factory: nur die fuer Mathe/Filter relevanten Felder variieren,
// Rest mit plausiblen Defaults.
function vendor(p: Partial<VendorRow>): VendorRow {
  return {
    id: 'v', name: 'V', category_name: 'Kat', category_id: 'c1',
    cost_type: 'BETRIEBSAUSG', status: 'active', rhythm: 'monthly',
    price_netto: 0, monthly_cost: 0, yearly_cost: 0, biz_share: 1,
    has_override: false, email: null, ust_idnr: null, iban: null,
    strasse: null, plz: null, ort: null, land: null, notes: null, url: null,
    ist_jahr: 0, monthly_cost_brutto: 0, yearly_cost_brutto: 0, ist_jahr_brutto: 0, ausgaben_typ: 'abo', last_expense_date: null,
    ...p,
  }
}

describe('bereichOf', () => {
  it('mappt cost_type auf Bereich', () => {
    expect(bereichOf(vendor({ cost_type: 'BETRIEBSAUSG' }))).toBe('firma')
    expect(bereichOf(vendor({ cost_type: 'PRIVATAUSG' }))).toBe('privat')
    expect(bereichOf(vendor({ cost_type: 'GEMISCHT' }))).toBe('gemischt')
    expect(bereichOf(vendor({ cost_type: null }))).toBe('ohne')
  })
})

describe('vendorCost / sumCosts', () => {
  const biz = vendor({
    monthly_cost: 50, yearly_cost: 600, ist_jahr: 80,
    monthly_cost_brutto: 100, yearly_cost_brutto: 1200, ist_jahr_brutto: 160,
  })

  it('vendorCost waehlt je Gewichtung die richtigen Felder', () => {
    expect(vendorCost(biz, 'biz')).toEqual({ planMonthly: 50, planYearly: 600, istYearly: 80 })
    expect(vendorCost(biz, 'gesamt')).toEqual({ planMonthly: 100, planYearly: 1200, istYearly: 160 })
  })

  it('sumCosts summiert betrieblich', () => {
    const r = sumCosts([biz, biz], 'biz')
    expect(r).toEqual({ planMonthly: 100, planYearly: 1200, istYearly: 160 })
  })

  it('sumCosts summiert brutto', () => {
    const r = sumCosts([biz, biz], 'gesamt')
    expect(r).toEqual({ planMonthly: 200, planYearly: 2400, istYearly: 320 })
  })

  it('leere Menge -> 0', () => {
    expect(sumCosts([], 'biz')).toEqual({ planMonthly: 0, planYearly: 0, istYearly: 0 })
  })

  it('biz-Modus zaehlt nur BETRIEBSAUSG; brutto alle', () => {
    const privat = vendor({
      cost_type: 'PRIVATAUSG', monthly_cost: 30, yearly_cost: 360, ist_jahr: 0,
      monthly_cost_brutto: 30, yearly_cost_brutto: 360, ist_jahr_brutto: 90,
    })
    // biz: privat wird ausgeschlossen -> nur der BETRIEBSAUSG-biz-Vendor zaehlt
    expect(sumCosts([biz, privat], 'biz')).toEqual({ planMonthly: 50, planYearly: 600, istYearly: 80 })
    // brutto: beide zaehlen
    expect(sumCosts([biz, privat], 'gesamt')).toEqual({ planMonthly: 130, planYearly: 1560, istYearly: 250 })
  })

  it('onetime: Plan-Monat 0, Plan-Jahr voll (Backend liefert so)', () => {
    const one = vendor({ rhythm: 'onetime', monthly_cost: 0, yearly_cost: 500, monthly_cost_brutto: 0, yearly_cost_brutto: 500 })
    expect(sumCosts([one], 'biz')).toEqual({ planMonthly: 0, planYearly: 500, istYearly: 0 })
  })

  it('rundet Float-Rauschen weg', () => {
    const a = vendor({ monthly_cost: 0.1 }); const b = vendor({ monthly_cost: 0.2 })
    expect(sumCosts([a, b], 'biz').planMonthly).toBe(0.3)
  })
})

describe('matchesVendor / filterVendors', () => {
  const vendors = [
    vendor({ id: 'a', name: 'Adobe',  category_id: 'design', category_name: 'Design', cost_type: 'BETRIEBSAUSG', status: 'active' }),
    vendor({ id: 'b', name: 'Bahn',   category_id: 'reise',  cost_type: 'GEMISCHT',     status: 'active' }),
    vendor({ id: 'c', name: 'Privat', category_id: 'priv',   cost_type: 'PRIVATAUSG',   status: 'cancelled' }),
    vendor({ id: 'd', name: 'Ohne',   category_id: null,     cost_type: null,           status: 'paused' }),
  ]

  it('leerer Filter = alle', () => {
    expect(filterVendors(vendors, emptyFilter())).toHaveLength(4)
  })

  it('Kategorie-Multiselect (mehrere)', () => {
    const f: VendorFilterState = { ...emptyFilter(), cats: new Set(['design', 'reise']) }
    expect(filterVendors(vendors, f).map(v => v.id)).toEqual(['a', 'b'])
  })

  it('NO_CATEGORY trifft Lieferanten ohne Kategorie', () => {
    const f: VendorFilterState = { ...emptyFilter(), cats: new Set([NO_CATEGORY]) }
    expect(filterVendors(vendors, f).map(v => v.id)).toEqual(['d'])
  })

  it('Bereich-Achse', () => {
    const f: VendorFilterState = { ...emptyFilter(), bereich: new Set(['firma', 'gemischt']) }
    expect(filterVendors(vendors, f).map(v => v.id)).toEqual(['a', 'b'])
  })

  it('Status-Achse', () => {
    const f: VendorFilterState = { ...emptyFilter(), status: new Set(['cancelled']) }
    expect(filterVendors(vendors, f).map(v => v.id)).toEqual(['c'])
  })

  it('Achsen kombiniert (UND)', () => {
    const f: VendorFilterState = { ...emptyFilter(), bereich: new Set(['firma']), status: new Set(['active']) }
    expect(filterVendors(vendors, f).map(v => v.id)).toEqual(['a'])
  })

  it('Suche ueber Name und Kategorie', () => {
    expect(filterVendors(vendors, { ...emptyFilter(), search: 'bahn' }).map(v => v.id)).toEqual(['b'])
    expect(filterVendors(vendors, { ...emptyFilter(), search: 'design' }).map(v => v.id)).toEqual(['a'])
  })
})

describe('countBy', () => {
  it('zaehlt je Schluessel', () => {
    const vendors = [
      vendor({ cost_type: 'BETRIEBSAUSG' }),
      vendor({ cost_type: 'BETRIEBSAUSG' }),
      vendor({ cost_type: 'PRIVATAUSG' }),
    ]
    const m = countBy(vendors, bereichOf)
    expect(m.get('firma')).toBe(2)
    expect(m.get('privat')).toBe(1)
    expect(m.get('gemischt')).toBeUndefined()
  })
})
