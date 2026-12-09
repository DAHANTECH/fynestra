import { useState, useRef } from 'react'
import { useIsMutating, useQueryClient } from '@tanstack/react-query'
import {
  useFirmCostsQuery, usePrivCostsQuery, useBreakevenSettingQuery, useUpdateBreakevenSetting,
  SETTING_MUTATION_KEY, SETTING_KEY, type BreakevenSetting,
} from '@/lib/api/breakeven'
import { useCompanyProfileQuery } from '@/lib/api/companyProfile'
import { Slider } from '@/components/ui/Slider'
import { bruttoVonNetto, type YearKey } from '@/lib/breakeven/engine'
import {
  computeBreakeven, computeFlow, DEFAULT_HEBESATZ,
  thresholdBreakdown, thresholdStatus, type BreakevenComputed,
} from './breakevenView'
import { usePersistedState } from './usePersistedState'
import { SegmentedToggle } from './SegmentedToggle'

// Entscheidungs-Dashboard (byte-treu renderDashD) - dieselbe Projektion wie der Geldfluss
// (computeBreakeven + computeFlow), im verdichteten Entscheidungs-Layout:
//   D1 Modus-Umschalter "Ziel bekannt" (net) / "Umsatz bekannt" (ums) - in ums treibt ein
//      Umsatz-Slider die Kette statt des Wunsch-Ziels.
//   D2 3 Ziel-Kacheln: Wunsch (aktiv) / Minimum=Privatkosten / Puffer-Sparziel (bzw. in ums:
//      resultierender Ueberschuss).
//   D3 Annahmen-Kopf (Marge % · ledig/verheiratet · Hebesatz).
//   D4 Antwort-Kacheln mit Subrows (Betrieb fix/var, Ruecklage USt/ErtSt, Entnahme −Privat/=Frei).
//   D5 Fixkosten-Ueberblick gruppiert (Firma nach Kontrollierbarkeit, Privat nach Lebensbereich).
//   Empfehlung/Hebel/Videos liegen NICHT mehr dashboard-intern, sondern im gemeinsamen Wizard-
//   Schritt 3 (index.tsx) - identisch zur Standardansicht.

const fmtEur = (n: number) => (Number.isFinite(n) ? Math.round(n).toLocaleString('de-DE') + ' €' : '-')
const f0 = (n: number) => Math.round(n).toLocaleString('de-DE')
const f1 = (n: number) => n.toLocaleString('de-DE', { minimumFractionDigits: 0, maximumFractionDigits: 1 })

type SubRow = { label: string; value: string; color?: string }

