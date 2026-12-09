import { useState, useRef } from 'react'
import { useIsMutating, useQueryClient } from '@tanstack/react-query'
import {
  useFirmCostsQuery, usePrivCostsQuery, useBreakevenSettingQuery, useUpdateBreakevenSetting,
  SETTING_MUTATION_KEY, SETTING_KEY, type BreakevenSetting,
} from '@/lib/api/breakeven'
import { useCompanyProfileQuery } from '@/lib/api/companyProfile'
import { bruttoVonNetto, calcErtragSteuer, type YearKey } from '@/lib/breakeven/engine'
import { computeBreakeven, computeFlow } from './breakevenView'
import { parseNum } from './rowEditor'
import MargeRechner from './MargeRechner'
import HoverButton from './HoverButton'
import { Slider } from '@/components/ui/Slider'

// Geldfluss (byte-treu renderCalc + Layout C): 2-Spalten - LINKS vertikaler Wasserfall
// (Umsatz -> -Wareneinsatz -> -Fixkosten Firma -> Gewinn -> -Steuern -> Entnahme -> -Fixkosten
// Privat -> Sparquote) mit Umsatz- + Entnahme-Slider + Gesamtkosten-Zeile + Deckungsmarge-Regler;
// RECHTS "Steuern & Rücklage" (Ertragsteuer mit ESt/GewSt/Soli-Aufschluesselung + Aufs
// Rücklagenkonto). Darunter das Ein-Satz-Fazit. Reine Projektion ueber lib/breakeven.

const fmtEur = (n: number) => (Number.isFinite(n) ? Math.round(n).toLocaleString('de-DE') + ' €' : '-')
const f1 = (n: number) => n.toLocaleString('de-DE', { minimumFractionDigits: 1, maximumFractionDigits: 1 })

type FlowKindLocal = 'umsatz' | 'minus' | 'gewinn' | 'loss' | 'entnahme' | 'result'

