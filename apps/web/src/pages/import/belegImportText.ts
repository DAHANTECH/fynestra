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

export { default as belegMuster } from './muster/ausgabebelege.csv?raw'
