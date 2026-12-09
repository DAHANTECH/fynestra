/**
 * Steuer-Engine 2026 - native TypeScript-Portierung (Loesung B) der Steuermathematik
 * aus dem Finanzrechner-Isolat (`public/tools/finanzrechner/index.html`).
 *
 * Alle Formeln + Konstanten sind BYTE-TREU aus dem alten HTML-Monolithen uebernommen
 * (Funktionen calcESt/calcGewSt/calcSoli/calcKiSt/calcGmbH/calcKvPv etc.). Diese Engine
 * ist gegen das Isolat differential-bewiesen (scripts/verify-tax-engine-differential.py
 * -> >=500 Inputs, 100% Match). Das Isolat bleibt das Oracle; diese Engine ist die
 * wartbare, testbare Grundlage fuer die spaetere native UI.
 *
 * WICHTIG: Hier wird NICHT "korrektes Steuerrecht" nachgebaut, sondern exakt das
 * Verhalten des Isolats (z.B. KEINE §35-GewSt-Anrechnung auf die ESt - der Monolith
 * subtrahiert ESt und GewSt unabhaengig). Aenderungen an Formeln wuerden den
 * Differential-Beweis brechen.
 */

// ---- §32a EStG 2026 (BMF-PAP 2026), Knickpunkte + Koeffizienten aus dem Isolat ----
export const GRUNDFREIBETRAG = 12348
export const SOLI_FREIGRENZE = 20350
export const GEWST_FREIBETRAG = 24500

/** Einkommensteuer 2026 nach §32a (Grundtarif). zvE = Gewinn (GFB in der Formel eingebaut). */
function tarifUngerundet(zvE: number): number {
  if (zvE <= 12348) return 0
  if (zvE <= 17799) {
    // Zone 2: Eingangsprogression (14% - 23,97%)
    const y = (zvE - 12348) / 10000
    return (914.51 * y + 1400) * y
  }
  if (zvE <= 69878) {
    // Zone 3: Mittlere Progression (23,97% - 42%)
    const z = (zvE - 17799) / 10000
    return (173.1 * z + 2397) * z + 1034.87
  }
  if (zvE <= 277825) {
    // Zone 4: Spitzensteuersatz 42%
    return 0.42 * zvE - 11135.63
  }
  // Zone 5: Reichensteuersatz 45%
  return 0.45 * zvE - 19470.38
}

/** Bestehende Rundung für die bisherigen Rechner. */
export function calcESt(zvE: number): number {
  return Math.max(0, Math.round(tarifUngerundet(zvE)))
}

/** § 32a Abs. 1: Einkommen und Steuer auf volle Euro abrunden. */
export function calcEStGesetzlich(zvE: number): number {
  return Math.max(0, Math.floor(tarifUngerundet(Math.floor(zvE))))
}

/** Einzelunternehmen: voller Hunderter, Freibetrag, voller Euro Messbetrag. */
export function calcGewStGesetzlich(gewinn: number, hebesatz: number): { messbetrag: number; gewst: number } {
  const ertrag = Math.max(0, Math.floor(gewinn / 100) * 100 - GEWST_FREIBETRAG)
  const messbetrag = Math.floor(ertrag * 35 / 1000)
  return { messbetrag, gewst: messbetrag * hebesatz / 100 }
}

/** § 35: vereinfachter Höchstbetrag bei ausschließlich gewerblichen Einkünften. */
export function anrechnung35(messbetrag: number, gewst: number, est: number): number {
  return Math.min(4 * messbetrag, gewst, est)
}

/** Grenzsteuersatz in % (Anzeige). Byte-treu inkl. der eigenwilligen Rundung des Isolats. */
export function calcEstGrenzsatz(gewinn: number): number {
  if (gewinn <= 12348) return 0
  if (gewinn <= 17799) {
    const y = (gewinn - 12348) / 10000
    return (Math.round((2 * 914.51 * y + 1400) / 100) / 100) * 100
  }
  if (gewinn <= 69878) return Math.round(((2 * 173.1 * (gewinn - 17799)) / 10000 + 2397) / 10) / 10
  if (gewinn <= 277825) return 42
  return 45
}

