import { describe, expect, it } from 'vitest'
import type { FallMitQuellen, QuellStand } from '@/lib/api/belegpruefung'
import { ermittleVorbelegung, istBestaetigungDerVorbelegung, optionenZustand } from './vorbelegung'

function stand(teil: Partial<QuellStand> = {}): QuellStand {
  return {
    quelldatei: 'lauf-a.json', quell_gruppen_id: 'D01', quell_antwort: 'Dublette(n) löschen (Empfehlung)',
    ergebnis: 'entfernen', behalten_id: 'GUID-1', entfernen_ids: ['GUID-2'], erfasst_am: '2026-08-01',
    ...teil,
  }
}

function fall(teil: Partial<FallMitQuellen> = {}): FallMitQuellen {
  return {
    id: 'F1', art: 'dublette', beleg_ids: ['GUID-1', 'GUID-2'], beleg_anzeige: [], monat: null, dateien: [],
    frage: 'Sind das Dubletten, und welcher Beleg bleibt?',
    optionen: [
      'Dublette(n) löschen (Empfehlung)', 'Alle behalten (keine Dublette)',
      'Komplett entfernen (gehört nicht in DATEV)', 'Unsicher - später klären',
    ],
    periode_von: '2026-06', periode_bis: '2026-06', status: 'offen', vollziehbar: true,
    hinweis: '', von_mensch: false, gruppe_vollstaendig: true, konflikt_grund: '',
    ergebnis: null, antwort_text: '', behalten_id: null, entfernen_ids: [], notiz: '',
    herkunft: null, entschieden_am: null, quellstaende: [stand()],
    ...teil,
  }
}

describe('Vorbelegung aus dem Quellstand', () => {
  it('übernimmt den einzigen, eindeutigen Quellstand', () => {
    const v = ermittleVorbelegung(fall())
    expect(v).toEqual({ ergebnis: 'entfernen', antwort_text: '', behalten_id: 'GUID-1', entfernen_ids: ['GUID-2'] })
  })

  it('trägt KEINE Vorbelegung bei status=konflikt, selbst wenn ein Quellstand vorliegt', () => {
    expect(ermittleVorbelegung(fall({ status: 'konflikt', quellstaende: [stand()] }))).toBeNull()
  })

  it('trägt KEINE Vorbelegung bei offen + unvollständiger Gruppe', () => {
    expect(ermittleVorbelegung(fall({ status: 'offen', gruppe_vollstaendig: false, quellstaende: [stand()] }))).toBeNull()
  })

  it('trägt KEINE Vorbelegung ohne jeden Quellstand', () => {
    expect(ermittleVorbelegung(fall({ quellstaende: [] }))).toBeNull()
  })

  it('trägt KEINE Vorbelegung bei widersprüchlichen Quellständen (defensiv, auch wenn status nicht konflikt wäre)', () => {
    const widerspruch = [
      stand({ quelldatei: 'a.json', ergebnis: 'entfernen', behalten_id: 'GUID-1', entfernen_ids: ['GUID-2'] }),
      stand({ quelldatei: 'b.json', ergebnis: 'alle_behalten', behalten_id: null, entfernen_ids: [] }),
    ]
    expect(ermittleVorbelegung(fall({ quellstaende: widerspruch }))).toBeNull()
  })

  it('unterscheidet sonstiges-Quellstände über den Wortlaut', () => {
    const einig = [
      stand({ quelldatei: 'a.json', ergebnis: 'sonstiges', behalten_id: null, entfernen_ids: [], quell_antwort: 'Privat' }),
      stand({ quelldatei: 'b.json', ergebnis: 'sonstiges', behalten_id: null, entfernen_ids: [], quell_antwort: 'Privat' }),
    ]
    expect(ermittleVorbelegung(fall({ quellstaende: einig }))?.antwort_text).toBe('Privat')

    const uneinig = [
      stand({ quelldatei: 'a.json', ergebnis: 'sonstiges', behalten_id: null, entfernen_ids: [], quell_antwort: 'Privat' }),
      stand({ quelldatei: 'b.json', ergebnis: 'sonstiges', behalten_id: null, entfernen_ids: [], quell_antwort: 'Anderer Fall' }),
    ]
    expect(ermittleVorbelegung(fall({ quellstaende: uneinig }))).toBeNull()
  })

  it('trägt KEINE zerstörende Vorbelegung, wenn der Hinweis den Beleg als nicht löschbar meldet', () => {
    // Der Importer stellt gesperrte Fälle als 'offen' ohne Entscheidung ein, der
    // Quellstand sagt aber weiter "entfernen": ohne diese Regel stünden die
    // Belegköpfe auf BEHALTEN/LÖSCHKANDIDAT, obwohl Löschen gesperrt ist.
    const gesperrt = fall({ status: 'offen', hinweis: 'gebucht - nicht löschbar, Partner prüfen' })
    expect(ermittleVorbelegung(gesperrt)).toBeNull()
    const komplett = fall({
      status: 'offen', hinweis: 'gebucht - nicht löschbar, Partner prüfen',
      quellstaende: [stand({ ergebnis: 'komplett_entfernen', behalten_id: null, entfernen_ids: ['GUID-1', 'GUID-2'] })],
    })
    expect(ermittleVorbelegung(komplett)).toBeNull()
  })

  it('lässt bei nicht löschbaren Belegen eine nicht-zerstörende Vorbelegung zu', () => {
    const behalten = fall({
      status: 'offen', hinweis: 'gebucht - nicht löschbar, Partner prüfen',
      quellstaende: [stand({ ergebnis: 'alle_behalten', behalten_id: null, entfernen_ids: [] })],
    })
    expect(ermittleVorbelegung(behalten)?.ergebnis).toBe('alle_behalten')
  })
})

