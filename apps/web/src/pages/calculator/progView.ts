/**
 * progView - reine Anzeige-Projektion der nativen Steuerprogressions-Sektion (B2 Slice 4, Scope A).
 *
 * Ersetzt den EU-Steuerprogressions-Chart der iframe-Isolat-UI durch eine native React/TS-Sektion:
 * eine SVG-Kurve des effektiven ESt-Satzes ueber den Jahresgewinn + Result-Panel fuer den gewaehlten
 * Gewinn (EU-Zahlen, Brutto-Eingabemodus). Scope A bewusst OHNE GmbH-Compare-Linie, Netto-Submodus
 * und Abgeltungsteuer-Vergleich - die bleiben bis zu eigenen Folge-Slices im iframe ("Erweiterte
 * Ansicht").
 *
 * ZWEI Ebenen, bewusst getrennt (wie kernView):
 *  - `progCurve` / `progDot` / `progResult` -> die ANZEIGE-ZAHLEN (Kurvenpunkte, Positions-Dot,
 *     Result-Panel) als reine Zahlen. Diese werden gegen das Isolat-Oracle differential-bewiesen
 *     (scripts/verify-prog-native-differential.py treibt window.rlProgDraw und liest das gerenderte
 *     Result-Panel + den Dot-Label).
 *  - `buildProgView` -> die formatierten Strings + Flags, die ProgressionChart.tsx VERBATIM rendert.
 *
 * KEINE Steuermathematik hier: Kurve = `calcEStMitSplitting` (reiner ESt-Satz), Result-Panel =
 * `computeEU` (Gesamt-Ertragsteuer) - beide aus der bereits differential-bewiesenen Engine
 * `lib/tax/estimate2026`.
 *
 * BYTE-TRUE-FORMAT-HINWEIS: Das Oracle-Progressionspanel nutzt EIGENE Formatierer (rlProg-IIFE
 * `_fmt`/`_fmtM`/`_fmtPct`: ASCII " EUR" bzw. "%" OHNE geschuetztes Leerzeichen) - bewusst ANDERS
 * als format.ts (€ + NBSP, byte-treu zum KERN). Die native Komponente nutzt hier format.ts (€), damit
 * die Progression optisch zum nativen Kern darueber passt; der byte-treue Beweis laeuft ueber die
 * ZAHLEN (calculator-prog-eval.ts formatiert dieselben progResult-Zahlen Oracle-treu mit "EUR" und
 * vergleicht 1:1 gegen das Isolat-DOM). Eine Wahrheit (die Zahlen), zwei Darstellungen.
 */
import {
  computeEU, calcEStMitSplitting, computeGmbhKorp, computeGmbhKorpTop,
  calcEstGrenzsatzExaktMitSplitting, findBruttoFuerZielNetto,
} from '@/lib/tax/estimate2026'
import { effHebesatz, type KernInput } from './kernView'
import { fmt, fmtM, fmtPct } from './format'

// ---- Geometrie-/Achsen-Konstanten (byte-treu zu rlProgDrawChart; reine Praesentation) ----
/** Maximaler Jahresgewinn der X-Achse (EUR). */
export const PROG_MAX_X = 300000
/** Maximaler effektiver Satz der Y-Achse (%). */
export const PROG_MAX_Y = 50
/** Stuetzstellen-Schritte -> 201 Punkte (i = 0..200), byte-treu zur Oracle-Schleife. */
export const PROG_STEPS = 200

// ---- SVG-Geometrie (byte-treu zu rlProgDrawChart; EINE Quelle fuer ProgressionChart.tsx UND den
//      GmbH-Polyline-Differential, damit die gerenderte Linie nicht gegen eine abweichende Geometrie
//      bewiesen wird). Reine Praesentation - die Steuer-Zahlen liegen in progCurve/progGmbhCurve. ----
export const PROG_GEOM = { W: 540, H: 200, PAD_L: 52, PAD_R: 16, PAD_T: 18, PAD_B: 34 } as const
const PROG_CW = PROG_GEOM.W - PROG_GEOM.PAD_L - PROG_GEOM.PAD_R
const PROG_CH = PROG_GEOM.H - PROG_GEOM.PAD_T - PROG_GEOM.PAD_B

/** Jahresgewinn -> X-Pixel (byte-treu zur Oracle-xPx). */
export function progXPx(g: number): number {
  return PROG_GEOM.PAD_L + (g / PROG_MAX_X) * PROG_CW
}
/** Effektiver Satz (%) -> Y-Pixel (byte-treu zur Oracle-yPx, klemmt bei PROG_MAX_Y). */
export function progYPx(pct: number): number {
  return PROG_GEOM.PAD_T + PROG_CH - (Math.min(pct, PROG_MAX_Y) / PROG_MAX_Y) * PROG_CH
}

/**
 * Pointer-X (clientX) + gerenderte SVG-Box -> Jahresgewinn. Inverse von progXPx, byte-treu zu
 * `rlProgSvgDragMoveTop`/`rlProgSvgDragMove` im Isolat: ratio = (clientX - rect.left)/rect.width,
 * svgX = ratio * W (Projektion in den viewBox-Raum), dann (svgX - PAD_L)/CW * MAX, clamp 0..MAX,
 * auf 1.000 gerundet. KEINE Steuer-Mathematik - reines Geometrie-Mapping fuer den SVG-Drag.
 * Bewiesen durch verify-pxgewinn-native-differential.py gegen den echten Oracle-Drag-Pfad.
 */
export function progPxToGewinn(clientX: number, rectLeft: number, rectWidth: number): number {
  const ratio = (clientX - rectLeft) / rectWidth
  const svgX = ratio * PROG_GEOM.W
  const raw = ((svgX - PROG_GEOM.PAD_L) / PROG_CW) * PROG_MAX_X
  return Math.round(Math.max(0, Math.min(PROG_MAX_X, raw)) / 1000) * 1000
}

/** Steuerzonen-Milestones (vertikale Markierungslinien) - byte-treu zu rlProgDrawChart. */
export const PROG_MILESTONES: { x: number; lbl: string }[] = [
  { x: 12348, lbl: 'GFB' },
  { x: 17799, lbl: 'Zone 2' },
  { x: 69878, lbl: 'Spitz.' },
]

// ---- Progressions-Parameter (geteilt mit dem Kern - EINE Wahrheit, kein zweiter State) ----
/** Die fuer die Progression relevanten Steuer-Parameter. Identisch zu den Kern-Eingaben
 *  (verheiratet/Soli/GewSt/KiSt/Hebesatz) - der Gewinn ist die einzige eigene Groesse der Sektion. */
export interface ProgParams {
  verheiratet: boolean
  soliOn: boolean
  gewStOn: boolean
  /** 0 = nicht Mitglied, 8 = Bayern/BW, 9 = andere BL. */
  kiStSatz: number
  hebesatz: number
}

/** ProgParams aus dem geteilten Kern-Input ableiten (eine Wahrheit). Der Hebesatz-Fallback (0 -> 438)
 *  ist byte-treu zu rlProgGetParams (`parseInt(...) || 438`). */
