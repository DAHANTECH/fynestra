import { useEffect, useRef } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import {
  useFirmCostsQuery, usePrivCostsQuery, useSeedFirmCosts, useSeedPrivCosts,
  FIRM_KEY, PRIV_KEY, type FirmSeedRow, type PrivSeedRow,
} from '@/lib/api/breakeven'
import { apiClient } from '@/lib/api/client'
import { defFirm, defPriv } from '@/lib/breakeven/breakevenData'
import { AUDIT_SYNC_UPDATES, AUDIT_SYNC_INSERTS } from '@/lib/breakeven/auditSync'

// Erstbefüllung mit ausdrücklich erfundenen Beispieldaten, nur bei leeren Listen.
//
// Konvergenz-Disziplin: pro Liste feuert der Seed nur, wenn die Query erfolgreich geladen UND leer
// ist, und hoechstens MAX_SEED_TRIES-mal (Bounded-Retry-Guard) - ein transient fehlgeschlagener
// Seed (Netz/DB-Blip) darf erneut versuchen, ohne die Liste bis zum Reload leer zu lassen, aber
// NICHT endlos. Den Guard bei Fehler ohne Schranke zu loeschen wuerde dauerfeuern, weil die react-
// query-Mutationsobjekte je Render neue Identitaet bekommen und den Effect staendig neu ausloesen;
// innerhalb eines Versuchs schuetzt !isPending vor Doppel-Fire. Der Server-Guard (seed nur bei
// leerer Tabelle) ist der idempotente Backstop. Nach erfolgreichem Seed invalidiert die Mutation
// (onSettled) die Liste -> Refetch fuellt sie -> die leere-Bedingung greift nicht erneut.

function toFirmSeed(): FirmSeedRow[] {
  return defFirm().map((d) => ({
    name: d.name, category: d.cat, m24: d.m24, m25: d.m25, m26: d.m26,
    active: d.active, once: d.once, ctrl: d.ctrl, mkey: d.mkey, vst: d.vst,
  }))
}

function toPrivSeed(): PrivSeedRow[] {
  return defPriv().map((d) => ({ name: d.name, amt: d.amt, active: d.active }))
}

/** Max. Seed-Versuche je Liste, falls der erste transient fehlschlaegt. Bewusst klein: nach so
 *  vielen Fehlversuchen liegt ein echtes Problem vor (kein Sinn im Dauerfeuern - ein Reload
 *  startet sauber neu). */
const MAX_SEED_TRIES = 3

export function useBreakevenSeed(): void {
  const firmQuery = useFirmCostsQuery()
  const privQuery = usePrivCostsQuery()
  const seedFirm = useSeedFirmCosts()
  const seedPriv = useSeedPrivCosts()
  const firmTries = useRef(0)
  const privTries = useRef(0)

  useEffect(() => {
    if (firmTries.current >= MAX_SEED_TRIES) return
    if (firmQuery.isSuccess && (firmQuery.data?.items.length ?? 0) === 0 && !seedFirm.isPending) {
      firmTries.current += 1
      seedFirm.mutate(toFirmSeed())
    }
  }, [firmQuery.isSuccess, firmQuery.data, seedFirm])

  useEffect(() => {
    if (privTries.current >= MAX_SEED_TRIES) return
    if (privQuery.isSuccess && (privQuery.data?.items.length ?? 0) === 0 && !seedPriv.isPending) {
      privTries.current += 1
      seedPriv.mutate(toPrivSeed())
    }
  }, [privQuery.isSuccess, privQuery.data, seedPriv])
}

// Ohne Migrationsvorgaben entstehen keine Updates bestehender Kostenlisten.
export function useBreakevenAuditSync(): void {
  const firmQuery = useFirmCostsQuery()
  const qc = useQueryClient()
  const started = useRef(false)
  useEffect(() => {
    if (AUDIT_SYNC_UPDATES.length === 0 && AUDIT_SYNC_INSERTS.length === 0) return
    if (started.current) return
    if (!firmQuery.isSuccess || !firmQuery.data) return
    const data = firmQuery.data
    // P2: leere DB dem Seed ueberlassen (defFirm = Audit-Version, setzt den Marker) - nicht racen.
    if (data.items.length === 0) { started.current = true; return }
    // Marker schon gesetzt -> fertig (nie wieder syncen).
    if (data.audit_synced) { started.current = true; return }
    started.current = true
    apiClient
      .post<{ updated: number; inserted: number; already_synced?: boolean }>('/breakeven/firm-costs/audit-sync', {
        updates: AUDIT_SYNC_UPDATES, inserts: AUDIT_SYNC_INSERTS,
      })
      .catch(() => { /* ein Versuch pro Session; ein Reload versucht erneut (Server-Guards = idempotent) */ })
      .finally(() => { qc.invalidateQueries({ queryKey: FIRM_KEY }) })
  }, [firmQuery.isSuccess, firmQuery.data, qc])
}

/** Kosten-Audit-Reset (byte-treu resetAll, C6): EIN atomarer Request - der Server loescht
 *  firm/priv + Seed-Marker UND seedet die mitgelieferten Default-Posten in einer Transaktion
 *  (schlaegt etwas fehl, rollt der ganze Reset zurueck -> kein leerer Zwischenzustand). Die
 *  Beispieldaten liefert das Frontend (breakevenData). Danach werden
 *  die Queries invalidiert. breakeven_setting bleibt unangetastet (Parameter != Kosten-Audit). */
export function useResetBreakeven() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () =>
      apiClient.post<{ firm: number; priv: number }>('/breakeven/reset', { firm: toFirmSeed(), priv: toPrivSeed() }),
    onSettled: () => {
      qc.invalidateQueries({ queryKey: FIRM_KEY })
      qc.invalidateQueries({ queryKey: PRIV_KEY })
    },
  })
}
