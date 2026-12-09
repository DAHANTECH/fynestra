// Druck-/PDF-Ausgabe der UVA-Seite ueber ein eigenes Druckfenster (window.print).
// Reine HTML-Builder (testbar) + eine Seiteneffekt-Funktion printHtml. Bewusst kein
// PDF-Renderer/Backend: der Browser-Druckdialog erzeugt das PDF (gleiches Muster wie der
// Rechnungs-Druck). Anti-Slop: nur 1px-Graulinien, keine farbigen Raender/Radien.

export interface PrintTable {
  title?: string
  head: string[]
  rows: string[][]
  emptyHint?: string
}

export interface PrintDoc {
  title: string
  subtitle?: string
  meta?: { label: string; value: string }[]
  tables: PrintTable[]
  note?: string
}

const esc = (value: string) =>
  value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')

function renderTable(table: PrintTable): string {
  const heading = table.title ? `<h2>${esc(table.title)}</h2>` : ''
  if (table.rows.length === 0) {
    return `${heading}<p class="empty">${esc(table.emptyHint ?? 'Keine Belege in diesem Zeitraum.')}</p>`
  }
  const lastCols = 2 // die letzten beiden Spalten sind Betraege -> rechtsbuendig
  const head = table.head
    .map((h, i) => `<th class="${i >= table.head.length - lastCols ? 'num' : ''}">${esc(h)}</th>`)
    .join('')
  const body = table.rows
    .map((row) => {
      const cells = row
        .map((cell, i) => `<td class="${i >= row.length - lastCols ? 'num' : ''}">${esc(cell)}</td>`)
        .join('')
      return `<tr>${cells}</tr>`
    })
    .join('')
  return `${heading}<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`
}

export function buildPrintHtml(doc: PrintDoc): string {
  const meta = (doc.meta ?? [])
    .map((m) => `<div class="meta-row"><span>${esc(m.label)}</span><strong>${esc(m.value)}</strong></div>`)
    .join('')
  const tables = doc.tables.map(renderTable).join('')
  const note = doc.note ? `<p class="note">${esc(doc.note)}</p>` : ''
  return `<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8" />
<title>${esc(doc.title)}</title>
<style>
  * { box-sizing: border-box; }
  body { font-family: -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; color: #1a1a1a; margin: 32px; }
  h1 { font-size: 20px; margin: 0 0 4px; }
  .subtitle { color: #555; font-size: 13px; margin: 0 0 20px; }
  h2 { font-size: 14px; margin: 24px 0 8px; }
  .meta { margin: 0 0 16px; }
  .meta-row { display: flex; justify-content: space-between; gap: 24px; padding: 4px 0; border-bottom: 1px solid #e2e2e2; font-size: 13px; }
  .meta-row span { color: #555; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; }
  th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid #e2e2e2; }
  th { font-size: 10px; text-transform: uppercase; letter-spacing: 0.06em; color: #555; }
  td.num, th.num { text-align: right; white-space: nowrap; }
  .empty { color: #777; font-size: 12px; }
  .note { color: #777; font-size: 11px; margin-top: 24px; }
  @media print { body { margin: 0; } }
</style>
</head>
<body>
<h1>${esc(doc.title)}</h1>
${doc.subtitle ? `<p class="subtitle">${esc(doc.subtitle)}</p>` : ''}
${meta ? `<div class="meta">${meta}</div>` : ''}
${tables}
${note}
<script>window.onload = function () { window.focus(); window.print(); };</script>
</body>
</html>`
}

export function printHtml(html: string): void {
  const win = window.open('', '_blank', 'width=900,height=720')
  if (!win) {
    window.alert('Das Druckfenster wurde vom Browser blockiert. Bitte Pop-ups fuer diese Seite erlauben.')
    return
  }
  win.document.open()
  win.document.write(html)
  win.document.close()
}
