/**
 * Reine Filter-Logik des Wissens-Lexikons (kein React) - analog zu kernView.ts /
 * budgetView.ts. Isoliert testbar gehalten, damit der Test JSX-frei bleibt.
 */

export type Cat = 'eu' | 'gmbh' | 'strat'

/**
 * Sichtbarkeits-Match eines Eintrags - byte-treu zum Oracle (rlWikiFilter):
 * Volltext-Substring (case-insensitive, getrimmt) UND Kategorie-Match (kein
 * aktiver Filter ODER mindestens ein Tag aktiv). `searchText` ist der volle
 * textContent des Eintrags (Frage + Tags + Body).
 */
export function entryMatches(
  entry: { searchText: string; tags: Cat[] },
  query: string,
  cats: ReadonlySet<Cat>,
): boolean {
  const q = query.trim().toLowerCase()
  const textMatch = !q || entry.searchText.toLowerCase().includes(q)
  const catMatch = cats.size === 0 || entry.tags.some((t) => cats.has(t))
  return textMatch && catMatch
}
