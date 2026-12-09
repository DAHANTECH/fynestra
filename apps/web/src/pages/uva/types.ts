// Periodenschluessel wie das Backend sie nutzt: 'YYYY-MM' (Monat) oder 'YYYY-QN' (Quartal).
// Frei (string), weil die waehlbaren Perioden dynamisch aus available_periods kommen - nicht
// mehr hart auf 2026 verdrahtet.
export type UvaSelectionId = string

export type UvaLineGroup =
  | 'Steuerpflichtige Umsätze'
  | 'Steuerfreie Umsätze'
  | 'Reverse-Charge'
  | 'Abziehbare Vorsteuer'
  | 'Andere Steuerbeträge'
  | 'Anrechenbare Vorauszahlungen'

export type UvaEvidenceStatus = 'ok' | 'warning' | 'missing'

// truth_status aus dem Steuerpaket-Preview: 'final' = eingereichte UStVA (ustva_authority),
// 'preliminary' = vorlaeufiger Live-Rollup (noch nicht eingereicht). Bestimmt, ob die
// angezeigten Zahlen die gemeldete Wahrheit oder ein Arbeitsstand sind.
export type UvaTruthStatus = 'final' | 'preliminary'

export interface UvaLineDefinition {
  id: string
  lineNumber: number
  label: string
  group: UvaLineGroup
  basePosition?: string
  taxPosition?: string
}

export interface UvaLineResult extends UvaLineDefinition {
  baseAmount: number
  taxAmount: number
}

// Eingereichte Meldung weicht von der Live-Rechnung derselben Periode ab.
export interface UvaCorrectionHint {
  label: string
  filed: number
  live: number
}

// Live-Aufschlüsselung je Kennzahl (Backend ustva_kennzahlen): Bemessung je Basis-Kz
// (81, 86, 46, 84, 89, 43, 41, "ohne_kz"), Steuer je Steuer-Kz (47, 85) und die biz_share-gewichtete
// Bemessung je Steuer-Kz (Grundlage von Kz67).
export interface UvaKennzahlen {
  bemessung: Record<string, number>
  steuer: Record<string, number>
  abziehbar: Record<string, number>
}

export interface UvaSelectionResult {
  id: UvaSelectionId
  label: string
  // Ausgangsseite
  netRevenue: number      // Kz81 Bemessung (19 %)
  outputTax: number       // Kz83 Ausgangs-USt
  // Vorsteuerseite
  invoiceInputTax: number       // Kz66 Vorsteuer aus Rechnungen
  importInputTax: number        // Kz62 Einfuhrumsatzsteuer (nur bei eingereicht aus authority)
  reverseChargeInputTax: number // Kz67 Vorsteuer aus § 13b
  igErwerbInputTax: number      // Kz61 Vorsteuer aus i.g. Erwerb
  inputTax: number              // abziehbare Vorsteuer gesamt
  payable: number               // Zahllast (Kz83-Wert), negativ = Erstattung
  filingDueLabel: string
  truthStatus: UvaTruthStatus
  truthLabel: string
  truthSourceLabel: string
  // Monat einer Quartalsmeldung: Quartal als Label ('Q1 2026'), die Zahlen sind Quartalswerte.
  filedAsQuarterLabel: string | null
  // Eingereicht, aber nur die Zahllast ist bekannt (Formular fehlt): Umsatzsteuer/Vorsteuer unbekannt.
  filedValuesUnknown: boolean
  correctionHints: UvaCorrectionHint[]
  // Nur offene Perioden: Grundlage der ELSTER-Datei. null bei eingereichten Perioden.
  kennzahlen: UvaKennzahlen | null
  lines: UvaLineResult[]
}
