import { describe, expect, it } from 'vitest'
import { kundenansichtQuery } from '@/lib/api/kundenansicht'
import type { KundenansichtKunde } from '@/lib/api/kundenansicht'
import { kartenPunkte, pixelJeKm, projiziere, prüfeUmkreis } from './kundenansichtLogik'

function kunde(id: string, teil: Partial<KundenansichtKunde>): KundenansichtKunde {
  return {
    id, name: `Kunde ${id}`, email: null, plz: null, ort: null, land: null, ust_idnr: null, b2b: false,
    produkte: [], lat: null, lon: null, karten_plz: null, entfernung_km: null, grundlage: 'grundlage_fehlt',
    grundlage_text: '', nachweis_quelle: null, nachweis_datum: null, uwg_7_3: {}, ...teil,
  }
}

describe('kundenansichtQuery', () => {
  it('setzt den Umkreis nur vollständig', () => {
    expect(kundenansichtQuery({})).toBe('')
    expect(kundenansichtQuery({ zentrumPlz: '10115' })).toBe('')
    expect(kundenansichtQuery({ radiusKm: 20 })).toBe('')
    expect(kundenansichtQuery({ zentrumPlz: '10115', radiusKm: 20 }))
      .toBe('?zentrum_land=DE&zentrum_plz=10115&radius_km=20')
    expect(kundenansichtQuery({ land: 'AT', produkt: 'Produkt & Co' }))
      .toBe('?land=AT&produkt=Produkt+%26+Co')
  })
})

describe('kartenPunkte', () => {
  it('fasst je Land und PLZ zusammen und lässt Kunden ohne Koordinate weg', () => {
    const punkte = kartenPunkte([
      kunde('1', { land: 'DE', plz: '10115', karten_plz: '10115', lat: 52.5, lon: 13.4 }),
      kunde('2', { land: 'DE', plz: 'D-10115', karten_plz: '10115', lat: 52.5, lon: 13.4 }),
      kunde('3', { land: 'AT', plz: '1010', karten_plz: '1010', lat: 48.2, lon: 16.4 }),
      kunde('4', { land: 'DE', plz: '99999' }),
    ])
    expect(punkte.map(p => [p.schlüssel, p.anzahl])).toEqual([['AT-1010', 1], ['DE-10115', 2]])
  })
})

describe('Projektion', () => {
  it('bildet die Kartenecken auf den Rand ab', () => {
    const oben = projiziere(55.1, 5.8, 400)
    const unten = projiziere(45.7, 17.3, 400)
    expect(oben.x).toBeCloseTo(0)
    expect(oben.y).toBeCloseTo(0)
    expect(unten.x).toBeCloseTo(400)
    expect(unten.y).toBeCloseTo(oben.hoehe)
    expect(pixelJeKm(400)).toBeGreaterThan(0.4)
  })
})

describe('prüfeUmkreis', () => {
  it('verlangt PLZ im Landesformat und einen Radius', () => {
    expect(prüfeUmkreis('DE', '', '')).toBeNull()
    expect(prüfeUmkreis('DE', '10115', '25')).toBeNull()
    expect(prüfeUmkreis('AT', '1010', '7,5')).toBeNull()
    expect(prüfeUmkreis('DE', '1011', '25')).toMatch(/fünf/)
    expect(prüfeUmkreis('CH', '80331', '25')).toMatch(/vier/)
    expect(prüfeUmkreis('DE', '10115', '')).toMatch(/Radius/)
    expect(prüfeUmkreis('DE', '10115', '5000')).toMatch(/Radius/)
  })
})