export function progParamsFromInput(input: KernInput): ProgParams {
  return {
    verheiratet: input.verheiratet,
    soliOn: input.soliOn,
    gewStOn: input.gewStOn,
    kiStSatz: input.kiStSatz,
    hebesatz: input.hebesatz,
  }
}

// ---- Kurve (effektiver ESt-Satz ueber den Jahresgewinn) ----
export interface CurvePoint {
  /** Stuetzstellen-Gewinn (EUR). */
  g: number
  /** Effektiver ESt-Satz an dieser Stelle (%, OHNE GewSt/Soli/KiSt - reiner ESt-Satz wie das Oracle). */
  estRate: number
}

/** 201 Kurvenpunkte (i = 0..200, g = round(i * MAX_X / STEPS)). Der effektive ESt-SATZ
 *  (`calcEStMitSplitting(g)/g*100`, g = 0 -> 0) - byte-treu zur Oracle-Schleife in rlProgDrawChart.
 *  Haengt NUR von `verheiratet` ab (Splitting), nicht von Soli/GewSt/KiSt/Hebesatz. */
export function progCurve(verheiratet: boolean): CurvePoint[] {
  const pts: CurvePoint[] = []
  for (let i = 0; i <= PROG_STEPS; i++) {
    const g = Math.round((i * PROG_MAX_X) / PROG_STEPS)
    const estRate = g > 0 ? (calcEStMitSplitting(g, verheiratet) / g) * 100 : 0
    pts.push({ g, estRate })
  }
  return pts
}

export interface ProgDot {
  /** Effektiver ESt-Satz am gewaehlten Gewinn (%). */
  rate: number
}

/** Positions-Dot auf der Kurve: nur wenn 0 < gewinn <= MAX_X (byte-treu zu rlProgDrawChart), sonst
 *  null (kein Dot). Reiner ESt-Satz wie die Kurve. */
export function progDot(gewinn: number, verheiratet: boolean): ProgDot | null {
  if (!(gewinn > 0 && gewinn <= PROG_MAX_X)) return null
  return { rate: (calcEStMitSplitting(gewinn, verheiratet) / gewinn) * 100 }
}

// ---- Result-Panel (Gesamt-Ertragsteuer fuer den gewaehlten Gewinn, EU/Brutto) ----
export type ProgRowKey = 'est' | 'gewst' | 'soli' | 'kist' | 'gesamt' | 'netto'

export interface ProgResultRow {
  key: ProgRowKey
  /** Byte-treues Label (identisch zum Oracle-Result-Panel). */
  lbl: string
  /** Primaerer EUR-Wert der Zeile. */
  value: number
  /** Nur 'gesamt': effektiver Gesamtsteuersatz (%). */
  rate?: number
  /** Nur 'netto': Netto / Monat (round(netto/12)). */
  mon?: number
  /** Summenzeile (Oracle-Klasse "total"): 'gesamt' + 'netto'. */
  total?: boolean
}

export interface ProgResultData {
  /** Panel sichtbar (Oracle rendert es nur bei bruttoFuerResult > 0; sonst Platzhalter-Titel). */
  hasResult: boolean
  /** Der gewaehlte Jahresgewinn (Brutto-Modus: = Eingabe). */
  gewinn: number
  est: number
  gewSt: number
  soli: number
  kiSt: number
  /** est + gewSt + soli + kiSt (= computeEU.ertragSteuer). */
  gesamt: number
  /** max(0, gewinn - gesamt) - byte-treu zu rlProgCalcAll. */
  netto: number
  nettoMon: number
  /** gesamt / gewinn * 100. */
  effRate: number
  /** Gegatete, geordnete Zeilen (EINZIGE Gating-Quelle fuer Komponente UND Differential). */
  rows: ProgResultRow[]
}

/** Result-Panel-Zahlen fuer den gewaehlten Gewinn (EU, Brutto). Spiegelt rlProgCalcAll +
 *  rlProgUpdateResult: ESt/GewSt/Soli/KiSt -> Gesamt -> Netto, mit den Oracle-Sichtbarkeitsgates
 *  (GewSt nur bei gewStOn, Soli nur bei soliOn, KiSt nur bei kiStSatz > 0). Keine Steuerlogik -
 *  alles aus computeEU. */
export function progResult(gewinn: number, p: ProgParams): ProgResultData {
  const r = computeEU({
    gewinn,
    hebesatz: effHebesatz(p.hebesatz),
    verheiratet: p.verheiratet,
    kiStSatz: p.kiStSatz,
    soliOn: p.soliOn,
    gewStOn: p.gewStOn,
    kinder: 0, // Progression zeigt keine GKV -> kinder irrelevant.
  })
  const gesamt = r.ertragSteuer
  const netto = Math.max(0, gewinn - gesamt)
  const nettoMon = Math.round(netto / 12)
  const effRate = gewinn > 0 ? (gesamt / gewinn) * 100 : 0

  const rows: ProgResultRow[] = []
  rows.push({ key: 'est', lbl: 'Einkommensteuer', value: r.est })
  if (p.gewStOn) rows.push({ key: 'gewst', lbl: 'Gewerbesteuer', value: r.gewSt })
  if (p.soliOn) rows.push({ key: 'soli', lbl: 'Solidaritätszuschlag', value: r.soli })
  if (p.kiStSatz > 0) rows.push({ key: 'kist', lbl: 'Kirchensteuer', value: r.kiSt })
  rows.push({ key: 'gesamt', lbl: 'Gesamt Steuern', value: gesamt, rate: effRate, total: true })
  rows.push({ key: 'netto', lbl: 'Netto', value: netto, mon: nettoMon, total: true })

  return {
    hasResult: gewinn > 0,
    gewinn,
    est: r.est,
    gewSt: r.gewSt,
    soli: r.soli,
    kiSt: r.kiSt,
    gesamt,
    netto,
    nettoMon,
    effRate,
    rows,
  }
}

// ---- View (formatierte Strings, von ProgressionChart.tsx verbatim gerendert) ----
const PLACEHOLDER_TITLE = 'Gewinn mit Slider wählen'

export interface ProgRowView {
  key: ProgRowKey
  lbl: string
  valStr: string
  total: boolean
}

export interface ProgView {
  hasResult: boolean
  /** Panel-Titel ("Für X € Jahresgewinn:" bzw. Platzhalter). */
  title: string
  rows: ProgRowView[]
  /** Positions-Dot-Label ("46,7 %") bzw. null (kein Dot). */
  dotPctStr: string | null
}

/** Formatierte, render-fertige Sicht. Reicht dieselben progResult-Zahlen durch die format.ts-
 *  Formatter (€ + NBSP, optisch konsistent zum nativen Kern). Die Zeilen kommen aus progResult.rows
 *  (eine Gating-Quelle), nur die Wert-Strings werden hier formatiert. */
