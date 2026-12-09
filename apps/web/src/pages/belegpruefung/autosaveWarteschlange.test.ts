import { describe, expect, it } from 'vitest'
import { erstelleFallWarteschlange } from './autosaveWarteschlange'

/** Von aussen steuerbares Promise - ersetzt echte Timer in den Reihenfolge-Tests. */
function steuerbar<T = void>() {
  let aufloesen!: (wert: T) => void
  let ablehnen!: (fehler: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    aufloesen = res
    ablehnen = rej
  })
  return { promise, aufloesen, ablehnen }
}

function warte(ms: number) {
  return new Promise<void>(res => setTimeout(res, ms))
}

describe('Warteschlange je Fall', () => {
  it('führt zwei Aufträge für denselben Fall streng nacheinander aus', async () => {
    const reihe = erstelleFallWarteschlange()
    const ablauf: string[] = []
    const erster = steuerbar()

    const a = reihe('fall-1', async () => {
      ablauf.push('a-start')
      await erster.promise
      ablauf.push('a-ende')
    })
    const b = reihe('fall-1', async () => {
      ablauf.push('b-start')
    })

    // Solange der erste Auftrag hängt, darf der zweite nicht begonnen haben.
    await warte(0)
    expect(ablauf).toEqual(['a-start'])

    erster.aufloesen()
    await Promise.all([a, b])
    expect(ablauf).toEqual(['a-start', 'a-ende', 'b-start'])
  })

  it('lässt verschiedene Fälle unabhängig voneinander laufen', async () => {
    const reihe = erstelleFallWarteschlange()
    const ablauf: string[] = []
    const erster = steuerbar()

    const a = reihe('fall-1', async () => {
      ablauf.push('a-start')
      await erster.promise
      ablauf.push('a-ende')
    })
    const b = reihe('fall-2', async () => {
      ablauf.push('b-start')
    })

    await b
    expect(ablauf).toEqual(['a-start', 'b-start'])

    erster.aufloesen()
    await a
    expect(ablauf).toEqual(['a-start', 'b-start', 'a-ende'])
  })

  it('blockiert nach einem Fehler die Warteschlange desselben Falls nicht', async () => {
    const reihe = erstelleFallWarteschlange()
    const ablauf: string[] = []

    const kaputt = reihe('fall-1', async () => {
      ablauf.push('kaputt')
      throw new Error('Netzwerk weg')
    })
    await expect(kaputt).rejects.toThrow('Netzwerk weg')

    const danach = reihe('fall-1', async () => {
      ablauf.push('danach')
      return 'ok'
    })
    await expect(danach).resolves.toBe('ok')
    expect(ablauf).toEqual(['kaputt', 'danach'])
  })

  it('startet einen bereits eingereihten Auftrag auch nach einem Fehler des Vorgängers', async () => {
    const reihe = erstelleFallWarteschlange()
    const ablauf: string[] = []
    const erster = steuerbar()

    const a = reihe('fall-1', async () => {
      ablauf.push('a')
      await erster.promise
    })
    // Wird eingereiht, WÄHREND der erste noch läuft - und muss trotz dessen Fehler starten.
    const b = reihe('fall-1', async () => {
      ablauf.push('b')
      return 'b-fertig'
    })

    erster.ablehnen(new Error('Timeout'))
    await expect(a).rejects.toThrow('Timeout')
    await expect(b).resolves.toBe('b-fertig')
    expect(ablauf).toEqual(['a', 'b'])
  })

  it('gibt dem Aufrufer den echten Fehler seines eigenen Auftrags zurück', async () => {
    const reihe = erstelleFallWarteschlange()
    const original = new Error('409 Konflikt')

    await expect(reihe('fall-1', () => Promise.reject(original))).rejects.toBe(original)
  })

  it('reicht den Rückgabewert des Auftrags durch', async () => {
    const reihe = erstelleFallWarteschlange()
    await expect(reihe('fall-1', async () => ({ status: 'entschieden' })))
      .resolves.toEqual({ status: 'entschieden' })
  })

  it('verkettet auch zwei Aufrufe im selben Tick korrekt', async () => {
    const reihe = erstelleFallWarteschlange()
    const ablauf: string[] = []

    // Kein await dazwischen: der zweite Aufruf muss den Eintrag des ersten synchron sehen.
    const a = reihe('fall-1', async () => { ablauf.push('a') })
    const b = reihe('fall-1', async () => { ablauf.push('b') })
    const c = reihe('fall-1', async () => { ablauf.push('c') })

    await Promise.all([a, b, c])
    expect(ablauf).toEqual(['a', 'b', 'c'])
  })
})

describe('Lost-Update-Szenario im Fokus-Modus', () => {
  it('verhindert, dass die schnellere zweite Antwort die erste überholt', async () => {
    const reihe = erstelleFallWarteschlange()
    const ablauf: string[] = []

    // A wäre parallel nach 50 ms fertig, B nach 5 ms - B würde A also überholen und
    // die neuere Entscheidung mit der älteren überschreiben.
    const a = reihe('fall-1', async () => {
      ablauf.push('A-start')
      await warte(50)
      ablauf.push('A-antwort')
    })
    const b = reihe('fall-1', async () => {
      ablauf.push('B-start')
      await warte(5)
      ablauf.push('B-antwort')
    })

    // Nach 20 ms wäre B bei paralleler Ausführung längst durch.
    await warte(20)
    expect(ablauf).toEqual(['A-start'])

    await Promise.all([a, b])
    expect(ablauf).toEqual(['A-start', 'A-antwort', 'B-start', 'B-antwort'])
  })

  it('hält bei einer schnellen Tastenfolge die Sendereihenfolge ein', async () => {
    const reihe = erstelleFallWarteschlange()
    const gesendet: number[] = []
    const verzoegerungen = [40, 5, 25, 1, 15]

    const alle = verzoegerungen.map((ms, i) =>
      reihe('fall-1', async () => {
        await warte(ms)
        gesendet.push(i)
      }),
    )

    await Promise.all(alle)
    expect(gesendet).toEqual([0, 1, 2, 3, 4])
  })
})
