import { ustRegelFuerPeriode, type CompanyProfile } from '@/lib/api/companyProfile'
import type { Sperrbefund } from '@/lib/api/taxReport'
import type { UvaLineResult, UvaSelectionResult } from './types'

/**
 * Stand der Paketsperre (prüfe_offene_punkte) der gewählten Periode. Frei ist die Datei nur mit
 * geladenem Befund ohne offene oder nicht bestimmte Punkte; lädt die Prüfung noch oder schlug sie
 * fehl, bleibt sie gesperrt.
 */
export type SperrLage =
  | { zustand: 'geladen'; befund: Sperrbefund }
  | { zustand: 'lädt' }
  | { zustand: 'fehler' }

// Aufbau nach ELSTER: https://www.elster.de/eportal/helpGlobal?themaGlobal=wo_ist_meine_steuernummer
// Das Bundesland ergänzt nur das belegte Länderschema, keine persönlichen Ziffern.
export function elsterTaxNumber(company?: CompanyProfile | null): string {
  const raw = company?.st_nr_de?.trim() ?? ''
  if (!/^[0-9/\s]*$/.test(raw)) return ''
  let digits = raw.replace(/[/\s]/g, '')
  const prefixes: Record<string, string> = {
    BW: '28', BY: '9', BE: '11', BB: '3', HB: '24', HH: '22', HE: '26',
    MV: '4', NI: '23', NW: '5', RP: '27', SL: '1', SN: '3', ST: '3', SH: '21', TH: '4',
  }
  const state = company?.bundesland ?? ''
  const prefix = prefixes[state]
  if (!prefix) return ''
  if (digits.length === 13) return digits.startsWith(prefix) && digits[4] === '0' ? digits : ''
  if (state === 'HE') {
    if (digits.length !== 11 || !digits.startsWith('0')) return ''
    digits = digits.slice(1)
  }
  const officeLength = 4 - prefix.length
  if (digits.length !== officeLength + 8) return ''
  return `${prefix}${digits.slice(0, officeLength)}0${digits.slice(officeLength)}`
}

export function uvaProfileError(company?: CompanyProfile | null, loading = false): string | null {
  if (loading || company === undefined) return 'Das Firmenprofil wird geladen. Der Download ist noch gesperrt.'
  const missing = [
    !company?.company_name?.trim() && 'Firmenname',
    !company?.st_nr_de?.trim() && 'Steuernummer',
    !company?.bundesland?.trim() && 'Bundesland',
  ].filter(Boolean)
  if (missing.length) return `Download gesperrt: Bitte ${missing.join(', ')} in den Einstellungen ergänzen.`
  if (!elsterTaxNumber(company)) return 'Download gesperrt: Steuernummer und Bundesland passen nicht zum ELSTER-Schema. Bitte Firmenprofil prüfen.'
  return null
}

// Stammdaten bleiben beim Betreiber; fehlende Angaben werden nicht ergänzt.
function elsterProfile(company?: CompanyProfile | null) {
  const owner = (company?.inhaber ?? '').trim().split(/\s+/)
  const address = (company?.strasse ?? '').trim()
  const street = address.match(/^(.*?)\s+(\d+\s?[a-zA-Z]?(?:\s?[-/]\s?\d+\s?[a-zA-Z]?)?)$/)
  return {
    businessName: company?.company_name ?? '',
    firstName: owner.length > 1 ? owner.slice(0, -1).join(' ') : '',
    lastName: owner[owner.length - 1] ?? '',
    street: street?.[1] ?? address,
    houseNumber: street?.[2] ?? '',
    zip: company?.plz ?? '',
    city: company?.ort ?? '',
    taxNumberElster: elsterTaxNumber(company),
    ustId: company?.ust_idnr ?? '',
  }
}

type ExportPeriod =
  | { ok: true; year: string; elsterZeitraum: string; filenameSuffix: string; note: string }
  // `sperre` ist gesetzt, wenn die Paketsperre (oder ihre fehlende Prüfung) die Datei aufhält.
  | { ok: false; filenameSuffix: string; reason: string; sperre?: SperrLage }

