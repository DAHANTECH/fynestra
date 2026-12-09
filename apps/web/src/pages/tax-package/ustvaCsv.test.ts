import { describe, it, expect } from 'vitest'
import { buildUstvaCsv, canExportUstva, ustvaCsvFilename } from './ustvaCsv'
import type { KzZeile } from './ustvaForm'
import type { Period } from '@/lib/api/taxReport'

// Minimal-KZ-Zeile mit sinnvollen Defaults; Tests ueberschreiben gezielt.
function zeile(over: Partial<KzZeile> = {}): KzZeile {
  return {
    kz: '81', label: 'Umsätze 19%', gruppe: 'steuerpflichtig',
    bemessung: 1000, steuer: 190, inZahllast: true, nachrichtlich: false, ...over,
  }
}

const META = { periodLabel: 'Quartal 1/2025', statusTitel: 'Nach aktuellem Datenstand einreichbar' }

describe('canExportUstva', () => {
  it('gibt Export nur fuer einreichbar frei', () => {
    expect(canExportUstva('einreichbar')).toBe(true)
    expect(canExportUstva('offen')).toBe(false)
    expect(canExportUstva('leer')).toBe(false)
    expect(canExportUstva('nicht_periodisch')).toBe(false)
  })
})

describe('buildUstvaCsv', () => {
  it('enthaelt Kopfblock mit Zeitraum und Status', () => {
    const csv = buildUstvaCsv([zeile()], META)
    expect(csv).toContain('Umsatzsteuer-Voranmeldung (Vorschau)')
    expect(csv).toContain('Quartal 1/2025')
    expect(csv).toContain('Nach aktuellem Datenstand einreichbar')
  })

  it('nutzt CRLF, Semikolon und Komma-Dezimaltrenner (DE/Excel)', () => {
    const csv = buildUstvaCsv([zeile({ bemessung: 1234.56, steuer: 234.57 })], META)
    expect(csv).toContain('\r\n')
    expect(csv).toContain('"Dokumentart";"DATEV-Belegtyp";"KZ";"Bezeichnung"')
    const dataLine = csv.split('\r\n').find(l => l.includes('"81";"Umsätze 19%"'))!
    const cells = dataLine.split(';')
    expect(cells).toHaveLength(7)
    expect(cells[0]).toBe('"Sonstiges"')
    expect(cells[1]).toBe('"ustva_zusammenfassung"')
    expect(dataLine).toContain('1234,56')
    expect(dataLine).toContain('234,57')
  })

  it('liest die Zahllast aus der KZ-83-Ergebniszeile', () => {
    const csv = buildUstvaCsv(
      [zeile(), zeile({ kz: '83', label: 'Zahllast', gruppe: 'ergebnis', bemessung: null, steuer: 190.00 })],
      META,
    )
    const zahllastLine = csv.split('\r\n').find(l => l.startsWith('"Zahllast (KZ 83) EUR"'))!
    expect(zahllastLine).toContain('190,00')
  })

  it('zeigt - als Zahllast, wenn keine Ergebniszeile vorliegt', () => {
    const csv = buildUstvaCsv([zeile()], META)
    const zahllastLine = csv.split('\r\n').find(l => l.startsWith('"Zahllast (KZ 83) EUR"'))!
    // '-' beginnt mit -, daher greift der Formel-Schutz und macht "'-" daraus (korrekt, sicher).
    expect(zahllastLine).toContain('"\'-"')
  })

  it('laesst leere Bemessung/Steuer als leeres Feld (kein 0,00)', () => {
    const csv = buildUstvaCsv([zeile({ kz: '66', label: 'Vorsteuer', gruppe: 'vorsteuer', bemessung: null, steuer: -42.1 })], META)
    const line = csv.split('\r\n').find(l => l.includes('"66";"Vorsteuer"'))!
    const cells = line.split(';')
    expect(cells[4]).toBe('""') // Bemessung leer
    expect(cells[5]).toContain('-42,10')
  })

  it('markiert nachrichtliche OSS-Zeile als nicht in der Zahllast', () => {
    const csv = buildUstvaCsv([zeile({ kz: '45', gruppe: 'oss_nachrichtlich', nachrichtlich: true, inZahllast: false })], META)
    const line = csv.split('\r\n').find(l => l.includes('"45";"Umsätze 19%"'))!
    expect(line).toContain('nachrichtlich')
  })

  it('schuetzt gegen CSV-Formel-Injection im Label', () => {
    const csv = buildUstvaCsv([zeile({ label: '=HYPERLINK("evil")' })], META)
    // Formel-Schutz: fuehrendes ' vor dem =, innere " verdoppelt.
    expect(csv).toContain('"\'=HYPERLINK(""evil"")"')
  })
})

describe('ustvaCsvFilename', () => {
  const base = (over: Partial<Period>): Period => ({
    scoped: true, year: 2026, quarter: null, month: null, von: null, bis: null, ...over,
  })
  it('baut Monats-Dateinamen mit fuehrender Null', () => {
    expect(ustvaCsvFilename(base({ month: 3 }))).toBe('2026-03_03_Sonstiges_UStVA-Zusammenfassung.csv')
  })
  it('baut Quartals-Dateinamen', () => {
    expect(ustvaCsvFilename(base({ quarter: 1 }))).toBe('2026-Q1_03_Sonstiges_UStVA-Zusammenfassung.csv')
  })
  it('faellt auf Basisnamen zurueck, wenn nicht periodisch', () => {
    expect(ustvaCsvFilename(base({}))).toBe('03_Sonstiges_UStVA-Zusammenfassung.csv')
  })
})
