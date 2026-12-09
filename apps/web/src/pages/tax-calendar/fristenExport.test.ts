import { describe, it, expect } from 'vitest'
import { toICS, toCSV } from './fristenExport'
import { eventAusQuelle, type FristEvent } from './fristen'
import type { Filing } from '@/lib/api/taxFiling'

// Basis-Frist (UVA Dezember 2025, faellig 10.02.2026, nicht verschoben).
const UVA: FristEvent = {
  kind: 'uva',
  land: 'DE',
  titel: 'Umsatzsteuer-Voranmeldung',
  zeitraum: 'Dezember 2025',
  periodeJahr: 2025,
  periodeArt: 'monat',
  periodeIndex: 12,
  faellig: '2026-02-10',
  verschoben: false,
  rechtsgrundlage: '§18 UStG, §108 Abs.3 AO',
  kanal: 'Finanzamt (ELSTER)',
}

// Verschobene Frist (GewSt-VZ Q1, gesetzlich 15.02. -> 16.02. Sonntag-Shift, Beispiel).
const GEWST_SHIFT: FristEvent = {
  kind: 'gewst_vz',
  land: 'DE',
  titel: 'Gewerbesteuer-Vorauszahlung',
  zeitraum: 'Q1 2026',
  periodeJahr: 2026,
  periodeArt: 'quartal',
  periodeIndex: 1,
  faellig: '2026-02-16',
  faelligGesetzlich: '2026-02-15',
  verschoben: true,
  verschiebungsgrund: 'Sonntag',
  rechtsgrundlage: '§19 Abs.1 GewStG (Termin; Betrag laut Vorauszahlungsbescheid)',
  kanal: 'Finanzamt (ELSTER)',
}

const NOW = new Date('2026-06-04T10:20:30.000Z')

function mkFiling(over: Partial<Filing>): Filing {
  return {
    idempotenz_key: 'DE:uva:2025:M12',
    country: 'DE',
    kind: 'uva',
    period_year: 2025,
    period_kind: 'monat',
    period_index: 12,
    status: 'eingereicht',
    erledigt_am: '2026-02-08',
    faellig_at_filing: '2026-02-10',
    rule_version: 'feiertage-2026.1',
    nachweis_ref: null,
    note: null,
    created_at: '2026-02-08T00:00:00Z',
    updated_at: null,
    ...over,
  }
}

describe('toICS - Geruest', () => {
  const ics = toICS([UVA], { now: NOW })

  it('hat den VCALENDAR-Rahmen mit VERSION und PRODID', () => {
    expect(ics).toContain('BEGIN:VCALENDAR')
    expect(ics).toContain('END:VCALENDAR')
    expect(ics).toContain('VERSION:2.0')
    expect(ics).toContain('PRODID:-//FYNESTRA//Steuerkalender//DE')
  })

  it('nutzt durchgaengig CRLF-Zeilenenden', () => {
    // Keine alleinstehenden LF (jedes \n ist Teil eines \r\n).
    expect(/[^\r]\n/.test(ics)).toBe(false)
    expect(ics.endsWith('\r\n')).toBe(true)
  })

  it('erzeugt genau ein VEVENT je Frist', () => {
    const both = toICS([UVA, GEWST_SHIFT], { now: NOW })
    expect(both.match(/BEGIN:VEVENT/g)).toHaveLength(2)
    expect(both.match(/END:VEVENT/g)).toHaveLength(2)
  })

  it('DTSTAMP ist deterministisch aus opts.now (UTC, kein Millis)', () => {
    expect(ics).toContain('DTSTAMP:20260604T102030Z')
  })
})

describe('toICS - All-Day ohne TZ-Drift', () => {
  it('DTSTART;VALUE=DATE entspricht exakt dem faellig-Datum (kein Off-by-one)', () => {
    const ics = toICS([UVA], { now: NOW })
    expect(ics).toContain('DTSTART;VALUE=DATE:20260210')
  })

  it('DTEND ist der Folgetag (exklusiv -> echtes 1-Tages-Event)', () => {
    const ics = toICS([UVA], { now: NOW })
    expect(ics).toContain('DTEND;VALUE=DATE:20260211')
  })

  it('DTEND rollt ueber Monats-/Jahresgrenzen korrekt', () => {
    const silvester: FristEvent = { ...UVA, faellig: '2026-12-31' }
    const ics = toICS([silvester], { now: NOW })
    expect(ics).toContain('DTSTART;VALUE=DATE:20261231')
    expect(ics).toContain('DTEND;VALUE=DATE:20270101')
  })
})

