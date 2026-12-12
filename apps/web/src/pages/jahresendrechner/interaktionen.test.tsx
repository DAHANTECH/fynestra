import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import type { ReactElement } from 'react'
import Jahresendrechner from './index'
import { Diagramm } from './Diagramm'
import { Regler, Zahl } from './Bedienung'
import { euro, grundwerte } from './hilfen'

const test = vi.hoisted(() => ({
  slots: [] as unknown[], index: 0, demo: false,
  plan: {} as ReturnType<typeof grundwerte>,
  put: vi.fn(), refetch: vi.fn(),
}))
// Hook-Zustände ohne DOM halten; die echten Komponenten und Ereignisfunktionen ausführen.
vi.mock('react', async original => ({
  ...await original<typeof import('react')>(),
  useState: (initial: unknown) => {
    const i = test.index++
    if (!(i in test.slots)) test.slots[i] = typeof initial === 'function' ? initial() : initial
    return [test.slots[i], (wert: unknown) => {
      test.slots[i] = typeof wert === 'function' ? wert(test.slots[i]) : wert
    }]
  },
  useRef: (initial: unknown) => {
    const i = test.index++
    return test.slots[i] ??= { current: initial }
  },
  useMemo: (fn: () => unknown) => {
    const i = test.index++
    return test.slots[i] ??= fn()
  },
  useEffect: () => {},
  useId: () => 'test',
}))
vi.mock('@/app/layout/AppShell', () => ({ useSidebarControl: () => ({ setCollapsed: vi.fn() }) }))
vi.mock('@/app/store/appStore', () => ({ useAppStore: () => 2026 }))
vi.mock('@/lib/api/client', () => ({ get isDemo() { return test.demo } }))
vi.mock('@/lib/api/jahresendrechner', () => ({
  useJahresendPlan: () => ({ data: test.plan, isPending: false, isError: false, refetch: test.refetch }),
  useJahresendIst: () => ({ isPending: false, isError: false }),
  useSpeichereJahresendPlan: () => ({ mutateAsync: test.put }),
}))

type Element = ReactElement<Record<string, any>>
function elemente(element: unknown): Element[] {
  if (Array.isArray(element)) return element.flatMap(elemente)
  if (!element || typeof element !== 'object' || !('props' in element)) return []
  const e = element as Element
  return [e, ...elemente(e.props.children)]
}
let wurzel: Element
function ansicht() {
  test.index = 0
  wurzel = Jahresendrechner() as Element
  return (wurzel.type as (props: unknown) => Element)(wurzel.props)
}
function puffer(wert: number) {
  const regler = elemente(ansicht()).find(e => e.props.id === 'puffer')!
  regler.props.ändern(wert)
}
beforeEach(() => {
  vi.useFakeTimers()
  test.slots = []; test.index = 0; test.demo = false
  test.plan = { ...grundwerte(2026), revision: 3 }
  test.put.mockReset()
  test.refetch.mockReset()
})
afterEach(() => vi.useRealTimers())

it('setzt die Revision erst beim seriellen Absenden und übernimmt jede Serverrevision', async () => {
  let fertig!: (plan: typeof test.plan) => void
  test.put.mockImplementationOnce(() => new Promise(resolve => { fertig = resolve }))
    .mockImplementationOnce(async plan => ({ ...plan, revision: 5 }))
  puffer(100)
  await vi.advanceTimersByTimeAsync(800)
  puffer(200)
  await vi.advanceTimersByTimeAsync(800)
  expect(test.put).toHaveBeenCalledTimes(1)
  expect(test.put.mock.calls[0][0]).toMatchObject({ puffer: 100, revision: 3 })
  fertig({ ...test.plan, revision: 4 })
  await vi.advanceTimersByTimeAsync(0)
  expect(test.put.mock.calls[1][0]).toMatchObject({ puffer: 200, revision: 4 })
  puffer(300)
  test.put.mockImplementationOnce(async plan => ({ ...plan, revision: 6 }))
  await vi.advanceTimersByTimeAsync(800)
  expect(test.put.mock.calls[2][0].revision).toBe(5)
})

