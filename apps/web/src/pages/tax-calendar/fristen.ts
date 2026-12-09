import { ustRegelFuerPeriode, type UstFristen } from '@/lib/api/companyProfile'
import { MONATE } from '@/lib/period'
import { mkDate, toISO, makeFeiertagLookup, verschiebeAufWerktag, type Verschiebung } from '@/lib/feiertage'
import type { FristenQuelleAntwort, QuellFrist } from '@/lib/api/fristenQuelle'

// ⛔ `fristen.yaml` ist (DATEV-Datenort, GET /api/fristen-quelle) die
// einzige Fristenquelle des Steuerkalenders - siehe planAusQuelle() am Dateiende.
// buildFristenplan() unten ist nur noch der klar markierte RÜCKFALL, wenn die Quelle
// nicht lesbar ist. Neue Fristen und Status gehören in fristen.yaml, nicht hierher.
//
// Reine Fachlogik fuer den Steuerkalender: leitet die laufenden Abgabefristen
// deterministisch aus dem company_profile ab. KEIN eigener Backend-Aufruf, KEINE
// Persistenz - das Profil liefert die Treiber (ust_rhythm, Dauerfrist, OSS, GewSt,
// Bundesland). Diese Datei rechnet nur Termine; ein "Frist erledigt"-Status braucht
// eine eigene Persistenz (tax_filing) und ist hier bewusst NICHT enthalten.
//
// Die Feiertags-/§108-Primitive (Computus, Werktagsverschiebung) liegen geteilt in
// @/lib/feiertage - eine Wahrheit fuer alle Module (auch die §11-EStG-10-Tage-Regel).
//
// Fristenregeln (kanonisch aus docs/PRD.md, mit Fundstellen - NICHT geraten):
//  - UVA (§18 UStG): 10. des auf den Voranmeldungszeitraum folgenden Monats;
//    Dauerfristverlaengerung verschiebt um +1 Monat (§§46-48 UStDV). Werktag-/
//    Feiertagsverschiebung nach §108 Abs.3 AO (Bundesland des Finanzamts).
//  - OSS (§18j UStG): immer quartalsweise, Fristen 30.04 / 31.07 / 31.10 / 31.01,
//    KEINE Dauerfristverlaengerung und - bewusst - KEINE §108-Werktagsverschiebung
//    (eigene EU-Regel, PRD docs/PRD.md:403). Abgabe ueber BZSt "Mein BOP".
//  - GewSt-Vorauszahlung (§19 Abs.1 GewStG): 15.02 / 15.05 / 15.08 / 15.11, §108-
//    Verschiebung. Nur der Termin - der Betrag stammt aus dem Vorauszahlungsbescheid.
//  - ESt-Vorauszahlung: 10.03 / 10.06 / 10.09 / 10.12, §108-Verschiebung. Nur wenn
//    per Vorauszahlungsbescheid festgesetzt; der Kalender zeigt den Kontrolltermin.
//  - Jahreserklaerungen: mit Steuerberater-Fristverlaengerung, nach der hinterlegten Kalenderregel (Regel: letzter Februartag des uebernaechsten Jahres;
//    Sonderfall VZ 2024: 30.04.2026).
//  - AT-UVA: nach der hinterlegten Kalenderregel: quartalsweise bis 15.05 /
//    15.08 / 15.11 / 15.02 Folgejahr; zusaetzliche interne Datenfrist am 10. desselben
//    Monats fuer die Steuerberatung AT.

/** Monats-Arithmetik mit Jahresuebertrag. month1 ist 1..12. */
function addMonths(year: number, month1: number, delta: number): { year: number; month1: number } {
  const idx = month1 - 1 + delta
  return { year: year + Math.floor(idx / 12), month1: ((idx % 12) + 12) % 12 + 1 }
}

/** Letzter Tag des Monats (Tag 0 des Folgemonats). */
function endeDesMonats(year: number, month1: number): Date {
  return new Date(Date.UTC(year, month1, 0))
}

