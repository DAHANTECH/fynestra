export function formatReceiptPackageError(message: string): string {
  if (message.includes('nicht mehr aktuell')) {
    return 'Die Auswahl ist nicht mehr aktuell. Bitte die Belegliste neu laden oder die Auswahl erneut markieren und dann noch einmal exportieren.'
  }
  if (message.includes('außerhalb des gewählten Jahres') || message.includes('ausserhalb des gewählten Jahres')) {
    return 'Im Export befinden sich Kontobewegungen aus einem anderen Jahr. Bitte das Jahr oder die Filter in der Belegzentrale neu setzen.'
  }
  return message
}

export function selectionScopeHint(selectedCount: number, selectedOnPageCount: number): string | null {
  if (selectedCount === 0) return null
  const offPageCount = selectedCount - selectedOnPageCount
  if (offPageCount <= 0) return null
  return `${selectedCount} Kontobewegungen ausgewählt, davon ${offPageCount} außerhalb der aktuellen Seite. Export und Übergabe verwenden trotzdem die gesamte Auswahl.`
}
