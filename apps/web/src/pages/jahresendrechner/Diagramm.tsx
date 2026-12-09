import { useEffect, useRef, useState } from 'react'
import { MONATE } from './modell'
import { endBeschriftungen, euro, linienpunkte, skalierung, type Linie } from './hilfen'

export function Diagramm({ reihen, jahr }: { reihen: Linie[]; jahr: number }) {
  const container = useRef<HTMLDivElement>(null)
  const [breite, setBreite] = useState(980)
  useEffect(() => {
    if (!container.current) return
    const observer = new ResizeObserver(([entry]) => setBreite(Math.max(280, entry.contentRect.width)))
    observer.observe(container.current)
    return () => observer.disconnect()
  }, [])
  const [sichtbar, setSichtbar] = useState(['plan', 'ruhig', 'notfall', 'vergleich'])
  const [monat, setMonat] = useState<number | null>(null)
  const [fest, setFest] = useState(false)
  const sichtbarReihen = reihen.filter(r => sichtbar.includes(r.id))
  const { x, y, min, max } = skalierung(sichtbarReihen.map(r => r.werte), breite)
  const beschriftungen = endBeschriftungen(sichtbarReihen, y)
  const monatBei = (event: React.PointerEvent<SVGSVGElement> | React.MouseEvent<SVGSVGElement>) => {
    const rect = event.currentTarget.getBoundingClientRect()
    return Math.max(0, Math.min(12, Math.round(((event.clientX - rect.left) / rect.width * breite - x(0)) / (x(1) - x(0)))))
  }
  return <section aria-label="Liquidität Folgejahr" className="je-diagramm">
    <h2>Liquidität Folgejahr {jahr + 1}</h2>
    <div className="je-chips" aria-label="Sichtbare Linien">
      {reihen.map(r => <button key={r.id} type="button" aria-pressed={sichtbar.includes(r.id)}
        onClick={() => setSichtbar(alt => alt.includes(r.id) ? alt.filter(id => id !== r.id) : [...alt, r.id])}>
        <span style={{ borderTop: `2px ${r.strich ? 'dashed' : 'solid'} ${r.farbe}`, width: 14 }} />{r.name}
      </button>)}
    </div>
    <div className="je-chart" ref={container}>
      <svg viewBox={`0 0 ${breite} 278`} preserveAspectRatio="none" role="img" tabIndex={0} aria-label="Monatlicher Kontoverlauf. Pfeiltasten zeigen Monatsdetails, Escape schließt sie."
        onPointerMove={e => { if (!fest) setMonat(monatBei(e)) }}
        onPointerLeave={() => { if (!fest) setMonat(null) }}
        onClick={e => { setMonat(monatBei(e)); setFest(!fest || monat !== monatBei(e)) }}
        onKeyDown={e => {
          if (e.key === 'Escape') { setMonat(null); setFest(false) }
          if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
            e.preventDefault(); setFest(true)
            setMonat(m => Math.max(0, Math.min(12, (m ?? 0) + (e.key === 'ArrowRight' ? 1 : -1))))
          }
        }}>
        {[min, (min + max) / 2, max].map(v => <g key={v}>
          <line x1={x(0)} x2={x(12)} y1={y(v)} y2={y(v)} stroke="var(--color-border)" />
          <text x={x(0) - 7} y={y(v) + 4} textAnchor="end">{new Intl.NumberFormat('de-DE', { notation: 'compact' }).format(v)} €</text>
        </g>)}
        <line x1={x(0)} x2={x(12)} y1={y(0)} y2={y(0)} stroke="var(--color-text-muted)" />
        <text x={x(0) - 7} y={y(0) + 4} textAnchor="end">0 €</text>
        {['Dez', ...MONATE].map((m, i) => breite >= 600 || i % 3 === 0 ? <text key={i} x={x(i)} y={270} textAnchor="middle">{m}</text> : null)}
        {monat !== null && <line x1={x(monat)} x2={x(monat)} y1={10} y2={228} stroke="var(--color-border-strong)" />}
        {sichtbarReihen.map((r, i) => <g key={r.id}>
          <polyline points={linienpunkte(r.werte, x, y)} fill="none" stroke={r.farbe} strokeWidth={r.id === 'plan' ? 3 : 2} strokeDasharray={r.strich} />
          <line x1={x(12)} y1={y(r.werte[12])} x2={x(12) + 6} y2={beschriftungen[r.id]} stroke={r.farbe} />
          <text x={x(12) + 8} y={beschriftungen[r.id] + 4} style={{ fill: r.farbe }}>
            <title>{r.name}: {euro(r.werte[12])}</title>{euro(r.werte[12])}
          </text>
          {monat !== null && <circle cx={x(monat)} cy={y(r.werte[monat])} r={4} fill={r.farbe} />}
          {r.marker && <g>
            <circle cx={x(r.marker.x)} cy={y(0)} r={5} fill="var(--jahresend-risiko)" />
            <text x={breite < 600 ? 8 : Math.min(breite - 85, Math.max(140, x(r.marker.x)))} y={224 + i * 10}
              textAnchor={breite < 600 ? "start" : "middle"} style={{ fontSize: breite < 600 ? 9 : 11, fill: 'var(--jahresend-risiko)' }}>{r.name}: {r.marker.text}</text>
          </g>}
        </g>)}
      </svg>
      {monat !== null && <div className="je-tooltip" role="status">
        <div className="je-kopf"><strong>{monat === 0 ? `Dezember ${jahr}` : `${MONATE[monat - 1]} ${jahr + 1}`}</strong>
          <button type="button" onClick={() => { setMonat(null); setFest(false) }} aria-label="Monatsdetails schließen">×</button></div>
        {sichtbarReihen.map(r => <div key={r.id} className="je-tipzeile"><span>{r.name}</span><b>{euro(r.werte[monat])}</b></div>)}
        {monat > 0 && reihen.filter(r => r.id === 'plan' || (r.id === 'vergleich' && sichtbar.includes(r.id))).map(r => <div key={r.id} className="je-tipzahlungen">
          <strong>{r.name}: Teilzahlungen</strong>
          <div className="je-tipzeile"><span>Überschuss</span><span>+{euro(r.verlauf!.monat[monat - 1].rein)}</span></div>
          {r.verlauf!.monat[monat - 1].teile.map(t => <div key={t.name} className="je-tipzeile">
            <span>{t.name}{t.frueh ? ' (früh)' : ''}</span><span>−{euro(t.betrag)}</span>
          </div>)}
          {!r.verlauf!.monat[monat - 1].teile.length && <span>Keine Auszahlungen</span>}
        </div>)}
      </div>}
    </div>
    <p className="je-klein">Freies Geld nach Rücklage. Monat überfahren, antippen oder mit Pfeiltasten wählen. Rote Punkte: geschätzter Leerstand.</p>
  </section>
}
