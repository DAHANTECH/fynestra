import type { ModuleManifest, NavEntry, NavSectionId, RouteComponent, Tier } from './types'
import { tierAllows } from './tier'
import { istModulAktiv } from './runtime'

// Anzeige-Label je Sektion (NavSectionId -> Header-Text in der Sidebar).
export const SECTION_LABEL: Record<NavSectionId, string> = {
  UEBERBLICK:         'ÜBERBLICK',
  EINNAHMEN_AUSGABEN: 'EINNAHMEN & AUSGABEN',
  STEUER_ABGABE:      'STEUER & ABGABE',
  TOOLS:              'TOOLS',
  EINSTELLUNGEN:      'EINSTELLUNGEN',
}
// Reihenfolge der Sektionen in der Sidebar (Einstellungen ans Ende).
export const SECTION_ORDER: NavSectionId[] = ['UEBERBLICK', 'EINNAHMEN_AUSGABEN', 'STEUER_ABGABE', 'TOOLS', 'EINSTELLUNGEN']

export interface RouteDef {
  path: string
  component: RouteComponent
  // id und label werden von der Fehlergrenze gebraucht: sie muss wissen,
  // welches Modul sie meldet und wie es im Fehlerfall zu benennen ist.
  id: string
  label: string
}

/**
 * Erreichbarkeit eines Moduls (Option b, PRD 7.5): ein Modul ist erreichbar,
 * wenn das Tier es erlaubt UND es ausgeliefert ist (`enabled`) UND es in dieser
 * Instanz eingeschaltet ist (`istModulAktiv`, Laufzeit-Zustand aus dem Backend).
 * Die drei Bedingungen beantworten verschiedene Fragen - darf ich, ist es dabei,
 * will ich es - und sind daher keine doppelte Wahrheit. Der Status filtert NICHT -
 * stub-Module bleiben per Direktaufruf erreichbar (mit ehrlichem Placeholder).
 * EIN Praedikat fuer Nav UND Route, damit keine zweite Wahrheit entsteht.
 * (dependsOn-Transitivitaet ist eine dokumentierte Forward-Extension, in KONS
 * noch nicht noetig.)
 */
export function isModuleReachable(m: ModuleManifest, tier: Tier): boolean {
  return istAusgeliefert(m, tier) && istModulAktiv(m.id)
}

/**
 * Ist das Modul überhaupt Teil dieser Auslieferung? Nur die Build-Kriterien,
 * ohne den Laufzeit-Schalter.
 *
 * Die ROUTEN richten sich danach, die Navigation dagegen nach
 * `isModuleReachable`. Der Unterschied ist Absicht: Bliebe eine Route beim
 * Abschalten unregistriert, müsste der Router neu gebaut werden - und dafür
 * war bisher ein Neuladen der Seite nötig. Stattdessen bleibt die Route
 * bestehen und ein Wächter zeigt beim Aufruf, dass der Bereich aus ist.
 */
export function istAusgeliefert(m: ModuleManifest, tier: Tier): boolean {
  return tierAllows(tier, m.requiredTier) && m.enabled
}

/** Routen-Definitionen fuer alle erreichbaren Module (inkl. stub-Routen). */
export function deriveRouteDefs(modules: ModuleManifest[], tier: Tier): RouteDef[] {
  return modules
    .filter(m => istAusgeliefert(m, tier))
    .map(m => ({ path: m.route, component: m.component, id: m.id, label: m.label }))
}

/**
 * Sidebar-Eintraege: alle erreichbaren Module mit navSection, gruppiert in
 * SECTION_ORDER. Der Status filtert NICHT (Badge-Variante: stub-Module bleiben
 * sichtbar und tragen in der Sidebar ein "kommt noch"-Badge ueber NavItem.status).
 * Eine Sektion ohne sichtbare Module erzeugt keinen Header.
 */
export function deriveNavEntries(modules: ModuleManifest[], tier: Tier): NavEntry[] {
  const out: NavEntry[] = []
  for (const section of SECTION_ORDER) {
    const items = modules.filter(
      m => m.navSection === section && isModuleReachable(m, tier),
    )
    if (items.length === 0) continue
    out.push({ type: 'section', label: SECTION_LABEL[section] })
    for (const m of items) {
      out.push({ type: 'item', path: `/${m.route}`, label: m.label, icon: m.icon!, status: m.status })
    }
  }
  return out
}

/** Wirft bei Registry-Inkonsistenzen. In dev beim App-Start aufrufen. */
export function assertRegistryIntegrity(modules: ModuleManifest[]): void {
  // Erster Durchlauf: doppelte Routen pruefen.
  const seen = new Set<string>()
  for (const m of modules) {
    if (seen.has(m.route)) throw new Error(`Registry: doppelte Route "${m.route}"`)
    seen.add(m.route)
  }
  // Zweiter Durchlauf: Nav-Module ohne Icon pruefen.
  for (const m of modules) {
    if (m.navSection && !m.icon) {
      throw new Error(`Registry: Modul "${m.id}" hat navSection, aber kein Icon`)
    }
  }
}
