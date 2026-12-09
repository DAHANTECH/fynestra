/**
 * vergleichView - reine Anzeige-Projektion der Sektion "Vergleich & Planung" (B2 Slice 8):
 * Faustformeln + EU-vs-GmbH-Strukturvergleich + 4%-Regel. Ersetzt die `.rl-ff-struct-row`
 * der iframe-Isolat-UI durch native React/TS-Sektionen unter dem Steuer-Optimizer.
 *
 * KEINE Steuermathematik hier - alles kommt aus der bereits differential-bewiesenen Engine
 * (`lib/tax/estimate2026`) bzw. der nativen Kern-Projektion (`kernView.kernResult`):
 *  - Faustformeln: reine Anzeige-Mathematik (Gewinn x 0,5 / 12, Ertragsteuer / 12) + die schon
 *    projizierten Kern-Größen (ertragSteuer, USt-Rücklage, Gesamt-Rücklage = monatsRuecklage).
 *  - Strukturvergleich (EU-Modus): `calcGmbH` (Vollausschuettungs-Vergleich, schon byte-treu in der
 *    Engine) gegen die EU-Ertragsteuer. (GmbH-Modus): `computeEU` mit erzwungener GewSt (das Oracle
 *    vergleicht im GmbH-Modus gegen den hypothetischen EU-Fall MIT GewSt) gegen die GmbH-Gesamtsteuer.
 *    KEIN `_calcGmbhKorp` - das gehört zur erweiterten Progression (eigener Slice), nicht hierher.
 *  - 4%-Regel: reine Kapitalmarkt-Anzeige-Mathematik (Lebenshaltung x 300, Zinseszins 7% p.a.) auf
 *    dem Kern-Netto - keine Steuerlogik.
 *
 * EIN Text-Template, ZWEI Formatierungen (wie optView/progView): die einzige bewusste Oracle-
 * Eigenheit ist der Strukturvergleich-Prozentsatz. Das Isolat rendert dort den ROHEN JS-Wert
 * (`einzelEffPct + '%'` -> "46.7%", Punkt, kein NBSP) statt des sauberen `fmtPct`. Die native
 * Komponente zeigt korrekt "46,7 %" (`NATIVE_VGL_FMT.pctRaw = fmtPct`), der Differential-Eval
 * spiegelt das Oracle-Roh-Format (`pctRaw = n + '%'`) und vergleicht 1:1 gegen das Isolat-DOM.
 * Alle anderen Werte nutzen die geteilten Formatter (format.ts == Isolat-`fmt`/`fmtM`/`fmtPct`).
 */
import { computeEU, calcGmbH } from '@/lib/tax/estimate2026'
import { kernResult, effectiveGewinn, effHebesatz, type KernInput } from './kernView'
import { fmt, fmtM, fmtPct } from './format'

// ---- Formatter-Schnittstelle (eine Template-Quelle, zwei Darstellungen) ----
export interface VglFmt {
  /** Ganzzahl-Euro ("48.984 €") - native UND Oracle identisch (format.ts == Isolat-fmt). */
  fmt: (n: number) => string
  /** Monatswert ("4.082 €/Mon") - native UND Oracle identisch. */
  fmtM: (n: number) => string
  /** Faustformel-Ertragsteuerquote ("46,7 %") - native UND Oracle identisch (Isolat nutzt hier fmtPct). */
  fmtPct: (n: number) => string
  /** Strukturvergleich-Prozent: native "46,7 %" (fmtPct), Oracle-Mirror "46.7%" (roher JS-Wert). */
  pctRaw: (n: number) => string
}

/** Native Formatierung: € + NBSP + Komma durchgehend, auch für den Strukturvergleich-Prozent
 *  (sauberer als die Oracle-Roh-Anzeige "46.7%"). */
export const NATIVE_VGL_FMT: VglFmt = { fmt, fmtM, fmtPct, pctRaw: fmtPct }

/** Effektivquote in % auf 1 Nachkommastelle - byte-treu zum Oracle (`Math.round(x*1000)/10`).
 *  base <= 0 -> 0 (kein NaN). */
function pct1(value: number, base: number): number {
  return base > 0 ? Math.round((value / base) * 1000) / 10 : 0
}

// ---- Faustformeln (byte-treu zu rlFaustformel, EU- und GmbH-Pfad) ----
export interface FfRow {
  label: string
  /** Formatierter Wert. Leer = reine Hinweiszeile ohne Wertspalte (wird im Differential uebersprungen). */
  valStr: string
  hint?: string
  /** Tonung der Wertspalte (Puffer-Ampel bzw. GF-Netto). */
  tone?: 'ok' | 'warn'
}

export interface FfBlock {
  title?: string
  badge?: string
  rows: FfRow[]
  /** Summenzeile (Gesamt zurücklegen). */
  totalLabel?: string
  totalValStr?: string
}

