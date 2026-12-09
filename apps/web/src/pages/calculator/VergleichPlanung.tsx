import { useMemo } from 'react'
import {
  buildFaustformel, buildStruktur, buildVierProzent, kernNettoMon, NATIVE_VGL_FMT,
  type FfBlock, type StrukturView,
} from './vergleichView'
import type { KernInput } from './kernView'
import InfoButton from './InfoButton'
import SectionHeader from './SectionHeader'
import RechtsformSwitch from './RechtsformSwitch'

const cardStyle = {
  borderRadius: 'var(--radius-card)',
  border: '1px solid var(--color-border)',
  background: 'var(--color-surface)',
} as const

function toneColor(tone?: 'ok' | 'warn'): string {
  if (tone === 'ok') return 'var(--color-primary-600)'
  if (tone === 'warn') return 'var(--color-warning, #f59e0b)'
  return 'var(--color-text-primary)'
}

function ColHeader({ children, aside }: { children: React.ReactNode; aside?: React.ReactNode }) {
  return (
    <SectionHeader aside={aside} style={{ margin: 0 }}>
      {children}
    </SectionHeader>
  )
}

/** Faustformel-Spalte: Bloecke (Badge/Titel + Zeilen + optionale Summenzeile) + GmbH-Schwellen-Hinweis. */
function FaustformelCol({ blocks, gmbhHint }: { blocks: FfBlock[]; gmbhHint: string | null }) {
  return (
    <div className="p-4 flex flex-col gap-3" style={cardStyle}>
      <ColHeader aside={<InfoButton popupKey="faustformeln" />}>Faustformeln</ColHeader>
      <div className="flex flex-col gap-3">
        {blocks.map((b, bi) => (
          <div key={bi} className="flex flex-col gap-1.5" style={bi > 0 ? { borderTop: '1px solid var(--color-border)', paddingTop: 10 } : undefined}>
            {b.badge && (
              <span
                className="self-start text-[10px] font-semibold px-2 py-0.5 rounded"
                style={{ background: 'color-mix(in srgb, var(--color-primary-500) 14%, transparent)', color: 'var(--color-primary-600)' }}
              >
                {b.badge}
              </span>
            )}
            {b.title && (
              <span className="text-[10px] font-semibold uppercase tracking-wide" style={{ color: 'var(--color-text-muted)' }}>
                {b.title}
              </span>
            )}
            {b.rows.map((r, ri) => (
              <div key={ri} className="flex items-baseline justify-between gap-2 text-xs">
                <span style={{ color: 'var(--color-text-secondary)' }}>
                  {r.label}
                  {r.hint && <span className="ml-1" style={{ color: 'var(--color-text-muted)' }}>{r.hint}</span>}
                </span>
                {r.valStr && (
                  <span className="tabular-nums shrink-0" style={{ color: toneColor(r.tone), fontWeight: 600 }}>
                    {r.valStr}
                  </span>
                )}
              </div>
            ))}
            {b.totalValStr !== undefined && (
              <div className="flex items-baseline justify-between gap-2 text-xs pt-1.5" style={{ borderTop: '1px solid var(--color-border)' }}>
                <span className="font-semibold uppercase text-[10px]" style={{ color: 'var(--color-text-primary)' }}>{b.totalLabel}</span>
                <span className="tabular-nums shrink-0 font-semibold" style={{ color: 'var(--color-primary-600)' }}>{b.totalValStr}</span>
              </div>
            )}
          </div>
        ))}
      </div>
      {gmbhHint && (
        <div
          className="flex items-start gap-2 rounded-md px-3 py-2 text-[11px]"
          data-testid="vgl-faustformel-gmbhhint"
          style={{ background: 'color-mix(in srgb, var(--color-warning, #f59e0b) 12%, transparent)', border: '1px solid color-mix(in srgb, var(--color-warning, #f59e0b) 35%, transparent)', color: 'var(--color-text-secondary)' }}
        >
          {gmbhHint}
        </div>
      )}
    </div>
  )
}

/** Strukturvergleich-Spalte: Titel + Badge (modusabhaengig) + Zeilen bzw. Platzhalter. Die Rechtsform
 *  wird oben im Kern umgeschaltet (eine Wahrheit) - hier kein zweiter Toggle. */
