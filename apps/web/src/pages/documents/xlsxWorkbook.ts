type XlsxValue = string | number | Date | null | undefined

export interface XlsxCell {
  value: XlsxValue
  style?: number
}

export interface XlsxSheet {
  name: string
  rows: XlsxCell[][]
  columnWidths?: number[]
  frozenRows?: number
  autoFilterRow?: number
}

const TEXT_ENCODER = new TextEncoder()

function escapeXml(value: string): string {
  return value
    .replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&apos;')
}

function colName(index: number): string {
  let name = ''
  let value = index + 1
  while (value > 0) {
    const mod = (value - 1) % 26
    name = String.fromCharCode(65 + mod) + name
    value = Math.floor((value - mod) / 26)
  }
  return name
}

function excelSerialDate(date: Date): number {
  const epoch = Date.UTC(1899, 11, 30)
  const utc = Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate())
  return (utc - epoch) / 86400000
}

function cellXml(cell: XlsxCell, rowIndex: number, colIndex: number): string {
  if (cell.value == null || cell.value === '') return ''
  const ref = `${colName(colIndex)}${rowIndex + 1}`
  const style = cell.style == null ? '' : ` s="${cell.style}"`

  if (cell.value instanceof Date) {
    return `<c r="${ref}"${style}><v>${excelSerialDate(cell.value)}</v></c>`
  }
  if (typeof cell.value === 'number') {
    return `<c r="${ref}"${style}><v>${Number.isFinite(cell.value) ? cell.value : 0}</v></c>`
  }

  return `<c r="${ref}" t="inlineStr"${style}><is><t>${escapeXml(String(cell.value))}</t></is></c>`
}

function sheetXml(sheet: XlsxSheet): string {
  const maxCols = Math.max(...sheet.rows.map((row) => row.length), 1)
  const maxRows = Math.max(sheet.rows.length, 1)
  const dimension = `A1:${colName(maxCols - 1)}${maxRows}`
  const widths = sheet.columnWidths?.length
    ? `<cols>${sheet.columnWidths.map((width, index) => `<col min="${index + 1}" max="${index + 1}" width="${width}" customWidth="1"/>`).join('')}</cols>`
    : ''
  const pane = sheet.frozenRows
    ? `<sheetViews><sheetView workbookViewId="0"><pane ySplit="${sheet.frozenRows}" topLeftCell="A${sheet.frozenRows + 1}" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>`
    : '<sheetViews><sheetView workbookViewId="0"/></sheetViews>'
  const rows = sheet.rows.map((row, rowIndex) => {
    const cells = row.map((cell, colIndex) => cellXml(cell, rowIndex, colIndex)).join('')
    return `<row r="${rowIndex + 1}">${cells}</row>`
  }).join('')
  const autoFilter = sheet.autoFilterRow
    ? `<autoFilter ref="A${sheet.autoFilterRow}:${colName(maxCols - 1)}${maxRows}"/>`
    : ''

  return `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <dimension ref="${dimension}"/>
  ${pane}
  ${widths}
  <sheetData>${rows}</sheetData>
  ${autoFilter}
</worksheet>`
}

function stylesXml(): string {
  return `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
  <numFmts count="2">
    <numFmt numFmtId="164" formatCode="yyyy-mm-dd"/>
    <numFmt numFmtId="165" formatCode="#,##0.00"/>
  </numFmts>
  <fonts count="4">
    <font><sz val="11"/><name val="Calibri"/></font>
    <font><b/><sz val="14"/><name val="Calibri"/></font>
    <font><b/><sz val="11"/><name val="Calibri"/></font>
    <font><i/><sz val="10"/><color rgb="FF666666"/><name val="Calibri"/></font>
  </fonts>
  <fills count="5">
    <fill><patternFill patternType="none"/></fill>
    <fill><patternFill patternType="gray125"/></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFEFEFEF"/><bgColor indexed="64"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFDFF3E4"/><bgColor indexed="64"/></patternFill></fill>
    <fill><patternFill patternType="solid"><fgColor rgb="FFFFE8C2"/><bgColor indexed="64"/></patternFill></fill>
  </fills>
  <borders count="2">
    <border><left/><right/><top/><bottom/><diagonal/></border>
    <border><left style="thin"><color rgb="FFD9D9D9"/></left><right style="thin"><color rgb="FFD9D9D9"/></right><top style="thin"><color rgb="FFD9D9D9"/></top><bottom style="thin"><color rgb="FFD9D9D9"/></bottom><diagonal/></border>
  </borders>
  <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
  <cellXfs count="9">
    <xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
    <xf numFmtId="0" fontId="1" fillId="0" borderId="0" xfId="0" applyFont="1"/>
    <xf numFmtId="0" fontId="3" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment wrapText="1"/></xf>
    <xf numFmtId="0" fontId="2" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"/>
    <xf numFmtId="164" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1"/>
    <xf numFmtId="165" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1"/>
    <xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment wrapText="1"/></xf>
    <xf numFmtId="0" fontId="0" fillId="3" borderId="1" xfId="0" applyFill="1" applyBorder="1"/>
    <xf numFmtId="0" fontId="0" fillId="4" borderId="1" xfId="0" applyFill="1" applyBorder="1"/>
  </cellXfs>
  <cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>`
}