/** ESt mit Ehegattensplitting: Tarif auf halben Gewinn, verdoppelt. */
export function calcEStMitSplitting(gewinn: number, verheiratet: boolean): number {
  if (!verheiratet) return calcESt(gewinn)
  return calcESt(Math.round(gewinn / 2)) * 2
}

export function calcEstGrenzsatzMitSplitting(gewinn: number, verheiratet: boolean): number {
  if (!verheiratet) return calcEstGrenzsatz(gewinn)
  return calcEstGrenzsatz(Math.round(gewinn / 2))
}

/**
 * Grenzsteuersatz in % - UNGERUNDETE Variante des Progressions-Top-Widgets / Steuer-Optimizers.
 * Byte-treu zur Isolat-Funktion `_calcGrenzESt` (rlProg-Top-IIFE), die den rohen Grenzsatz liefert
 * (Cap bei 100) und das Runden der ANZEIGE (toFixed(1)) ueberlaesst.
 *
 * BEWUSSTE ABGRENZUNG zu `calcEstGrenzsatz` (oben): jene ist byte-treu zur Haupt-Calc-Funktion
 * (gleichnamig im Isolat), die in Zone 2 auf ganze Prozent und in Zone 3 auf 0,1 % VORrundet -
 * fuer die ESt-Karten-Unterzeile. Beide Isolat-Funktionen divergieren in Zone 2 (12.348-17.799,
 * bzw. split-verdoppelt verheiratet): dort gibt die Haupt-Funktion 19,0 %, das Top-Widget 18,9 %.
 * Der Steuer-Optimizer zeigt den Top-Widget-Wert (`_fmtPct`), daher diese eigene Funktion - sonst
 * waere die Diagnose nicht werte-treu zum Oracle.
 */
export function calcEstGrenzsatzExakt(gewinn: number): number {
  if (gewinn <= 12348) return 0
  if (gewinn <= 17799) {
    const y = (gewinn - 12348) / 10000
    return Math.min(100, (2 * 914.51 * y + 1400) / 100)
  }
  if (gewinn <= 69878) {
    const z = (gewinn - 17799) / 10000
    return Math.min(100, (2 * 173.1 * z + 2397) / 100)
  }
  if (gewinn <= 277825) return 42
  return 45
}

/** Ungerundeter Grenzsteuersatz mit Splitting (Tarif auf den halben Gewinn). Byte-treu zu
 *  `_calcGrenzEStSplit` des Isolat-Top-Widgets. */
export function calcEstGrenzsatzExaktMitSplitting(gewinn: number, verheiratet: boolean): number {
  return calcEstGrenzsatzExakt(verheiratet ? Math.round(gewinn / 2) : gewinn)
}

/** Gewerbesteuer: (Gewinn - 24.500) x 3,5% x Hebesatz/100. */
export function calcGewSt(gewinn: number, hebesatz: number, active: boolean): number {
  if (!active) return 0
  const steuerpflicht = Math.max(0, gewinn - 24500)
  return Math.round((steuerpflicht * 0.035 * hebesatz) / 100)
}

/** Soli 2026: Freigrenze 20.350, Milderungszone (min aus 5,5% ESt und 11,9% ueber Freigrenze). */
export function calcSoli(est: number, active: boolean): number {
  if (!active) return 0
  const FREIGRENZE = 20350
  if (est <= FREIGRENZE) return 0
  const vollSoli = est * 0.055
  const milderung = (est - FREIGRENZE) * 0.119
  return Math.round(Math.min(vollSoli, milderung))
}

/** Kirchensteuer: kiStSatz % der ESt (0 = nicht Mitglied). */
export function calcKiSt(est: number, kiStSatz: number): number {
  if (!kiStSatz) return 0
  return Math.round((est * kiStSatz) / 100)
}

export interface GfEst {
  est: number
  soli: number
  kiSt: number
  total: number
}

/** ESt+Soli+KiSt auf das GF-Gehalt (Naeherung: keine SV-Abzuege, kein WK-Pauschbetrag). */
export function calcGFEst(gfGehalt: number, kiStSatz: number, soliOn: boolean, verheiratet: boolean): GfEst {
  const est = calcEStMitSplitting(gfGehalt, verheiratet || false)
  const soli = calcSoli(est, soliOn)
  const kiSt = calcKiSt(est, kiStSatz)
  return { est, soli, kiSt, total: est + soli + kiSt }
}

