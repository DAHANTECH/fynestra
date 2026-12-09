/**
 * Schreib-Serialisierung je Fall.
 *
 * Der Endpunkt `PUT /belegpruefung/faelle/{fall_id}/entscheidung` überschreibt die
 * geltende Entscheidung bedingungslos (ON CONFLICT DO UPDATE, kein Revisions-Token).
 * Sind zwei Schreibzugriffe für denselben Fall gleichzeitig unterwegs und kommen die
 * Antworten wegen Netzwerk-Jitter in umgekehrter Reihenfolge zurück, überschreibt die
 * ältere Entscheidung die neuere (Lost Update). Im Fokus-Modus mit Auto-Advance nach
 * 250 ms ist das ein realistischer Fall.
 *
 * Lösung ohne Backend-Änderung: Aufträge für denselben `fallId` laufen strikt
 * nacheinander - der nächste startet erst, wenn der vorige abgeschlossen ist (Erfolg
 * ODER Fehler). Damit ist nie mehr als ein Request pro Fall in Flug. Verschiedene
 * `fallId` bleiben voneinander unabhängig.
 *
 * Grenze (bewusst): schützt nur innerhalb dieses Browser-Kontexts. Zwei gleichzeitig
 * geöffnete Tabs auf demselben Fall deckt das nicht ab.
 */
export function erstelleFallWarteschlange() {
  // Je Fall die zuletzt eingereihte Kette. Sie lehnt nie ab, damit ein Fehler die
  // Warteschlange nicht dauerhaft blockiert.
  const ketten = new Map<string, Promise<void>>()

  return function reihe<T>(fallId: string, auftrag: () => Promise<T>): Promise<T> {
    const vorherige = ketten.get(fallId) ?? Promise.resolve()

    // Beide Zweige starten den Auftrag: die Kette läuft weiter, egal wie der Vorgänger
    // ausging. `eigene` behält den echten Fehler und geht so an den Aufrufer zurück.
    const eigene = vorherige.then(auftrag, auftrag)

    // Der Map-Eintrag wird synchron in genau diesem Tick gesetzt, deshalb sieht ein
    // unmittelbar folgender Aufruf im selben Tick bereits diese Kette.
    const abgeschlossen: Promise<void> = eigene.then(
      () => undefined,
      () => undefined,
    ).then(() => {
      // Aufräumen nur, wenn seither nichts Neues eingereiht wurde - sonst hätte ein
      // späterer Auftrag seinen Vorgänger verloren.
      if (ketten.get(fallId) === abgeschlossen) ketten.delete(fallId)
    })

    ketten.set(fallId, abgeschlossen)
    return eigene
  }
}

export type FallWarteschlange = ReturnType<typeof erstelleFallWarteschlange>