it('speichert beim Ansehen, Hover und Umschalten der Diagrammlinien nichts', async () => {
  const baum = ansicht()
  const diagramm = elemente(baum).find(e => e.type === Diagramm)!
  const ende = test.index
  const zeichnen = () => {
    test.index = ende
    return Diagramm(diagramm.props as Parameters<typeof Diagramm>[0])
  }
  let teile = elemente(zeichnen())
  const svg = teile.find(e => e.type === 'svg')!
  svg.props.onPointerMove({ clientX: 100, currentTarget: { getBoundingClientRect: () => ({ left: 0, width: 720 }) } })
  svg.props.onPointerLeave()
  teile.find(e => e.props.className === 'chip')!.props.onClick()
  teile = elemente(zeichnen())
  expect(teile.find(e => e.props.className === 'chip')!.props['aria-pressed']).toBe(false)
  teile.find(e => e.props.className === 'chip')!.props.onClick()
  await vi.runAllTimersAsync()
  expect(test.put).not.toHaveBeenCalled()
})

it('stoppt bei Konflikt und baut nach Neuladen mit Serverplan und neuer Revision auf', async () => {
  test.put.mockRejectedValueOnce({ status: 409 })
  puffer(100)
  await vi.advanceTimersByTimeAsync(800)
  puffer(200)
  await vi.advanceTimersByTimeAsync(800)
  expect(test.put).toHaveBeenCalledTimes(1)
  const baum = ansicht()
  expect(elemente(baum).find(e => e.props.role === 'status')!.props.children)
    .toBe('In einem anderen Tab geändert: bitte neu laden')
  const vorher = wurzel.key
  test.refetch.mockImplementation(async () => {
    test.plan = { ...grundwerte(2026), puffer: 900, revision: 8 }
    return { data: test.plan, isError: false }
  })
  // Der Button ruft denselben asynchronen Reload-Handler auf.
  const neuLaden = elemente(baum).find(e => e.props.children === 'Neu laden')!
  neuLaden.props.onClick()
  await vi.advanceTimersByTimeAsync(0)
  test.index = 0
  const neu = Jahresendrechner() as Element
  expect(neu.key).not.toBe(vorher)
  expect(test.refetch).toHaveBeenCalledTimes(1)
  // React verwirft bei geändertem Key die Hook-Zustände der Arbeitsfläche.
  test.slots = test.slots.slice(0, 1)
  const geladen = ansicht()
  expect(elemente(geladen).find(e => e.props.id === 'puffer')!.props.wert).toBe(900)
  test.put.mockResolvedValueOnce({ ...test.plan, revision: 9 })
  puffer(1000)
  await vi.advanceTimersByTimeAsync(800)
  expect(test.put.mock.calls[1][0]).toMatchObject({ puffer: 1000, revision: 8 })
})

it('speichert auch nach Änderungen im Demo-Modus nie', async () => {
  test.demo = true
  puffer(100)
  await vi.runAllTimersAsync()
  expect(test.put).not.toHaveBeenCalled()
})


it.each([false, true])('erhält ältere Vergleiche beim Speichern mit Revisionsfluss (Altlast: %s)', async altlast => {
  const vergleich = { ...grundwerte(2026), material: 2000, materialAktiv: false }
  test.plan.vergleich = altlast ? { ...vergleich, ...{ revision: 1 } } : vergleich
  test.put.mockImplementation(async plan => {
    if ('revision' in plan.vergleich) throw new Error('Revision im Vergleich ist unzulässig')
    return { ...plan, revision: plan.revision + 1 }
  })
  for (const wert of [100, 200]) {
    puffer(wert)
    await vi.advanceTimersByTimeAsync(800)
    expect(elemente(ansicht()).find(e => e.props.role === 'status')!.props.children).toBe('gespeichert')
  }
  expect(test.put).toHaveBeenCalledTimes(2)
  expect(test.put.mock.calls.map(([plan]) => plan.revision)).toEqual([3, 4])
  for (const [plan] of test.put.mock.calls) {
    expect(plan.vergleich).toEqual(vergleich)
    expect(plan.vergleich).not.toHaveProperty('revision')
  }
})

it('entfernt beim Mausrad den Fokus ohne Wertänderung oder Speichern', async () => {
  const regler = elemente(ansicht()).find(e => e.props.id === 'puffer')!
  const feld = Zahl({ label: 'Puffer', wert: regler.props.wert, ändern: regler.props.ändern })
  feld.props.onFocus()
  const blur = vi.fn(() => feld.props.onBlur())
  feld.props.onWheel({ currentTarget: { blur } })
  await vi.runAllTimersAsync()
  expect(blur).toHaveBeenCalledTimes(1)
  expect(test.put).not.toHaveBeenCalled()
  expect(elemente(ansicht()).find(e => e.props.id === 'puffer')!.props.wert).toBe(0)
})

