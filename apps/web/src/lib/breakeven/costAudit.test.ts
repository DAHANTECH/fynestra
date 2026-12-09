import { describe, it, expect } from 'vitest'
import { befundJahr, rhythmusBefunde, summeAbweichung, type AuditItem } from './costAudit'

/** Posten-Attrappe. Die Reihen sind synthetisch - sie bilden die Zahlungsmuster der echten
 *  Fälle nach (Verhältnisse identisch), enthalten aber bewusst keine echten Beträge. */
function posten(over: Partial<AuditItem> & { id: string }): AuditItem {
  return {
    name: over.name ?? over.id,
    active: over.active ?? true,
    m24: over.m24 ?? 0,
    m25: over.m25 ?? 0,
    m26: over.m26 ?? 0,
    month_amounts: over.month_amounts,
    ...over,
  }
}

describe('befundJahr - Rhythmus-Plausibilität', () => {
  it('meldet nichts, wenn der Monatswert dem Schnitt der Reihe entspricht (stark schwankend)', () => {
    // 6000 / 6 = 1000 - genau der gespeicherte Wert, trotz grosser Streuung je Monat.
    const it = posten({
      id: 'schwankend', name: 'Schwankender Posten', m26: 1000,
      month_amounts: { '26': [100, 1900, 500, 0, 300, 3200] },
    })
    expect(befundJahr(it, '26')).toBeNull()
  })

  it('meldet die Jahreslizenz, die als Monatswert gespeichert ist', () => {
    // Eine einzige Zahlung von 180 steht unverändert als Monatswert -> mal 12 in der Engine.
    const it = posten({
      id: 'jahreslizenz', name: 'Jahreslizenz', m26: 180,
      month_amounts: { '26': [0, 0, 0, 0, 0, 180] },
    })
    const b = befundJahr(it, '26')
    expect(b).not.toBeNull()
    expect(b!.monateMitZahlung).toBe(1)
    expect(b!.ausReihe).toBeCloseTo(30, 2)
    expect(b!.faktor).toBeCloseTo(6, 1)
    // Jahreswirkung: (180 - 30) * 12
    expect(b!.abweichungJahr).toBeCloseTo(1800, 1)
  })

  it('meldet auch den unterjährig gestarteten Posten - Bewertung bleibt dem Menschen', () => {
    // Miete ab Mai: 1500 ist der laufende Monatswert und sachlich richtig, weicht aber vom
    // Sechsmonatsschnitt ab. Die Prüfung meldet den Widerspruch, ohne ihn zu bewerten.
    const it = posten({
      id: 'miete', name: 'Miete ab Mai', m26: 1500,
      month_amounts: { '26': [0, 0, 0, 0, 1500, 1500] },
    })
    const b = befundJahr(it, '26')
    expect(b).not.toBeNull()
    expect(b!.ausReihe).toBeCloseTo(500, 2)
    expect(b!.monateMitZahlung).toBe(2)
  })

  it('meldet nichts ohne Monatsreihe (reiner Handeintrag)', () => {
    expect(befundJahr(posten({ id: 'handeintrag', m26: 25 }), '26')).toBeNull()
  })

  it('meldet nichts bei fehlender Datenbasis (leere Reihe)', () => {
    expect(befundJahr(posten({ id: 'a', m26: 50, month_amounts: { '26': [] } }), '26')).toBeNull()
  })

  it('meldet die Nullreihe gegen einen gespeicherten Betrag', () => {
    // Keine Zahlung, aber ein Monatswert steht in der Spalte -> Engine rechnet 600 EUR/Jahr.
    const b = befundJahr(posten({ id: 'b', m26: 50, month_amounts: { '26': [0, 0] } }), '26')
    expect(b).not.toBeNull()
    expect(b!.abweichungJahr).toBe(600)
  })

  it('meldet den mit 0 gespeicherten Posten, der echte Zahlungen hat (Unterzeichnung)', () => {
    // Gegenrichtung derselben Fehlerklasse: die Engine setzt 0 EUR an, obwohl Geld fliesst.
    const b = befundJahr(posten({ id: 'c', m26: 0, month_amounts: { '26': [0, 100] } }), '26')
    expect(b).not.toBeNull()
    expect(b!.gespeichert).toBe(0)
    expect(b!.ausReihe).toBe(50)
    expect(b!.abweichungJahr).toBe(-600)
  })

  it('meldet nichts, wenn beide Seiten ohne Betrag sind', () => {
    expect(befundJahr(posten({ id: 'leer', m26: 0, month_amounts: { '26': [0, 0] } }), '26')).toBeNull()
  })

  it('liefert faktor null statt Infinity, wenn die Reihe nur Nullen enthält', () => {
    // Der einzige Weg zu ausReihe === 0: eine Reihe aus lauter Nullen. Negative Monatswerte
    // kann es nicht geben - die API weist sie ab (routes/breakeven.py, _amounts_finite_nonneg).
    const b = befundJahr(posten({ id: 'nullreihe', m26: 50, month_amounts: { '26': [0, 0, 0] } }), '26')
    expect(b).not.toBeNull()
    expect(b!.faktor).toBeNull()
    expect(b!.ausReihe).toBe(0)
    expect(Number.isFinite(b!.abweichungJahr)).toBe(true)
  })

  it('toleriert Rundungsdifferenzen bis 1 Euro', () => {
    // Schnitt = 100, gespeichert 100,50 -> innerhalb der absoluten Toleranz.
    const it = posten({ id: 'd', m26: 100.5, month_amounts: { '26': [100, 100, 100, 100, 100, 100] } })
    expect(befundJahr(it, '26')).toBeNull()
  })

  it('toleriert relative Abweichung bis 5 Prozent', () => {
    // Schnitt = 1000, gespeichert 1040 -> 4 Prozent, kein Befund.
    const it = posten({ id: 'e', m26: 1040, month_amounts: { '26': Array(6).fill(1000) } })
    expect(befundJahr(it, '26')).toBeNull()
  })

  it('rechnet je Jahrgang gegen die passende Spalte', () => {
    const it = posten({
      id: 'f', m25: 500, m26: 100,
      month_amounts: { '25': Array(12).fill(100), '26': Array(6).fill(100) },
    })
    expect(befundJahr(it, '26')).toBeNull()      // 100 == Schnitt 100
    expect(befundJahr(it, '25')).not.toBeNull()  // 500 gegen Schnitt 100
  })
})