const euro = (value: number) => `${value.toFixed(2).replace('.', ',')} €`
const cent = (value: number) => Math.round(value * 100)
// Bemessungsgrundlagen in vollen Euro, abgerundet (wie der Referenz-Generator buchh-ustva-xml).
const volleEuro = (value: number) => Math.floor(Number(value.toFixed(2)))
// 19 % kaufmännisch auf Cent (§ 13b wie im Referenz-Generator): Bemessung ungerundet (auch
// biz_share-gewichtet, etwa 70,077), Halbcent vom Nullpunkt weg, auch negativ. toFixed(6) nimmt
// das Fließkomma-Rauschen (100,03 x 19 = 1900,5699...).
const steuer19Cent = (bemessung: number) => {
  const roh = Number((bemessung * 19).toFixed(6))
  return Math.sign(roh) * Math.floor(Math.abs(roh) + 0.5)
}

// ELSTER-Felder, die die Datei aus der Live-Aufschlüsselung schreibt. Ein Betrag außerhalb
// dieser Felder sperrt den Export, statt in der Datei zu fehlen.
const BEMESSUNG_KZ = new Set(['41', '43', '46', '81', '84', '86', '89'])
const STEUER_KZ = new Set(['47', '85'])
const PAARE_13B = [['46', '47'], ['84', '85']] as const
// Satz in Prozent (= Cent je Euro), mit dem ELSTER aus der Bemessung die Steuer errechnet.
const SATZ_PROZENT: Record<string, number> = { '81': 19, '86': 7, '89': 19 }
// Schemareihenfolge wie im Referenz-Generator.
const KZ_REIHENFOLGE = ['41', '43', '46', '47', '61', '62', '66', '67', '81', '83', '84', '85', '86', '89']

type ElsterKennzahlen = { ok: true; kz: Record<string, number> } | { ok: false; reason: string }

// Felder der Datei samt Gate. Kz83 ist, was ELSTER aus diesen Feldern errechnet (Nachtrag
// 10.09.2026, UStVA-XML). Weicht es von der Zahllast der Periode um mehr als die Abrundung der
// Bemessungen ab, fehlt ein Betrag in den Feldern: dann entsteht keine Datei.
function elsterKennzahlen(selection: UvaSelectionResult): ElsterKennzahlen {
  if (!selection.kennzahlen) {
    return { ok: false, reason: 'Für diese Periode liegt keine Aufschlüsselung je Kennzahl vor; bitte in Mein ELSTER direkt erfassen.' }
  }
  const { bemessung, steuer, abziehbar } = selection.kennzahlen
  const fremd = [
    ...Object.entries(bemessung).filter(([feld, wert]) => wert !== 0 && !BEMESSUNG_KZ.has(feld)),
    ...Object.entries(steuer).filter(([feld, wert]) => wert !== 0 && !STEUER_KZ.has(feld)),
  ].map(([feld]) => (feld === 'ohne_kz' ? 'ohne Kennzahl' : `Kz ${feld}`))
  if (fremd.length > 0) {
    return { ok: false, reason: `Die Periode enthält Beträge, die der Export nicht abbildet (${fremd.join(', ')}); bitte in Mein ELSTER direkt erfassen.` }
  }
  const negativ = Object.entries(bemessung).filter(([, wert]) => wert < 0).map(([feld]) => `Kz ${feld}`)
  if (negativ.length > 0) {
    return {
      ok: false,
      reason: `Negative Bemessungsgrundlage (${negativ.join(', ')}), etwa aus Gutschriften, bildet der Export nicht ab; bitte in Mein ELSTER direkt erfassen.`,
    }
  }

  const kz: Record<string, number> = {}
  for (const [feld, wert] of Object.entries(bemessung)) if (wert !== 0) kz[feld] = volleEuro(wert)
  // Bemessung und Steuer nach § 13b stehen immer paarweise in der Meldung. Die Steuer entsteht wie im
  // Referenz-Generator: 19 % auf die ungerundete Bemessung, kaufmännisch auf Cent, ganzzahlig
  // gerechnet (das Backend rundet mit Fließkomma: 100,50 ergibt dort 19,09 statt 19,10).
  for (const [basis, feld] of PAARE_13B) {
    const bemessungBasis = bemessung[basis] ?? 0
    const steuerBackend = steuer[feld] ?? 0
    if (bemessungBasis === 0 && steuerBackend === 0) continue
    const steuerCent = steuer19Cent(bemessungBasis)
    if (Math.abs(steuerCent - cent(steuerBackend)) > 1) {
      return {
        ok: false,
        reason: `Die Steuer in Kz ${feld} (${euro(steuerBackend)}) entspricht nicht 19 % der Bemessung in Kz ${basis}; `
          + 'bitte in Mein ELSTER direkt erfassen.',
      }
    }
    kz[basis] = volleEuro(bemessungBasis)
    kz[feld] = steuerCent / 100
  }
  const vorsteuer: [string, number][] = [
    ['61', selection.igErwerbInputTax],
    ['62', selection.importInputTax],
    ['66', selection.invoiceInputTax],
    ['67', selection.reverseChargeInputTax],
  ]
  for (const [feld, wert] of vorsteuer) if (wert !== 0) kz[feld] = wert

  const steuer13bCent = cent(kz['47'] ?? 0) + cent(kz['85'] ?? 0)
  // Kz67 wie im Referenz-Generator je Topf: 19 % der abziehbaren (biz_share-gewichteten) Bemessung,
  // kaufmännisch. Voll abziehbar ergibt das genau Kz47 + Kz85, ein privater Anteil bleibt ohne Abzug.
  // Das Backend rundet die Summe beider Töpfe mit Fließkomma; mehr als 2 Cent Abweichung dazu ist
  // ein Datenfehler.
  const kz67Cent = PAARE_13B.reduce((summe, [, feld]) => summe + steuer19Cent(abziehbar[feld] ?? 0), 0)
  if (Math.abs(kz67Cent - cent(selection.reverseChargeInputTax)) > 2 || kz67Cent > steuer13bCent) {
    return {
      ok: false,
      reason: `Die Vorsteuer nach § 13b (Kz 67, ${euro(selection.reverseChargeInputTax)}) passt nicht zur abziehbaren `
        + `§ 13b-Bemessung (${euro(kz67Cent / 100)}) oder übersteigt die geschuldete § 13b-Steuer `
        + `(Kz 47 und 85, ${euro(steuer13bCent / 100)}); bitte in Mein ELSTER direkt erfassen.`,
    }
  }
  if (kz67Cent !== 0) kz['67'] = kz67Cent / 100
  else delete kz['67']

  let kz83Cent = steuer13bCent - vorsteuer.reduce((summe, [feld]) => summe + cent(kz[feld] ?? 0), 0)
  // Toleranz: Abrundung je Bemessung (unter 1 EUR x Satz) plus Centrundung der Einzelsteuern.
  let toleranzCent = 2
  for (const [feld, satz] of Object.entries(SATZ_PROZENT)) {
    if (feld in kz) {
      kz83Cent += kz[feld] * satz
      toleranzCent += satz
    }
  }
  if (Math.abs(kz83Cent - cent(selection.payable)) > toleranzCent) {
    return {
      ok: false,
      reason: `ELSTER würde aus der Datei eine Zahllast von ${euro(kz83Cent / 100)} errechnen, die Periode hat ${euro(selection.payable)}. `
        + 'Die Umsätze enthalten Beträge, die der Export nicht getrennt abbildet; bitte in Mein ELSTER direkt erfassen.',
    }
  }
  kz['83'] = kz83Cent / 100
  return { ok: true, kz }
}