export interface FaustformelView {
  blocks: FfBlock[]
  /** GmbH-Schwellen-Hinweis (nur EU-Modus, gewinn >= 80.000). null = nicht angezeigt. */
  gmbhHint: string | null
}

const GMBH_SCHWELLE = 80000

/** Faustformel-Projektion. Reicht den Roh-`kernResult` + reine Anzeige-Mathematik durch die
 *  injizierte `VglFmt`. EU: 50%-Regel/USt/Gesamtbedarf (+ 80k-Schwellen-Hinweis). GmbH:
 *  Gesellschafts-/GF-/Gesamtbedarf-Bloecke. */
export function buildFaustformel(input: KernInput, f: VglFmt): FaustformelView {
  const res = kernResult(input)
  const gewinn = effectiveGewinn(input)
  const ustMon = res.ust.mon
  const totalMon = res.monatsRuecklage

  if (res.mode === 'gmbh') {
    const corpMonStr = f.fmtM(Math.round(res.corpTax / 12))
    const gfEstMonStr = f.fmtM(Math.round(res.gfEst.total / 12))
    const gfNetto = Math.max(0, input.gfGehalt - res.gfEst.total)
    const gfNettoMonStr = f.fmtM(Math.round(gfNetto / 12))
    return {
      blocks: [
        {
          title: 'GmbH-Steuern (Gesellschaft)',
          rows: [
            { label: 'GmbH-Gewinn (nach GF-Gehalt)', valStr: f.fmt(res.gmbhGewinn) },
            { label: 'KSt + GewSt + Soli / Monat', valStr: corpMonStr, hint: 'zurückhalten' },
          ],
        },
        {
          title: 'GF-Ebene (persönlich)',
          rows: [
            { label: 'GF-Gehalt', valStr: f.fmt(input.gfGehalt), hint: 'Betriebsausgabe der GmbH' },
            { label: 'GF-ESt / Monat', valStr: gfEstMonStr, hint: 'zurückhalten' },
            { label: 'GF Netto', valStr: f.fmt(gfNetto), tone: 'ok', hint: `= ${gfNettoMonStr} / Mon` },
          ],
        },
        {
          title: 'Gesamtbedarf pro Monat',
          rows: [
            { label: 'Corp. Steuern (KSt + GewSt + Soli)', valStr: corpMonStr },
            { label: 'GF-Einkommensteuer', valStr: gfEstMonStr },
            { label: 'USt-Rücklage', valStr: f.fmtM(ustMon) },
          ],
          totalLabel: 'Gesamt zurücklegen',
          totalValStr: f.fmtM(totalMon),
        },
      ],
      gmbhHint: null,
    }
  }

  // EU-Pfad
  const ertragSteuer = res.ertragSteuer
  const effRate = res.zone.effRate // = ertragSteuer / gewinn * 100 (byte-treu, gewinn-gated in kernResult)
  const regel50 = Math.round((gewinn * 0.5) / 12)
  const tatsaechl = Math.round(ertragSteuer / 12)
  const puffer = gewinn > 0 && regel50 >= tatsaechl
  const tatsaechlStr = f.fmtM(tatsaechl)
  const ustMonStr = f.fmtM(ustMon)

  // 80k-Schwelle: möglicher Jahresvorteil bei Thesaurierung (Einzel-Ertragsteuer - GmbH-Körperschaft).
  const gmbhVorteilRet = ertragSteuer - calcGmbH(gewinn, effHebesatz(input.hebesatz)).corpTax
  const gmbhHint =
    gewinn >= GMBH_SCHWELLE
      ? `⚠️ GmbH-Schwelle erreicht: Bei ${f.fmt(gewinn)} Gewinn lohnt sich die GmbH-Prüfung. Möglicher Jahresvorteil bis ${f.fmt(Math.max(0, gmbhVorteilRet))} (Thesaurierung).`
      : null

  return {
    blocks: [
      {
        badge: '50 % als Modellannahme',
        rows: [
          { label: 'Deine Ertragsteuerquote', valStr: gewinn > 0 ? f.fmtPct(effRate) : '-', hint: 'ESt + GewSt + Soli' },
          { label: 'Faustregel: 50% zurück', valStr: f.fmtM(regel50), hint: 'pro Monat' },
          { label: 'Tatsächlich fällig', valStr: tatsaechlStr, tone: puffer ? 'ok' : 'warn', hint: puffer ? '✓ Puffer vorhanden' : '⚠ Puffer prüfen' },
        ],
      },
      {
        title: 'USt-Rücklage',
        rows: [
          { label: 'USt monatlich zurückhalten', valStr: ustMonStr },
          { label: 'Durchlaufposten - gehört dem Finanzamt, nicht dir', valStr: '' },
        ],
      },
      {
        title: 'Gesamtbedarf pro Monat',
        rows: [
          { label: 'Ertragsteuern', valStr: tatsaechlStr },
          { label: 'USt-Rücklage', valStr: ustMonStr },
        ],
        totalLabel: 'Gesamt zurücklegen',
        totalValStr: f.fmtM(totalMon),
      },
    ],
    gmbhHint,
  }
}

