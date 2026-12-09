// Keine betreiberspezifischen Kostenmigrationen im öffentlichen Frontend.
import type { CostCtrl } from '@/lib/api/breakeven'

export const AUDIT_SYNC_VERSION = '2026-06'

export interface AuditUpdateSpec {
  mkey: string
  old_m26: number
  new_m26: number
  old_active?: boolean
  new_active?: boolean
}

/** Neuer Posten (mkey + ctrl werden serverseitig direkt gesetzt). */
export interface AuditInsertSpec {
  name: string
  category: string
  m24: number
  m25: number
  m26: number
  active: boolean
  once: boolean
  vst: boolean
  ctrl: CostCtrl
  mkey: string
}

export const AUDIT_SYNC_UPDATES: readonly AuditUpdateSpec[] = []
export const AUDIT_SYNC_INSERTS: readonly AuditInsertSpec[] = []
