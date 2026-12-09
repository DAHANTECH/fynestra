/**
 * kernView - reine Anzeige-Projektion des nativen Kern-Rechners (B2 Slice 1 + 2).
 *
 * ZWEI Ebenen, bewusst getrennt:
 *  - `kernResult(input)`  -> die ANZEIGE-ZAHLEN nach Anzeige-Transform (max(0,..), /12-Rundung,
 *     Leer-Regel, USt-Zusammenfuehrung). Diese Zahlen werden gegen das Isolat-Oracle
 *     differential-bewiesen (scripts/verify-calculator-native-differential.py +
 *     verify-umsatz-native-differential.py, >=500 EU+GmbH + Umsatz-/Knickpunkt-Edges).
 *  - `buildKernView(input)` / `buildUmsatzView(input)` -> die formatierten Strings + Struktur-Flags,
 *     die `KernRechner.tsx` VERBATIM rendert (keine Wert-Logik in der Komponente -> Render-
 *     Korrektheit per E2E + "verbatim by construction", die statistische Last liegt auf der
 *     reinen Projektion).
 *
 * KEINE Steuermathematik hier: alles kommt aus `lib/tax/estimate2026` (computeEU/computeGmbH/
 * computeUmsatz/estimateUstMon), der bereits differential-bewiesenen Engine.
 *
 * B2 Slice 2 (USt): die USt kommt nativ in die Anzeige. Die "Steuer-Ruecklage / Monat" ist jetzt
 * die GESAMT-Ruecklage inkl. USt (= Oracle rlTotalMonthly = round((Ertragsteuern + USt*12)/12)),
 * USt als erste Aufschluesselungs-Karte. Die USt-Ruecklage/Monat stammt aus dem nativen Umsatz-
 * Rechner (wenn Umsatz > 0) ODER aus der byte-treuen Auto-Schaetzung (round(Gewinn*USt-Satz/100/12),
 * mit Warnhinweis). Netto + effektive Quote bleiben USt-frei (Durchlaufposten).
 */
import {
  computeEU, computeGmbH, computeUmsatz, estimateUstMon, nettoUmsatzVonEingabe,
  calcBenoetigterGewinnFuerNetto, calcBenoetigtesGfBruttoFuerNetto, calcGFEst, calcNettoNachSteuern,
  calcEStMitSplitting, KV_ALLG_SATZ, KV_ERM_SATZ,
  type KvPvResult, type UmsatzResult,
} from '@/lib/tax/estimate2026'
import { fmt, fmtM, fmtPct } from './format'

export type BnMode = 'netto' | 'brutto'

export type Rechtsform = 'eu' | 'gmbh'

export interface KernInput {
  /** Jahresgewinn vor Steuern - genutzt NUR wenn die Umsatz-Sektion inaktiv ist (umsatz === 0).
   *  Bei aktivem Umsatz-Rechner ist der Gewinn abgeleitet (siehe effectiveGewinn) - eine Wahrheit. */
  gewinn: number
  /** GewSt-Hebesatz der Gemeinde (%). */
  hebesatz: number
  rechtsform: Rechtsform
  /** GF-Jahresgehalt (brutto) - nur GmbH-Modus. */
  gfGehalt: number
  verheiratet: boolean
  /** 0..5 (Pflegeversicherung). */
  kinder: number
  /** 0 = nicht Mitglied, 8 = Bayern/BW, 9 = andere BL. */
  kiStSatz: number
  soliOn: boolean
  /** GewSt aktiv - nur EU (GmbH hat keinen Schalter, immer GewSt). */
  gewStOn: boolean
  // ---- Umsatz-Sektion (B2 Slice 2) ----
  /** Netto-Jahresumsatz. 0 = Umsatz-Rechner inaktiv -> Gewinn wird direkt eingegeben. */
  umsatz: number
  /** Betriebsausgaben (netto, exkl. USt). */
  ausgaben: number
  /** USt-Satz in % - native Optionen 19 oder 7 (das defekte Oracle-"0%"-USt-frei mit `|| 19`-
   *  Fallback wird bewusst NICHT angeboten, bleibt im iframe-Isolat). */
  ustSatz: number
  /** Vorsteuerquote in Prozent (0..100). Anteil der Ausgaben mit abziehbarer dt. USt. */
  vstQuote: number
  /** Eingabemodus des Umsatz-Felds (rlBnMode): 'netto' = Eingabe ist Netto-Umsatz; 'brutto' =
   *  Eingabe ist Brutto, der Netto-Umsatz wird herausgerechnet (siehe nettoUmsatz). */
  bnMode: BnMode
  /** Manueller USt-Rücklage-Override / Monat (rlUst im Original-HTML). 0 = auto (Auto-Schätzung
   *  oder Umsatz-Rechner), >0 = manueller Monatswert überschreibt die Auto-Schätzung. Wird NUR
   *  genutzt, wenn der Umsatz-Rechner inaktiv ist (umsatz === 0) - der Umsatz-Rechner hat Priorität. */
  ustManual: number
}

export const DEFAULT_KERN_INPUT: KernInput = {
  gewinn: 0,
  hebesatz: 410,
  rechtsform: 'eu',
  gfGehalt: 0,
  verheiratet: false,
  kinder: 0,
  kiStSatz: 9,
  soliOn: true,
  gewStOn: true,
  umsatz: 0,
  ausgaben: 0,
  ustSatz: 19,
  vstQuote: 100,
  bnMode: 'netto',
  ustManual: 0,
}

/** Der NETTO-Umsatz, der die Gewinn-/USt-Ableitung speist - byte-treu via nettoUmsatzVonEingabe:
 *  im 'brutto'-Modus wird die USt aus dem Roh-Umsatz herausgerechnet, sonst ist die Eingabe schon
 *  netto. EINE abgeleitete Groesse (input.umsatz bleibt die Roh-Eingabe, keine zweite Wahrheit). */
export function nettoUmsatz(input: KernInput): number {
  return nettoUmsatzVonEingabe(input.umsatz, input.bnMode, input.ustSatz)
}

