/**
 * Tastaturbelegung des Fokus-Modus, identisch zur Bedienung von 8766
 * (`beleg_pruefung_server.py`), aber als reine Funktion statt als
 * DOM-Eventhandler - damit sie sich gegen eine Belegungstabelle testen lässt
 * (PRD Abschnitt 6), nicht nur per Sichtprüfung.
 *
 * "U" (Zurücknehmen) ist NEU gegenüber 8766 (dort keine Tastenbindung, siehe
 * SESSION_HANDOFF.md); alle übrigen Tasten sind 1:1 aus `beleg_pruefung_server.py`
 * übernommen (Zeilen 850-880 im Original).
 */

export type FokusAktion =
  | { typ: 'option'; index: number }
  | { typ: 'weiter' }
  | { typ: 'zurück' }
  | { typ: 'suche' }
  | { typ: 'escape' }
  | { typ: 'notiz-speichern' }
  | { typ: 'zurücknehmen' }

export interface TastenKontext {
  /** Tastendruck passiert im Notizfeld - dort sind nur Enter (ohne Shift) und
   * Shift+Enter (Zeilenumbruch, keine Aktion) belegt, alles andere bleibt Text. */
  imNotizfeld: boolean
  /** Tastendruck passiert in einem anderen Eingabefeld (z.B. der Suche) -
   * dort bleibt die Tastatur normale Texteingabe, keine Fokus-Aktionen. */
  inAnderemFeld: boolean
  shiftTaste: boolean
}

export function bestimmeAktion(taste: string, kontext: TastenKontext): FokusAktion | null {
  if (taste === 'Escape') return { typ: 'escape' }

  if (kontext.imNotizfeld) {
    if (taste === 'Enter' && !kontext.shiftTaste) return { typ: 'notiz-speichern' }
    return null
  }
  if (kontext.inAnderemFeld) return null

  if (taste === '/') return { typ: 'suche' }
  if (taste === 'ArrowRight') return { typ: 'weiter' }
  if (taste === 'ArrowLeft') return { typ: 'zurück' }
  if (taste === 'u' || taste === 'U') return { typ: 'zurücknehmen' }

  if (/^[1-5]$/.test(taste)) return { typ: 'option', index: Number(taste) - 1 }
  return null
}