/** Netto nach allen Ertragsteuern (EU-Pfad). KEINE §35-Anrechnung (1:1 zum Isolat). */
export function calcNettoNachSteuern(
  gewinn: number,
  verheiratet: boolean,
  kiStSatz: number,
  soliOn: boolean,
  gewStOn: boolean,
  hebesatz: number,
): number {
  const est = calcEStMitSplitting(gewinn, verheiratet)
  const gewSt = calcGewSt(gewinn, hebesatz, gewStOn)
  const soli = calcSoli(est, soliOn)
  const kiSt = calcKiSt(est, kiStSatz)
  return gewinn - est - gewSt - soli - kiSt
}

/** Rueckwaerts: benoetigter Jahresgewinn fuer ein Ziel-Jahresnetto (Bisektion, 60 Iterationen). */
export function calcBenoetigterGewinnFuerNetto(
  zielJahr: number,
  verheiratet: boolean,
  kiStSatz: number,
  soliOn: boolean,
  gewStOn: boolean,
  hebesatz: number,
): number {
  let lo = zielJahr
  let hi = zielJahr * 4
  for (let i = 0; i < 60; i++) {
    const mid = (lo + hi) / 2
    if (calcNettoNachSteuern(mid, verheiratet, kiStSatz, soliOn, gewStOn, hebesatz) < zielJahr) lo = mid
    else hi = mid
  }
  return Math.round((lo + hi) / 2)
}

/** Rueckwaerts (GmbH-Modus): benoetigtes GF-Jahresbrutto fuer ein Ziel-Jahresnetto.
 *  BYTE-TREU aus rlCalcReverse (GmbH-Zweig des Isolats): Bisektion mit lo=zielJahr,
 *  hi=zielJahr*3, GENAU 60 Iterationen OHNE early break, n = m - calcGFEst(m,...).total.
 *  Anders als der EU-Reverse (hi=zielJahr*4): das GF-Gehalt traegt nur ESt+Soli+KiSt
 *  (kein GewSt/Hebesatz), daher nutzt diese Funktion ausschliesslich kiStSatz/soliOn/
 *  verheiratet. Aenderung an Bounds/Iterationszahl/Reihenfolge braeche den Differential-Beweis. */
export function calcBenoetigtesGfBruttoFuerNetto(
  zielJahr: number,
  kiStSatz: number,
  soliOn: boolean,
  verheiratet: boolean,
): number {
  let lo = zielJahr
  let hi = zielJahr * 3
  for (let j = 0; j < 60; j++) {
    const m = (lo + hi) / 2
    const n = m - calcGFEst(m, kiStSatz, soliOn, verheiratet).total
    if (n < zielJahr) lo = m
    else hi = m
  }
  return Math.round((lo + hi) / 2)
}

export interface GmbhResult {
  kst: number
  soliKst: number
  gewStGmbH: number
  corpTax: number
  divTax: number
  soliDiv: number
  totalDistributed: number
  remaining: number
}

/** GmbH: KSt 15% + Soli 5,5% + GewSt (3,5% x Hebesatz, OHNE Freibetrag), dann KapESt 25% + Soli. */
export function calcGmbH(gewinn: number, hebesatz: number = 438): GmbhResult {
  hebesatz = hebesatz || 438 // byte-treu zum Isolat: faengt 0 / NaN / '' (nicht nur undefined)
  const kst = Math.round(gewinn * 0.15) // Koerperschaftsteuer 15%
  const soliKst = Math.round(kst * 0.055) // Soli auf KSt
  const gewStGmbH = Math.round((gewinn * 0.035 * hebesatz) / 100) // GewSt ohne Freibetrag!
  const corpTax = kst + soliKst + gewStGmbH
  const remaining = Math.max(0, gewinn - corpTax)
  const divTax = Math.round(remaining * 0.25) // KapESt 25%
  const soliDiv = Math.round(divTax * 0.055) // Soli auf KapESt
  const totalDistributed = corpTax + divTax + soliDiv
  return { kst, soliKst, gewStGmbH, corpTax, divTax, soliDiv, totalDistributed, remaining }
}