describe('toICS - UID', () => {
  it('stabile, strukturbasierte UID mit Domain-Suffix', () => {
    const ics = toICS([UVA], { now: NOW })
    expect(ics).toContain('UID:DE-uva-2025-M12@fynestra.local')
  })

  it('UIDs sind innerhalb eines Exports eindeutig', () => {
    const ics = toICS([UVA, GEWST_SHIFT], { now: NOW })
    const uids = [...ics.matchAll(/UID:(.+)/g)].map((m) => m[1].trim())
    expect(new Set(uids).size).toBe(uids.length)
    expect(uids).toContain('DE-gewst_vz-2026-Q1@fynestra.local')
  })
})

describe('toICS - TEXT-Escaping', () => {
  it('escaped Backslash, Semikolon und Komma in SUMMARY', () => {
    const tricky: FristEvent = { ...UVA, titel: 'A,B;C\\D', zeitraum: 'X' }
    const ics = toICS([tricky], { now: NOW })
    expect(ics).toContain('SUMMARY:A\\,B\\;C\\\\D X')
  })

  it('escaped Zeilenumbruch in DESCRIPTION zu literalem \\n', () => {
    // DESCRIPTION ist lang und wird gefaltet -> vor dem Pruefen entfalten.
    const unfolded = toICS([UVA], { now: NOW }).replace(/\r\n /g, '')
    const desc = unfolded.split('\r\n').find((l) => l.startsWith('DESCRIPTION:'))
    expect(desc).toBeDefined()
    // descParts werden mit echtem \n verbunden -> in der Ausgabe als \n-Literal.
    expect(desc).toContain('Abgabekanal: Finanzamt (ELSTER)\\nRechtsgrundlage:')
  })

  it('verschobene Frist nennt das gesetzliche Datum in der DESCRIPTION', () => {
    const unfolded = toICS([GEWST_SHIFT], { now: NOW }).replace(/\r\n /g, '')
    expect(unfolded).toContain('Verschoben vom 15.02.2026 (Sonntag\\, §108 Abs.3 AO)')
  })
})

describe('toICS - Zeilenfaltung (75 Oktette)', () => {
  it('faltet lange Zeilen, keine physische Zeile > 75 Oktette', () => {
    const lang: FristEvent = { ...UVA, titel: 'Z'.repeat(200) }
    const ics = toICS([lang], { now: NOW })
    const enc = new TextEncoder()
    for (const line of ics.split('\r\n')) {
      expect(enc.encode(line).length).toBeLessThanOrEqual(75)
    }
  })

  it('Folgezeilen beginnen mit genau einem Space (entfaltbar)', () => {
    const lang: FristEvent = { ...UVA, titel: 'Z'.repeat(200) }
    const ics = toICS([lang], { now: NOW })
    // Entfalten: CRLF+Space entfernen -> Summary-Wert wieder zusammenhaengend.
    const unfolded = ics.replace(/\r\n /g, '')
    expect(unfolded).toContain('SUMMARY:' + 'Z'.repeat(200))
  })

  it('zerschneidet Mehrbyte-Zeichen (Umlaute) nicht', () => {
    const umlaut: FristEvent = { ...UVA, titel: 'ä'.repeat(100) }
    const ics = toICS([umlaut], { now: NOW })
    // Wenn ein Umlaut zerschnitten waere, ergaeben sich ungueltige UTF-8-Sequenzen -
    // das Entfalten muss den Originalwert exakt rekonstruieren.
    const unfolded = ics.replace(/\r\n /g, '')
    expect(unfolded).toContain('SUMMARY:' + 'ä'.repeat(100))
  })
})

describe('toICS - (erledigt)-Suffix', () => {
  it('haengt (erledigt) an, wenn ein Filing vorliegt', () => {
    const ics = toICS([UVA], { now: NOW, filingFor: () => mkFiling({}) })
    expect(ics).toContain('SUMMARY:Umsatzsteuer-Voranmeldung Dezember 2025 (erledigt)')
  })

  it('ohne Filing kein Suffix', () => {
    const ics = toICS([UVA], { now: NOW, filingFor: () => undefined })
    expect(ics).toContain('SUMMARY:Umsatzsteuer-Voranmeldung Dezember 2025\r\n')
  })
})