export function buildProgView(gewinn: number, p: ProgParams): ProgView {
  const res = progResult(gewinn, p)
  const dot = progDot(gewinn, p.verheiratet)

  if (!res.hasResult) {
    return { hasResult: false, title: PLACEHOLDER_TITLE, rows: [], dotPctStr: dot ? fmtPct(dot.rate) : null }
  }

  const rows: ProgRowView[] = res.rows.map((row) => {
    let valStr: string
    if (row.key === 'gesamt') valStr = `${fmt(row.value)} (${fmtPct(row.rate ?? 0)})`
    else if (row.key === 'netto') valStr = `${fmt(row.value)} (${fmtM(row.mon ?? 0)})`
    else valStr = fmt(row.value)
    return { key: row.key, lbl: row.lbl, valStr, total: !!row.total }
  })

  return {
    hasResult: true,
    title: `Für ${fmt(res.gewinn)} Jahresgewinn:`,
    rows,
    dotPctStr: dot ? fmtPct(dot.rate) : null,
  }
}

// ===========================================================================================
//  GmbH-Compare-Linie (Chart-Modus 'gmbh', B2 Slice 9)
//  -------------------------------------------------------------------------------------------
//  Byte-treu zur rlProg-Wiki-IIFE (index.html ~Z.8717-8731 Chart + ~Z.8757-8770 Info-Panel):
//  im GmbH-Modus zeichnet das Oracle ZUSAETZLICH zur EU-Eff-Kurve eine orange gestrichelte
//  GmbH-Unternehmenssteuer-Kurve (KSt+SoliK+GewSt via _calcGmbhKorp) + einen orange GmbH-Dot
//  (ohne Text-Label) und blendet unter dem Chart ein Info-Panel mit der Abgeltungsteuer-
//  Rechnung ein. KEINE neue Steuermathematik in der View - alle GmbH-Zahlen kommen aus der
//  byte-treuen Engine `computeGmbhKorp`, die EU-Vergleichswerte aus `progResult`/`computeEU`.
// ===========================================================================================

export interface GmbhCurvePoint {
  /** Stuetzstellen-Gewinn (EUR). */
  g: number
  /** Effektiver GmbH-Unternehmenssteuersatz an dieser Stelle (%). */
  effRate: number
}

/** 201 GmbH-Kurvenpunkte (i = 0..200, g = round(i * MAX_X / STEPS)), effRate via computeGmbhKorp -
 *  byte-treu zur Oracle-Schleife. Hebesatz-Fallback (0 -> 438) ueber effHebesatz (eine Stelle). */
export function progGmbhCurve(p: ProgParams): GmbhCurvePoint[] {
  const heb = effHebesatz(p.hebesatz)
  const pts: GmbhCurvePoint[] = []
  for (let i = 0; i <= PROG_STEPS; i++) {
    const g = Math.round((i * PROG_MAX_X) / PROG_STEPS)
    pts.push({ g, effRate: computeGmbhKorp(g, p.gewStOn, heb).effRate })
  }
  return pts
}

/** GmbH-Positions-Dot: effektiver GmbH-Satz am gewaehlten Gewinn; null ausserhalb 0 < g <= MAX_X
 *  (byte-treu zum Oracle-Gate `gewinn > 0 && gewinn <= maxX`). */
export function progGmbhDot(gewinn: number, p: ProgParams): { rate: number } | null {
  if (!(gewinn > 0 && gewinn <= PROG_MAX_X)) return null
  return { rate: computeGmbhKorp(gewinn, p.gewStOn, effHebesatz(p.hebesatz)).effRate }
}

// ---- Info-Panel (Abgeltungsteuer-Vergleich, byte-treu zu rlProgUpdateResult Z.8757-8770) ----
export interface GmbhInfo {
  /** Gewaehlter Jahresgewinn (Brutto). */
  brutto: number
  /** EU-Gesamtsteuer (= computeEU.ertragSteuer = Oracle rlProgCalcAll.gesamt). */
  euGesamt: number
  /** EU-effektiver Gesamtsatz (%). */
  euEffRate: number
  /** GmbH-Steuer auf Unternehmensebene (computeGmbhKorp.gesamt). */
  gmbhGesamt: number
  /** GmbH-effektiver Unternehmenssteuersatz (%). */
  gmbhEffRate: number
  /** euGesamt - gmbhGesamt (Vorteil GmbH auf Unternehmensebene). */
  diff: number
  /** (brutto - gmbhGesamt) * 0,26375 (Abgeltungsteuer bei Vollausschuettung). */
  abgeltung: number
  /** gmbhGesamt + abgeltung (GmbH-Gesamtbelastung bei Vollausschuettung). */
  gmbhGesamtMitAbg: number
  /** euGesamt - gmbhGesamtMitAbg (> 0: EU spart, < 0: GmbH spart). */
  diffMitAusschuettung: number
}

/** GmbH-Info-Zahlen fuer den gewaehlten Gewinn; null bei gewinn <= 0 (Oracle blendet das Panel dann
 *  aus). Die EU-Vergleichswerte kommen aus `progResult` (computeEU), die GmbH-Werte aus
 *  `computeGmbhKorp` - keine eigene Steuermathematik. */
export function progGmbhInfo(gewinn: number, p: ProgParams): GmbhInfo | null {
  if (!(gewinn > 0)) return null
  const eu = progResult(gewinn, p)
  const gmbh = computeGmbhKorp(gewinn, p.gewStOn, effHebesatz(p.hebesatz))
  const diff = eu.gesamt - gmbh.gesamt
  const abgeltung = (gewinn - gmbh.gesamt) * 0.26375
  const gmbhGesamtMitAbg = gmbh.gesamt + abgeltung
  return {
    brutto: gewinn,
    euGesamt: eu.gesamt,
    euEffRate: eu.effRate,
    gmbhGesamt: gmbh.gesamt,
    gmbhEffRate: gmbh.effRate,
    diff,
    abgeltung,
    gmbhGesamtMitAbg,
    diffMitAusschuettung: eu.gesamt - gmbhGesamtMitAbg,
  }
}

/** Formatter-Schnittstelle fuer den Info-Text (eine Template-Quelle, zwei Darstellungen - wie optView).
 *  Die Komponente reicht format.ts (€ + NBSP) hinein, der Differential-Eval die Oracle-Mirror-
 *  Formatierer (" EUR", "%" mit Punkt). */
export interface GmbhInfoFmt {
  fmt: (n: number) => string
  fmtPct1: (n: number) => string
}

/** Native Formatierung (format.ts) - € + NBSP + Komma, optisch konsistent zum Kern. */
const NATIVE_GMBH_FMT: GmbhInfoFmt = { fmt, fmtPct1: fmtPct }

/**
 * Info-Panel-Text (Abgeltungsteuer-Vergleich) - EINE Template-Quelle. Byte-treu zum textContent des
 * Oracle-`#rlProgChartInfo` (Z.8764-8770), mit korrekten Umlauten (Regel 0b: Oracle hat die ae-Quirks
 * 'Ausschuettung'/'aehnlich', die der Differential beim Lesen normalisiert). Der HTML-Markup des
 * Oracle (<strong>/<span class="warn">) faellt im textContent weg; `&#x2192;` wird zum Pfeil ->.
 */
