import type { CustomerDuplicateCandidate } from '@/lib/api/customerDuplicates'

export interface QuickDuplicateEditorState {
  customerId: string
  reviewKey: string
  action: 'merge' | 'keep' | null
  reason: string
}

export function getQuickDuplicateCandidate(candidates: CustomerDuplicateCandidate[]) {
  return candidates[0] ?? null
}

export function quickDuplicateIsDirty(editor: QuickDuplicateEditorState | null) {
  if (!editor) return false
  return Boolean(editor.action || editor.reason.trim())
}

export function canSaveQuickDuplicate(editor: QuickDuplicateEditorState | null) {
  return Boolean(editor?.action)
}
