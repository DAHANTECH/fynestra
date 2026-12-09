import { describe, expect, it } from 'vitest'
import { belegErfolgText, belegImportText, belegMuster } from './belegImportText'

describe('Texte für den Ausgabebelegimport', () => {
  it('nennt neue Zeilen, Dubletten und Fehler ohne eine Speicherung zu behaupten', () => {
    expect(belegImportText({ row_count: 4, new_count: 2, duplicate_count: 1, error_count: 1, inserted_count: 0 }))
      .toBe('4 Zeilen gelesen, 2 neu, 1 schon vorhanden, 1 fehlerhaft (werden nicht übernommen).')
    expect(belegImportText({ row_count: 2, new_count: 2, duplicate_count: 0, error_count: 0, inserted_count: 0 }))
      .toBe('2 Zeilen gelesen, 2 neu.')
  })
  it('nennt nur tatsächlich übernommene Belege als Erfolg', () => {
    expect(belegErfolgText({ row_count: 3, new_count: 2, duplicate_count: 1, error_count: 0, inserted_count: 2 }))
      .toBe('2 Belege übernommen, 1 Dubletten übersprungen.')
  })
  it('liefert ein Muster mit Pflichtspalten und echten Umlauten', () => {
    expect(belegMuster.split('\n')[0]).toBe('Datum;Lieferant;Rechnungsnummer;Brutto;USt-Satz;Netto;Beschreibung;Land')
    expect(belegMuster).toContain('Büromaterial')
    expect(belegMuster).not.toContain('\u2014')
  })
})