/** Inverse zu nettoUmsatzVonEingabe: die ROH-Eingabe (je bnMode), deren Netto-Umsatz == nettoZiel
 *  ist. Im Brutto-Modus wird die USt aufgeschlagen (round), sonst Identitaet. Wird vom Wunsch-Netto-
 *  Reverse genutzt, damit ein in input.umsatz geseedeter Wert NICHT erneut durch nettoUmsatz geteilt
 *  wird (sonst faellt der abgeleitete Gewinn im Brutto-Modus zu klein aus). */
export function eingabeFuerNettoUmsatz(nettoZiel: number, bnMode: BnMode, ustSatz: number): number {
  if (bnMode === 'brutto' && ustSatz > 0) return Math.round(nettoZiel * (1 + ustSatz / 100))
  return nettoZiel
}

/** Effektiver Hebesatz - byte-treu zu renderRuecklagen (`parseFloat(...) || 438`): ein leeres
 *  bzw. 0-Hebesatz-Feld fällt auf den Bundesschnitt 438% zurück (Anzeige-/Input-Schicht,
 *  NICHT die Engine - die rechnet mit dem übergebenen Satz). Verhindert eine zu niedrige
 *  GewSt-Rücklage, wenn das Feld geleert wird. */
export function effHebesatz(h: number): number {
  return h || 438
}

/** Effektive Vorsteuerquote (0..1) - byte-treu zu renderUmsatzRechner (`parseFloat(...)/100 || 0.5`):
 *  ein leeres ODER 0-Feld fällt auf 0,5 (50%) zurück (Input-Schicht, NICHT die Engine - analog
 *  effHebesatz). Das ist ein bewusst byte-treu replizierter Oracle-Quirk. */
export function effVstQuote(pct: number): number {
  return pct / 100 || 0.5
}

/** Die EINE Gewinn-Wahrheit: ist die Umsatz-Sektion aktiv (umsatz > 0), wird der Gewinn aus
 *  Umsatz - Ausgaben abgeleitet und auf >= 0 geklemmt (byte-treu zu rlAutoSync:
 *  `Math.max(0, Math.round(umsatz - ausgaben))`); sonst gilt der direkt eingegebene Gewinn.
 *  Kein zweiter Gewinn-State, keine Schreibrichtung - reine Ableitung. */
export function effectiveGewinn(input: KernInput): number {
  // Gate byte-treu auf die ROH-Eingabe (rlAutoSync: hasInput = !!eingabe); der abgeleitete Gewinn
  // rechnet aber mit dem NETTO-Umsatz (Brutto-Modus rechnet die USt heraus).
  return input.umsatz > 0 ? Math.max(0, Math.round(nettoUmsatz(input) - input.ausgaben)) : input.gewinn
}

export interface UstInfo {
  /** USt-Rücklage / Monat (aus Umsatz-Rechner ODER Auto-Schätzung). */
  mon: number
  /** mon * 12 (Jahreswert für die Karte). */
  year: number
  /** Auto-Schätzung aktiv (kein Umsatz, Gewinn > 0) -> Warnhinweis in der Anzeige. */
  auto: boolean
  /** Umsatz-Rechner-Rohwerte für die Box (null wenn die Umsatz-Sektion inaktiv ist). */
  box: UmsatzResult | null
}

/** USt-Rücklage/Monat als EINE abgeleitete Größe (keine zweite Wahrheit, kein USt-State):
 *  Priorität: aktiver Umsatz-Rechner (exakt) > manueller Override (ustManual) > Auto-Schätzung.
 *  Der Umsatz-Rechner hat immer Vorrang vor ustManual (eine Wahrheit). */
function buildUstInfo(input: KernInput, gewinn: number): UstInfo {
  if (input.umsatz > 0) {
    const box = computeUmsatz({ umsatz: nettoUmsatz(input), ausgaben: input.ausgaben, ustSatz: input.ustSatz, vstQuote: effVstQuote(input.vstQuote) })
    return { mon: box.ustMon, year: box.ustMon * 12, auto: false, box }
  }
  // Priorität: manueller Override > Auto-Schätzung
  const mon: number =
    input.ustManual > 0
      ? input.ustManual
      : estimateUstMon(gewinn, input.ustSatz)
  return { mon, year: mon * 12, auto: input.ustManual <= 0 && gewinn > 0, box: null }
}

export interface ZoneDisp {
  zone: number
  name: string
  grenz: number
  /** Effektive Steuerquote in % (Ertragsteuern bzw. Gesamtsteuern / Gewinn, OHNE USt). */
  effRate: number
}

export interface KvDisp {
  /** Roh-Monatsbeitrag (2 Nachkommastellen aus der Engine). */
  gesMon: number
  gesJahr: number
  bmgMon: number
  kvSatz: number
  pvSatz: number
  kvMon: number
  pvMon: number
}

function toKvDisp(kv: KvPvResult): KvDisp {
  return { gesMon: kv.gesMon, gesJahr: kv.gesJahr, bmgMon: kv.bmgMon, kvSatz: kv.kvSatz, pvSatz: kv.pvSatz, kvMon: kv.kvMon, pvMon: kv.pvMon }
}

export interface KernResultEU {
  mode: 'eu'
  hasResult: boolean
  est: number
  gewSt: number
  soli: number
  kiSt: number
  /** est + gewSt + soli + kiSt (ohne USt). */
  ertragSteuer: number
  /** max(0, round(nettoJahr/12)) - Netto verfügbar / Monat (USt-frei, Durchlaufposten). */
  nettoMon: number
  nettoEmpty: boolean
  /** USt-Rücklage/Monat + Jahr + Auto-Flag + Box-Rohwerte. */
  ust: UstInfo
  /** round((ertragSteuer + ust.year)/12) - Gesamt-Rücklage / Monat INKL. USt (= Oracle totalMon). */
  monatsRuecklage: number
  zone: ZoneDisp
  kv: KvDisp
}

export interface KernResultGmbH {
  mode: 'gmbh'
  hasResult: boolean
  gmbhGewinn: number
  kst: number
  gewSt: number
  soliKst: number
  /** kst + soliKst + gewSt (thesauriert, Körperschaftsebene). */
  corpTax: number
  gfEst: { est: number; soli: number; kiSt: number; total: number }
  /** max(0, round(gfNetto/12)) - GF Netto / Monat. */
  gfNettoMon: number
  nettoEmpty: boolean
  /** USt-Rücklage/Monat + Jahr + Auto-Flag + Box-Rohwerte. */
  ust: UstInfo
  /** round((corpTax + gfEst.total + ust.year)/12) - Gesamt-Rücklage / Monat INKL. USt. */
  monatsRuecklage: number
  /** Tarifzone des GF-GEHALTS. */
  zone: ZoneDisp
  /** GKV/PV auf das GF-Gehalt. */
  kv: KvDisp
  /** GKV-Block nur sinnvoll mit GF-Gehalt > 0. */
  showKv: boolean
}