// Text, warum die Paketsperre die Datei aufhält; null, wenn sie frei ist.
function sperrText(sperre: SperrLage): string | null {
  if (sperre.zustand === 'lädt') {
    return 'Die offenen Punkte dieser Periode werden noch geprüft. Die ELSTER-Datei entsteht erst danach.'
  }
  if (sperre.zustand === 'fehler') {
    return 'Die Prüfung auf offene Punkte ist fehlgeschlagen. Ohne sie entsteht keine ELSTER-Datei.'
  }
  const { befund } = sperre
  const summe = befund.offen + befund.nicht_bestimmt
  if (!befund.gesperrt && summe === 0) return null
  return `${summe} ${summe === 1 ? 'Punkt dieser Periode ist' : 'Punkte dieser Periode sind'} offen oder nicht bestimmt. `
    + 'Dieselbe Prüfung stoppt den Bau des Steuerpakets; erst wenn alles erledigt ist, entsteht die ELSTER-Datei.'
}

export function getUvaElsterXmlPeriod(selection: UvaSelectionResult, sperre: SperrLage, company?: CompanyProfile | null): ExportPeriod {
  const profileError = uvaProfileError(company)
  if (profileError) return { ok: false, filenameSuffix: selection.id, reason: profileError }
  const period = elsterPeriod(selection, company)
  if (!period.ok) return period
  if (selection.filedValuesUnknown) {
    return {
      ok: false,
      filenameSuffix: period.filenameSuffix,
      reason: 'Für diesen Zeitraum ist nur die Zahllast bekannt (Formular fehlt). Eine ELSTER-Datei ohne Einzelwerte wäre falsch.',
    }
  }
  // Eingereicht: ustva_authority hält Kz46/47 und Kz86 nicht, eine Datei daraus wäre unvollständig.
  if (selection.truthStatus === 'final') {
    return {
      ok: false,
      filenameSuffix: period.filenameSuffix,
      reason: 'Diese Periode ist bereits eingereicht. Die ELSTER-Datei entsteht nur für offene Perioden; eine Berichtigung bitte in Mein ELSTER erfassen.',
    }
  }
  // Offene Periode: dieselbe Regel wie der Paketbau. Nicht eingeordnete Umsätze stehen in keiner
  // Kennzahl und nicht in der Zahllast, die Gegenrechnung unten ginge trotzdem auf.
  const gesperrtWeil = sperrText(sperre)
  if (gesperrtWeil) return { ok: false, filenameSuffix: period.filenameSuffix, reason: gesperrtWeil, sperre }
  const kennzahlen = elsterKennzahlen(selection)
  if (!kennzahlen.ok) return { ok: false, filenameSuffix: period.filenameSuffix, reason: kennzahlen.reason }
  return period
}