function StrukturCol({ view }: { view: StrukturView }) {
  return (
    <div className="p-4 flex flex-col gap-3" style={cardStyle}>
      <ColHeader aside={<InfoButton popupKey="strukturvergleich" />}>Strukturvergleich</ColHeader>
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-semibold" data-testid="vgl-struktur-title" style={{ color: 'var(--color-text-primary)' }}>{view.title}</span>
        <span className="text-[10px] font-medium px-2 py-0.5 rounded shrink-0" style={{ background: 'var(--color-surface-raised)', color: 'var(--color-text-muted)' }}>{view.badge}</span>
      </div>
      {view.placeholder ? (
        <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{view.placeholder}</span>
      ) : (
        <div className="flex flex-col gap-1.5">
          {view.rows.map((r, ri) => (
            <div key={ri} className="flex items-baseline justify-between gap-3 text-xs">
              <span style={{ color: 'var(--color-text-secondary)' }}>{r.label}</span>
              <span className="tabular-nums shrink-0" style={{ color: toneColor(r.tone), fontWeight: 600 }}>{r.valStr}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

/** de-DE-Gruppierung für das Lebenshaltungs-Feld; leer bei 0. */
function groupDE(n: number): string {
  return n > 0 ? n.toLocaleString('de-DE') : ''
}

/** 4%-Regel-Spalte: Lebenshaltung lokal, Sparquote von oben (eine Wahrheit mit der Ergebnis-Karte),
 *  konsumiert das Kern-Netto. */
function VierProzentCol({ input, sparquote, onSparquote, lkMon, onLkMon }: { input: KernInput; sparquote: number; onSparquote: (n: number) => void; lkMon: number; onLkMon: (n: number) => void }) {
  const setLkMon = onLkMon  // geliftet in KernRechner (eine Wahrheit mit dem Budget-Planer-Sync)
  const nettoMon = useMemo(() => kernNettoMon(input), [input])
  const v = useMemo(() => buildVierProzent(nettoMon, lkMon, sparquote), [nettoMon, lkMon, sparquote])
  const sliderVal = Math.min(10000, Math.max(500, lkMon || 500))

  return (
    <div className="p-4 flex flex-col gap-3" style={cardStyle}>
      <ColHeader aside={<InfoButton popupKey="vier-prozent-regel" />}>4%-Regel: Fin. Freiheit</ColHeader>
      <div className="flex flex-col gap-0.5">
        <span className="text-xs font-semibold" style={{ color: 'var(--color-text-primary)' }}>Wie viel Kapital brauchst du, um von Zinsen zu leben?</span>
        <span className="text-[10px]" style={{ color: 'var(--color-text-muted)' }}>Formel: Lebenshaltungskosten x 300 = Ziel-Kapital (4%-Entnahmeregel)</span>
      </div>

      <div className="flex flex-col gap-1.5">
        <div className="flex items-center gap-2">
          <span className="text-[10px] shrink-0" style={{ color: 'var(--color-text-muted)' }}>Lebenshaltung / Monat</span>
          <input
            type="text"
            inputMode="numeric"
            data-testid="vgl-4pct-lk"
            value={groupDE(lkMon)}
            placeholder="z.B. 3.000"
            onChange={(e) => {
              const d = e.target.value.replace(/[^\d]/g, '')
              setLkMon(d ? parseInt(d, 10) : 0)
            }}
            className="w-24 rounded-md px-2 py-1 text-sm tabular-nums outline-none"
            style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
          />
          {lkMon > 0 && (
            <button
              type="button"
              data-testid="vgl-4pct-lk-clear"
              onClick={() => setLkMon(0)}
              title="Eingabe löschen"
              className="text-xs px-1.5 py-0.5 rounded cursor-pointer shrink-0"
              style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-muted)' }}
            >
              ✕
            </button>
          )}
          <span className="text-[10px]" style={{ color: 'var(--color-text-muted)' }}>€/Mon</span>
        </div>
        <input
          type="range"
          min={500}
          max={10000}
          step={100}
          value={sliderVal}
          data-testid="vgl-4pct-slider"
          onChange={(e) => setLkMon(parseInt(e.target.value, 10))}
          className="w-full fyn-range fyn-range--fill"
          style={{ ['--pct' as string]: `${Math.min(100, Math.max(0, ((sliderVal - 500) / 9500) * 100))}%` }}
        />
        <div className="flex items-center gap-2">
          <span className="text-[10px] shrink-0" style={{ color: 'var(--color-text-muted)' }}>Sparquote (vom Netto)</span>
          <input
            type="number"
            min={0}
            max={100}
            value={sparquote}
            data-testid="vgl-4pct-sparquote"
            onChange={(e) => {
              const n = parseInt(e.target.value, 10)
              onSparquote(Number.isFinite(n) ? Math.min(100, Math.max(0, n)) : 0)
            }}
            className="w-16 rounded-md px-2 py-1 text-sm tabular-nums outline-none"
            style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
          />
          <span className="text-[10px]" style={{ color: 'var(--color-text-muted)' }}>%</span>
        </div>
      </div>

      {v.show ? (
        <div className="flex flex-col gap-1.5">
          <div className="flex items-baseline justify-between gap-2 text-xs">
            <span style={{ color: 'var(--color-text-secondary)' }}>Ziel-Vermögen:</span>
            <span className="tabular-nums font-semibold" data-testid="vgl-4pct-verm" style={{ color: 'var(--color-text-primary)' }}>{v.zielVermStr}</span>
          </div>
          <div className="flex items-baseline justify-between gap-2 text-xs">
            <span style={{ color: 'var(--color-text-secondary)' }}>Entnahme 4% / Jahr:</span>
            <span className="tabular-nums font-semibold" data-testid="vgl-4pct-entnahme" style={{ color: 'var(--color-text-primary)' }}>{v.entnahmeStr}</span>
          </div>
          <div className="flex items-baseline justify-between gap-2 text-xs pt-1.5" style={{ borderTop: '1px solid var(--color-border)' }}>
            <span className="font-semibold" style={{ color: 'var(--color-text-primary)' }}>Erreichbar in:</span>
            <span className="tabular-nums font-semibold" data-testid="vgl-4pct-jahre" style={{ color: 'var(--color-primary-600)' }}>{v.jahreStr}</span>
          </div>
          {v.hint && <span className="text-[10px]" data-testid="vgl-4pct-hint" style={{ color: 'var(--color-text-muted)' }}>{v.hint}</span>}
        </div>
      ) : (
        <span className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>Lebenshaltung ab 100 €/Mon eingeben.</span>
      )}
    </div>
  )
}

/** Vergleich & Planung (B2 Slice 8): Faustformeln + Strukturvergleich + 4%-Regel - native Sektion
 *  unter dem Steuer-Optimizer. Reine Anzeige/Projektion (vergleichView), keine Steuerlogik im View. */
export default function VergleichPlanung({
  input, onInputChange, sparquote, onSparquote, lkMon, onLkMon,
}: {
  input: KernInput
  onInputChange: <K extends keyof KernInput>(key: K, value: KernInput[K]) => void
  sparquote: number
  onSparquote: (n: number) => void
  lkMon: number
  onLkMon: (n: number) => void
}) {
  const faust = useMemo(() => buildFaustformel(input, NATIVE_VGL_FMT), [input])
  const struktur = useMemo(() => buildStruktur(input, NATIVE_VGL_FMT), [input])

  return (
    <div className="flex flex-col gap-3" data-testid="vgl-planung">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <SectionHeader style={{ margin: 0 }}>Vergleich &amp; Planung</SectionHeader>
        <RechtsformSwitch
          value={input.rechtsform}
          onChange={(value) => onInputChange('rechtsform', value)}
          testIdPrefix="vgl-rf"
          compact
        />
      </div>
      <div className="grid gap-4 lg:grid-cols-3">
        <FaustformelCol blocks={faust.blocks} gmbhHint={faust.gmbhHint} />
        <StrukturCol view={struktur} />
        <VierProzentCol input={input} sparquote={sparquote} onSparquote={onSparquote} lkMon={lkMon} onLkMon={onLkMon} />
      </div>
    </div>
  )
}