export function progGmbhInfoText(info: GmbhInfo, f: GmbhInfoFmt): string {
  const ausschuettung =
    info.diffMitAusschuettung > 0
      ? `EU spart ${f.fmt(info.diffMitAusschuettung)}`
      : `GmbH spart ${f.fmt(-info.diffMitAusschuettung)}`
  return (
    `Bei ${f.fmt(info.brutto)} Gewinn: ` +
    `EU zahlt ${f.fmt(info.euGesamt)} (${f.fmtPct1(info.euEffRate)}) Steuern. ` +
    `GmbH zahlt auf Unternehmensebene nur ${f.fmt(info.gmbhGesamt)} (${f.fmtPct1(info.gmbhEffRate)}). ` +
    `Vorteil GmbH (Unternehmensebene): ${f.fmt(info.diff)}/Jahr. ` +
    `Aber: Bei voller Ausschüttung kommen nochmals ~${f.fmt(info.abgeltung)} Abgeltungsteuer (26,375%) dazu ` +
    `→ GmbH gesamt: ${f.fmt(info.gmbhGesamtMitAbg)} (${ausschuettung}). ` +
    `GmbH lohnt sich vor allem bei Thesaurierung (Gewinne im Unternehmen belassen, §34a-ähnlich).`
  )
}

export interface ProgGmbhView {
  /** 201 GmbH-Kurvenpunkte (fuer die orange Polyline). */
  curve: GmbhCurvePoint[]
  /** GmbH-Positions-Dot am gewaehlten Gewinn (null = kein Dot). */
  dot: { rate: number } | null
  /** Info-Panel-Text (€-formatiert) bzw. null bei gewinn <= 0. */
  infoText: string | null
}

/** Render-fertige GmbH-Sicht fuer ProgressionChart.tsx (Chart-Modus 'gmbh'). */
export function buildProgGmbhView(gewinn: number, p: ProgParams): ProgGmbhView {
  const info = progGmbhInfo(gewinn, p)
  return {
    curve: progGmbhCurve(p),
    dot: progGmbhDot(gewinn, p),
    infoText: info ? progGmbhInfoText(info, NATIVE_GMBH_FMT) : null,
  }
}

// ===========================================================================================
//  Top-Widget eu-Modus: Grenzsteuersatz-Kurve + Gesamtlast-Kurve + 42%-Spitzenzone (B2 Slice 10)
//  -------------------------------------------------------------------------------------------
//  Byte-treu zur Isolat-Top-Widget-Zeichenroutine `_drawChart` (index.html ~Z.7647, chartMode
//  'eu', `rlProgChartTop`/`rlProgOnSliderTop`) - dem RICHEREN der zwei Progressions-Widgets.
//  Die native ProgressionChart zeigte bisher die Wiki-Widget-Sicht (Slice 4 + 9); dieser Slice
//  ergaenzt im eu-Modus die drei Top-Widget-Zusatzkurven:
//    - Grenzsteuersatz-Kurve (orange gestrichelt): `_calcGrenzEStSplit` == byte-treue Engine
//      `calcEstGrenzsatzExaktMitSplitting` (Slice 7), NICHT die gerundete `calcEstGrenzsatz`.
//    - Optionale Gesamtlast-Kurve (slate gestrichelt): `_calcAll().gesamt/g*100` ==
//      `computeEU().ertragSteuer/g*100`; nur wenn Extra-Steuern aktiv (gewStOn||soliOn||kiSt>0).
//    - 42%-Spitzenzone: vertikale Grenzlinie + Hintergrund-Band + horizontale 42%-Referenz +
//      Label, an der Spitzensatz-Schwelle (ledig 69.879 / verheiratet 139.758, splitting-doppelt).
//  KEINE neue Steuermathematik (alle Werte aus der bereits differential-bewiesenen Engine).
//
//  GEOMETRIE-ENTSCHEID (bewusst, Display/Scope): Das Top-Widget nutzt im Isolat padT=22 +
//  'GFB (12k)'-Milestones mit dy-Offsets. Die native ProgressionChart bleibt bei der EINEN
//  geteilten Geometrie `PROG_GEOM` (padT=18) - ein Wechsel wuerde die bestehenden, gegen das
//  Wiki-Widget-Oracle (padT=18) bewiesenen Differentiale (Slice 4 + 9 ueber progXPx/progYPx)
//  regressieren. Keine zweite Geometrie-Wahrheit. Diese View liefert reine RATEN; die Komponente
//  projiziert sie ueber PROG_GEOM (padT=18). Der Slice-10-Differential beweist die WERTE: er
//  spiegelt die Top-Widget-Geometrie (padT=22) NUR im Eval, um native Raten + Spreiz-Algorithmus
//  byte-treu gegen das Top-Widget-Oracle zu pruefen.
// ===========================================================================================

/** Spitzensatz-Schwelle (Grenzrate erreicht 42%), byte-treu zu `_drawChart` Z.7757
 *  (`params.verheiratet ? 139758 : 69879`). Splitting verdoppelt die ledige Schwelle. */
export function progSpitzX(verheiratet: boolean): number {
  return verheiratet ? 139758 : 69879
}

/** Gesamtlast-Kurve sichtbar? Byte-treu zu `_drawChart` Z.7725 (`gewStOn||soliOn||kiStSatz>0`). */
export function progShowGesamt(p: ProgParams): boolean {
  return p.gewStOn || p.soliOn || p.kiStSatz > 0
}

export interface GrenzCurvePoint {
  /** Stuetzstellen-Gewinn (EUR). */
  g: number
  /** Ungerundeter Grenzsteuersatz an dieser Stelle (%, Cap 100). */
  rate: number
}

/** 201 Grenzsteuersatz-Kurvenpunkte (i = 0..200, g = round(i*MAX_X/STEPS)), byte-treu zur
 *  Oracle-Schleife Z.7745-7748 (`_calcGrenzEStSplit(gj, verheiratet)`). Haengt NUR von
 *  `verheiratet` ab. KEINE Klemmung auf MAX_Y in der Rate (das macht erst yPx). */
export function progGrenzCurve(verheiratet: boolean): GrenzCurvePoint[] {
  const pts: GrenzCurvePoint[] = []
  for (let i = 0; i <= PROG_STEPS; i++) {
    const g = Math.round((i * PROG_MAX_X) / PROG_STEPS)
    pts.push({ g, rate: calcEstGrenzsatzExaktMitSplitting(g, verheiratet) })
  }
  return pts
}

export interface GesamtCurvePoint {
  g: number
  /** Effektiver GESAMT-Steuersatz (ESt+GewSt+Soli+KiSt)/g*100 an dieser Stelle (%). */
  rate: number
}

