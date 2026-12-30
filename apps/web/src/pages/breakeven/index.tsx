import { useState, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { ArrowRight, ChevronDown, Upload, GraduationCap, ClipboardList, Target, BookOpen } from 'lucide-react'
import { PageContainer } from '@/components/layout/PageContainer'
import { useFirmCostsQuery, usePrivCostsQuery, useBreakevenSettingQuery, useFirmImportLastQuery, usePrivImportLastQuery } from '@/lib/api/breakeven'
import CostImportDialog from './CostImportDialog'
import { kvMon, type YearKey } from '@/lib/breakeven/engine'
import { isValidJumpPct } from '@/lib/breakeven/costJumps'
import { usePersistedState } from './usePersistedState'
import Schwellen from './Schwellen'
import ExportBar from './ExportBar'
import ParameterPanel from './ParameterPanel'
import HebelPanel from './HebelPanel'
import { SteuerTippsPlayer } from './SteuerTippsPlayer'
import FirmCostList from './FirmCostList'
import PrivCostList from './PrivCostList'
import HeroFlow from './HeroFlow'
import DecisionDashboard from './DecisionDashboard'
import KostenAuditOverview from './KostenAuditOverview'
import { SegmentedToggle } from './SegmentedToggle'
import { useBreakevenSeed, useBreakevenAuditSync } from './useBreakevenSeed'
import { useAppStore } from '@/app/store/appStore'
import { tarifFuer } from '@/lib/tax/estimate2026'

type View = 'standard' | 'dashboard'

// Standard | Entscheidungs-Dashboard ist jetzt ein SegmentedToggle (Schieber) statt zweier Buttons.

const YEARS: YearKey[] = ['24', '25', '26']

const YEAR_STYLE = (active: boolean): React.CSSProperties => ({
  padding: '4px 12px', fontSize: 12, fontWeight: active ? 600 : 400,
  borderRadius: 'var(--radius-sm)', cursor: 'pointer',
  border: `1px solid ${active ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
  background: active ? 'var(--color-primary-500)' : 'var(--color-surface)',
  color: active ? 'var(--color-cta-fg)' : 'var(--color-text-primary)',
})

export default function Page() {
  // Abonniert das Jahr, damit die Seite nach einem Tarifwechsel (AppShell) neu rechnet.
  const tarif = tarifFuer(useAppStore(s => s.selectedYear))
  // View-Praeferenzen persistiert (usePersistedState/localStorage) -> ueberleben Reload. Jeder Wert
  // mit Guard gegen STALE/ungueltige gespeicherte Werte (sonst Default).
  const [view, setView] = usePersistedState<View>('view', 'standard', (v) => v === 'standard' || v === 'dashboard')
  // Aktives Planjahr - Default aktuelles Jahr 2026. Treibt die Schwellen-Berechnung.
  const [year, setYear] = usePersistedState<YearKey>('year', '26', (v) => v === '24' || v === '25' || v === '26')
  // Ertragsteuer-Modus fuer den Geldfluss (normal = effektiv / sicher = 42 % flat).
  const [konsvMode, setKonsvMode] = usePersistedState<'normal' | 'sicher'>('konsvMode', 'normal', (v) => v === 'normal' || v === 'sicher')
  // Kosten-Audit-Tab (byte-treu setCostTab): Firma | Privat in EINEM Container.
  const [costTab, setCostTab] = usePersistedState<'firm' | 'priv'>('costTab', 'firm', (v) => v === 'firm' || v === 'priv')
  // Fixkosten-Ansicht: Bearbeiten (editierbare Listen) | Ueberblick (read-only Gruppierung). Ersetzt die
  // fruehere doppelte <details>-Schachtelung (Fixkosten-Akkordeon + separates Kosten-Audit) durch EINEN
  // Schalter in EINEM Container - dieselben Daten, zwei Sichten (Ansichtsreihenfolge).
  const [costView, setCostView] = usePersistedState<'edit' | 'over'>('costView', 'edit', (v) => v === 'edit' || v === 'over')
  // Kostensprung-Schwelle (F1): hier GELIFTET zur EINEN Wahrheit -> der FirmCostList-Slider UND der
  // Export (ExportBar) bekommen exakt diesen Wert per Prop (kein localStorage-Seitenkanal). So deckt
  // sich der gedruckte Schwellen-Wert immer mit dem Slider, auch wenn localStorage blockiert ist.
  const [jumpPct, setJumpPct] = usePersistedState('jumpPct', 40, isValidJumpPct)
  // Deep-Link-Anker: der Fixkosten-Bereich in Schritt 1 (ein Klick auf 'Fixkosten Firma/Privat' im
  // Geldfluss scrollt hierher + waehlt Bearbeiten-Ansicht + die richtige Seite).
  const costSectionRef = useRef<HTMLDivElement>(null)
  const step2Ref = useRef<HTMLDivElement>(null)
  const step3Ref = useRef<HTMLDivElement>(null)
  // Wizard-Schritte: unabhaengige Toggles (alle Zustaende moeglich: beliebige Kombination offen/zu).
  // Default: Schritt 1 offen, Schritt 2 + 3 zu - wie bisher beim Erststart.
  const [step1Open, setStep1Open] = usePersistedState<boolean>('bkStep1Open', true, (v) => typeof v === 'boolean')
  const [step2Open, setStep2Open] = usePersistedState<boolean>('bkStep2Open', false, (v) => typeof v === 'boolean')
  const [step3Open, setStep3Open] = usePersistedState<boolean>('bkStep3Open', false, (v) => typeof v === 'boolean')
  const openFixkosten = (tab: 'firm' | 'priv') => {
    setCostTab(tab)
    setCostView('edit')
    // Schritt 1 sicher oeffnen (nicht toggeln), dann nach rAF scrollen (costSectionRef existiert nur wenn step1Open).
    setStep1Open(true)
    requestAnimationFrame(() => costSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
  }
  // Umsatz-Treiber (byte-treu calcMode 'ums'): null = Wunsch-getrieben (u3/12), sonst dieser
  // Netto-Monatsumsatz treibt die Geldfluss-Kette. Klick auf eine Schwellen-Kachel setzt ihn.
  // Umsatz-Treiber: EINE Wahrheit fuer Standard (Geldfluss/Schwellen/Hebel) UND Dashboard. null =
  // Wunsch-getrieben, sonst dieser Netto-Monatsumsatz treibt die Kette. Persistiert (Validator:
  // null oder endliche, nicht-negative Zahl) -> ueberlebt View-Wechsel und Reload.
  const [umsOverride, setUmsOverride] = usePersistedState<number | null>(
    'umsOverride', null, (v) => v === null || (typeof v === 'number' && Number.isFinite(v) && v >= 0),
  )
  const navigate = useNavigate()
  // Erstbefuellung aus dem Daten-Modul (byte-treu defFirm/defPriv), nur bei leerer DB.
  useBreakevenSeed()
  // Kostenabgleich: aktualisierte Lieferantenwerte ohne Überschreiben manueller Änderungen übernehmen.
  useBreakevenAuditSync()

  // C1: reaktives Summary-Band im Kosten-Audit-Header (byte-treu kostSummLabel). fM = aktive
  // Firmenkosten im Jahr, pM = KV/PV (kvMon) + aktive Privatkosten. Queries sind gecached
  // (dieselben wie in den Listen -> kein Extra-Fetch, eine Datenwahrheit).
  const firmQ = useFirmCostsQuery()
  const privQ = usePrivCostsQuery()
  const settingQ = useBreakevenSettingQuery()
  // G3 Slice 1/2: Fixkosten-Quellen-Import (Firma + Privat). Trigger kontextuell auf der Fixkosten-
  // Seite je aktivem Tab; "zuletzt aktualisiert" aus dem Import-Log (null = noch nie importiert).
  const [importKind, setImportKind] = useState<'firm' | 'priv' | null>(null)
  const firmImportLast = useFirmImportLastQuery().data?.last_import ?? null
  const privImportLast = usePrivImportLastQuery().data?.last_import ?? null
  const lastImport = costTab === 'firm' ? firmImportLast : privImportLast
  const eur0 = (n: number) => Math.round(n).toLocaleString('de-DE') + ' €'
  const fM = (firmQ.data?.items ?? []).reduce((s, it) => s + (it.active ? (it[`m${year}`] || 0) : 0), 0)
  const pM = kvMon(settingQ.data?.kinder ?? 0) + (privQ.data?.items ?? []).reduce((s, it) => s + (it.active ? it.amt : 0), 0)
  const kostLabel = firmQ.data && privQ.data && settingQ.data
    ? `${eur0(fM)} Firma · ${eur0(pM)} Privat / Mon`
    : null

  return (
    <>
      <PageContainer
        title="Fixkosten & Break-Even"
        description={`Kosten-Basis und Gewinnschwelle · ${tarif.hinweis}`}
      >
      </PageContainer>

      {/* V2-Layout: Nativer Tab - 2-Schritt-Struktur.
          Kopf (Toggle/Planjahr/Export) bleibt oben.
          Schritt 1: Fixkosten festlegen (Akkordeon + Audit).
          Schritt 2: Herzstueck-Karte (ParameterPanel + primaerer Rechner) + sekundaere Analyse. */}
        <div style={{ marginTop: 20, maxWidth: 1100, display: 'flex', flexDirection: 'column', gap: 24 }}>

          {/* ---- KOPF ---- */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            {/* Intro-Einzeiler ersetzt die grosse h2-Ueberschrift */}
            <p style={{ fontSize: 13, lineHeight: 1.5, margin: 0, color: 'var(--color-text-secondary)' }}>
              Finde heraus, wie viel Umsatz du brauchst - in zwei Schritten.
            </p>

            {/* Kopf-Leiste: nur Planjahr + Export (gelten fuer BEIDE Schritte). Der Standard/Entscheidungs-
                Dashboard-Umschalter ist nach Schritt 2 gewandert, weil er ausschliesslich dessen Rechner
                steuert - so steht die Steuerung neben ihrer Wirkung. */}
            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', justifyContent: 'flex-end' }}>
              <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--color-text-muted)' }}>Planjahr</span>
              {YEARS.map((y) => (
                <button key={y} type="button" style={YEAR_STYLE(year === y)} onClick={() => setYear(y)}>20{y}</button>
              ))}
              <ExportBar year={year} jumpPct={jumpPct} />
            </div>
          </div>

          {/* ---- SCHRITT 1: FIXKOSTEN ---- */}
          <div style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', overflow: 'hidden' }}>
            {/* Schritt-1-Kopf: immer sichtbar, klickbar (Toggle) */}
            <div
              role="button"
              tabIndex={0}
              aria-expanded={step1Open}
              onClick={() => setStep1Open((o) => !o)}
              onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setStep1Open((o) => !o) } }}
              style={{
                display: 'flex', alignItems: 'flex-start', gap: 12,
                padding: '12px 16px', cursor: 'pointer',
                background: 'var(--color-surface)',
                userSelect: 'none',
              }}
            >
              <div style={{
                width: 24, height: 24, borderRadius: 999, flexShrink: 0,
                background: step1Open ? 'var(--color-primary-500)' : 'var(--color-text-muted)',
                color: 'var(--color-cta-fg)',
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                fontWeight: 700, fontSize: 13,
              }}>1</div>
              <div style={{ flex: 1, minWidth: 0 }}>
                <h2 style={{ display: 'flex', alignItems: 'center', gap: 7, minHeight: 24, fontSize: 15, fontWeight: 700, margin: 0, color: 'var(--color-text-primary)' }}>
                  {/* Erfassen: die Fixkostenliste anlegen (Reise-Bogen erfassen -> Ziel -> meistern). */}
                  <ClipboardList size={17} aria-hidden style={{ color: 'var(--color-primary-500)', flexShrink: 0 }} />
                  Schritt 1 - Deine Fixkosten festlegen
                </h2>
                {/* Kompakte Zusammenfassung wenn Schritt zu ist */}
                {!step1Open && kostLabel && (
                  <p style={{ fontSize: 12, margin: '2px 0 0', color: 'var(--color-text-muted)', fontFamily: 'var(--font-mono, monospace)' }}>
                    {kostLabel}
                  </p>
                )}
              </div>
              <ChevronDown
                size={16}
                aria-hidden
                style={{ color: 'var(--color-text-muted)', transition: 'transform .15s', transform: step1Open ? 'none' : 'rotate(-90deg)', flexShrink: 0, marginTop: 4 }}
              />
            </div>

            {/* Schritt-1-Body: nur sichtbar wenn step1Open */}
            {step1Open && (
              <div style={{ borderTop: '1px solid var(--color-border)' }}>
                {/* Erklaersatz */}
                <p style={{ fontSize: 12.5, lineHeight: 1.5, margin: 0, padding: '10px 16px', color: 'var(--color-text-secondary)', borderBottom: '1px solid var(--color-border)' }}>
                  Trag zuerst ein, was monatlich fix rausgeht - Firma (betrieblich) und Privat (Lebenshaltung). Das ist die Basis fuer alle Break-Even-Schwellen.
                </p>

                {/* Fixkosten in EINEM Container, zwei Sichten per Schalter (Ansichtsreihenfolge):
                    Bearbeiten (editierbare Listen) | Ueberblick (read-only Gruppierung). Loest die fruehere
                    doppelte Schachtelung (aeusseres <details> + separates Kosten-Audit-<details>) auf. */}
                <div ref={costSectionRef} style={{ display: 'flex', flexDirection: 'column', gap: 14, padding: 16 }}>
                  {/* D: Onboarding-Satz fuer Erstnutzer */}
                  <p style={{ margin: 0, fontSize: 12, color: 'var(--color-text-muted)', lineHeight: 1.5 }}>
                    Hier pflegst du deine wiederkehrenden Kosten: <b>Firma</b> = betriebliche Fixkosten, <b>Privat</b> = deine Lebenshaltung. Der <b>Überblick</b> zeigt dieselben Kosten gruppiert - wohin dein Geld fliesst.
                  </p>

                  {/* Wrapper-div: haelt den inline-flex-Toggle auf Inhaltsbreite (sonst dehnt der Flex-Column-
                      Container ihn per align-items:stretch auf 100 % zu einem Vollbreit-Balken). */}
                  <div>
                    <SegmentedToggle
                      ariaLabel="Fixkosten-Ansicht"
                      value={costView}
                      onChange={setCostView}
                      options={[
                        { value: 'edit', label: 'Bearbeiten', title: 'Posten anlegen, ändern, aktiv/inaktiv schalten' },
                        { value: 'over', label: 'Überblick', title: 'Read-only Gruppierung - wohin fliesst dein Geld' },
                      ]}
                    />
                  </div>

                  {/* Bearbeiten: Firma/Privat als Segment MIT beiden Monatssummen (Privat nicht mehr hinter einem
                      Tab versteckt). String-Labels, damit der SegmentedToggle die Breite beim Editieren neu misst.
                      Der Schalter wird NUR im Edit-Modus gerendert (zustandslos) - unter display:none wuerde er mit
                      Breite 0 messen und der Indikator bliebe beim Zurueckschalten unsichtbar (Codex-P2). Die Listen
                      bleiben dagegen DAUERHAFT gemountet (nur Sichtbarkeit toggelt) -> lokaler UI-State bleibt erhalten. */}
                  {costView === 'edit' && (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                      {/* Schlichte Labels (wie Bearbeiten/Ueberblick) -> einheitlicher Toggle. */}
                      <div>
                        <SegmentedToggle
                          ariaLabel="Firma oder Privat bearbeiten"
                          value={costTab}
                          onChange={setCostTab}
                          options={[
                            { value: 'firm', label: 'Firma', title: 'Betriebliche Fixkosten' },
                            { value: 'priv', label: 'Privat', title: 'Private Lebenshaltung inkl. KV/PV' },
                          ]}
                        />
                      </div>
                      {/* Fixe Summenzeile der AKTIVEN Seite - vom Eltern-Container gerendert, also IMMER an
                          derselben Stelle (die Zahlen springen beim Firma/Privat-Wechsel nicht mehr). Eine
                          Anzeige-Wahrheit; die Detail-Summen je Posten/Jahr stehen weiter in den Tabellen-Fuessen. */}
                      {(costTab === 'firm' ? firmQ.data : privQ.data && settingQ.data) && (
                        <p style={{ margin: 0, fontSize: 12.5, color: 'var(--color-text-muted)' }}>
                          {costTab === 'firm' ? 'Firma' : 'Privat'} gesamt:{' '}
                          <b style={{ color: 'var(--color-text-primary)', fontFamily: 'var(--font-mono, monospace)' }}>{eur0(costTab === 'firm' ? fM : pM)}</b> / Mon
                          {' · '}
                          <b style={{ color: 'var(--color-text-primary)', fontFamily: 'var(--font-mono, monospace)' }}>{eur0((costTab === 'firm' ? fM : pM) * 12)}</b> / Jahr
                        </p>
                      )}
                      {/* G3 Slice 1/2: Quellen anbinden (Firma + Privat) + "zuletzt aktualisiert".
                          Kontextueller Import-Trigger je aktivem Tab. */}
                      <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                        <button
                          type="button"
                          onClick={() => setImportKind(costTab)}
                          title={`${costTab === 'firm' ? 'Firmen-Fixkosten' : 'Private Ausgaben'} aus einer CSV importieren`}
                          style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '6px 12px', fontSize: 12, fontWeight: 600, cursor: 'pointer', border: '1px solid var(--color-primary-500)', borderRadius: 'var(--radius-md)', background: 'var(--color-primary-50)', color: 'var(--color-accent-text)' }}
                        >
                          <Upload size={13} aria-hidden /> Quellen anbinden
                        </button>
                        {lastImport && (
                          <span style={{ fontSize: 11.5, color: 'var(--color-text-muted)' }}>
                            Zuletzt importiert: {new Date(lastImport.committed_at.replace(' ', 'T') + 'Z').toLocaleDateString('de-DE')}
                            {lastImport.filename ? ` (${lastImport.filename})` : ''}
                          </span>
                        )}
                      </div>
                    </div>
                  )}
                  <div style={{ display: costView === 'edit' && costTab === 'firm' ? 'block' : 'none' }}><FirmCostList year={year} jumpPct={jumpPct} onJumpPct={setJumpPct} /></div>
                  <div style={{ display: costView === 'edit' && costTab === 'priv' ? 'block' : 'none' }}><PrivCostList year={year} /></div>

                  {/* Ueberblick: read-only Gruppierung derselben Daten (eigene Queries, kein lokaler UI-State ->
                      nur gemountet wenn aktiv). Der Schalter oben ersetzt das fruehere <details>-Aufklappen. */}
                  {costView === 'over' && <KostenAuditOverview year={year} jumpPct={jumpPct} onYear={setYear} />}
                </div>

                {/* Weiter-Button Schritt 1 -> 2 */}
                <div style={{ padding: '0 16px 16px', display: 'flex' }}>
                  <button
                    type="button"
                    aria-label="Schritt 1 schliessen und zu Schritt 2 (Break-Even, Gehalt & Sparen) wechseln"
                    style={{ display: 'inline-flex', alignItems: 'center', gap: 6, marginTop: 14, padding: '8px 16px', border: 0, borderRadius: 'var(--radius-sm)', background: 'var(--color-primary-500)', color: 'var(--color-cta-fg)', fontSize: 13, fontWeight: 600, cursor: 'pointer' }}
                    onClick={() => {
                      setStep1Open(false)
                      setStep2Open(true)
                      requestAnimationFrame(() => step2Ref.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
                    }}
                  >
                    Weiter zu Schritt 2 - Break-Even, Gehalt &amp; Sparen
                    <ArrowRight size={15} aria-hidden />
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* ---- SCHRITT 2: RECHNER-HERZSTUECK ---- */}
          <div ref={step2Ref} style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', overflow: 'hidden' }}>
            {/* Schritt-2-Kopf: immer sichtbar, klickbar (Toggle) */}
            <div
              role="button"
              tabIndex={0}
              aria-expanded={step2Open}
              onClick={() => setStep2Open((o) => !o)}
              onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setStep2Open((o) => !o) } }}
              style={{
                display: 'flex', alignItems: 'flex-start', gap: 12,
                padding: '12px 16px', cursor: 'pointer',
                background: 'var(--color-surface)',
                userSelect: 'none',
              }}
            >
              <div style={{
                width: 24, height: 24, borderRadius: 999, flexShrink: 0,
                background: step2Open ? 'var(--color-primary-500)' : 'var(--color-text-muted)',
                color: 'var(--color-cta-fg)',
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                fontWeight: 700, fontSize: 13,
              }}>2</div>
              <div style={{ flex: 1, minWidth: 0 }}>
                <h2 style={{ display: 'flex', alignItems: 'center', gap: 7, minHeight: 24, fontSize: 15, fontWeight: 700, margin: 0, color: 'var(--color-text-primary)' }}>
                  {/* Ziel anvisieren: der Break-Even-Punkt, den Umsatz/Gehalt treffen muessen. */}
                  <Target size={17} aria-hidden style={{ color: 'var(--color-primary-500)', flexShrink: 0 }} />
                  Schritt 2 - Break-Even, Gehalt &amp; Sparen
                </h2>
                {/* Vorschau wenn Schritt zu ist */}
                {!step2Open && (
                  <p style={{ fontSize: 12, margin: '2px 0 0', color: 'var(--color-text-muted)' }}>
                    Break-Even, Gehalt &amp; Sparen rechnen
                  </p>
                )}
              </div>
              <ChevronDown
                size={16}
                aria-hidden
                style={{ color: 'var(--color-text-muted)', transition: 'transform .15s', transform: step2Open ? 'none' : 'rotate(-90deg)', flexShrink: 0, marginTop: 4 }}
              />
            </div>

            {/* Schritt-2-Body: nur sichtbar wenn step2Open */}
            {step2Open && (
              <div style={{ borderTop: '1px solid var(--color-border)' }}>
                {/* Erklaersatz */}
                <p style={{ fontSize: 12.5, lineHeight: 1.5, margin: 0, padding: '10px 16px', color: 'var(--color-text-secondary)', borderBottom: '1px solid var(--color-border)' }}>
                  Drei Funktionen in einem Geldfluss: stell Umsatz, Wunschgehalt oder Sparbetrag ein und sieh live, welchen Umsatz du brauchst - und was nach Steuern, Fixkosten und Gehalt zum Sparen bleibt.
                </p>

                {/* Ansicht-Schalter (Standard / Entscheidungs-Dashboard) - hier in Schritt 2, weil er nur
                    dessen Rechner steuert. Wrapper-div haelt den inline-flex-Toggle auf Inhaltsbreite. */}
                <div style={{ padding: '12px 16px 0' }}>
                  <div style={{ display: 'inline-block' }}>
                    <SegmentedToggle
                      ariaLabel="Ansicht"
                      value={view}
                      onChange={setView}
                      options={[
                        { value: 'standard', label: 'Geldfluss im Detail', title: 'Der ganze Weg vom Umsatz über Steuern und Fixkosten bis zum Sparbetrag, mit allen Umsatzschwellen' },
                        { value: 'dashboard', label: 'Schnell-Rechner', title: 'Setz ein Ziel (Wunschgehalt oder Umsatz) und sieh sofort, welchen Umsatz du dafür brauchst' },
                      ]}
                    />
                  </div>
                  <p style={{ fontSize: 12, lineHeight: 1.5, margin: '8px 0 0', color: 'var(--color-text-muted)' }}>
                    {view === 'standard'
                      ? 'Geldfluss im Detail: der ganze Weg vom Umsatz über Steuern und Fixkosten bis zum Sparbetrag - Schritt für Schritt mit allen Umsatzschwellen.'
                      : 'Schnell-Rechner: setz ein Ziel (Wunschgehalt oder Umsatz) und sieh sofort, welchen Umsatz du dafür brauchst und was nach Steuern und Kosten übrig bleibt.'}
                  </p>
                </div>

                {/* Herzstueck-Karte: ParameterPanel + primaerer Rechner */}
                <div style={{
                  background: 'var(--color-surface)',
                  border: '1px solid var(--color-border-strong)',
                  borderRadius: 'var(--radius-md)',
                  boxShadow: 'var(--shadow-card)',
                  margin: 16,
                  padding: 16,
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 20,
                }}>
                  {/* A7: Settings-Strip (ParameterPanel) - schreibt das Singleton breakeven_setting */}
                  <ParameterPanel konsvMode={konsvMode} onKonsvMode={setKonsvMode} year={year} umsOverride={umsOverride} />

                  {/* Primaerer Rechner je nach View */}
                  {view === 'standard' && (
                    <>
                      <div id="bk-geldfluss"><HeroFlow year={year} konsvMode={konsvMode} umsOverride={umsOverride} onUmsOverride={setUmsOverride} onOpenFixkosten={openFixkosten} /></div>
                      {/* Bug-Fix: Kachel-Klick uebernimmt nur das Umsatzziel (umsOverride) - KEIN scrollIntoView
                          mehr (Owner: der Screen-Sprung beim Klick war irritierend). */}
                      <Schwellen year={year} umsOverride={umsOverride} onPickThreshold={setUmsOverride} />
                    </>
                  )}

                  {view === 'dashboard' && (
                    // DecisionDashboard komplett in der Box (bringt EmpfehlungUndAnalyse intern mit).
                    <DecisionDashboard year={year} konsvMode={konsvMode} umsOverride={umsOverride} onUmsOverride={setUmsOverride} />
                  )}
                </div>

                {/* Weiter-Button Schritt 2 -> 3 (Empfehlung & Analyse wandert in den eigenen Schritt 3). */}
                <div style={{ padding: '0 16px 16px', display: 'flex' }}>
                  <button
                    type="button"
                    aria-label="Schritt 2 schliessen und zu Schritt 3 (Tipps & Videos) wechseln"
                    style={{ display: 'inline-flex', alignItems: 'center', gap: 6, marginTop: 4, padding: '8px 16px', border: 0, borderRadius: 'var(--radius-sm)', background: 'var(--color-primary-500)', color: 'var(--color-cta-fg)', fontSize: 13, fontWeight: 600, cursor: 'pointer' }}
                    onClick={() => {
                      setStep2Open(false)
                      setStep3Open(true)
                      requestAnimationFrame(() => step3Ref.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }))
                    }}
                  >
                    Weiter zu Schritt 3 - Tipps &amp; Videos
                    <ArrowRight size={15} aria-hidden />
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* ---- SCHRITT 3: TIPPS & VIDEOS ---- */}
          {/* Empfehlung & Analyse (Hebel-Band + SteuerTipps-Berater + Video-Karten) als eigener,
              nummerierter Wizard-Schritt - in BEIDEN Ansichten identisch. HebelPanel laedt die Daten
              und rendert das geteilte EmpfehlungUndAnalyse; es liest dieselbe Query (mit optimistischem
              Goal-Cache) -> folgt dem Goal-Slider des Schnell-Rechners live. */}
          <div ref={step3Ref} style={{ border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', overflow: 'hidden' }}>
            <div
              role="button"
              tabIndex={0}
              aria-expanded={step3Open}
              onClick={() => setStep3Open((o) => !o)}
              onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setStep3Open((o) => !o) } }}
              style={{
                display: 'flex', alignItems: 'flex-start', gap: 12,
                padding: '12px 16px', cursor: 'pointer',
                background: 'var(--color-surface)',
                userSelect: 'none',
              }}
            >
              <div style={{
                width: 24, height: 24, borderRadius: 999, flexShrink: 0,
                background: step3Open ? 'var(--color-primary-500)' : 'var(--color-text-muted)',
                color: 'var(--color-cta-fg)',
                display: 'flex', alignItems: 'center', justifyContent: 'center',
                fontWeight: 700, fontSize: 13,
              }}>3</div>
              <div style={{ flex: 1, minWidth: 0 }}>
                <h2 style={{ display: 'flex', alignItems: 'center', gap: 7, minHeight: 24, fontSize: 15, fontWeight: 700, margin: 0, color: 'var(--color-text-primary)' }}>
                  {/* Mentor-/Lern-Signal: macht auf einen Blick klar, dass hier Wissen/Coaching kommt. */}
                  <GraduationCap size={17} aria-hidden style={{ color: 'var(--color-primary-500)', flexShrink: 0 }} />
                  Schritt 3 - Tipps &amp; Videos
                </h2>
                {!step3Open && (
                  <p style={{ fontSize: 12, margin: '2px 0 0', color: 'var(--color-text-muted)' }}>
                    Was du jetzt tun kannst - mit Planungshinweisen
                  </p>
                )}
              </div>
              <ChevronDown
                size={16}
                aria-hidden
                style={{ color: 'var(--color-text-muted)', transition: 'transform .15s', transform: step3Open ? 'none' : 'rotate(-90deg)', flexShrink: 0, marginTop: 4 }}
              />
            </div>

            {step3Open && (
              // Weisse Inhalts-Flaeche (--color-surface): der Empfehlungs-Inhalt sitzt auf weiss, damit
              // die abgestuften Karten (Hebel/Tipcard/EduBox) sauber darauf liegen - die Variante-B-Optik,
              // die der Owner zurueck wollte (vorher schwebte alles transparent auf dem grauen Seitengrund).
              <div style={{ borderTop: '1px solid var(--color-border)', background: 'var(--color-surface)' }}>
                <p style={{ fontSize: 12.5, lineHeight: 1.5, margin: 0, padding: '10px 16px', color: 'var(--color-text-secondary)', borderBottom: '1px solid var(--color-border)' }}>
                  Was bewegt dein Ziel am stärksten, was du als Nächstes tun kannst - mit Planungshinweisen und ergänzenden Videos.
                </p>
                <div style={{ padding: 16 }}>
                  <HebelPanel year={year} konsvMode={konsvMode} umsOverride={umsOverride} />
                </div>
                {/* Anchor zur Steuerwissens-Datenbank (LexikonContent im Finanzrechner) - vertieft das
                    Tipp-Wissen ohne es hier zu duplizieren. Springt per Hash-Deep-Link dorthin. */}
                <div style={{ padding: '0 16px 16px', display: 'flex', justifyContent: 'flex-start' }}>
                  <button
                    type="button"
                    data-testid="be-lexikon-anchor"
                    onClick={() => navigate('/calculator#lexikon')}
                    className="inline-flex items-center gap-1.5 rounded-md text-xs font-semibold cursor-pointer"
                    style={{ padding: '6px 12px', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-primary-600)' }}
                  >
                    <BookOpen size={14} aria-hidden style={{ flexShrink: 0 }} />
                    Weitere Ressourcen - Steuerwissens-Datenbank
                  </button>
                </div>
              </div>
            )}
          </div>

          {/* G3 Slice 1/2: Import-Dialog (Firma/Privat aus CSV) - modal, ausserhalb des Flusses. */}
          {importKind && <CostImportDialog kind={importKind} year={year} onClose={() => setImportKind(null)} />}
        </div>

      {/* SteuerTipps-Video-Player außerhalb der Schritte: läuft minimiert weiter, auch wenn Schritt 3 zuklappt. */}
      <SteuerTippsPlayer />

    </>
  )
}