export interface GmbhKorpResult {
  /** Koerperschaftsteuer 15% (UNGERUNDET, byte-treu zum Oracle). */
  kst: number
  /** Soli 5,5% auf die KSt (UNGERUNDET; keine Freigrenze bei Koerperschaften). */
  soliK: number
  /** Gewerbesteuer (3,5% x Hebesatz, OHNE Freibetrag; nur wenn gewStOn). */
  gewSt: number
  /** kst + soliK + gewSt (Steuer auf Unternehmensebene, vor Ausschüttung). */
  gesamt: number
  /** gesamt / gewinn * 100 (effektiver Unternehmenssteuersatz). */
  effRate: number
}

/**
 * GmbH-Unternehmensebene fuer die Steuerprogressions-GmbH-Compare-Linie: KSt 15% + Soli 5,5%
 * auf die KSt (keine Freigrenze bei Koerperschaften) + GewSt (3,5% x Hebesatz, OHNE Freibetrag).
 *
 * BYTE-TREU zur Isolat-Funktion `_calcGmbhKorp` der rlProg-Wiki-IIFE (index.html ~Z.8604) - kst und
 * soliK sind dort bewusst UNGERUNDET (nur die GewSt wird via Math.round gerundet). Daher NICHT
 * identisch mit `calcGmbH().corpTax`, das kst/soliKst rundet (und zusaetzlich KapESt fuer den
 * Vollausschuettungs-Pfad liefert) - die Rundungen divergieren, deshalb eine eigene byte-treue
 * Funktion statt Wiederverwendung (keine zweite Wahrheit, aber auch keine falsche Gleichsetzung).
 * Der Hebesatz-Fallback (0 -> 438) liegt wie bei der EU-Progression in der Aufrufschicht (progView
 * via effHebesatz), nicht hier - diese Funktion rechnet roh mit dem uebergebenen Hebesatz.
 */
export function computeGmbhKorp(gewinn: number, gewStOn: boolean, hebesatz: number): GmbhKorpResult {
  if (gewinn <= 0) return { kst: 0, soliK: 0, gewSt: 0, gesamt: 0, effRate: 0 }
  const kst = gewinn * 0.15
  const soliK = kst * 0.055
  const gewSt = gewStOn ? Math.round((gewinn * 0.035 * hebesatz) / 100) : 0
  const gesamt = kst + soliK + gewSt
  return { kst, soliK, gewSt, gesamt, effRate: (gesamt / gewinn) * 100 }
}

export interface GmbhKorpTopResult {
  /** Koerperschaftsteuer 15% (GERUNDET, byte-treu zum Top-Widget). */
  kst: number
  /** Gewerbesteuer (3,5% x Hebesatz, MIT 24.500-Freibetrag; nur wenn gewStOn). */
  gewSt: number
  /** kst + gewSt (Steuer auf Unternehmensebene). KEIN SoliK. */
  gesamt: number
  /** gesamt / gewinn * 100 (effektiver Unternehmenssteuersatz). */
  effRate: number
}

