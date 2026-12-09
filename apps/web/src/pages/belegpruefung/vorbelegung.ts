import type { EntscheidungEingabe, Ergebnis, FallMitQuellen, QuellStand } from '@/lib/api/belegpruefung'

/**
 * Vorbelegung des Fokus-Modus.
 *
 * ⛔ Muss aus dem QUELLSTAND kommen, nicht aus der geltenden Entscheidung
 * (`fall.ergebnis`). Sonst bestätigt ein Mensch bei einem Konfliktfall mit
 * einem Tastendruck genau die Maschinenempfehlung, die S4 als nicht-menschlich
 * entlarvt hat - und Auto-Advance macht das unsichtbar. Konfliktfälle und
 * offene Fälle mit unvollständiger Gruppe tragen deshalb KEINE Vorbelegung
 * (SESSION_HANDOFF.md, S5-Übergabe).
 */
export interface Vorbelegung {
  ergebnis: Ergebnis
  antwort_text: string
  behalten_id: string | null
  entfernen_ids: string[]
}

/** Wie beleg_pruefung_repo.entferne_entscheidung: bei 'sonstiges' trägt nur der
 * Wortlaut die Bedeutung, sonst gälten zwei verschiedene Freitextantworten als einig. */
function kernVonStand(s: QuellStand): string {
  const text = s.ergebnis === 'sonstiges' ? s.quell_antwort.trim() : ''
  return JSON.stringify([s.ergebnis, s.behalten_id, [...s.entfernen_ids].sort(), text])
}

export function ermittleVorbelegung(fall: FallMitQuellen): Vorbelegung | null {
  if (fall.status === 'konflikt') return null
  if (fall.status === 'offen' && !fall.gruppe_vollstaendig) return null
  if (fall.quellstaende.length === 0) return null

  const kerne = new Set(fall.quellstaende.map(kernVonStand))
  if (kerne.size !== 1) return null // uneinige Quellstände: vorsichtshalber keine Vorbelegung

  const stand = fall.quellstaende[0]
  // Gesperrter Fall (Quelle meldet "gebucht - nicht löschbar"): eine zerstörende
  // Quellvorgabe darf nicht vorbelegt werden - die Option ist gesperrt, und die
  // Belegköpfe zeigten sonst BEHALTEN/LÖSCHKANDIDAT für etwas, das nicht
  // gelöscht werden darf (Codex-Fund P2, Bedienleisten-Review Runde 4). Der
  // Importer stellt solche Fälle seit Runde 4 als 'offen' ohne Entscheidung
  // ein; der Mensch wählt Behalten/Unsicher/Anderer Fall selbst.
  if ((stand.ergebnis === 'entfernen' || stand.ergebnis === 'komplett_entfernen') && istNichtLoeschbar(fall)) {
    return null
  }
  return {
    ergebnis: stand.ergebnis,
    antwort_text: stand.ergebnis === 'sonstiges' ? stand.quell_antwort.trim() : '',
    behalten_id: stand.behalten_id,
    entfernen_ids: [...stand.entfernen_ids].sort(),
  }
}

/** Vier Standardausgänge von 8766, siehe beleg_pruefung.py:ANTWORT_ZU_ERGEBNIS
 * (Backend-Übersetzung). Muss mit dieser Tabelle übereinstimmen - beide sind
 * die einzige Übersetzung der Optionslabel in ein Ergebnis. */
const DUBLETTEN_LABEL_ERGEBNIS: Record<string, Ergebnis> = {
  'Dublette(n) löschen (Empfehlung)': 'entfernen',
  'Alle behalten (keine Dublette)': 'alle_behalten',
  'Komplett entfernen (gehört nicht in DATEV)': 'komplett_entfernen',
  'Unsicher - später klären': 'vertagt',
}

/**
 * ⛔ Echte Tastenreihenfolge aus 8766 (beleg_pruefung_server.py, Zeile 915-919):
 * 1 Löschen, 2 Behalten, 3 Unsicher, 4 Anderer Fall, 5 Komplett entfernen. Seit
 * Fachregel liefert `fall.optionen` bereits in genau dieser
 * Reihenfolge (Backend leitet für Dublettenfälle jetzt aus `DUBLETTEN_OPTIONEN`
 * ab, s. beleg_pruefung_repo.py) - diese Liste bleibt trotzdem als robuste
 * zweite Absicherung stehen: Optionen, die aus irgendeinem Grund NICHT in
 * dieser Reihenfolge ankommen (z.B. ein älterer, noch nicht neu gelesener
 * Cache), werden hier wieder auf die Muskelgedächtnis-Parität sortiert.
 */