export type KernResult = KernResultEU | KernResultGmbH

/** Anzeige-Zahlen aus der Engine ableiten (differential-relevant). */
export function kernResult(input: KernInput): KernResult {
  const gewinn = effectiveGewinn(input)
  const ust = buildUstInfo(input, gewinn)

  if (input.rechtsform === 'gmbh') {
    const r = computeGmbH({
      gewinn,
      hebesatz: effHebesatz(input.hebesatz),
      gfGehalt: input.gfGehalt,
      verheiratet: input.verheiratet,
      kiStSatz: input.kiStSatz,
      soliOn: input.soliOn,
      kinder: input.kinder,
    })
    const gfNettoMon = Math.max(0, r.gfNettoMon)
    return {
      mode: 'gmbh',
      // Auch ohne Gewinn trägt ein GF-Gehalt echte GF-ESt/Netto/Rücklage (byte-treu zum
      // Oracle, das diese Werte rendert) - daher nicht nur an gewinn>0 koppeln. Ebenso eine
      // positive USt-Zahllast (z.B. Vorsteuer-Überhang bei umsatz<ausgaben + vstQuote<100,
      // gewinn auf 0 geklemmt) macht ein Ergebnis sichtbar - sonst versteckte Rücklage.
      hasResult: gewinn > 0 || input.gfGehalt > 0 || ust.mon > 0,
      gmbhGewinn: r.gmbhGewinn,
      kst: r.kst,
      gewSt: r.gewSt,
      soliKst: r.soliKst,
      corpTax: r.corpTax,
      gfEst: { est: r.gfEst.est, soli: r.gfEst.soli, kiSt: r.gfEst.kiSt, total: r.gfEst.total },
      gfNettoMon,
      nettoEmpty: gfNettoMon <= 0,
      ust,
      // Gesamt-Rücklage inkl. USt (byte-treu zu renderRuecklagenGmbH: round((totalTax + ustY)/12)).
      monatsRuecklage: Math.round((r.corpTax + r.gfEst.total + ust.year) / 12),
      zone: { zone: r.zone.zone, name: r.zone.name, grenz: r.zone.grenz, effRate: gewinn > 0 ? (r.totalTax / gewinn) * 100 : 0 },
      kv: toKvDisp(r.kv),
      showKv: input.gfGehalt > 0,
    }
  }
  const r = computeEU({
    gewinn,
    hebesatz: effHebesatz(input.hebesatz),
    verheiratet: input.verheiratet,
    kiStSatz: input.kiStSatz,
    soliOn: input.soliOn,
    gewStOn: input.gewStOn,
    kinder: input.kinder,
  })
  const nettoMon = Math.max(0, r.nettoMon)
  return {
    mode: 'eu',
    // Ergebnis sichtbar bei Gewinn ODER positiver USt-Zahllast (Vorsteuer-Überhang bei
    // umsatz<ausgaben + vstQuote<100 klemmt den Gewinn auf 0, die USt bleibt aber fällig).
    hasResult: gewinn > 0 || ust.mon > 0,
    est: r.est,
    gewSt: r.gewSt,
    soli: r.soli,
    kiSt: r.kiSt,
    ertragSteuer: r.ertragSteuer,
    nettoMon,
    nettoEmpty: nettoMon <= 0,
    ust,
    // Gesamt-Rücklage inkl. USt (byte-treu zu renderRuecklagen: round((ertragSteuer + ustY)/12)).
    monatsRuecklage: Math.round((r.ertragSteuer + ust.year) / 12),
    zone: { zone: r.zone.zone, name: r.zone.name, grenz: r.zone.grenz, effRate: gewinn > 0 ? (r.ertragSteuer / gewinn) * 100 : 0 },
    kv: toKvDisp(r.kv),
  }
}

// ---- View (formatierte Strings + Flags, von der Komponente verbatim gerendert) ----

export interface KernCard {
  key: string
  abbr: string
  name: string
  monStr: string
  yearStr: string
  pctStr: string
  sub: string
  /** Steuerbetrag / Monat als Zahl (= round(Jahresbetrag/12), USt = ust.mon) - speist Chips + Balken. */
  monVal: number
  /** Anteil dieser Steuerart an der Gesamt-Rücklage-Komposition in % (0..100, Balkenbreite).
   *  Nenner = Summe aller Karten-monVal (= die angezeigte Zusammensetzung der Monats-Rücklage). */
  barPct: number
}

/** Balken-Anteil je Karte aus der angezeigten Komposition ableiten (reine Projektion, keine
 *  Steuermathematik): barPct = monVal / Summe(monVal). Eine Wahrheit mit den gerenderten Karten -
 *  die Balken summieren sich konsistent zur dargestellten Rücklagen-Zusammensetzung. */
function attachBars(cards: KernCard[]): KernCard[] {
  const total = cards.reduce((s, c) => s + c.monVal, 0)
  return cards.map((c) => ({ ...c, barPct: total > 0 ? (c.monVal / total) * 100 : 0 }))
}

