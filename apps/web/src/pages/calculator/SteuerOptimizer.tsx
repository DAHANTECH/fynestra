import { useMemo, useState } from 'react'
import { Zap, Check, Target, TrendingDown, Lightbulb } from 'lucide-react'
import { buildOptView, optParamsFromInput, type OptTipView } from './optView'
import { effectiveGewinn, type KernInput } from './kernView'
import InfoButton from './InfoButton'
import RechtsformSwitch from './RechtsformSwitch'

const cardStyle = {
  borderRadius: 'var(--radius-card)',
  border: '1px solid var(--color-border)',
  background: 'var(--color-surface)',
} as const

/** Tausenderpunkt-Anzeige (de-DE); leer bei 0. */
function groupDE(n: number): string {
  return n > 0 ? n.toLocaleString('de-DE') : ''
}

/** Schnellwahl-Betraege fuer das Szenario (byte-treu zum Oracle: 5k/10k/20k/50k). */
const QUICK_BETRAEGE = [5000, 10000, 20000, 50000]

/** Beispiel-Kategorien fuer absetzbare Betriebsausgaben (Anzeige-Chips, byte-treu zum Oracle). */
const KATEGORIEN = ['Laptop/Hardware', 'Fortbildung', 'Büromaterial', 'Altersvorsorge', 'Reisekosten', 'Software/Abo']

/** Icon + Akzentfarbe je Tipp (Praesentation; Logik/Texte kommen aus optView). */
function tipVisual(tip: OptTipView): { Icon: typeof Zap; color: string } {
  if (tip.kind === 'zone-warn') return { Icon: tip.key === 'grenz' ? Zap : TrendingDown, color: 'var(--color-warning, #f59e0b)' }
  if (tip.key === 'threshold') return { Icon: Target, color: 'var(--color-primary-600)' }
  if (tip.key === 'tenk') return { Icon: Lightbulb, color: 'var(--color-primary-600)' }
  return { Icon: Check, color: 'var(--color-success, #16a34a)' }
}

/**
 * SteuerOptimizer - native Steuer-Optimizer-Sektion (B2 Slice 7). Diagnose (Grenzrate, Abstand zur
 * 42%-Spitzenzone, 10k-Ausgaben-Effekt) + frei waehlbares Ausgaben-Szenario (Steuerersparnis/
 * Nettokosten/neuer Gewinn). Reine Einkommensteuer-Logik (Einzelunternehmen-Tarif) wie die
 * Steuerprogression darueber - byte-treu zum Isolat-Optimizer. KEINE Steuermathematik hier: alle
 * Werte + Texte kommen aus optView (Projektion ueber lib/tax). Konsumiert den Kern-Gewinn
 * (effectiveGewinn) + die geteilten Steuer-Parameter; bei Gewinn <= 0 rendert die Sektion nichts
 * (wie das Oracle-Panel).
 */