function elsterPeriod(selection: UvaSelectionResult, company?: CompanyProfile | null): ExportPeriod {
  const monthMatch = selection.id.match(/^(\d{4})-(\d{2})$/)
  // Monat einer Quartalsmeldung trägt Quartalswerte - nie als Monats-XML ausgeben.
  if (monthMatch && selection.filedAsQuarterLabel) {
    return {
      ok: false,
      filenameSuffix: selection.id,
      reason: `Dieser Monat wurde als Quartal ${selection.filedAsQuarterLabel} eingereicht. Für ELSTER bitte das Quartal wählen.`,
    }
  }
  if (monthMatch) {
    return {
      ok: true,
      year: monthMatch[1],
      elsterZeitraum: monthMatch[2],
      filenameSuffix: selection.id,
      note: 'Monats-XML. Bitte nur hochladen, wenn dieser Monat tatsaechlich der abzugebende Voranmeldezeitraum ist.',
    }
  }

  const quarterMatch = selection.id.match(/^(\d{4})-Q([1-4])$/)
  if (quarterMatch) {
    const quarter = Number(quarterMatch[2])
    if (ustRegelFuerPeriode(company ?? {}, Number(quarterMatch[1]), quarter * 3).ust_rhythm === 'm') {
      return {
        ok: false,
        filenameSuffix: selection.id,
        reason: 'Das Firmenprofil sieht monatliche Voranmeldungen vor. Für ELSTER bitte den einzelnen Monat wählen.',
      }
    }
    // ELSTER-Quartalskennziffern: Q1=41, Q2=42, Q3=43, Q4=44.
    return {
      ok: true,
      year: quarterMatch[1],
      elsterZeitraum: String(40 + quarter),
      filenameSuffix: selection.id,
      note: 'Quartals-XML fuer den vollstaendigen Voranmeldezeitraum.',
    }
  }

  return {
    ok: false,
    filenameSuffix: selection.id,
    reason: 'Kein einzelner ELSTER-Voranmeldezeitraum. Bitte einen Monat oder das vollstaendige Quartal waehlen.',
  }
}

export function uvaElsterXmlFilename(selection: UvaSelectionResult) {
  return `fynestra-ustva-elster-${elsterPeriod(selection).filenameSuffix}.xml`
}

const xmlEscape = (value: string) =>
  value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&apos;')

const xmlAmount = (value: number) => value.toFixed(2)

const tag = (name: string, value: string | number) => `<${name}>${xmlEscape(String(value))}</${name}>`