function Tile({ label, value, unit, sub, accent, danger, tone, subRows }: {
  label: string; value: string; unit?: string; sub?: string; accent?: boolean; danger?: boolean
  tone?: 'amber' | 'green'; subRows?: SubRow[]
}) {
  const border = danger ? 'var(--color-danger, #C72626)' : accent ? 'var(--color-primary-500)' : tone === 'amber' ? 'var(--color-warning)' : tone === 'green' ? 'var(--color-success, #16794a)' : 'var(--color-border)'
  const valColor = danger ? 'var(--color-danger, #C72626)' : accent ? 'var(--color-accent-text)' : tone === 'amber' ? 'var(--color-warning)' : tone === 'green' ? 'var(--color-success, #16794a)' : 'var(--color-text-primary)'
  return (
    <div style={{ flex: 1, minWidth: 150, padding: 12, borderRadius: 'var(--radius-sm)', border: `1px solid ${border}`, background: 'var(--color-surface)' }}>
      <div style={{ fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)' }}>{label}</div>
      <div style={{ fontSize: 19, fontWeight: 700, marginTop: 3, color: valColor }}>{value}{unit && <span style={{ fontSize: 10, fontWeight: 400, color: 'var(--color-text-muted)' }}> {unit}</span>}</div>
      {sub && <div style={{ fontSize: 10, color: 'var(--color-text-muted)', marginTop: 2 }}>{sub}</div>}
      {subRows && subRows.length > 0 && (
        <div style={{ marginTop: 6, borderTop: '1px dashed var(--color-border)', paddingTop: 5 }}>
          {subRows.map((r, i) => (
            <div key={i} style={{ display: 'flex', justifyContent: 'space-between', fontSize: 10.5, padding: '1px 0', color: r.color ?? 'var(--color-text-muted)' }}>
              <span>{r.label}</span><span style={{ fontFamily: 'var(--font-mono, monospace)' }}>{r.value}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// Ziel-Kachel (Mein Ziel): aktiv (mit Slider) oder gedimmt (reine Anzeige).
function GoalTile({ label, value, unit, active, slider }: {
  label: string; value: string; unit: string; active?: boolean; slider?: React.ReactNode
}) {
  return (
    <div style={{ flex: 1, minWidth: 150, padding: 12, borderRadius: 'var(--radius-sm)',
      border: `1px solid ${active ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
      background: active ? 'var(--color-primary-50)' : 'var(--color-surface)', opacity: active ? 1 : 0.85 }}>
      <div style={{ fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)' }}>{label}</div>
      <div style={{ fontSize: 22, fontWeight: 700, marginTop: 2, color: active ? 'var(--color-accent-text)' : 'var(--color-text-primary)' }}>{value}</div>
      <div style={{ fontSize: 10, color: 'var(--color-text-muted)' }}>{unit}</div>
      {slider && <div style={{ marginTop: 6 }}>{slider}</div>}
    </div>
  )
}

// Schwellen-Kachel (byte-treu zur Original-Sektion "Wie viel Umsatz brauchst du wirklich?"): Wert +
// Status (thresholdStatus) + die volle goalBreak-Aufschluesselung (thresholdBreakdown). Klickbar ->
// setzt den geteilten Umsatz-Treiber auf diese Schwelle (jumpTo, byte-treu).
function ThresholdCard({ label, sub, threshMon, U, c, setting, mode, endLabel, isWunsch = false, onJump }: {
  label: string; sub: string; threshMon: number; U: number
  c: BreakevenComputed; setting: BreakevenSetting; mode: 'firma' | 'entnahme'; endLabel: string; isWunsch?: boolean; onJump: () => void
}) {
  const brutto = setting.ust_mode === 'brutto'
  const dispVal = brutto ? bruttoVonNetto(threshMon, setting.ust_satz) : threshMon
  const st = threshMon > 0 ? thresholdStatus(U, threshMon) : null
  const stColor = st?.tone === 'ok' ? 'var(--color-success, #16794a)' : st?.tone === 'near' ? 'var(--color-warning)' : 'var(--color-danger, #C72626)'
  const rows = threshMon > 0 ? thresholdBreakdown(c, setting, threshMon, mode, endLabel, isWunsch) : []
  return (
    <div role="button" tabIndex={0} onClick={onJump}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onJump() } }}
      title="Klick: Umsatz auf diese Schwelle setzen"
      style={{ flex: 1, minWidth: 180, padding: 12, borderRadius: 'var(--radius-sm)', border: '1px solid var(--color-border)', background: 'var(--color-surface)', cursor: 'pointer' }}>
      <div style={{ fontSize: 11, fontWeight: 600, color: 'var(--color-text-primary)' }}>{label}</div>
      <div style={{ fontSize: 10, color: 'var(--color-text-muted)', marginBottom: 6 }}>{sub}</div>
      <div style={{ fontSize: 17, fontWeight: 700, color: 'var(--color-text-primary)' }}>{fmtEur(dispVal)}<span style={{ fontSize: 10, fontWeight: 400, color: 'var(--color-text-muted)' }}> / Mon{brutto ? ' brutto' : ''}</span></div>
      {st && <div style={{ fontSize: 11, fontWeight: 600, marginTop: 4, color: stColor }}>{st.text}</div>}
      {rows.length > 0 && (
        <div style={{ marginTop: 6, borderTop: '1px dashed var(--color-border)', paddingTop: 5 }}>
          {rows.map((r, i) => (
            <div key={i} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 6, fontSize: 10.5, padding: '1px 0',
              color: r.kind === 'total' ? 'var(--color-text-primary)' : 'var(--color-text-muted)', fontWeight: r.kind === 'total' ? 700 : 400 }}>
              <span>{r.label}{r.hint && <span style={{ fontWeight: 400, fontSize: 9.5, opacity: 0.75 }}> ({r.hint})</span>}</span>
              <span style={{ fontFamily: 'var(--font-mono, monospace)', whiteSpace: 'nowrap' }}>{fmtEur(r.value)}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export default function DecisionDashboard({ year, konsvMode, umsOverride, onUmsOverride }: {
  year: YearKey; konsvMode: 'normal' | 'sicher'
  /** Geteilter Umsatz-Treiber (eine Wahrheit mit der Standard-View): null = Wunsch-getrieben
   *  ("Ziel bekannt"), sonst Netto-Monatsumsatz ("Umsatz bekannt"). */
  umsOverride: number | null; onUmsOverride: (v: number | null) => void
}) {
  const firmQ = useFirmCostsQuery()
  const privQ = usePrivCostsQuery()
  const settingQ = useBreakevenSettingQuery()
  const profileQ = useCompanyProfileQuery()
  const update = useUpdateBreakevenSetting()
  const qc = useQueryClient()
  const settingWrites = useIsMutating({ mutationKey: SETTING_MUTATION_KEY })
  const [goalDraft, setGoalDraft] = useState<number | null>(null)
  // D1: Modus (net = Ziel bekannt, ums = Umsatz bekannt). D2: Sparziel/Puffer (lokaler View-State,
  // byte-treu dSparziel) + Umsatz-Treiber im ums-Modus (netto, lokal).
  // dMode ist KEIN eigener Zustand mehr - er wird aus dem geteilten umsOverride abgeleitet
  // (eine Wahrheit, kein Auseinanderlaufen zwischen Standard- und Dashboard-View).
  const [sparziel, setSparziel] = usePersistedState('dSparziel', 500, (v) => typeof v === 'number' && v >= 0 && v <= 3000)
  // goalBaseRef MUSS vor den early returns stehen: ein Hook muss bei JEDEM Render laufen, sonst
  // aendert sich die Hook-Anzahl zwischen Loading-Render (early return) und geladenem Render
  // ("Rendered more hooks than during the previous render", React-Crash der Dashboard-View).
  const goalBaseRef = useRef(0)

  if (firmQ.isError || privQ.isError || settingQ.isError || profileQ.isError) {
    return <div style={{ fontSize: 13, color: 'var(--color-danger, #C72626)' }}>Konnte das Dashboard nicht laden.</div>
  }
  if (!firmQ.data || !privQ.data || !settingQ.data || profileQ.isLoading) {
    return <div style={{ fontSize: 13, color: 'var(--color-text-muted)' }}>Dashboard wird berechnet…</div>
  }

  const setting = settingQ.data
  const firm = firmQ.data.items
  const priv = privQ.data.items
  const goalVal = goalDraft ?? setting.wunsch_mon
  // Slider-Draft LIVE durch die Projektion (byte-treu, nicht erst nach Refetch - Codex D7-P2).
  const effSetting = goalVal !== setting.wunsch_mon ? { ...setting, wunsch_mon: goalVal } : setting
  const c = computeBreakeven(firm, priv, effSetting, profileQ.data?.profile, year)
  const brutto = setting.ust_mode === 'brutto'
  // ums-Modus: der Umsatz-Slider (netto) treibt die Kette; sonst Wunsch-getrieben (u3/12).
  const dMode: 'net' | 'ums' = umsOverride != null ? 'ums' : 'net'
  const umsVal = umsOverride ?? Math.round(c.thresholds.u3 / 12)
  const f = umsOverride != null ? computeFlow(c, effSetting, konsvMode, umsOverride) : computeFlow(c, effSetting, konsvMode)
  const m = setting.marge_pct / 100
  const varK = f.U * (1 - m)
  const pM = c.privMon
  const pkDiff = f.net - pM
  const umsDisp = brutto ? bruttoVonNetto(f.U, setting.ust_satz) : f.U
  const hebesatz = profileQ.data?.profile?.gewst_hebesatz != null ? Number(profileQ.data.profile.gewst_hebesatz) : DEFAULT_HEBESATZ

  // H1 Live-Slider (wie HeroFlow): onChange schreibt wunsch_mon optimistisch in den Cache -> alle
  // Consumer (Kosten-Audit, Empfehlung, Schwellen) folgen dem Goal-Schieber live; Server-PUT erst beim
  // Loslassen. goalBaseRef (oben deklariert, vor den early returns) = Serverstand bei Interaktionsbeginn
  // (Commit-No-op-Basis, B1b-Lehre).
  const startGoal = () => { goalBaseRef.current = setting.wunsch_mon }
  const onGoalChange = (v: number) => { setGoalDraft(v); qc.setQueryData<BreakevenSetting>(SETTING_KEY, (old) => (old ? { ...old, wunsch_mon: v } : old)) }
  const commitGoal = (v: number) => {
    setGoalDraft(null)
    if (settingWrites > 0) return
    if (v !== goalBaseRef.current) update.mutate({ wunsch_mon: v })
    else qc.setQueryData<BreakevenSetting>(SETTING_KEY, (old) => (old ? { ...old, wunsch_mon: goalBaseRef.current } : old))
  }

  const card: React.CSSProperties = { border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', padding: 16, background: 'var(--color-surface)' }
  const cardTitle: React.CSSProperties = { fontSize: 12, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.05em', color: 'var(--color-text-muted)', margin: '0 0 12px' }
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* D1+D2: Mein Ziel - Modus-Umschalter + 3 Ziel-Kacheln */}
      <section style={card}>
        <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8, marginBottom: 10 }}>
          <div>
            <h3 style={{ ...cardTitle, margin: 0 }}>1 · Mein Ziel</h3>
            <div style={{ fontSize: 12, color: 'var(--color-text-muted)', marginTop: 2 }}>
              {dMode === 'ums' ? (brutto ? 'Welchen Brutto-Umsatz planst du?' : 'Welchen Netto-Umsatz planst du?') : 'Was willst du dir monatlich auszahlen?'}
            </div>
          </div>
          <SegmentedToggle
            ariaLabel="Ziel-Modus: Wunschgehalt oder Umsatz" size="sm" value={dMode}
            onChange={(m) => onUmsOverride(m === 'net' ? null : Math.round(c.thresholds.u3 / 12))}
            options={[
              { value: 'net', label: 'Ziel bekannt', title: 'Du kennst dein Wunschgehalt - wir rechnen den nötigen Umsatz' },
              { value: 'ums', label: 'Umsatz bekannt', title: 'Du kennst deinen geplanten Umsatz - wir rechnen, was übrig bleibt' },
            ]}
          />
        </div>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          {dMode === 'net' ? (
            <GoalTile label="Wunsch-Privatentnahme" value={`${f0(goalVal)} €`} unit="€/Mon" active
              slider={
                <Slider min={500} max={15000} step={100} value={goalVal} disabled={settingWrites > 0}
                  aria-label="Wunsch-Privatentnahme"
                  onPointerDown={startGoal} onFocus={startGoal}
                  onChange={(e) => onGoalChange(Number(e.target.value))}
                  onPointerUp={(e) => commitGoal(Number((e.target as HTMLInputElement).value))}
                  onBlur={() => { if (goalDraft != null) commitGoal(goalDraft) }} />
              } />
          ) : (
            <GoalTile label={brutto ? 'Brutto-Umsatz' : 'Netto-Umsatz'} value={`${f0(umsDisp)} €`} unit="€/Mon" active
              slider={
                // Grenzen dynamisch, damit der geteilte umsVal (kann aus Standard/Persistenz auch
                // 0 oder > 80000 sein) IMMER im Bereich liegt - sonst klemmt der Browser den Thumb,
                // waehrend f/Anzeige den echten Wert nutzen (Slider wuerde luegen).
                <Slider min={Math.min(5000, Math.floor(umsVal))} max={Math.max(80000, Math.ceil(umsVal))} step={500} value={umsVal}
                  aria-label="Geplanter Netto-Umsatz"
                  onChange={(e) => onUmsOverride(Number(e.target.value))} />
              } />
          )}
          <GoalTile label="Minimum (Überleben)" value={`${f0(pM)} €`} unit="€/Mon = deine Privatkosten" />
          {dMode === 'net' ? (
            <GoalTile label="Puffer / Sparziel" value={`${f0(sparziel)} €`} unit="€/Mon"
              slider={
                <Slider min={0} max={3000} step={100} value={sparziel}
                  aria-label="Puffer / Sparziel"
                  onChange={(e) => setSparziel(Number(e.target.value))} />
              } />
          ) : (
            <GoalTile label="Resultierender Überschuss" value={fmtEur(f.frei)} unit="€/Mon nach Privatkosten" />
          )}
        </div>
      </section>

      {/* D3+D4: Deine Antwort - Annahmen-Kopf + Antwort-Kacheln mit Subrows */}
      <section style={{ ...card, border: '1px solid var(--color-primary-500)' }}>
        <div style={{ display: 'flex', alignItems: 'baseline', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8, marginBottom: 10 }}>
          <h3 style={{ ...cardTitle, margin: 0, color: 'var(--color-accent-text)' }}>2 · Deine Antwort</h3>
          <span style={{ fontSize: 10.5, color: 'var(--color-text-muted)' }}>
            {f1(setting.marge_pct)} % Marge · {setting.verheiratet ? 'verheiratet' : 'ledig'} · {hebesatz} HB
          </span>
        </div>
        {f.U > 0 ? (
          <>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 10 }}>
              <Tile label={brutto ? 'Benötigter Brutto-Umsatz' : 'Benötigter Netto-Umsatz'} value={fmtEur(umsDisp)} unit="/ Monat" accent />
              <Tile label="Betriebskosten" value={fmtEur(c.firmMon + varK)} unit="/ Monat"
                subRows={[{ label: 'Firma Fixkosten', value: fmtEur(c.firmMon) }, { label: 'Variable Kosten', value: fmtEur(varK) }]} />
              <Tile label="Aufs Rücklagenkonto" value={fmtEur(brutto ? f.rueckM : f.ertM)} unit="/ Monat" tone="amber"
                subRows={brutto
                  ? [{ label: 'USt', value: fmtEur(f.ustRes) }, { label: 'Ertragsteuer', value: fmtEur(f.ertM) }]
                  : [{ label: 'Ertragsteuer', value: fmtEur(f.ertM) }]} />
              <Tile label="Sichere Privatentnahme" value={fmtEur(f.net)} unit="/ Monat" tone="green"
                subRows={[
                  { label: '− Privatkosten', value: fmtEur(pM) },
                  pkDiff >= 0
                    ? { label: '= Freier Puffer', value: fmtEur(pkDiff), color: 'var(--color-success, #16794a)' }
                    : { label: '= Unterdeckung', value: fmtEur(-pkDiff), color: 'var(--color-danger, #C72626)' },
                ]} />
              <Tile label={f.frei < 0 ? 'Unterdeckung' : 'Freier Überschuss'} value={fmtEur(Math.abs(f.frei))} unit="/ Monat" danger={f.frei < 0}
                subRows={[{ label: 'Jährlich', value: fmtEur(f.frei * 12) }]} />
            </div>
            {pkDiff < 0 && (
              <div style={{ fontSize: 11, color: 'var(--color-danger, #C72626)', marginBottom: 8 }}>
                Gehalt reicht nicht für die Privatkosten - Entnahmeziel erhöhen oder Kosten senken.
              </div>
            )}
            <div style={{ fontSize: 12.5, lineHeight: 1.5, color: 'var(--color-text-primary)', background: 'var(--color-bg, var(--color-surface))', borderRadius: 'var(--radius-sm)', padding: '9px 11px', border: '1px solid var(--color-border)' }}>
              Bei <b>{fmtEur(umsDisp)}/Mon</b> {brutto ? 'Brutto-' : 'Netto-'}Umsatz legst du sofort <b>{fmtEur(brutto ? f.rueckM : f.ertM)}</b> aufs Rücklagenkonto, überweist dir <b style={{ color: 'var(--color-accent-text)' }}>{fmtEur(f.net)}</b> als Privatentnahme -{' '}
              {f.frei >= 0
                ? <>nach Fixkosten bleiben <b>{fmtEur(f.frei)}</b> frei.</>
                : <>deine Privatkosten übersteigen das Gehalt um <b style={{ color: 'var(--color-danger, #C72626)' }}>{fmtEur(-f.frei)}</b>.</>}
            </div>
          </>
        ) : (
          <div style={{ fontSize: 13, color: 'var(--color-text-muted)' }}>Gib dein Ziel ein (Abschnitt 1) - dann erscheinen hier alle Werte.</div>
        )}
      </section>

      {/* 3 · Wie viel Umsatz brauchst du wirklich? (byte-treu: Original-Labels + goalBreak + klickbar -> jumpTo) */}
      <section style={card}>
        <h3 style={cardTitle}>3 · Wie viel Umsatz brauchst du wirklich?</h3>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <ThresholdCard label="Damit die Firma sich trägt" sub="Firmenkosten gedeckt" threshMon={c.thresholds.u1 / 12} U={f.U} c={c} setting={effSetting} mode="firma" endLabel="" onJump={() => onUmsOverride(Math.round(c.thresholds.u1 / 12))} />
          <ThresholdCard label="Damit du davon leben kannst" sub="Entnahme = Privatkosten" threshMon={c.thresholds.u2 / 12} U={f.U} c={c} setting={effSetting} mode="entnahme" endLabel="Entnahme" onJump={() => onUmsOverride(Math.round(c.thresholds.u2 / 12))} />
          <ThresholdCard label={`Damit du dir ${fmtEur(goalVal)} auszahlst`} sub="Entnahme = Wunschgehalt" threshMon={c.thresholds.u3 / 12} U={f.U} c={c} setting={effSetting} mode="entnahme" endLabel="Entnahme" isWunsch onJump={() => onUmsOverride(Math.round(c.thresholds.u3 / 12))} />
        </div>
        <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginTop: 10, lineHeight: 1.5 }}>
          Schwellen ändern sich bei: Deckungsmarge ({setting.marge_pct} %) · Firmenkosten ({fmtEur(c.firmMon)}/Mon) · Privatkosten ({fmtEur(pM)}/Mon) · Steuerparametern. Kachel 3 folgt zusätzlich dem Entnahme-Ziel.
        </div>
      </section>

      {/* Empfehlung & Analyse (Hebel-Band + SteuerTipps-Berater + Videos) lebt jetzt im gemeinsamen
          Wizard-Schritt 3 (index.tsx, rendert HebelPanel fuer beide Views) - nicht mehr dashboard-intern.
          Der dort geladene HebelPanel liest dieselbe Query (mit optimistischem Goal-Cache) -> folgt dem
          Live-Goal-Slider hier ohne separates effSetting-Durchreichen. Kosten-Audit-Ueberblick ebenso
          geteilt in index.tsx (A6b, KostenAuditOverview). */}
    </div>
  )
}

