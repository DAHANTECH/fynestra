import { readFileSync } from 'node:fs'
import { createContext, runInContext } from 'node:vm'
import { describe, expect, it, vi } from 'vitest'

const html = readFileSync(new URL('../../../public/tools/finanz-cockpit-beispiel/_Geschaeftsverlauf_Standalone.html', import.meta.url), 'utf8')
const script = html.match(/<script>([\s\S]*?)<\/script>/)![1]

// Ausführung der Nachrichten- und SVG-Logik ohne Browser oder Layoutsimulation.
function widget() {
  const nodes = new Map<string, ReturnType<typeof element>>()
  function element() {
    const classes = new Set<string>()
    return {
      innerHTML: '', textContent: '', disabled: false, title: '', offsetWidth: 180, offsetHeight: 60,
      style: { opacity: '', left: '', top: '', color: '', setProperty: vi.fn() },
      classList: {
        add: (name: string) => classes.add(name),
        toggle: (name: string, on: boolean) => on ? classes.add(name) : classes.delete(name),
      },
      setAttribute: vi.fn(), addEventListener: vi.fn(),
      replaceChildren() { this.innerHTML = '' },
      getBoundingClientRect: () => ({ width: 800, height: 440, left: 0, top: 0 }),
    }
  }
  for (const match of html.matchAll(/id="([^"]+)"/g)) nodes.set(match[1], element())
  const root = element()
  const listeners: Record<string, (event: unknown) => void> = {}
  const parent = { postMessage: vi.fn() }
  const origin = 'https://app.example.test'
  const context = createContext({
    document: { getElementById: (id: string) => nodes.get(id), querySelector: () => root, body: element(), documentElement: root },
    parent, location: { origin, hash: '#embed' },
    CSS: { supports: (_: string, value: string) => value.startsWith('#') },
    addEventListener: (name: string, callback: (event: unknown) => void) => { listeners[name] = callback },
  })
  runInContext('window = globalThis', context)
  runInContext(script, context)
  return {
    node: (id: string) => nodes.get(id)!, root, parent, origin,
    run: (code: string) => runInContext(code, context),
    send: (data: unknown, source: unknown = parent, eventOrigin = origin) => listeners.message({ data, source, origin: eventOrigin }),
  }
}
const daten = {
  years: [2024, 2025, 2026],
  jahre: {
    2024: { ein: 120, aus: 160, gewinn: -40, steuer: null, teiljahr_bis: null },
    2026: { ein: 240, aus: 90, gewinn: 150, steuer: 30, teiljahr_bis: 2 },
  },
  monate: { 2026: { ein: [0, 40], aus: [10, 5] } },
}

describe('Geschäftsverlauf-Widget', () => {
  it('startet leer und lehnt fremde Absender sowie fremde Origins ab', () => {
    const w = widget()
    expect(w.node('chart').innerHTML).toContain('Noch keine Daten')
    w.send({ cwData: daten }, {}, w.origin)
    w.send({ cwData: daten }, w.parent, 'https://fremd.example.test')
    expect(w.run('YEARS')).toEqual([])
    expect(w.node('chart').innerHTML).not.toContain('<circle')
  })

  it('zeichnet empfangene Monatsdaten einschließlich Null und negativem Kontofluss', () => {
    const w = widget()
    w.send({ cwData: daten, cwYear: 2026 })
    expect(w.run('CT.ein')).toEqual([0, 40])
    expect(w.run('CT.line')).toEqual([-10, 35])
    expect(w.node('chart').innerHTML).toContain('<polyline')
    expect(w.node('chart').innerHTML).not.toMatch(/NaN|Infinity|undefined/)
    expect(w.node('note').textContent).toContain('Teiljahr bis Februar')
    expect(w.node('nettoChk').disabled).toBe(true)
    w.run('toggleType()')
    expect(w.node('chart').innerHTML).toContain('<rect')
    w.run("setMode('quartale')")
    expect(w.run('CT.ein')).toEqual([40])
    expect(w.run('CT.aus')).toEqual([15])
  })

  it('verbindet fehlende Jahre nicht und setzt fehlende Steuerbeträge nicht auf Null', () => {
    const w = widget()
    w.send({ cwData: daten, cwYear: 2026 })
    w.run("setMode('jahre')")
    expect(w.run('CT.line')).toEqual([-40, null, 150])
    expect(w.node('chart').innerHTML).not.toContain('<polyline')
    w.run("setSteuer('nach')")
    expect(w.run('CT.line')).toEqual([null, null, 120])
    expect(w.node('chart').innerHTML).not.toMatch(/NaN|undefined/)
  })

  it('aktualisiert Daten und Auswahl, leert alte Tooltips und erhält die Serienauswahl', () => {
    const w = widget()
    w.send({ cwData: daten, cwYear: 2026 })
    w.run("toggleSeries('aus')")
    expect(w.run('st.show.aus')).toBe(false)
    w.node('tip').style.opacity = '1'
    w.send({ cwYear: 2025 })
    expect(w.node('chart').innerHTML).toContain('Keine Bankdaten für dieses Jahr')
    expect(w.node('tip').style.opacity).toBe('0')
    expect(w.run('CT')).toBeNull()
    w.send({ cwData: { years: [], jahre: {}, monate: {} } })
    expect(w.node('chart').innerHTML).not.toContain('<circle')
    expect(w.run('st.show.aus')).toBe(false)
  })

  it('behandelt Lücken in Quartalen als fehlend und verwirft ungültige Datenwerte', () => {
    const w = widget()
    w.send({ cwData: { years: [2026, '<svg onload=alert(1)>'], jahre: {}, monate: { 2026: { ein: [1, null, 3], aus: [0, 1, 'falsch'] } } }, cwYear: 2026 })
    expect(w.run('YEARS')).toEqual([2026])
    expect(w.run('CT.aus')).toEqual([0, 1, null])
    w.run("setMode('quartale')")
    expect(w.node('chart').innerHTML).not.toContain('<circle')
    expect(w.node('chart').innerHTML).not.toMatch(/NaN|undefined|onload/)
  })

  it('wendet gültige Theme-Farben an und adressiert Rücknachrichten ausschließlich an die eigene Origin', () => {
    const w = widget()
    w.send({ cwData: daten, cwYear: 2026, cwTheme: { text: '#123456', chartGrid: '#abcdef', bg: 'ungültig' } })
    expect(w.root.style.setProperty).toHaveBeenCalledWith('--text', '#123456')
    expect(w.root.style.setProperty).toHaveBeenCalledWith('--chart-grid', '#abcdef')
    expect(w.root.style.setProperty).not.toHaveBeenCalledWith('--bg', 'ungültig')
    w.run('stepYear(-1); fsOpen()')
    expect(w.parent.postMessage).toHaveBeenCalledWith({ cwYearFromModule: 2025 }, w.origin)
    expect(w.parent.postMessage).toHaveBeenCalledWith({ cwFullscreen: true }, w.origin)
    expect(w.parent.postMessage.mock.calls.every(([, target]) => target === w.origin)).toBe(true)
  })
})
