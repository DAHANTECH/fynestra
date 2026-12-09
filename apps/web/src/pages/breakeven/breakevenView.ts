// Geteilte, reine Projektions-Helfer fuer das native Break-Even-Modul (Slice 5 Schwellen +
// Slice 7 Export). Eine Wahrheit fuer das Mapping API-Daten -> lib/breakeven-Eingaben und
// fuer den Tax-Param-Bau (Steuerparameter aus breakeven_setting + Hebesatz/GewSt kanonisch
// aus company_profile). KEINE Steuer-/Break-Even-Mathematik hier - die liegt in lib/breakeven.
import type { FirmCost, PrivCost, BreakevenSetting, CostCtrl } from '@/lib/api/breakeven'
import type { CompanyProfile } from '@/lib/api/companyProfile'
import {
  thresholds, firmYearSum, privMon, umsForNet, ustVonNetto, bruttoVonNetto, calcErtragSteuer,
  gewinnForNet, calcEstGrenzsatzMitSplitting, kvMon,
  type BreakEvenTaxParams, type Thresholds, type YearKey,
  type FirmCost as EngineFirmCost, type PrivCost as EnginePrivCost,
} from '@/lib/breakeven/engine'

/** Default-Hebesatz wie im Tool (wenn company_profile keinen gesetzt hat). */
export const DEFAULT_HEBESATZ = 410

export function mapFirm(items: FirmCost[]): EngineFirmCost[] {
  return items.map((f) => ({ active: f.active, m24: f.m24, m25: f.m25, m26: f.m26 }))
}

export function mapPriv(items: PrivCost[]): EnginePrivCost[] {
  return items.map((p) => ({ active: p.active, amt: p.amt }))
}

/** Tax-Params aus breakeven_setting + kanonischem company_profile (Hebesatz/GewSt). */
export function buildParams(setting: BreakevenSetting, profile: CompanyProfile | null | undefined): BreakEvenTaxParams {
  return {
    verheiratet: setting.verheiratet,
    kinder: setting.kinder,
    kiStSatz: setting.kist_satz,
    soliOn: setting.soli_on,
    gewStOn: !!profile?.gewst_active,
    hebesatz: profile?.gewst_hebesatz != null ? Number(profile.gewst_hebesatz) : DEFAULT_HEBESATZ,
  }
}

export interface BreakevenComputed {
  firm: EngineFirmCost[]
  priv: EnginePrivCost[]
  params: BreakEvenTaxParams
  thresholds: Thresholds
  firmMon: number
  privMon: number
  /** Abzugsfaehige Vorsteuer auf aktive Firmenkosten im Jahr (firmVstMon) - mindert die
   *  geschaetzte USt-Zahllast. Byte-treu: Summe(aktiv & vst -> m{Jahr}) * 19 %. */
  firmVstMon: number
}

/** Abzugsfaehige Vorsteuer auf die aktiven, vst-markierten Firmenkosten des Jahres (byte-treu
 *  firmVstMon im Original): Summe der m{Jahr}-Werte * 19 %. Eingangs-USt ist fix 19 % (byte-treu;
 *  unabhaengig vom ggf. abweichenden Ausgangs-ustSatz). */
function firmVstMonOf(firmItems: FirmCost[], year: YearKey): number {
  const key = ('m' + year) as 'm24' | 'm25' | 'm26'
  return firmItems.filter((f) => f.active && f.vst).reduce((s, f) => s + (f[key] || 0), 0) * 0.19
}

/** Volle Projektion fuer Anzeige + Export: Schwellen u1/u2/u3 + Kontextsummen, byte-treu
 *  ueber lib/breakeven. Eine Berechnung fuer Schwellen-Display UND Export. */
export function computeBreakeven(
  firmItems: FirmCost[], privItems: PrivCost[], setting: BreakevenSetting,
  profile: CompanyProfile | null | undefined, year: YearKey,
): BreakevenComputed {
  const firm = mapFirm(firmItems)
  const priv = mapPriv(privItems)
  const params = buildParams(setting, profile)
  return {
    firm,
    priv,
    params,
    thresholds: thresholds({ firm, priv, year, margePct: setting.marge_pct, wunschMon: setting.wunsch_mon, kinder: setting.kinder, params }),
    firmMon: firmYearSum(firm, year),
    privMon: privMon(priv, setting.kinder),
    firmVstMon: firmVstMonOf(firmItems, year),
  }
}

