// Geteilte Fristen-Primitive: gesetzliche Feiertage + Werktagsverschiebung nach
// §108 Abs.3 AO. Bewusst domaenenfrei (kein Steuerkalender-Wissen) und jahres-
// versioniert, damit mehrere Module dieselbe EINE Wahrheit nutzen: der Steuerkalender
// (tax-calendar) ebenso wie kuenftig die §11-EStG-10-Tage-Regel in reports/tax
// (PRD docs/PRD.md:208 - Werktagsverschiebung am Jahreswechsel). Keine zweite Kopie.
//
// Alle Berechnungen laufen in UTC, damit Wochentag und Verschiebung unabhaengig von
// der Browser-Zeitzone deterministisch sind (sonst kippt der 10. lokal auf den 9.).

// Version des Fristen-Regelsatzes (Feiertagssatz + §108-Auslegung). Wird mitgeschrieben,
// wenn eine Frist als erledigt markiert wird (tax_filing.rule_version), damit ein
// spaeterer Regel-/Feiertagswechsel als Datumsdrift erkennbar bleibt (GoBD, PRD:412).
// BEI JEDER inhaltlichen Aenderung der Feiertags-/Verschiebungslogik hochzaehlen.
export const FRISTEN_REGEL_VERSION = 'feiertage-2026.1'

export function mkDate(year: number, month1: number, day: number): Date {
  return new Date(Date.UTC(year, month1 - 1, day))
}

export function toISO(d: Date): string {
  return d.toISOString().slice(0, 10)
}

export function addDays(d: Date, n: number): Date {
  return new Date(d.getTime() + n * 86_400_000)
}

/**
 * Ostersonntag nach dem anonymen gregorianischen Algorithmus (Gauss/Computus).
 * Basis fuer alle beweglichen Feiertage (Karfreitag, Ostermontag, Christi
 * Himmelfahrt, Pfingstmontag).
 */
export function ostersonntag(year: number): Date {
  const a = year % 19
  const b = Math.floor(year / 100)
  const c = year % 100
  const d = Math.floor(b / 4)
  const e = b % 4
  const f = Math.floor((b + 8) / 25)
  const g = Math.floor((b - f + 1) / 3)
  const h = (19 * a + b - d - g + 15) % 30
  const i = Math.floor(c / 4)
  const k = c % 4
  const l = (32 + 2 * e + 2 * i - h - k) % 7
  const m = Math.floor((a + 11 * h + 22 * l) / 451)
  const month1 = Math.floor((h + l - 7 * m + 114) / 31) // 3 = Maerz, 4 = April
  const day = ((h + l - 7 * m + 114) % 31) + 1
  return mkDate(year, month1, day)
}

/**
 * Gesetzliche Feiertage eines Jahres als Map ISO-Datum -> Name. Enthaelt die
 * bundeseinheitlichen Feiertage (sicherer Mindestsatz) plus die Berlin-spezifischen.
 * Nur Berlin (BE) ist mit zusätzlichen Landesfeiertagen modelliert.
 * Andere Bundeslaender erhalten nur den bundeseinheitlichen Satz (bewusste, ehrliche
 * Untergrenze statt falscher Vollstaendigkeit; weitere Laender sind additiv ergaenzbar).
 */
export function feiertage(year: number, bundesland: string | null | undefined): Map<string, string> {
  const ostern = ostersonntag(year)
  const m = new Map<string, string>()
  const add = (d: Date, name: string) => m.set(toISO(d), name)

  // Bundeseinheitlich (in allen Laendern gesetzlich)
  add(mkDate(year, 1, 1), 'Neujahr')
  add(addDays(ostern, -2), 'Karfreitag')
  add(addDays(ostern, 1), 'Ostermontag')
  add(mkDate(year, 5, 1), 'Tag der Arbeit')
  add(addDays(ostern, 39), 'Christi Himmelfahrt')
  add(addDays(ostern, 50), 'Pfingstmontag')
  add(mkDate(year, 10, 3), 'Tag der Deutschen Einheit')
  add(mkDate(year, 12, 25), '1. Weihnachtstag')
  add(mkDate(year, 12, 26), '2. Weihnachtstag')

  // Berlin-spezifisch (seit 2019 gesetzlicher Feiertag)
  if (bundesland === 'BE') {
    add(mkDate(year, 3, 8), 'Internationaler Frauentag')
  }
  return m
}

/** Feiertags-Lookup ueber Jahresgrenzen hinweg (Verschiebung kann ins Folgejahr laufen). */
export function makeFeiertagLookup(bundesland: string | null | undefined): (d: Date) => string | undefined {
  const cache = new Map<number, Map<string, string>>()
  return (d: Date) => {
    const y = d.getUTCFullYear()
    let tbl = cache.get(y)
    if (!tbl) {
      tbl = feiertage(y, bundesland)
      cache.set(y, tbl)
    }
    return tbl.get(toISO(d))
  }
}

function istWerktag(d: Date, lookup: (d: Date) => string | undefined): boolean {
  const wd = d.getUTCDay() // 0 = Sonntag, 6 = Samstag
  if (wd === 0 || wd === 6) return false
  return lookup(d) === undefined
}

export interface Verschiebung {
  datum: Date
  verschoben: boolean
  grund?: string
}

/**
 * §108 Abs.3 AO: faellt das Fristende auf Samstag, Sonntag oder einen gesetzlichen
 * Feiertag, verschiebt es sich auf den naechsten Werktag. Der Verschiebungsgrund
 * bezieht sich auf den URSPRUENGLICHEN (gesetzlichen) Tag. Erwartet einen vorab
 * gebauten Lookup (makeFeiertagLookup), damit Mehrfachaufrufe die Feiertagstabelle
 * nicht je Aufruf neu berechnen.
 */
export function verschiebeAufWerktag(d: Date, lookup: (d: Date) => string | undefined): Verschiebung {
  if (istWerktag(d, lookup)) return { datum: d, verschoben: false }
  const wd = d.getUTCDay()
  const grund = wd === 6 ? 'Samstag' : wd === 0 ? 'Sonntag' : `Feiertag (${lookup(d)})`
  let cur = d
  do {
    cur = addDays(cur, 1)
  } while (!istWerktag(cur, lookup))
  return { datum: cur, verschoben: true, grund }
}

/**
 * §108 Abs.3 AO fuer ein einzelnes Datum (ISO YYYY-MM-DD). Bequemer Einzelaufruf
 * (baut den Lookup selbst); fuer viele Termine besser makeFeiertagLookup +
 * verschiebeAufWerktag wiederverwenden.
 */
export function naechsterWerktag(
  iso: string,
  bundesland: string | null | undefined,
): { faellig: string; verschoben: boolean; grund?: string } {
  const [y, m, d] = iso.split('-').map(Number)
  const v = verschiebeAufWerktag(mkDate(y, m, d), makeFeiertagLookup(bundesland))
  return { faellig: toISO(v.datum), verschoben: v.verschoben, grund: v.grund }
}
