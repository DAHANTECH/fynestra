import { describe, expect, it } from 'vitest'
import { formatReceiptPackageError, selectionScopeHint } from './exportUx'

describe('exportUx', () => {
  it('übersetzt stale-selection Fehler in einen klaren UI-Hinweis', () => {
    expect(formatReceiptPackageError('Der Exportumfang ist nicht mehr aktuell. Bitte Auswahl oder Filter in der Belegzentrale neu laden.'))
      .toContain('Auswahl ist nicht mehr aktuell')
  })

  it('übersetzt year-mismatch Fehler in einen klaren UI-Hinweis', () => {
    expect(formatReceiptPackageError('Der Export enthält Kontobewegungen außerhalb des gewählten Jahres. Bitte die Belegliste neu filtern.'))
      .toContain('anderen Jahr')
  })

  it('zeigt einen Seitenhinweis nur bei Auswahl außerhalb der aktuellen Seite', () => {
    expect(selectionScopeHint(5, 2)).toContain('außerhalb der aktuellen Seite')
    expect(selectionScopeHint(2, 2)).toBeNull()
    expect(selectionScopeHint(0, 0)).toBeNull()
  })
})
