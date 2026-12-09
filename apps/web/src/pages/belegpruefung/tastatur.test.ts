import { describe, expect, it } from 'vitest'
import { bestimmeAktion, type FokusAktion, type TastenKontext } from './tastatur'

const FELD_NORMAL: TastenKontext = { imNotizfeld: false, inAnderemFeld: false, shiftTaste: false }
const FELD_NOTIZ: TastenKontext = { imNotizfeld: true, inAnderemFeld: false, shiftTaste: false }
const FELD_ANDERES: TastenKontext = { imNotizfeld: false, inAnderemFeld: true, shiftTaste: false }

/**
 * Die Belegungstabelle aus PRD Abschnitt 6 ("identisch zu 8766"), als Daten -
 * nicht als Sichtprüfung. Jede Zeile ist eine geforderte Taste-Wirkung-Paarung.
 */
const BELEGUNGSTABELLE: Array<{
  taste: string
  kontext: TastenKontext
  erwartet: FokusAktion | null
  bezeichnung: string
}> = [
  { taste: '1', kontext: FELD_NORMAL, erwartet: { typ: 'option', index: 0 }, bezeichnung: '1 wählt Option 1' },
  { taste: '2', kontext: FELD_NORMAL, erwartet: { typ: 'option', index: 1 }, bezeichnung: '2 wählt Option 2' },
  { taste: '3', kontext: FELD_NORMAL, erwartet: { typ: 'option', index: 2 }, bezeichnung: '3 wählt Option 3' },
  { taste: '4', kontext: FELD_NORMAL, erwartet: { typ: 'option', index: 3 }, bezeichnung: '4 wählt Option 4' },
  { taste: '5', kontext: FELD_NORMAL, erwartet: { typ: 'option', index: 4 }, bezeichnung: '5 wählt Option 5' },
  { taste: 'ArrowRight', kontext: FELD_NORMAL, erwartet: { typ: 'weiter' }, bezeichnung: '→ nächster Fall' },
  { taste: 'ArrowLeft', kontext: FELD_NORMAL, erwartet: { typ: 'zurück' }, bezeichnung: '← voriger Fall' },
  { taste: '/', kontext: FELD_NORMAL, erwartet: { typ: 'suche' }, bezeichnung: '/ springt in die Suche' },
  { taste: 'Escape', kontext: FELD_NORMAL, erwartet: { typ: 'escape' }, bezeichnung: 'Escape zurück' },
  { taste: 'Escape', kontext: FELD_ANDERES, erwartet: { typ: 'escape' }, bezeichnung: 'Escape auch aus der Suche' },
  { taste: 'u', kontext: FELD_NORMAL, erwartet: { typ: 'zurücknehmen' }, bezeichnung: 'u nimmt zurück' },
  { taste: 'U', kontext: FELD_NORMAL, erwartet: { typ: 'zurücknehmen' }, bezeichnung: 'U nimmt zurück' },
  {
    taste: 'Enter', kontext: FELD_NOTIZ, erwartet: { typ: 'notiz-speichern' },
    bezeichnung: 'Enter im Notizfeld speichert und springt',
  },
  {
    taste: 'Enter', kontext: { ...FELD_NOTIZ, shiftTaste: true }, erwartet: null,
    bezeichnung: 'Shift+Enter im Notizfeld bleibt Zeilenumbruch (keine Aktion)',
  },
  { taste: '3', kontext: FELD_NOTIZ, erwartet: null, bezeichnung: 'Ziffern im Notizfeld bleiben Text (Lehre 1)' },
  { taste: '1', kontext: FELD_ANDERES, erwartet: null, bezeichnung: 'Ziffern in anderen Feldern (z.B. Suche) bleiben Text' },
  { taste: 'ArrowRight', kontext: FELD_NOTIZ, erwartet: null, bezeichnung: 'Pfeiltasten im Notizfeld bleiben Text' },
  { taste: 'x', kontext: FELD_NORMAL, erwartet: null, bezeichnung: 'unbelegte Taste tut nichts' },
  { taste: '0', kontext: FELD_NORMAL, erwartet: null, bezeichnung: '0 ist keine Option (nur 1-5)' },
  { taste: '6', kontext: FELD_NORMAL, erwartet: null, bezeichnung: '6 ist keine Option (nur 1-5)' },
]

describe('Tastaturbelegung Fokus-Modus (Belegungstabelle, nicht Sichtprüfung)', () => {
  it.each(BELEGUNGSTABELLE)('$bezeichnung', ({ taste, kontext, erwartet }) => {
    expect(bestimmeAktion(taste, kontext)).toEqual(erwartet)
  })

  it('deckt jede Zeile der PRD-Tabelle mindestens einmal ab', () => {
    const abgedeckt = new Set(BELEGUNGSTABELLE.map(z => z.erwartet?.typ).filter(Boolean))
    const geforderteAktionen: FokusAktion['typ'][] = [
      'option', 'weiter', 'zurück', 'suche', 'escape', 'notiz-speichern', 'zurücknehmen',
    ]
    geforderteAktionen.forEach(typ => expect(abgedeckt.has(typ)).toBe(true))
  })
})
