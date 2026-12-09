// Export der Steuerkalender-Fristen als iCal (.ics) und CSV. Rein serialisierend +
// testbar: die Termine kommen unveraendert aus buildFristenplan (FristEvent), es wird
// NICHTS dazugerechnet oder erfunden. KEIN Backend, KEINE Persistenz - read-only.
//
// Status/Nachweis (CSV) werden ueber einen vom Aufrufer gereichten Resolver beigesteuert
// (filingFor) - so bleibt dieses Modul von der tax_filing-Schluessellogik (filingKey/
// fristPeriod) entkoppelt; der Aufrufer (index.tsx) besitzt bereits filingIndex +
// filingKey + fristPeriod und reicht nur das Ergebnis durch. Die .ics bleibt rein die
// Termine (nur ein dezentes '(erledigt)'-Suffix im SUMMARY, kein weiterer Status).
//
// iCal-Korrektheit (die heikle Stelle): All-Day-Events ueber DTSTART;VALUE=DATE ohne
// Zeit/Zeitzone (kein TZ-Drift), CRLF-Zeilenenden, RFC-5545-Zeilenfaltung nach 75
// Oktetten, TEXT-Escaping (Backslash/Semikolon/Komma/Newline), stabile UID je Frist,
// PRODID/VERSION-Header. Datums-Arithmetik ueber die TZ-sicheren UTC-Helfer aus
// @/lib/feiertage.
import { mkDate, addDays, toISO } from '@/lib/feiertage'
import { csvField } from '@/lib/csv'
import { filingIsDone, filingStatusLabel, type Filing } from '@/lib/api/taxFiling'
import { quelleErledigt, type FristEvent } from './fristen'

/** Liefert den Abgabe-/Erledigt-Status einer Frist (oder undefined = offen). */
export type FilingResolver = (event: FristEvent) => Filing | undefined

const PRODID = '-//FYNESTRA//Steuerkalender//DE'

// ---------------------------------------------------------------------------
// Datums-Helfer (TZ-sicher, rein aus ISO-Strings bzw. UTC)
// ---------------------------------------------------------------------------

/** ISO 'YYYY-MM-DD' -> kompaktes iCal-DATE 'YYYYMMDD' (reine String-Operation, kein TZ-Drift). */
function icsDate(iso: string): string {
  return iso.replace(/-/g, '')
}

/** Tag nach `iso` als kompaktes iCal-DATE - DTEND ist bei VALUE=DATE exklusiv (1-Tages-Event). */
function icsDateNext(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number)
  return icsDate(toISO(addDays(mkDate(y, m, d), 1)))
}

/** UTC-Zeitstempel als iCal 'YYYYMMDDTHHMMSSZ' (DTSTAMP - Erzeugungszeit der Datei). */
function icsTimestamp(now: Date): string {
  return now.toISOString().replace(/[-:]/g, '').replace(/\.\d{3}/, '')
}

/** ISO 'YYYY-MM-DD' -> 'DD.MM.YYYY' (de-DE-freundlich fuer die CSV). */
function fmtDE(iso: string): string {
  const [y, m, d] = iso.split('-')
  return `${d}.${m}.${y}`
}

// ---------------------------------------------------------------------------
// iCal (.ics)
// ---------------------------------------------------------------------------

/** TEXT-Escaping nach RFC 5545 3.3.11 - Backslash ZUERST, dann ; , und Zeilenumbruch. */
function icsText(s: string): string {
  return s
    .replace(/\\/g, '\\\\')
    .replace(/;/g, '\\;')
    .replace(/,/g, '\\,')
    .replace(/\r\n|\r|\n/g, '\\n')
}

/**
 * Faltet eine Content-Zeile nach RFC 5545 (max 75 Oktette pro physischer Zeile,
 * Folgezeilen beginnen mit genau einem Space). Byte-genau (UTF-8) und auf Code-Point-
 * Grenzen - ein Mehrbyte-Zeichen (Umlaut) wird nie zerschnitten. Die fuehrenden Spaces
 * der Folgezeilen sind beim Entfalten kein Teil des Werts.
 */
function foldLine(line: string): string {
  const enc = new TextEncoder()
  if (enc.encode(line).length <= 75) return line
  const pieces: string[] = []
  let cur = ''
  let bytes = 0
  let max = 75 // erste physische Zeile: 75; Folgezeilen tragen 1 Space -> Inhalt max 74
  for (const ch of line) {
    const b = enc.encode(ch).length
    if (bytes + b > max) {
      pieces.push(cur)
      cur = ch
      bytes = b
      max = 74
    } else {
      cur += ch
      bytes += b
    }
  }
  pieces.push(cur)
  return pieces.join('\r\n ')
}

/**
 * Stabile, eindeutige UID je Frist aus den Strukturfeldern (Land/Art/Jahr/Periode) +
 * Domain-Suffix. Stabil ueber Jahressichten und Re-Exporte hinweg -> ein Re-Import
 * aktualisiert denselben Termin statt ihn zu duplizieren. Innerhalb eines Exports
 * eindeutig (verschiedene kind/Periode -> verschiedene UID).
 */
function uid(e: FristEvent): string {
  // Fristen aus fristen.yaml tragen eine stabile ID der Datei.
  // Defensiv: nur Slug-Zeichen in die UID (die API weist andere IDs bereits ab).
  if (e.quelle) return `quelle-${e.quelle.id.replace(/[^A-Za-z0-9._-]/g, '_')}@fynestra.local`
  const pk = e.periodeArt === 'monat' ? 'M' : e.periodeArt === 'quartal' ? 'Q' : 'Y'
  return `${e.land}-${e.kind}-${e.periodeJahr}-${pk}${e.periodeIndex}@fynestra.local`
}