/** UVA-Faelligkeit: 10. des Folgemonats des Zeitraum-Endes, +1 Monat bei Dauerfrist. */
function uvaFaelligkeit(periodeEndeJahr: number, periodeEndeMonat1: number, dauerfrist: boolean): Date {
  const delta = dauerfrist ? 2 : 1
  const { year, month1 } = addMonths(periodeEndeJahr, periodeEndeMonat1, delta)
  return mkDate(year, month1, 10)
}

/** OSS-Faelligkeit: Ende des auf das Quartal folgenden Monats (Q4 -> 31.01. Folgejahr). */
function ossFaelligkeit(quartalsJahr: number, q: number): Date {
  if (q === 4) return mkDate(quartalsJahr + 1, 1, 31)
  return endeDesMonats(quartalsJahr, q * 3 + 1) // Q1->Apr, Q2->Jul, Q3->Okt
}

function jahreserklaerungFaelligkeit(veranlagungsjahr: number): Date {
  if (veranlagungsjahr === 2024) return mkDate(2026, 4, 30)
  return endeDesMonats(veranlagungsjahr + 2, 2)
}

function verschiebeWochenende(d: Date): Verschiebung {
  return verschiebeAufWerktag(d, () => undefined)
}

export type FristKind =
  | 'uva'
  | 'oss'
  | 'gewst_vz'
  | 'est_vz'
  | 'erk_est'
  | 'erk_ust'
  | 'erk_gewst'
  | 'at_uva'
  | 'at_datenfrist'
  | 'zm'
  | 'sonstige'

export interface FristEvent {
  kind: FristKind
  /** Land der Frist (Bestandteil des tax_filing-Schluessels; aktuell alle DE). */
  land: 'DE' | 'AT'
  /** Pflicht-Titel, z.B. 'Umsatzsteuer-Voranmeldung'. */
  titel: string
  /** Zeitraum-Label, z.B. 'Dezember 2025' oder 'Q1 2026'. */
  zeitraum: string
  /**
   * Strukturierte Periode fuer den tax_filing-Status-Join (NICHT der Anzeige-Label).
   * periodeJahr ist das Jahr des ZEITRAUMS (kann ins Vorjahr zeigen), nicht das
   * Faelligkeitsjahr - so ist der Schluessel stabil, egal in welcher Jahressicht die
   * Frist erscheint. monat: index 1..12, quartal: index 1..4.
   */
  periodeJahr: number
  periodeArt: 'monat' | 'quartal' | 'jahr'
  periodeIndex: number
  /** Faelligkeit als ISO YYYY-MM-DD (nach evtl. §108-Verschiebung). */
  faellig: string
  /** Gesetzliches Datum VOR Verschiebung (nur gesetzt, wenn verschoben wurde). */
  faelligGesetzlich?: string
  /** true, wenn nach §108 Abs.3 AO auf einen Werktag verschoben. */
  verschoben: boolean
  /** Grund der Verschiebung (Samstag / Sonntag / Feiertag (Name)). */
  verschiebungsgrund?: string
  /** Rechtsgrundlage / Fundstelle. */
  rechtsgrundlage: string
  /** Abgabekanal, z.B. 'Finanzamt (ELSTER)' oder 'BZSt (Mein BOP)'. */
  kanal: string
  /**
   * Gesetzt, wenn die Frist aus fristen.yaml stammt. Dann gilt NUR dieser Status
   * (kein tax_filing-Join) - gepflegt wird er in der Datei, nicht in FYNESTRA.
   */
  quelle?: { id: string; status: string }
}

/** Nur die Felder des company_profile, die der Kalender als Fristen-Treiber liest. */
export interface FristenProfil {
  ust_fristen?: UstFristen | null
  ust_rhythm?: string | null
  kleinunternehmer_19?: number | null
  dauerfristverlaengerung_aktiv?: number | null
  oss_aktiv?: number | null
  gewst_active?: number | null
  legal_form?: string | null
  bundesland?: string | null
  st_nr_de?: string | null
  st_nr_at?: string | null
}