export interface KernView {
  mode: Rechtsform
  hasResult: boolean
  /** Headline: Gesamt-Rücklage / Monat (Ertragsteuern + USt). */
  ruecklageStr: string
  /** Gesamt-Rücklage / Monat als Zahl (= monatsRuecklage), 0 wenn kein Ergebnis. */
  ruecklageVal: number
  ruecklageHint: string
  /** USt-Schätz-Warnhinweis (leer = keine Schätzung, Wert kommt aus dem Umsatz-Rechner). */
  ustHint: string
  /** Netto-Karte. */
  nettoLabel: string
  nettoStr: string
  /** Roh-Netto/Monat (0 wenn leer) - speist das editierbare Netto-Feld + die Sparrate. */
  nettoVal: number
  nettoSub: string
  /** Aufschlüsselung als Karten (USt zuerst). */
  cards: KernCard[]
  /** Steuerzone. */
  showZone: boolean
  zoneBadge: string
  zoneName: string
  zoneGrenzStr: string
  effRateStr: string
  zoneSubLabel: string
  /** GKV/PV. */
  showKv: boolean
  kvSub: string
  kvGesMonStr: string
  kvGesJahrStr: string
  kvBmgStr: string
  kvSatzStr: string
  /** Compact Strip (Zone + KV-Zusammenfassung). */
  stripZoneText: string
  stripKvText: string
  /** KV-Panel 3. Spalte: KV allein + PV separat. */
  kvMonStr: string
  pvMonStr: string
  /** KV-Panel Krankengeld-Row: Mehrkosten mit Krankengeld / Mon. */
  krankengeldDiffStr: string
  /** Zone-Panel 3. Spalte: EU=ESt-Jahresbetrag, GmbH=GmbH-Gewinn. */
  estJahrLabel: string
  estJahrStr: string
  estMonHint: string
  /** Zone-Panel Next-10k-Row. */
  next10estStr: string
  /** EU: ESt + GewSt; GmbH: leer (zeigt nur ESt). */
  next10gesStr: string
}

const PLACEHOLDER = '-'

function pctOfGewinn(value: number, gewinn: number): string {
  return fmtPct(gewinn > 0 ? (value / gewinn) * 100 : 0)
}

function pvLabel(kinder: number, pvSatz: number): string {
  const satz = pvSatz.toFixed(2).replace('.', ',')
  if (kinder === 0) return 'PV 4,20% (kinderlos)'
  return `PV ${satz}% (${kinder}${kinder === 1 ? ' Kind' : ' Kinder'})`
}

/** USt-Karte (immer erste Karte, byte-treu zur Oracle-Reihenfolge USt -> Ertragsteuern). */
function ustCard(res: KernResult, gewinn: number): KernCard {
  const name = res.mode === 'gmbh' ? 'Umsatzsteuer-Rücklage' : 'Umsatzsteuer-Rücklage (Durchlaufposten)'
  return {
    key: 'ust',
    abbr: 'USt',
    name,
    monStr: fmtM(res.ust.mon),
    yearStr: fmt(res.ust.year),
    pctStr: pctOfGewinn(res.ust.year, gewinn),
    sub: res.mode === 'gmbh' ? 'Durchlaufposten - bereits vom Kunden kassiert' : 'Kein echter Kostenblock - bereits vom Kunden kassiert',
    monVal: res.ust.mon,
    barPct: 0,
  }
}

/** USt-Warnhinweis bei Auto-Schätzung (byte-treu zum Oracle rlUstHint, Zahlen identisch). */
function ustHintText(input: KernInput, res: KernResult, gewinn: number): string {
  if (!res.ust.auto) return ''
  return `Schätzung: ${(gewinn / 1000).toFixed(0)}k € × ${input.ustSatz}% ÷ 12 = ${fmtM(res.ust.mon)} (Gewinn × USt-Satz, gilt wenn alle Ausgaben USt-pflichtig). Für exakte Werte den Umsatz-Rechner nutzen.`
}