function contentTypesXml(): string {
  return `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
  <Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
</Types>`
}

function rootRelsXml(): string {
  return `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>`
}

function workbookXml(sheetName: string): string {
  return `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets><sheet name="${escapeXml(sheetName)}" sheetId="1" r:id="rId1"/></sheets>
</workbook>`
}

function workbookRelsXml(): string {
  return `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>`
}

const CRC_TABLE = (() => {
  const table = new Uint32Array(256)
  for (let i = 0; i < 256; i += 1) {
    let c = i
    for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1
    table[i] = c >>> 0
  }
  return table
})()

function crc32(data: Uint8Array): number {
  let crc = 0xFFFFFFFF
  for (const byte of data) crc = CRC_TABLE[(crc ^ byte) & 0xFF] ^ (crc >>> 8)
  return (crc ^ 0xFFFFFFFF) >>> 0
}

function writeUint16(out: number[], value: number): void {
  out.push(value & 0xFF, (value >>> 8) & 0xFF)
}

function writeUint32(out: number[], value: number): void {
  out.push(value & 0xFF, (value >>> 8) & 0xFF, (value >>> 16) & 0xFF, (value >>> 24) & 0xFF)
}

function writeBytes(out: number[], bytes: Uint8Array): void {
  for (const byte of bytes) out.push(byte)
}

interface ZipEntry {
  name: string
  data: Uint8Array
}

function zipStore(entries: ZipEntry[]): Uint8Array {
  const out: number[] = []
  const central: number[] = []
  for (const entry of entries) {
    const name = TEXT_ENCODER.encode(entry.name)
    const crc = crc32(entry.data)
    const offset = out.length

    writeUint32(out, 0x04034b50)
    writeUint16(out, 20)
    writeUint16(out, 0)
    writeUint16(out, 0)
    writeUint16(out, 0)
    writeUint16(out, 0)
    writeUint32(out, crc)
    writeUint32(out, entry.data.length)
    writeUint32(out, entry.data.length)
    writeUint16(out, name.length)
    writeUint16(out, 0)
    writeBytes(out, name)
    writeBytes(out, entry.data)

    writeUint32(central, 0x02014b50)
    writeUint16(central, 20)
    writeUint16(central, 20)
    writeUint16(central, 0)
    writeUint16(central, 0)
    writeUint16(central, 0)
    writeUint16(central, 0)
    writeUint32(central, crc)
    writeUint32(central, entry.data.length)
    writeUint32(central, entry.data.length)
    writeUint16(central, name.length)
    writeUint16(central, 0)
    writeUint16(central, 0)
    writeUint16(central, 0)
    writeUint16(central, 0)
    writeUint32(central, 0)
    writeUint32(central, offset)
    writeBytes(central, name)
  }

  const centralOffset = out.length
  out.push(...central)
  writeUint32(out, 0x06054b50)
  writeUint16(out, 0)
  writeUint16(out, 0)
  writeUint16(out, entries.length)
  writeUint16(out, entries.length)
  writeUint32(out, central.length)
  writeUint32(out, centralOffset)
  writeUint16(out, 0)

  return new Uint8Array(out)
}

export function buildXlsx(sheet: XlsxSheet): Uint8Array {
  const entries = [
    { name: '[Content_Types].xml', data: TEXT_ENCODER.encode(contentTypesXml()) },
    { name: '_rels/.rels', data: TEXT_ENCODER.encode(rootRelsXml()) },
    { name: 'xl/workbook.xml', data: TEXT_ENCODER.encode(workbookXml(sheet.name)) },
    { name: 'xl/_rels/workbook.xml.rels', data: TEXT_ENCODER.encode(workbookRelsXml()) },
    { name: 'xl/styles.xml', data: TEXT_ENCODER.encode(stylesXml()) },
    { name: 'xl/worksheets/sheet1.xml', data: TEXT_ENCODER.encode(sheetXml(sheet)) },
  ]
  return zipStore(entries)
}