it('zeigt beim Tippen sofort den auf min geklemmten Wert', () => {
  const ändern = vi.fn()
  const zeichnen = () => { test.index = 0; return Zahl({ label: 'Betrag', wert: 100, ändern, min: 10 }) }
  zeichnen().props.onChange({ currentTarget: { value: '-5', valueAsNumber: -5 } })
  expect(ändern).toHaveBeenLastCalledWith(10)
  expect(zeichnen().props.value).toBe('10')
})

it.each([
  ['ueberschussPlanMonat', -20000], ['gewinnOhneEntscheidungen', -100000],
])('begrenzt den negativen Regler %s fest und erhält tiefere Zahlwerte', (id, min) => {
  const ändern = vi.fn(), wert = min - 1000
  const teile = elemente(Regler({ id, label: 'Betrag', hilfe: '', wert, ändern, negativ: true }))
  const regler = teile.find(e => e.props.type === 'range')!
  expect(regler.props.min).toBe(min)
  expect(regler.props.value).toBe(min)
  const zahl = teile.find(e => e.type === Zahl)!
  expect(zahl.props.wert).toBe(wert)
  const feld = Zahl(zahl.props as Parameters<typeof Zahl>[0])
  feld.props.onChange({ currentTarget: { value: String(wert - 1000), valueAsNumber: wert - 1000 } })
  expect(ändern).toHaveBeenLastCalledWith(wert - 1000)
})

it('zeigt Steuerwirkungen nur unter minus einem halben Euro und nennt bei Monatslizenz das Folgejahr', () => {
  test.plan = { ...test.plan, gewinnOhneEntscheidungen: 80000, hebesatz: 400, ueberschussPlanMonat: 10000 }
  let teile = elemente(ansicht())
  for (const e of teile.filter(e => e.type === Regler)) expect(e.props.wirkung).toBe('')
  teile.find(e => e.props.id === 'lizenzMonat')!.props.ändern(1000)
  teile = elemente(ansicht())
  expect(teile.find(e => e.props.id === 'lizenzMonat')!.props.wirkung).toMatch(/^Steuer 2027 −/)
  teile.find(e => e.props.id === 'material')!.props.ändern(1000)
  teile = elemente(ansicht())
  expect(teile.find(e => e.props.id === 'material')!.props.wirkung).toMatch(/^Steuer −/)
})

it('zeigt Monatswerte als Tooltip und lässt nur den Speicherstatus als Status stehen', () => {
  const baum = ansicht(), ende = test.index
  const diagramm = elemente(baum).find(e => e.type === Diagramm)!
  const zeichnen = () => { test.index = ende; return Diagramm(diagramm.props as Parameters<typeof Diagramm>[0]) }
  const svg = elemente(zeichnen()).find(e => e.props.role === 'application')!
  expect(svg.props['aria-label']).toContain('Kontoverlauf 2027')
  svg.props.onKeyDown({ key: 'ArrowRight', preventDefault: vi.fn() })
  const teile = elemente(zeichnen())
  expect(teile.filter(e => e.props.role === 'tooltip')).toHaveLength(1)
  expect(teile.filter(e => e.props.role === 'status')).toHaveLength(0)
  expect(elemente(baum).filter(e => e.props.role === 'status')).toHaveLength(1)
})

