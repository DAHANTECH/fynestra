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

// ---- Tarifstand je Jahr: einzige Quelle aller Steuer- und Beitragswerte ----
/**
 * Werte eines Tarifjahres. Jede Zahl mit Fundstelle; Stand der Recherche 29.12.2026.
 * [HART] Ist ein Wert für ein Jahr nicht amtlich festgelegt, gilt der Vorjahreswert weiter und
 * `hinweis` sagt das in der Oberfläche. Nichts schätzen.
 */
export interface Tarif {
  jahr: number
  /** Jahr, dessen Einkommensteuerwerte gelten (2026 für 2027, solange keine Änderung verkündet ist). */
  estStand: number
  /** Kurzer Text für die Oberfläche. */
  hinweis: string
  // § 32a Abs. 1 EStG: Zonengrenzen (letzter Euro der Zone) und Formelkoeffizienten
  gfb: number
  z2Ende: number
  z3Ende: number
  z4Ende: number
  a2: number; b2: number
  a3: number; b3: number; c3: number
  c4: number
  c5: number
  /** § 3 Abs. 3 Satz 1 Nr. 2 SolZG (Einzelveranlagung); Zusammenveranlagung das Doppelte (Nr. 1). */
  soliFreigrenze: number
  /** § 11 Abs. 1 Satz 3 Nr. 1 und Abs. 2 GewStG. */
  gewstFreibetrag: number
  gewstMesszahl: number
  /** § 35 Abs. 1 Satz 1 Nr. 1 EStG. */
  faktor35: number
  /** § 23 Abs. 1 KStG. */
  kstSatz: number
  // GKV/PV für freiwillig versicherte Selbstständige
  kvAllg: number
  kvErm: number
  /** Rechenannahme Zusatzbeitrag; kassenindividuell abweichend. */
  kvZusatzAvg: number
  kvBbgMon: number
  pvBbgMon: number
  kvMindestBmg: number
  pvSatz: number
  pvZuschlagKinderlos: number
  pvAbschlagJeKind: number
}

export const TARIFE: Record<2026 | 2027, Tarif> = {
  2026: {
    jahr: 2026, estStand: 2026,
    hinweis: 'Tarifstand 2026.',
    // § 32a Abs. 1 EStG i. d. F. ab VZ 2026 (gesetze-im-internet.de, abgerufen 29.12.2026)
    gfb: 12348, z2Ende: 17799, z3Ende: 69878, z4Ende: 277825,
    a2: 914.51, b2: 1400, a3: 173.1, b3: 2397, c3: 1034.87, c4: 11135.63, c5: 19470.38,
    soliFreigrenze: 20350, // § 3 Abs. 3 SolZG
    gewstFreibetrag: 24500, gewstMesszahl: 0.035, faktor35: 4, kstSatz: 0.15,
    kvAllg: 14.6, kvErm: 14.0, // §§ 241, 243 SGB V
    kvZusatzAvg: 3.29, // bisherige Rechenannahme des Rechners (amtlicher Durchschnitt 2026: 2,9 %)
    kvBbgMon: 5812.5, pvBbgMon: 5812.5, // SV-Rechengrößen 2026
    kvMindestBmg: 1318.33, // § 240 Abs. 4 SGB V: 1/90 der monatlichen Bezugsgröße 2026 x 30
    pvSatz: 3.6, pvZuschlagKinderlos: 0.6, pvAbschlagJeKind: 0.25, // § 55 Abs. 1 und 3 SGB XI
  },
  2027: {
    jahr: 2027, estStand: 2026,
    hinweis: 'Planjahr 2027: Einkommensteuer 2027 noch nicht amtlich (Einkommensteuerreformgesetz 2027 nicht verabschiedet), Werte 2026. Kranken- und Pflegeversicherung mit den amtlichen Werten 2027.',
    // § 32a Abs. 1 EStG gilt „ab dem Veranlagungszeitraum 2026“ unverändert weiter; der Entwurf
    // BT-Drs. 21/8235 (Grundfreibetrag 12.564 €) ist bis 29.12.2026 nicht beschlossen. Werte 2026.
    gfb: 12348, z2Ende: 17799, z3Ende: 69878, z4Ende: 277825,
    a2: 914.51, b2: 1400, a3: 173.1, b3: 2397, c3: 1034.87, c4: 11135.63, c5: 19470.38,
    soliFreigrenze: 20350, // § 3 Abs. 3 SolZG, unverändert
    // GewStG § 11 und § 35 EStG unverändert; KSt 15 % „für Veranlagungszeiträume bis 2027“ (§ 23 Abs. 1
    // Nr. 1 KStG i. d. F. BGBl. 2025 I Nr. 161); 14 % erst ab 2028.
    gewstFreibetrag: 24500, gewstMesszahl: 0.035, faktor35: 4, kstSatz: 0.15,
    kvAllg: 14.6, kvErm: 14.0,
    kvZusatzAvg: 2.9, // durchschnittlicher Zusatzbeitragssatz 2027, BMG-Bekanntmachung BAnz AT 30.10.2026 B5
    kvBbgMon: 6375, // § 3 SVBezGrV 2027 (BGBl. 2026 I Nr. 387): 76.500 €/Jahr
    // § 55 Abs. 2 SGB XI: 1/360 der JAEG nach § 6 Abs. 7 SGB V; § 2 Abs. 2 SVBezGrV 2027: 72.900 €/Jahr.
    // Das Pflegeneuordnungsgesetz (BR-Drs. 727/26: BBG wie KV, Zuschlag Kinderlose 0,9) ist
    // beschlossen, bis 29.12.2026 aber nicht verkündet. Daher geltendes Recht.
    pvBbgMon: 6075,
    kvMindestBmg: 1376.67, // § 240 Abs. 4 SGB V: 4.130 € x 30 / 90 (Bezugsgröße 2027, § 1 SVBezGrV 2027)
    pvSatz: 3.6, pvZuschlagKinderlos: 0.6, pvAbschlagJeKind: 0.25,
  },
}

