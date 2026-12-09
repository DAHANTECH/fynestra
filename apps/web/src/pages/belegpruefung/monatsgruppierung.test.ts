import { describe, expect, it } from 'vitest'
import type { Fall, JahresZahlen, Monatsbilanz, MonatsZahlen } from '../../lib/api/belegpruefung'
import { fmtEur } from '../../lib/format'
import {
  bisText, jahresZahlen, monatsGruppen, monatsTitel, monatsZahlen, OHNE_DATUM, zahlenFuerGruppe,
  zeitSchlüssel,
} from './monatsgruppierung'

function fall(id: string, monat: string | null, teil: Partial<Fall> = {}): Fall {
  return {
    id, art: 'dublette', beleg_ids: [], beleg_anzeige: [], monat, dateien: [],
    frage: '', optionen: [], periode_von: '2025-08', periode_bis: '2025-08',
    status: 'offen', vollziehbar: true, hinweis: '', von_mensch: false,
    gruppe_vollstaendig: true, konflikt_grund: '', ergebnis: null, antwort_text: '',
    behalten_id: null, entfernen_ids: [], notiz: '', herkunft: null, entschieden_am: null,
    ...teil,
  }
}

function monatszahlen(monat: string, teil: Partial<MonatsZahlen> = {}): MonatsZahlen {
  return {
    monat, ein: 0, aus: 0, saldo: 0, status: 'voll', bis: null, faelle: 0,
    ohne_richtung_anzahl: 0, ohne_richtung_summe: 0,
    ...teil,
  }
}

function jahreszahlen(jahr: string, teil: Partial<JahresZahlen> = {}): JahresZahlen {
  return {
    jahr, ein: 0, aus: 0, saldo: 0, monate_mit_daten: 1, monate_gesamt: 1,
    ohne_richtung_anzahl: 0, ohne_richtung_summe: 0, monate: [],
    ...teil,
  }
}

function bilanz(jahre: JahresZahlen[]): Monatsbilanz {
  return { jahre, ohne_datum: 0 }
}

describe('monatsTitel', () => {
  it('bildet einen zweistelligen Monat auf den deutschen Namen ab', () => {
    expect(monatsTitel('2025-10')).toBe('Oktober 2025')
  })

  it('bildet den Jahreswechsel korrekt ab (Index 1 -> Januar)', () => {
    expect(monatsTitel('2026-01')).toBe('Januar 2026')
  })

  it('lässt ein unbekanntes Format unverändert stehen, statt zu raten', () => {
    expect(monatsTitel('abc')).toBe('abc')
  })
})

describe('bisText', () => {
  it('formt ein ISO-Datum zum angefangenen Buchungsmonat um', () => {
    expect(bisText('2026-08-13')).toBe('bis 13.08.')
  })
})

