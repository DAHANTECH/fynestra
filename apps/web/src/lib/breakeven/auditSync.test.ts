import { describe, it, expect } from 'vitest'
import { AUDIT_SYNC_INSERTS, AUDIT_SYNC_UPDATES } from './auditSync'

describe('Kostenmigrationen', () => {
  it('enthält keine Vorgaben eines bisherigen Betreibers', () => {
    expect(AUDIT_SYNC_UPDATES).toEqual([])
    expect(AUDIT_SYNC_INSERTS).toEqual([])
  })
})
