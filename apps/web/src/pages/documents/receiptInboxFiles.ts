export interface ReceiptInboxSelectedFile {
  file: File
  relativePath?: string
}

export interface ReceiptInboxRejectedCandidate {
  original_filename: string
  original_path: string
  reason: string
}

export interface ReceiptInboxAcceptedCandidate {
  file: File
  original_filename: string
  original_path: string
}

export interface ReceiptInboxPreparedSelection {
  accepted: ReceiptInboxAcceptedCandidate[]
  rejected: ReceiptInboxRejectedCandidate[]
  totalCount: number
}

type DataTransferItemWithEntry = DataTransferItem & {
  webkitGetAsEntry?: () => FileSystemEntry | null
}

const SUPPORTED_RECEIPT_EXTENSIONS = new Set(['.pdf', '.png', '.jpg', '.jpeg', '.webp'])
const SUPPORTED_RECEIPT_TYPES = new Set(['application/pdf', 'image/png', 'image/jpeg', 'image/webp'])

function normalizedPath(file: File, relativePath?: string): string {
  return relativePath?.trim() || file.webkitRelativePath || file.name
}

function hasSupportedReceiptType(file: File): boolean {
  if (file.type && SUPPORTED_RECEIPT_TYPES.has(file.type.toLowerCase())) return true
  const dot = file.name.lastIndexOf('.')
  const ext = dot >= 0 ? file.name.slice(dot).toLowerCase() : ''
  return SUPPORTED_RECEIPT_EXTENSIONS.has(ext)
}

function duplicateKey(file: File, relativePath: string): string {
  return `${relativePath}::${file.size}::${file.lastModified}`
}

function fileFromEntry(entry: FileSystemFileEntry, relativePath: string): Promise<ReceiptInboxSelectedFile> {
  return new Promise((resolve, reject) => {
    entry.file(
      (file) => resolve({ file, relativePath }),
      (error) => reject(error),
    )
  })
}

function readAllEntries(reader: FileSystemDirectoryReader): Promise<FileSystemEntry[]> {
  return new Promise((resolve, reject) => {
    const entries: FileSystemEntry[] = []
    const read = () => {
      reader.readEntries(
        (batch) => {
          if (batch.length === 0) {
            resolve(entries)
            return
          }
          entries.push(...batch)
          read()
        },
        (error) => reject(error),
      )
    }
    read()
  })
}

async function flattenEntry(entry: FileSystemEntry, parentPath = ''): Promise<ReceiptInboxSelectedFile[]> {
  if (entry.isFile) {
    const fileEntry = entry as FileSystemFileEntry
    const nextPath = parentPath ? `${parentPath}/${entry.name}` : (entry.fullPath?.replace(/^\/+/, '') || entry.name)
    return [await fileFromEntry(fileEntry, nextPath)]
  }

  if (!entry.isDirectory) return []
  const dirEntry = entry as FileSystemDirectoryEntry
  const nextParent = parentPath ? `${parentPath}/${entry.name}` : entry.name
  const children = await readAllEntries(dirEntry.createReader())
  const nested = await Promise.all(children.map((child) => flattenEntry(child, nextParent)))
  return nested.flat()
}

export async function extractReceiptInboxFilesFromDataTransfer(dataTransfer: DataTransfer): Promise<ReceiptInboxSelectedFile[]> {
  const items = Array.from(dataTransfer.items || []) as DataTransferItemWithEntry[]
  const entries = items
    .map((item) => item.webkitGetAsEntry?.() || null)
    .filter((entry): entry is FileSystemEntry => entry !== null)

  if (entries.length > 0) {
    const files = await Promise.all(entries.map((entry) => flattenEntry(entry)))
    return files.flat()
  }

  return Array.from(dataTransfer.files || []).map((file) => ({
    file,
    relativePath: normalizedPath(file),
  }))
}

export function prepareReceiptInboxSelection(
  selectedFiles: ReceiptInboxSelectedFile[],
): ReceiptInboxPreparedSelection {
  const accepted: ReceiptInboxAcceptedCandidate[] = []
  const rejected: ReceiptInboxRejectedCandidate[] = []
  const seen = new Set<string>()

  for (const entry of selectedFiles) {
    const originalPath = normalizedPath(entry.file, entry.relativePath)
    const originalFilename = entry.file.name || 'beleg'
    const key = duplicateKey(entry.file, originalPath)

    if (seen.has(key)) {
      rejected.push({
        original_filename: originalFilename,
        original_path: originalPath,
        reason: 'Doppelte Datei in der Auswahl',
      })
      continue
    }
    seen.add(key)

    if (!hasSupportedReceiptType(entry.file)) {
      rejected.push({
        original_filename: originalFilename,
        original_path: originalPath,
        reason: 'Nur PDF, PNG, JPG oder WebP werden angenommen',
      })
      continue
    }

    accepted.push({
      file: entry.file,
      original_filename: originalFilename,
      original_path: originalPath,
    })
  }

  return {
    accepted,
    rejected,
    totalCount: selectedFiles.length,
  }
}
