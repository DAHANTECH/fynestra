import { aktiverTarif } from '@/lib/tax/estimate2026'
import { appStorage } from '@/lib/storage'
import { useEffect, useMemo, useState } from 'react'
import { useAppStore } from '@/app/store/appStore'
import {
  buildKernView, buildUmsatzView, effectiveGewinn, reverseResult, DEFAULT_KERN_INPUT,
  gfSweetSpot, bilanzInfo, sparrateView, HEBESATZ_STAEDTE,
  type KernInput, type Rechtsform, type BnMode,
} from './kernView'
import ProgressionChart from './ProgressionChart'
import SteuerOptimizer from './SteuerOptimizer'
import VergleichPlanung from './VergleichPlanung'
import BudgetPlaner from './BudgetPlaner'
import BilanzBox from './BilanzBox'
import CollapsibleCard from './CollapsibleCard'
import { SectionPill } from './SectionPill'
import InfoButton from './InfoButton'

/** Tausenderpunkt-Anzeige (de-DE) für ein numerisches Eingabefeld; leer bei 0. */
function groupDE(n: number): string {
  return n > 0 ? n.toLocaleString('de-DE') : ''
}

interface NumberFieldProps {
  value: number
  onChange: (n: number) => void
  placeholder?: string
  testId: string
  suffix?: string
  /** Read-only-Anzeige (z.B. abgeleiteter Gewinn bei aktivem Umsatz-Rechner). */
  disabled?: boolean
}

/** Controlled numerisches Feld: zeigt de-DE-Gruppierung, parst nur Ziffern. */
function NumberField({ value, onChange, placeholder, testId, suffix, disabled }: NumberFieldProps) {
  return (
    <div className="flex items-center gap-1.5">
      <input
        type="text"
        inputMode="numeric"
        data-testid={testId}
        value={groupDE(value)}
        placeholder={placeholder}
        disabled={disabled}
        onChange={(e) => {
          const digits = e.target.value.replace(/[^\d]/g, '')
          onChange(digits ? parseInt(digits, 10) : 0)
        }}
        className="w-full rounded-md px-2.5 py-1.5 text-sm tabular-nums outline-none"
        style={{
          border: '1px solid var(--color-border)',
          background: disabled ? 'var(--color-surface-raised)' : 'var(--color-surface)',
          color: disabled ? 'var(--color-text-muted)' : 'var(--color-text-primary)',
          cursor: disabled ? 'not-allowed' : 'text',
        }}
      />
      {suffix && <span className="text-xs shrink-0" style={{ color: 'var(--color-text-muted)' }}>{suffix}</span>}
    </div>
  )
}

function FieldLabel({ children }: { children: React.ReactNode }) {
  return <span className="text-xs font-medium" style={{ color: 'var(--color-text-secondary)' }}>{children}</span>
}

/**
 * Dezente Kopplungs-Markierung (reiner Akzent, KEINE Funktion): macht fuer Erstnutzer sichtbar, dass
 * das editierbare Netto-Feld der Ergebnis-Karte und die Wunsch-Netto-Sektion DASSELBE Ziel-Netto
 * steuern - seit P4 EINE `zielNetto`-Wahrheit, nicht zwei Features. Identisch an beiden Eingaengen
 * gerendert; `active` (zielNetto > 0) hebt die aktive Kopplung gefuellt hervor (beide zeigen dann
 * denselben Wert). Token-basiert, erbt den GmbH-Violett-Umschlag des kern-root-Wrappers mit.
 */
function ZielNettoTag({ active }: { active: boolean }) {
  return (
    <span
      data-testid="kern-zielnetto-tag"
      data-active={active ? '1' : '0'}
      className="inline-flex items-center gap-1 text-[10px] font-semibold px-1.5 py-0.5 rounded shrink-0"
      style={
        active
          ? { background: 'var(--color-primary-500)', color: 'var(--color-cta-fg)' }
          : {
              background: 'color-mix(in srgb, var(--color-primary-500) 12%, transparent)',
              border: '1px solid color-mix(in srgb, var(--color-primary-500) 32%, transparent)',
              color: 'var(--color-primary-600)',
            }
      }
      title="Editierbares Netto-Feld und Wunsch-Netto steuern dasselbe Ziel-Netto - eine Eingabe genügt"
    >
      <span aria-hidden>⇄</span>= Ziel-Netto
    </span>
  )
}

interface FieldSliderProps {
  value: number
  onChange: (n: number) => void
  max: number
  step: number
  testId: string
  /** Read-only (z.B. abgeleiteter Gewinn bei aktivem Umsatz-Rechner): spiegelt nur, kein Input. */
  disabled?: boolean
}

/**
 * Nativer .fyn-range-Slider an einem Feld (byte-treu zu den Oracle-rl-set-slider-Ranges). Bidirektional
 * an den State gekoppelt: value spiegelt das Feld (geklemmt auf [0, max]), onChange setzt es. min ist
 * immer 0 (wie alle Field-Slider des Monolithen).
 */
function FieldSlider({ value, onChange, max, step, testId, disabled }: FieldSliderProps) {
  const cv = Math.max(0, Math.min(value, max))
  const pct = max > 0 ? (cv / max) * 100 : 0
  return (
    <input
      type="range"
      min={0}
      max={max}
      step={step}
      value={cv}
      data-testid={testId}
      disabled={disabled}
      onChange={(e) => onChange(parseInt(e.target.value, 10) || 0)}
      className="fyn-range fyn-range--fill"
      style={{ width: '100%', ['--pct' as string]: `${pct}%` }}
    />
  )
}

interface SliderRowProps {
  value: number
  onChange: (n: number) => void
  max: number
  step: number
  testId: string
  disabled?: boolean
}
/** Slider-Zeile 1:1 rl-set-slider-row: flex:1 Slider + Val-Span rechts, opacity 0.65/hover 1. */
function SliderRow({ value, onChange, max, step, testId, disabled }: SliderRowProps) {
  const [hover, setHover] = useState(false)
  const displayVal = value > 0 ? (value >= 1000 ? `${Math.round(value / 1000)}k EUR` : `${value} EUR`) : '0 EUR'
  const cv = Math.max(0, Math.min(value, max))
  const pct = max > 0 ? (cv / max) * 100 : 0
  return (
    <div
      style={{ marginTop: 4, display: 'flex', alignItems: 'center', gap: 6 }}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
    >
      <input
        type="range"
        min={0}
        max={max}
        step={step}
        value={cv}
        data-testid={testId}
        disabled={disabled}
        onChange={(e) => onChange(parseInt(e.target.value, 10) || 0)}
        className="fyn-range fyn-range--fill"
        style={{ flex: 1, minWidth: 0, ['--pct' as string]: `${pct}%` }}
      />
      <span style={{ fontSize: 9, fontWeight: 500, color: 'var(--color-text-muted)', whiteSpace: 'nowrap', minWidth: 36, textAlign: 'right', opacity: hover ? 1 : 0.65, transition: 'opacity 0.15s' }}>
        {displayVal}
      </span>
    </div>
  )
}