export interface Fristenplan {
  /** Alle berechneten Termine mit Faelligkeit IM gewaehlten Jahr, nach Datum sortiert. */
  events: FristEvent[]
  /** Transparente Hinweise auf Pflichten, die bewusst nicht berechnet werden. */
  folgt: string[]
  /** Hinweise zur Datenlage (z.B. Kleinunternehmer ohne UVA). */
  hinweise: string[]
}

const KANAL_FA = 'Finanzamt (ELSTER)'
const KANAL_BZST = 'BZSt (Mein BOP)'
const KANAL_STB = 'Steuerberaterin / Finanzamt'
const KANAL_AT = 'FinanzOnline / Steuerberater AT'
const KANAL_AT_DATEN = 'Interne Datenlieferung an Steuerberatung AT'

/**
 * Baut den Fristenplan fuer ein Jahr aus dem company_profile. Es werden alle Termine
 * aufgenommen, deren FAELLIGKEIT in `jahr` liegt (echter Kalenderblick "was ist dieses
 * Jahr abzugeben") - die Zeitraum-Bezeichnung kann daher ins Vorjahr zeigen (z.B. die
 * Dezember-UVA des Vorjahres ist erst im Folgejahr faellig).
 *
 * Iteriert bewusst breit ueber Vorjahr + laufendes Jahr und filtert nach Faelligkeits-
 * jahr - das vermeidet fehleranfaellige Off-by-one-Grenzfaelle am Jahreswechsel.
 */