/** 201 Gesamtlast-Kurvenpunkte, byte-treu zur Oracle-Schleife Z.7728-7732
 *  (`_calcAll(gk2).gesamt/gk2*100`, g=0 -> 0). Hebesatz-Fallback (0 -> 438) ueber effHebesatz. */
export function progGesamtCurve(p: ProgParams): GesamtCurvePoint[] {
  const heb = effHebesatz(p.hebesatz)
  const pts: GesamtCurvePoint[] = []
  for (let i = 0; i <= PROG_STEPS; i++) {
    const g = Math.round((i * PROG_MAX_X) / PROG_STEPS)
    const gesamt = g > 0 ? gesamtSteuer(g, p, heb) : 0
    pts.push({ g, rate: g > 0 ? (gesamt / g) * 100 : 0 })
  }
  return pts
}

/** Gesamt-Ertragsteuer (ESt+GewSt+Soli+KiSt) eines Gewinns - via computeEU (eine Steuerwahrheit).
 *  `heb` ist der bereits aufgeloeste Hebesatz (effHebesatz), damit Kurve/Dot nicht je Punkt neu
 *  fallbacken. */
function gesamtSteuer(gewinn: number, p: ProgParams, heb: number): number {
  return computeEU({
    gewinn,
    hebesatz: heb,
    verheiratet: p.verheiratet,
    kiStSatz: p.kiStSatz,
    soliOn: p.soliOn,
    gewStOn: p.gewStOn,
    kinder: 0,
  }).ertragSteuer
}

/** Grenz-Positions-Dot (ungerundeter Grenzsatz am gewaehlten Gewinn); null ausserhalb 0<g<=MAX_X
 *  (byte-treu zum Oracle-Gate Z.7750). */
export function progGrenzDot(gewinn: number, verheiratet: boolean): { rate: number } | null {
  if (!(gewinn > 0 && gewinn <= PROG_MAX_X)) return null
  return { rate: calcEstGrenzsatzExaktMitSplitting(gewinn, verheiratet) }
}

/** Gesamtlast-Positions-Dot (effektiver Gesamtsatz); null ausserhalb 0<g<=MAX_X (byte-treu Z.7735).
 *  Nur sinnvoll wenn progShowGesamt(p) - die Komponente blendet ihn sonst aus. */
export function progGesamtDot(gewinn: number, p: ProgParams): { rate: number } | null {
  if (!(gewinn > 0 && gewinn <= PROG_MAX_X)) return null
  return { rate: (gesamtSteuer(gewinn, p, effHebesatz(p.hebesatz)) / gewinn) * 100 }
}

// ---- Anti-Kollisions-Label-Spreizung (byte-treu zu `_drawChart` Z.7787-7797) ----
export type ProgTopLabelRole = 'eff' | 'gesamt' | 'grenz'

export interface ProgTopLabel {
  role: ProgTopLabelRole
  /** Pixel-y der Label-Grundlinie (= yPx(rate) + byte-treuer Offset, von der Komponente gesetzt). */
  y: number
  /** Gerenderter Label-Text (formatter-injiziert: native fmtPct / Eval Oracle-_fmtPct). */
  text: string
}

/**
 * Sortiert die Labels nach y und spreizt sie auf mind. 12px Abstand, dann klemmt jedes in den
 * Zeichenbereich [padT+8, H-padB-2]. Byte-treu zu `_drawChart` Z.7787-7797: erst spreizen
 * (push nach unten), DANN klemmen - in dieser Reihenfolge. Reine Layout-Logik, KEINE Steuer-
 * /Wert-Logik (die Rate steckt schon im uebergebenen y). Die Eingangsreihenfolge (eff, gesamt,
 * grenz) bleibt fuer gleiche y stabil (V8-stabiler Sort, wie das Oracle).
 */
export function spreadLabels(
  items: ProgTopLabel[],
  padT: number,
  padB: number,
  H: number,
): ProgTopLabel[] {
  const sorted = items.map((l) => ({ ...l })).sort((a, b) => a.y - b.y)
  for (let i = 1; i < sorted.length; i++) {
    if (sorted[i].y - sorted[i - 1].y < 12) {
      sorted[i].y = sorted[i - 1].y + 12
    }
  }
  for (const l of sorted) {
    l.y = Math.max(padT + 8, Math.min(H - padB - 2, l.y))
  }
  return sorted
}

/** Byte-treue Pixel-Offsets der Label-Grundlinie relativ zu yPx(rate) (`_drawChart`):
 *  eff -7 (Z.7721), gesamt +14 (Z.7740), grenz +14 (Z.7754). */
export const PROG_TOP_LABEL_OFFSET: Record<ProgTopLabelRole, number> = {
  eff: -7,
  gesamt: 14,
  grenz: 14,
}

export interface ProgTopLabelSpec {
  role: ProgTopLabelRole
  /** Rate (%), deren yPx die Label-Grundlinie (vor Offset) bestimmt. */
  rate: number
  /** Label-Text (formatter-injiziert). */
  text: string
}

/** Formatter fuer die Top-Widget-Label-Texte. Native: fmtPct (Komma+NBSP, optisch konsistent).
 *  Eval-Mirror: Oracle-`_fmtPct` (toFixed(1)+'%', PUNKT, kein Space). */
export type ProgTopPctFmt = (n: number) => string
const NATIVE_TOP_PCT: ProgTopPctFmt = fmtPct

/**
 * Label-Spezifikationen (Rate + Text + Rolle) der bis zu drei Top-Widget-eu-Labels am gewaehlten
 * Gewinn, in Oracle-Push-Reihenfolge (eff, gesamt?, grenz). Leer wenn kein Dot (gewinn<=0 oder
 * >MAX_X). Reine Werte/Texte - die Pixel-y (inkl. Offset, Sort, Spread) macht die Komponente bzw.
 * der Eval ueber spreadLabels (geometrieabhaengig). Byte-treue Texte: eff/grenz = `pct(rate)`,
 * gesamt = `pct(rate) + ' ges.'` (Z.7740).
 */
export function progTopLabelSpecs(
  gewinn: number,
  p: ProgParams,
  pct: ProgTopPctFmt = NATIVE_TOP_PCT,
): ProgTopLabelSpec[] {
  if (!(gewinn > 0 && gewinn <= PROG_MAX_X)) return []
  const heb = effHebesatz(p.hebesatz)
  const effRate = (calcEStMitSplitting(gewinn, p.verheiratet) / gewinn) * 100
  const grenzRate = calcEstGrenzsatzExaktMitSplitting(gewinn, p.verheiratet)
  const specs: ProgTopLabelSpec[] = [{ role: 'eff', rate: effRate, text: pct(effRate) }]
  if (progShowGesamt(p)) {
    const gesamtRate = (gesamtSteuer(gewinn, p, heb) / gewinn) * 100
    specs.push({ role: 'gesamt', rate: gesamtRate, text: `${pct(gesamtRate)} ges.` })
  }
  specs.push({ role: 'grenz', rate: grenzRate, text: pct(grenzRate) })
  return specs
}