/** Formatierte, render-fertige Sicht. Reicht den Roh-`kernResult` durch die byte-treuen Formatter. */
export function buildKernView(input: KernInput): KernView {
  const res = kernResult(input)
  const gewinn = effectiveGewinn(input)
  const heb = effHebesatz(input.hebesatz) // Anzeige spiegelt den effektiven Satz (Fallback 438)

  if (res.mode === 'gmbh') {
    const cards: KernCard[] = [ustCard(res, gewinn)]
    cards.push({
      key: 'kst',
      abbr: 'KSt',
      name: 'Körperschaftsteuer',
      monStr: fmtM(Math.round(res.kst / 12)),
      yearStr: fmt(res.kst),
      pctStr: pctOfGewinn(res.kst, gewinn),
      sub: `15% auf GmbH-Gewinn nach GF-Gehalt | Basis ${fmt(res.gmbhGewinn)}`,
      monVal: Math.round(res.kst / 12),
      barPct: 0,
    })
    cards.push({
      key: 'gewst',
      abbr: 'GewSt',
      name: 'Gewerbesteuer',
      monStr: fmtM(Math.round(res.gewSt / 12)),
      yearStr: fmt(res.gewSt),
      pctStr: pctOfGewinn(res.gewSt, gewinn),
      sub: `Hebesatz ${heb}% | KEIN Freibetrag bei GmbH`,
      monVal: Math.round(res.gewSt / 12),
      barPct: 0,
    })
    if (input.soliOn) {
      cards.push({
        key: 'solikst',
        abbr: 'Soli',
        name: 'Solidaritätszuschlag (auf KSt)',
        monStr: fmtM(Math.round(res.soliKst / 12)),
        yearStr: fmt(res.soliKst),
        pctStr: pctOfGewinn(res.soliKst, gewinn),
        sub: '5,5% der KSt',
        monVal: Math.round(res.soliKst / 12),
        barPct: 0,
      })
    }
    cards.push({
      key: 'gfest',
      abbr: 'GF-ESt',
      name: 'GF-Einkommensteuer (inkl. Soli/KiSt)',
      monStr: fmtM(Math.round(res.gfEst.total / 12)),
      yearStr: fmt(res.gfEst.total),
      pctStr: pctOfGewinn(res.gfEst.total, gewinn),
      sub: `ESt ${fmt(res.gfEst.est)} + Soli ${fmt(res.gfEst.soli)} + KiSt ${fmt(res.gfEst.kiSt)}`,
      monVal: Math.round(res.gfEst.total / 12),
      barPct: 0,
    })
    return {
      mode: 'gmbh',
      hasResult: res.hasResult,
      ruecklageStr: res.hasResult ? fmtM(res.monatsRuecklage) : PLACEHOLDER,
      ruecklageVal: res.hasResult ? res.monatsRuecklage : 0,
      ruecklageHint: 'Corp. Steuern + GF-ESt + USt',
      ustHint: ustHintText(input, res, gewinn),
      nettoLabel: 'GF Netto / Monat',
      nettoStr: res.nettoEmpty ? PLACEHOLDER : fmtM(res.gfNettoMon),
      nettoVal: res.nettoEmpty ? 0 : res.gfNettoMon,
      nettoSub: 'GF-Gehalt nach GF-ESt (Soli/KiSt)',
      cards: attachBars(cards),
      // GKV & Steuerzone IMMER sichtbar (Fachregel, konsistent zum EU-Modus):
      // res.zone (ESt-Zone des GF-Gehalts) und res.kv (Mindestbeitrag via
      // Math.max(KV_MINDEST_BMG,..)) sind auch bei gewinn=0/gfGehalt=0 echt berechnet.
      // Keine zweite Wahrheit, kein Fake - nur das Anzeige-Gate entfernt.
      showZone: true,
      zoneBadge: `Zone ${res.zone.zone}`,
      zoneName: res.zone.name,
      zoneGrenzStr: `${res.zone.grenz} %`,
      effRateStr: fmtPct(res.zone.effRate),
      zoneSubLabel: 'ESt-Zone GF-Gehalt | Gesamtsteuern / Gewinn',
      showKv: true,
      kvSub: 'GF-Gesellschafter',
      kvGesMonStr: fmtM(Math.round(res.kv.gesMon)),
      kvGesJahrStr: fmt(res.kv.gesJahr),
      kvBmgStr: fmtM(Math.round(res.kv.bmgMon)),
      kvSatzStr: `KV ${res.kv.kvSatz.toFixed(2).replace('.', ',')}% | ${pvLabel(input.kinder, res.kv.pvSatz)}`,
      stripZoneText: `${res.zone.name} · ${res.zone.grenz} %`,
      stripKvText: `GKV: ${fmtM(Math.round(res.kv.gesMon))}  ·  KV+PV: ${fmt(res.kv.gesJahr)}/Jahr`,
      kvMonStr: fmtM(Math.round(res.kv.kvMon)),
      pvMonStr: fmtM(Math.round(res.kv.pvMon)),
      krankengeldDiffStr: `+${fmtM(Math.round(res.kv.bmgMon * (KV_ALLG_SATZ - KV_ERM_SATZ) / 100 * 100) / 100)}`,
      estJahrLabel: 'GmbH-Gewinn (n. GF-Gehalt)',
      estJahrStr: fmt(res.gmbhGewinn),
      estMonHint: 'Basis für KSt + GewSt',
      next10estStr: (() => {
        // GF-ESt-Marginale auf das GF-Gehalt (bei gfGehalt=0 -> +0 €, unter GFB korrekt).
        const delta = calcEStMitSplitting(input.gfGehalt + 10000, input.verheiratet)
          - calcEStMitSplitting(input.gfGehalt, input.verheiratet)
        return `+${fmt(delta)}`
      })(),
      next10gesStr: '',
    }
  }

  const cards: KernCard[] = [ustCard(res, gewinn)]
  cards.push({
    key: 'est',
    abbr: 'ESt',
    name: 'Einkommensteuer',
    monStr: fmtM(Math.round(res.est / 12)),
    yearStr: fmt(res.est),
    pctStr: pctOfGewinn(res.est, gewinn),
    sub: 'Progressiver Tarif 14-45% | GFB 12.348 €',
    monVal: Math.round(res.est / 12),
    barPct: 0,
  })
  if (input.gewStOn) {
    cards.push({
      key: 'gewst',
      abbr: 'GewSt',
      name: 'Gewerbesteuer',
      monStr: fmtM(Math.round(res.gewSt / 12)),
      yearStr: fmt(res.gewSt),
      pctStr: pctOfGewinn(res.gewSt, gewinn),
      sub: `Hebesatz ${heb}% | Freibetrag 24.500 €`,
      monVal: Math.round(res.gewSt / 12),
      barPct: 0,
    })
  }
  if (input.soliOn) {
    cards.push({
      key: 'soli',
      abbr: 'Soli',
      name: 'Solidaritätszuschlag',
      monStr: fmtM(Math.round(res.soli / 12)),
      yearStr: fmt(res.soli),
      pctStr: pctOfGewinn(res.soli, gewinn),
      sub: '5,5% der ESt | Freigrenze 20.350 €',
      monVal: Math.round(res.soli / 12),
      barPct: 0,
    })
  }
  if (input.kiStSatz > 0) {
    // Wie im Oracle (Karten-`dim:kiStSatz===0`) an die Mitgliedschaft gekoppelt, NICHT an den
    // Betrag - sonst verschwände die Karte unter dem GFB (est=0) trotz aktiver Kirchensteuer.
    cards.push({
      key: 'kist',
      abbr: 'KiSt',
      name: 'Kirchensteuer',
      monStr: fmtM(Math.round(res.kiSt / 12)),
      yearStr: fmt(res.kiSt),
      pctStr: pctOfGewinn(res.kiSt, gewinn),
      sub: `${input.kiStSatz === 8 ? 'Bayern / BW' : 'Andere BL'} - ${input.kiStSatz}% der ESt`,
      monVal: Math.round(res.kiSt / 12),
      barPct: 0,
    })
  }
  return {
    mode: 'eu',
    hasResult: res.hasResult,
    ruecklageStr: res.hasResult ? fmtM(res.monatsRuecklage) : PLACEHOLDER,
    ruecklageVal: res.hasResult ? res.monatsRuecklage : 0,
    ruecklageHint: 'ESt + GewSt + Soli + KiSt + USt',
    ustHint: ustHintText(input, res, gewinn),
    nettoLabel: 'Netto verfügbar / Monat',
    nettoStr: res.nettoEmpty ? PLACEHOLDER : fmtM(res.nettoMon),
    nettoVal: res.nettoEmpty ? 0 : res.nettoMon,
    nettoSub: 'nach allen Ertragsteuern (USt ist Durchlaufposten)',
    cards: attachBars(cards),
    // GKV & Steuerzone IMMER sichtbar (Fachregel, bricht bewusst die Oracle-
    // Platzhalter-Parität): res.zone/res.kv sind auch bei gewinn=0 echt berechnet
    // (Zone "Grundfreibetrag"/0% ESt; KV via Math.max(KV_MINDEST_BMG,..) = realer
    // Selbstständigen-Mindestbeitrag). Keine zweite Wahrheit, kein Fake - nur das
    // Anzeige-Gate entfernt, damit der Nutzer die Werte ohne Slider-Betätigung sieht.
    showZone: true,
    zoneBadge: `Zone ${res.zone.zone}`,
    zoneName: res.zone.name,
    zoneGrenzStr: `${res.zone.grenz} %`,
    effRateStr: fmtPct(res.zone.effRate),
    zoneSubLabel: 'Einkommensteuerzone | Ertragsteuern / Gewinn',
    showKv: true,
    kvSub: 'Einzelunternehmer',
    kvGesMonStr: fmtM(Math.round(res.kv.gesMon)),
    kvGesJahrStr: fmt(res.kv.gesJahr),
    kvBmgStr: fmtM(Math.round(res.kv.bmgMon)),
    kvSatzStr: `KV ${res.kv.kvSatz.toFixed(2).replace('.', ',')}% | ${pvLabel(input.kinder, res.kv.pvSatz)}`,
    stripZoneText: `${res.zone.name} · ${res.zone.grenz} %`,
    stripKvText: `GKV: ${fmtM(Math.round(res.kv.gesMon))}  ·  KV+PV: ${fmt(res.kv.gesJahr)}/Jahr`,
    kvMonStr: fmtM(Math.round(res.kv.kvMon)),
    pvMonStr: fmtM(Math.round(res.kv.pvMon)),
    krankengeldDiffStr: `+${fmtM(Math.round(res.kv.bmgMon * (KV_ALLG_SATZ - KV_ERM_SATZ) / 100 * 100) / 100)}`,
    estJahrLabel: 'ESt Jahresbetrag',
    estJahrStr: fmt(res.est),
    estMonHint: `= ${fmtM(Math.round(res.est / 12))}`,
    next10estStr: (() => {
      const delta = computeEU({
        gewinn: gewinn + 10000,
        hebesatz: effHebesatz(input.hebesatz),
        verheiratet: input.verheiratet,
        kiStSatz: input.kiStSatz,
        soliOn: input.soliOn,
        gewStOn: input.gewStOn,
        kinder: input.kinder,
      }).est - res.est
      return `+${fmt(delta)}`
    })(),
    next10gesStr: (() => {
      // Bei gewinn=0 leer (UI blendet den Gesamt-Teil aus): die GewSt-Marginale unten
      // ignoriert den 24.500-€-Freibetrag und wäre ohne Ausgangsgewinn irreführend.
      // Die ESt-Marginale (next10estStr) bleibt korrekt sichtbar (+0 € unter GFB).
      if (!gewinn) return ''
      const deltaEst = computeEU({
        gewinn: gewinn + 10000,
        hebesatz: effHebesatz(input.hebesatz),
        verheiratet: input.verheiratet,
        kiStSatz: input.kiStSatz,
        soliOn: input.soliOn,
        gewStOn: input.gewStOn,
        kinder: input.kinder,
      }).est - res.est
      const deltaGewst = input.gewStOn
        ? Math.round(10000 * 0.035 * effHebesatz(input.hebesatz) / 100)
        : 0
      return `+${fmt(deltaEst + deltaGewst)}`
    })(),
  }
}