describe('monatsGruppen', () => {
  it('gruppiert Fälle nach ihrem Monat, ein Eintrag je Monat mit Klartext-Titel', () => {
    const gruppen = monatsGruppen([fall('F1', '2025-08'), fall('F2', '2025-09')], false)
    expect(gruppen.map(g => ({ schlüssel: g.schlüssel, titel: g.titel }))).toEqual([
      { schlüssel: '2025-08', titel: 'August 2025' },
      { schlüssel: '2025-09', titel: 'September 2025' },
    ])
  })

  it('sammelt Fälle ohne Datum in einer eigenen Gruppe am Ende, ohne geratenen Monat', () => {
    const gruppen = monatsGruppen([fall('F1', '2025-08'), fall('F2', null)], false)
    expect(gruppen[gruppen.length - 1]).toMatchObject({ schlüssel: OHNE_DATUM, titel: 'Ohne Datum' })
    expect(gruppen.map(g => g.schlüssel)).toEqual(['2025-08', OHNE_DATUM])
  })

  it('dreht bei neuesteZuerst nur die Monatsfolge um, die Ohne-Datum-Gruppe bleibt zuletzt', () => {
    const gruppen = monatsGruppen(
      [fall('F1', '2025-08'), fall('F2', '2025-09'), fall('F3', null)], true,
    )
    expect(gruppen.map(g => g.schlüssel)).toEqual(['2025-09', '2025-08', OHNE_DATUM])
  })

  it('sortiert Fälle innerhalb eines Monats stabil nach Fall-Kennung', () => {
    const gruppen = monatsGruppen([fall('F9', '2025-08'), fall('F2', '2025-08')], false)
    expect(gruppen[0].faelle.map(f => f.id)).toEqual(['F2', 'F9'])
  })

  it('liefert bei leerer Eingabe ein leeres Ergebnis', () => {
    expect(monatsGruppen([], false)).toEqual([])
  })

  it('gruppiert NICHT nach periode_von, sondern nach fall.monat', () => {
    // periode_von trägt den Zeitraum des Prüflaufs. Zwei Fälle mit gleichem periode_von, aber
    // unterschiedlichem monat müssen trotzdem in zwei Gruppen landen -
    // sonst würde die Seitenspalte eine Feingliederung vortäuschen, die die
    // Daten nicht hergeben.
    const gruppen = monatsGruppen([
      fall('F1', '2025-08', { periode_von: '2025-08' }),
      fall('F2', '2025-09', { periode_von: '2025-08' }),
    ], false)
    expect(gruppen.map(g => g.schlüssel)).toEqual(['2025-08', '2025-09'])
  })

  it('dreht bei neuesteZuerst zusätzlich die Fälle innerhalb einer Monatsgruppe um', () => {
    // Der ↑/↓-Knopf ist modusübergreifend gleich beschriftet und darf im
    // Zeit-Modus nicht weniger tun als erwartet - er muss auch innerhalb
    // einer Gruppe die Reihenfolge umkehren, nicht nur die Gruppenfolge.
    const gruppen = monatsGruppen([fall('a', '2025-08'), fall('b', '2025-08')], true)
    expect(gruppen[0].faelle.map(f => f.id)).toEqual(['b', 'a'])
  })

  it('dreht bei neuesteZuerst auch die Fälle innerhalb der Ohne-Datum-Gruppe um', () => {
    const gruppen = monatsGruppen([fall('a', null), fall('b', null)], true)
    expect(gruppen[0].faelle.map(f => f.id)).toEqual(['b', 'a'])
  })
})

describe('monatsGruppen im Jahr-Raster', () => {
  it('gruppiert Fälle unterschiedlicher Monate desselben Jahres in eine Gruppe mit Jahres-Titel', () => {
    const gruppen = monatsGruppen(
      [fall('F1', '2025-03'), fall('F2', '2025-11')], false, 'jahr',
    )
    expect(gruppen.map(g => ({ schlüssel: g.schlüssel, titel: g.titel }))).toEqual([
      { schlüssel: '2025', titel: '2025' },
    ])
    expect(gruppen[0].faelle.map(f => f.id)).toEqual(['F1', 'F2'])
  })

  it('gruppiert nach dem Jahr aus fall.monat, NICHT aus periode_von - gleiches periode_von, verschiedene Belegdatum-Jahre ergeben zwei Gruppen', () => {
    // Der Gruppenkopf zeigt die Kontobewegungen des Belegdatum-Jahres; er muss
    // dieselbe Fallmenge zählen wie die Zahlen darunter, sonst beschreibt er
    // etwas anderes als das, was er zusammenfasst. Vor dem Fix hätte gleiches
    // periode_von beide Fälle in eine einzige Gruppe geworfen.
    const gruppen = monatsGruppen([
      fall('F1', '2024-11', { periode_von: '2025-08' }),
      fall('F2', '2026-01', { periode_von: '2025-08' }),
    ], false, 'jahr')
    expect(gruppen.map(g => g.schlüssel)).toEqual(['2024', '2026'])
  })

  it('sammelt auch im Jahr-Raster Fälle ohne Datum in der Gruppe OHNE_DATUM am Ende', () => {
    const gruppen = monatsGruppen(
      [fall('F1', '2025-03'), fall('F2', null)], false, 'jahr',
    )
    expect(gruppen.map(g => g.schlüssel)).toEqual(['2025', OHNE_DATUM])
    expect(gruppen[gruppen.length - 1].titel).toBe('Ohne Datum')
  })

  it('verhält sich ohne dritten Parameter wie das Monats-Raster, nicht wie das Jahr-Raster', () => {
    // Fälle desselben Jahres, aber verschiedener Monate müssen ohne
    // explizites raster in getrennten Gruppen landen - sonst hätte der
    // Default heimlich auf Jahr umgeschaltet.
    const gruppen = monatsGruppen([fall('F1', '2025-03'), fall('F2', '2025-11')], false)
    expect(gruppen.map(g => g.schlüssel)).toEqual(['2025-03', '2025-11'])
  })

  it('sortiert innerhalb der Jahresgruppe chronologisch nach Belegmonat, nicht nach Kennung', () => {
    // Eine Jahresgruppe bündelt Fälle aus mehreren Belegmonaten. Die Kennungen
    // sind absichtlich so gewählt, dass eine reine ID-Sortierung eine andere
    // Reihenfolge ergäbe (a < b < c), damit der Test eine Rückkehr zur alten
    // Kennung-Sortierung tatsächlich rot färbt.
    const gruppen = monatsGruppen([
      fall('a', '2025-11'), fall('b', '2025-03'), fall('c', '2025-07'),
    ], false, 'jahr')
    expect(gruppen[0].faelle.map(f => f.id)).toEqual(['b', 'c', 'a'])
  })

  it('dreht bei neuesteZuerst innerhalb der Jahresgruppe die Chronologie um, nicht die Kennungen', () => {
    // Pfeilnavigation und Auto-Advance folgen dieser flachen Reihenfolge; sie
    // muss auf der Zeitachse laufen, sonst spränge sie kreuz und quer durchs Jahr.
    const gruppen = monatsGruppen([
      fall('a', '2025-11'), fall('b', '2025-03'), fall('c', '2025-07'),
    ], true, 'jahr')
    expect(gruppen[0].faelle.map(f => f.id)).toEqual(['a', 'c', 'b'])
  })

  it('entscheidet innerhalb der Jahresgruppe bei gleichem Belegmonat weiterhin die Fall-Kennung', () => {
    // Ohne feinere Datumsangabe je Fall bleibt die Kennung der einzige stabile
    // Tiebreaker, wenn mehrere Fälle desselben Monats im selben Jahr liegen.
    const gruppen = monatsGruppen([
      fall('b', '2025-05'), fall('a', '2025-05'),
    ], false, 'jahr')
    expect(gruppen[0].faelle.map(f => f.id)).toEqual(['a', 'b'])
  })
})