/** Wählbare Planjahre der Oberfläche. */
export const PLANJAHRE = [2024, 2025, 2026, 2027]
export const PLANJAHR_MIN = PLANJAHRE[0]
export const PLANJAHR_MAX = PLANJAHRE[PLANJAHRE.length - 1]

/** Tarif eines Planjahres: bis 2026 der Stand 2026, ab 2027 der Stand 2027. */
export function tarifFuer(jahr: number): Tarif {
  return jahr >= 2027 ? TARIFE[2027] : TARIFE[2026]
}

let aktiv: Tarif = TARIFE[2026]
/** Aktiven Tarif für alle Rechner setzen (Planjahr der Oberfläche). */
export function setzeTarifjahr(jahr: number): Tarif {
  aktiv = tarifFuer(jahr)
  return aktiv
}
export function aktiverTarif(): Tarif {
  return aktiv
}

// Bisherige Namen, Stand 2026 (für bestehende Aufrufer und Texte).
export const GRUNDFREIBETRAG = TARIFE[2026].gfb
export const SOLI_FREIGRENZE = TARIFE[2026].soliFreigrenze
export const GEWST_FREIBETRAG = TARIFE[2026].gewstFreibetrag

/** Einkommensteuer nach §32a (Grundtarif). zvE = Gewinn (GFB in der Formel eingebaut). */
function tarifUngerundet(zvE: number, t: Tarif): number {
  if (zvE <= t.gfb) return 0
  if (zvE <= t.z2Ende) {
    // Zone 2: Eingangsprogression (14% - 23,97%)
    const y = (zvE - t.gfb) / 10000
    return (t.a2 * y + t.b2) * y
  }
  if (zvE <= t.z3Ende) {
    // Zone 3: Mittlere Progression (23,97% - 42%)
    const z = (zvE - t.z2Ende) / 10000
    return (t.a3 * z + t.b3) * z + t.c3
  }
  if (zvE <= t.z4Ende) {
    // Zone 4: Spitzensteuersatz 42%
    return 0.42 * zvE - t.c4
  }
  // Zone 5: Reichensteuersatz 45%
  return 0.45 * zvE - t.c5
}

/** Bestehende Rundung für die bisherigen Rechner. */
export function calcESt(zvE: number, t: Tarif = aktiv): number {
  return Math.max(0, Math.round(tarifUngerundet(zvE, t)))
}

/** § 32a Abs. 1: Einkommen und Steuer auf volle Euro abrunden. */
export function calcEStGesetzlich(zvE: number, t: Tarif = aktiv): number {
  return Math.max(0, Math.floor(tarifUngerundet(Math.floor(zvE), t)))
}

/** Einzelunternehmen: voller Hunderter, Freibetrag, voller Euro Messbetrag. */
export function calcGewStGesetzlich(gewinn: number, hebesatz: number, t: Tarif = aktiv): { messbetrag: number; gewst: number } {
  const ertrag = Math.max(0, Math.floor(gewinn / 100) * 100 - t.gewstFreibetrag)
  // Ganzzahlig rechnen (35 / 1000 statt 0,035), sonst kippt Math.floor bei Gleitkomma-Resten.
  const messbetrag = Math.floor(ertrag * Math.round(t.gewstMesszahl * 1000) / 1000)
  return { messbetrag, gewst: messbetrag * hebesatz / 100 }
}

