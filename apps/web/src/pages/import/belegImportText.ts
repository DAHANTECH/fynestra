export interface BelegImportSummary {
  row_count: number
  new_count: number
  duplicate_count: number
  error_count: number
  inserted_count: number
}

export function belegImportText(result: BelegImportSummary): string {
  const teile = [`${result.row_count} Zeilen gelesen`, `${result.new_count} neu`]
  if (result.duplicate_count) teile.push(`${result.duplicate_count} schon vorhanden`)
  if (result.error_count) teile.push(`${result.error_count} fehlerhaft (werden nicht übernommen)`)
  return teile.join(', ') + '.'
}

export function belegErfolgText(result: BelegImportSummary): string {
  return `${result.inserted_count} Belege übernommen, ${result.duplicate_count} Dubletten übersprungen.`
}

export const belegMuster = `Datum;Lieferant;Rechnungsnummer;Brutto;USt-Satz;Netto;Beschreibung;Land
02.03.2026;Muster Büro GmbH;M-2026-001;119,00;19;100,00;Büromaterial;DE
03.03.2026;Beispiel Bücher;B-2026-002;107,00;7;100,00;Fachbuch;DE
04.03.2026;Muster Kleinbetrieb;K-2026-003;50,00;0;50,00;Dienstleistung;DE
`