export interface LeverRow {
  label: string
  hint: string
  /** Benoetigter NETTO-Monatsumsatz unter dieser Massnahme. */
  monatsUmsatz: number
  /** Ersparnis ggue. Basis (Basis-Umsatz minus diesem) - positiv = senkt den noetigen Umsatz. */
  save: number
}

/**
 * Hebel-Tabelle (byte-treu zu renderLevers): wieviel weniger Monats-Netto-Umsatz braucht es
 * je Stellschraube, um das Wunsch-Netto zu erreichen? Reine Komposition aus umsForNet
 * (differential-bewiesen). Sortiert nach groesster Ersparnis. base = aktueller Soll-Umsatz/Monat.
 */
export function computeLevers(
  firmMon: number, margePct: number, wunschMon: number, params: BreakEvenTaxParams,
): { base: number; rows: LeverRow[] } {
  const base = umsForNet(wunschMon, firmMon, margePct, params) / 12
  const raw: Array<Omit<LeverRow, 'save'>> = [
    // Marge-100: die +5-%-Marge auf 100 % klemmen - die Marge ist jetzt bis 100 % einstellbar, und eine
    // rechnerische Marge >100 % (negative variable Kosten) wuerde den noetigen Umsatz unterschaetzen.
    { label: 'Deckungsmarge +5 %', hint: 'teurer verkaufen / variable Kosten senken', monatsUmsatz: umsForNet(wunschMon, firmMon, Math.min(100, margePct + 5), params) / 12 },
    { label: 'Firmenkosten -500 €/Mon', hint: 'Abos + Tools kuendigen', monatsUmsatz: umsForNet(wunschMon, Math.max(0, firmMon - 500), margePct, params) / 12 },
    { label: 'Ziel -500 €/Mon', hint: 'Auszahlungsziel senken', monatsUmsatz: umsForNet(Math.max(0, wunschMon - 500), firmMon, margePct, params) / 12 },
    { label: 'Verheiratet (Splitting)', hint: 'Steuerklassen-Optimierung', monatsUmsatz: umsForNet(wunschMon, firmMon, margePct, { ...params, verheiratet: true }) / 12 },
    // Kein 'GewSt-Hebesatz 250 %'-Hebel mehr: mit dem korrekten §35-Anrechnungsfaktor 4,0 (engine.ts)
    // ist die Gewerbesteuer bei Hebesatz bis ~400 % ohnehin neutralisiert - ein niedrigerer Hebesatz
    // senkt den noetigen Umsatz nicht (durch die Soli-Wechselwirkung sogar minimal teurer). Irrefuehrend
    // als 'Hebel', daher entfernt. (Folge des 3,8->4,0-Fix.)
  ]
  const rows: LeverRow[] = raw
    .map((r) => ({ ...r, save: base - r.monatsUmsatz }))
    .sort((a, b) => b.save - a.save)
  return { base, rows }
}

// ---- Geldfluss-Kette (D6, portiert aus dem geparkten L2) ----

export type FlowKind = 'umsatz' | 'minus' | 'gewinn' | 'loss' | 'entnahme' | 'result'

export interface FlowStep {
  label: string
  value: number
  kind: FlowKind
}

export interface BreakevenFlow {
  /** Netto-Monatsumsatz (interne Wahrheit). */
  U: number
  ustM: number
  /** Abzugsfaehige Vorsteuer auf Firmenkosten (firmVstMon) - mindert die USt-Zahllast. */
  vstM: number
  Ubrutto: number
  varK: number
  gew: number
  steu: number
  net: number
  frei: number
  sparPct: number
  effRate: number
  /** USt-Zahllast = USt auf Umsatz minus abzugsfaehige Vorsteuer (vstM), >= 0. */
  ustRes: number
  ertM: number
  /** "Aufs Ruecklagenkonto": brutto = USt+Ertragsteuer, netto = nur Ertragsteuer. */
  rueckDisp: number
  rueckM: number
  steps: FlowStep[]
}