/**
 * GmbH-Unternehmensebene fuer das REICHE Progressions-TOP-Widget (gmbh-/compare-Chartmodus,
 * 5-Spalten-Vergleichstabelle, Abgeltung-Popup): KSt 15% (GERUNDET) + GewSt (3,5% x Hebesatz,
 * MIT 24.500-Freibetrag, nur wenn gewStOn). KEIN SoliK.
 *
 * BYTE-TREU zur Isolat-Funktion `_calcGmbhKorp` des Top-Widgets (index.html ~Z.7607, IIFE der
 * `.rl-prog-card`): `kst = Math.round(g*0.15)`, `gwst = _calcGewSt(g, hebesatz, gewStOn)` (= die
 * GewSt MIT Freibetrag, identisch zur Engine-`calcGewSt`), `ges = kst + gwst`. Gibt bei g <= 0
 * { gesamt: 0, effRate: 0 } zurueck.
 *
 * ⚠️ BEWUSSTE ABGRENZUNG zu `computeGmbhKorp` (oben, Wiki-Widget, Z.~8604) - drei Divergenzen,
 * daher eine EIGENE byte-treue Funktion statt Wiederverwendung (keine Doppellogik, aber auch keine
 * falsche Gleichsetzung; vgl. calcEstGrenzsatzExakt vs calcEstGrenzsatz):
 *   1. KSt hier GERUNDET (Math.round), beim Wiki UNGERUNDET.
 *   2. KEIN SoliK hier; das Wiki addiert soliK = kst*0.055.
 *   3. GewSt hier MIT 24.500-Freibetrag (calcGewSt); das Wiki rechnet OHNE Freibetrag.
 * Die beiden GmbH-Saetze divergieren damit deutlich (z.B. bei 105k um mehrere hundert Euro).
 * Der Hebesatz-Fallback (0 -> 438) liegt wie bei der EU-/Wiki-Progression in der Aufrufschicht
 * (progView via effHebesatz), nicht hier - diese Funktion rechnet roh mit dem uebergebenen Hebesatz.
 */
export function computeGmbhKorpTop(gewinn: number, gewStOn: boolean, hebesatz: number): GmbhKorpTopResult {
  if (gewinn <= 0) return { kst: 0, gewSt: 0, gesamt: 0, effRate: 0 }
  const kst = Math.round(gewinn * 0.15)
  const gewSt = calcGewSt(gewinn, hebesatz, gewStOn)
  const gesamt = kst + gewSt
  return { kst, gewSt, gesamt, effRate: (gesamt / gewinn) * 100 }
}

/**
 * Rueckwaerts (Top-Widget Ziel-Netto-Eingang): benoetigter Jahresgewinn (Brutto) fuer ein
 * Ziel-JAHRES-Netto im EU-Pfad (volle Ertragsteuer ESt+GewSt+Soli+KiSt).
 *
 * BYTE-TREU zu `_findBrutto` des Top-Widgets (index.html ~Z.7634): Bisektion lo=netto, hi=netto*3,
 * bis zu 60 Iterationen MIT early break (`Math.abs(t.netto - netto) < 0.5`), Vergleichsnetto =
 * `_calcAll(mid).netto` = `Math.max(0, mid - (ESt+GewSt+Soli+KiSt))`. Rueckgabe `Math.round((lo+hi)/2)`.
 * netto < 1 -> 0.
 *
 * ⚠️ BEWUSSTE ABGRENZUNG zu `calcBenoetigterGewinnFuerNetto` (oben, Slice-3 Wunsch-Netto-Reverse) -
 * drei Divergenzen, daher eine eigene byte-treue Funktion:
 *   1. Obere Schranke hi = netto*3 (Top), nicht zielJahr*4 (Slice 3).
 *   2. early break bei |netto - ziel| < 0,5 (Top); Slice 3 laeuft stets alle 60 Iterationen.
 *   3. Vergleichsnetto mit Math.max(0, ...) (Top, via _calcAll); Slice-3-`calcNettoNachSteuern`
 *      klemmt nicht. (In der praktischen Bisektionsspanne identisch, aber byte-treu getrennt.)
 * Aenderung an Bounds/Iterationszahl/Break/Klemmung braeche den Differential-Beweis.
 */
export function findBruttoFuerZielNetto(
  zielNettoJahr: number,
  verheiratet: boolean,
  kiStSatz: number,
  soliOn: boolean,
  gewStOn: boolean,
  hebesatz: number,
): number {
  if (!zielNettoJahr || zielNettoJahr < 1) return 0
  let lo = zielNettoJahr
  let hi = zielNettoJahr * 3
  for (let i = 0; i < 60; i++) {
    const mid = (lo + hi) / 2
    const est = calcEStMitSplitting(mid, verheiratet)
    const gewSt = calcGewSt(mid, hebesatz, gewStOn)
    const soli = calcSoli(est, soliOn)
    const kiSt = calcKiSt(est, kiStSatz)
    const netto = Math.max(0, mid - (est + gewSt + soli + kiSt))
    if (Math.abs(netto - zielNettoJahr) < 0.5) break
    if (netto < zielNettoJahr) lo = mid
    else hi = mid
  }
  return Math.round((lo + hi) / 2)
}