describe('Optionszustand (wählbar / gesperrt)', () => {
  it('macht "entfernen" wählbar, wenn die Vorbelegung genau diesen Ausgang trägt', () => {
    const f = fall()
    const zustand = optionenZustand(f, ermittleVorbelegung(f))
    expect(zustand[0].eingabe).toEqual({
      ergebnis: 'entfernen', antwort_text: '', behalten_id: 'GUID-1', entfernen_ids: ['GUID-2'],
    })
  })

  it('sperrt "entfernen" ohne bekannten Kandidaten (Konfliktfall) und verweist auf den Rollentausch', () => {
    const f = fall({ status: 'konflikt' })
    const zustand = optionenZustand(f, ermittleVorbelegung(f))
    expect(zustand[0].eingabe).toBeNull()
    expect(zustand[0].grund).toMatch(/Rollen tauschen/)
  })

  it('schaltet "entfernen" frei, sobald der Mensch den bleibenden Beleg wählt', () => {
    const f = fall({ status: 'konflikt' })
    const zustand = optionenZustand(f, ermittleVorbelegung(f), 'GUID-2')
    expect(zustand[0].eingabe).toEqual({
      ergebnis: 'entfernen', antwort_text: '', behalten_id: 'GUID-2', entfernen_ids: ['GUID-1'],
    })
  })

  it('lässt die manuelle Wahl die Vorbelegung überstimmen', () => {
    const f = fall() // Vorbelegung behält GUID-1
    const zustand = optionenZustand(f, ermittleVorbelegung(f), 'GUID-2')
    expect(zustand[0].eingabe?.behalten_id).toBe('GUID-2')
    expect(zustand[0].eingabe?.entfernen_ids).toEqual(['GUID-1'])
  })

  it('ignoriert eine manuelle Wahl, die nicht zur Gruppe gehört', () => {
    const f = fall({ status: 'konflikt' })
    const zustand = optionenZustand(f, ermittleVorbelegung(f), 'GUID-FREMD')
    expect(zustand[0].eingabe).toBeNull()
  })

  it('sperrt zerstörende Ausgänge, wenn der Hinweis den Beleg als nicht löschbar meldet', () => {
    // Ein Rollentausch darf den Hinweis „nicht löschbar“ nicht aushebeln.
    const f = fall({ status: 'konflikt', hinweis: 'gebucht - nicht löschbar, Partner prüfen' })
    const zustand = optionenZustand(f, ermittleVorbelegung(f), 'GUID-2')
    expect(zustand[0].eingabe).toBeNull()             // 1. Dublette(n) löschen
    expect(zustand[0].grund).toMatch(/nicht löschbar/)
    expect(zustand[3].eingabe).toBeNull()             // 5. Komplett entfernen
  })

  it('lässt bei nicht löschbaren Belegen die nicht-zerstörenden Ausgänge offen', () => {
    const f = fall({ status: 'konflikt', hinweis: 'gebucht - nicht löschbar, Partner prüfen' })
    const zustand = optionenZustand(f, ermittleVorbelegung(f))
    expect(zustand[1].eingabe).not.toBeNull()  // 2. Alle behalten
    expect(zustand[2].eingabe).not.toBeNull()  // 3. Unsicher - später klären
  })

  it('sperrt "entfernen" trotz manueller Wahl, wenn die Gruppe unvollständig bekannt ist', () => {
    // Die Zielmenge wäre "alle ausser dem Keeper" - bei unvollständiger Gruppe
    // ein Löschauftrag gegen eine Teilmenge, deren Rest niemand geprüft hat.
    const f = fall({ status: 'konflikt', gruppe_vollstaendig: false })
    const zustand = optionenZustand(f, ermittleVorbelegung(f), 'GUID-2')
    expect(zustand[0].eingabe).toBeNull()
  })

  it('"alle_behalten" und "vertagt" sind immer wählbar, auch ohne Vorbelegung', () => {
    // Nach der 8766-Reihenfolge (siehe Test unten): 2=Behalten, 3=Unsicher/vertagt.
    const f = fall({ status: 'konflikt' })
    const zustand = optionenZustand(f, null)
    expect(zustand[1].eingabe).toEqual({ ergebnis: 'alle_behalten', antwort_text: '', behalten_id: null, entfernen_ids: [] })
    expect(zustand[2].eingabe).toEqual({ ergebnis: 'vertagt', antwort_text: '', behalten_id: null, entfernen_ids: [] })
  })

  it('sperrt "komplett_entfernen" bei unvollständiger Gruppe', () => {
    // Nach der 8766-Reihenfolge steht 'Komplett entfernen' an Position 4 (Index 3).
    const f = fall({ status: 'offen', gruppe_vollstaendig: false, quellstaende: [] })
    const zustand = optionenZustand(f, null)
    expect(zustand[3].label).toBe('Komplett entfernen (gehört nicht in DATEV)')
    expect(zustand[3].eingabe).toBeNull()
  })

  it('stellt für Dublettenfälle die echte 8766-Tastenreihenfolge her (1 Löschen, 2 Behalten, 3 Unsicher, 4 Komplett entfernen)', () => {
    // fall.optionen liegt so vor, wie der S4-Datenbestand sie tatsächlich liefert
    // (ANTWORT_ZU_ERGEBNIS-Dict-Reihenfolge in beleg_pruefung.py) - NICHT in der
    // Reihenfolge von 8766s echter Oberfläche (beleg_pruefung_server.py:915-919).
    const f = fall({
      optionen: [
        'Dublette(n) löschen (Empfehlung)', 'Alle behalten (keine Dublette)',
        'Komplett entfernen (gehört nicht in DATEV)', 'Unsicher - später klären',
      ],
    })
    const zustand = optionenZustand(f, null)
    expect(zustand.map(z => z.label)).toEqual([
      'Dublette(n) löschen (Empfehlung)', 'Alle behalten (keine Dublette)',
      'Unsicher - später klären', 'Komplett entfernen (gehört nicht in DATEV)',
    ])
  })

  it('fachliche Optionen ohne Standard-Label werden zu sonstiges mit erhaltenem Wortlaut', () => {
    const f = fall({ art: 'fachlich', optionen: ['Bahnticket - 7%', 'Privat - raus aus der Buchhaltung'] })
    const zustand = optionenZustand(f, null)
    expect(zustand[0].eingabe).toEqual({
      ergebnis: 'sonstiges', antwort_text: 'Bahnticket - 7%', behalten_id: null, entfernen_ids: [],
    })
  })
})

describe('istBestaetigungDerVorbelegung', () => {
  it('erkennt eine exakte Bestätigung', () => {
    const v = { ergebnis: 'entfernen' as const, antwort_text: '', behalten_id: 'GUID-1', entfernen_ids: ['GUID-2'] }
    expect(istBestaetigungDerVorbelegung(
      { ergebnis: 'entfernen', behalten_id: 'GUID-1', entfernen_ids: ['GUID-2'] }, v,
    )).toBe(true)
  })

  it('lehnt eine abweichende Entscheidung ab', () => {
    const v = { ergebnis: 'entfernen' as const, antwort_text: '', behalten_id: 'GUID-1', entfernen_ids: ['GUID-2'] }
    expect(istBestaetigungDerVorbelegung({ ergebnis: 'alle_behalten' }, v)).toBe(false)
  })

  it('ist ohne Vorbelegung nie eine Bestätigung', () => {
    expect(istBestaetigungDerVorbelegung({ ergebnis: 'entfernen', behalten_id: 'GUID-1' }, null)).toBe(false)
  })
})