/**
 * Geldfluss-Kette + Steuer-Rueckstellung byte-treu zu `renderCalc` (Netto-Modus, Treiber =
 * Wunsch-Entnahme). U = u3/12 (= umsForNet(wunschMon, fM, margePct, params)/12). Steuer normal
 * = effektiv aus der Engine, sicher = 42 % flat. USt-Zahllast = USt auf Umsatz minus abzugs-
 * faehige Vorsteuer auf Firmenkosten (c.firmVstMon, F3). Reine Komposition aus lib/breakeven
 * (differential-bewiesen) - keine neue Steuermathematik.
 */
export function computeFlow(
  c: BreakevenComputed, setting: BreakevenSetting, konsvMode: 'normal' | 'sicher',
  /** Optionaler Netto-Monatsumsatz-Treiber (Umsatz-Slider). Default: u3/12 (= Wunsch-getrieben,
   *  byte-treu zum Original calcMode 'net' vs 'ums'). */
  umsatzMon?: number,
): BreakevenFlow {
  const m = setting.marge_pct / 100
  const fM = c.firmMon
  const pM = c.privMon
  // Bei marge_pct <= 0 ist u3 = Infinity (kein Break-Even erreichbar); ohne Guard wuerde U=Infinity
  // -> gew = U*m - fM = Infinity*0 - fM = NaN durch den ganzen Geldfluss/Slider laufen. Faellt dann
  // auf 0 zurueck (finiter Verlust-Zustand statt NaN); der Marge-Hinweis weist auf die fehlende Marge hin.
  // U finit clampen - egal ob aus dem u3-Default ODER einem expliziten Umsatz-Override (die
  // 'Umsatz bekannt'-Umschaltung/Schwellen-Spruenge koennen bei marge_pct=0 Infinity durchreichen).
  const u3Mon = c.thresholds.u3 / 12
  const uRaw = umsatzMon != null ? Math.max(0, umsatzMon) : u3Mon
  const U = Number.isFinite(uRaw) ? uRaw : 0
  const ustM = ustVonNetto(U, setting.ust_satz)
  const Ubrutto = U + ustM
  const varK = U * (1 - m)
  const gew = U * m - fM
  const tx = calcErtragSteuer(Math.max(0, gew * 12), c.params)
  const steuNrm = gew > 0 ? tx.sum / 12 : 0
  const steuSich = gew > 0 ? gew * 0.42 : 0
  const steu = konsvMode === 'sicher' ? steuSich : steuNrm
  const net = gew - steu
  const frei = net - pM
  const effRate = gew > 0 ? tx.effRate : 0
  // USt-Zahllast = Ausgangs-USt auf den Umsatz minus abzugsfaehige Vorsteuer auf Firmenkosten
  // (byte-treu ustRes = max(0, ustM - firmVstMon)).
  const vstM = c.firmVstMon
  const ustRes = Math.max(0, ustM - vstM)
  const ertM = steu
  const rueckM = ustRes + ertM
  const brutto = setting.ust_mode === 'brutto'
  const rueckDisp = brutto ? rueckM : ertM
  const sparPct = net > 0 ? Math.round((frei / net) * 100) : frei > 0 ? 100 : 0

  const varPct = Math.round((1 - m) * 100)
  const steps: FlowStep[] = brutto
    ? [
        { label: 'Umsatz brutto', value: Ubrutto, kind: 'umsatz' },
        { label: `- Umsatzsteuer ${setting.ust_satz} %`, value: ustM, kind: 'minus' },
        { label: `- Wareneinsatz ${varPct} %`, value: varK, kind: 'minus' },
      ]
    : [
        { label: 'Umsatz', value: U, kind: 'umsatz' },
        { label: `- Wareneinsatz ${varPct} %`, value: varK, kind: 'minus' },
      ]
  steps.push({ label: '- Fixkosten Firma', value: fM, kind: 'minus' })
  steps.push({ label: 'Gewinn', value: gew, kind: gew < 0 ? 'loss' : 'gewinn' })
  steps.push({ label: '- Ertragsteuern', value: steu, kind: 'minus' })
  steps.push({ label: 'Entnahme', value: net, kind: 'entnahme' })
  steps.push({ label: '- Fixkosten Privat', value: pM, kind: 'minus' })
  steps.push({ label: frei < 0 ? 'Unterdeckung' : `Sparquote ${sparPct} %`, value: frei, kind: 'result' })

  return { U, ustM, vstM, Ubrutto, varK, gew, steu, net, frei, sparPct, effRate, ustRes, ertM, rueckDisp, rueckM, steps }
}