export interface ZoneInfo {
  zone: number
  name: string
  grenz: number
}

/** Tarifzone + Grenzsteuersatz (Anzeige). Grenz-Rundung byte-treu zum Isolat (getZoneInfo). */
export function getZoneInfo(gewinn: number): ZoneInfo {
  if (gewinn <= 12348) return { zone: 1, name: 'Grundfreibetrag (steuerfrei)', grenz: 0 }
  if (gewinn <= 17799) {
    const y = (gewinn - 12348) / 10000
    const grenz = Math.round((2 * 914.51 * y + 1400) / 10) / 10
    return { zone: 2, name: 'Untere Progression', grenz }
  }
  if (gewinn <= 69878) {
    const z = (gewinn - 17799) / 10000
    const grenz2 = Math.round((2 * 173.1 * z + 2397) / 10) / 10
    return { zone: 3, name: 'Obere Progression', grenz: grenz2 }
  }
  if (gewinn <= 277825) return { zone: 4, name: 'Spitzensteuersatz', grenz: 42 }
  return { zone: 5, name: 'Reichensteuersatz', grenz: 45 }
}

// ---- GKV/PV 2026 (Selbststaendige / freiwillig GKV), Konstanten aus dem Isolat ----
export const KV_ALLG_SATZ = 14.6 // allg. Beitragssatz mit Krankengeldanspruch
export const KV_ERM_SATZ = 14.0 // ermaessigter Satz ohne Krankengeld
export const KV_ZUSATZ_AVG = 3.29 // Rechenannahme für den Zusatzbeitrag; kein persönlicher Beitrag
export const KV_BBG_MON = 5812.5 // Beitragsbemessungsgrenze KV/PV 2026 pro Monat
export const KV_MINDEST_BMG = 1318.33 // Mindest-Bemessungsgrundlage Selbststaendige 2026

/** Pflegeversicherungs-Beitragssatz 2026 je nach Kinderzahl. */
export function pvBeitragssatz(kinder: number): number {
  if (kinder === 0) return 4.2 // 3,6% + 0,6% Kinderlosenzuschlag
  if (kinder === 1) return 3.6
  if (kinder === 2) return 3.35
  if (kinder === 3) return 3.1
  if (kinder === 4) return 2.85
  return 2.6 // 5+ Kinder
}

export interface KvPvResult {
  bmgMon: number
  kvSatz: number
  pvSatz: number
  kvMon: number
  pvMon: number
  gesMon: number
  gesJahr: number
}

/** GKV+PV-Beitrag fuer freiwillig Versicherte (Selbststaendige) 2026. */
export function calcKvPv(jahreseinkommen: number, kinder: number, mitKrankengeld: boolean): KvPvResult {
  const bmgMon = Math.min(KV_BBG_MON, Math.max(KV_MINDEST_BMG, jahreseinkommen / 12))
  const kvSatz = (mitKrankengeld ? KV_ALLG_SATZ : KV_ERM_SATZ) + KV_ZUSATZ_AVG
  const pvSatz = pvBeitragssatz(kinder)
  const kvMon = Math.round((bmgMon * kvSatz) / 100 * 100) / 100
  const pvMon = Math.round((bmgMon * pvSatz) / 100 * 100) / 100
  return {
    bmgMon,
    kvSatz,
    pvSatz,
    kvMon,
    pvMon,
    gesMon: Math.round((kvMon + pvMon) * 100) / 100,
    gesJahr: Math.round((kvMon + pvMon) * 12),
  }
}

// ---- High-Level: EU-/Einzelunternehmer-Ergebnis (spiegelt renderRuecklagen, EU-Pfad) ----
export interface EuInput {
  gewinn: number
  hebesatz: number
  verheiratet: boolean
  /** 0 = nicht Mitglied, 8 = Bayern/BW, 9 = andere BL */
  kiStSatz: number
  soliOn: boolean
  gewStOn: boolean
  kinder: number
}

