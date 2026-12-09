// Generische, modulunabhaengige CSV-Bausteine (eine Wahrheit fuer Escaping +
// Browser-Download). Domaenenspezifische Spaltenlogik bleibt im jeweiligen Modul
// (z.B. features/vendors/vendorCsv.ts, pages/tax-package/ustvaCsv.ts) - hier nur
// das Sicherheits- und IO-Fundament, damit der CSV-Injection-Schutz nicht an
// mehreren Stellen dupliziert wird.

// CSV-Injection: faengt ein Feld mit =,+,-,@ (oder Tab/CR/LF) an, koennen Excel/
// LibreOffice es als Formel auswerten (z.B. =HYPERLINK(...)). Mit ' entschaerfen -
// nur wenn noetig, normale Werte bleiben unveraendert.
export function sanitizeCsvFormula(s: string): string {
  const formulaCandidate = s.replace(/^[\s﻿]+/u, '')
  return /^[=+\-@]/.test(formulaCandidate) ? "'" + s : s
}

// CSV-Feld escapen: Formel-Schutz, dann in Anfuehrungszeichen, innere " verdoppeln.
// Schuetzt gegen Semikolon, Anfuehrungszeichen, Zeilenumbrueche und Formel-Injection.
export function csvField(val: string | null | undefined): string {
  const s = sanitizeCsvFormula((val ?? '').toString())
  return '"' + s.replace(/"/g, '""') + '"'
}

// DE-Excel-Zahlenformat: Komma als Dezimaltrenner, keine Tausender-Gruppierung.
export function csvNum(n: number): string {
  return n.toLocaleString('de-DE', { useGrouping: false, minimumFractionDigits: 2, maximumFractionDigits: 2 })
}

// Vertrauenswuerdige Zahlenfelder nicht durch Formel-Schutz schicken:
// "-100,00" muss fuer Excel/DATEV-Prueflisten als Zahl nutzbar bleiben.
export function csvNumberField(n: number): string {
  return '"' + csvNum(n) + '"'
}

// Fuer bereits typisierte Zahlen, wenn die bestehende Schreibweise erhalten bleiben muss.
export function csvNumberLiteralField(n: number): string {
  return '"' + String(n) + '"'
}

// Gemeinsames Download-IO (Blob -> Anchor-Click -> Cleanup) - EINE Wahrheit fuers Browser-
// Herunterladen, von CSV UND HTML genutzt (kein dupliziertes Anchor-Geflecht).
function triggerDownload(filename: string, blob: Blob): void {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}

// Browser-Download mit UTF-8-BOM (Excel erkennt dann Umlaute korrekt).
export function downloadCsv(filename: string, csv: string): void {
  triggerDownload(filename, new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8;' }))
}

// HTML-Download (vollstaendiges Dokument mit eigenem <meta charset> -> kein BOM noetig). F2: das
// Druck-HTML (buildBreakevenPrintHtml) auch direkt als .html-Datei statt nur als Druck-Fenster.
export function downloadHtml(filename: string, html: string): void {
  triggerDownload(filename, new Blob([html], { type: 'text/html;charset=utf-8;' }))
}

// Markdown-Download (S5b): das Break-Even-Dokument als .md fuer LLMs. UTF-8 ohne BOM (Markdown-Parser
// stolpern teils ueber das BOM); eigenes charset im Blob-Type.
export function downloadMarkdown(filename: string, md: string): void {
  triggerDownload(filename, new Blob([md], { type: 'text/markdown;charset=utf-8;' }))
}