it('zeigt im Monatsfluss zwölf Einnahmen und Abzüge sowie übrig im Tooltip, ohne zu speichern', async () => {
  test.plan = { ...test.plan, ueberschussPlanMonat: 10000, entnahmeMonat: 2000 }
  const baum = ansicht(), ende = test.index
  const diagramm = elemente(baum).find(e => e.type === Diagramm)!
  const zeichnen = () => { test.index = ende; return Diagramm(diagramm.props as Parameters<typeof Diagramm>[0]) }
  const konto = elemente(zeichnen()).find(e => e.type === 'svg')!
  elemente(zeichnen()).find(e => e.props.children === 'Monatsfluss')!.props.onClick()
  let teile = elemente(zeichnen())
  const svg = teile.find(e => e.props.role === 'application')!
  expect(svg.props['aria-label']).toBe('Geld je Monat 2027; Pfeiltasten zeigen die Monatswerte')
  expect(teile.filter(e => e.type === 'rect' && e.props.fill === 'var(--je-gespart)')).toHaveLength(12)
  expect(teile.filter(e => e.type === 'rect' && e.props.fill === 'var(--je-risiko)')).toHaveLength(12)
  expect(teile.filter(e => e.props.className === 'chip')).toHaveLength(3)
  svg.props.onKeyDown({ key: 'ArrowRight', preventDefault: vi.fn() })
  teile = elemente(zeichnen())
  const tooltip = teile.find(e => e.props.role === 'tooltip')!
  expect(elemente(tooltip).some(e => e.type === 'b' && e.props.children === 'übrig')).toBe(true)
  expect(elemente(tooltip).find(e => e.props.className === 'tk')!.props.children).toEqual(['Jan', ' ', 2027])
  const plan = (diagramm.props as Parameters<typeof Diagramm>[0]).reihen.find(r => r.id === 'plan')!.verlauf!.monat
  for (let i = 0; i < 11; i++) svg.props.onKeyDown({ key: 'ArrowRight', preventDefault: vi.fn() })
  teile = elemente(zeichnen())
  const dez = elemente(teile.find(e => e.props.role === 'tooltip')!)
  expect(dez.find(e => e.props.className === 'tk')!.props.children).toEqual(['Dez', ' ', 2027])
  const b = dez.filter(e => e.type === 'b').map(e => e.props.children)
  expect(b[1]).toEqual([plan[11].rein - plan[11].aus >= 0 ? '+' : '', euro(plan[11].rein - plan[11].aus)])
  expect(dez.filter(e => e.props.className === 'z').length).toBe(plan[11].teile.length + 2)
  const balken = teile.filter(e => e.type === 'rect' && e.props.fill === 'var(--je-risiko)')
  expect(balken.every(e => e.props.height >= 0)).toBe(true)
  elemente(zeichnen()).find(e => e.props.children === 'Kontostand')!.props.onClick()
  expect(elemente(zeichnen()).find(e => e.type === 'svg')!.props['aria-label']).toBe(konto.props['aria-label'])
  await vi.runAllTimersAsync()
  expect(test.put).not.toHaveBeenCalled()
})

it('wählt im Monatsfluss ein Szenario, begrenzt auf Januar und fällt ohne Vergleich auf den Plan zurück', () => {
  test.plan = { ...test.plan, ueberschussPlanMonat: 10000, entnahmeMonat: 2000, vergleich: grundwerte(2026) }
  const baum = ansicht(), ende = test.index
  const diagramm = elemente(baum).find(e => e.type === Diagramm)!
  let props = diagramm.props as Parameters<typeof Diagramm>[0]
  const zeichnen = () => { test.index = ende; return Diagramm(props) }
  elemente(zeichnen()).find(e => e.props.children === 'Monatsfluss')!.props.onClick()
  elemente(zeichnen()).find(e => e.props.className === 'chip' && e.key === 'notfall')!.props.onClick()
  let teile = elemente(zeichnen())
  expect(teile.filter(e => e.props.className === 'chip' && e.props['aria-pressed']).map(e => e.key)).toEqual(['notfall'])
  teile.find(e => e.type === 'svg')!.props.onKeyDown({ key: 'ArrowLeft', preventDefault: vi.fn() })
  teile = elemente(zeichnen())
  const tooltip = teile.find(e => e.props.role === 'tooltip')!
  expect(elemente(tooltip).find(e => e.props.className === 'tk')!.props.children).toEqual(['Jan', ' ', 2027])
  expect(elemente(tooltip).find(e => e.props.className === 'z' && e.props.style)?.props.style.color).toBe('var(--je-risiko)')
  teile.find(e => e.props.className === 'chip' && e.key === 'vergleich')!.props.onClick()
  props = { ...props, reihen: props.reihen.filter(r => r.id !== 'vergleich') }
  teile = elemente(zeichnen())
  expect(teile.filter(e => e.props.className === 'chip' && e.props['aria-pressed']).map(e => e.key)).toEqual(['plan'])
  const svg = teile.find(e => e.type === 'svg')!
  svg.props.onKeyDown({ key: 'Escape', preventDefault: vi.fn() })
  expect(elemente(zeichnen()).some(e => e.props.role === 'tooltip')).toBe(false)
  elemente(zeichnen()).find(e => e.type === 'svg')!.props.onPointerMove({ clientX: 46, currentTarget: { getBoundingClientRect: () => ({ left: 0, width: 720 }) } })
  expect(elemente(zeichnen()).find(e => e.props.className === 'tk')!.props.children).toEqual(['Jan', ' ', 2027])
})
