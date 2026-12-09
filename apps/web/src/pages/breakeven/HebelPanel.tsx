import {
  useFirmCostsQuery, usePrivCostsQuery, useBreakevenSettingQuery,
} from '@/lib/api/breakeven'
import { useCompanyProfileQuery } from '@/lib/api/companyProfile'
import type { YearKey } from '@/lib/breakeven/engine'
import { computeBreakeven } from './breakevenView'
import EmpfehlungUndAnalyse from './EmpfehlungUndAnalyse'

// "Empfehlung & Analyse" der Standardansicht: laedt die Daten und rendert das GETEILTE Empfehlungs-
// Modul (reco + Hebel-Analyse + Steuerfalle). Dieselbe Komponente nutzt das Entscheidungs-Dashboard
// (A5) -> identischer Aufbau in beiden Views. Marge-Mini-Rechner sitzt aufklappbar im HeroFlow (X4).

export default function HebelPanel({ year, konsvMode, umsOverride }: {
  year: YearKey; konsvMode: 'normal' | 'sicher'; umsOverride: number | null
}) {
  const firmQ = useFirmCostsQuery()
  const privQ = usePrivCostsQuery()
  const settingQ = useBreakevenSettingQuery()
  const profileQ = useCompanyProfileQuery()

  if (firmQ.isError || privQ.isError || settingQ.isError || profileQ.isError) {
    return <div style={{ fontSize: 13, color: 'var(--color-danger, #C72626)' }}>Konnte Hebel-Daten nicht laden.</div>
  }
  if (!firmQ.data || !privQ.data || !settingQ.data || profileQ.isLoading) {
    return <div style={{ fontSize: 13, color: 'var(--color-text-muted)' }}>Hebel werden berechnet…</div>
  }

  const setting = settingQ.data
  const computed = computeBreakeven(firmQ.data.items, privQ.data.items, setting, profileQ.data?.profile, year)

  // EmpfehlungUndAnalyse rahmt sich selbst (eigenstaendiger, einklappbarer Empfehlungs-Block).
  return <EmpfehlungUndAnalyse computed={computed} setting={setting} konsvMode={konsvMode} umsOverride={umsOverride} />
}