// ---- Umsatz-Sektion-Box (Gewinn-Rechnung + USt-Liquiditaet, verbatim gerendert) ----

export interface UmsatzView {
  /** Umsatz-Rechner aktiv (umsatz > 0). Steuert, ob die Box ein Ergebnis zeigt. */
  aktiv: boolean
  // Gewinn-Rechnung
  umsatzStr: string
  ausgabenStr: string
  /** umsatz - ausgaben (kann negativ sein - so im Isolat angezeigt). */
  gewinnStr: string
  // USt-Liquiditätsplanung
  ustSatzLabel: string
  ustKollektiertStr: string
  vstPctLabel: string
  vorsteuerStr: string
  ustNettoStr: string
  ustMonStr: string
}

/** Reine Projektion der Umsatz-Rechner-Box - byte-treu zu rlUmsatzResult. Nutzt computeUmsatz
 *  (eine Wahrheit mit kernResult, das dieselbe Engine-Funktion ruft). */
export function buildUmsatzView(input: KernInput): UmsatzView {
  // Im Brutto-Modus zeigt die Box den herausgerechneten NETTO-Umsatz (byte-treu renderUmsatzRechner:
  // "Umsatz (netto)" = umsatz nach Brutto->Netto-Transform), nicht die Roh-Eingabe.
  const netto = nettoUmsatz(input)
  const r = computeUmsatz({ umsatz: netto, ausgaben: input.ausgaben, ustSatz: input.ustSatz, vstQuote: effVstQuote(input.vstQuote) })
  const vstPct = Math.round(effVstQuote(input.vstQuote) * 100)
  return {
    aktiv: input.umsatz > 0,
    umsatzStr: fmt(netto),
    ausgabenStr: fmt(input.ausgaben),
    gewinnStr: fmt(r.gewinn),
    ustSatzLabel: `${input.ustSatz}%`,
    ustKollektiertStr: fmt(r.ustKollektiert),
    vstPctLabel: `ca. ${vstPct}%`,
    vorsteuerStr: fmt(r.vorsteuer),
    ustNettoStr: fmt(r.ustNetto),
    ustMonStr: fmtM(r.ustMon),
  }
}

// ---- Wunsch-Netto-Reverse (B2 Slice 3) - Ziel-Monatsnetto -> benoetigter Gewinn/GF-Brutto ----
// Byte-treu zu rlCalcReverse: ist das Ziel-Netto >= 100 €/Mon, wird rueckwaerts der benoetigte
// Jahresgewinn (EU, calcBenoetigterGewinnFuerNetto) bzw. das GF-Jahresbrutto (GmbH,
// calcBenoetigtesGfBruttoFuerNetto) berechnet und als EINMAL-Seed in den Kern-State geschrieben
// (Option A / Fachregel): KEIN Dauer-Modus, keine zweite Wahrheit - das Wunsch-Netto ist nur
// ein alternativer Eingabeweg, der den vorhandenen Gewinn-/GF-Gehalt-State seedet. Bei aktivem
// Umsatz-Rechner (Ausgaben > 0) wird der Umsatz auf benoetigterGewinn + Ausgaben zurueckgerechnet
// (rlCalcReverse-Zweig `_ausgaben > 0` -> rlAutoSync), sodass effectiveGewinn = benoetigterGewinn
// bleibt. KEINE Steuerlogik hier - nur lib/tax. Der Hint-String spiegelt rlRevResult byte-treu.