export function buildFristenplan(profil: FristenProfil | null | undefined, jahr: number): Fristenplan {
  const events: FristEvent[] = []
  const folgt: string[] = []
  const hinweise: string[] = []

  if (!profil) {
    return {
      events,
      folgt,
      hinweise: ['Noch kein Firmenprofil hinterlegt - Fristen koennen erst nach dem Anlegen der Stammdaten berechnet werden.'],
    }
  }

  const lookup = makeFeiertagLookup(profil.bundesland)
  const istKleinunternehmer = profil.kleinunternehmer_19 === 1 || profil.ust_rhythm === 'kleinunternehmer'

  // Ehrliche Untergrenze: nur Berlin ist voll modelliert. Fuer ein anderes Bundesland
  // greift nur der bundeseinheitliche Feiertagssatz - Landesfeiertage (z.B. Fronleichnam)
  // fehlen, die §108-Verschiebung kann dort zu frueh ausfallen (PRD docs/PRD.md:402).
  if (profil.bundesland && profil.bundesland !== 'BE') {
    hinweise.push(`Feiertage sind aktuell nur fuer Berlin vollstaendig hinterlegt - fuer ${profil.bundesland} wird nur der bundeseinheitliche Satz beruecksichtigt; Termine an Landesfeiertagen koennen abweichen.`)
  }

  // --- UVA (§18 UStG) ---
  if (istKleinunternehmer) {
    hinweise.push('Kleinunternehmer (§19 UStG): keine laufende Umsatzsteuer-Voranmeldung.')
  } else {
    for (const py of [jahr - 1, jahr]) {
      for (let pm = 1; pm <= 12; pm++) {
        const regel = ustRegelFuerPeriode(profil, py, pm)
        const rhythm = regel.ust_rhythm
        const dauerfrist = regel.dauerfristverlaengerung_aktiv === 1
        if (rhythm !== 'm' && (rhythm !== 'q' || pm % 3 !== 0)) continue
        const quartal = rhythm === 'q'
        const index = quartal ? pm / 3 : pm
        const periode = `${py}-${quartal ? `Q${index}` : String(pm).padStart(2, '0')}`
        const gesetzlich = uvaFaelligkeit(py, pm, dauerfrist)
        const override = profil.ust_fristen?.fristen.find((f) => f.periode === periode)
        const datum = override ? new Date(`${override.datum}T00:00:00Z`) : gesetzlich
        const v = verschiebeAufWerktag(datum, lookup)
        if (v.datum.getUTCFullYear() !== jahr) continue
        const event = mkUva(quartal ? `Q${index} ${py}` : `${MONATE[pm - 1]} ${py}`,
          datum, v, dauerfrist, { art: quartal ? 'quartal' : 'monat', jahr: py, index })
        if (override) event.rechtsgrundlage = 'Individuelle Fristverlängerung laut Firmenprofil'
        events.push(event)
      }
    }
    if (profil.ust_rhythm === 'n') {
      folgt.push('Umsatzsteuer-Jahreserklärung: Abgabe über die Steuerberatung.')
    }
  }

  // --- OSS (§18j UStG) - quartalsweise, KEINE Dauerfrist, KEINE §108-Verschiebung ---
  if (profil.oss_aktiv === 1) {
    for (const qy of [jahr - 1, jahr]) {
      for (let q = 1; q <= 4; q++) {
        const faellig = ossFaelligkeit(qy, q)
        if (faellig.getUTCFullYear() !== jahr) continue
        events.push({
          kind: 'oss',
          land: 'DE',
          titel: 'OSS-Meldung (One-Stop-Shop)',
          zeitraum: `Q${q} ${qy}`,
          periodeJahr: qy,
          periodeArt: 'quartal',
          periodeIndex: q,
          faellig: toISO(faellig),
          verschoben: false,
          rechtsgrundlage: '§18j UStG (EU-OSS, ohne Werktagsverschiebung)',
          kanal: KANAL_BZST,
        })
      }
    }
  }

  // --- GewSt-Vorauszahlung (§19 Abs.1 GewStG) - fixe Quartalstermine, §108-Verschiebung ---
  if (profil.gewst_active === 1) {
    const termine: Array<[number, number]> = [[2, 15], [5, 15], [8, 15], [11, 15]]
    termine.forEach(([monat, tag], idx) => {
      const gesetzlich = mkDate(jahr, monat, tag)
      const v = verschiebeAufWerktag(gesetzlich, lookup)
      events.push({
        kind: 'gewst_vz',
        land: 'DE',
        titel: 'Gewerbesteuer-Vorauszahlung',
        zeitraum: `Q${idx + 1} ${jahr}`,
        periodeJahr: jahr,
        periodeArt: 'quartal',
        periodeIndex: idx + 1,
        faellig: toISO(v.datum),
        faelligGesetzlich: v.verschoben ? toISO(gesetzlich) : undefined,
        verschoben: v.verschoben,
        verschiebungsgrund: v.grund,
        rechtsgrundlage: '§19 Abs.1 GewStG (Termin; Betrag laut Vorauszahlungsbescheid)',
        kanal: KANAL_FA,
      })
    })
  }

  // --- ESt-Vorauszahlung: Kontrolltermine fuer Einzelunternehmen, Betrag nur laut Bescheid ---
  if (profil.legal_form === 'EU') {
    const termine: Array<[number, number]> = [[3, 10], [6, 10], [9, 10], [12, 10]]
    termine.forEach(([monat, tag], idx) => {
      const gesetzlich = mkDate(jahr, monat, tag)
      const v = verschiebeAufWerktag(gesetzlich, lookup)
      events.push({
        kind: 'est_vz',
        land: 'DE',
        titel: 'Einkommensteuer-Vorauszahlung',
        zeitraum: `Q${idx + 1} ${jahr}`,
        periodeJahr: jahr,
        periodeArt: 'quartal',
        periodeIndex: idx + 1,
        faellig: toISO(v.datum),
        faelligGesetzlich: v.verschoben ? toISO(gesetzlich) : undefined,
        verschoben: v.verschoben,
        verschiebungsgrund: v.grund,
        rechtsgrundlage: 'ESt-Vorauszahlung laut Bescheid (Kontrolltermin; Betrag nicht aus Stammdaten ableitbar)',
        kanal: KANAL_FA,
      })
    })
  }

  // --- Jahreserklaerungen mit Steuerberater-Fristverlaengerung ---
  for (const vz of [jahr - 2, jahr - 1, jahr]) {
    const gesetzlich = jahreserklaerungFaelligkeit(vz)
    const v = verschiebeAufWerktag(gesetzlich, lookup)
    if (v.datum.getUTCFullYear() !== jahr) continue
    const basis = {
      land: 'DE' as const,
      zeitraum: `${vz}`,
      periodeJahr: vz,
      periodeArt: 'jahr' as const,
      periodeIndex: 1,
      faellig: toISO(v.datum),
      faelligGesetzlich: v.verschoben ? toISO(gesetzlich) : undefined,
      verschoben: v.verschoben,
      verschiebungsgrund: v.grund,
      rechtsgrundlage: 'Jahreserklaerung mit Steuerberater-Fristverlaengerung',
      kanal: KANAL_STB,
    }
    if (profil.legal_form === 'EU') {
      events.push({ ...basis, kind: 'erk_est', titel: 'Einkommensteuererklärung' })
    }
    if (!istKleinunternehmer && profil.ust_rhythm !== 'n') {
      events.push({ ...basis, kind: 'erk_ust', titel: 'Umsatzsteuer-Jahreserklärung' })
    }
    if (profil.gewst_active === 1) {
      events.push({ ...basis, kind: 'erk_gewst', titel: 'Gewerbesteuererklärung' })
    }
  }

  // --- AT UVA + interne Datenfrist, wenn eine AT-Steuernummer im Profil liegt ---
  if (profil.st_nr_at) {
    for (const qy of [jahr - 1, jahr]) {
      const atTermine: Array<[number, number, number]> = [[1, qy, 5], [2, qy, 8], [3, qy, 11], [4, qy + 1, 2]]
      for (const [q, dueYear, dueMonth] of atTermine) {
        const gesetzlich = mkDate(dueYear, dueMonth, 15)
        const v = verschiebeWochenende(gesetzlich)
        if (v.datum.getUTCFullYear() === jahr) {
          events.push({
            kind: 'at_uva',
            land: 'AT',
            titel: 'AT Umsatzsteuer-Voranmeldung',
            zeitraum: `Q${q} ${qy}`,
            periodeJahr: qy,
            periodeArt: 'quartal',
            periodeIndex: q,
            faellig: toISO(v.datum),
            faelligGesetzlich: v.verschoben ? toISO(gesetzlich) : undefined,
            verschoben: v.verschoben,
            verschiebungsgrund: v.grund,
            rechtsgrundlage: 'AT-UVA quartalsweise (Wochenendverschiebung)',
            kanal: KANAL_AT,
          })
        }
        const datenfrist = mkDate(dueYear, dueMonth, 10)
        if (datenfrist.getUTCFullYear() === jahr) {
          events.push({
            kind: 'at_datenfrist',
            land: 'AT',
            titel: 'Daten an Steuerberatung AT',
            zeitraum: `Q${q} ${qy}`,
            periodeJahr: qy,
            periodeArt: 'quartal',
            periodeIndex: q,
            faellig: toISO(datenfrist),
            verschoben: false,
            rechtsgrundlage: 'Interne Datenfrist (10. des UVA-Monats)',
            kanal: KANAL_AT_DATEN,
          })
        }
      }
    }
  }

  // Sortierung nach Faelligkeit (ISO-Strings sind lexikografisch sortierbar).
  events.sort((a, b) => (a.faellig < b.faellig ? -1 : a.faellig > b.faellig ? 1 : 0))

  if (profil.legal_form !== 'EU') {
    folgt.push('Einkommensteuer-Vorauszahlungen/Jahreserklaerung werden nur fuer Einzelunternehmen angezeigt; fuer andere Rechtsformen bitte Stammdaten pruefen.')
  }
  folgt.push('Beträge zu ESt-/GewSt-Vorauszahlungen stammen aus Bescheiden und werden nicht aus Stammdaten berechnet.')

  return { events, folgt, hinweise }
}

