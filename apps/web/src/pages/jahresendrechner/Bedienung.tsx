import { useEffect, useRef, useState } from 'react'
import { kategorien, zeit, type Kategorie, type JahresendPosition } from './modell'
import { euro, kategorieFarbe, kategorieText } from './hilfen'

export function Punkte({ kategorien: liste }: { kategorien: Kategorie[] }) {
  return <span className="dots">{liste.map(k => <span key={k} className="punkt" style={{ background: kategorieFarbe(k) }} title={kategorieText[k]} aria-label={kategorieText[k]} />)}</span>
}
export function Zahl({ label, wert, ändern, min = 0, disabled = false, gerundet = false, className }: {
  label: string; wert: number; ändern: (wert: number) => void; min?: number | null; disabled?: boolean; gerundet?: boolean; className?: string
}) {
  const [text, setText] = useState<string | null>(null)
  return <input type="number" className={className} aria-label={label} min={min ?? undefined} step="any"
    value={text ?? (gerundet ? Math.round(wert) : wert)} disabled={disabled}
    onFocus={() => setText(String(wert))} onBlur={() => setText(null)}
    onWheel={e => e.currentTarget.blur()}
    onChange={e => {
      const n = e.currentTarget.valueAsNumber
      setText(Number.isFinite(n) && min != null && n < min ? String(min) : e.currentTarget.value)
      ändern(Number.isFinite(n) ? (min == null ? n : Math.max(min, n)) : 0)
    }} />
}
export function Regler({ id, label, hilfe, wert, ändern, wirkung = '', aktiv, umschalten, negativ = false, max = 50000, schritt = 50 }: {
  id: string; label: string; hilfe: string; wert: number; ändern: (wert: number) => void
  negativ?: boolean; wirkung?: string; aktiv?: boolean; umschalten?: (an: boolean) => void; max?: number; schritt?: number
}) {
  const min = negativ ? (id.endsWith('Monat') ? -20000 : -100000) : 0
  return <div className={`rz${aktiv === false ? ' aus' : ''}`}>
    {umschalten ? <input type="checkbox" className="pan" aria-label={`${label} einrechnen`} title="Einrechnen an/aus" checked={aktiv} onChange={e => umschalten(e.target.checked)} />
      : <Punkte kategorien={kategorien[id] ?? []} />}
    <span className="n" title={hilfe} tabIndex={0}>{label}</span>
    <input type="range" aria-label={`${label} Regler`} min={min} max={Math.max(max, wert)} step={schritt}
      value={Math.max(min, wert)} onChange={e => ändern(Number(e.target.value))} />
    <Zahl min={negativ ? null : 0} label={`${label} Betrag`} wert={wert} ändern={ändern} gerundet />
    <span className="w">{wirkung}</span>
  </div>
}
export function Schalter({ id, label, hilfe, wert, ändern, wirkung }: {
  id: string; label: string; hilfe: string; wert: boolean; ändern: (an: boolean) => void; wirkung: string
}) {
  return <div className="rz">
    <Punkte kategorien={kategorien[id] ?? []} /><span className="n" title={hilfe} tabIndex={0}>{label}</span>
    <span className="voll"><span className="seg" role="group" aria-label={label}>
      <button type="button" aria-pressed={wert} onClick={() => ändern(true)}>ja</button>
      <button type="button" aria-pressed={!wert} onClick={() => ändern(false)}>nein</button>
    </span></span><span className="w">{wirkung}</span>
  </div>
}
const ARTEN = [
  ['ware', 'Material', 'Betriebsausgabe beim Bezahlen; das Material bleibt als Lager (Wert zum Einkaufspreis, ohne Marge).'],
  ['ausgabe', 'Ausgabe', 'Betriebsausgabe, die verbraucht wird (Dienstleistung, Abo, Reparatur).'],
  ['vorsorge', 'Vorsorge', 'Sonderausgabe (Kranken-, Pflege-, Rentenbeitrag).'],
  ['privat', 'Privat', 'Keine Steuerwirkung.'],
] as const
export function Positionen({ positionen, ändern, wirkung, jahr }: {
  positionen: JahresendPosition[]; ändern: (p: JahresendPosition[]) => void; wirkung: { id: string; steuer: number }[]; jahr: number
}) {
  const block = useRef<HTMLDivElement>(null)
  const neuerName = useRef<string | null>(null)
  useEffect(() => {
    if (!neuerName.current) return
    const name = Array.from(block.current?.querySelectorAll<HTMLInputElement>('.pname') ?? []).find(el => el.dataset.id === neuerName.current)
    if (name) { name.focus(); name.select(); neuerName.current = null }
  }, [positionen])
  const setze = (id: string, patch: Partial<JahresendPosition>) => ändern(positionen.map(p => p.id === id ? { ...p, ...patch } : p))
  return <div className="postenblock" ref={block} aria-label="Positionen">
    {positionen.map((p, i) => {
      const steuer = wirkung.find(w => w.id === p.id)?.steuer ?? 0
      const wann = zeit(p)
      const text = wann === 'jetzt' ? (steuer < -0.5 ? `Steuer ${euro(steuer)}` : 'ohne Steuerwirkung')
        : wann === 'folgejahr' ? (!p.an ? 'Pflicht: Januar' : p.art === 'privat' ? 'Januar' : `Abzug ${jahr + 1}`) : 'nicht eingerechnet'
      return <div className={`rz pz${p.pflicht ? ' pflicht' : ''}${p.an ? '' : ' aus'}`} key={p.id}>
        <input type="checkbox" className="pan" aria-label={`Position ${i + 1} einrechnen`} title="Einrechnen an/aus" checked={p.an} onChange={e => setze(p.id, { an: e.target.checked })} />
        <input type="text" className="pname" data-id={p.id} aria-label={`Position ${i + 1} Name`} placeholder="Bezeichnung" value={p.name} onChange={e => setze(p.id, { name: e.target.value })} />
        <Zahl className="pbetrag" label={`Position ${i + 1} Betrag`} wert={p.betrag} ändern={betrag => setze(p.id, { betrag })} gerundet />
        <select aria-label={`Position ${i + 1} Art`} title={ARTEN.find(([art]) => art === p.art)?.[2]} value={p.art} onChange={e => setze(p.id, { art: e.target.value as JahresendPosition['art'] })}>
          {ARTEN.map(([art, name, titel]) => <option key={art} value={art} title={titel}>{name}</option>)}
        </select>
        <label className="pfl" title="Pflichtzahlung (Rechnung liegt vor, Beitrag festgesetzt): kann nicht entfallen, abgewählt wird sie wie Januar gerechnet">
          <input type="checkbox" aria-label={`Position ${i + 1} Pflicht`} checked={p.pflicht} onChange={e => setze(p.id, { pflicht: e.target.checked })} />Pflicht
        </label>
        <span className="seg" role="group" aria-label={`Position ${i + 1} Zeitpunkt`}>
          <button type="button" aria-pressed={p.wann === 'jetzt'} onClick={() => setze(p.id, { wann: 'jetzt' })}>Dez.</button>
          <button type="button" aria-pressed={p.wann === 'folgejahr'} onClick={() => setze(p.id, { wann: 'folgejahr' })}>{jahr + 1}</button>
        </span>
        <span className="w">{text}</span>
        <button type="button" className="px" aria-label={`Position ${i + 1} entfernen`} title="Position entfernen" onClick={() => ändern(positionen.filter(pos => pos.id !== p.id))}>×</button>
      </div>
    })}
    <div className="pneu"><span>Zahlung oder Kauf, den du noch planst</span><button type="button" className="neu-knopf" disabled={positionen.length >= 200} onClick={() => {
      const id = crypto.randomUUID()
      neuerName.current = id
      ändern([...positionen, { id, name: 'Neue Position', betrag: 1000, art: 'ausgabe', pflicht: false, an: true, wann: 'jetzt' }])
    }}>+ Position hinzufügen</button></div>
  </div>
}
