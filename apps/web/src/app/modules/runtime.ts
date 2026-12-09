import { apiClient } from '@/lib/api/client'
/**
 * Laufzeit-Zustand der Module: welche Module in DIESER Instanz an sind.
 *
 * Ergänzt `registry.ts`, ersetzt sie nicht. Arbeitsteilung:
 * - `registry.ts` = WAS ausgeliefert ist (Label, Icon, Route, Komponente).
 *   Das `enabled`-Feld dort bleibt der Build-Default.
 * - Diese Datei = OB der Nutzer es eingeschaltet hat (Backend `/api/modules`).
 *
 * Beides wird UND-verknüpft (siehe `isModuleReachable`) - das ist keine zweite
 * Wahrheit, sondern zwei verschiedene Fragen.
 *
 * Der Zustand wird beim Start geladen und ist danach ABONNIERBAR: wer ihn
 * über `useModulZustand()` liest, rendert nach jedem Schalten neu. Deshalb
 * braucht es kein Neuladen der Seite mehr - die Navigation zieht sofort nach.
 */

export interface ModulLaufzeit {
  id: string
  titel: string
  aktiv: boolean
  kern: boolean
  /** false = Abschalten entfernt nur die Oberfläche, die API bleibt offen. */
  sperrt_api: boolean
  /**
   * Grund, falls der Router des Moduls beim Start nicht geladen werden konnte.
   * Das Modul bleibt eingeschaltet - automatisches Abschalten ist verboten -,
   * deshalb ist diese Anzeige der einzige Weg, wie der Defekt jemanden erreicht.
   */
  stoerung?: string | null
}

// Jeder Abruf dieser Datei bekommt dieselbe Frist. Ein Backend, das die
// Verbindung annimmt aber nie antwortet, darf weder den Start blockieren noch
// einen Schalter dauerhaft gesperrt lassen. Die Konstante macht das zur Regel
// statt zur Einzelfallentscheidung.
const ABRUF_FRIST_MS = 4000

// null = noch nicht geladen ODER Backend nicht erreichbar.
let zustand: Map<string, ModulLaufzeit> | null = null

// Abonnenten für useSyncExternalStore. Ohne sie müsste nach jedem Schalten
// die Seite neu geladen werden, damit Navigation und Routen nachziehen.
const abonnenten = new Set<() => void>()

/** Momentaufnahme für useSyncExternalStore - muss stabil bleiben, solange
 *  sich nichts ändert, sonst rendert React endlos. */
let momentaufnahme: readonly ModulLaufzeit[] = []

function setzeZustand(neu: Map<string, ModulLaufzeit> | null): void {
  zustand = neu
  momentaufnahme = neu === null ? [] : Object.freeze([...neu.values()])
  for (const melde of abonnenten) melde()
}

export function abonniere(melde: () => void): () => void {
  abonnenten.add(melde)
  return () => { abonnenten.delete(melde) }
}

export function momentaufnahmeLesen(): readonly ModulLaufzeit[] {
  return momentaufnahme
}

/**
 * Zustand vom Backend holen. Schlägt der Abruf fehl, bleibt der Zustand null
 * und alles gilt als aktiv (fail-open, symmetrisch zum Backend).
 *
 * Fail-open ist hier die sichere Richtung: wäre es umgekehrt, ließe ein
 * kurzzeitig nicht erreichbares Backend die gesamte Navigation verschwinden.
 */
export async function ladeModulZustand(): Promise<void> {
  try {
    // Timeout ist Pflicht, nicht Kosmetik: die Anwendung wartet beim Start auf
    // diesen Aufruf. Nimmt das Backend die Verbindung an, antwortet aber nie,
    // liefe der Abruf ohne Frist endlos - und der Nutzer sähe dauerhaft eine
    // leere Seite statt des vorgesehenen fail-open.
    const res = await apiClient.response('/modules', { signal: AbortSignal.timeout(ABRUF_FRIST_MS) })
    if (!res.ok) return
    const liste: ModulLaufzeit[] = await res.json()
    if (!Array.isArray(liste)) return
    setzeZustand(new Map(liste.map(m => [m.id, m])))
  } catch {
    // Backend nicht erreichbar oder zu langsam - Zustand bleibt null,
    // alles gilt als aktiv.
  }
}

/** true, wenn das Modul in dieser Instanz eingeschaltet ist. */
export function istModulAktiv(id: string): boolean {
  if (zustand === null) return true
  const eintrag = zustand.get(id)
  // Module ohne Backend-Eintrag (z.B. dashboard, settings) sind nicht
  // schaltbar und damit immer an.
  return eintrag ? eintrag.aktiv : true
}

/**
 * true, wenn dieses Modul überhaupt abschaltbar ist. Kern-Module und Bereiche
 * ohne Backend-Eintrag (dashboard, finanz-cockpit, settings) sind es nicht -
 * ein Abschalt-Angebot liefe dort ins Leere.
 */
export function istModulSchaltbar(id: string): boolean {
  if (zustand === null) return false
  const eintrag = zustand.get(id)
  return eintrag !== undefined && !eintrag.kern
}

/** Alle bekannten Module mit Zustand, leer solange nichts geladen wurde. */
export function alleModulZustaende(): ModulLaufzeit[] {
  return zustand === null ? [] : [...zustand.values()]
}

/** Nur für Tests: Zustand setzen oder zurücksetzen. */
export function _setzeZustandFuerTest(liste: ModulLaufzeit[] | null): void {
  setzeZustand(liste === null ? null : new Map(liste.map(m => [m.id, m])))
}

/** Ein Modul schalten. Gibt die neue Liste zurück oder null bei Fehlschlag. */
export async function schalteModul(id: string, aktiv: boolean): Promise<ModulLaufzeit[] | null> {
  try {
    const res = await apiClient.response(`/modules/${encodeURIComponent(id)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ aktiv }),
      signal: AbortSignal.timeout(ABRUF_FRIST_MS),
    })
    if (!res.ok) return null
    const liste: ModulLaufzeit[] = await res.json()
    setzeZustand(new Map(liste.map(m => [m.id, m])))
    return liste
  } catch {
    return null
  }
}
