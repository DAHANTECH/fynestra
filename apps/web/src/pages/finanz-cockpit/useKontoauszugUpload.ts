import { useRef, useState, type ChangeEvent } from 'react'
import {
  useCreateDocumentFyrstCsvDraft,
  useCommitDocumentFyrstCsvDraft,
  useImportLatestFyrstFromDrive,
  type DocumentFyrstImportDraftResponse,
} from '@/lib/api/documents'

/**
 * EINE Wahrheit fuer den FYRST-Kontoauszug-CSV-Upload (Saldo-Karte UND Aktualisieren-Popover).
 * Kapselt fileRef + onFileChange + Draft->Commit-Kette + Status-Note, damit die Logik nicht an
 * zwei Stellen dupliziert wird. Jede Verwendung rendert ihr eigenes verstecktes <input> (ueber
 * `fileRef`); `trigger()` oeffnet den Datei-Dialog. `balanceYear` kommt vom Aufrufer
 * (currentDashboardYear()), damit dieser Hook nicht zirkulaer aus index.tsx importieren muss.
 */
export function useKontoauszugUpload(balanceYear: number) {
  const fileRef = useRef<HTMLInputElement | null>(null)
  const createDraft = useCreateDocumentFyrstCsvDraft()
  const commitDraft = useCommitDocumentFyrstCsvDraft()
  const importFromDriveMutation = useImportLatestFyrstFromDrive()
  const [uploadNote, setUploadNote] = useState<string | null>(null)
  const isUploading = createDraft.isPending || commitDraft.isPending || importFromDriveMutation.isPending

  // Block D (Schreiben): der Upload-Endpoint legt die Roh-CSV best-effort in Google Drive ab
  // (archive_fyrst_csv). Diesen Ablage-Status ehrlich an den Erfolgs-Hinweis anhaengen. Beim
  // Drive-Uebernehmen ist storage_status='source' (kein Upload) -> kein Suffix.
  function archiveSuffix(draft: DocumentFyrstImportDraftResponse): string {
    const storage = draft.storage
    if (!storage) return ''
    if (storage.storage_target === 'drive' && storage.storage_status === 'archived') return ' · in Google Drive gesichert'
    if (storage.storage_target === 'local' && storage.storage_status === 'archived') return ' · lokal gesichert'
    if (storage.storage_status === 'failed') return ' · Datei-Ablage fehlgeschlagen (Import ist trotzdem gespeichert)'
    return ''
  }

  // Gemeinsames Draft->Commit-Handling fuer Upload UND Drive-Uebernahme (eine Wahrheit, keine Doppellogik).
  async function commitDraftResult(draft: DocumentFyrstImportDraftResponse) {
    if (draft.draft.error_count > 0) {
      setUploadNote(`${draft.draft.error_count} fehlerhafte Zeilen. Bitte in der Belegzentrale prüfen.`)
      return
    }
    if (draft.draft.out_of_year_count > 0) {
      setUploadNote(`${draft.draft.out_of_year_count} Zeilen liegen nicht in ${balanceYear}. Bitte in der Belegzentrale prüfen.`)
      return
    }
    if (draft.draft.importable_count <= 0) {
      setUploadNote(`Keine neuen Buchungen übernommen. ${draft.draft.duplicate_count} Duplikate erkannt.`)
      return
    }
    const result = await commitDraft.mutateAsync({ draftId: draft.draft.id })
    setUploadNote(`${result.inserted_count} neue Kontoauszug-Buchungen übernommen. ${result.skipped_duplicate_count} Duplikate übersprungen.${archiveSuffix(draft)}`)
  }

  async function onFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    setUploadNote(null)
    try {
      const draft = await createDraft.mutateAsync({ file, year: balanceYear })
      await commitDraftResult(draft)
    } catch (error) {
      setUploadNote(error instanceof Error ? error.message : 'Kontoauszug konnte nicht importiert werden.')
    }
  }

  async function importFromDrive() {
    setUploadNote(null)
    try {
      const draft = await importFromDriveMutation.mutateAsync({ year: balanceYear })
      await commitDraftResult(draft)
    } catch (error) {
      setUploadNote(error instanceof Error ? error.message : 'Kontoauszug konnte nicht aus Drive übernommen werden.')
    }
  }

  return {
    fileRef,
    onFileChange,
    trigger: () => fileRef.current?.click(),
    importFromDrive,
    isUploading,
    uploadNote,
  }
}
