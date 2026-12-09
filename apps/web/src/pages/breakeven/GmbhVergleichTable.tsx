import { gmbhVergleich, type GmbhVergleich } from './gmbhVergleich'
import type { Position } from './steuerTippsAdvice'
import type { BreakEvenTaxParams } from '@/lib/breakeven/engine'

const eur = (n: number) => (Number.isFinite(n) ? Math.round(n).toLocaleString('de-DE') + ' €' : '-')

function verdiktText(r: GmbhVergleich): string {
  if (r.verdikt === 'lohnt') {
    return `Die GmbH spart ~${eur(r.ersparnis)} und baut ~${eur(r.gmbh.aufbau)}/Jahr in der GmbH auf (günstiger besteuert als dein Spitzensatz) - lohnt, wenn du den Aufbau-Teil reinvestierst.`
  }
  if (r.verdikt === 'grenzwertig') {
    return `Grenzwertig: ~${eur(Math.abs(r.ersparnis))} ${r.ersparnis >= 0 ? 'Vorteil' : 'Nachteil'} nach Verwaltung. Lohnt vor allem, wenn du den GmbH-Aufbau (~${eur(r.gmbh.aufbau)}/Jahr) reinvestierst statt privat zu brauchen.`
  }
  return `Bei deinem Gewinn lohnt die GmbH noch nicht - du brauchst (fast) alles privat, die Verwaltung (~${eur(r.gmbh.verwaltung)}/Jahr) frisst den Vorteil. Interessant ab Gewinn deutlich über deinem Lebensbedarf.`
}

export function GmbhVergleichTable({ position, params }: { position: Position; params: BreakEvenTaxParams }) {
  const r = gmbhVergleich(position, params)
  const td: React.CSSProperties = { padding: '6px 8px', borderBottom: '1px solid var(--color-border)', fontSize: 12 }
  const num: React.CSSProperties = { ...td, textAlign: 'right', fontVariantNumeric: 'tabular-nums' }
  const th: React.CSSProperties = { ...td, color: 'var(--color-text-muted)', fontWeight: 700, fontSize: 11 }
  const gmbhWins = r.gmbh.steuer < r.eu.steuer
  return (
    <div>
      <table style={{ width: '100%', borderCollapse: 'collapse', marginTop: 8 }}>
        <thead>
          <tr>
            <th style={{ ...th, textAlign: 'left' }}>für dich, pro Jahr</th>
            <th style={{ ...th, textAlign: 'right' }}>Einzelunternehmen</th>
            <th style={{ ...th, textAlign: 'right' }}>GmbH (Gehalt {eur(r.gfGehalt / 12)}/Mon)</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td style={td}>Steuer gesamt</td>
            <td style={num}>{eur(r.eu.steuer)}</td>
            <td style={{ ...num, color: gmbhWins ? 'var(--color-success, #16794a)' : undefined, fontWeight: gmbhWins ? 700 : 400 }}>{eur(r.gmbh.steuer)}</td>
          </tr>
          <tr>
            <td style={td}>+ GmbH-Verwaltung</td>
            <td style={num}>-</td>
            <td style={num}>{eur(r.gmbh.verwaltung)}</td>
          </tr>
          <tr>
            <td style={td}>privat verfügbar</td>
            <td style={num}>{eur(r.eu.privat)}</td>
            <td style={num}>{eur(r.gmbh.privat)}</td>
          </tr>
          <tr>
            <td style={td}>in der GmbH aufgebaut</td>
            <td style={num}>-</td>
            <td style={num}>{eur(r.gmbh.aufbau)}</td>
          </tr>
        </tbody>
      </table>
      <div style={{ fontSize: 12.5, lineHeight: 1.5, marginTop: 8, color: 'var(--color-text-primary)' }}>
        <b>Verdikt:</b> {verdiktText(r)}
      </div>
      <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginTop: 6 }}>
        Schätzung auf Basis der Engine (GF-Gehalt = Lebensbedarf + ~2.000 €/Mon, ohne Sozialabgaben) - kein Steuerbescheid, im Einzelfall mit dem Steuerberater prüfen.
      </div>
    </div>
  )
}
