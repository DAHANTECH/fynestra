import { freqOf, type FreqOverride } from '@/lib/breakeven/freq'
import { resolveMonthly, type MatrixItem } from '@/lib/breakeven/monthMatrix'

// Sparkline-Zeile fuer einen Firmenposten: Monatsverlauf 2025 (12 Balken) + 2026 (6 Balken),
// Hoehe = EUR (min 10% wenn > 0). Quelle ueber resolveMonthly (EINE Wahrheit mit der Monatsmatrix):
// echte Reihe (month_amounts) -> Legacy FIRM_MONTHLY[mkey] -> Flachverteilung (mval). Ohne jede
// Quelle -> ehrlicher Hinweis statt leerer Flaeche.

const L12 = ['J', 'F', 'M', 'A', 'M', 'J', 'J', 'A', 'S', 'O', 'N', 'D']
const L6 = ['J', 'F', 'M', 'A', 'M', 'J']
const f0 = (n: number) => Math.round(n).toLocaleString('de-DE')
const eur = (n: number) => f0(n) + ' €'

function Bars({ arr, labels }: { arr: number[]; labels: string[] }) {
  const mx = Math.max(...arr.concat([1]))
  return (
    <div style={{ display: 'flex', alignItems: 'flex-end', gap: 2 }}>
      {arr.map((raw, i) => {
        const v = raw || 0
        const pct = v > 0 ? Math.max(10, Math.round((v / mx) * 100)) : 0
        return (
          <span key={i} title={`${labels[i]}: ${eur(v)}`} style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', width: 22 }}>
            <span style={{ fontSize: 8, color: 'var(--color-text-muted)', height: 10, lineHeight: '10px' }}>{v > 0 ? f0(v) : ''}</span>
            <span style={{ display: 'flex', alignItems: 'flex-end', height: 30, width: 10 }}>
              <span style={{ width: '100%', height: `${pct}%`, background: v > 0 ? 'var(--color-primary-500)' : 'var(--color-border)', borderRadius: 2 }} />
            </span>
            <span style={{ fontSize: 8, color: 'var(--color-text-muted)' }}>{labels[i]}</span>
          </span>
        )
      })}
    </div>
  )
}

/** Eingabe-Posten der Sparkline. month_amounts/m25/m26 ermoeglichen denselben Resolver wie die
 *  Matrix; mkey/once/freqOverride wie bisher fuer Legacy-Join + Rhythmus-Label. */
export interface SparklineItem {
  mkey: string
  once: boolean
  freqOverride: FreqOverride
  month_amounts?: Record<string, number[]>
  m25: number
  m26: number
}

export default function Sparkline({ item }: { item: SparklineItem }) {
  // MatrixItem-kompatibles Objekt je Jahr bauen (mval = m{year}) und ueber resolveMonthly aufloesen.
  const mk = (year: '25' | '26', n: number): number[] => {
    const mi: MatrixItem = {
      id: item.mkey || 'sparkline', name: '', category: '', active: true, once: item.once,
      freq_override: item.freqOverride, mkey: item.mkey, month_amounts: item.month_amounts,
      mval: year === '25' ? item.m25 : item.m26,
    }
    return resolveMonthly(mi, year, n)
  }
  const a25 = mk('25', 12)
  const a26 = mk('26', 6)
  // Eine PRAESENTE, aber komplett auf 0 stehende echte Monatsreihe (month_amounts alle 0) wuerde
  // sonst als Reihe leerer Balken erscheinen - genauso ehrlich behandeln wie "keine Reihe": Hinweis
  // statt Schein-Verlauf. (Flach-Fallback mval>0 hat Summe>0 und faellt hier NICHT rein.)
  const sum = (a: number[]) => a.reduce((s, x) => s + (x || 0), 0)
  if (sum(a25) === 0 && sum(a26) === 0) {
    return (
      <div style={{ fontSize: 12, color: 'var(--color-text-muted)', padding: '6px 8px' }}>
        Keine Monatsdaten erfasst (z.B. über Kreditkarte/Privatkonto).
      </div>
    )
  }
  const f = freqOf(item.mkey, item.once, item.freqOverride, item.month_amounts)
  return (
    <div style={{ display: 'flex', alignItems: 'flex-end', gap: 24, padding: '8px 8px 4px', flexWrap: 'wrap' }}>
      <div style={{ fontSize: 11, fontWeight: 600, color: 'var(--color-text-muted)', alignSelf: 'center' }}>
        {f.t || '-'}<span style={{ fontWeight: 400 }}> · Monatsverlauf - Höhe = EUR</span>
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
        <span style={{ fontSize: 10, color: 'var(--color-text-muted)' }}>2025</span>
        <Bars arr={a25.length ? a25 : new Array(12).fill(0)} labels={L12} />
      </div>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
        <span style={{ fontSize: 10, color: 'var(--color-text-muted)' }}>2026</span>
        <Bars arr={a26.length ? a26 : new Array(6).fill(0)} labels={L6} />
      </div>
    </div>
  )
}