// ---- Schwellen-Aufschluesselung + Status (byte-treu goalBreak/thrStat aus renderCalc) ----

export interface BreakRow {
  label: string
  value: number
  kind: 'umsatz' | 'minus' | 'total'
  /** C1/C2: optionale Klammer-Erklärung - trennt die Umsatzsteuer (auf den Umsatz) klar von den
   *  Ertragsteuern (ESt+GewSt+Soli+KiSt, auf den Gewinn). In der UI gedämpfter Subtext, im Export
   *  in Klammern hinter dem Label. */
  hint?: string
}

/**
 * Rechenkette einer Schwelle (byte-treu goalBreak): umMon = Monats-NETTO-Umsatz der Schwelle.
 * mode 'firma' endet bei =Gewinn, 'entnahme' bei =Entnahme. `isWunsch` waehlt die Entnahme-Quelle:
 * true = exaktes Wunschgehalt (setting.wunsch_mon, byte-treu zur u3-Inverse), false = aus der Kette
 * abgeleitet (gw - steu, fuer u2 = Privatkosten-Deckung). Frueher ein fragiler endLabel-String-
 * Vergleich - jetzt expliziter Schalter (CLAUDE.md: keine Magic-Strings als Logik).
 *
 * Im Entnahme-Modus folgen zwei abgeleitete Zeilen (Aufgabe 6): Entnahme = Privatkosten + Sparbetrag.
 * Privatkosten (c.privMon) sind der feste Anker, der Sparbetrag der Rest - keine zweite Wahrheit.
 */
export function thresholdBreakdown(
  c: BreakevenComputed, setting: BreakevenSetting, umMon: number,
  mode: 'firma' | 'entnahme', endLabel: string, isWunsch = false,
): BreakRow[] {
  const m = setting.marge_pct / 100
  const fM = c.firmMon
  const brutto = setting.ust_mode === 'brutto'
  const ub = bruttoVonNetto(umMon, setting.ust_satz)
  const ustv = ustVonNetto(umMon, setting.ust_satz)
  const vk = umMon * (1 - m)
  const gw = umMon * m - fM
  const rows: BreakRow[] = [{ label: `Umsatz ${brutto ? 'brutto' : 'netto'}`, value: brutto ? ub : umMon, kind: 'umsatz' }]
  // C1: Umsatzsteuer als klar benannter, separater Posten (geht auf den Umsatz - nicht auf den Gewinn
  // wie die Ertragsteuern). Nur im Brutto-Modus, da netto die USt bereits ausklammert.
  if (brutto) rows.push({ label: '− Umsatzsteuer', value: ustv, kind: 'minus', hint: `${setting.ust_satz} % auf den Umsatz` })
  rows.push({ label: '− var.Kosten', value: vk, kind: 'minus' })
  rows.push({ label: '− Firmenkosten', value: fM, kind: 'minus' })
  if (mode === 'firma') {
    rows.push({ label: '= Gewinn', value: Math.max(0, Math.round(gw)), kind: 'total' })
  } else {
    const steu = gw > 0 ? calcErtragSteuer(Math.max(0, gw * 12), c.params).sum / 12 : 0
    const netVal = isWunsch ? setting.wunsch_mon : gw - steu
    // C2: Ertragsteuern klar benannt + Klammer-Erklärung der Zusammensetzung (vs. die separate
    // Umsatzsteuer oben). Diese gehen auf den Gewinn, nicht auf den Umsatz.
    rows.push({ label: '− Ertragsteuern', value: steu, kind: 'minus', hint: 'ESt + GewSt + Soli + KiSt' })
    rows.push({ label: `= ${endLabel}`, value: netVal, kind: 'total' })
    // Aufgabe 6: Entnahme = Privatkosten + Sparbetrag. Privatkosten = fester Anker (c.privMon),
    // Sparbetrag = Rest. Sparquote als abgeleitete Anzeige im hint (Sparbetrag / Entnahme).
    const pM = c.privMon
    const spar = netVal - pM
    const sparQ = netVal > 0 ? Math.round((spar / netVal) * 100) : 0
    rows.push({ label: '− Privatkosten', value: pM, kind: 'minus' })
    rows.push({ label: '= Sparbetrag', value: spar, kind: 'total', hint: `Sparquote ${sparQ} %` })
  }
  return rows
}

