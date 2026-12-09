import type { AbgleichZeile, Pauschale, Status } from '@/lib/api/fahrten'

export const statusStil: Record<Status, { color: string; background: string }> = {
  OK: { color: 'var(--status-active-fg)', background: 'var(--status-active-bg)' },
  WIDERSPRUCH: { color: 'var(--status-cancelled-fg)', background: 'var(--status-cancelled-bg)' },
  OFFEN: { color: 'var(--status-paused-fg)', background: 'var(--status-paused-bg)' },
}
export function sichtbareTankungen(zeilen: AbgleichZeile[], alle: boolean) {
  return alle ? zeilen : zeilen.filter(z => z.ungeklaert)
}
export function gruppiereStatus(zeilen: AbgleichZeile[]) {
  return { OK: zeilen.filter(z => z.status === 'OK'), WIDERSPRUCH: zeilen.filter(z => z.status === 'WIDERSPRUCH'), OFFEN: zeilen.filter(z => z.status === 'OFFEN') }
}
export function kennzahlen(zeilen: AbgleichZeile[]) {
  return { gesamt: zeilen.length, ungeklaert: zeilen.filter(z => z.ungeklaert).length }
}
export function formatiere(wert: string | number | null | undefined, nachkommastellen = 2) {
  return wert == null ? 'nicht erfasst' : Number(wert).toLocaleString('de-DE', { minimumFractionDigits: nachkommastellen, maximumFractionDigits: nachkommastellen })
}
export function pauschaleText(p: Pauschale | undefined) {
  return p?.pauschale == null ? 'nicht erfasst' : `${formatiere(p.pauschale)} €`
}
export function vormonat(heute = new Date()) {
  const d = new Date(heute.getFullYear(), heute.getMonth() - 1, 1)
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`
}
