import { describe, expect, it } from 'vitest'
import { prepareReceiptInboxSelection } from './receiptInboxFiles'

function makeFile(name: string, type: string, body = 'x', lastModified = 1): File {
  return new File([body], name, { type, lastModified })
}

describe('receiptInboxFiles', () => {
  it('akzeptiert PDF und Bilder, lehnt unpassende Typen ab', () => {
    const result = prepareReceiptInboxSelection([
      { file: makeFile('rechnung.pdf', 'application/pdf') },
      { file: makeFile('screenshot.PNG', 'image/png') },
      { file: makeFile('notiz.txt', 'text/plain') },
    ])

    expect(result.totalCount).toBe(3)
    expect(result.accepted.map((item) => item.original_filename)).toEqual(['rechnung.pdf', 'screenshot.PNG'])
    expect(result.rejected).toEqual([
      {
        original_filename: 'notiz.txt',
        original_path: 'notiz.txt',
        reason: 'Nur PDF, PNG, JPG oder WebP werden angenommen',
      },
    ])
  })

  it('bewahrt relative Ordnerpfade und entfernt Duplikate aus der Auswahl', () => {
    const duplicate = makeFile('rechnung-1.pdf', 'application/pdf', 'same', 42)
    const result = prepareReceiptInboxSelection([
      { file: duplicate, relativePath: 'Inbox/Januar/rechnung-1.pdf' },
      { file: duplicate, relativePath: 'Inbox/Januar/rechnung-1.pdf' },
      { file: makeFile('photo.jpg', 'image/jpeg', 'img', 5), relativePath: 'Screenshots/photo.jpg' },
    ])

    expect(result.accepted).toHaveLength(2)
    expect(result.accepted[0].original_path).toBe('Inbox/Januar/rechnung-1.pdf')
    expect(result.accepted[1].original_path).toBe('Screenshots/photo.jpg')
    expect(result.rejected).toEqual([
      {
        original_filename: 'rechnung-1.pdf',
        original_path: 'Inbox/Januar/rechnung-1.pdf',
        reason: 'Doppelte Datei in der Auswahl',
      },
    ])
  })
})