export interface ProgTopView {
  /** Grenzsteuersatz-Kurve (201 Punkte) - immer (eu-Modus). */
  grenzCurve: GrenzCurvePoint[]
  /** Gesamtlast-Kurve (201 Punkte) - nur sinnvoll wenn showGesamt. */
  gesamtCurve: GesamtCurvePoint[]
  /** Gesamtlast-Kurve/-Dot sichtbar (Extra-Steuern aktiv)? */
  showGesamt: boolean
  /** Spitzensatz-Schwelle (x-Wert) fuer das 42%-Band/-Linie. */
  spitzX: number
  /** Grenz-Positions-Dot-Rate am gewaehlten Gewinn (null = kein Dot). */
  grenzDot: { rate: number } | null
  /** Gesamtlast-Positions-Dot-Rate (null = kein Dot oder !showGesamt). */
  gesamtDot: { rate: number } | null
  /** Label-Spezifikationen (eff/gesamt?/grenz) in Push-Reihenfolge fuer die Spreizung. */
  labelSpecs: ProgTopLabelSpec[]
}

/** Render-fertige Top-Widget-eu-Sicht fuer ProgressionChart.tsx. Reine Raten/Specs; die Komponente
 *  projiziert sie ueber PROG_GEOM und spreizt die Labels via spreadLabels. */
export function buildProgTopView(gewinn: number, p: ProgParams): ProgTopView {
  const showGesamt = progShowGesamt(p)
  return {
    grenzCurve: progGrenzCurve(p.verheiratet),
    gesamtCurve: showGesamt ? progGesamtCurve(p) : [],
    showGesamt,
    spitzX: progSpitzX(p.verheiratet),
    grenzDot: progGrenzDot(gewinn, p.verheiratet),
    gesamtDot: showGesamt ? progGesamtDot(gewinn, p) : null,
    labelSpecs: progTopLabelSpecs(gewinn, p),
  }
}

// ===========================================================================================
//  Top-Widget gmbh-/compare-Chartmodus + 5-Spalten-Vergleichstabelle + Ziel-Netto (B2 Slice 11)
//  -------------------------------------------------------------------------------------------
//  Byte-/werte-treu zur Isolat-Top-Widget-IIFE (`.rl-prog-card`):
//    - gmbh-Modus: NUR die GmbH-Amber-Kurve (solid, `_drawChart` Z.7689-7704) + GmbH-Result-Grid
//      (KSt/GewSt?/Gesamt/Entnehmbar, `_updateResult` Z.8005-8019) + GmbH-Info (`_gmbhInfoHtml`
//      Z.7909).
//    - compare-Modus: EU-Teal-Kurve + GmbH-Amber gestrichelt (`_drawChart` Z.7770-7783) +
//      5-Spalten-Vergleichstabelle (`_updateResult` Z.7938-7992) + Abgeltung-Info-Card mit Popup
//      (`_compareInfoHtml` Z.7802).
//    - Ziel-Netto-Eingang (`rlProgOnInputMonTop` Z.8198 -> `_findBrutto` Z.7634).
//
//  ⚠️ GmbH-MATHEMATIK: das Top-Widget nutzt die EIGENE `_calcGmbhKorp` Z.7607 (KSt gerundet, GewSt
//  MIT 24.500-Freibetrag, KEIN SoliK) = Engine `computeGmbhKorpTop` - bewusst ABGEGRENZT von der
//  Wiki-`computeGmbhKorp` (Slice 9, oben). KEINE Doppellogik, aber auch keine Gleichsetzung.
//
//  KEINE Steuerlogik im View - alle Zahlen aus der byte-treuen Engine (`computeGmbhKorpTop`,
//  `computeEU`, `findBruttoFuerZielNetto`). Geometrie wie der eu-Modus ueber PROG_GEOM (padT=18);
//  der Differential spiegelt die Top-Widget-padT=22 nur intern (kein Regress).
//
//  FORMAT (Dual-Formatter wie optView/progGmbhInfoText): das Top-Widget nutzt `_fmt` = "... EUR"
//  und `_fmtPct` = toFixed(1)+'%' (PUNKT, kein Space); die Monatsspalten `round(x/12)+' EUR'`. Die
//  Grid-/Info-Zell-Werte werden hier ueber eine `TopFmt`-Schnittstelle erzeugt: die Komponente
//  reicht format.ts (€ + NBSP + Komma) hinein, der Differential-Eval die Oracle-Mirror-Formatierer.
// ===========================================================================================

/** Formatter-Bundle des Top-Widgets (eine Template-Quelle, zwei Darstellungen). */
export interface TopFmt {
  /** `_fmt`: round + de-DE-Gruppierung + Einheit (native "X €", Eval "X EUR"). */
  eur: (n: number) => string
  /** `_fmtPct`: 1 Nachkommastelle (native "x,y %", Eval "x.y%"). */
  pct: (n: number) => string
  /** Monatsspalte: round(JAHRESwert / 12) + Einheit (native "X €", Eval "X EUR"). */
  mon: (jahr: number) => string
}

/** Native Formatierung (format.ts) - € + NBSP + Komma, optisch konsistent zum Kern. */
export const NATIVE_TOP_FMT: TopFmt = {
  eur: fmt,
  pct: fmtPct,
  mon: (jahr) => fmt(Math.round(jahr / 12)),
}

// ---- GmbH-Top-Kurve + Dot (gmbh solid / compare gestrichelt; gleiche Werte, andere Linie) ----

/** 201 GmbH-Top-Kurvenpunkte (effRate via `computeGmbhKorpTop`, byte-treu zu `_drawChart` Z.7692-7695
 *  / Z.7772-7775). Hebesatz-Fallback (0 -> 438) ueber effHebesatz (eine Stelle). */
export function progGmbhTopCurve(p: ProgParams): GmbhCurvePoint[] {
  const heb = effHebesatz(p.hebesatz)
  const pts: GmbhCurvePoint[] = []
  for (let i = 0; i <= PROG_STEPS; i++) {
    const g = Math.round((i * PROG_MAX_X) / PROG_STEPS)
    pts.push({ g, effRate: computeGmbhKorpTop(g, p.gewStOn, heb).effRate })
  }
  return pts
}

/** GmbH-Top-Positions-Dot (effektiver Top-GmbH-Satz); null ausserhalb 0 < g <= MAX_X (byte-treu zum
 *  Oracle-Gate `posX && gewinn > 0`). */
export function progGmbhTopDot(gewinn: number, p: ProgParams): { rate: number } | null {
  if (!(gewinn > 0 && gewinn <= PROG_MAX_X)) return null
  return { rate: computeGmbhKorpTop(gewinn, p.gewStOn, effHebesatz(p.hebesatz)).effRate }
}

// ---- gmbh-Modus Result-Grid (KSt / GewSt? / Gesamt (eff%) / Entnehmbares Kapital) ----