// Zeilen-Styling im Wasserfall (byte-treu zu den layout-c .hfstep-Regeln).
function rowStyle(kind: FlowKindLocal, spCls: 'pos' | 'amber' | 'neg' | ''): React.CSSProperties {
  const base: React.CSSProperties = {
    display: 'grid', gridTemplateColumns: '1fr auto', alignItems: 'center', columnGap: 10,
    padding: '6px 12px', borderBottom: '1px solid var(--color-border)', fontSize: 13,
  }
  if (kind === 'gewinn') return { ...base, background: 'var(--color-surface-muted, var(--color-bg, transparent))', fontWeight: 700 }
  if (kind === 'entnahme') return { ...base, background: 'var(--color-primary-50)', borderTop: '1px solid var(--color-primary-500)' }
  if (kind === 'result') {
    const bg = spCls === 'pos' ? 'color-mix(in srgb, var(--color-success, #16794a) 10%, transparent)'
      : spCls === 'amber' ? 'color-mix(in srgb, var(--color-warning) 12%, transparent)'
        : 'color-mix(in srgb, var(--color-danger, #C72626) 9%, transparent)'
    return { ...base, background: bg, fontWeight: 700, borderBottom: 'none' }
  }
  return base
}
function valColor(kind: FlowKindLocal, spCls: 'pos' | 'amber' | 'neg' | ''): string {
  if (kind === 'minus' || kind === 'loss') return 'var(--color-danger, #C72626)'
  if (kind === 'entnahme') return 'var(--color-accent-text)'
  if (kind === 'result') return spCls === 'pos' ? 'var(--color-success, #16794a)' : spCls === 'amber' ? 'var(--color-warning)' : 'var(--color-danger, #C72626)'
  return 'var(--color-text-primary)'
}
const lbl: React.CSSProperties = { color: 'var(--color-text-muted)', fontSize: 12 }
const driverInput: React.CSSProperties = {
  width: 76, textAlign: 'right', fontSize: 14, fontWeight: 700, fontFamily: 'var(--font-mono, monospace)',
  border: '1px solid var(--color-primary-500)', borderRadius: 'var(--radius-sm)', padding: '2px 4px',
  background: 'var(--color-surface)', color: 'var(--color-accent-text)',
}
// Betrags-Zelle: kompaktes Eingabefeld + nachgestelltes €-Zeichen, rechtsbuendig (justifySelf:end).
// So steht das € auf derselben vertikalen Linie wie das € der statischen Zeilen (fmtEur, ebenfalls
// rechtsbuendig) - alle Zahlen rechts auf einer Linie.
const amtCell: React.CSSProperties = { display: 'inline-flex', alignItems: 'baseline', gap: 5, justifySelf: 'end' }
const eurUnit: React.CSSProperties = { fontSize: 13, fontWeight: 700, fontFamily: 'var(--font-mono, monospace)', color: 'var(--color-accent-text)' }
const slider: React.CSSProperties = { gridColumn: '1 / -1', width: '100%', margin: '4px 0 0', accentColor: 'var(--color-primary-500)', cursor: 'pointer' }
const card: React.CSSProperties = { border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', background: 'var(--color-surface)', overflow: 'hidden' }
const tile: React.CSSProperties = { display: 'grid', gridTemplateColumns: '1fr auto', alignItems: 'baseline', columnGap: 8, padding: '8px 12px', borderBottom: '1px solid var(--color-border)' }

export default function HeroFlow({ year, konsvMode, umsOverride, onUmsOverride, onOpenFixkosten }: {
  year: YearKey; konsvMode: 'normal' | 'sicher'
  umsOverride: number | null; onUmsOverride: (v: number | null) => void
  /** B6: Deep-Link -> oeffnet das Fixkosten-Akkordeon im jeweiligen Tab (von den Fixkosten-Schritten). */
  onOpenFixkosten?: (tab: 'firm' | 'priv') => void
}) {
  const firmQ = useFirmCostsQuery()
  const privQ = usePrivCostsQuery()
  const settingQ = useBreakevenSettingQuery()
  const profileQ = useCompanyProfileQuery()
  const update = useUpdateBreakevenSetting()
  const qc = useQueryClient()
  const settingWrites = useIsMutating({ mutationKey: SETTING_MUTATION_KEY })
  const [entnahmeDraft, setEntnahmeDraft] = useState<string | null>(null)
  // Aufgabe 5: Sparbetrag (€) ist eine zweite editierbare Sicht auf dieselbe Stellgroesse wunsch_mon
  // (Entnahme = Privatkosten + Sparbetrag). KEIN neuer persistierter Wert - der Sparbetrag-Draft wird
  // ueber den festen Anker privMon in wunsch_mon umgerechnet (keine zweite Wahrheit, keine Ueber-Bestimmung).
  const [sparDraft, setSparDraft] = useState<string | null>(null)
  const sparBaseRef = useRef(0)
  const [margeDraft, setMargeDraft] = useState<number | null>(null)
  // H1 Live-Slider: bei Focus/Pointer-Down den server-bestaetigten Wert festhalten - Vergleichsbasis
  // fuer den Commit-No-op, da onChange den setting-Cache optimistisch ueberschreibt (sonst saehe der
  // Commit die Aenderung als "unveraendert" und persistierte nie - B1b-Lehre).
  const wunschBaseRef = useRef(0)
  const margeBaseRef = useRef(0)
  // H1: optimistischer Cache-Write eines Settings-Feldes -> ALLE Consumer (Schwellen/Dashboard/Kosten-
  // Audit/Geldfluss) folgen dem Schieber LIVE waehrend des Ziehens, nicht erst beim Loslassen.
  const liveSetting = (patch: Partial<BreakevenSetting>) =>
    qc.setQueryData<BreakevenSetting>(SETTING_KEY, (old) => (old ? { ...old, ...patch } : old))
  // X3: Info-Popup "Deckungsbeitrag vs. Deckungsmarge". X4: Marge-Mini-Rechner (aufklappbar).
  const [margeInfo, setMargeInfo] = useState(false)
  const [margeCalc, setMargeCalc] = useState(false)

  if (firmQ.isError || privQ.isError || settingQ.isError || profileQ.isError) {
    return <div style={{ fontSize: 13, color: 'var(--color-danger, #C72626)' }}>Konnte die Geldfluss-Kette nicht laden.</div>
  }
  if (!firmQ.data || !privQ.data || !settingQ.data || profileQ.isLoading) {
    return <div style={{ fontSize: 13, color: 'var(--color-text-muted)' }}>Geldfluss wird berechnet…</div>
  }

  const setting = settingQ.data
  const margeVal = margeDraft ?? setting.marge_pct
  const effSetting = margeDraft != null && margeDraft !== setting.marge_pct ? { ...setting, marge_pct: margeDraft } : setting
  const c = computeBreakeven(firmQ.data.items, privQ.data.items, effSetting, profileQ.data?.profile, year)
  const f = computeFlow(c, effSetting, konsvMode, umsOverride ?? undefined)
  const brutto = setting.ust_mode === 'brutto'
  const ustFaktor = 1 + setting.ust_satz / 100

  // Steuer-Aufschluesselung (byte-treu renderCalc): GewSt fix, ESt/Soli/KiSt proportional auf ertM.
  const tx = calcErtragSteuer(Math.max(0, f.gew * 12), c.params)
  const gewstM = tx.gewSt / 12
  const restM = Math.max(0, f.ertM - gewstM)
  const nrmRest = tx.est + tx.soli + tx.kiSt
  const estM = nrmRest > 0 ? restM * (tx.est / nrmRest) : restM
  const soliM = nrmRest > 0 ? restM * (tx.soli / nrmRest) : 0
  const kistM = nrmRest > 0 ? restM * (tx.kiSt / nrmRest) : 0
  const ertPct = f.gew > 0 ? Math.round((f.ertM / f.gew) * 100) : 0

  const spCls: 'pos' | 'amber' | 'neg' | '' = f.frei < 0 ? 'neg' : f.sparPct >= 50 ? 'pos' : f.sparPct >= 25 ? 'amber' : 'neg'
  const umsDisp = brutto ? bruttoVonNetto(f.U, setting.ust_satz) : f.U

  const commitEntnahme = () => {
    if (entnahmeDraft == null) return
    const v = parseNum(entnahmeDraft)
    setEntnahmeDraft(null)
    if (settingWrites > 0) return
    onUmsOverride(null) // Entnahme treibt -> Umsatz-Override loeschen
    // Vergleich gegen den bei Interaktionsbeginn erfassten Serverstand (Cache ist optimistisch).
    if (v !== wunschBaseRef.current) update.mutate({ wunsch_mon: v })
    else liveSetting({ wunsch_mon: wunschBaseRef.current }) // No-op -> optimistischen Stand zuruecksetzen
  }
  const commitMarge = (v: number) => {
    setMargeDraft(null)
    if (settingWrites > 0) return
    if (v !== margeBaseRef.current) update.mutate({ marge_pct: v })
    else liveSetting({ marge_pct: margeBaseRef.current }) // No-op -> optimistischen Stand zuruecksetzen
  }

  // H1 Live-Handler: Interaktionsbeginn (Focus/Pointer-Down) haelt den Serverstand als No-op-Basis;
  // onChange setzt den Draft (Zahl ueber dem Schieber) UND schreibt das Feld optimistisch in den
  // setting-Cache -> alle Consumer folgen live. Server-PUT erst beim Loslassen/Blur (commit*).
  const startEntnahme = () => { wunschBaseRef.current = setting.wunsch_mon }
  const onEntnahmeChange = (raw: string) => {
    setEntnahmeDraft(raw)
    onUmsOverride(null)
    const t = raw.trim().replace(',', '.')
    if (t !== '' && Number.isFinite(Number(t))) liveSetting({ wunsch_mon: parseNum(raw) })
  }
  const startMarge = () => { margeBaseRef.current = setting.marge_pct }
  const onMargeChange = (v: number) => { setMargeDraft(v); liveSetting({ marge_pct: v }) }

  // Aufgabe 5: Sparbetrag editieren -> wunsch_mon = Privatkosten (Anker) + Sparbetrag, und der
  // Umsatz-Override wird geloescht (Entnahme/Sparen treibt jetzt die Kette, byte-treu zum Entnahme-
  // Pfad). Sparbetrag wird auf >= 0 geklemmt (negativ sparen ist sinnlos; Unterdeckung steuert man
  // ueber die Entnahme). Spiegelt exakt commitEntnahme/onEntnahmeChange - eine Stellgroesse, drei Sichten.
  const pM = c.privMon
  const startSpar = () => { sparBaseRef.current = setting.wunsch_mon }
  const onSparChange = (raw: string) => {
    setSparDraft(raw)
    onUmsOverride(null)
    const t = raw.trim().replace(',', '.')
    if (t !== '' && Number.isFinite(Number(t))) liveSetting({ wunsch_mon: pM + Math.max(0, parseNum(raw)) })
  }
  const commitSpar = () => {
    if (sparDraft == null) return
    const s = Math.max(0, parseNum(sparDraft))
    setSparDraft(null)
    if (settingWrites > 0) return
    onUmsOverride(null)
    const target = pM + s
    if (target !== sparBaseRef.current) update.mutate({ wunsch_mon: target })
    else liveSetting({ wunsch_mon: sparBaseRef.current }) // No-op -> optimistischen Stand zuruecksetzen
  }

  return (
    <>
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(300px, 1fr))', gap: 14 }}>
      {/* LINKS: Geldfluss-Wasserfall + Gesamtkosten + Marge */}
      <div>
        <div style={card}>
          {f.steps.map((s, i) => {
            const kind = s.kind as FlowKindLocal
            const isUms = kind === 'umsatz'
            const isEntn = kind === 'entnahme'
            // Aufgabe 5: die Schluss-Zeile (Sparquote/Unterdeckung) wird zum editierbaren Sparbetrag-Feld.
            const isSpar = kind === 'result'
            // B6: Deep-Link-Tab fuer die Fixkosten-Schritte (Firma/Privat) -> Akkordeon oeffnen + hinscrollen.
            const fixTab: 'firm' | 'priv' | null = s.label.includes('Fixkosten Firma') ? 'firm' : s.label.includes('Fixkosten Privat') ? 'priv' : null
            // Bug-Fix: Key MUSS stabil sein. Das Result-Label ist "Sparquote X %" und aendert sich beim
            // Ziehen des Sparen-Schiebers (der in DIESER Zeile sitzt) - mit label-basiertem Key remountet
            // React die Zeile samt <input> pro Tick und killt die native Drag-Erfassung. kind+Index ist
            // positionsstabil (Reihenfolge der Kette aendert sich waehrend eines Drags nicht).
            return (
              <div key={s.kind + i} style={rowStyle(kind, spCls)}>
                {/* GEWINN/ENTNAHME/SPARQUOTE in GROSSSCHRIFT (byte-treu .hfstep.mid/.gewinn/.result). */}
                <span style={{
                  display: 'inline-flex', alignItems: 'center', gap: 6,
                  ...(kind === 'gewinn' || isEntn || kind === 'result'
                    ? { fontSize: 12, fontWeight: 700, color: 'var(--color-text-primary)', textTransform: 'uppercase', letterSpacing: '0.04em' } as React.CSSProperties
                    : lbl),
                }}>
                  {isSpar ? 'Sparen' : s.label}
                  {fixTab && onOpenFixkosten && (
                    <button type="button" onClick={() => onOpenFixkosten(fixTab)}
                      title={`${fixTab === 'firm' ? 'Firmen' : 'Privat'}-Fixkosten öffnen und bearbeiten`}
                      aria-label={`${fixTab === 'firm' ? 'Firmen' : 'Privat'}-Fixkosten bearbeiten`}
                      style={{ cursor: 'pointer', fontSize: 10, fontWeight: 600, lineHeight: 1.4, padding: '1px 6px', borderRadius: 4, border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-accent-text)' }}>Edit</button>
                  )}
                </span>
                {isEntn ? (
                  <span style={amtCell}>
                    <input type="number" min={0} step={250} aria-label="Entnahme / Monat" disabled={settingWrites > 0}
                      value={entnahmeDraft ?? String(Math.round(f.net))} style={driverInput}
                      onFocus={startEntnahme} onChange={(e) => onEntnahmeChange(e.target.value)} onBlur={commitEntnahme} />
                    <span style={eurUnit}>€</span>
                  </span>
                ) : isUms ? (
                  // Umsatz-Treiber: editierbares Input (byte-treu setUmsDrive) -> setzt umsOverride (net).
                  <span style={amtCell}>
                    <input type="number" min={0} step={100} aria-label="Umsatz / Monat"
                      value={Math.round(umsDisp)} style={driverInput}
                      onChange={(e) => { const disp = Number(e.target.value); onUmsOverride(Number.isFinite(disp) ? (brutto ? disp / ustFaktor : disp) : null) }} />
                    <span style={eurUnit}>€</span>
                  </span>
                ) : isSpar ? (
                  // Sparbetrag (€) editierbar, ganz rechts. Davor die Sparquote (%) als Erklaerung
                  // (nur Anzeige). Betragsfeld + € rechtsbuendig -> alle Zahlen auf einer Linie.
                  <span style={amtCell}>
                    {f.frei >= 0 && <span style={{ fontSize: 11, fontWeight: 400, color: 'var(--color-text-muted)', whiteSpace: 'nowrap', textTransform: 'none', letterSpacing: 0 }}>Sparquote {f.sparPct} %</span>}
                    <input type="number" min={0} step={50} aria-label="Sparbetrag / Monat" disabled={settingWrites > 0}
                      value={sparDraft ?? String(Math.max(0, Math.round(f.frei)))} style={driverInput}
                      onFocus={startSpar} onChange={(e) => onSparChange(e.target.value)} onBlur={commitSpar} />
                    <span style={eurUnit}>€</span>
                  </span>
                ) : (
                  <span style={{ fontWeight: 700, fontFamily: 'var(--font-mono, monospace)', color: valColor(kind, spCls), whiteSpace: 'nowrap', justifySelf: 'end' }}>
                    {kind === 'minus' ? '− ' : ''}{fmtEur(s.value)}
                  </span>
                )}
                {isUms && (
                  <Slider min={0} max={Math.max(90000, Math.ceil(umsDisp / 5000) * 5000)} step={100}
                    value={Math.round(umsDisp)} aria-label="Umsatz-Slider" style={slider}
                    onChange={(e) => { const disp = Number(e.target.value); onUmsOverride(brutto ? disp / ustFaktor : disp) }} />
                )}
                {isEntn && (
                  <Slider min={0} max={Math.max(20000, Math.ceil(f.net / 2500) * 2500)} step={250}
                    value={entnahmeDraft != null ? Number(entnahmeDraft) : Math.max(0, Math.round(f.net))} aria-label="Entnahme-Slider" disabled={settingWrites > 0} style={slider}
                    onPointerDown={startEntnahme} onFocus={startEntnahme} onChange={(e) => onEntnahmeChange(e.target.value)} onPointerUp={commitEntnahme} onBlur={commitEntnahme} />
                )}
                {isSpar && (
                  // Bug-Fix: max MUSS im normalen Bereich stabil bleiben. f.frei ist der Wert, den DIESER
                  // Schieber treibt (frei = Sparbetrag) - haengt max daran mit niedrigem Floor, springt max
                  // pro Tick in Stufen mit, der Thumb (= value/max) huepft und kaempft gegen den Mauszeiger.
                  // Hoher Floor (10000) entkoppelt max vom gezogenen Wert -> Thumb folgt sauber (wie der
                  // Entnahme-Schieber mit Floor 20000). Wachstum erst oberhalb des Floors, byte-treu Muster.
                  <Slider min={0} max={Math.max(10000, Math.ceil(Math.max(0, f.frei) / 2500) * 2500)} step={50}
                    value={sparDraft != null ? Math.max(0, Number(sparDraft)) : Math.max(0, Math.round(f.frei))} aria-label="Sparbetrag-Slider" disabled={settingWrites > 0} style={slider}
                    onPointerDown={startSpar} onFocus={startSpar} onChange={(e) => onSparChange(e.target.value)} onPointerUp={commitSpar} onBlur={commitSpar} />
                )}
                {isSpar && f.frei < 0 && (
                  <span style={{ gridColumn: '1 / -1', fontSize: 10.5, fontWeight: 400, textTransform: 'none', letterSpacing: 0, color: 'var(--color-danger, #C72626)', marginTop: 2 }}>
                    Deine Privatkosten übersteigen das Gehalt um {fmtEur(-f.frei)} - zum Sparen bleibt nichts.
                  </span>
                )}
              </div>
            )
          })}
        </div>
        <div style={{ fontSize: 12, color: 'var(--color-text-muted)', margin: '8px 2px 0' }}>
          Gesamtkosten Firma + Privat: <b style={{ color: 'var(--color-text-primary)' }}>{fmtEur(c.firmMon + c.privMon)}</b> / Mon · {fmtEur((c.firmMon + c.privMon) * 12)} / Jahr
        </div>
        {/* Deckungsmarge-Regler */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 10, flexWrap: 'wrap' }}>
          <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--color-text-primary)', display: 'inline-flex', alignItems: 'center', gap: 4 }}>
            Deckungsmarge
            <button type="button" onClick={() => setMargeInfo(true)} aria-label="Was ist der Unterschied zwischen Deckungsbeitrag und Deckungsmarge?"
              title="Deckungsbeitrag vs. Deckungsmarge"
              style={{ border: 'none', background: 'none', cursor: 'pointer', color: 'var(--color-text-muted)', fontSize: 12, padding: 0, lineHeight: 1 }}>ⓘ</button>
          </span>
          <Slider min={5} max={100} step={0.5} value={margeVal} disabled={settingWrites > 0} onPointerDown={startMarge} onFocus={startMarge}
            aria-label="Deckungsmarge" style={{ flex: '1 1 120px', cursor: 'pointer' }}
            onChange={(e) => onMargeChange(Number(e.target.value))} onPointerUp={(e) => commitMarge(Number((e.target as HTMLInputElement).value))} onBlur={() => { if (margeDraft != null) commitMarge(margeDraft) }} />
          <b style={{ fontSize: 13, color: 'var(--color-accent-text)' }}>{f1(margeVal)} %</b>
          <span style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>· {f1(100 - margeVal)} % variabel</span>
          {/* X4: Marge-Mini-Rechner klappt unter dem Regler auf (byte-treu margeCalcToggle). */}
          <HoverButton type="button" onClick={() => setMargeCalc((v) => !v)} aria-expanded={margeCalc}
            title="Deckungsmarge aus Verkaufspreis + Wareneinsatz berechnen"
            style={{ fontSize: 12, fontWeight: 600, padding: '5px 14px', borderRadius: 'var(--radius-sm)', cursor: 'pointer',
              border: '1px solid var(--color-primary-500)',
              background: margeCalc ? 'var(--color-primary-500)' : 'var(--color-primary-50)',
              color: margeCalc ? 'var(--color-cta-fg)' : 'var(--color-accent-text)' }}
            hoverStyle={{ border: '1px solid var(--color-primary-500)', background: 'var(--color-primary-500)', color: 'var(--color-cta-fg)' }}>
            {margeCalc ? 'schließen' : 'berechnen'}
          </HoverButton>
        </div>
        {margeCalc && <MargeRechner ustSatz={setting.ust_satz} ustMode={setting.ust_mode === 'brutto' ? 'brutto' : 'netto'} />}
      </div>

      {/* RECHTS: Steuern & Rücklage */}
      <div>
        <div style={{ fontSize: 11, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.06em', color: 'var(--color-text-muted)', margin: '0 0 6px' }}>Steuern & Rücklage</div>
        <div style={card}>
          {brutto && (
            <div style={tile}>
              <span style={lbl}>Umsatzsteuer</span>
              <span style={{ fontWeight: 800, fontFamily: 'var(--font-mono, monospace)' }}>{fmtEur(f.ustRes)}</span>
              <span style={{ gridColumn: '1 / -1', fontSize: 10, color: 'var(--color-text-muted)' }}>
                {f1(setting.ust_satz)} % vom Umsatz
                {f.vstM > 0 && <span style={{ color: 'var(--color-success, #16794a)' }}> − {fmtEur(f.vstM)} VSt</span>}
              </span>
            </div>
          )}
          <div style={tile}>
            <span style={lbl}>Ertragsteuer</span>
            <span style={{ fontWeight: 800, fontFamily: 'var(--font-mono, monospace)', color: konsvMode === 'sicher' ? 'var(--color-warning)' : 'var(--color-text-primary)' }}>{fmtEur(f.ertM)}</span>
            <span style={{ gridColumn: '1 / -1', fontSize: 10, color: 'var(--color-text-muted)' }}>{ertPct} % vom Gewinn</span>
            <span style={{ gridColumn: '1 / -1', fontSize: 10, color: 'var(--color-text-muted)', marginTop: 2, fontFamily: 'var(--font-mono, monospace)' }}>
              ESt {fmtEur(estM)} · GewSt {fmtEur(gewstM)} · Soli {fmtEur(soliM)}{kistM > 0 ? ` · KiSt ${fmtEur(kistM)}` : ''}
            </span>
          </div>
          <div style={{ ...tile, background: 'var(--color-primary-50)', borderBottom: 'none' }}>
            <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-accent-text)' }}>Aufs Rücklagenkonto</span>
            <span style={{ fontWeight: 800, fontFamily: 'var(--font-mono, monospace)', color: 'var(--color-accent-text)' }}>{fmtEur(f.rueckDisp)}</span>
            <span style={{ gridColumn: '1 / -1', fontSize: 10, color: 'var(--color-text-muted)' }}>~{f.U > 0 ? Math.round((f.rueckDisp / f.U) * 100) : 0} % vom Umsatz</span>
          </div>
        </div>
      </div>

      {/* Ein-Satz-Fazit (volle Breite) */}
      <div style={{ gridColumn: '1 / -1', fontSize: 12.5, lineHeight: 1.5, color: 'var(--color-text-primary)', background: 'var(--color-bg, var(--color-surface))', borderRadius: 'var(--radius-sm)', padding: '9px 11px', border: '1px solid var(--color-border)' }}>
        Bei <b>{fmtEur(umsDisp)}/Mon</b> Umsatz{brutto ? ' (brutto)' : ''} musst du <b>{fmtEur(f.rueckDisp)}/Mon</b> für die Steuern zurücklegen und kannst dir <b style={{ color: 'var(--color-accent-text)' }}>{fmtEur(f.net)}</b> als Gehalt auszahlen,{' '}
        {f.frei >= 0
          ? <>wovon mit deinen Fixkosten <b>{fmtEur(f.frei)}</b> zum Sparen bleiben.</>
          : <>allerdings übersteigen deine Privatkosten das Gehalt um <b style={{ color: 'var(--color-danger, #C72626)' }}>{fmtEur(-f.frei)}</b>.</>}
      </div>
    </div>

    {/* X3: Deckungsbeitrag-vs-Deckungsmarge-Popup (byte-treu margeInfoOvl). */}
    {margeInfo && (
      <div role="dialog" aria-label="Deckungsbeitrag vs. Deckungsmarge" onClick={() => setMargeInfo(false)}
        style={{ position: 'fixed', inset: 0, background: 'var(--color-overlay-scrim)', display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 1000, padding: 20 }}>
        <div onClick={(e) => e.stopPropagation()}
          style={{ background: 'var(--color-surface)', color: 'var(--color-text-primary)', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', maxWidth: 460, width: '100%', maxHeight: '82vh', overflow: 'auto', padding: 20, boxShadow: '0 8px 32px rgba(0,0,0,0.18)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
            <h3 style={{ margin: 0, fontSize: 15, fontWeight: 700 }}>Deckungsbeitrag vs. Deckungsmarge</h3>
            <button type="button" onClick={() => setMargeInfo(false)} aria-label="Schließen"
              style={{ border: 'none', background: 'none', cursor: 'pointer', fontSize: 18, color: 'var(--color-text-muted)' }}>✕</button>
          </div>
          <div style={{ fontSize: 13, lineHeight: 1.5 }}>
            <p style={{ margin: '0 0 4px' }}><b>Deckungsbeitrag (DB)</b></p>
            <p style={{ margin: '0 0 10px', color: 'var(--color-text-muted)' }}>Der <b>Euro-Betrag</b>, der nach den variablen Kosten übrig bleibt. Pro verkauftem Stück.</p>
            <p style={{ margin: '0 0 4px' }}><b>Deckungsmarge (DM)</b></p>
            <p style={{ margin: '0 0 10px', color: 'var(--color-text-muted)' }}>Der gleiche Betrag als <b>Prozentsatz</b> des Netto-Umsatzes. Den Slider hier einstellen.</p>
            <div style={{ background: 'var(--color-surface-muted, var(--color-bg, var(--color-surface)))', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-sm)', padding: 10, fontFamily: 'var(--font-mono, monospace)', fontSize: 12, lineHeight: 1.6 }}>
              <div>Brutto-VK&nbsp;&nbsp;8.100 €</div>
              <div>÷ 1,19 (USt)&nbsp;&nbsp;6.807 € netto</div>
              <div>– Wareneinsatz&nbsp;&nbsp;– 2.000 €</div>
              <div style={{ fontWeight: 700 }}>= Deckungsbeitrag&nbsp;&nbsp;4.807 € / Stück</div>
              <div style={{ fontWeight: 700 }}>= Deckungsmarge&nbsp;&nbsp;4.807 ÷ 6.807 = <b style={{ color: 'var(--color-accent-text)' }}>70,6 %</b></div>
            </div>
            <p style={{ margin: '10px 0 0', fontSize: 11, color: 'var(--color-text-muted)' }}>Fixkosten (Anthropic, HubSpot etc.) gehören <b>nicht</b> in die Deckungsmarge - die sind bereits in der Kostenbasis.</p>
          </div>
        </div>
      </div>
    )}
    </>
  )
}
