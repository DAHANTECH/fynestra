import { kategorien, positionKategorien, zeit, type Kategorie, type JahresendPosition } from './modell'
import { euro, kategorieFarbe, kategorieText } from './hilfen'

export function Punkte({ kategorien: liste }: { kategorien: Kategorie[] }) {
  return <span className="je-punkte">{liste.map(k => <span key={k} className="je-punkt" style={{ background: kategorieFarbe(k) }} title={kategorieText[k]} aria-label={kategorieText[k]} />)}</span>
}
export function Zahl({ label, wert, ändern, min = 0, disabled = false }: {
  label: string; wert: number; ändern: (wert: number) => void; min?: number | null; disabled?: boolean
}) {
  return <input type="number" aria-label={label} min={min ?? undefined} step="any" value={wert} disabled={disabled}
    onChange={e => { const n = e.currentTarget.valueAsNumber; ändern(Number.isFinite(n) ? (min == null ? n : Math.max(min, n)) : 0) }} />
}
export function Regler({ id, label, hilfe, wert, ändern, wirkung, monatlich = false, aktiv, umschalten, negativ = false }: {
  id: string; label: string; hilfe: string; wert: number; ändern: (wert: number) => void
  negativ?: boolean; wirkung: number; monatlich?: boolean; aktiv?: boolean; umschalten?: (an: boolean) => void
}) {
  return <div className="je-regler">
    <div className="je-reglername" title={hilfe}>
      {umschalten && <input type="checkbox" aria-label={`${label} einrechnen`} checked={aktiv} onChange={e => umschalten(e.target.checked)} />}
      <Punkte kategorien={kategorien[id] ?? []} /><span>{label}{monatlich ? ' / Monat' : ''}</span>
    </div>
    <input type="range" aria-label={`${label} Regler`} min={negativ ? Math.min(monatlich ? -10000 : -50000, wert) : 0} max={Math.max(monatlich ? 10000 : 50000, wert)} step={50}
      value={wert} disabled={aktiv === false} onChange={e => ändern(Number(e.target.value))} />
    <Zahl min={negativ ? null : 0} label={`${label} Betrag`} wert={wert} ändern={ändern} disabled={aktiv === false} />
    <span className="je-wirkung" title="Änderung der berechneten Steuer gegenüber einem Wert von null">Steuer {euro(wirkung)}</span>
  </div>
}
export function Positionen({ positionen, ändern, wirkung }: {
  positionen: JahresendPosition[]; ändern: (p: JahresendPosition[]) => void; wirkung: { id: string; steuer: number }[]
}) {
  const setze = (id: string, patch: Partial<JahresendPosition>) => ändern(positionen.map(p => p.id === id ? { ...p, ...patch } : p))
  return <section>
    <h2>Positionen</h2>
    {positionen.map((p, i) => <div className="je-position" key={p.id}>
      <input type="checkbox" aria-label={`Position ${i + 1} einrechnen`} checked={p.an} onChange={e => setze(p.id, { an: e.target.checked })} />
      <input aria-label={`Position ${i + 1} Name`} placeholder="Bezeichnung" value={p.name} onChange={e => setze(p.id, { name: e.target.value })} />
      <Zahl label={`Position ${i + 1} Betrag`} wert={p.betrag} ändern={betrag => setze(p.id, { betrag })} />
      <select aria-label={`Position ${i + 1} Art`} value={p.art} onChange={e => setze(p.id, { art: e.target.value as JahresendPosition['art'] })}>
        <option value="ware">Ware</option><option value="ausgabe">Ausgabe</option><option value="vorsorge">Kranken-/Pflegeversicherung</option><option value="privat">Privat</option>
      </select>
      <label><input type="checkbox" checked={p.pflicht} onChange={e => setze(p.id, { pflicht: e.target.checked })} /> Pflicht</label>
      <select aria-label={`Position ${i + 1} Zeitpunkt`} value={zeit(p) === 'folgejahr' ? 'folgejahr' : p.wann}
        disabled={p.pflicht && !p.an} onChange={e => setze(p.id, { wann: e.target.value as JahresendPosition['wann'] })}>
        <option value="jetzt">Dieses Jahr</option><option value="folgejahr">Folgejahr (Januar)</option>
      </select>
      <span className="je-positionwirkung"><Punkte kategorien={positionKategorien[p.art]} />
        {p.pflicht && !p.an ? 'Pflicht: Folgejahr' : zeit(p) === 'entfällt' ? 'Nicht eingerechnet' : `Steuer ${euro(wirkung.find(w => w.id === p.id)?.steuer ?? 0)}`}
      </span>
      <button type="button" aria-label={`Position ${i + 1} löschen`} onClick={() => ändern(positionen.filter(pos => pos.id !== p.id))}>×</button>
    </div>)}
    <button type="button" disabled={positionen.length >= 200} onClick={() => ändern([...positionen, {
      id: crypto.randomUUID(), name: '', betrag: 0, art: 'ausgabe', pflicht: false, an: true, wann: 'jetzt',
    }])}>Position hinzufügen</button>
  </section>
}