export interface EuResult {
  est: number
  gewSt: number
  soli: number
  kiSt: number
  /** est + gewSt + soli + kiSt (ohne USt) */
  ertragSteuer: number
  nettoJahr: number
  /** Math.round((gewinn - ertragSteuer) / 12) - wie im Isolat angezeigt */
  nettoMon: number
  grenzsatz: number
  zone: ZoneInfo
  kv: KvPvResult
}

/** Berechnet den EU-Pfad exakt wie renderRuecklagen (ohne USt, ohne DOM). */
export function computeEU(input: EuInput): EuResult {
  const { gewinn, hebesatz, verheiratet, kiStSatz, soliOn, gewStOn, kinder } = input
  const est = calcEStMitSplitting(gewinn, verheiratet)
  const gewSt = calcGewSt(gewinn, hebesatz, gewStOn)
  const soli = calcSoli(est, soliOn)
  const kiSt = calcKiSt(est, kiStSatz)
  const ertragSteuer = est + gewSt + soli + kiSt
  const nettoJahr = gewinn - ertragSteuer
  return {
    est,
    gewSt,
    soli,
    kiSt,
    ertragSteuer,
    nettoJahr,
    nettoMon: Math.round(nettoJahr / 12),
    grenzsatz: calcEstGrenzsatz(gewinn),
    zone: getZoneInfo(gewinn),
    kv: calcKvPv(gewinn, kinder, false),
  }
}

// ---- High-Level: GmbH-Modus (spiegelt renderRuecklagenGmbH) ----
// WICHTIG: Der GmbH-MODUS rechnet ANDERS als calcGmbH() (= Vollausschuettungs-Vergleich
// in der EU-Box). Hier zahlt der GF ein Gehalt (mit ESt), der Restgewinn bleibt in der
// GmbH und traegt nur Koerperschaftsteuer + GewSt (KEINE KapESt/Ausschuettung, da
// thesauriert). soliKst ist hier soliOn-gated; GewSt faellt immer an (GmbH hat keinen
// Freibetrag und keinen gewStOn-Schalter). Byte-treu zu renderRuecklagenGmbH.
export interface GmbhModeInput {
  gewinn: number
  hebesatz: number
  gfGehalt: number
  verheiratet: boolean
  kiStSatz: number
  soliOn: boolean
  kinder: number
}

export interface GmbhModeResult {
  gmbhGewinn: number
  kst: number
  soliKst: number
  gewSt: number
  /** kst + soliKst + gewSt (Koerperschaftsebene, thesauriert) */
  corpTax: number
  gfEst: GfEst
  /** corpTax + gfEst.total (ohne USt) */
  totalTax: number
  gfNetto: number
  /** Math.round(gfNetto / 12) - wie im Isolat als "GF Netto / Monat" angezeigt */
  gfNettoMon: number
  /** Tarifzone des GF-GEHALTS (nicht des Gewinns) */
  zone: ZoneInfo
  /** GKV/PV auf das GF-Gehalt */
  kv: KvPvResult
}

/** Berechnet den GmbH-Modus exakt wie renderRuecklagenGmbH (ohne USt, ohne DOM). */
export function computeGmbH(input: GmbhModeInput): GmbhModeResult {
  const { gewinn, hebesatz, gfGehalt, verheiratet, kiStSatz, soliOn, kinder } = input
  const gmbhGewinn = Math.max(0, gewinn - gfGehalt)
  const kst = Math.round(gmbhGewinn * 0.15)
  const soliKst = soliOn ? Math.round(kst * 0.055) : 0
  const gewSt = Math.round((gmbhGewinn * 0.035 * hebesatz) / 100)
  const corpTax = kst + soliKst + gewSt
  const gfEst = calcGFEst(gfGehalt, kiStSatz, soliOn, verheiratet)
  const totalTax = corpTax + gfEst.total
  const gfNetto = Math.max(0, gfGehalt - gfEst.total)
  return {
    gmbhGewinn,
    kst,
    soliKst,
    gewSt,
    corpTax,
    gfEst,
    totalTax,
    gfNetto,
    gfNettoMon: Math.round(gfNetto / 12),
    zone: getZoneInfo(gfGehalt),
    kv: calcKvPv(gfGehalt, kinder, false),
  }
}