/** § 35: vereinfachter Höchstbetrag bei ausschließlich gewerblichen Einkünften. */
export function anrechnung35(messbetrag: number, gewst: number, est: number, t: Tarif = aktiv): number {
  return Math.min(t.faktor35 * messbetrag, gewst, est)
}

/** Grenzsteuersatz in % (Anzeige). Byte-treu inkl. der eigenwilligen Rundung des Isolats. */
export function calcEstGrenzsatz(gewinn: number, t: Tarif = aktiv): number {
  if (gewinn <= t.gfb) return 0
  if (gewinn <= t.z2Ende) {
    const y = (gewinn - t.gfb) / 10000
    return (Math.round((2 * t.a2 * y + t.b2) / 100) / 100) * 100
  }
  if (gewinn <= t.z3Ende) return Math.round(((2 * t.a3 * (gewinn - t.z2Ende)) / 10000 + t.b3) / 10) / 10
  if (gewinn <= t.z4Ende) return 42
  return 45
}

/** ESt mit Ehegattensplitting: Tarif auf halben Gewinn, verdoppelt. */
export function calcEStMitSplitting(gewinn: number, verheiratet: boolean, t: Tarif = aktiv): number {
  if (!verheiratet) return calcESt(gewinn, t)
  return calcESt(Math.round(gewinn / 2), t) * 2
}