const KANONISCHE_DUBLETTEN_REIHENFOLGE: readonly string[] = [
  'Dublette(n) löschen (Empfehlung)',
  'Alle behalten (keine Dublette)',
  'Unsicher - später klären',
  'Anderer Fall - siehe Nachricht',
  'Komplett entfernen (gehört nicht in DATEV)',
]

function geordneteOptionen(fall: FallMitQuellen): string[] {
  if (fall.art !== 'dublette') return fall.optionen
  const bekannt = KANONISCHE_DUBLETTEN_REIHENFOLGE.filter(label => fall.optionen.includes(label))
  const unbekannt = fall.optionen.filter(label => !KANONISCHE_DUBLETTEN_REIHENFOLGE.includes(label))
  return [...bekannt, ...unbekannt]
}

export interface OptionZustand {
  index: number
  taste: string
  label: string
  /** null = nicht wählbar; Grund steht in `grund`. */
  eingabe: (EntscheidungEingabe & { notiz?: never }) | null
  grund: string
}

/**
 * Baut je Option des Falls die tatsächlich sendbare Entscheidung - oder
 * erklärt, warum sie hier nicht wählbar ist. Kein Dokumentenpanel im
 * Fokus-Modus (siehe Fachregel: FYNESTRA kann DATEV-Beleg-GUIDs nicht
 * zu Dateien auflösen) heisst: der bleibende Beleg einer 'entfernen'-Option ist
 * nur bekannt, wenn der Quellstand sie eindeutig vorschlägt. Frei einen
 * Kandidaten wählen wäre geraten - verboten.
 */
/**
 * Sagt der Hinweis, dass dieser Beleg NICHT gelöscht werden darf?
 *
 * ⛔ Bewusst Freitext-Erkennung, und bewusst nur zum SPERREN. Der Zustand
 * "gebucht - nicht löschbar, Partner prüfen" steht in FYNESTRA ausschliesslich
 * als Freitext in `hinweis` (Herkunft: `gruppe.hinweis` der Quell-JSONs, siehe
 * beleg_pruefung.py:469) - ein strukturiertes Feld dafür gibt es weder hier noch
 * in der Quelle. Freitext zu deuten, um etwas FREIZUGEBEN, wäre nach den
 * Projektregeln verboten; ihn zu deuten, um etwas zu SPERREN, ist die
 * konservative Richtung: erkennt das Muster nicht, bleibt es beim bisherigen
 * Verhalten, es entsteht kein zusätzliches Risiko.
 *
 * Ein als nicht löschbar markierter Beleg bleibt gesperrt; der Hinweis erklärt den Grund.
 */
function istNichtLoeschbar(fall: FallMitQuellen): boolean {
  return /nicht\s+löschbar/i.test(fall.hinweis ?? '')
}

