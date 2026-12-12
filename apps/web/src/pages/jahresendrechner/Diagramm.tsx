import { useId, useState } from 'react'
import { MONATE } from './modell'
import { euro, kEur, linienpunkte, skalierung, type Linie } from './hilfen'

export function Diagramm({ reihen, jahr, ruecklage, offenFolgejahr, vzLueckeRuecklage }: {
  reihen: Linie[]; jahr: number; ruecklage: number; offenFolgejahr: number; vzLueckeRuecklage: boolean
}) {
  const clip = useId()
  const [sichtbar, setSichtbar] = useState(['plan', 'ruhig', 'notfall'])
  const [monat, setMonat] = useState<number | null>(null)
  const [fest, setFest] = useState(false)
  const [ansicht, setAnsicht] = useState<'konto' | 'fluss'>('konto')
  const [szenario, setSzenario] = useState('plan')
  const fluss = ansicht === 'fluss'
  const auswahl = reihen.find(r => r.id === szenario && r.verlauf) ?? reihen.find(r => r.id === 'plan')!
  const monate = auswahl.verlauf!.monat
  const rein = monate.map(m => m.rein), aus = monate.map(m => m.aus), rest = monate.map(m => m.rein - m.aus)
  const aktiverMonat = monat === null ? null : fluss ? Math.max(1, monat) : monat
  const vis = reihen.filter(r => sichtbar.includes(r.id))
  const { x, y, raster, abgeschnitten } = skalierung(fluss ? [rein, aus.map(a => -a), rest] : vis.map(r => r.werte))
  const plan = reihen.find(r => r.id === 'plan')!
  const ruhig = reihen.find(r => r.id === 'ruhig')!
  const monatBei = (event: React.PointerEvent<SVGSVGElement> | React.MouseEvent<SVGSVGElement>) => {
    const rect = event.currentTarget.getBoundingClientRect()
    return Math.max(fluss ? 1 : 0, Math.min(12, Math.round(((event.clientX - rect.left) / rect.width * 720 - 46) / 55)))
  }
  const strich = (r: Linie) => <span className="strich" style={{ borderColor: r.farbe, borderTopStyle: r.strich ? 'dashed' : 'solid' }} />
  const teile = monat !== null && monat > 0 ? plan.verlauf!.monat[monat - 1] : null
  const flussteile = aktiverMonat !== null ? monate[aktiverMonat - 1] : null
  return <section aria-label="Liquidität Folgejahr" className="flaeche chartfix">
    <div className="kopfzeile"><span className="label">{fluss ? `Geld je Monat ${jahr + 1}` : `Freies Geld auf dem Firmenkonto ${jahr + 1}`}
      <span className="sub">{fluss ? 'rein, abgezogen und was übrig bleibt' : 'nach Steuerrücklage und deiner Entnahme'}</span></span>
      <div className="umschalter" role="group" aria-label="Ansicht">
        <button type="button" aria-pressed={!fluss} onClick={() => setAnsicht('konto')}>Kontostand</button>
        <button type="button" aria-pressed={fluss} onClick={() => setAnsicht('fluss')}>Monatsfluss</button>
      </div>
    </div>
    <div className="chips" role="group" aria-label={fluss ? 'Szenario auswählen' : 'Linien ein- und ausblenden'}>
      {(fluss ? reihen.filter(r => r.verlauf) : reihen).map(r => <button key={r.id} type="button" className="chip" aria-pressed={fluss ? auswahl.id === r.id : sichtbar.includes(r.id)} title={r.titel}
        onClick={() => fluss ? setSzenario(r.id) : setSichtbar(alt => alt.includes(r.id) ? alt.filter(id => id !== r.id) : [...alt, r.id])}>
        {strich(r)}{r.name}
      </button>)}
    </div>
    <div className="cwrap">
      <svg viewBox="0 0 720 262" width="100%" role="application" tabIndex={0} aria-label={`${fluss ? 'Geld je Monat' : 'Kontoverlauf'} ${jahr + 1}; Pfeiltasten zeigen die Monatswerte`}
        onPointerMove={e => { if (!fest) setMonat(monatBei(e)) }}
        onPointerLeave={() => { if (!fest) setMonat(null) }}
        onClick={e => { const i = monatBei(e); setFest(!(fest && aktiverMonat === i)); setMonat(i) }}
        onKeyDown={e => {
          if (!['ArrowLeft', 'ArrowRight', 'Escape'].includes(e.key)) return
          e.preventDefault()
          if (e.key === 'Escape') { setMonat(null); setFest(false) }
          else { setMonat(m => Math.max(fluss ? 1 : 0, Math.min(12, (fluss && m !== null ? Math.max(1, m) : m ?? -1) + (e.key === 'ArrowRight' ? 1 : -1)))); setFest(true) }
        }}>
        {raster.map(v => <g key={v}>
          <line x1={46} x2={706} y1={y(v)} y2={y(v)} stroke="var(--je-grid)" />
          <text x={40} y={y(v) + 3} textAnchor="end">{kEur(v)} €</text>
        </g>)}
        <line x1={46} x2={706} y1={y(0)} y2={y(0)} stroke="var(--je-zero)" strokeWidth={1.5} />
        <text x={40} y={y(0) + 3} textAnchor="end">0 €</text>{!fluss && <text x={50} y={y(0) - 4} className="leer">Konto leer</text>}
        {(fluss ? MONATE : [`Dez ${jahr % 100}`, ...MONATE]).map((m, i) => <text key={i} x={x(fluss ? i + 1 : i)} y={257} textAnchor="middle">{m}</text>)}
        {aktiverMonat !== null && <line x1={x(aktiverMonat)} x2={x(aktiverMonat)} y1={24} y2={240} stroke="var(--je-border-strong)" />}
        <defs><clipPath id={clip}><rect x={42} y={0} width={682} height={242} /></clipPath></defs>
        <g clipPath={`url(#${clip})`}>
          {fluss ? <>
            {monate.map((m, i) => <g key={i}>
              <rect x={x(i + 1) - 14} y={Math.min(y(0), y(m.rein))} width={14} height={Math.abs(y(0) - y(m.rein))} fill="var(--je-gespart)" opacity={0.75} />
              <rect x={x(i + 1)} y={Math.min(y(0), y(-m.aus))} width={14} height={Math.abs(y(-m.aus) - y(0))} fill="var(--je-risiko)" opacity={0.6} />
            </g>)}
            <polyline points={linienpunkte(rest, i => x(i + 1), y)} fill="none" stroke="var(--je-primary)" strokeWidth={2.5} />
            {rest.map((v, i) => <g key={i}>
              <circle cx={x(i + 1)} cy={y(v)} r={3} fill={v < 0 ? 'var(--je-risiko)' : 'var(--je-primary)'} />
              <text x={x(i + 1)} y={y(v) - 8} textAnchor="middle" className="wl">{kEur(v)}</text>
            </g>)}
          </> : <>
          {vis.map(r => <g key={r.id}>
            <polyline points={linienpunkte(r.werte, x, y)} fill="none" stroke={r.farbe} strokeWidth={r.dick} strokeDasharray={r.strich} />
            {r.id === 'plan' && r.werte.map((v, i) => <g key={i}>
              <circle cx={x(i)} cy={y(v)} r={3} fill={v < 0 ? 'var(--je-risiko)' : r.farbe} />
              {i > 0 && i < 12 && <text x={x(i)} y={y(v) - 8} textAnchor="middle" className="wl">{kEur(v)}</text>}
            </g>)}
            {r.id === 'notfall' && r.werte.map((v, i) => v < 0 ? <circle key={i} cx={x(i)} cy={y(v)} r={2.5} fill="var(--je-risiko)" /> : null)}
            {monat !== null && <circle cx={x(monat)} cy={y(r.werte[monat])} r={4.5} fill="var(--je-surface)" stroke={r.farbe} strokeWidth={2} />}
          </g>)}
          {vis.filter(r => r.marker).map((r, i) => <g key={r.id}>
            <circle cx={x(r.marker!.x)} cy={y(0)} r={5} fill="var(--je-risiko)" stroke="var(--je-surface)" strokeWidth={1.5} />
            <text x={Math.max(76, Math.min(676, x(r.marker!.x)))} y={y(0) + 15 + 13 * i} textAnchor="middle" className="flagge">leer {r.marker!.text}</text>
          </g>)}
          </>}
        </g>
        {!fluss && <>
        {sichtbar.includes('plan') && <>
          <text x={x(0)} y={y(plan.werte[0]) - 10} className="end">{euro(plan.werte[0])}</text>
          <text x={x(12)} y={Math.max(14, y(plan.werte[12]) - 12)} textAnchor="end" className="end" style={{ fill: plan.werte[12] < 0 ? 'var(--je-risiko)' : 'var(--je-text)' }}>
            Ende {jahr + 1}: {euro(plan.werte[12])} {plan.werte[12] < 0 ? 'fehlen' : 'frei'}
          </text>
        </>}
        {vis.filter(r => r.id !== 'plan' && r.id !== 'notfall').map(r => <text key={r.id} x={x(12) - 4} y={y(r.werte[12]) + 14} textAnchor="end" className="wl" style={{ fill: r.farbe }}>{euro(r.werte[12])}</text>)}
        </>}
        <rect className="fang" x={36} y={0} width={684} height={262} fill="transparent" />
      </svg>
      {!fluss && monat !== null && <div className="tip" role="tooltip" style={{ left: `calc(${x(monat) / 720 * 100}% + ${x(monat) > 360 ? -14 : 14}px)`, transform: x(monat) > 360 ? 'translateX(-100%)' : undefined }}>
        <div className="tk">{monat === 0 ? `Ende Dezember ${jahr}` : `${MONATE[monat - 1]} ${jahr + 1}`}</div>
        {vis.map(r => <div key={r.id} className="z"><span>{strich(r)} {r.name.split(':')[0]}</span><b style={{ color: r.werte[monat] < 0 ? 'var(--je-risiko)' : undefined }}>{euro(r.werte[monat])}</b></div>)}
        {monat === 0 ? <div className="tt">Rücklage für die Steuer {jahr} schon abgezogen: {euro(ruecklage)}
          {offenFolgejahr > 1 && <><br />Im Januar fällig (verschoben): {euro(offenFolgejahr)}</>}
        </div> : teile && vis.some(r => ['plan', 'ruhig', 'notfall'].includes(r.id)) && <div className="tt">
          {sichtbar.includes('plan') && <div className="z"><span>rein (normales Jahr)</span><span>+{euro(teile.rein)}</span></div>}
          {sichtbar.includes('ruhig') && <div className="z"><span>rein (schwaches Jahr)</span><span>+{euro(ruhig.verlauf!.monat[monat - 1].rein)}</span></div>}
          {teile.teile.map(t => <div key={t.name} className="z"><span>{t.name}</span><span>−{euro(t.betrag)}</span></div>)}
        </div>}
      </div>}
      {fluss && aktiverMonat !== null && flussteile && <div className="tip" role="tooltip" style={{ left: `calc(${x(aktiverMonat) / 720 * 100}% + ${x(aktiverMonat) > 360 ? -14 : 14}px)`, transform: x(aktiverMonat) > 360 ? 'translateX(-100%)' : undefined }}>
        <div className="tk">{MONATE[aktiverMonat - 1]} {jahr + 1}</div>
        <div className="z"><span>rein</span><span>{flussteile.rein >= 0 ? '+' : ''}{euro(flussteile.rein)}</span></div>
        {flussteile.teile.map(t => <div key={t.name} className="z"><span>{t.name}</span><span>−{euro(t.betrag)}</span></div>)}
        <div className="tt"><div className="z" style={{ color: rest[aktiverMonat - 1] < 0 ? 'var(--je-risiko)' : 'var(--je-text)' }}>
          <b>übrig</b><b>{rest[aktiverMonat - 1] >= 0 ? '+' : ''}{euro(rest[aktiverMonat - 1])}</b>
        </div></div>
      </div>}
    </div>
    {fluss && <div className="fluss-leg">
      <span><span style={{ color: 'var(--je-gespart)' }}>■</span> rein</span>
      <span><span style={{ color: 'var(--je-risiko)' }}>■</span> abgezogen</span>
      <span><span className="strich" style={{ borderColor: 'var(--je-primary)' }} /> übrig</span>
    </div>}
    {fluss ? <p className="chinweis">Grün: was im Monat reinkommt. Rot: alle Abzüge des Monats (Entnahme, Krankenkasse, Fixkosten, Steuern, Rücklagen). Linie: was übrig bleibt. Über einen Monat fahren oder tippen zeigt jeden Abzug einzeln.{abgeschnitten && ' Ein roter Balken reicht tiefer, als das Bild zeigt.'}</p> : <p className="chinweis">Start: Konto Ende Dezember {jahr} nach Steuerrücklage. Über die Linie fahren oder tippen: jeder Monat mit allen Zahlungen. Roter Punkt: Konto leer, geschätzt mit Zahlungen über den Monat verteilt.
      {abgeschnitten && ' Die Linie ohne Einnahmen reicht tiefer, als das Bild zeigt.'}
      {!vzLueckeRuecklage && <span style={{ color: 'var(--je-risiko)' }}> Die höhere Steuer {jahr + 1} ist nicht abgezogen: der Endwert ist zu hoch.</span>}
    </p>}
  </section>
}
