/**
 * optView - reine Anzeige-Projektion des nativen Steuer-Optimizers (B2 Slice 7).
 *
 * Ersetzt das Steuer-Optimizer-Panel der iframe-Isolat-UI (rl-opt-panel / #rlOptPanelTop) durch
 * eine native React/TS-Sektion unter der Steuerprogression: eine DIAGNOSE (Grenzrate, Abstand zur
 * 42%-Spitzenzone, 10k-Betriebsausgaben-Effekt) + ein AUSGABEN-SZENARIO (frei waehlbarer Betrag ->
 * Steuerersparnis/Nettokosten/neuer Gewinn). Reine Einkommensteuer-Logik (Einzelunternehmen-Tarif),
 * byte-treu zu `_updateOptimizerTop` + `rlOptCalcScenarioTop` des Isolat-Top-Widgets.
 *
 * KEINE Steuermathematik hier:
 *  - Die Gesamt-Ertragsteuer kommt aus `computeEU().ertragSteuer` (= Oracle `_calcAll().gesamt`) -
 *    EINE Definition, keine zweite Wahrheit. Das Szenario ist damit reine PROJEKTION (Differenz
 *    zweier Engine-Aufrufe), kein UI-Rechnen.
 *  - Die Grenzrate der Diagnose nutzt `calcEstGrenzsatzExaktMitSplitting` (ungerundete Top-Widget-
 *    Variante, byte-treu zu `_calcGrenzEStSplit`) - NICHT die gerundete `calcEstGrenzsatz` (die in
 *    Zone 2 abweicht). Siehe Engine-Doku.
 *
 * EIN Text-Template, ZWEI Formatierungen (wie progView): die Diagnose-/Szenario-TEXTE werden ueber
 * eine injizierte `OptFmt` gebaut. Die Komponente reicht format.ts (€ + NBSP, Komma) hinein - optisch
 * konsistent zum nativen Kern. Der Differential-Eval (calculator-opt-eval.ts) reicht die Oracle-
 * eigenen Formatierer (`_fmt` = " EUR", `_fmtPct` = "%" mit Punkt, kein NBSP) hinein und vergleicht
 * 1:1 gegen das Isolat-DOM. Eine Wahrheit (die Zahlen + die Satzbausteine), zwei Darstellungen.
 */
import { computeEU, calcEstGrenzsatzExaktMitSplitting } from '@/lib/tax/estimate2026'
import { effHebesatz, type KernInput } from './kernView'
import { progParamsFromInput, type ProgParams } from './progView'
import { fmt, fmtPct } from './format'

/** Die fuer den Optimizer relevanten Steuer-Parameter - identisch zu Progression + Kern (eine
 *  Wahrheit). Der Optimizer rechnet EU-Einkommensteuer; kinder spielt fuer die Ertragsteuer keine
 *  Rolle (nur GKV, die der Optimizer nicht zeigt). */
export type OptParams = ProgParams

/** OptParams aus dem geteilten Kern-Input (eine Wahrheit). Re-Export von progParamsFromInput, damit
 *  Optimizer + Progression denselben Parameter-Schnitt teilen. */
export function optParamsFromInput(input: KernInput): OptParams {
  return progParamsFromInput(input)
}

/** Spitzensteuer-Schwelle (Beginn der 42%-Zone) - Display-Konstanten, byte-treu zum Oracle
 *  (`spitzX = verheiratet ? 139758 : 69879`). Verheiratet = ledig-Schwelle * 2 (Splitting). */
const SPITZ_LEDIG = 69879
const SPITZ_VERHEIRATET = 139758

const FIXED_AUSGABE_10K = 10000

/** Gesamt-Ertragsteuer (ESt+GewSt+Soli+KiSt) fuer den Gewinn - exakt Oracle `_calcAll().gesamt`,
 *  abgeleitet aus der bereits differential-bewiesenen `computeEU` (keine zweite Steuer-Wahrheit).
 *  Hebesatz-Fallback (0 -> 438) byte-treu ueber effHebesatz. */
function ertragSteuer(gewinn: number, p: OptParams): number {
  return computeEU({
    gewinn,
    hebesatz: effHebesatz(p.hebesatz),
    verheiratet: p.verheiratet,
    kiStSatz: p.kiStSatz,
    soliOn: p.soliOn,
    gewStOn: p.gewStOn,
    kinder: 0,
  }).ertragSteuer
}