export type ThresholdTone = 'ok' | 'near' | 'far'
export interface ThresholdStatus { text: string; tone: ThresholdTone }

/** Status einer Schwelle relativ zum aktuellen Monats-Umsatz U (byte-treu thrStat). */
export function thresholdStatus(U: number, threshMon: number): ThresholdStatus | null {
  if (!threshMon || threshMon <= 0) return null
  const diff = U - threshMon
  const pct = Math.round((Math.abs(diff) / threshMon) * 100)
  const eur = (n: number) => Math.round(n).toLocaleString('de-DE') + ' €'
  if (diff >= 0) return { text: `✓ Bereits darüber (+${pct} %)`, tone: 'ok' }
  if (diff >= -threshMon * 0.4) return { text: `→ noch ${eur(-diff)}/Mon fehlend (-${pct} %)`, tone: 'near' }
  return { text: `→ noch ${eur(-diff)}/Mon fehlend`, tone: 'far' }
}

// ---- Empfehlung + Steuerfalle (byte-treu recommendAction + taxWarn aus renderLevers) ----

export type RecoTone = 'ok' | 'amber'
export interface Recommendation { key: string; tone: RecoTone; title: string; body: string }

const eurR = (n: number) => Math.round(n).toLocaleString('de-DE') + ' €'

/** Kontextabhaengige Handlungsempfehlung (byte-treu recommendAction). U/fM Monats-, m=marge/100. */
export function recommendAction(c: {
  mode: 'net' | 'ums'; U: number; m: number; fM: number; frei: number; sparPct: number; margePct: number
}): Recommendation {
  const ZIEL = 50
  const vq = Math.round((1 - c.m) * 100)
  const deck = c.U * c.m
  const fqDeck = deck > 0 ? (c.fM / deck) * 100 : 999
  const margeNiedrig = c.margePct < 35
  const fixSchwer = fqDeck >= 40
  const mPct = c.margePct.toLocaleString('de-DE')
  const mk = (key: string, tone: RecoTone, title: string, body: string): Recommendation => ({ key, tone, title, body })
  const hebelUms = (prefix: string): Recommendation => {
    if (margeNiedrig) return mk('marge', 'amber', 'Variable Kosten senken', `${prefix}nur ${mPct} % Marge - ${vq} % jedes Umsatz-Euros sind variable Kosten. Das ist dein grösster Hebel: schon +2 Marge-Punkte heben den Gewinn deutlich.`)
    if (fixSchwer) return mk('fix', 'amber', 'Firmenkosten senken', `${prefix}deine Firmenkosten fressen ${Math.round(fqDeck)} % des Deckungsbeitrags - überdurchschnittlich. Streich oder verkleinere Posten, das wirkt direkt auf den Gewinn.`)
    return mk('ums', 'amber', 'Umsatz erhöhen', `${prefix}Marge und Kostenstruktur sind solide - dir fehlt Volumen. Für die Ziel-Sparquote (${ZIEL} %) brauchst du mehr Umsatz.`)
  }
  if (c.mode === 'ums') {
    if (c.frei < 0) return hebelUms('Unterdeckung. ')
    if (c.sparPct < ZIEL) return hebelUms(`Sparquote ${c.sparPct} % unter Ziel. `)
    return mk('ok', 'ok', 'Im Ziel - Reserve ausbauen', `Sparquote ${c.sparPct} % lässt Spielraum. Prüfe Rücklagen und Auszahlungsziel.`)
  }
  if (margeNiedrig) return mk('marge', 'amber', 'Variable Kosten senken', `bei ${mPct} % Marge sind ${vq} % jedes Umsatz-Euros variable Kosten - dein Auszahlungsziel verlangt ${eurR(c.U)}/Mon Umsatz. Jeder Margen-Punkt senkt den nötigen Umsatz spürbar.`)
  if (fixSchwer) return mk('fix', 'amber', 'Firmenkosten senken', `deine Firmenkosten (${eurR(c.fM)}/Mon) fressen ${Math.round(fqDeck)} % des Deckungsbeitrags - das treibt den nötigen Umsatz hoch. Schlankere Firmenkosten senken die Schwelle.`)
  if (c.sparPct < ZIEL) return mk('ok', 'amber', 'Reserve ist dünn', `Struktur ist effizient, aber dein Auszahlungsziel liegt nah an den Privatkosten (Sparquote ${c.sparPct} %). Heb das Ziel oder senk Privatausgaben für mehr Polster.`)
  return mk('ok', 'ok', 'Im Ziel - Struktur effizient', `Sparquote ${c.sparPct} % im Modell. Vergleiche den nötigen Umsatz mit deiner Planung.`)
}