// ---- Umsatz-Rechner (USt-Liquiditaet) - byte-treu aus renderUmsatzRechner (netto-Modus) ----
// Leitet aus Umsatz/Ausgaben/USt-Satz/Vorsteuerquote den Jahresgewinn UND die USt-Zahllast ab.
// Speist im nativen Rechner den Gewinn-Input des Kerns (Slice 1) und liefert die USt-Ruecklage/Mon.
// Der Brutto-Eingabemodus des Isolats (rlBnMode='brutto') ist hier NICHT abgebildet (bleibt im
// iframe-Isolat) - der Default-Modus 'netto' nimmt die Eingabe direkt als Netto-Umsatz.
export interface UmsatzInput {
  /** Netto-Jahresumsatz. */
  umsatz: number
  /** Betriebsausgaben (netto, exkl. USt). */
  ausgaben: number
  /** USt-Satz in % (19 oder 7). */
  ustSatz: number
  /** Vorsteuerquote 0..1 - Anteil der Ausgaben mit abziehbarer dt. USt. */
  vstQuote: number
}

export interface UmsatzResult {
  /** umsatz - ausgaben (kann negativ sein - so in der Umsatz-Box angezeigt). */
  gewinn: number
  /** USt auf den Umsatz: round(umsatz * ustSatz / 100). */
  ustKollektiert: number
  /** Abziehbare Vorsteuer: round(ausgaben * vstQuote * ustSatz / 100). */
  vorsteuer: number
  /** Zahllast ans FA / Jahr: max(0, ustKollektiert - vorsteuer). */
  ustNetto: number
  /** USt-Ruecklage / Monat: round(ustNetto / 12). */
  ustMon: number
}

/** Umsatz-Rechner (netto-Modus) byte-treu aus renderUmsatzRechner: Gewinn = umsatz - ausgaben,
 *  Zahllast = max(0, USt auf Umsatz - abziehbare Vorsteuer), als Monatswert gerundet. */
export function computeUmsatz(input: UmsatzInput): UmsatzResult {
  const { umsatz, ausgaben, ustSatz, vstQuote } = input
  const ustKollektiert = Math.round((umsatz * ustSatz) / 100)
  const vorsteuer = Math.round((ausgaben * vstQuote * ustSatz) / 100)
  const ustNetto = Math.max(0, ustKollektiert - vorsteuer)
  return {
    gewinn: umsatz - ausgaben,
    ustKollektiert,
    vorsteuer,
    ustNetto,
    ustMon: Math.round(ustNetto / 12),
  }
}

/**
 * Brutto-/Netto-Umsatz-Umschalter (rlBnMode): wandelt die Roh-Eingabe des Umsatz-Felds in den
 * NETTO-Umsatz, der `computeUmsatz`/`effectiveGewinn` speist.
 *
 * BYTE-TREU zu renderUmsatzRechner (index.html ~Z.6095): im 'brutto'-Modus mit USt-Satz > 0 wird die
 * Eingabe als Brutto verstanden und herausgerechnet `Math.round(eingabe / (1 + ustSatz/100))`; sonst
 * (netto-Modus ODER ustSatz === 0) ist die Eingabe bereits der Netto-Umsatz. Reine Eingabe-Transform,
 * KEINE Steuermathematik - der Netto-Umsatz fliesst danach unveraendert in computeUmsatz.
 */
export function nettoUmsatzVonEingabe(eingabe: number, bnMode: 'netto' | 'brutto', ustSatz: number): number {
  if (bnMode === 'brutto' && ustSatz > 0) return Math.round(eingabe / (1 + ustSatz / 100))
  return eingabe
}

/** USt-Auto-Schaetzung byte-treu aus der renderRuecklagen-Logik: ohne aktiven Umsatz-Rechner wird
 *  die USt-Ruecklage/Monat als Faustformel round(gewinn * ustSatz/100 / 12) geschaetzt (Annahme:
 *  alle Ausgaben USt-pflichtig). gewinn <= 0 -> 0. In der UI mit Schaetz-Warnhinweis gekennzeichnet. */
export function estimateUstMon(gewinn: number, ustSatz: number): number {
  if (gewinn <= 0) return 0
  return Math.round((gewinn * (ustSatz / 100)) / 12)
}