function mkUva(
  zeitraum: string,
  gesetzlich: Date,
  v: Verschiebung,
  dauerfrist: boolean,
  periode: { art: 'monat' | 'quartal'; jahr: number; index: number },
): FristEvent {
  return {
    kind: 'uva',
    land: 'DE',
    titel: 'Umsatzsteuer-Voranmeldung',
    zeitraum,
    periodeJahr: periode.jahr,
    periodeArt: periode.art,
    periodeIndex: periode.index,
    faellig: toISO(v.datum),
    faelligGesetzlich: v.verschoben ? toISO(gesetzlich) : undefined,
    verschoben: v.verschoben,
    verschiebungsgrund: v.grund,
    rechtsgrundlage: dauerfrist
      ? '§18 UStG, §§46-48 UStDV (Dauerfristverlaengerung +1 Monat), §108 Abs.3 AO'
      : '§18 UStG, §108 Abs.3 AO',
    kanal: KANAL_FA,
  }
}

// ---------------------------------------------------------------------------
// Einzige Fristenquelle: fristen.yaml (DATEV-Datenort)
// ---------------------------------------------------------------------------

const KANAL_QUELLE = 'Fristenquelle fristen.yaml (DATEV)'

/**
 * Anzeige-Gruppe einer Frist aus ihrer ID (Präfix-Konvention der Datei). Reine
 * Einsortierung für Filter und Farbe - Termin und Status kommen unverändert aus der
 * Datei. Unbekannte Präfixe landen in 'sonstige', nie unsichtbar.
 */