export interface TaxTrap { grenz: number; netto1000: number }

/** Steuerfalle/Progression (byte-treu taxWarn): Grenzsteuersatz + Netto je +1.000 € Gewinn. */
export function taxTrap(setting: BreakevenSetting, params: BreakEvenTaxParams): TaxTrap {
  const gw = gewinnForNet(setting.wunsch_mon * 12, params)
  const grenz = calcEstGrenzsatzMitSplitting(gw, params.verheiratet)
  const netto1000 = Math.round(1000 - (calcErtragSteuer(gw + 1000, params).sum - calcErtragSteuer(gw, params).sum))
  return { grenz, netto1000 }
}

/** Rang-Labels der Hebel (byte-treu renderLevers rank). */
export const LEVER_RANKS = ['größter Hebel', 'mittlerer Hebel', 'mittlerer Hebel', 'kleiner Hebel']

// ---- Gruppierungen (eine Wahrheit fuer Kosten-Audit-Ueberblick UND Export) ----

export type CostScope = 'active' | 'all'
export interface CostGroup { key: string; label: string; sum: number; rows: Array<{ name: string; v: number }> }

// Kostenart-Reihenfolge + Labels: EINE Wahrheit fuer die Kosten-Audit-Gruppierung (firmCtrlGroups)
// UND das editierbare ctrl-Dropdown in der Firmen-Zeile (FirmCostList, G2). Nicht duplizieren.
export const CTRL_ORDER: CostCtrl[] = ['pflicht', 'delivery', 'revenue', 'nice']
export const CTRL_LABELS: Record<CostCtrl, string> = { pflicht: 'Pflicht', delivery: 'Lieferung', revenue: 'Umsatz-kritisch', nice: 'Nice-to-have' }

/** Firmenkosten nach Kontrollierbarkeit (ctrl) gruppiert - Monats-Werte des Jahres. scope filtert
 *  auf aktive bzw. alle Posten (byte-treu renderOverview, hier scope-parametrisiert fuer den Export). */
export function firmCtrlGroups(firm: FirmCost[], year: YearKey, scope: CostScope = 'active'): CostGroup[] {
  const yk = ('m' + year) as 'm24' | 'm25' | 'm26'
  return CTRL_ORDER.map((k) => {
    const items = firm.filter((it) => (scope === 'all' || it.active) && (it.ctrl || 'nice') === k)
    const sum = items.reduce((s, it) => s + (it[yk] || 0), 0)
    const rows = [...items].sort((a, b) => (b[yk] || 0) - (a[yk] || 0)).map((it) => ({ name: it.name, v: it[yk] || 0 }))
    return { key: k, label: CTRL_LABELS[k], sum, rows }
  }).filter((g) => g.rows.length > 0)
}