describe('zeitSchlüssel', () => {
  it('liefert im Monat-Raster den vollen Monat', () => {
    expect(zeitSchlüssel(fall('F1', '2025-10'), 'monat')).toBe('2025-10')
  })

  it('liefert im Jahr-Raster nur das Jahr', () => {
    expect(zeitSchlüssel(fall('F1', '2025-10'), 'jahr')).toBe('2025')
  })

  it('liefert OHNE_DATUM für einen Fall ohne monat, in beiden Rastern', () => {
    expect(zeitSchlüssel(fall('F1', null), 'monat')).toBe(OHNE_DATUM)
    expect(zeitSchlüssel(fall('F1', null), 'jahr')).toBe(OHNE_DATUM)
  })
})

describe('monatsZahlen', () => {
  it('erzeugt bei status=keine den Vermerk "ohne Kontodaten" und hatDaten=false', () => {
    const z = monatsZahlen(monatszahlen('2025-08', { status: 'keine' }))
    expect(z.vermerke).toContain('ohne Kontodaten')
    expect(z.hatDaten).toBe(false)
  })

  it('erzeugt bei status=teil mit bis einen "bis TT.MM."-Vermerk', () => {
    const z = monatsZahlen(monatszahlen('2025-08', { status: 'teil', bis: '2025-08-13' }))
    expect(z.vermerke).toContain('bis 13.08.')
  })

  it('erzeugt bei status=voll keinen Datenlücken-Vermerk', () => {
    const z = monatsZahlen(monatszahlen('2025-08', { status: 'voll' }))
    expect(z.vermerke).toEqual([])
  })

  it('ergänzt bei ohne_richtung_anzahl > 0 einen Vermerk mit Anzahl und Betrag', () => {
    const z = monatsZahlen(
      monatszahlen('2025-08', { status: 'voll', ohne_richtung_anzahl: 2, ohne_richtung_summe: 150.5 }),
    )
    expect(z.vermerke).toContain(`2 Bewegungen ohne Richtung (${fmtEur(150.5)})`)
  })

  it('verwendet bei genau einer Bewegung den Singular', () => {
    const z = monatsZahlen(
      monatszahlen('2025-08', { status: 'voll', ohne_richtung_anzahl: 1, ohne_richtung_summe: 10 }),
    )
    expect(z.vermerke).toContain(`1 Bewegung ohne Richtung (${fmtEur(10)})`)
  })
})