// ---- Formatter-Schnittstelle (eine Template-Quelle, zwei Darstellungen) ----
export interface OptFmt {
  /** Ganzzahl-Euro ("10.000 €" nativ bzw. "10.000 EUR" Oracle-Mirror). */
  fmt: (n: number) => string
  /** Prozent mit 1 Nachkommastelle ("18,9 %" nativ bzw. "18.9%" Oracle-Mirror). */
  fmtPct1: (n: number) => string
}

/** Native Formatierung (format.ts) - € + NBSP + Komma, optisch konsistent zum Kern. */
const NATIVE_FMT: OptFmt = { fmt, fmtPct1: fmtPct }

// ---- Diagnose (3 Tipps, byte-treu zu _updateOptimizerTop) ----
export type OptTipKind = 'zone-warn' | 'zone-ok' | 'threshold'

export interface OptTip {
  key: 'grenz' | 'threshold' | 'tenk'
  kind: OptTipKind
  /** key 'grenz': ungerundeter Grenzsteuersatz (%). */
  grenzRate?: number
  /** key 'threshold' (unter Spitzenzone): Abstand bis zur 42%-Schwelle (EUR). */
  distToSpitz?: number
  /** key 'threshold' (in Spitzenzone): Betrag oberhalb der 42%-Schwelle (EUR). */
  above42?: number
  /** key 'threshold': true wenn brutto < spitzX (unter der Zone). */
  below?: boolean
  /** key 'tenk': Nettokosten einer 10.000-Betriebsausgabe (EUR). */
  netCost?: number
  /** key 'tenk': Steuerersparnis in % (Math.round, ganzzahlig). */
  effPct?: number
}

/** Diagnose-Tipps fuer den Gewinn. Setzt brutto > 0 voraus (das Oracle-Panel ist sonst versteckt).
 *  3 Tipps byte-treu zur Oracle-Reihenfolge: Grenzrate -> 42%-Schwelle -> 10k-Ausgabe. */
export function optDiagnose(brutto: number, p: OptParams): OptTip[] {
  const grenzRate = calcEstGrenzsatzExaktMitSplitting(brutto, p.verheiratet)
  const spitzX = p.verheiratet ? SPITZ_VERHEIRATET : SPITZ_LEDIG
  const tips: OptTip[] = []

  // Tip 1: Grenzrate-Einordnung (>=42 -> Warnung, sonst ok).
  tips.push({ key: 'grenz', kind: grenzRate >= 42 ? 'zone-warn' : 'zone-ok', grenzRate })

  // Tip 2: Abstand zur 42%-Spitzenzone bzw. Betrag darueber.
  if (brutto < spitzX) {
    tips.push({ key: 'threshold', kind: 'threshold', below: true, distToSpitz: spitzX - brutto })
  } else {
    tips.push({ key: 'threshold', kind: 'zone-warn', below: false, above42: brutto - spitzX })
  }

  // Tip 3 (immer): 10.000 Betriebsausgabe -> Nettokosten + Ersparnis-%.
  const sc10k = optScenario(brutto, FIXED_AUSGABE_10K, p)
  tips.push({ key: 'tenk', kind: 'zone-ok', netCost: sc10k.netCost, effPct: sc10k.effPct })

  return tips
}

/** Text eines Diagnose-Tipps - EINE Template-Quelle (Komponente + Eval reichen nur die Formatter). */
export function optTipText(tip: OptTip, f: OptFmt): string {
  switch (tip.key) {
    case 'grenz':
      return tip.kind === 'zone-warn'
        ? `Du bist in der Spitzensteuerzone (42 %). Jeder weitere Euro Gewinn kostet dich ${f.fmtPct1(tip.grenzRate ?? 0)} Steuern.`
        : `Grenzrate: ${f.fmtPct1(tip.grenzRate ?? 0)}. Du bist noch unter der 42%-Spitzenzone.`
    case 'threshold':
      return tip.below
        ? `Noch ${f.fmt(tip.distToSpitz ?? 0)} bis zur 42%-Spitzenzone - danach kostet jeder Euro Gewinn 42 Cent Steuern.`
        : `${f.fmt(tip.above42 ?? 0)} deines Gewinns werden mit 42 % besteuert. Steuerwirksame Ausgaben lohnen sich besonders.`
    case 'tenk':
      // "10.000 EUR" entspricht byte-treu f.fmt(10000) (Oracle-Literal == _fmt(10000)).
      return `${f.fmt(FIXED_AUSGABE_10K)} Betriebsausgabe kostet netto nur ${f.fmt(tip.netCost ?? 0)} (${tip.effPct ?? 0} % Steuerersparnis).`
  }
}