describe('toCSV', () => {
  it('hat die Header-Zeile zuerst', () => {
    const csv = toCSV([UVA])
    expect(csv.split('\r\n')[0]).toBe(
      '"Titel";"Zeitraum";"Faellig";"Verschoben von";"Verschiebungsgrund";"Kanal";"Rechtsgrundlage";"Status";"Erledigt am";"Nachweis"',
    )
  })

  it('eine Datenzeile je Frist (+ Header)', () => {
    const csv = toCSV([UVA, GEWST_SHIFT])
    expect(csv.split('\r\n')).toHaveLength(3)
  })

  it('Status offen, wenn kein Filing', () => {
    const row = toCSV([UVA]).split('\r\n')[1]
    expect(row).toContain('"offen"')
    expect(row).toContain('"10.02.2026"')
    // Erledigt am + Nachweis leer.
    expect(row.endsWith('"offen";"";""')).toBe(true)
  })

  it('Status eingereicht + erledigt_am + Nachweis aus dem Filing', () => {
    const csv = toCSV([UVA], {
      filingFor: () => mkFiling({ status: 'eingereicht', erledigt_am: '2026-02-08', nachweis_ref: 'ELSTER 12345' }),
    })
    const row = csv.split('\r\n')[1]
    expect(row).toContain('"eingereicht"')
    expect(row).toContain('"08.02.2026"')
    expect(row).toContain('"ELSTER 12345"')
  })

  it('Status bezahlt fuer GewSt-VZ-Filing', () => {
    const csv = toCSV([GEWST_SHIFT], { filingFor: () => mkFiling({ kind: 'gewst_vz', status: 'bezahlt' }) })
    expect(csv.split('\r\n')[1]).toContain('"bezahlt"')
  })

  it('verschobene Frist fuellt Verschoben von + Grund', () => {
    const row = toCSV([GEWST_SHIFT]).split('\r\n')[1]
    expect(row).toContain('"15.02.2026"')
    expect(row).toContain('"Sonntag"')
  })

  it('escaped Semikolon im Feld (csvField-Quoting, kein Spaltenbruch)', () => {
    const tricky: FristEvent = { ...UVA, titel: 'A;B' }
    const row = toCSV([tricky]).split('\r\n')[1]
    expect(row.startsWith('"A;B";')).toBe(true)
  })

  it('entschaerft CSV-Formel-Injection im Feld', () => {
    const evil: FristEvent = { ...UVA, titel: '=HYPERLINK("x")' }
    const row = toCSV([evil]).split('\r\n')[1]
    expect(row.startsWith('"\'=HYPERLINK')).toBe(true)
  })
})

describe('Export von Fristen aus fristen.yaml', () => {
  const OFFEN = eventAusQuelle({ id: 'ustva-2026-12', titel: 'USt-Voranmeldung Dezember 2026', faellig: '2027-01-11', status: 'offen' })
  const ERLEDIGT = eventAusQuelle({ id: 'oss-2026-q3', titel: 'OSS-Meldung Q3/2026', faellig: '2026-10-23', status: 'erledigt' })
  // Ein Resolver, der ein Filing liefert, darf den Quellstatus NIE ueberstimmen.
  const fremdesFiling = () => mkFiling({ status: 'bezahlt', nachweis_ref: 'fremd' })

  it('UID aus der ID der Datei, ohne leeren Zeitraum im SUMMARY', () => {
    const ics = toICS([OFFEN], { now: NOW, filingFor: fremdesFiling })
    expect(ics).toContain('UID:quelle-ustva-2026-12@fynestra.local')
    expect(ics).toContain('SUMMARY:USt-Voranmeldung Dezember 2026\r\n')
  })

  it('(erledigt)-Suffix nur nach dem Status der Datei', () => {
    const ics = toICS([ERLEDIGT], { now: NOW, filingFor: () => undefined })
    expect(ics).toContain('SUMMARY:OSS-Meldung Q3/2026 (erledigt)')
  })

  it('CSV-Status unveraendert aus der Datei, kein Filing-Nachweis', () => {
    const [, offen, erledigt] = toCSV([OFFEN, ERLEDIGT], { filingFor: fremdesFiling }).split('\r\n')
    expect(offen.endsWith('"offen";"";""')).toBe(true)
    expect(erledigt.endsWith('"erledigt";"";""')).toBe(true)
  })
})