export default function SteuerOptimizer({
  input,
  onInputChange,
}: {
  input: KernInput
  onInputChange: <K extends keyof KernInput>(key: K, value: KernInput[K]) => void
}) {
  const params = useMemo(() => optParamsFromInput(input), [input])
  const brutto = effectiveGewinn(input)
  // Lokaler UI-State: der Szenario-Betrag (Default 10.000, byte-treu zum Oracle). Keine zweite
  // Wahrheit - rein lokal, beeinflusst nur die Anzeige.
  const [ausgabe, setAusgabe] = useState(10000)

  const view = useMemo(() => buildOptView(brutto, ausgabe, params), [brutto, ausgabe, params])

  if (!view.visible) return null

  return (
    <div className="flex flex-col gap-4" data-testid="opt-panel">
      <div className="grid gap-3 items-start" style={{ gridTemplateColumns: 'minmax(0, 1fr) auto' }}>
        <div className="flex flex-col gap-0.5" style={{ minWidth: 0 }}>
          <span className="flex items-center gap-1 text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
            Steuer-Optimizer (Einzelunternehmen)
            <InfoButton popupKey="steueroptimizer" />
          </span>
          <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
            Wie stark senkt eine Betriebsausgabe die Einkommensteuer auf den Jahresgewinn? Nutzt den
            Gewinn und die Einstellungen oben.
          </span>
        </div>
        <RechtsformSwitch value={input.rechtsform} onChange={(v) => onInputChange('rechtsform', v)} testIdPrefix="opt-rf" compact />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        {/* ---- Diagnose ---- */}
        <div className="p-4 flex flex-col gap-3" style={cardStyle}>
          <span className="text-[10px] font-semibold uppercase tracking-wide" style={{ color: 'var(--color-text-muted)' }}>
            Diagnose
          </span>
          <div className="flex flex-col gap-2">
            {view.tips.map((tip) => {
              const { Icon, color } = tipVisual(tip)
              return (
                <div
                  key={tip.key}
                  className="flex items-start gap-2 rounded-md px-3 py-2 text-xs"
                  data-testid={`opt-tip-${tip.key}`}
                  style={{
                    background: `color-mix(in srgb, ${color} 10%, transparent)`,
                    border: `1px solid color-mix(in srgb, ${color} 30%, transparent)`,
                    color: 'var(--color-text-secondary)',
                  }}
                >
                  <Icon size={14} style={{ color, marginTop: 1, flexShrink: 0 }} />
                  <span>
                    {tip.text}
                    {/* Der 10k-Effekt der Diagnose ist der natuerliche Host des bis P6 hostlosen
                        "naechste-10k"-Erklaerfensters - inline-ⓘ wie die uebrigen Anker, kein neuer
                        Content (reine Praesentation). */}
                    {tip.key === 'tenk' && <InfoButton popupKey="naechste-10k" />}
                  </span>
                </div>
              )
            })}
          </div>
        </div>

        {/* ---- Ausgaben-Szenario ---- */}
        <div className="p-4 flex flex-col gap-3" style={cardStyle}>
          <span className="text-[10px] font-semibold uppercase tracking-wide" style={{ color: 'var(--color-text-muted)' }}>
            Ausgaben-Szenario
          </span>

          <div className="flex items-center justify-between gap-3">
            <span className="text-xs font-medium" style={{ color: 'var(--color-text-secondary)' }}>+ Ausgabe</span>
            <div className="flex items-center gap-1.5">
              <input
                type="text"
                inputMode="numeric"
                data-testid="opt-scenario-input"
                value={groupDE(ausgabe)}
                placeholder="0"
                onChange={(e) => {
                  const digits = e.target.value.replace(/[^\d]/g, '')
                  setAusgabe(digits ? parseInt(digits, 10) : 0)
                }}
                className="w-28 rounded-md px-2.5 py-1.5 text-sm tabular-nums text-right outline-none"
                style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
              />
              <span className="text-xs shrink-0" style={{ color: 'var(--color-text-muted)' }}>€</span>
            </div>
          </div>

          <div className="flex flex-wrap gap-2">
            {QUICK_BETRAEGE.map((b) => {
              const active = ausgabe === b
              return (
                <button
                  key={b}
                  type="button"
                  data-testid={`opt-quick-${b}`}
                  onClick={() => setAusgabe(b)}
                  className="text-xs px-2.5 py-1 rounded-md cursor-pointer tabular-nums"
                  style={{
                    border: `1px solid ${active ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
                    background: active ? 'color-mix(in srgb, var(--color-primary-500) 10%, transparent)' : 'var(--color-surface)',
                    color: 'var(--color-text-primary)',
                    fontWeight: active ? 600 : 400,
                  }}
                >
                  {b.toLocaleString('de-DE')}
                </button>
              )
            })}
          </div>

          {/* Ergebnis */}
          <div className="rounded-md p-3 flex flex-col gap-1.5" style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)' }}>
            {view.scenarioEmpty ? (
              <span className="text-xs text-center" data-testid="opt-scenario-empty" style={{ color: 'var(--color-text-muted)' }}>
                Betrag eingeben um Steuerersparnis zu berechnen
              </span>
            ) : (
              <>
                {view.scenarioRows.map((row) => (
                  <div key={row.key} className="flex items-baseline justify-between gap-3 text-xs" data-testid={`opt-scenario-row-${row.key}`}>
                    <span style={{ color: 'var(--color-text-secondary)' }}>{row.lbl}</span>
                    <span
                      className="tabular-nums font-medium"
                      style={{
                        color:
                          row.key === 'ausgabe'
                            ? 'var(--color-warning, #f59e0b)'
                            : row.key === 'ersparnis'
                              ? 'var(--color-success, #16a34a)'
                              : 'var(--color-text-primary)',
                      }}
                    >
                      {row.valStr}
                    </span>
                  </div>
                ))}
                <div
                  className="mt-1 rounded px-2.5 py-2 text-xs font-medium"
                  data-testid="opt-scenario-highlight"
                  style={{ background: 'color-mix(in srgb, var(--color-primary-500) 12%, transparent)', color: 'var(--color-text-primary)' }}
                >
                  {view.scenarioHighlight}
                </div>
              </>
            )}
          </div>

          <div className="flex flex-wrap gap-1.5">
            {KATEGORIEN.map((k) => (
              <span
                key={k}
                className="text-[10px] px-2 py-0.5 rounded-full"
                style={{ background: 'var(--color-surface-raised)', border: '1px solid var(--color-border)', color: 'var(--color-text-muted)' }}
              >
                {k}
              </span>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