// ---- Ausgaben-Szenario (byte-treu zu rlOptCalcScenarioTop) ----
export interface OptScenario {
  ausgabe: number
  /** before.gesamt - after.gesamt (>= 0). */
  savedTax: number
  /** ausgabe - savedTax. */
  netCost: number
  /** Math.round(savedTax/ausgabe*100), 0 bei ausgabe <= 0 (ganzzahlig wie das Oracle). */
  effPct: number
  /** max(brutto - ausgabe, 0). */
  newGewinn: number
  /** ausgabe > 0 -> Ergebniszeilen, sonst Eingabe-Hinweis. */
  hasInput: boolean
}

/** Szenario-Projektion: Differenz zweier Ertragsteuer-Berechnungen (vor/nach der Ausgabe). Reine
 *  Projektion - keine eigene Steuermathematik. */
export function optScenario(brutto: number, ausgabe: number, p: OptParams): OptScenario {
  const before = ertragSteuer(brutto, p)
  const newGewinn = Math.max(brutto - ausgabe, 0)
  const after = ertragSteuer(newGewinn, p)
  const savedTax = before - after
  const netCost = ausgabe - savedTax
  const effPct = ausgabe > 0 ? Math.round((savedTax / ausgabe) * 100) : 0
  return { ausgabe, savedTax, netCost, effPct, newGewinn, hasInput: ausgabe > 0 }
}

/** Hinweis im Ergebnisfeld, wenn (noch) kein Betrag eingegeben ist (byte-treu zum Oracle). */
export const SCENARIO_EMPTY_HINT = 'Betrag eingeben um Steuerersparnis zu berechnen'

export interface OptScenarioRow {
  key: 'ausgabe' | 'ersparnis' | 'nettokosten' | 'neuergewinn'
  lbl: string
  valStr: string
}

/** Ergebniszeilen des Szenarios (Label + formatierter Wert) - EINE Template-Quelle. Leeres Array bei
 *  ausgabe <= 0 (dann gilt SCENARIO_EMPTY_HINT). */
export function optScenarioRows(sc: OptScenario, f: OptFmt): OptScenarioRow[] {
  if (!sc.hasInput) return []
  return [
    { key: 'ausgabe', lbl: 'Ausgabe (brutto):', valStr: `- ${f.fmt(sc.ausgabe)}` },
    { key: 'ersparnis', lbl: 'Steuerersparnis:', valStr: `+ ${f.fmt(sc.savedTax)}` },
    { key: 'nettokosten', lbl: 'Nettokosten:', valStr: `= ${f.fmt(sc.netCost)}` },
    { key: 'neuergewinn', lbl: 'Neuer Gewinn:', valStr: f.fmt(sc.newGewinn) },
  ]
}

/** Hervorgehobener Ergebnissatz des Szenarios (byte-treu) - leer bei ausgabe <= 0. */
export function optScenarioHighlight(sc: OptScenario, f: OptFmt): string {
  if (!sc.hasInput) return ''
  return `Du kaufst ${f.fmt(sc.ausgabe)} und zahlst effektiv nur ${f.fmt(sc.netCost)} (${sc.effPct} % Steuerersparnis).`
}

// ---- View (formatierte, render-fertige Sicht fuer SteuerOptimizer.tsx) ----
export interface OptTipView {
  key: OptTip['key']
  kind: OptTipKind
  text: string
}

export interface OptView {
  /** Panel sichtbar (brutto > 0) - das Oracle versteckt das Panel bei brutto <= 0. */
  visible: boolean
  brutto: number
  tips: OptTipView[]
  scenarioRows: OptScenarioRow[]
  scenarioHighlight: string
  /** true wenn (noch) kein Betrag -> Eingabe-Hinweis statt Zeilen. */
  scenarioEmpty: boolean
}

/** Render-fertige Sicht: Diagnose-Tipps + Szenario, formatiert mit format.ts (€/Komma/NBSP). Bei
 *  brutto <= 0 wird `visible: false` zurueckgegeben (Komponente rendert dann nichts). */
export function buildOptView(brutto: number, ausgabe: number, p: OptParams): OptView {
  if (!(brutto > 0)) {
    return { visible: false, brutto, tips: [], scenarioRows: [], scenarioHighlight: '', scenarioEmpty: true }
  }
  const tips = optDiagnose(brutto, p).map((t) => ({ key: t.key, kind: t.kind, text: optTipText(t, NATIVE_FMT) }))
  const sc = optScenario(brutto, ausgabe, p)
  return {
    visible: true,
    brutto,
    tips,
    scenarioRows: optScenarioRows(sc, NATIVE_FMT),
    scenarioHighlight: optScenarioHighlight(sc, NATIVE_FMT),
    scenarioEmpty: !sc.hasInput,
  }
}