export interface GmbhTopResultData {
  hasResult: boolean
  kst: number
  gewSt: number
  gesamt: number
  effRate: number
  /** gewinn - gesamt (entnehmbares Kapital auf Unternehmensebene). */
  entnehmbar: number
}

/** GmbH-Top-Result-Zahlen fuer den gewaehlten Gewinn. Byte-treu zu `_updateResult` (gmbh-Zweig
 *  Z.8005-8016). Hebesatz-Fallback ueber effHebesatz. */
export function progGmbhTopResult(gewinn: number, p: ProgParams): GmbhTopResultData {
  const r = computeGmbhKorpTop(gewinn, p.gewStOn, effHebesatz(p.hebesatz))
  return {
    hasResult: gewinn > 0,
    kst: r.kst,
    gewSt: r.gewSt,
    gesamt: r.gesamt,
    effRate: r.effRate,
    entnehmbar: gewinn - r.gesamt,
  }
}

/** Eine Grid-Zeile: Label + Wert-Zellen (gmbh: [Jahr, Mon]; compare: [EU-Jahr, EU-Mon, GmbH-Jahr,
 *  GmbH-Mon]). Die DOM-Reihenfolge ist [lbl, ...cells] - die Komponente rendert die Zeile, der
 *  Differential flacht via flattenGridCells ab. */
export interface GridRow {
  lbl: string
  cells: string[]
  total?: boolean
}

/** Flacht Grid-Zeilen in die DOM-Zell-Reihenfolge ab (querySelectorAll-Dokumentordnung:
 *  je Zeile lbl, dann die Wertzellen). Vom Differential genutzt. */
export function flattenGridCells(rows: GridRow[]): string[] {
  return rows.flatMap((row) => [row.lbl, ...row.cells])
}

/** GmbH-Result-Grid-Zeilen (byte-treu zum gmbh-Zweig). GewSt nur bei gewStOn. */
export function gmbhTopResultRows(d: GmbhTopResultData, p: ProgParams, f: TopFmt): GridRow[] {
  const rows: GridRow[] = [
    { lbl: 'Körperschaftsteuer (15%)', cells: [f.eur(d.kst), f.mon(d.kst)] },
  ]
  if (p.gewStOn) rows.push({ lbl: 'Gewerbesteuer', cells: [f.eur(d.gewSt), f.mon(d.gewSt)] })
  rows.push({ lbl: `Gesamt (${f.pct(d.effRate)} eff.)`, cells: [f.eur(d.gesamt), f.mon(d.gesamt)], total: true })
  rows.push({ lbl: 'Entnehmbares Kapital', cells: [f.eur(d.entnehmbar), f.mon(d.entnehmbar)], total: true })
  return rows
}

// ---- gmbh-Modus Info-Text (_gmbhInfoHtml textContent) ----

/** GmbH-Info-Text (Unternehmensebene + Abgeltungsteuer-Hinweis), byte-treu zum textContent von
 *  `_gmbhInfoHtml` (Z.7913-7918). Korrekte Umlaute (Oracle-ae-Quirk 'Ausschuettung'). null bei
 *  gewinn <= 0 (Grid+Info dann leer). */
export function progGmbhTopInfoText(gewinn: number, p: ProgParams, f: TopFmt): string | null {
  if (!(gewinn > 0)) return null
  const r = computeGmbhKorpTop(gewinn, p.gewStOn, effHebesatz(p.hebesatz))
  const abg = (gewinn - r.gesamt) * 0.26375
  return (
    `GmbH - Unternehmensebene: KSt + GewSt = ${f.eur(r.gesamt)} (${f.pct(r.effRate)}). ` +
    `Bei voller Ausschüttung: +${f.eur(abg)} Abgeltungsteuer (26,375%). ` +
    `Entnommener Betrag: ${f.eur(gewinn - r.gesamt)}/Jahr.`
  )
}

// ---- compare-Modus 5-Spalten-Result-Grid (Steuerart | EU/Jahr | EU/Mon | GmbH/Jahr | GmbH/Mon) ----

export interface CompareResultData {
  hasResult: boolean
  eu: { est: number; gewSt: number; soli: number; kiSt: number; gesamt: number; netto: number; effRate: number }
  gmbh: { kst: number; gewSt: number; gesamt: number; entnehmbar: number }
}

/** compare-Result-Zahlen: EU (computeEU + max(0,...)-Netto) gegen GmbH-Top (computeGmbhKorpTop).
 *  Byte-treu zu `_updateResult` (compare-Zweig). */
export function progCompareResult(gewinn: number, p: ProgParams): CompareResultData {
  const heb = effHebesatz(p.hebesatz)
  const eu = computeEU({
    gewinn, hebesatz: heb, verheiratet: p.verheiratet,
    kiStSatz: p.kiStSatz, soliOn: p.soliOn, gewStOn: p.gewStOn, kinder: 0,
  })
  const g = computeGmbhKorpTop(gewinn, p.gewStOn, heb)
  return {
    hasResult: gewinn > 0,
    eu: {
      est: eu.est, gewSt: eu.gewSt, soli: eu.soli, kiSt: eu.kiSt,
      gesamt: eu.ertragSteuer, netto: Math.max(0, gewinn - eu.ertragSteuer),
      effRate: gewinn > 0 ? (eu.ertragSteuer / gewinn) * 100 : 0,
    },
    gmbh: { kst: g.kst, gewSt: g.gewSt, gesamt: g.gesamt, entnehmbar: gewinn - g.gesamt },
  }
}

/** Statische GmbH-Spalten-Zellen fuer Soli/KiSt (im GmbH-Pfad nicht anwendbar), byte-treu zum Oracle:
 *  Soli -> "inkl. KSt" / "-"; KiSt -> "-" / "-". */
const GMBH_INKL_KST = 'inkl. KSt'
const GMBH_DASH = '-'

/** compare-Result-Grid-Zeilen (5 Spalten), byte-treu zur DOM-Reihenfolge. Gating: GewSt nur bei
 *  gewStOn, Soli nur bei soliOn, KiSt nur bei kiStSatz > 0. */
export function compareResultRows(d: CompareResultData, p: ProgParams, f: TopFmt): GridRow[] {
  const { eu, gmbh } = d
  const rows: GridRow[] = [
    { lbl: 'Einkommensteuer / KSt (15%)', cells: [f.eur(eu.est), f.mon(eu.est), f.eur(gmbh.kst), f.mon(gmbh.kst)] },
  ]
  if (p.gewStOn) rows.push({ lbl: 'Gewerbesteuer', cells: [f.eur(eu.gewSt), f.mon(eu.gewSt), f.eur(gmbh.gewSt), f.mon(gmbh.gewSt)] })
  if (p.soliOn) rows.push({ lbl: 'Solidaritätszuschlag', cells: [f.eur(eu.soli), f.mon(eu.soli), GMBH_INKL_KST, GMBH_DASH] })
  if (p.kiStSatz > 0) rows.push({ lbl: 'Kirchensteuer', cells: [f.eur(eu.kiSt), f.mon(eu.kiSt), GMBH_DASH, GMBH_DASH] })
  rows.push({ lbl: 'Steuern gesamt', cells: [f.eur(eu.gesamt), f.mon(eu.gesamt), f.eur(gmbh.gesamt), f.mon(gmbh.gesamt)], total: true })
  rows.push({ lbl: 'Netto', cells: [f.eur(eu.netto), f.mon(eu.netto), f.eur(gmbh.entnehmbar), f.mon(gmbh.entnehmbar)], total: true })
  return rows
}