/** Segmentierter Umschalter (gleiche Optik wie tax-Cockpit / tax-package). */
function Segmented<T extends string>({
  value, options, onChange, testIdPrefix,
}: { value: T; options: { v: T; label: string }[]; onChange: (v: T) => void; testIdPrefix: string }) {
  return (
    <div className="flex flex-wrap gap-2">
      {options.map((o) => {
        const active = value === o.v
        return (
          <button
            key={o.v}
            type="button"
            data-testid={`${testIdPrefix}-${o.v}`}
            onClick={() => onChange(o.v)}
            className="text-sm px-3 py-1 rounded-md cursor-pointer transition-colors"
            style={{
              border: `1px solid ${active ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
              // Aktiv = solider Akzent (kräftig) statt dezentem 10%-Tint.
              background: active ? 'var(--color-primary-500)' : 'var(--color-surface)',
              color: active ? 'var(--color-cta-fg)' : 'var(--color-text-primary)',
              fontWeight: active ? 600 : 400,
            }}
          >
            {o.label}
          </button>
        )
      })}
    </div>
  )
}

const cardStyle = {
  borderRadius: 'var(--radius-card)',
  border: '1px solid var(--color-border)',
  background: 'var(--color-surface)',
} as const

/** Pill-Stil der Utility-Buttons im Settings-Header (1:1 rl-hints-toggle-btn). */
const utilBtnStyle: React.CSSProperties = {
  background: 'var(--color-surface)',
  border: '1px solid color-mix(in srgb, var(--color-primary-500) 30%, var(--color-border))',
  borderRadius: 6,
  color: 'var(--color-primary-600)',
  fontSize: 10,
  padding: '3px 8px',
  cursor: 'pointer',
  whiteSpace: 'nowrap',
  transition: 'background .15s, color .15s',
  fontFamily: 'inherit',
}

/** GmbH-Modus-Farbumschlag (P5): ein violetter Akzent-Ramp ueberschreibt NUR im GmbH-Modus die
 *  --color-primary-*-Tokens auf dem Rechner-Wrapper (scoped, kein Leak nach aussen). Dadurch
 *  re-themed sich die ganze Rechner-Subtree (Toggles, Links, Werte, Chips, Balken, Progressions-
 *  Akzent) token-basiert von Magenta auf Violett - byte-nah zum Monolith-GmbH-Modus (#7c68b8-Familie).
 *  Kontraste: 500 #6E54A8 (weisser Text ~6:1), 600 #6A50A0 (Parität zum Magenta-600 auf Dark),
 *  700 #4F3C80 (Akzent-Text auf Light ~9:1). Reine Token-Loesung, keine Komponenten-Aenderung. */
const GMBH_ACCENT = {
  '--color-primary-50': '#ECE7F7',
  '--color-primary-100': '#D7CDEE',
  '--color-primary-500': '#6E54A8',
  '--color-primary-600': '#6A50A0',
  '--color-primary-700': '#4F3C80',
} as React.CSSProperties

/** Feste Farbe je Steuerart (semantisch, 1:1 zum alten Dashboard) - macht die
 *  Aufschluesselung auf einen Blick erfassbar. Fallback auf den Akzent. */
const TAX_COLOR: Record<string, string> = {
  ust: 'var(--color-tax-ust)',
  est: 'var(--color-tax-est)',
  kst: 'var(--color-tax-est)',
  gfest: 'var(--color-tax-est)',
  gewst: 'var(--color-tax-gewst)',
  soli: 'var(--color-tax-soli)',
  solikst: 'var(--color-tax-soli)',
  kist: 'var(--color-tax-kist)',
}
const taxColor = (key: string) => TAX_COLOR[key] ?? 'var(--color-primary-600)'

/** Zone-spezifische Farben byte-treu zum Original (rl-kv-strip-zone[data-zone]). */
function zoneColors(zone: number): { bg: string; color: string; border: string } {
  const MAP: Record<number, { bg: string; color: string; border: string }> = {
    1: { bg: '#f0e1ee', color: '#7a3070', border: 'var(--color-primary-300)' },
    2: { bg: '#dbeafe', color: '#1d4ed8', border: '#93c5fd' },
    3: { bg: '#fef3c7', color: '#92400e', border: '#fcd34d' },
    4: { bg: '#fee2e2', color: '#991b1b', border: '#fca5a5' },
    5: { bg: '#fef9c3', color: '#854d0e', border: '#fde047' },
  }
  return MAP[zone] ?? MAP[1]
}

/** Ampel-Style der GF-Sweet-Spot-Anzeige (token-basiert, semantisch). */
function sweetSpotStyle(status: 'neutral' | 'green' | 'yellow' | 'red'): React.CSSProperties {
  const map: Record<typeof status, string> = {
    neutral: 'var(--color-text-muted)',
    green: 'var(--color-primary-500)',
    yellow: 'var(--color-warning, #f59e0b)',
    red: 'var(--color-danger, #dc2626)',
  }
  const c = map[status]
  return {
    background: `color-mix(in srgb, ${c} 12%, transparent)`,
    border: `1px solid color-mix(in srgb, ${c} 38%, transparent)`,
    color: 'var(--color-text-secondary)',
  }
}

/** Style des Sparrate-Hinweises je Empfehlungs-Ton (token-basiert). */
function sparrateHintStyle(tone: 'green' | 'amber' | 'red'): React.CSSProperties {
  const c = tone === 'green' ? 'var(--color-primary-500)' : tone === 'amber' ? 'var(--color-warning, #f59e0b)' : 'var(--color-danger, #dc2626)'
  return {
    background: `color-mix(in srgb, ${c} 12%, transparent)`,
    border: `1px solid color-mix(in srgb, ${c} 38%, transparent)`,
    color: 'var(--color-text-secondary)',
  }
}

/** Zeile der Umsatz-Box (Label + Wert), Farbe optional für Minus/Summe. */
function BoxRow({ label, value, color, strong }: { label: string; value: string; color?: string; strong?: boolean }) {
  return (
    <div className="flex items-baseline justify-between gap-3 text-xs">
      <span style={{ color: color ?? 'var(--color-text-secondary)' }}>{label}</span>
      <span className="tabular-nums" style={{ color: color ?? 'var(--color-text-primary)', fontWeight: strong ? 600 : 500 }}>{value}</span>
    </div>
  )
}

export default function KernRechner() {
  const [input, setInput] = useState<KernInput>(DEFAULT_KERN_INPUT)
  // Jahreswechsel: Tarif wechselt (AppShell), alle aus `input` abgeleiteten Werte neu rechnen.
  const jahr = useAppStore(s => s.selectedYear)
  useEffect(() => { setInput(i => ({ ...i })) }, [jahr])
  const view = useMemo(() => buildKernView(input), [input])
  const umsatzView = useMemo(() => buildUmsatzView(input), [input])
  const set = <K extends keyof KernInput>(k: K, v: KernInput[K]) => setInput((s) => ({ ...s, [k]: v }))

  // Bei aktivem Umsatz-Rechner ist der Gewinn abgeleitet (eine Wahrheit) - Felder read-only.
  const umsatzAktiv = input.umsatz > 0
  const effGewinn = effectiveGewinn(input)
  const monatsgewinn = effGewinn > 0 ? Math.round(effGewinn / 12) : 0

  // Wunsch-Netto (B2 Slice 3, Option A / Einmal-Seed): das Ziel-Monatsnetto ist LOKALER UI-State
  // (kein KernInput-Feld, keine zweite Wahrheit). Bei Eingabe wird einmalig der noetige Gewinn (EU)
  // bzw. das GF-Brutto (GmbH) rueckwaerts berechnet und in den Kern-State geseedet; danach bleibt
  // das Gewinn-/GF-Feld frei editierbar (kein Sperr-Modus). Der Hint spiegelt rlRevResult.
  const [zielNetto, setZielNetto] = useState(0)
  const [revHint, setRevHint] = useState('')
  function applyWunschNetto(n: number) {
    setZielNetto(n)
    const rev = reverseResult(input, n)
    setRevHint(rev.hintText)
    if (rev.hasResult) setInput((s) => ({ ...s, ...rev.patch }))
  }
  function clearWunschNetto() {
    setZielNetto(0)
    setRevHint('')
  }

  const [umsatzSichtbar, setUmsatzSichtbar] = useState(true)
  const settingsStatusText = view.hasResult
    ? `${view.ruecklageStr}/Mon zurücklegen`
    : 'Gewinn eingeben um Rücklagen zu berechnen'

  // Sparquote (P4): EINE Wahrheit fuer die Sparrate in der Ergebnis-Karte UND die 4%-Regel
  // (VergleichPlanung) - byte-treu zum Oracle, das ein einziges rlSparquote-Feld teilt.
  const [sparquote, setSparquote] = useState(50)

  // Lebenshaltung/Monat: EINE Wahrheit fuer das 4%-Regel-Feld (VergleichPlanung) UND das Ziel des
  // Budget-Planer-Syncs - byte-treu zum Oracle, das die Nicht-Auto-Items-Summe in dasselbe
  // rlLebenskosten-Feld schreibt, das die 4%-Regel liest. Hier geliftet (statt lokal in
  // VierProzentCol), damit der Budget-Planer denselben Wert speist; nicht persistiert - er
  // re-derived nach Reload, weil der Budget-Seed den Sync-Effekt erneut feuert. Schreiber:
  // (a) das manuelle 4%-Feld/-Slider/-Clear, (b) der Budget-Planer (Summe der Nicht-Auto-Items,
  // nur wenn > 0; byte-treu, ueberschreibt eine manuelle Eingabe genau wie das Oracle).
  const [lkMon, setLkMon] = useState(0)

  const [kvExpanded, setKvExpanded] = useState(() => {
    try { return appStorage.getItem('rlKvExpanded') !== '0' } catch { return true }
  })
  const toggleKv = () => {
    const next = !kvExpanded
    setKvExpanded(next)
    try { appStorage.setItem('rlKvExpanded', next ? '1' : '0') } catch {}
  }

  // Steueraufschlüsselung Pill-Toggle (1:1 rlSteuerExpanded aus dem Original)
  const [breakdownOpen, setBreakdownOpen] = useState(() => {
    try { return appStorage.getItem('rlSteuerExpanded') === '1' } catch { return false }
  })
  const toggleBreakdown = () => {
    const next = !breakdownOpen
    setBreakdownOpen(next)
    try { appStorage.setItem('rlSteuerExpanded', next ? '1' : '0') } catch {}
  }

  // P4-Projektionen (reine Anzeige, keine Logik hier): Sweet-Spot-Ampel (GmbH), Bilanz-Box,
  // Sparrate. Das Netto fuers Feld + die Sparrate kommt aus der View (nettoVal, eine Wahrheit).
  const sweet = gfSweetSpot(input.gfGehalt)
  const bilanz = useMemo(() => bilanzInfo(input), [input])
  const sparrate = sparrateView(view.nettoVal, sparquote)

  // "Alles loeschen" (rlResetAll): leert nur die Betrags-Eingaben (Gewinn/Umsatz/Ausgaben/GF-Gehalt)
  // + das Ziel-Netto; die Einstellungen (Hebesatz/KiSt/Kinder/Rechtsform/Modi/Sparquote) bleiben -
  // byte-treu zum Oracle, das ebenfalls nur die Eingabefelder zuruecksetzt.
  function resetAll() {
    setInput((s) => ({ ...s, gewinn: 0, umsatz: 0, ausgaben: 0, gfGehalt: 0 }))
    setZielNetto(0)
    setRevHint('')
  }

  const gmbh = input.rechtsform === 'gmbh'

  return (
    <div
      data-rechtsform={input.rechtsform}
      data-testid="kern-root"
      style={{
        // GmbH-Modus: violetter Akzent-Umschlag (scoped Token-Override) + sehr dezenter Tint.
        ...(gmbh ? GMBH_ACCENT : {}),
        background: gmbh ? 'color-mix(in srgb, var(--color-primary-500) 5%, transparent)' : 'transparent',
        borderRadius: 'var(--radius-lg)',
        padding: 'var(--space-3)',
        transition: 'background 0.3s ease',
      }}
    >
    <div className="flex flex-col gap-5">
      {/* ---- Sektion-Header-Zeile: Titel + EU/GmbH-Toggle (1:1 Original rl-top-mode-switch, GANZ OBEN vor allem) ---- */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
        <SectionPill>Jahresgewinn &amp; Steuerparameter</SectionPill>
        <Segmented<Rechtsform>
          value={input.rechtsform}
          onChange={(v) => set('rechtsform', v)}
          testIdPrefix="kern-rf"
          options={[{ v: 'eu', label: 'Einzelunternehmen' }, { v: 'gmbh', label: 'GmbH' }]}
        />
      </div>

      <CollapsibleCard
        title={
          <span style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 0, overflow: 'hidden' }}>
            <span style={{ fontSize: 15, flexShrink: 0 }}>⚙</span>
            <span style={{ fontSize: 12, fontWeight: 700, letterSpacing: '0.03em', color: 'var(--color-text-primary)', whiteSpace: 'nowrap' }}>
              Jahresgewinn &amp; Steuerparameter
            </span>
            <span style={{ fontSize: 10, fontWeight: 400, color: 'var(--color-text-muted)', whiteSpace: 'nowrap' }}>
              (aus Umsatz berechnen)
            </span>
            <span
              data-testid="kern-settings-status"
              style={{ fontSize: 11, color: 'var(--color-text-muted)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
            >
              {settingsStatusText}
            </span>
          </span>
        }
        storageKey="rlSettingsCollapsed"
        testId="kern-settings"
        headerRight={
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0 }}>
            <InfoButton popupKey="ust-erklaerung" label="ⓘ Was ist USt?" style={utilBtnStyle} />
            <button
              type="button"
              onClick={(e) => { e.stopPropagation(); setUmsatzSichtbar(v => !v) }}
              style={utilBtnStyle}
            >
              {umsatzSichtbar ? 'Umsatz ausblenden' : 'Umsatz einblenden'}
            </button>
            <button
              type="button"
              data-testid="kern-reset"
              onClick={(e) => { e.stopPropagation(); resetAll() }}
              style={{
                ...utilBtnStyle,
                color: 'var(--color-danger, #dc2626)',
                border: '1px solid color-mix(in srgb, var(--color-danger, #dc2626) 35%, transparent)',
              }}
            >
              ↺ Alles löschen
            </button>
          </div>
        }
      >
        {/* ---- Umsatz-Rechner (optional, 1:1 Original: rl-umsatz-body INNERHALB des Collapsible) ---- */}
        {umsatzSichtbar && (
        <div className="p-4 flex flex-col gap-4" style={{ ...cardStyle, marginBottom: 16 }}>
          <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap', alignItems: 'flex-start' }}>
            <div style={{ flex: '1 1 240px', display: 'flex', flexDirection: 'column', gap: 16, minWidth: 0 }}>
              {/* Zeile 1: Jahresumsatz */}
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                  <span className="text-xs font-semibold" style={{ color: 'var(--color-text-secondary)' }}>
                    {input.bnMode === 'brutto' ? 'Jahresumsatz (brutto, inkl. USt)' : 'Jahresumsatz (netto)'}
                  </span>
                  <InfoButton popupKey="jahresumsatz" />
                  <div onClick={(e) => e.stopPropagation()} style={{ marginLeft: 'auto' }}>
                    <Segmented<BnMode>
                      value={input.bnMode}
                      onChange={(v) => set('bnMode', v)}
                      testIdPrefix="kern-bnmode"
                      options={[{ v: 'netto', label: 'NETTO' }, { v: 'brutto', label: 'BRUTTO' }]}
                    />
                  </div>
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <div style={{ flex: '1 1 100px', minWidth: 80 }}>
                    <NumberField value={input.umsatz} onChange={(n) => set('umsatz', n)} placeholder={input.bnMode === 'brutto' ? '238.000' : '200.000'} testId="kern-in-umsatz" suffix="€" />
                  </div>
                  <Segmented<string>
                    value={String(input.ustSatz)}
                    onChange={(v) => set('ustSatz', parseInt(v, 10))}
                    testIdPrefix="kern-ustsatz"
                    options={[{ v: '19', label: '19%' }, { v: '7', label: '7%' }]}
                  />
                </div>
                <SliderRow value={input.umsatz} onChange={(n) => set('umsatz', n)} max={1000000} step={5000} testId="kern-sl-umsatz" />
              </div>
              {/* Zeile 2: Betriebsausgaben */}
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                  <span className="text-xs font-semibold" style={{ color: 'var(--color-text-secondary)' }}>Betriebsausgaben (exkl. USt)</span>
                  <InfoButton popupKey="betriebsausgaben" />
                </div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <div style={{ flex: '1 1 100px', minWidth: 80 }}>
                    <NumberField value={input.ausgaben} onChange={(n) => set('ausgaben', n)} placeholder="60.000" testId="kern-in-ausgaben" suffix="€" />
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                    <input
                      type="number"
                      data-testid="kern-in-vstquote"
                      value={input.vstQuote}
                      step={5} min={0} max={100}
                      onChange={(e) => set('vstQuote', parseInt(e.target.value, 10) || 0)}
                      className="text-sm"
                      style={{ width: 56, padding: '4px 6px', textAlign: 'right', border: '1px solid var(--color-border)', borderRadius: 6, background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
                    />
                    <span style={{ fontSize: 12, color: 'var(--color-text-muted)', whiteSpace: 'nowrap' }}>% Vorsteuer</span>
                  </div>
                </div>
                <SliderRow value={input.ausgaben} onChange={(n) => set('ausgaben', n)} max={500000} step={1000} testId="kern-sl-ausgaben" />
              </div>
            </div>
            {/* Rechte Spalte: Gewinn-Rechnung | USt-Liquiditätsplanung */}
            <div style={{ flex: '1 1 240px', display: 'flex', gap: 24, flexWrap: 'wrap', alignItems: 'flex-start', background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-card)', padding: '14px 16px', opacity: umsatzView.aktiv ? 1 : 0.45, transition: 'opacity 0.2s ease', minWidth: 200 }}>
              <div style={{ flex: '1 1 140px', display: 'flex', flexDirection: 'column', gap: 3 }}>
                <span style={{ fontSize: 9, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.6px', color: 'var(--color-text-muted)', marginBottom: 4 }}>Gewinn-Rechnung</span>
                <BoxRow label="Umsatz (netto)" value={umsatzView.aktiv ? umsatzView.umsatzStr : '-'} />
                <BoxRow label="- Betriebsausgaben" value={umsatzView.aktiv ? `- ${umsatzView.ausgabenStr}` : '-'} color={umsatzView.aktiv ? 'var(--color-danger, #dc2626)' : undefined} />
                <div style={{ borderTop: '1px solid var(--color-border)', margin: '5px 0 3px' }} />
                <BoxRow label="= Gewinn" value={umsatzView.aktiv ? umsatzView.gewinnStr : '-'} color={umsatzView.aktiv ? 'var(--color-primary-600)' : undefined} strong />
              </div>
              <div style={{ flex: '1 1 160px', display: 'flex', flexDirection: 'column', gap: 3, paddingLeft: 16, borderLeft: '1px solid var(--color-border)' }}>
                <span className="flex items-center gap-1" style={{ fontSize: 9, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '.6px', color: 'var(--color-text-muted)', marginBottom: 4 }}>
                  USt-Liquiditätsplanung<InfoButton popupKey="ust-erklaerung" />
                </span>
                <BoxRow label={`USt auf Umsatz (${umsatzView.aktiv ? umsatzView.ustSatzLabel : String(input.ustSatz) + '%'})`} value={umsatzView.aktiv ? umsatzView.ustKollektiertStr : '-'} />
                <BoxRow label={`- Vorsteuer (${umsatzView.aktiv ? umsatzView.vstPctLabel : String(input.vstQuote) + '%'})`} value={umsatzView.aktiv ? `- ${umsatzView.vorsteuerStr}` : '-'} color={umsatzView.aktiv ? 'var(--color-danger, #dc2626)' : undefined} />
                <div style={{ borderTop: '1px solid var(--color-border)', margin: '5px 0 3px' }} />
                <BoxRow label="= ans FA / Jahr" value={umsatzView.aktiv ? umsatzView.ustNettoStr : '-'} strong />
                <span className="text-xs" data-testid="kern-umsatz-ustmon" style={{ color: 'var(--color-text-muted)' }}>
                  {umsatzView.aktiv ? `→ ${umsatzView.ustMonStr} zurücklegen` : '→ Umsatz eingeben'}
                </span>
              </div>
            </div>
          </div>
        </div>
        )}

        {/* rl-input-divider: Trennlinie Umsatz-Rechner ↔ Settings (1:1 Original) */}
        <div style={{ height: 1, background: 'color-mix(in srgb, var(--color-border) 60%, transparent)', margin: '8px 0' }} />

        {/* Bedingte Tipp-Box: wenn Umsatz aktiv aber keine Betriebsausgaben (Vorsteuer geht verloren) */}
        {umsatzView.aktiv && input.ausgaben === 0 && input.vstQuote > 0 && (
          <div
            style={{
              marginBottom: 12,
              padding: '8px 12px',
              borderRadius: 8,
              border: '1px solid color-mix(in srgb, var(--color-warning, #f59e0b) 35%, transparent)',
              background: 'color-mix(in srgb, var(--color-warning, #f59e0b) 10%, transparent)',
              fontSize: 10.5,
              lineHeight: 1.6,
              color: 'var(--color-text-secondary)',
            }}
          >
            💡 <strong>Tipp:</strong> Betriebsausgaben eingeben, damit die Vorsteuer-Quote ({input.vstQuote}%) verrechnet wird.
          </div>
        )}

        {/* ---- Jahresgewinn & Steuerparameter Settings ---- */}
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '0 28px', alignItems: 'flex-start' }}>

          {/* ---- Linke Spalte ---- */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div style={{ display: 'grid', gridTemplateColumns: 'minmax(0,1fr) minmax(0,1fr)', gap: '10px 16px' }}>

              {/* Jahresgewinn + Monatsgewinn in EINER Zeile */}
              <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                <span style={{ fontSize: 10, textTransform: 'uppercase', letterSpacing: '0.09em', fontWeight: 700, color: 'var(--color-text-muted)' }}>
                  Jahresgewinn
                  <span style={{ fontWeight: 400, textTransform: 'none', letterSpacing: 0, fontSize: 9, marginLeft: 4 }}>(vor Steuern)</span>
                </span>
                <div style={{ display: 'flex', alignItems: 'center', gap: 4, flexWrap: 'wrap' }}>
                  <input
                    type="text" inputMode="numeric"
                    data-testid="kern-in-gewinn"
                    value={groupDE(effGewinn)}
                    placeholder="105.000"
                    disabled={umsatzAktiv}
                    onChange={(e) => { const d = e.target.value.replace(/[^\d]/g, ''); set('gewinn', d ? parseInt(d, 10) : 0) }}
                    className="rounded-md px-2.5 py-1.5 tabular-nums outline-none text-sm"
                    style={{
                      flex: 2, minWidth: 80, fontWeight: 600,
                      fontFamily: 'var(--font-mono, monospace)',
                      border: '1px solid var(--color-border)',
                      background: umsatzAktiv ? 'var(--color-surface-raised)' : 'var(--color-surface)',
                      color: umsatzAktiv ? 'var(--color-text-muted)' : 'var(--color-text-primary)',
                    }}
                  />
                  <span style={{ fontSize: 11, color: 'var(--color-text-muted)', padding: '0 2px' }}>=</span>
                  <input
                    type="text" inputMode="numeric"
                    data-testid="kern-in-monatsgewinn"
                    value={groupDE(monatsgewinn)}
                    placeholder="8.750"
                    disabled={umsatzAktiv}
                    onChange={(e) => { const d = e.target.value.replace(/[^\d]/g, ''); set('gewinn', (d ? parseInt(d, 10) : 0) * 12) }}
                    className="rounded-md px-2.5 py-1.5 tabular-nums outline-none text-sm"
                    style={{
                      flex: 1, minWidth: 60, fontWeight: 600,
                      fontFamily: 'var(--font-mono, monospace)',
                      border: '1px solid var(--color-border)',
                      background: umsatzAktiv ? 'var(--color-surface-raised)' : 'var(--color-surface)',
                      color: umsatzAktiv ? 'var(--color-text-muted)' : 'var(--color-text-primary)',
                    }}
                  />
                  <span style={{ fontSize: 11, color: 'var(--color-text-muted)', whiteSpace: 'nowrap' }}>€/Mon</span>
                </div>
                <SliderRow value={effGewinn} onChange={(n) => set('gewinn', n)} max={500000} step={1000} testId="kern-sl-gewinn" disabled={umsatzAktiv} />
              </div>

              {/* GewSt-Hebesatz kompakt */}
              <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                <FieldLabel>
                  GewSt-Hebesatz
                  <span style={{ fontWeight: 400, textTransform: 'none', letterSpacing: 0, fontSize: 9, marginLeft: 4 }}>(Gemeinde)</span>
                </FieldLabel>
                <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                  <input
                    type="number" data-testid="kern-in-hebesatz"
                    value={input.hebesatz}
                    step={10} min={200} max={900}
                    onChange={(e) => set('hebesatz', parseInt(e.target.value, 10) || 410)}
                    className="text-sm"
                    style={{
                      width: 54, padding: '4px 6px', textAlign: 'right',
                      border: '1px solid var(--color-border)', borderRadius: 6,
                      background: 'var(--color-surface)', color: 'var(--color-text-primary)',
                    }}
                  />
                  <span style={{ fontSize: 11, color: 'var(--color-text-muted)', fontWeight: 600 }}>%</span>
                  <select
                    data-testid="kern-hebesatz-stadt"
                    value={HEBESATZ_STAEDTE.some((s) => s.value === input.hebesatz) ? String(input.hebesatz) : ''}
                    onChange={(e) => { if (e.target.value) set('hebesatz', parseInt(e.target.value, 10)) }}
                    className="text-sm"
                    style={{
                      padding: '4px 6px', maxWidth: 82, cursor: 'pointer',
                      border: '1px solid var(--color-border)', borderRadius: 6,
                      background: 'var(--color-surface)', color: 'var(--color-text-primary)',
                    }}
                  >
                    <option value="">Stadt ...</option>
                    {HEBESATZ_STAEDTE.map((s, i) => (
                      <option key={`${s.value}-${i}`} value={s.value}>{s.label}</option>
                    ))}
                  </select>
                </div>
                <span style={{ fontSize: 9, color: 'var(--color-text-muted)', marginTop: 2 }}>
                  Durchschnitt 2025: 438%. Min. gesetzlich: 200%.
                </span>
              </div>

              {/* USt-Rücklage manueller Override (nur ohne Umsatz-Rechner) */}
              {!umsatzAktiv && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                  <span style={{ fontSize: 10, textTransform: 'uppercase', letterSpacing: '0.09em', fontWeight: 700, color: 'var(--color-text-muted)', display: 'flex', alignItems: 'center', gap: 4 }}>
                    USt-Rücklage/Mon
                    <span style={{ fontWeight: 400, textTransform: 'none', letterSpacing: 0, fontSize: 9 }}>({input.ustSatz}%, Zahllast)</span>
                    <InfoButton popupKey="ust-ruecklage" />
                  </span>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                    <input
                      type="text" inputMode="numeric"
                      data-testid="kern-in-ust-manual"
                      value={groupDE(input.ustManual)}
                      placeholder="z.B. 1.250"
                      onChange={(e) => { const d = e.target.value.replace(/[^\d]/g, ''); set('ustManual', d ? parseInt(d, 10) : 0) }}
                      className="rounded-md px-2.5 py-1.5 tabular-nums outline-none"
                      style={{
                        width: 120, fontSize: 14, fontWeight: 600,
                        fontFamily: 'var(--font-mono, monospace)',
                        border: '1px solid var(--color-border)',
                        background: 'var(--color-surface)', color: 'var(--color-text-primary)',
                      }}
                    />
                    <span style={{ fontSize: 13, color: 'var(--color-text-muted)', fontWeight: 600 }}>€</span>
                  </div>
                </div>
              )}

              {/* GF-Gehalt (nur GmbH) */}
              {gmbh && (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                  <FieldLabel>
                    GF-Jahresgehalt
                    <span style={{ fontWeight: 400, textTransform: 'none', letterSpacing: 0, fontSize: 9, marginLeft: 4 }}>(GmbH, brutto)</span>
                  </FieldLabel>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
                    <NumberField value={input.gfGehalt} onChange={(n) => set('gfGehalt', n)} placeholder="36.000" testId="kern-in-gfgehalt" suffix="€" />
                    <span
                      data-testid="kern-sweetspot"
                      data-status={sweet.status}
                      className="inline-flex items-center gap-1.5 text-[10px] px-2.5 py-1 rounded-md self-start"
                      style={sweetSpotStyle(sweet.status)}
                    >
                      {sweet.text}
                      {sweet.showInfo && <InfoButton popupKey="steuerTipps-sweetspot" style={{ fontSize: 11, opacity: 0.7 }} />}
                    </span>
                  </div>
                  <FieldSlider value={input.gfGehalt} onChange={(n) => set('gfGehalt', n)} max={300000} step={1000} testId="kern-sl-gfgehalt" />
                </div>
              )}

            </div>
          </div>

          {/* ---- Rechte Spalte ---- */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 0 }}>

            {/* Inner-RF-Toggle (1:1 rl-rf-hdr-wrap): kompakter EU/GmbH-Umschalter oben rechts.
                Zusätzlich zum Top-Level-Toggle, steuert denselben input.rechtsform-State. */}
            <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 6, marginBottom: 10 }}>
              <div
                style={{
                  display: 'flex', alignItems: 'center',
                  border: '1px solid var(--color-border)',
                  borderRadius: 6, overflow: 'hidden', flexShrink: 0,
                }}
              >
                {(['eu', 'gmbh'] as const).map((rf, i) => (
                  <button
                    key={rf}
                    type="button"
                    data-testid={`kern-rf-inner-${rf}`}
                    onClick={() => set('rechtsform', rf)}
                    style={{
                      padding: '3px 10px',
                      fontSize: 10,
                      fontWeight: 600,
                      border: 'none',
                      borderRadius: 0,
                      borderLeft: i > 0 ? '1px solid var(--color-border)' : 'none',
                      cursor: 'pointer',
                      whiteSpace: 'nowrap' as const,
                      background: input.rechtsform === rf ? 'var(--color-primary-500)' : 'transparent',
                      color: input.rechtsform === rf ? 'var(--color-cta-fg)' : 'var(--color-text-muted)',
                      transition: 'background .2s, color .2s',
                      fontFamily: 'inherit',
                    }}
                  >
                    {rf === 'eu' ? 'Einzelunternehmen' : 'GmbH'}
                  </button>
                ))}
              </div>
            </div>

            {/* 2-Spalten-Subgrid */}
            <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '10px 16px', alignItems: 'flex-start' }}>

              {/* Links: Familienstand + Kinder */}
              <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                  <FieldLabel>Familienstand</FieldLabel>
                  <label className="flex items-center gap-2 text-sm cursor-pointer" style={{ color: 'var(--color-text-primary)', marginTop: 4 }}>
                    <input type="checkbox" data-testid="kern-in-verheiratet" checked={input.verheiratet} onChange={(e) => set('verheiratet', e.target.checked)} />
                    Verheiratet / Lebenspartnerschaft
                  </label>
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                  <FieldLabel>
                    Kinder
                    <span style={{ fontWeight: 400, textTransform: 'none', letterSpacing: 0, fontSize: 9, marginLeft: 4 }}>(Pflegeversicherung)</span>
                  </FieldLabel>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 4, flexWrap: 'wrap' }}>
                    <label className="flex items-center gap-2 text-sm cursor-pointer" style={{ color: 'var(--color-text-primary)' }}>
                      <input
                        type="checkbox"
                        data-testid="kern-hat-kinder"
                        checked={input.kinder > 0}
                        onChange={(e) => set('kinder', e.target.checked ? 1 : 0)}
                      />
                      Kinder
                    </label>
                    {input.kinder > 0 && (
                      <select
                        data-testid="kern-in-kinder"
                        value={input.kinder}
                        onChange={(e) => set('kinder', parseInt(e.target.value, 10))}
                        className="rounded-md px-2.5 py-1.5 text-sm"
                        style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
                      >
                        <option value={1}>1 Kind</option>
                        <option value={2}>2 Kinder</option>
                        <option value={3}>3 Kinder</option>
                        <option value={4}>4 Kinder</option>
                        <option value={5}>5+ Kinder</option>
                      </select>
                    )}
                  </div>
                </div>
              </div>

              {/* Rechts: Kirchensteuer + Soli + GewSt */}
              <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                  <FieldLabel>Kirchensteuer</FieldLabel>
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 4, marginTop: 4 }}>
                    <label className="flex items-center gap-2 text-sm cursor-pointer" style={{ color: 'var(--color-text-primary)' }}>
                      <input
                        type="checkbox"
                        data-testid="kern-kist-baybw"
                        checked={input.kiStSatz === 8}
                        onChange={(e) => set('kiStSatz', e.target.checked ? 8 : 0)}
                      />
                      Bayern / BW (8%)
                    </label>
                    <label className="flex items-center gap-2 text-sm cursor-pointer" style={{ color: 'var(--color-text-primary)' }}>
                      <input
                        type="checkbox"
                        data-testid="kern-kist-andere"
                        checked={input.kiStSatz === 9}
                        onChange={(e) => set('kiStSatz', e.target.checked ? 9 : 0)}
                      />
                      Andere BL (9%)
                    </label>
                  </div>
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 4, marginTop: 8 }}>
                  <label className="flex items-center gap-2 text-sm cursor-pointer" style={{ color: 'var(--color-text-primary)' }}>
                    <input type="checkbox" data-testid="kern-in-soli" checked={input.soliOn} onChange={(e) => set('soliOn', e.target.checked)} />
                    Solidaritätszuschlag
                  </label>
                  {input.rechtsform === 'eu' && (
                    <label className="flex items-center gap-2 text-sm cursor-pointer" style={{ color: 'var(--color-text-primary)', marginTop: 4 }}>
                      <input type="checkbox" data-testid="kern-in-gewst" checked={input.gewStOn} onChange={(e) => set('gewStOn', e.target.checked)} />
                      Gewerbesteuer aktiv
                    </label>
                  )}
                </div>
              </div>

            </div>

          </div>

          {/* BilanzBox INNERHALB des CollapsibleCard (1 Spalte voll) */}
          <div style={{ gridColumn: '1 / -1', marginTop: 8 }}>
            <BilanzBox info={bilanz} />
          </div>

        </div>
      </CollapsibleCard>

      {/* ============================================================================
          Reihenfolge der Rechnerabschnitte:
          Einstellungen (Umsatz + Parameter) -> GKV & Steuerzone -> Ergebnis (Ruecklage +
          Netto + Wunsch-Netto + Aufschluesselung + Budget-Planer) -> Vergleich & Planung
          -> Steuerprogression + Optimizer. (Lexikon folgt in index.tsx.)
          ============================================================================ */}

      {/* ---- GKV & Steuerzone: Compact Strip + einklappbare Panels (1:1 Original) ---- */}
      {(view.showZone || view.showKv) && (
        <div style={{ border: '1px solid var(--color-border)', borderRadius: 12, overflow: 'hidden', background: 'var(--color-surface)' }}>
          {/* Section-Header */}
          <div style={{ padding: '6px 14px 4px' }}>
            <SectionPill>GKV &amp; Steuerzone</SectionPill>
          </div>
          {/* Compact Strip */}
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '8px 14px', background: 'var(--color-surface-raised)', flexWrap: 'wrap', borderBottom: kvExpanded ? '1px solid var(--color-border)' : 'none' }}>
            {view.showZone && (() => {
              const zoneNum = parseInt(view.zoneBadge.replace('Zone ', ''), 10)
              const zc = zoneColors(zoneNum)
              return (
                <span style={{ fontSize: 10, fontWeight: 700, padding: '2px 9px', borderRadius: 4, whiteSpace: 'nowrap', border: `1px solid ${zc.border}`, background: zc.bg, color: zc.color }}>
                  {view.stripZoneText}
                </span>
              )
            })()}
            {view.showZone && view.showKv && (
              <span style={{ color: 'var(--color-border)', fontSize: 10 }}>|</span>
            )}
            {view.showKv && (
              <span style={{ fontSize: 10, color: 'var(--color-text-muted)', whiteSpace: 'nowrap' }}>
                {view.stripKvText}
              </span>
            )}
            <button
              type="button"
              onClick={toggleKv}
              style={{ marginLeft: 'auto', fontSize: 10, color: 'var(--color-text-muted)', background: 'none', border: '1px solid var(--color-border)', borderRadius: 4, padding: '3px 10px', cursor: 'pointer', whiteSpace: 'nowrap' }}
            >
              GKV &amp; Zone {kvExpanded ? 'ausblenden' : 'einblenden'} {kvExpanded ? '▲' : '▼'}
            </button>
          </div>
          {/* Expandable Detail: KV/PV links + Zone-Info rechts */}
          {kvExpanded && (
            <div style={{ display: 'flex', gap: 12, alignItems: 'flex-start', padding: 12, flexWrap: 'wrap' }}>

              {/* KV/PV Panel */}
              {view.showKv && (
                <div style={{ flex: 1, minWidth: 200, border: '1px solid var(--color-border)', borderRadius: 10, overflow: 'hidden', background: 'var(--color-surface)' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '10px 14px', background: 'color-mix(in srgb, var(--color-text-primary) 4%, transparent)', borderBottom: '1px solid var(--color-border)' }}>
                    <span style={{ fontSize: 10, fontWeight: 700, padding: '2px 8px', borderRadius: 4, background: 'color-mix(in srgb, var(--color-primary-500) 14%, transparent)', color: 'var(--color-text-primary)' }}>GKV&nbsp;{aktiverTarif().jahr}</span>
                    <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-text-primary)' }}>KV&nbsp;/&nbsp;PV</span>
                    <span style={{ fontSize: 10, color: 'var(--color-text-muted)', marginLeft: 'auto' }}>{view.kvSub}</span>
                  </div>
                  <div style={{ display: 'flex' }}>
                    <div style={{ flex: 1, padding: '10px 14px', borderRight: '1px solid var(--color-border)' }}>
                      <div style={{ fontSize: 10, color: 'var(--color-text-muted)' }}>KV + PV Gesamt / Mon</div>
                      <div style={{ fontSize: 16, fontWeight: 700, color: 'var(--color-primary-500)', fontFamily: 'var(--font-mono, monospace)', marginTop: 2 }} data-testid="kern-kv-mon">{view.kvGesMonStr}</div>
                      <div style={{ fontSize: 10, color: 'var(--color-text-muted)' }}>= <span data-testid="kern-kv-jahr">{view.kvGesJahrStr}</span> / Jahr</div>
                    </div>
                    <div style={{ flex: 1, padding: '10px 14px', borderRight: '1px solid var(--color-border)' }}>
                      <div style={{ fontSize: 10, color: 'var(--color-text-muted)' }}>Bemessungsgrundlage</div>
                      <div style={{ fontSize: 16, fontWeight: 700, color: 'var(--color-text-primary)', fontFamily: 'var(--font-mono, monospace)', marginTop: 2 }} data-testid="kern-kv-bmg">{view.kvBmgStr}</div>
                      <div style={{ fontSize: 10, color: 'var(--color-text-muted)' }}>{view.kvSatzStr}</div>
                    </div>
                    <div style={{ flex: 1, padding: '10px 14px' }}>
                      <div style={{ fontSize: 10, color: 'var(--color-text-muted)' }}>KV allein / Mon</div>
                      <div style={{ fontSize: 16, fontWeight: 700, color: 'var(--color-text-primary)', fontFamily: 'var(--font-mono, monospace)', marginTop: 2 }}>{view.kvMonStr}</div>
                      <div style={{ fontSize: 10, color: 'var(--color-text-muted)' }}>PV: {view.pvMonStr}</div>
                    </div>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '6px 14px', flexWrap: 'wrap', fontSize: 11, color: 'var(--color-text-muted)', borderTop: '1px solid var(--color-border)' }}>
                    <span style={{ fontWeight: 600 }}>MIT KRANKENGELD:</span>
                    <span>{view.krankengeldDiffStr} / Mon mehr</span>
                    <span style={{ marginLeft: 'auto' }}>{view.kvSatzStr.split('|')[1]?.trim() ?? ''}</span>
                  </div>
                </div>
              )}

              {/* Zone-Info Panel */}
              {view.showZone && (
                <div style={{ flex: 1, minWidth: 200, border: '1px solid var(--color-border)', borderRadius: 10, overflow: 'hidden', background: 'var(--color-surface)' }}>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '10px 14px', background: 'color-mix(in srgb, var(--color-text-primary) 4%, transparent)', borderBottom: '1px solid var(--color-border)' }}>
                    <span style={{ fontSize: 10, fontWeight: 700, padding: '2px 8px', borderRadius: 4, background: 'color-mix(in srgb, var(--color-primary-500) 14%, transparent)', color: 'var(--color-text-primary)' }}>{view.zoneBadge}</span>
                    <span style={{ fontSize: 12, fontWeight: 700, color: 'var(--color-text-primary)' }} data-testid="kern-zone-name">{view.zoneName}</span>
                    <span style={{ fontSize: 10, color: 'var(--color-text-muted)', marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 4 }}>
                      Einkommensteuerzone <InfoButton popupKey="steuersatz-unterschiede" />
                    </span>
                  </div>
                  <div style={{ display: 'flex' }}>
                    <div style={{ flex: 1, padding: '10px 14px', borderRight: '1px solid var(--color-border)' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 4, fontSize: 10, color: 'var(--color-text-muted)' }}>Effektiver Steuersatz <InfoButton popupKey="effektiver-steuersatz" /></div>
                      <div style={{ fontSize: 16, fontWeight: 700, color: 'var(--color-primary-500)', fontFamily: 'var(--font-mono, monospace)', marginTop: 2 }} data-testid="kern-zone-eff">{view.effRateStr}</div>
                      <div style={{ fontSize: 10, color: 'var(--color-text-muted)' }}>Ertragsteuern / Gewinn</div>
                    </div>
                    <div style={{ flex: 1, padding: '10px 14px', borderRight: '1px solid var(--color-border)' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 4, fontSize: 10, color: 'var(--color-text-muted)' }}>Grenzsteuersatz (ESt) <InfoButton popupKey="grenzsteuersatz" /></div>
                      <div style={{ fontSize: 16, fontWeight: 700, color: 'var(--color-text-primary)', fontFamily: 'var(--font-mono, monospace)', marginTop: 2 }} data-testid="kern-zone-grenz">{view.zoneGrenzStr}</div>
                      <div style={{ fontSize: 10, color: 'var(--color-text-muted)' }}>auf jeden weiteren EUR</div>
                    </div>
                    <div style={{ flex: 1, padding: '10px 14px' }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 4, fontSize: 10, color: 'var(--color-text-muted)' }}>
                        {view.estJahrLabel}
                        {view.estJahrLabel === 'ESt Jahresbetrag' && <InfoButton popupKey="est-jahresbetrag" />}
                      </div>
                      <div style={{ fontSize: 16, fontWeight: 700, color: 'var(--color-text-primary)', fontFamily: 'var(--font-mono, monospace)', marginTop: 2 }}>{view.estJahrStr}</div>
                      <div style={{ fontSize: 10, color: 'var(--color-text-muted)' }}>{view.estMonHint}</div>
                    </div>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 6, padding: '6px 14px', flexWrap: 'wrap', fontSize: 11, color: 'var(--color-text-muted)', borderTop: '1px solid var(--color-border)' }}>
                    <span style={{ fontWeight: 600 }}>
                      {view.estJahrLabel === 'ESt Jahresbetrag' ? 'Nächste 10.000 EUR Gewinn:' : 'GF-ESt nächste 10.000 EUR:'}
                    </span>
                    <span>ESt</span>
                    <span style={{ fontWeight: 700, color: 'var(--color-text-primary)' }}>{view.next10estStr}</span>
                    {view.next10gesStr && (
                      <>
                        <span>Gesamt</span>
                        <span style={{ fontWeight: 700, color: 'var(--color-text-primary)' }}>{view.next10gesStr}</span>
                        <InfoButton popupKey="naechste-10k" />
                      </>
                    )}
                  </div>
                </div>
              )}

            </div>
          )}
        </div>
      )}

      {/* ---- Section-Header: Monatlicher Rücklagenbedarf (1:1 rl-section-hdr des Originals) ---- */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, margin: '0 0 4px' }}>
        <SectionPill>Monatlicher Rücklagenbedarf</SectionPill>
        <InfoButton popupKey="monatlicher-ruecklagenbedarf" />
        <div style={{ flex: 1, height: 1, background: 'linear-gradient(90deg, var(--color-border), transparent)' }} />
      </div>

      {/* ---- Ergebnis + Budget: Original-Layout (links=Karten, rechts=Budget) ---- */}
      <div style={{ display: 'flex', gap: 16, alignItems: 'flex-start', flexWrap: 'wrap' }}>

      {/* Linke Spalte: Rücklage + Netto + Wunsch-Netto + USt-Hint + Steueraufschlüsselung */}
      <div style={{ flex: '1.4', minWidth: 320, display: 'flex', flexDirection: 'column', gap: 16 }}>

      {/* ---- Ergebnis: Rücklage + Netto ---- */}
      <div className="grid gap-4 sm:grid-cols-2">
        <div className="p-4 flex flex-col gap-1.5" style={{ ...cardStyle, borderColor: 'var(--color-primary-500)' }}>
          <span className="flex items-center gap-1 text-xs" style={{ color: 'var(--color-text-muted)', minHeight: 18 }}>Gesamtrücklage pro Monat<InfoButton popupKey="gesamtruecklage" /></span>
          <span className="text-2xl font-semibold tabular-nums" data-testid="kern-ruecklage" style={{ color: 'var(--color-text-primary)' }}>
            {view.ruecklageStr}
          </span>
          <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{view.ruecklageHint}</span>
          {/* Farbige Steuer-Chips (P5): die Zusammensetzung der Gesamt-Rücklage auf einen Blick.
              Farbe traegt der Dot + Tint (semantisch); Text bleibt lesbar (WCAG, wie die Karten). */}
          {view.hasResult && (
            <div
              className="flex flex-wrap items-center gap-1.5 pt-2 mt-0.5"
              data-testid="kern-ruecklage-chips"
              style={{ borderTop: '1px solid var(--color-border)' }}
            >
              {view.cards.map((c) => (
                <span
                  key={c.key}
                  data-testid={`kern-chip-${c.key}`}
                  className="inline-flex items-center gap-1 text-[10px] px-1.5 py-0.5 rounded tabular-nums"
                  style={{
                    background: `color-mix(in srgb, ${taxColor(c.key)} 12%, transparent)`,
                    border: `1px solid color-mix(in srgb, ${taxColor(c.key)} 32%, transparent)`,
                    color: 'var(--color-text-secondary)',
                  }}
                >
                  <span aria-hidden style={{ width: 6, height: 6, borderRadius: 9999, background: taxColor(c.key), flexShrink: 0 }} />
                  <span style={{ fontWeight: 600, color: 'var(--color-text-primary)' }}>{c.abbr}</span>
                  {c.monStr}
                </span>
              ))}
            </div>
          )}
          {/* Pill-Toggle für Steueraufschlüsselung (1:1 rl-steuer-pill aus dem Original) */}
          {view.hasResult && (
            <div style={{ marginTop: 'auto', paddingTop: 8, display: 'flex', justifyContent: 'center' }}>
              <button
                type="button"
                data-testid="kern-steuer-pill"
                onClick={(e) => { e.stopPropagation(); toggleBreakdown() }}
                style={{
                  display: 'inline-flex', alignItems: 'center', gap: 4,
                  fontSize: 10, fontWeight: 700,
                  color: 'var(--color-primary-600)',
                  background: 'color-mix(in srgb, var(--color-primary-500) 15%, transparent)',
                  border: '1px solid color-mix(in srgb, var(--color-primary-500) 30%, transparent)',
                  borderRadius: 20, padding: '4px 12px',
                  cursor: 'pointer', whiteSpace: 'nowrap',
                  transition: 'background .15s, border-color .15s',
                }}
              >
                <span data-testid="kern-steuer-pill-txt">
                  {breakdownOpen ? 'Ausblenden' : 'Aufschlüsselung anzeigen'}
                </span>
                <span data-testid="kern-steuer-pill-arrow">{breakdownOpen ? ' ▲' : ' ▼'}</span>
              </button>
            </div>
          )}
        </div>
        <div className="p-4 flex flex-col gap-1.5" style={cardStyle}>
          <span className="flex flex-wrap items-center gap-1 text-xs" style={{ color: 'var(--color-text-muted)', minHeight: 18 }}>{view.nettoLabel}<InfoButton popupKey="netto-verfuegbar" /><ZielNettoTag active={zielNetto > 0} /></span>
          {/* Editierbares Netto-Feld (rlNettoMon): zeigt das berechnete Netto, wird beim Tippen/Ziehen
              zum Ziel-Netto und rechnet rueckwaerts (gleiche zielNetto-Wahrheit wie die Wunsch-Netto-
              Sektion). Leeren beendet den Ziel-Modus. */}
          <input
            type="text"
            inputMode="numeric"
            data-testid="kern-netto"
            value={groupDE(zielNetto > 0 ? zielNetto : view.nettoVal)}
            placeholder="-"
            onChange={(e) => {
              const digits = e.target.value.replace(/[^\d]/g, '')
              const n = digits ? parseInt(digits, 10) : 0
              if (n > 0) applyWunschNetto(n)
              else clearWunschNetto()
            }}
            className="text-2xl font-semibold tabular-nums w-full rounded-md px-1 -mx-1 outline-none bg-transparent"
            style={{ color: 'var(--color-text-primary)', border: '1px solid transparent' }}
            title="Ziel-Netto eintippen oder Slider ziehen"
          />
          <FieldSlider value={zielNetto > 0 ? zielNetto : view.nettoVal} onChange={(n) => (n > 0 ? applyWunschNetto(n) : clearWunschNetto())} max={20000} step={100} testId="kern-netto-slider" />
          <span className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>✎ Ziel-Netto eintippen oder Slider ziehen</span>
          {zielNetto > 0 && revHint && (
            <span className="text-xs tabular-nums" data-testid="kern-netto-revhint" style={{ color: 'var(--color-primary-600)' }}>{revHint}</span>
          )}
          <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{view.nettoSub}</span>
          {/* Sparquoten-Zeile (rlCalcSparrate): teilt den Sparquote-State mit der 4%-Regel. */}
          <div className="flex items-center gap-2 pt-1.5 mt-0.5" style={{ borderTop: '1px solid var(--color-border)' }}>
            <span className="text-xs shrink-0" style={{ color: 'var(--color-text-secondary)' }}>Sparquote:</span>
            <input
              type="number"
              min={0}
              max={100}
              value={sparquote}
              data-testid="kern-sparquote"
              onChange={(e) => {
                const n = parseInt(e.target.value, 10)
                setSparquote(Number.isFinite(n) ? Math.min(100, Math.max(0, n)) : 0)
              }}
              className="w-16 rounded-md px-2 py-1 text-sm tabular-nums outline-none"
              style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
            />
            <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>%</span>
            {sparrate.show && (
              <span className="text-xs tabular-nums font-semibold" data-testid="kern-sparrate" style={{ color: 'var(--color-primary-600)' }}>{sparrate.investStr}</span>
            )}
          </div>
          {sparrate.show && sparrate.hintTone && (
            <span
              data-testid="kern-sparrate-hint"
              data-tone={sparrate.hintTone}
              className="text-[10px] px-2 py-1 rounded-md self-start"
              style={sparrateHintStyle(sparrate.hintTone)}
            >
              {sparrate.hintText}
            </span>
          )}
        </div>
      </div>

      {/* ---- Steueraufschlüsselung (Inline, via Pill-Toggle; 1:1 rlSteuerBody + rl-steuer-open) ---- */}
      {view.hasResult && breakdownOpen && (
        <div
          data-testid="kern-steuer-body"
          style={{
            border: '2px solid var(--color-primary-500)',
            borderRadius: 'var(--radius-card)',
            background: 'var(--color-surface)',
            padding: '14px 12px 10px',
          }}
        >
          <div className="flex items-center gap-1 mb-3 text-xs font-semibold" style={{ color: 'var(--color-text-secondary)' }}>
            Steueraufschlüsselung
            <InfoButton popupKey="ergebnis-aufschluesselung" />
          </div>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {view.cards.map((c) => (
              <div key={c.key} className="p-3.5 flex flex-col gap-1" style={cardStyle}>
                <div className="flex items-baseline justify-between gap-2">
                  <span className="flex items-center gap-1.5 text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                    <span aria-hidden style={{ width: 8, height: 8, borderRadius: 9999, background: taxColor(c.key), display: 'inline-block', flexShrink: 0 }} />
                    {c.abbr}
                    {c.key === 'est' && <InfoButton popupKey="est-jahresbetrag" />}
                  </span>
                  <span className="text-xs tabular-nums" style={{ color: 'var(--color-text-muted)' }}>{c.pctStr}</span>
                </div>
                <span className="text-lg font-semibold tabular-nums" data-testid={`kern-card-${c.key}-mon`} style={{ color: 'var(--color-text-primary)' }}>
                  {c.monStr}
                </span>
                <div
                  className="w-full rounded-full overflow-hidden"
                  data-testid={`kern-card-${c.key}-bar`}
                  title={`${Math.round(c.barPct)}% der Monats-Rücklage`}
                  style={{ height: 4, background: 'color-mix(in srgb, var(--color-text-muted) 18%, transparent)' }}
                >
                  <div style={{ width: `${c.barPct}%`, height: '100%', background: taxColor(c.key), borderRadius: 9999 }} />
                </div>
                <div className="flex items-baseline justify-between gap-2 text-xs" style={{ color: 'var(--color-text-muted)' }}>
                  <span>Jahresbetrag</span>
                  <span className="tabular-nums" data-testid={`kern-card-${c.key}-year`}>{c.yearStr}</span>
                </div>
                <span className="text-[11px] italic" style={{ color: 'var(--color-text-muted)' }}>{c.name} - {c.sub}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* ---- Wunsch-Netto (rückwärts rechnen), schlanke Form: nur Ziel-Netto-Feld +
          zurücksetzen + Ergebnis-Hint. Titel/Beschreibung/Kopplungs-Hinweis/Slider entfernt - das
          editierbare Netto-Feld der Ergebnis-Karte erklärt die Kopplung bereits (gleiche zielNetto-
          Wahrheit via applyWunschNetto/clearWunschNetto). ---- */}
      <div className="p-4 flex flex-col gap-1.5" style={cardStyle}>
        <FieldLabel>Ziel-Netto / Monat</FieldLabel>
        <div className="flex items-center gap-2">
          <div className="flex-1">
            <NumberField value={zielNetto} onChange={applyWunschNetto} placeholder="5.000" testId="kern-in-wunschnetto" suffix="€/Mon" />
          </div>
          {zielNetto > 0 && (
            <button
              type="button"
              data-testid="kern-wunschnetto-clear"
              onClick={clearWunschNetto}
              className="text-xs px-2 py-1.5 rounded-md cursor-pointer shrink-0"
              style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-muted)' }}
            >
              zurücksetzen
            </button>
          )}
        </div>
        {revHint && (
          <span className="text-xs tabular-nums" data-testid="kern-rev-hint" style={{ color: 'var(--color-primary-600)' }}>
            {revHint}
          </span>
        )}
      </div>

      {/* ---- USt-Schätz-Warnhinweis (nur ohne Umsatz-Rechner) ---- */}
      {view.ustHint && (
        <div
          className="flex items-start gap-2 rounded-md px-3.5 py-2.5 text-xs"
          data-testid="kern-ust-hint"
          style={{ background: 'color-mix(in srgb, var(--color-warning, #f59e0b) 12%, transparent)', border: '1px solid color-mix(in srgb, var(--color-warning, #f59e0b) 35%, transparent)', color: 'var(--color-text-secondary)' }}
        >
          <span aria-hidden style={{ flexShrink: 0 }}>⚠</span>
          <span>{view.ustHint}<InfoButton popupKey="ust-ruecklage" label="USt-Rücklage - was du wissen musst" /></span>
        </div>
      )}

      {/* Placeholder nur wenn kein Ergebnis (Breakdown erscheint jetzt via Pill-Toggle oben) */}
      {!view.hasResult && (
        <div className="p-4 text-sm" style={{ ...cardStyle, color: 'var(--color-text-muted)' }}>
          Jahresgewinn eingeben, um Rücklagen, Netto und die Steueraufschlüsselung zu berechnen.
        </div>
      )}

      </div>

      {/* Rechte Spalte: Budget-Planer. flex 1 (vorher 2.5) gegen die linke Spalte (flex 1.4):
          vorher nahm der Planer ~585px ein, die Ergebnis-Karten links nur ~157px (Leerraum-Unwucht).
          Jetzt balanciert (Karten ~265px, Planer ~390px), oben buendig. */}
      <div style={{ flex: '1', minWidth: 280 }}>
        <BudgetPlaner
          input={input}
          targetNetto={zielNetto}
          onLebenskosten={setLkMon}
          onTargetNetto={applyWunschNetto}
          onTargetNettoReset={clearWunschNetto}
        />
      </div>

      </div>

      {/* ---- Vergleich & Planung: Faustformeln + Strukturvergleich + 4%-Regel (B2 Slice 8) ---- */}
      <div className="pt-1" style={{ borderTop: '1px solid var(--color-border)' }} />
      <VergleichPlanung input={input} onInputChange={set} sparquote={sparquote} onSparquote={setSparquote} lkMon={lkMon} onLkMon={setLkMon} />

      {/* ---- Steuerprogression + Optimizer (im Original gemeinsame Sektion, B2 Slice 4/7/9-12) ---- */}
      <div className="pt-1" style={{ borderTop: '1px solid var(--color-border)' }} />
      <ProgressionChart input={input} onInputChange={set} />
      <SteuerOptimizer input={input} onInputChange={set} />
    </div>
    </div>
  )
}
