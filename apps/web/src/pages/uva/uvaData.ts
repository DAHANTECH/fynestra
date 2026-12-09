import type { UvaEvidenceStatus, UvaLineDefinition } from './types'

export const uvaSourceReference = {
  primary: 'Steuerpaket-Preview (/steuerpaket/preview) je Voranmeldezeitraum',
  authority: 'Eingereichte UStVA (ustva_authority) für gemeldete Monate und Quartale; ein Monat einer Quartalsmeldung zeigt die Quartalswerte',
  live: 'Live-Rollup aus erfassten WooCommerce-/Beleg-Daten für offene Perioden',
}

export const uvaEvidenceItems: {
  label: string
  value: string
  status: UvaEvidenceStatus
}[] = [
  {
    label: 'Datenquelle',
    value: 'Live aus dem Steuerpaket-Preview - eingereichte Monate und Quartale aus der gemeldeten UStVA, offene Perioden als Live-Rollup',
    status: 'ok',
  },
  {
    label: 'Eingereichte Perioden',
    value: 'Final markierte Zeiträume zeigen die tatsächlich gemeldeten Kennzahlen (ustva_authority); weicht die Live-Rechnung ab, erscheint "Berichtigung prüfen"',
    status: 'ok',
  },
  {
    label: 'Offene Perioden',
    value: 'Vorläufiger Live-Rollup; Einfuhrumsatzsteuer (Kz.62) wird nur für eingereichte Perioden ausgewiesen',
    status: 'warning',
  },
  {
    label: 'Abgabe-Weg',
    value: 'Fynestra übermittelt nicht direkt; ELSTER-XML vor Abgabe in Mein ELSTER plausibilisieren',
    status: 'missing',
  },
]

// Reduziert auf die Kennziffern, die real aus dem Preview befuellt werden (kein Fake mehr).
// basePosition '81' steuert die Bemessungs-/Ausgangs-USt-Zeile; taxPosition speist die
// Vorsteuer-Zeilen in buildLines (uvaCalculations).
export const uvaLineDefinitions: UvaLineDefinition[] = [
  { id: 'line-13', lineNumber: 13, label: 'Steuerpflichtige Umsätze (gesamt geschuldete USt)', group: 'Steuerpflichtige Umsätze', basePosition: '81' },
  { id: 'line-38', lineNumber: 38, label: 'Abziehbare Vorsteuer aus Rechnungen', group: 'Abziehbare Vorsteuer', taxPosition: '66' },
  { id: 'line-39', lineNumber: 39, label: 'Einfuhrumsatzsteuer', group: 'Abziehbare Vorsteuer', taxPosition: '62' },
  { id: 'line-40', lineNumber: 40, label: 'Vorsteuer aus i.g. Erwerb', group: 'Abziehbare Vorsteuer', taxPosition: '61' },
  { id: 'line-41', lineNumber: 41, label: 'Vorsteuer aus Leistungen gem. § 13b UStG', group: 'Abziehbare Vorsteuer', taxPosition: '67' },
]