/** Firmenkosten nach dem freien Kategorie-Feld gruppiert (Betrag je Kategorie, Monats-Werte des
 *  Jahres) - beantwortet "welcher Betrag fuer welche Kategorie". Absteigend nach Summe. */
export function firmCategoryGroups(firm: FirmCost[], year: YearKey, scope: CostScope = 'active'): CostGroup[] {
  const yk = ('m' + year) as 'm24' | 'm25' | 'm26'
  const map = new Map<string, Array<{ name: string; v: number }>>()
  for (const it of firm) {
    if (scope === 'active' && !it.active) continue
    const cat = it.category.trim() || '(ohne Kategorie)'
    if (!map.has(cat)) map.set(cat, [])
    map.get(cat)!.push({ name: it.name, v: it[yk] || 0 })
  }
  return [...map.entries()]
    .map(([cat, rows]) => ({ key: cat, label: cat, sum: rows.reduce((s, r) => s + r.v, 0), rows: rows.sort((a, b) => b.v - a.v) }))
    .sort((a, b) => b.sum - a.sum)
}

/** Private Ausgaben nach Lebensbereich: Wohnen / Auto / KV-PV (fix) / Lebenshaltung. scope filtert
 *  aktive vs. alle. Auto (Fachregel: eigener Bereich, getrennt von Lebenshaltung) wird ZUERST
 *  gematcht, damit z.B. "Auto - Tank" nicht versehentlich in Wohnen/Lebenshaltung faellt. */
/** Lebensbereich eines Privat-Postens aus dem Namen (Keyword-Heuristik) - EINE Wahrheit fuer die
 *  Audit-Gruppierung (privLebensbereichGroups) UND den Tabellen-Filter (PrivCostList, 2a). Auto wird
 *  ZUERST gematcht (sonst faellt z.B. "Auto - Tank" faelschlich in Wohnen/Lebenshaltung). KV/PV ist
 *  KEIN Posten-Bereich (fixe Berechnung kvMon), daher hier nicht enthalten. */
export type PrivBereich = 'wohnen' | 'auto' | 'leben'
export const PRIV_BEREICH_LABELS: Record<PrivBereich, string> = { wohnen: 'Wohnen', auto: 'Auto', leben: 'Lebenshaltung' }
export function privLebensbereich(name: string): PrivBereich {
  const nm = name.toLowerCase()
  if (['auto', 'kfz', 'tank', 'sprit', 'benzin', 'leasing', 'adac'].some((k) => nm.includes(k))) return 'auto'
  if (['miete', 'wohn', 'strom', 'internet', 'nebenkosten'].some((k) => nm.includes(k))) return 'wohnen'
  return 'leben'
}

export function privLebensbereichGroups(priv: PrivCost[], kinder: number, scope: CostScope = 'active'): CostGroup[] {
  const wohnen: Array<{ name: string; v: number }> = []
  const auto: Array<{ name: string; v: number }> = []
  const leben: Array<{ name: string; v: number }> = []
  for (const it of priv) {
    if (scope === 'active' && !it.active) continue
    const b = privLebensbereich(it.name)
    ;(b === 'auto' ? auto : b === 'wohnen' ? wohnen : leben).push({ name: it.name, v: it.amt })
  }
  const kv = kvMon(kinder)
  const groups: CostGroup[] = []
  if (wohnen.length) groups.push({ key: 'wohnen', label: 'Wohnen', sum: wohnen.reduce((s, r) => s + r.v, 0), rows: wohnen })
  if (auto.length) groups.push({ key: 'auto', label: 'Auto', sum: auto.reduce((s, r) => s + r.v, 0), rows: auto })
  groups.push({ key: 'kvpv', label: 'KV / PV', sum: kv, rows: [{ name: 'Kranken- und Pflegeversicherung', v: kv }] })
  if (leben.length) groups.push({ key: 'leben', label: 'Lebenshaltung', sum: leben.reduce((s, r) => s + r.v, 0), rows: leben })
  return groups
}
