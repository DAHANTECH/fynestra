// CSV-Export der periodischen UStVA-Vorschau (tax-package).
//
// Ehrlichkeitsgrenzen (bewusst):
// - buildUstvaCsv leitet ALLES aus dem bereits berechneten KzZeile[] ab, das auch
//   der Screen rendert - keine zweite Wahrheit, keine Re-Aggregation.
// - canExportUstva gibt den Export NUR fuer 'einreichbar' frei. Ein 'offen'/'leer'/
//   'nicht_periodisch'-Stand erzeugt KEINE Datei (sonst Schein-Vollstaendigkeit:
//   ein nicht abgabereifer Stand sieht im CSV aus wie ein fertiges Formular).
// - Die Zahllast wird aus der KZ-83-Zeile gelesen (eine Quelle), nicht separat summiert.
import { csvField, csvNum } from '@/lib/csv'
import type { Period } from '@/lib/api/taxReport'
import type { KzZeile, Verdikt } from './ustvaForm'

/**
 * Export nur fuer eine als 'einreichbar' bewertete Periode freigeben.
 * Bewusst restriktiv: ein 'offen'-Stand (offene Ausgangsumsaetze / ungeklaerte
 * auslaendische USt) darf nicht als scheinbar fertige Voranmeldung exportierbar
 * sein. 'leer'/'nicht_periodisch' haben fachlich nichts Einreichbares.
 */
export function canExportUstva(verdikt: Verdikt): boolean {
  return verdikt === 'einreichbar'
}

// Kurze, fachliche Anmerkung je KZ-Zeile - spiegelt die Bildschirm-Hinweise.
function anmerkung(z: KzZeile): string {
  if (z.gruppe === 'ergebnis') return 'Ergebnis (Zahllast / Erstattung)'
  if (z.nachrichtlich) return 'nachrichtlich - separate BZSt-OSS-Meldung, nicht in der Zahllast'
  if (z.gruppe === 'steuerfrei') return 'steuerfrei, keine USt'
  if (z.gruppe === 'reverse_charge') return 'Steuerschuld § 13b, Vorsteuerabzug in KZ 67'
  if (z.gruppe === 'igerwerb') return 'innergem. Erwerb'
  if (z.gruppe === 'vorsteuer') return 'abziehbare Vorsteuer (mindert die Zahllast)'
  return z.inZahllast ? 'in der Zahllast' : ''
}

const HEADER = [
  'Dokumentart', 'DATEV-Belegtyp', 'KZ', 'Bezeichnung', 'Bemessung (EUR)', 'Steuer (EUR)', 'Anmerkung',
]

/**
 * Baut die CSV-Zusammenfassung der Periode aus dem fertigen KZ-Formularabbild.
 * Aufbau: kurzer Kopfblock (Zeitraum/Status/Zahllast/Hinweis), Leerzeile, KZ-Tabelle.
 * Semikolon-getrennt + CRLF (Excel-/DE-freundlich); Zahlen mit Komma-Dezimaltrenner.
 */
export function buildUstvaCsv(
  form: KzZeile[],
  meta: { periodLabel: string; statusTitel: string },
): string {
  // Zahllast aus der KZ-83-Ergebniszeile (eine Quelle, kein eigenes Summieren).
  const ergebnis = form.find(z => z.gruppe === 'ergebnis')
  const zahllast = ergebnis?.steuer ?? null

  const lines: string[] = [
    csvField('Umsatzsteuer-Voranmeldung (Vorschau)'),
    [csvField('Zeitraum'), csvField(meta.periodLabel)].join(';'),
    [csvField('Status'), csvField(meta.statusTitel)].join(';'),
    [csvField('Zahllast (KZ 83) EUR'), csvField(zahllast == null ? '-' : csvNum(zahllast))].join(';'),
    [csvField('Hinweis'), csvField('Vorschau aus FYNESTRA - amtliche Kennziffern (KZ). Fachliche Endkontrolle (Steuerberatung) empfohlen.')].join(';'),
    '',
    HEADER.map(csvField).join(';'),
  ]

  for (const z of form) {
    lines.push([
      csvField('Sonstiges'),
      csvField('ustva_zusammenfassung'),
      csvField(z.kz),
      csvField(z.label),
      csvField(z.bemessung == null ? '' : csvNum(z.bemessung)),
      csvField(z.steuer == null ? '' : csvNum(z.steuer)),
      csvField(anmerkung(z)),
    ].join(';'))
  }

  return lines.join('\r\n')
}

/**
 * Dateiname aus dem Perioden-Echo der Antwort. Export ist nur fuer periodische
 * Staende freigegeben (Monat/Quartal), daher ist der nicht-periodische Fall nur
 * ein defensiver Fallback.
 */
export function ustvaCsvFilename(period: Period): string {
  const base = '03_Sonstiges_UStVA-Zusammenfassung'
  if (period.month != null && period.year != null) {
    return `${period.year}-${String(period.month).padStart(2, '0')}_${base}.csv`
  }
  if (period.quarter != null && period.year != null) {
    return `${period.year}-Q${period.quarter}_${base}.csv`
  }
  return `${base}.csv`
}