/** Geordnete Liste aller sichtbaren Faustformel-Wertspalten (`.rl-ff-row-val` + `.rl-ff-total-val`
 *  in DOM-Reihenfolge) - der Differential vergleicht genau diese Strings gegen das Isolat-DOM. Reine
 *  Hinweiszeilen (valStr === '') werden uebersprungen (haben im Isolat keine Wertspalte). */
export function faustformelValueStrings(view: FaustformelView): string[] {
  const out: string[] = []
  for (const b of view.blocks) {
    for (const r of b.rows) if (r.valStr !== '') out.push(r.valStr)
    if (b.totalValStr !== undefined) out.push(b.totalValStr)
  }
  return out
}

// ---- Strukturvergleich (byte-treu zu rlGmbhRows / rlGmbhBoxTitle / rlGmbhBoxBadge) ----
export interface StrukturRow {
  label: string
  valStr: string
  tone?: 'ok' | 'warn'
}

export interface StrukturView {
  title: string
  badge: string
  rows: StrukturRow[]
  /** Platzhaltertext statt Zeilen (GmbH-Modus bei gewinn <= 0). leer = Zeilen zeigen. */
  placeholder: string
}

/** Strukturvergleich-Projektion. EU-Modus: GmbH-Vergleich (Vollausschuettung + Thesaurierung) gegen
 *  die EU-Ertragsteuer. GmbH-Modus: hypothetischer EU-Fall (MIT GewSt) gegen die GmbH-Gesamtsteuer. */
export function buildStruktur(input: KernInput, f: VglFmt): StrukturView {
  const res = kernResult(input)
  const gewinn = effectiveGewinn(input)
  const heb = effHebesatz(input.hebesatz)

  if (res.mode === 'gmbh') {
    // Hypothetischer EU-Fall MIT erzwungener GewSt (Oracle: calcGewSt(gewinn, hebesatz, true)).
    const euComp = computeEU({
      gewinn,
      hebesatz: heb,
      verheiratet: input.verheiratet,
      kiStSatz: input.kiStSatz,
      soliOn: input.soliOn,
      gewStOn: true,
      kinder: 0,
    })
    const euGesamt = euComp.ertragSteuer
    const totalTax = res.corpTax + res.gfEst.total
    const gmbhVorteil = euGesamt - totalTax // positiv = GmbH günstiger
    const badge = gewinn > 0 ? (gmbhVorteil > 0 ? `GmbH spart ${f.fmt(gmbhVorteil)}/Jahr` : 'Einzelunternehmen günstiger') : 'Gewinn eingeben'
    if (gewinn <= 0) {
      return { title: 'EU-Vergleich', badge, rows: [], placeholder: 'Gewinn eingeben um den EU-Vergleich zu berechnen.' }
    }
    return {
      title: 'EU-Vergleich',
      badge,
      placeholder: '',
      rows: [
        { label: 'GmbH (aktuell): KSt + GewSt + Soli + GF-ESt', valStr: `${f.fmt(totalTax)} (${f.pctRaw(pct1(totalTax, gewinn))})` },
        { label: 'Einzelunternehmen (hypothetisch): ESt + GewSt + Soli + KiSt', valStr: `${f.fmt(euGesamt)} (${f.pctRaw(pct1(euGesamt, gewinn))})` },
        { label: 'Differenz (+ = GmbH günstiger)', valStr: `${gmbhVorteil > 0 ? '+' : ''}${f.fmt(gmbhVorteil)}/Jahr`, tone: gmbhVorteil > 0 ? 'ok' : 'warn' },
      ],
    }
  }

  // EU-Modus: GmbH-Vergleich (Vollausschuettung).
  const ertragSteuer = res.ertragSteuer
  const gmbh = calcGmbH(gewinn, heb)
  const vorteilDist = ertragSteuer - gmbh.totalDistributed
  const vorteilRet = ertragSteuer - gmbh.corpTax
  return {
    title: 'GmbH-Vergleich',
    badge: 'ab 80.000 EUR Gewinn relevant',
    placeholder: '',
    rows: [
      { label: 'Einzelunternehmen - ESt + GewSt + Soli + KiSt', valStr: `${f.fmt(ertragSteuer)} (${f.pctRaw(pct1(ertragSteuer, gewinn))})` },
      { label: 'GmbH - KSt 15% + Soli auf KSt + GewSt (kein Freibetrag)', valStr: `${f.fmt(gmbh.corpTax)} (${f.pctRaw(pct1(gmbh.corpTax, gewinn))})` },
      { label: 'GmbH - KapESt 25% + Soli auf Dividende (Vollausschüttung)', valStr: f.fmt(gmbh.divTax + gmbh.soliDiv) },
      { label: 'GmbH Gesamt bei Vollausschüttung', valStr: `${f.fmt(gmbh.totalDistributed)} (${f.pctRaw(pct1(gmbh.totalDistributed, gewinn))})` },
      { label: 'Differenz Vollausschüttung (+ = GmbH günstiger)', valStr: `${vorteilDist > 0 ? '+' : ''}${f.fmt(vorteilDist)}/Jahr`, tone: vorteilDist > 0 ? 'ok' : 'warn' },
      { label: 'Differenz Thesaurierung / Nicht-Ausschüttung (+ = GmbH günstiger)', valStr: `${vorteilRet > 0 ? '+' : ''}${f.fmt(vorteilRet)}/Jahr`, tone: vorteilRet > 0 ? 'ok' : 'warn' },
    ],
  }
}