/** Pfeil U+21B3 des rlRevResult-Hints als fromCharCode notiert (byte-treu, kein Literal). */
const REV_ARROW = String.fromCharCode(0x21b3)

/** Untergrenze byte-treu zu rlCalcReverse (`!zielMon || zielMon < 100` -> kein Ergebnis/Seed). */
export const WUNSCH_NETTO_MIN = 100

export interface ReverseResult {
  /** Ziel-Netto/Mon >= WUNSCH_NETTO_MIN -> Reverse berechnet; sonst Platzhalter (kein Seed, kein Hint). */
  hasResult: boolean
  /** Einmal-Seed-Patch fuer den Kern-State: EU -> {gewinn} bzw. {umsatz, gewinn} (Ausgaben > 0),
   *  GmbH -> {gfGehalt}. Leeres Objekt wenn !hasResult. */
  patch: Partial<KernInput>
  /** rlRevResult-Hint als reiner Text (byte-treu zur textContent des Isolat-Spans). */
  hintText: string
}

/** Reine Reverse-Projektion (spiegelt rlCalcReverse): liest die aktuellen Kern-Parameter + ein
 *  Ziel-Monatsnetto und liefert den Seed-Patch + den Hint. Keine Steuerlogik - nur lib/tax. */
export function reverseResult(input: KernInput, zielNettoMon: number): ReverseResult {
  if (!zielNettoMon || zielNettoMon < WUNSCH_NETTO_MIN) return { hasResult: false, patch: {}, hintText: '' }
  const zielJahr = zielNettoMon * 12

  if (input.rechtsform === 'gmbh') {
    // GmbH: Ziel-Netto -> benoetigtes GF-Jahresbrutto (kein Hebesatz/GewSt im GF-Reverse).
    const gfBrutto = calcBenoetigtesGfBruttoFuerNetto(zielJahr, input.kiStSatz, input.soliOn, input.verheiratet)
    const gfEst = calcGFEst(gfBrutto, input.kiStSatz, input.soliOn, input.verheiratet)
    const gfStQuote = gfBrutto > 0 ? (gfEst.total / gfBrutto) * 100 : 0
    const hintText = `${REV_ARROW} Ziel-Modus (GmbH): ${fmtM(Math.round(gfBrutto / 12))} GF-Gehalt brutto (${fmtPct(gfStQuote)} ESt+Soli)`
    return { hasResult: true, patch: { gfGehalt: gfBrutto }, hintText }
  }

  // EU: Ziel-Netto -> benoetigter Jahresgewinn (Hebesatz-Fallback 438 wie das Oracle).
  const heb = effHebesatz(input.hebesatz)
  const benGewinn = calcBenoetigterGewinnFuerNetto(zielJahr, input.verheiratet, input.kiStSatz, input.soliOn, input.gewStOn, heb)
  const steuern = benGewinn - calcNettoNachSteuern(benGewinn, input.verheiratet, input.kiStSatz, input.soliOn, input.gewStOn, heb)
  const stQuote = benGewinn > 0 ? (steuern / benGewinn) * 100 : 0

  if (input.ausgaben > 0) {
    // Umsatz-Rechner aktiv (Ausgaben bekannt): Umsatz = Gewinn + Ausgaben zurueckrechnen, sodass
    // effectiveGewinn = max(0, round(nettoUmsatz - ausgaben)) = benGewinn bleibt (eine Wahrheit). Der
    // Seed wird bnMode-korrekt geschrieben (im Brutto-Modus die USt aufgeschlagen), damit nettoUmsatz
    // ihn nicht erneut herausrechnet (sonst zu kleiner Gewinn - Codex P4). gewinn wird mitgesetzt,
    // damit der Wert auch nach Leeren des Umsatz-Felds erhalten bleibt (wie das Oracle).
    const benUmsatz = benGewinn + input.ausgaben
    const seedUmsatz = eingabeFuerNettoUmsatz(benUmsatz, input.bnMode, input.ustSatz)
    // Bewusst SAUBERER als das Oracle: fmtM endet bereits auf "€/Mon", deshalb KEIN zusaetzliches
    // "/Mon". Das Isolat-rlCalcReverse zeigt faelschlich "... €/Mon/Mon" (Tippfehler, im iframe
    // ohnehin nicht erreichbar). Der Reverse-Differential normalisiert diesen EINEN kosmetischen
    // Oracle-Quirk (/Mon/Mon -> /Mon); alle Zahlen + der Rest des Hints bleiben byte-treu.
    const hintText = `${REV_ARROW} Ziel-Modus (EU): ${fmtM(Math.round(benGewinn / 12))} Gewinn/Mon benötigt (${fmtPct(stQuote)} Steuern), Umsatz: ${fmtM(Math.round(benUmsatz / 12))}`
    return { hasResult: true, patch: { umsatz: seedUmsatz, gewinn: benGewinn }, hintText }
  }
  // Ohne Ausgaben seedet der Reverse den Gewinn direkt; umsatz wird auf 0 gesetzt, damit ein zuvor
  // eingetippter Umsatz (umsatz>0, ausgaben=0) den Gewinn-Seed nicht ueber effectiveGewinn ueberstimmt
  // (sonst waere der Seed unsichtbar). Der Gewinn ist dann die alleinige Wahrheit.
  const hintText = `${REV_ARROW} Ziel-Modus (EU): ${fmtM(Math.round(benGewinn / 12))} Gewinn/Mon benötigt (${fmtPct(stQuote)} Steuern)`
  return { hasResult: true, patch: { gewinn: benGewinn, umsatz: 0 }, hintText }
}

// ---- GF-Sweet-Spot-Ampel (P4) - byte-treu zu rlUpdateSweetSpot ----
// Klassifiziert das GF-Jahresgehalt (GmbH) in eine Ampel-Stufe + Hinweistext. Reine Projektion
// (KEINE Steuermathematik), differential-bewiesen gegen rlUpdateSweetSpot. Die drei nicht-neutralen
// Stufen tragen im Oracle zusaetzlich den i-Button (steuerTipps-sweetspot) - hier als showInfo-Flag,
// den die Komponente als <InfoButton> rendert (nicht Teil von text).