// ---- compare-Modus Abgeltung-Info-Card (_compareInfoHtml) ----

export interface CompareInfoData {
  hasResult: boolean
  brutto: number
  euGesamt: number
  euEffRate: number
  euNetto: number
  gmbhGesamt: number
  gmbhEffRate: number
  /** brutto - gmbhGesamt (entnommen bei Vollausschuettung). */
  entnGmbh: number
  /** entnGmbh * 0,26375 (Abgeltungsteuer). */
  abg: number
  /** gmbhGesamt + abg (GmbH-Gesamtbelastung bei Vollausschuettung). */
  gGesVoll: number
  /** euGesamt - gGesVoll (> 0: EU spart bei Vollausschuettung). */
  diffVoll: number
  /** euGesamt - gmbhGesamt (> 0: GmbH spart bei Thesaurierung). */
  diffThes: number
}

/** compare-Info-Zahlen, byte-treu zu `_compareInfoHtml` (Z.7802-7811). null bei gewinn <= 0. */
export function progCompareInfo(gewinn: number, p: ProgParams): CompareInfoData | null {
  if (!(gewinn > 0)) return null
  const heb = effHebesatz(p.hebesatz)
  const eu = computeEU({
    gewinn, hebesatz: heb, verheiratet: p.verheiratet,
    kiStSatz: p.kiStSatz, soliOn: p.soliOn, gewStOn: p.gewStOn, kinder: 0,
  })
  const euGesamt = eu.ertragSteuer
  const euNetto = Math.max(0, gewinn - euGesamt)
  const euEffRate = (euGesamt / gewinn) * 100
  const g = computeGmbhKorpTop(gewinn, p.gewStOn, heb)
  const entnGmbh = gewinn - g.gesamt
  const abg = entnGmbh * 0.26375
  const gGesVoll = g.gesamt + abg
  return {
    hasResult: true,
    brutto: gewinn,
    euGesamt, euEffRate, euNetto,
    gmbhGesamt: g.gesamt, gmbhEffRate: g.effRate,
    entnGmbh, abg, gGesVoll,
    diffVoll: euGesamt - gGesVoll,
    diffThes: euGesamt - g.gesamt,
  }
}

export interface CompareInfoView {
  /** Kontextzeile "Grundlage: X Jahresgewinn" + Tabellen-Jahresgewinn-Zelle (beide _fmt(brutto)). */
  bruttoStr: string
  euGesamtStr: string
  gmbhGesamtStr: string
  euEffStr: string
  gmbhEffStr: string
  /** "X EUR"/"X €" (Netto/Monat, round(netto/12)). */
  euNettoMonStr: string
  gmbhNettoMonStr: string
  /** "+X EUR"/"+X €" (Abgeltungsteuer bei Vollausschuettung). */
  abgStr: string
  gGesVollStr: string
  /** "0 EUR (kein Entzug)" / "0 € (kein Entzug)" (Szenario 2). */
  keinEntzugStr: string
  /** "EU spart X/Jahr" bzw. "GmbH spart X/Jahr" (Vollausschuettung). */
  winnerVoll: string
  /** "GmbH spart X/Jahr" bzw. "EU spart X/Jahr" (Thesaurierung). */
  winnerThes: string
}

/** Render-fertige compare-Info-Card-Strings (Dual-Formatter). euNettoMon/gmbhNettoMon = round(/12)
 *  via f.mon. Winner-Texte byte-treu zu Z.7881-7902. */
export function buildCompareInfoView(d: CompareInfoData, f: TopFmt): CompareInfoView {
  const winnerVoll = d.diffVoll >= 0
    ? `EU spart ${f.eur(d.diffVoll)}/Jahr`
    : `GmbH spart ${f.eur(-d.diffVoll)}/Jahr`
  const winnerThes = d.diffThes >= 0
    ? `GmbH spart ${f.eur(d.diffThes)}/Jahr`
    : `EU spart ${f.eur(-d.diffThes)}/Jahr`
  return {
    bruttoStr: f.eur(d.brutto),
    euGesamtStr: f.eur(d.euGesamt),
    gmbhGesamtStr: f.eur(d.gmbhGesamt),
    euEffStr: f.pct(d.euEffRate),
    gmbhEffStr: f.pct(d.gmbhEffRate),
    euNettoMonStr: f.mon(d.euNetto),
    gmbhNettoMonStr: f.mon(d.entnGmbh), // round(entnGmbh / 12)
    abgStr: `+${f.eur(d.abg)}`,
    gGesVollStr: f.eur(d.gGesVoll),
    keinEntzugStr: `${f.eur(0)} (kein Entzug)`,
    winnerVoll,
    winnerThes,
  }
}

/** Geordnete `.rl-cmp-val`-Zell-Strings der Info-Card (DOM-Reihenfolge, byte-treu zu
 *  `_compareInfoHtml`). Vom Differential gegen die gerenderten Oracle-Zellen geprueft. */
export function compareInfoValStrings(v: CompareInfoView): string[] {
  return [
    v.bruttoStr, v.bruttoStr,            // Jahresgewinn (EU | GmbH)
    v.euGesamtStr, v.gmbhGesamtStr,      // Steuern gesamt
    v.euEffStr, v.gmbhEffStr,            // Eff. Steuersatz
    v.euNettoMonStr, v.gmbhNettoMonStr,  // Netto/Monat
    '-', v.abgStr,                       // Szenario 1: + Abgeltungsteuer (EU "-" | GmbH "+X")
    '-', v.gGesVollStr,                  // GmbH gesamt (EU "-" | GmbH)
    '-', v.keinEntzugStr,                // Szenario 2: + Abgeltungsteuer (EU "-" | GmbH "0 ... (kein Entzug)")
  ]
}

// ---- Ziel-Netto-Eingang (rlProgOnInputMonTop -> _findBrutto, capped 300.000) ----

/** Ziel-Monatsnetto -> benoetigter Jahresgewinn (Brutto), gekappt bei MAX_X. Byte-treu zu
 *  `rlProgOnInputMonTop` (Z.8198-8201): `Math.min(_findBrutto(monNetto * 12, params), 300000)`.
 *  Hebesatz-Fallback ueber effHebesatz. */
export function progZielNettoBrutto(monNetto: number, p: ProgParams): number {
  const brutto = findBruttoFuerZielNetto(
    monNetto * 12, p.verheiratet, p.kiStSatz, p.soliOn, p.gewStOn, effHebesatz(p.hebesatz),
  )
  return Math.min(brutto, PROG_MAX_X)
}