// ---- 4%-Regel (byte-treu zu rl4Prozent) ----
const EURO = String.fromCharCode(0x20ac)

/** 4%-Regel nutzt im Isolat ein REGULAERES Leerzeichen + € (NICHT das NBSP von format.ts) -
 *  byte-treu repliziert, damit der Differential 1:1 gegen das Isolat-DOM passt. */
function eur4(n: number): string {
  return Math.round(n).toLocaleString('de-DE') + ' ' + EURO
}

/** Kern-Netto/Monat für die 4%-Regel: EU -> Netto verfuegbar, GmbH -> GF-Netto. Bereits max(0,..)
 *  aus kernResult (byte-treu zur angezeigten rlNettoMon, die rl4Prozent als Sparbasis liest). */
export function kernNettoMon(input: KernInput): number {
  const res = kernResult(input)
  return res.mode === 'gmbh' ? res.gfNettoMon : res.nettoMon
}

export interface VierProzentView {
  /** Ergebnisblock sichtbar (Lebenshaltung >= 100/Mon) - byte-treu zum Oracle-Gate. */
  show: boolean
  zielVermStr: string
  entnahmeStr: string
  /** "ca. X Jahre" | "> 50 Jahre" | "Sparrate eingeben". */
  jahreStr: string
  /** Annahme-Hinweis (Investitionsrate + ETF-Rendite) - leer wenn keine Sparrate. */
  hint: string
}

/** 4%-Regel-Projektion byte-treu zu rl4Prozent: Ziel-Kapital = Lebenshaltung x 12 / 0,04, Entnahme =
 *  Lebenshaltung/Mon, "Erreichbar in" via Zinseszins (7% p.a., monatlich) auf der Sparrate
 *  (Kern-Netto x Sparquote). Reine Kapitalmarkt-Anzeige-Mathematik - keine Steuerlogik. */
export function buildVierProzent(nettoMon: number, lkMon: number, sparquote: number): VierProzentView {
  if (lkMon < 100) {
    return { show: false, zielVermStr: '', entnahmeStr: '', jahreStr: '', hint: '' }
  }
  const lkJahr = lkMon * 12
  const benoetigtes = Math.round(lkJahr / 0.04)
  const zielVermStr = eur4(benoetigtes)
  const entnahmeStr = lkMon.toLocaleString('de-DE') + ' ' + EURO + '/Mon'

  const investMon = (nettoMon * sparquote) / 100
  let jahreStr: string
  let hint: string
  if (investMon > 0) {
    const r = 0.07 / 12 // historische Weltmarkt-ETF-Rendite vor Inflation
    let jahre = 0
    let verm = 0
    while (verm < benoetigtes && jahre < 600) {
      verm = (verm + investMon) * (1 + r)
      jahre++
    }
    const jahreFull = Math.ceil(jahre / 12)
    jahreStr = jahreFull <= 50 ? 'ca. ' + jahreFull + ' Jahre' : '> 50 Jahre'
    // Umlaut korrigiert ggue. Isolat ("Ertrage" -> "Erträge", Regel 0b); das Nicht-Umlaut-Wort
    // "Historischnitt" bleibt verbatim (minimale Divergenz). Zahlen byte-treu (reguläres
    // Leerzeichen + €). Der Differential normalisiert die EINE Oracle-Umlaut-Eigenheit.
    hint = 'Annahme: ' + Math.round(investMon).toLocaleString('de-DE') + ' ' + EURO + '/Mon investiert, 7% ETF-Rendite p.a. (Weltmarkt-Historischnitt). Reinvestition aller Erträge.'
  } else {
    jahreStr = 'Sparrate eingeben'
    hint = ''
  }
  return { show: true, zielVermStr, entnahmeStr, jahreStr, hint }
}