export type SweetSpotStatus = 'neutral' | 'green' | 'yellow' | 'red'

export interface SweetSpotView {
  status: SweetSpotStatus
  /** Ampel-Text (Emoji + Hinweis), byte-treu zum Oracle-innerHTML OHNE den i-Button. */
  text: string
  /** i-Button (steuerTipps-sweetspot) anzeigen (alle Stufen ausser neutral). */
  showInfo: boolean
}

const SWEET_SPOT_GREEN = String.fromCharCode(0x2705) // ✅
const SWEET_SPOT_YELLOW = String.fromCharCode(0x26a0) // ⚠
const SWEET_SPOT_RED = String.fromCharCode(0x274c) // ❌

/** Hinweisstufen nach Gehalt: bis 36.000, bis 60.000 und darüber.
 *  Die Einordnung ersetzt keine individuelle Gehaltsplanung. */
export function gfSweetSpot(gfJahr: number): SweetSpotView {
  if (gfJahr <= 0) return { status: 'neutral', text: 'GF-Jahresgehalt eingeben, um ESt-Zone zu sehen', showInfo: false }
  if (gfJahr <= 36000) return { status: 'green', text: `${SWEET_SPOT_GREEN} Gehalt bis 36.000 €/Jahr: Privatbedarf und Firmenrücklage gemeinsam prüfen`, showInfo: true }
  if (gfJahr <= 60000) return { status: 'yellow', text: `${SWEET_SPOT_YELLOW} Gehalt bis 60.000 €/Jahr: Vergleiche Nettoauszahlung und verbleibende Firmenmittel`, showInfo: true }
  return { status: 'red', text: `${SWEET_SPOT_RED} Gehalt über 60.000 €/Jahr: Prüfe Gesamtbelastung, Privatbedarf und Angemessenheit`, showInfo: true }
}

// ---- Bilanzierungspflicht-Hinweis (P4) - byte-treu zur renderRuecklagen(Gmbh)-Bilanz-Logik ----
// EU: erscheint ab 80.000 € Gewinn (§141 AO). GmbH: immer (§238 HGB). Reine Sichtbarkeits-/Titel-
// Projektion (der statische Inhalt liegt als JSX in der Komponente), differential-bewiesen gegen
// die Oracle-Bilanz-Box (classList 'active' + Titel-Text).

export type BilanzVariant = 'eu' | 'gmbh'

export interface BilanzInfo {
  /** Box sichtbar (EU: gewinn >= 80.000; GmbH: immer). */
  active: boolean
  /** Titel-Text byte-treu zum Oracle (rlBilanzTitle). */
  title: string
  variant: BilanzVariant
}

/** §141-AO-Schwelle byte-treu: EU ab 80.000 € Gewinn, GmbH immer. */
export const BILANZ_SCHWELLE_EU = 80000

export function bilanzInfo(input: KernInput): BilanzInfo {
  if (input.rechtsform === 'gmbh') {
    return { active: true, title: 'GmbH: Immer bilanzierungspflichtig!', variant: 'gmbh' }
  }
  return {
    active: effectiveGewinn(input) >= BILANZ_SCHWELLE_EU,
    title: 'Bilanzierungspflicht ab 80.000 EUR Gewinn!',
    variant: 'eu',
  }
}

// ---- Sparquote / Sparrate (P4) - byte-treu zu rlCalcSparrate ----
// Aus dem verfuegbaren Netto/Monat + der Sparquote die monatliche Investitionsrate ableiten + einen
// Empfehlungs-Hinweis (>=70 gruen, >=50 gelb, sonst rot). Reine Projektion, kein Steuer-Bezug. Das
// Netto ist der bereits berechnete Kern-Netto-Monatswert (eine Wahrheit; KEIN zweiter Netto-State).

export type SparrateTone = 'green' | 'amber' | 'red'

export interface SparrateView {
  /** Ergebnis sichtbar (netto > 0 UND sparquote > 0). */
  show: boolean
  /** "= X €/Mon" byte-treu zum Oracle (rlSparrateResult). */
  investStr: string
  hintText: string
  hintTone: SparrateTone | null
}

/** Sparrate byte-treu zu rlCalcSparrate: invest = round(netto * sq/100), Hinweis nach Quote-Stufe. */
export function sparrateView(nettoMon: number, sparquote: number): SparrateView {
  if (nettoMon <= 0 || sparquote <= 0) return { show: false, investStr: '', hintText: '', hintTone: null }
  const invest = Math.round((nettoMon * sparquote) / 100)
  const investStr = `= ${invest.toLocaleString('de-DE')} €/Mon`
  if (sparquote >= 70) return { show: true, investStr, hintText: 'Sehr gut! Auf Kurs für schnellen Vermögensaufbau.', hintTone: 'green' }
  if (sparquote >= 50) return { show: true, investStr, hintText: 'empfohlen: 50 bis besser 70 bis 75 %', hintTone: 'amber' }
  return { show: true, investStr, hintText: 'empfohlen: 50 bis besser 70 bis 75 %', hintTone: 'red' }
}

// ---- Hebesatz-Staedte-Dropdown (P4) - byte-treu zu den rlHebesatzSel-Optionen ----
// Reine Datenliste (Stadt -> Hebesatz %), keine Logik. Die Auswahl setzt nur den Hebesatz-State.
// Reihenfolge + Werte 1:1 zum Oracle-<select> (rlSelectHebesatz). Hinweis: Muenchen und Duesseldorf
// teilen 490% (byte-treu zum Oracle - beide Optionen existieren dort).
export const HEBESATZ_STAEDTE: { label: string; value: number }[] = [
  { label: 'Schnitt (438%)', value: 438 },
  { label: 'Berlin (410%)', value: 410 },
  { label: 'München (490%)', value: 490 },
  { label: 'Hamburg (470%)', value: 470 },
  { label: 'Frankfurt (430%)', value: 430 },
  { label: 'Köln (480%)', value: 480 },
  { label: 'Stuttgart (400%)', value: 400 },
  { label: 'Düsseldorf (490%)', value: 490 },
  { label: 'Monheim (250%)', value: 250 },
  { label: 'Schönefeld (240%)', value: 240 },
  { label: 'Min. (200%)', value: 200 },
]