export function calcEstGrenzsatzMitSplitting(gewinn: number, verheiratet: boolean, t: Tarif = aktiv): number {
  if (!verheiratet) return calcEstGrenzsatz(gewinn, t)
  return calcEstGrenzsatz(Math.round(gewinn / 2), t)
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
export function calcEstGrenzsatzExakt(gewinn: number, t: Tarif = aktiv): number {
  if (gewinn <= t.gfb) return 0
  if (gewinn <= t.z2Ende) {
    const y = (gewinn - t.gfb) / 10000
    return Math.min(100, (2 * t.a2 * y + t.b2) / 100)
  }
  if (gewinn <= t.z3Ende) {
    const z = (gewinn - t.z2Ende) / 10000
    return Math.min(100, (2 * t.a3 * z + t.b3) / 100)
  }
  if (gewinn <= t.z4Ende) return 42
  return 45
}

/** Ungerundeter Grenzsteuersatz mit Splitting (Tarif auf den halben Gewinn). Byte-treu zu
 *  `_calcGrenzEStSplit` des Isolat-Top-Widgets. */
export function calcEstGrenzsatzExaktMitSplitting(gewinn: number, verheiratet: boolean, t: Tarif = aktiv): number {
  return calcEstGrenzsatzExakt(verheiratet ? Math.round(gewinn / 2) : gewinn, t)
}

/** Gewerbesteuer: (Gewinn - 24.500) x 3,5% x Hebesatz/100. */
export function calcGewSt(gewinn: number, hebesatz: number, active: boolean, t: Tarif = aktiv): number {
  if (!active) return 0
  const steuerpflicht = Math.max(0, gewinn - t.gewstFreibetrag)
  return Math.round((steuerpflicht * t.gewstMesszahl * hebesatz) / 100)
}

/** Soli: Freigrenze § 3 Abs. 3 SolZG (Zusammenveranlagung doppelt), Milderungszone (min aus 5,5% ESt
 *  und 11,9% ueber Freigrenze, § 4 SolZG). `est` ist bei Verheirateten die gemeinsame Splitting-Steuer. */
export function calcSoli(est: number, active: boolean, verheiratet = false, t: Tarif = aktiv): number {
  if (!active) return 0
  const FREIGRENZE = t.soliFreigrenze * (verheiratet ? 2 : 1)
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
  const soli = calcSoli(est, soliOn, verheiratet || false)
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
  const soli = calcSoli(est, soliOn, verheiratet)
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
  const kst = Math.round(gewinn * aktiv.kstSatz) // Koerperschaftsteuer 15% (§ 23 KStG)
  const soliKst = Math.round(kst * 0.055) // Soli auf KSt
  const gewStGmbH = Math.round((gewinn * aktiv.gewstMesszahl * hebesatz) / 100) // GewSt ohne Freibetrag!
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
  const kst = gewinn * aktiv.kstSatz
  const soliK = kst * 0.055
  const gewSt = gewStOn ? Math.round((gewinn * aktiv.gewstMesszahl * hebesatz) / 100) : 0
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
  const kst = Math.round(gewinn * aktiv.kstSatz)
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
    const soli = calcSoli(est, soliOn, verheiratet)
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
export function getZoneInfo(gewinn: number, t: Tarif = aktiv): ZoneInfo {
  if (gewinn <= t.gfb) return { zone: 1, name: 'Grundfreibetrag (steuerfrei)', grenz: 0 }
  if (gewinn <= t.z2Ende) {
    const y = (gewinn - t.gfb) / 10000
    const grenz = Math.round((2 * t.a2 * y + t.b2) / 10) / 10
    return { zone: 2, name: 'Untere Progression', grenz }
  }
  if (gewinn <= t.z3Ende) {
    const z = (gewinn - t.z2Ende) / 10000
    const grenz2 = Math.round((2 * t.a3 * z + t.b3) / 10) / 10
    return { zone: 3, name: 'Obere Progression', grenz: grenz2 }
  }
  if (gewinn <= t.z4Ende) return { zone: 4, name: 'Spitzensteuersatz', grenz: 42 }
  return { zone: 5, name: 'Reichensteuersatz', grenz: 45 }
}

// ---- GKV/PV (Selbststaendige / freiwillig GKV): Werte aus TARIFE ----
// Bisherige Namen, Stand 2026; gerechnet wird mit dem aktiven Tarif.
export const KV_ALLG_SATZ = TARIFE[2026].kvAllg // allg. Beitragssatz mit Krankengeldanspruch
export const KV_ERM_SATZ = TARIFE[2026].kvErm // ermaessigter Satz ohne Krankengeld
export const KV_ZUSATZ_AVG = TARIFE[2026].kvZusatzAvg // Rechenannahme für den Zusatzbeitrag; kein persönlicher Beitrag
export const KV_BBG_MON = TARIFE[2026].kvBbgMon // Beitragsbemessungsgrenze KV 2026 pro Monat
export const KV_MINDEST_BMG = TARIFE[2026].kvMindestBmg // Mindest-Bemessungsgrundlage Selbststaendige 2026

/** Pflegeversicherungs-Beitragssatz je nach Kinderzahl (§ 55 Abs. 3 SGB XI: Zuschlag für
 *  Kinderlose, Abschlag je Kind ab dem zweiten bis zum fünften). */
export function pvBeitragssatz(kinder: number, t: Tarif = aktiv): number {
  if (kinder === 0) return Math.round((t.pvSatz + t.pvZuschlagKinderlos) * 100) / 100
  return Math.round((t.pvSatz - t.pvAbschlagJeKind * (Math.min(kinder, 5) - 1)) * 100) / 100
}

/** Beitrag in Euro, centgenau kaufmännisch gerundet. Ganzzahlig in Cent x Basispunkten rechnen, sonst
 *  kippt z. B. 6.375 x 16,9 % = 1.077,375 durch Gleitkomma-Reste auf 1.077,37. */
function centBeitrag(bmgMon: number, satzProzent: number): number {
  return Math.round((Math.round(bmgMon * 100) * Math.round(satzProzent * 100)) / 10000) / 100
}

export interface KvPvResult {
  /** Bemessungsgrundlage KV pro Monat. */
  bmgMon: number
  /** Bemessungsgrundlage PV pro Monat (eigene Beitragsbemessungsgrenze nach § 55 Abs. 2 SGB XI). */
  pvBmgMon: number
  kvSatz: number
  pvSatz: number
  kvMon: number
  pvMon: number
  gesMon: number
  gesJahr: number
}

/** GKV+PV-Beitrag fuer freiwillig Versicherte (Selbststaendige) im aktiven Tarifjahr. */
export function calcKvPv(jahreseinkommen: number, kinder: number, mitKrankengeld: boolean, t: Tarif = aktiv): KvPvResult {
  const basis = Math.max(t.kvMindestBmg, jahreseinkommen / 12)
  const bmgMon = Math.min(t.kvBbgMon, basis)
  const pvBmgMon = Math.min(t.pvBbgMon, basis)
  const kvSatz = (mitKrankengeld ? t.kvAllg : t.kvErm) + t.kvZusatzAvg
  const pvSatz = pvBeitragssatz(kinder, t)
  const kvMon = centBeitrag(bmgMon, kvSatz)
  const pvMon = centBeitrag(pvBmgMon, pvSatz)
  return {
    bmgMon,
    pvBmgMon,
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
  const soli = calcSoli(est, soliOn, verheiratet)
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
    // Splitting: Tarifzone und Grenzsatz am halben Gewinn ablesen (wie die Steuer selbst).
    grenzsatz: calcEstGrenzsatzMitSplitting(gewinn, verheiratet),
    zone: getZoneInfo(verheiratet ? Math.round(gewinn / 2) : gewinn),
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
  const kst = Math.round(gmbhGewinn * aktiv.kstSatz)
  const soliKst = soliOn ? Math.round(kst * 0.055) : 0
  const gewSt = Math.round((gmbhGewinn * aktiv.gewstMesszahl * hebesatz) / 100)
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
    zone: getZoneInfo(verheiratet ? Math.round(gfGehalt / 2) : gfGehalt),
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