/** Ein VEVENT-Block (Array von Content-Zeilen, noch ungefaltet). */
function veventLines(e: FristEvent, dtstamp: string, erledigt: boolean): string[] {
  const summary = `${[e.titel, e.zeitraum].filter(Boolean).join(' ')}${erledigt ? ' (erledigt)' : ''}`
  const descParts = [`Abgabekanal: ${e.kanal}`, `Rechtsgrundlage: ${e.rechtsgrundlage}`]
  if (e.verschoben && e.faelligGesetzlich) {
    descParts.push(
      `Verschoben vom ${fmtDE(e.faelligGesetzlich)} (${e.verschiebungsgrund ?? 'Werktagsverschiebung'}, §108 Abs.3 AO)`,
    )
  }
  return [
    'BEGIN:VEVENT',
    `UID:${uid(e)}`,
    `DTSTAMP:${dtstamp}`,
    `DTSTART;VALUE=DATE:${icsDate(e.faellig)}`,
    `DTEND;VALUE=DATE:${icsDateNext(e.faellig)}`,
    `SUMMARY:${icsText(summary)}`,
    `DESCRIPTION:${icsText(descParts.join('\n'))}`,
    'END:VEVENT',
  ]
}

/**
 * Serialisiert die Fristen als iCal-Kalender (RFC 5545). Reine Funktion:
 * - `opts.now` legt DTSTAMP fest (deterministisch testbar; Default Erzeugungszeitpunkt).
 * - `opts.filingFor` liefert optional den Status je Frist (nur fuer das '(erledigt)'-Suffix).
 * All-Day-Events ueber VALUE=DATE (kein TZ-Drift), CRLF-Zeilenenden, 75-Oktett-Faltung.
 */
export function toICS(
  events: FristEvent[],
  opts?: { now?: Date; filingFor?: FilingResolver },
): string {
  const dtstamp = icsTimestamp(opts?.now ?? new Date())
  const lines: string[] = [
    'BEGIN:VCALENDAR',
    'VERSION:2.0',
    `PRODID:${PRODID}`,
    'CALSCALE:GREGORIAN',
    'METHOD:PUBLISH',
  ]
  for (const e of events) {
    const erledigt = e.quelle ? quelleErledigt(e) : filingIsDone(opts?.filingFor?.(e))
    lines.push(...veventLines(e, dtstamp, erledigt))
  }
  lines.push('END:VCALENDAR')
  // Jede Content-Zeile falten, dann mit CRLF verbinden (abschliessendes CRLF inklusive).
  return lines.map(foldLine).join('\r\n') + '\r\n'
}

// ---------------------------------------------------------------------------
// CSV
// ---------------------------------------------------------------------------

const CSV_HEADER = [
  'Titel', 'Zeitraum', 'Faellig', 'Verschoben von', 'Verschiebungsgrund',
  'Kanal', 'Rechtsgrundlage', 'Status', 'Erledigt am', 'Nachweis',
]

function csvZeile(e: FristEvent, resolved: Filing | undefined): string {
  // Fristen aus fristen.yaml: Status unverändert aus der Datei, kein tax_filing-Join.
  const filing = e.quelle ? undefined : resolved
  const status = e.quelle ? e.quelle.status : filingIsDone(filing) && filing ? filingStatusLabel(filing) : 'offen'
  return [
    csvField(e.titel),
    csvField(e.zeitraum),
    csvField(fmtDE(e.faellig)),
    csvField(e.faelligGesetzlich ? fmtDE(e.faelligGesetzlich) : ''),
    csvField(e.verschiebungsgrund ?? ''),
    csvField(e.kanal),
    csvField(e.rechtsgrundlage),
    csvField(status),
    csvField(filingIsDone(filing) && filing ? fmtDE(filing.bezahlt_am ?? filing.eingereicht_am ?? filing.erledigt_am) : ''),
    csvField(filing?.nachweis_ref ?? ''),
  ].join(';')
}

/**
 * Serialisiert die Fristen als CSV (Header-Zeile + eine Zeile je Frist). Semikolon-
 * getrennt + CRLF (Excel-/DE-freundlich), Escaping/Formel-Schutz ueber das geteilte
 * csvField. Status/Erledigt am/Nachweis aus `opts.filingFor` (offen, wenn kein Status).
 */
export function toCSV(events: FristEvent[], opts?: { filingFor?: FilingResolver }): string {
  const lines = [CSV_HEADER.map(csvField).join(';')]
  for (const e of events) {
    lines.push(csvZeile(e, opts?.filingFor?.(e)))
  }
  return lines.join('\r\n')
}

// ---------------------------------------------------------------------------
// Datei-Namen + Download-IO (nicht unit-getestet - reine Browser-IO)
// ---------------------------------------------------------------------------

export function icsFilename(jahr: number): string {
  return `Steuerkalender_${jahr}.ics`
}

export function csvFilename(jahr: number): string {
  return `Steuerkalender_${jahr}.csv`
}

/** Browser-Download der .ics (text/calendar, ohne BOM - iCal-Parser erwarten keinen). */
export function downloadIcs(filename: string, ics: string): void {
  const blob = new Blob([ics], { type: 'text/calendar;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}
