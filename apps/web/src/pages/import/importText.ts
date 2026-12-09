import type { DocumentFyrstImportDraftStorage, DocumentFyrstImportDraftSummary } from '@/lib/api/documents'

export function bankImportText(d: Pick<DocumentFyrstImportDraftSummary,
  'row_count' | 'importable_count' | 'duplicate_count' | 'error_count'>): string {
  const teile = [`${d.row_count} Zeilen gelesen`, `${d.importable_count} neu`]
  if (d.duplicate_count > 0) teile.push(`${d.duplicate_count} schon vorhanden`)
  if (d.error_count > 0) teile.push(`${d.error_count} fehlerhaft (werden nicht übernommen)`)
  return teile.join(', ') + '.'
}

/** Wo die Originaldatei abgelegt wurde; null, wenn nichts außerhalb der Datenbank geschah. */
export function ablageText(storage: Pick<DocumentFyrstImportDraftStorage, 'storage_target' | 'storage_status'> | null): string | null {
  if (!storage || storage.storage_status !== 'archived') {
    return storage?.storage_status === 'failed' ? 'Ablage der Originaldatei fehlgeschlagen; die Prüfung ist trotzdem gespeichert.' : null
  }
  if (storage.storage_target === 'drive') return 'Originaldatei in deiner Google-Drive-Ablage gesichert.'
  if (storage.storage_target === 'local') return 'Originaldatei lokal gesichert.'
  return null
}
