import { useState } from 'react'
import { iabSchaetzung } from './iabSchaetzung'

const eur = (n: number) => (Number.isFinite(n) ? Math.round(n).toLocaleString('de-DE') + ' €' : '-')

// Interaktive IAB-Schaetzung: Investitionssumme -> IAB/Stundung/Sonder-AfA. Bewusst als Schaetzung markiert.
export function IabRechner({ grenzPct }: { grenzPct: number }) {
  const [invest, setInvest] = useState(20000)
  const r = iabSchaetzung(invest, grenzPct)
  return (
    <div style={{ marginTop: 8 }}>
      <label htmlFor="iab-invest" style={{ fontSize: 11.5, color: 'var(--color-text-muted)', marginRight: 6 }}>
        Geplante Investition
      </label>
      <input
        id="iab-invest"
        type="number"
        min={0}
        step={1000}
        value={invest}
        onChange={(e) => setInvest(Math.max(0, Number(e.target.value) || 0))}
        style={{ font: 'inherit', fontSize: 13, padding: '5px 8px', border: '1px solid var(--color-border-strong)', borderRadius: 'var(--radius-sm)', width: 120, background: 'var(--color-surface-raised)', color: 'var(--color-text-primary)' }}
      />{' '}€
      <div style={{ fontSize: 12.5, marginTop: 7, lineHeight: 1.6, color: 'var(--color-text-primary)' }}>
        IAB (50 %): <b>{eur(r.iab)}</b> · Steuerstundung dieses Jahr (× {grenzPct.toLocaleString('de-DE', { maximumFractionDigits: 1 })} %):{' '}
        <b style={{ color: 'var(--color-success, #16794a)' }}>{eur(r.stundung)}</b>
        <br />+ mögliche Sonder-AfA im Kaufjahr (40 %): <b>{eur(r.sonderAfa)}</b> Abschreibung
        <br />
        <span style={{ color: 'var(--color-text-muted)', fontSize: 11.5 }}>
          Grobe Schätzung, kein Steuerbescheid - im Kaufjahr wird der IAB wieder draufgerechnet.
        </span>
      </div>
    </div>
  )
}