export function optionenZustand(
  fall: FallMitQuellen,
  vorbelegung: Vorbelegung | null,
  /** Vom Menschen per "Rollen tauschen" bestimmter bleibender Beleg. Der einzige
   * Weg, einen Widerspruchsfall überhaupt auflösbar zu machen: dort widersprechen
   * sich die Quellläufe gegensätzlich (Lauf A behält X und löscht Y, Lauf B genau
   * umgekehrt), deshalb gibt es keine Vorbelegung und "Dublette(n) löschen" bliebe
   * sonst dauerhaft gesperrt (Fachregel). */
  manuellerKeeper: string | null = null,
): OptionZustand[] {
  return geordneteOptionen(fall).slice(0, 5).map((label, index) => {
    const taste = String(index + 1)
    const ergebnis = DUBLETTEN_LABEL_ERGEBNIS[label] ?? 'sonstiges'

    // Zerstörende Ausgänge sind gesperrt, wenn die Quelle den Beleg als gebucht
    // und nicht löschbar meldet. Behalten, Unsicher und "Anderer Fall" bleiben
    // wählbar - der Fall ist ja zu klären, nur eben nicht durch Löschen.
    if ((ergebnis === 'entfernen' || ergebnis === 'komplett_entfernen') && istNichtLoeschbar(fall)) {
      return { index, taste, label, eingabe: null, grund: fall.hinweis }
    }

    if (ergebnis === 'sonstiges') {
      return {
        index, taste, label, grund: '',
        eingabe: { ergebnis, antwort_text: label, behalten_id: null, entfernen_ids: [] },
      }
    }
    if (ergebnis === 'alle_behalten' || ergebnis === 'vertagt') {
      return {
        index, taste, label, grund: '',
        eingabe: { ergebnis, antwort_text: '', behalten_id: null, entfernen_ids: [] },
      }
    }
    if (ergebnis === 'komplett_entfernen') {
      if (!fall.gruppe_vollstaendig || fall.beleg_ids.length === 0) {
        return {
          index, taste, label, eingabe: null,
          grund: 'Von diesem Fall ist die vollständige Gruppe nicht bekannt',
        }
      }
      return {
        index, taste, label, grund: '',
        eingabe: { ergebnis, antwort_text: '', behalten_id: null, entfernen_ids: [...fall.beleg_ids] },
      }
    }
    // ergebnis === 'entfernen'
    // Der manuell gesetzte Keeper hat Vorrang vor der Vorbelegung - sonst könnte
    // ein Rollentausch die Quellvorgabe nicht überstimmen. `gruppe_vollstaendig`
    // ist Pflicht, weil die Zielmenge hier aus "alle ausser dem Keeper" berechnet
    // wird: bei unvollständig bekannter Gruppe wäre das ein Löschauftrag gegen
    // eine Teilmenge, deren Rest niemand geprüft hat (dieselbe Sperre wie bei
    // 'komplett_entfernen' oben).
    if (manuellerKeeper && fall.gruppe_vollstaendig && fall.beleg_ids.includes(manuellerKeeper)) {
      return {
        index, taste, label, grund: '',
        eingabe: {
          ergebnis: 'entfernen', antwort_text: '',
          behalten_id: manuellerKeeper,
          entfernen_ids: fall.beleg_ids.filter(id => id !== manuellerKeeper),
        },
      }
    }
    if (vorbelegung && vorbelegung.ergebnis === 'entfernen') {
      return {
        index, taste, label, grund: '',
        eingabe: {
          ergebnis: 'entfernen', antwort_text: '',
          behalten_id: vorbelegung.behalten_id, entfernen_ids: vorbelegung.entfernen_ids,
        },
      }
    }
    return {
      index, taste, label, eingabe: null,
      grund: fall.gruppe_vollstaendig
        ? 'Noch unklar, welcher Beleg bleiben soll - mit „Rollen tauschen“ festlegen'
        : 'Von diesem Fall ist die vollständige Gruppe nicht bekannt',
    }
  })
}

/** true, wenn die gewählte Eingabe genau der Vorbelegung entspricht - nur dann
 * ist ein Tastendruck ein "Bestätigen" und darf automatisch weiterspringen
 * (Lehre 3+4: Auto-Advance nur bei vorbelegten Fällen; eine abweichende
 * manuelle Entscheidung braucht die Chance, noch eine Notiz zu ergänzen). */
export function istBestaetigungDerVorbelegung(
  eingabe: EntscheidungEingabe, vorbelegung: Vorbelegung | null,
): boolean {
  if (!vorbelegung) return false
  // 'Anderer Fall - siehe Nachricht' ist NIE eine automatische Bestätigung -
  // auch dann nicht, wenn ein importierter Quellstand wortgleich denselben
  // Freitext trägt (Codex-Fund, Fachregel). Die Option
  // existiert genau dafür, dass ein Mensch zu DIESEM Fall eine Nachricht
  // hinterlässt; Auto-Advance würde das Notizfeld überspringen, bevor der
  // Mensch die (separat gespeicherte, hier nicht verglichene) alte Notiz
  // gesehen und ggf. ergänzt hat.
  if (eingabe.ergebnis === 'sonstiges' && eingabe.antwort_text === 'Anderer Fall - siehe Nachricht') return false
  return (
    eingabe.ergebnis === vorbelegung.ergebnis
    && (eingabe.behalten_id ?? null) === vorbelegung.behalten_id
    && JSON.stringify([...(eingabe.entfernen_ids ?? [])].sort()) === JSON.stringify(vorbelegung.entfernen_ids)
    && (eingabe.antwort_text ?? '') === vorbelegung.antwort_text
  )
}