describe('befundJahr - Rhythmus-Override', () => {
  it('meldet die korrekt eingetragene Jahreslizenz NICHT mehr', () => {
    // Eine Jahreszahlung von 180, korrekt als Zwölftel (15) eingetragen. Ohne Override-Beachtung
    // würde gegen den Sechsmonatsschnitt (30) geprüft und der richtige Wert als Fehler gemeldet.
    const it_ = posten({
      id: 'jahr-ok', m26: 15, freq_override: 'jahr',
      month_amounts: { '26': [0, 0, 0, 0, 0, 180] },
    })
    expect(befundJahr(it_, '26')).toBeNull()
  })

  it('meldet die Jahreslizenz weiterhin, wenn der Betrag falsch ist', () => {
    // Gleiche Reihe, aber der volle Jahresbetrag steht als Monatswert.
    const b = befundJahr(posten({
      id: 'jahr-falsch', m26: 180, freq_override: 'jahr',
      month_amounts: { '26': [0, 0, 0, 0, 0, 180] },
    }), '26')
    expect(b).not.toBeNull()
    expect(b!.ausReihe).toBe(15)
    expect(b!.faktor).toBeCloseTo(12, 1)
  })

  it('prüft ohne Override weiter gegen die Zahl der erfassten Monate', () => {
    const b = befundJahr(posten({
      id: 'auto', m26: 180, month_amounts: { '26': [0, 0, 0, 0, 0, 180] },
    }), '26')
    expect(b!.ausReihe).toBe(30)
  })

  it('meldet einen einmaligen Posten weiterhin - die Engine rechnet ihn mal zwölf', () => {
    // Kein Freibrief für 'once': firmYearSum summiert jeden aktiven Posten ohne Rhythmus-Blick.
    // Ein Einmalbetrag als Monatswert ist deshalb die stärkste Überzeichnung, nicht die harmloseste.
    const b = befundJahr(posten({
      id: 'einmalig', m26: 999, freq_override: 'once',
      month_amounts: { '26': [0, 0, 0, 0, 0, 180] },
    }), '26')
    expect(b).not.toBeNull()
    expect(b!.ausReihe).toBe(30)
    expect(b!.abweichungJahr).toBeCloseTo((999 - 30) * 12, 0)
  })

  it('behandelt freq_override "mon" wie den Normalfall', () => {
    const b = befundJahr(posten({
      id: 'mon', m26: 180, freq_override: 'mon', month_amounts: { '26': [0, 0, 0, 0, 0, 180] },
    }), '26')
    expect(b!.ausReihe).toBe(30)
  })
})

describe('rhythmusBefunde - Sammlung', () => {
  const items: AuditItem[] = [
    posten({ id: 'jahreslizenz', name: 'Jahreslizenz', m26: 180, month_amounts: { '26': [0, 0, 0, 0, 0, 180] } }),
    posten({ id: 'schwankend', name: 'Schwankend', m26: 1000, month_amounts: { '26': [100, 1900, 500, 0, 300, 3200] } }),
    posten({ id: 'miete', name: 'Miete ab Mai', m26: 1500, month_amounts: { '26': [0, 0, 0, 0, 1500, 1500] } }),
  ]

  it('sammelt nur die auffälligen Posten', () => {
    const b = rhythmusBefunde(items, '26')
    expect(b.map((x) => x.id)).toEqual(['miete', 'jahreslizenz'])
  })

  it('sortiert nach Jahreswirkung, grösste zuerst', () => {
    const b = rhythmusBefunde(items, '26')
    expect(b[0].id).toBe('miete')  // (1500-500)*12 = 12000
    expect(Math.abs(b[0].abweichungJahr)).toBeGreaterThan(Math.abs(b[1].abweichungJahr))
  })

  it('überspringt inaktive Posten', () => {
    const aus = items.map((i) => ({ ...i, active: false }))
    expect(rhythmusBefunde(aus, '26')).toHaveLength(0)
  })

  it('prüft ohne Jahresangabe alle drei Jahrgänge', () => {
    const it = posten({
      id: 'g', m25: 500, m26: 400,
      month_amounts: { '25': Array(12).fill(100), '26': Array(6).fill(100) },
    })
    expect(rhythmusBefunde([it]).map((b) => b.jahr).sort()).toEqual(['25', '26'])
  })

  it('summiert die Jahreswirkung über alle Befunde', () => {
    const b = rhythmusBefunde(items, '26')
    expect(summeAbweichung(b)).toBeCloseTo(12000 + 1800, 0)
  })

  it('liefert 0 als Summe, wenn nichts auffällt', () => {
    expect(summeAbweichung([])).toBe(0)
  })
})