describe('jahresZahlen', () => {
  it('erzeugt bei monate_mit_daten < monate_gesamt den "nur N von M"-Vermerk', () => {
    const z = jahresZahlen(jahreszahlen('2025', { monate_mit_daten: 2, monate_gesamt: 5 }))
    expect(z.vermerke).toContain('nur 2 von 5 Monaten mit Kontodaten')
  })

  it('erzeugt keinen Lücken-Vermerk, wenn alle Fall-Monate gedeckt sind', () => {
    const z = jahresZahlen(jahreszahlen('2025', { monate_mit_daten: 5, monate_gesamt: 5 }))
    expect(z.vermerke).toEqual([])
  })

  it('erzeugt bei monate_mit_daten=0 "ohne Kontodaten" und hatDaten=false', () => {
    const z = jahresZahlen(jahreszahlen('2025', { monate_mit_daten: 0, monate_gesamt: 5 }))
    expect(z.vermerke).toContain('ohne Kontodaten')
    expect(z.hatDaten).toBe(false)
  })

  it('erzeugt einen "bis TT.MM."-Vermerk, wenn ein Monat mit Kontodaten trotzdem nur angefangen ist', () => {
    // Alle Fall-Monate haben Kontodaten (monate_mit_daten === monate_gesamt),
    // einer davon aber nur bis zu einem Stichtag - ohne diesen Vermerk sähe die
    // Jahressumme vollständig aus, obwohl sie nur bis dorthin reicht.
    const z = jahresZahlen(jahreszahlen('2025', {
      monate_mit_daten: 2, monate_gesamt: 2,
      monate: [monatszahlen('2025-07'), monatszahlen('2025-08', { status: 'teil', bis: '2026-08-13' })],
    }))
    expect(z.vermerke).toContain('bis 13.08.')
    expect(z.vermerke.some(v => v.startsWith('nur'))).toBe(false)
  })

  it('erzeugt keinen "bis"-Vermerk, wenn alle Monate des Jahres vollständig sind', () => {
    const z = jahresZahlen(jahreszahlen('2025', {
      monate_mit_daten: 2, monate_gesamt: 2,
      monate: [monatszahlen('2025-07'), monatszahlen('2025-08')],
    }))
    expect(z.vermerke).toEqual([])
  })

  it('zeigt bei Jahren mit beiden Lücken zugleich den "nur N von M"- UND den "bis"-Vermerk', () => {
    // Fehlende Monate und ein angefangener Monat sind unabhängige Lücken -
    // die eine darf die andere nicht verdecken.
    const z = jahresZahlen(jahreszahlen('2025', {
      monate_mit_daten: 1, monate_gesamt: 2,
      monate: [monatszahlen('2025-08', { status: 'teil', bis: '2026-08-13' })],
    }))
    expect(z.vermerke).toContain('nur 1 von 2 Monaten mit Kontodaten')
    expect(z.vermerke).toContain('bis 13.08.')
  })
})

describe('zahlenFuerGruppe', () => {
  it('findet einen Monat quer über die Jahre der Bilanz hinweg', () => {
    const b = bilanz([
      jahreszahlen('2025', { monate: [monatszahlen('2025-12')] }),
      jahreszahlen('2026', { monate: [monatszahlen('2026-01', { ein: 42 })] }),
    ])
    expect(zahlenFuerGruppe(b, 'monat', '2026-01')?.ein).toBe(42)
  })

  it('liefert null für den Schlüssel OHNE_DATUM, weil die Bilanz keine Kontobewegung dafür kennt', () => {
    const b = bilanz([jahreszahlen('2025')])
    expect(zahlenFuerGruppe(b, 'monat', OHNE_DATUM)).toBeNull()
  })

  it('liefert null, wenn die Bilanz noch nicht geladen ist (undefined statt hatDaten=false)', () => {
    // null bedeutet "keine Bilanz vorhanden" - etwas anderes als hatDaten=false
    // ("Bilanz da, aber keine Bewegung"). Eine noch ladende Bilanz darf in der
    // Oberfläche nicht wie ein leerer, geprüfter Monat aussehen.
    expect(zahlenFuerGruppe(undefined, 'monat', '2025-08')).toBeNull()
  })

  it('liefert null für einen in der Bilanz unbekannten Schlüssel', () => {
    const b = bilanz([jahreszahlen('2025', { monate: [monatszahlen('2025-08')] })])
    expect(zahlenFuerGruppe(b, 'monat', '2025-09')).toBeNull()
  })
})