export function buildUvaElsterXml(selection: UvaSelectionResult, sperre: SperrLage, createdAt = new Date(), company?: CompanyProfile | null) {
  const period = getUvaElsterXmlPeriod(selection, sperre, company)
  if (!period.ok) return { ok: false as const, reason: period.reason }
  const kennzahlen = elsterKennzahlen(selection)
  if (!kennzahlen.ok) return { ok: false as const, reason: kennzahlen.reason }
  const { kz } = kennzahlen

  const created = createdAt.toISOString().slice(0, 10).replace(/-/g, '')
  const profile = elsterProfile(company)
  const lines = [
    // ⛔ ISO-8859-15, nicht UTF-8. Mein ELSTER schreibt für den Formulardaten-Upload der
    // UStVA ausdrücklich ISO-8859-15 vor (Hilfeseite themaGlobal=ustva_upload). Eine als
    // UTF-8 deklarierte Datei wird abgelehnt oder verstümmelt Umlaute. Die Bytes entstehen
    // in encodeElsterXml(); Deklaration und Kodierung müssen zusammenpassen.
    '<?xml version="1.0" encoding="ISO-8859-15" standalone="no"?>',
    '<!-- Fynestra UStVA XML -->',
    '<!-- Importformat fuer Mein ELSTER Formulardaten-Upload. Vor Abgabe bitte in Mein ELSTER plausibilisieren. -->',
    `<!-- Quelle: Fynestra UVA-Slice, erstellt ${created}. -->`,
    `<!-- USt-IdNr.: ${xmlEscape(profile.ustId).replace(/-/g, '&#45;')} -->`,
    `<Anmeldungssteuern xmlns="http://finkonsens.de/elster/elsteranmeldung/ustva/v${period.year}" version="${period.year}">`,
    '  <DatenLieferant>',
    `    ${tag('Name', profile.businessName)}`,
    `    ${tag('Strasse', `${profile.street} ${profile.houseNumber}`.trim())}`,
    `    ${tag('PLZ', profile.zip)}`,
    `    ${tag('Ort', profile.city)}`,
    '  </DatenLieferant>',
    `  ${tag('Erstellungsdatum', created)}`,
    '  <Steuerfall>',
    '    <Unternehmer>',
    `      ${tag('Bezeichnung', profile.businessName)}`,
    `      ${tag('Name', profile.lastName)}`,
    `      ${tag('Vorname', profile.firstName)}`,
    `      ${tag('Str', profile.street)}`,
    `      ${tag('Hausnummer', profile.houseNumber)}`,
    `      ${tag('Ort', profile.city)}`,
    `      ${tag('PLZ', profile.zip)}`,
    '    </Unternehmer>',
    '    <Umsatzsteuervoranmeldung>',
    `      ${tag('Jahr', period.year)}`,
    `      ${tag('Zeitraum', period.elsterZeitraum)}`,
    `      ${tag('Steuernummer', profile.taxNumberElster)}`,
    '      <Kz09></Kz09>',
    // Nur belegte Kennzahlen, Kz83 immer; Bemessungen in vollen Euro, Beträge mit Cent.
    ...KZ_REIHENFOLGE.filter((feld) => feld in kz).map(
      (feld) => `      ${tag(`Kz${feld}`, BEMESSUNG_KZ.has(feld) ? String(kz[feld]) : xmlAmount(kz[feld]))}`,
    ),
    '    </Umsatzsteuervoranmeldung>',
    '  </Steuerfall>',
    '</Anmeldungssteuern>',
    '',
  ]

  return { ok: true as const, xml: lines.join('\n'), note: [period.note, profile.ustId && `USt-IdNr.: ${profile.ustId}`, company?.st_nr_de && !profile.taxNumberElster && 'Steuernummer konnte nicht ins ELSTER-Format übertragen werden; bitte Firmenprofil prüfen.'].filter(Boolean).join(' '), kennzahlen: kz }
}

// ISO-8859-15 weicht von Latin-1 an genau acht Stellen ab. Alles andere ist deckungsgleich,
// deshalb reicht "Codepoint = Byte" plus diese Ausnahmen.
const ISO_8859_15_ABWEICHUNGEN: Record<string, number> = {
  '€': 0xa4, // Euro-Zeichen
  'Š': 0xa6, // S mit Hatschek
  'š': 0xa8, // s mit Hatschek
  'Ž': 0xb4, // Z mit Hatschek
  'ž': 0xb8, // z mit Hatschek
  'Œ': 0xbc, // OE-Ligatur
  'œ': 0xbd, // oe-Ligatur
  'Ÿ': 0xbe, // Y mit Trema
}
// Die von ISO-8859-15 belegten Latin-1-Plätze, die dort NICHT mehr das Latin-1-Zeichen tragen.
const ISO_8859_15_VERDRAENGT = new Set([0xa4, 0xa6, 0xa8, 0xb4, 0xb8, 0xbc, 0xbd, 0xbe])

/**
 * Kodiert das UStVA-XML als ISO-8859-15-Bytes, wie Mein ELSTER es verlangt.
 *
 * ⛔ Ein Zeichen, das ISO-8859-15 nicht kennt, wird NICHT stillschweigend ersetzt. Eine
 * verstümmelte Steuernummer oder ein verstümmelter Name fällt sonst erst beim Finanzamt
 * auf. Stattdessen bricht die Funktion ab und nennt das Zeichen.
 */