const QUELL_ART: Array<[RegExp, FristKind, 'DE' | 'AT']> = [
  [/^at-uva-/, 'at_uva', 'AT'],
  [/^(ustva|sondervorauszahlung)-/, 'uva', 'DE'],
  [/^oss-/, 'oss', 'DE'],
  [/^gewst-vz-/, 'gewst_vz', 'DE'],
  [/^est-vz-/, 'est_vz', 'DE'],
  [/^zm-/, 'zm', 'DE'],
  [/^ust-erklaerung-/, 'erk_ust', 'DE'],
  [/^(est-gewst-euer-erklaerung|jahreserklaerungen)-/, 'erk_est', 'DE'],
]

export function artAusQuellId(id: string): { kind: FristKind; land: 'DE' | 'AT' } {
  for (const [muster, kind, land] of QUELL_ART) {
    if (muster.test(id)) return { kind, land }
  }
  return { kind: 'sonstige', land: 'DE' }
}

/** Eine Frist aus fristen.yaml als Kalender-Termin (ohne Neuberechnung des Datums). */
export function eventAusQuelle(f: QuellFrist): FristEvent {
  const { kind, land } = artAusQuellId(f.id)
  return {
    kind,
    land,
    titel: f.titel,
    zeitraum: '',
    periodeJahr: Number(f.faellig.slice(0, 4)),
    periodeArt: 'jahr',
    periodeIndex: 1,
    faellig: f.faellig,
    verschoben: false,
    rechtsgrundlage: `ID ${f.id}`,
    kanal: KANAL_QUELLE,
    quelle: { id: f.id, status: f.status },
  }
}

/** true, wenn die Frist laut Quelle erledigt ist (nur der Wert 'erledigt' zählt). */
export function quelleErledigt(e: FristEvent): boolean {
  return e.quelle?.status === 'erledigt'
}

/**
 * Fristenplan eines Jahres aus fristen.yaml: alle Fristen mit Fälligkeit in `jahr`,
 * nach Datum sortiert. Ungültige Einträge der Datei erscheinen als Hinweis.
 */
export function planAusQuelle(antwort: FristenQuelleAntwort, jahr: number): Fristenplan {
  const prefix = `${jahr}-`
  const events = antwort.fristen
    .filter((f) => f.faellig.startsWith(prefix))
    .map(eventAusQuelle)
    .sort((a, b) => (a.faellig < b.faellig ? -1 : a.faellig > b.faellig ? 1 : 0))
  const hinweise = antwort.fehler.map((f) => `Ungültiger Eintrag in fristen.yaml, nicht angezeigt: ${f}`)
  return { events, folgt: [], hinweise }
}