export function encodeElsterXml(xml: string): { ok: true; bytes: Uint8Array<ArrayBuffer> } | { ok: false; reason: string } {
  const bytes = new Uint8Array(new ArrayBuffer(xml.length))
  for (let i = 0; i < xml.length; i += 1) {
    const zeichen = xml[i]
    const abweichung = ISO_8859_15_ABWEICHUNGEN[zeichen]
    if (abweichung !== undefined) {
      bytes[i] = abweichung
      continue
    }
    const code = xml.charCodeAt(i)
    if (code > 0xff || ISO_8859_15_VERDRAENGT.has(code)) {
      return {
        ok: false,
        reason: `Das Zeichen "${zeichen}" (U+${code.toString(16).toUpperCase().padStart(4, '0')}) `
          + 'lässt sich nicht in ISO-8859-15 schreiben, das Mein ELSTER für den UStVA-Upload '
          + 'verlangt. Bitte den betroffenen Stammdatenwert anpassen.',
      }
    }
    bytes[i] = code
  }
  return { ok: true, bytes }
}

// Excel-Export als SpreadsheetML-2003 (.xls) - ein echtes, von Excel/Numbers nativ lesbares
// Tabellenformat, das ohne Zusatz-Lib und ohne Backend rein client-seitig erzeugt wird (gleiches
// "String bauen -> Blob -> Download"-Muster wie der ELSTER-XML- und CSV-Export). Zahlen sind echte
// Number-Zellen (nicht Text), damit in Excel direkt gerechnet werden kann.
type ExcelCell = { type: 'String' | 'Number'; value: string | number }

const str = (value: string): ExcelCell => ({ type: 'String', value })
const numCell = (value: number): ExcelCell => ({ type: 'Number', value: Number(value.toFixed(2)) })

function excelRow(cells: ExcelCell[]): string {
  const inner = cells
    .map((cell) => `<Cell><Data ss:Type="${cell.type}">${xmlEscape(String(cell.value))}</Data></Cell>`)
    .join('')
  return `   <Row>${inner}</Row>`
}

export function uvaExcelFilename(selection: UvaSelectionResult) {
  return `fynestra-uva-${selection.id}.xls`
}

export function buildUvaExcelXml(selection: UvaSelectionResult, lines: UvaLineResult[]): string {
  const rows: string[] = [
    excelRow([str('Fynestra UStVA'), str(selection.label)]),
    excelRow([str('Status'), str(selection.truthLabel)]),
    excelRow([str('Quelle'), str(selection.truthSourceLabel)]),
    excelRow([str('Abgabefrist'), str(selection.filingDueLabel)]),
    excelRow([str('Umsatzsteuer (Summe) Kz.37'), numCell(selection.outputTax)]),
    excelRow([str('Vorsteuer Kz.66'), numCell(selection.invoiceInputTax)]),
    excelRow([str('Einfuhrumsatzsteuer Kz.62'), numCell(selection.importInputTax)]),
    excelRow([str('Vorsteuer § 13b Kz.67'), numCell(selection.reverseChargeInputTax)]),
    excelRow([str('Vorsteuer i.g. Erwerb Kz.61'), numCell(selection.igErwerbInputTax)]),
    excelRow([str('Vorsteuer gesamt'), numCell(selection.inputTax)]),
    excelRow([str(selection.payable < 0 ? 'Vorsteuerueberhang' : 'Zahllast'), numCell(selection.payable)]),
    excelRow([str('')]),
    excelRow([str('Zeile'), str('Gruppe'), str('Bezeichnung'), str('Bemessungsgrundlage'), str('Basis-Kz'), str('Steuer-Kz'), str('Steuerbetrag')]),
    ...lines.map((line) =>
      excelRow([
        numCell(line.lineNumber),
        str(line.group),
        str(line.label),
        numCell(line.baseAmount),
        str(line.basePosition ?? ''),
        str(line.taxPosition ?? ''),
        numCell(line.taxAmount),
      ]),
    ),
  ]

  return [
    '<?xml version="1.0" encoding="UTF-8"?>',
    '<?mso-application progid="Excel.Sheet"?>',
    '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet" xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">',
    // Blattname aus der Perioden-ID: Excel kappt bei 31 Zeichen, das lange Label würde abgeschnitten.
    ` <Worksheet ss:Name="${xmlEscape(`UStVA ${selection.id}`).slice(0, 31)}">`,
    '  <Table>',
    ...rows,
    '  </Table>',
    ' </Worksheet>',
    '</Workbook>',
    '',
  ].join('\n')
}
