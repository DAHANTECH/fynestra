import { useEffect, useMemo, useRef, useState } from 'react'
import {
  buildProgView, buildProgTopView, progCurve, progDot, progResult, progParamsFromInput,
  spreadLabels, PROG_TOP_LABEL_OFFSET,
  progGmbhTopCurve, progGmbhTopDot, progGmbhTopResult, gmbhTopResultRows, progGmbhTopInfoText,
  progCompareResult, compareResultRows, progCompareInfo, buildCompareInfoView,
  progZielNettoBrutto, NATIVE_TOP_FMT,
  PROG_MAX_X, PROG_MILESTONES, PROG_GEOM, progXPx, progYPx, progPxToGewinn,
  type ProgTopLabelRole, type GridRow,
} from './progView'
import { fmtPct } from './format'
import { effectiveGewinn, type KernInput } from './kernView'
import InfoButton from './InfoButton'
import PillSwitch from './PillSwitch'

// ---- SVG-Geometrie (aus progView - EINE Quelle, geteilt mit den Differential-Evals) ----
const { W, H, PAD_L, PAD_R, PAD_T, PAD_B } = PROG_GEOM
const X_TICKS = [0, 50000, 100000, 150000, 200000, 250000, 300000]
const xPx = progXPx
const yPx = progYPx

type ChartMode = 'eu' | 'gmbh' | 'compare'

const CHART_MODES: { v: ChartMode; label: string }[] = [
  { v: 'eu', label: 'Einzelunternehmen' },
  { v: 'gmbh', label: 'GmbH' },
  { v: 'compare', label: 'EU vs. GmbH' },
]

// Token-Fuellungen der drei eu-Modus-Labels (Top-Widget, B2 Slice 10).
const TOP_LABEL_FILL: Record<ProgTopLabelRole, string> = {
  eff: 'var(--color-primary-600)',
  gesamt: 'var(--color-text-muted)',
  grenz: 'var(--color-warning, #f59e0b)',
}

const cardStyle = {
  borderRadius: 'var(--radius-card)',
  border: '1px solid var(--color-border)',
  background: 'var(--color-surface)',
} as const

const AMBER = 'var(--color-warning, #f59e0b)'

/** Tausenderpunkt-Anzeige (de-DE); leer bei 0. */
function groupDE(n: number): string {
  return n > 0 ? n.toLocaleString('de-DE') : ''
}

/** gmbh-/compare-Result-Grid (Label + Wertzellen je Zeile). Spaltenzahl = 1 + cells.length. */
function ResultGrid({ rows, headers, testid }: { rows: GridRow[]; headers: string[]; testid: string }) {
  const cols = `minmax(0,1.4fr) repeat(${headers.length - 1}, minmax(0,1fr))`
  return (
    <div className="grid gap-x-3 text-xs tabular-nums" style={{ gridTemplateColumns: cols }} data-testid={testid}>
      {headers.map((h, i) => (
        <div
          key={`hd-${i}`}
          className="pb-1 font-medium"
          style={{ color: 'var(--color-text-muted)', textAlign: i === 0 ? 'left' : 'right' }}
        >
          {h}
        </div>
      ))}
      {rows.map((row) => (
        <div key={row.lbl} className="contents">
          <div
            className="py-1"
            style={{
              color: 'var(--color-text-secondary)',
              fontWeight: row.total ? 600 : 400,
              borderTop: row.total ? '1px solid var(--color-border)' : undefined,
            }}
          >
            {row.lbl}
          </div>
          {row.cells.map((c, ci) => (
            <div
              key={ci}
              className="py-1 text-right"
              style={{
                color: 'var(--color-text-primary)',
                fontWeight: row.total ? 600 : 500,
                borderTop: row.total ? '1px solid var(--color-border)' : undefined,
              }}
            >
              {c}
            </div>
          ))}
        </div>
      ))}
    </div>
  )
}

/**
 * ProgressionChart - native Steuerprogressions-Sektion des REICHEN Top-Widgets. Drei Chart-Modi
 * (byte-/werte-treu zum Isolat-Top-Widget `.rl-prog-card`):
 *  - 'eu'      (Einzelunternehmen): Eff-Satz + Grenzsatz + optionale Gesamtlast + 42%-Spitzenzone.
 *  - 'gmbh'    (GmbH): nur die GmbH-Unternehmenssteuer-Kurve (KSt gerundet + GewSt mit Freibetrag,
 *               computeGmbhKorpTop) + Result-Grid (KSt/GewSt/Gesamt/Entnehmbar) + Info.
 *  - 'compare' (Vergleich): EU-Teal + GmbH gestrichelt + 5-Spalten-Vergleichstabelle + Abgeltung-
 *               Info-Card mit Popup.
 * Plus ein Ziel-Netto-Eingang (Monatsnetto -> benoetigter Jahresgewinn EU, findBruttoFuerZielNetto).
 * Teilt die Steuer-Parameter mit dem Kern (`input`); der Progressions-Gewinn ist eigener State.
 * KEINE Wert-/Steuerlogik hier - Kurven/Dots/Grids/Info kommen aus progView.
 */
export default function ProgressionChart({
  input, onInputChange,
}: {
  input: KernInput
  onInputChange: <K extends keyof KernInput>(key: K, value: KernInput[K]) => void
}) {
  const params = useMemo(() => progParamsFromInput(input), [input])

  const [progGewinn, setProgGewinn] = useState<number>(() => {
    const g = effectiveGewinn(input)
    return g > 0 ? Math.min(g, PROG_MAX_X) : 80000
  })
  const [chartMode, setChartMode] = useState<ChartMode>('eu')

  // Kopplung: EU/GmbH im Progressions-Switch setzt die globale Rechtsform (input.rechtsform).
  // Umgekehrt sollen Aenderungen an anderen Umschaltern die Progression nachziehen - solange der
  // Nutzer nicht explizit im Vergleichsmodus ist.
  useEffect(() => {
    if (chartMode === 'compare') return
    if (chartMode !== input.rechtsform) setChartMode(input.rechtsform)
  }, [input.rechtsform, chartMode])

  // Ziel-Netto-Feld (EUR/Monat). Zeigt das aktuelle EU-Netto/Monat; Eingabe loest rueckwaerts den
  // benoetigten Jahresgewinn (byte-treu zu rlProgOnInputMonTop -> _findBrutto). Eigener UI-State,
  // kein Feedback-Loop: gewinn-Aenderungen setzen das Feld auf den abgeleiteten Wert, die Feld-
  // Eingabe setzt den Gewinn.
  const euNettoMonOf = (g: number) => Math.round(progResult(g, params).netto / 12)
  const [zielNettoStr, setZielNettoStr] = useState<string>(() => {
    const g = effectiveGewinn(input)
    const start = g > 0 ? Math.min(g, PROG_MAX_X) : 80000
    return String(euNettoMonOf(start))
  })

  const setGewinn = (g: number) => {
    setProgGewinn(g)
    setZielNettoStr(g > 0 ? String(euNettoMonOf(g)) : '')
  }
  const onZielNetto = (raw: string) => {
    const digits = raw.replace(/[^\d]/g, '')
    setZielNettoStr(digits)
    setProgGewinn(progZielNettoBrutto(digits ? parseInt(digits, 10) : 0, params))
  }

  // Maus-/Touch-Ziehen direkt ueber die SVG-Grafik (byte-treu zu rlProgSvgDragStart/Move/End):
  // Pointer-X + gerenderte SVG-Box -> Jahresgewinn via progPxToGewinn, dann setGewinn (resynct das
  // Ziel-Netto-Feld). Pointer-Capture haelt den Drag auch ausserhalb der Box (clamp uebernimmt
  // progPxToGewinn). touchAction:'none' verhindert Page-Scroll beim Touch-Drag. Der Slider bleibt
  // zusaetzlich erhalten.
  const svgRef = useRef<SVGSVGElement>(null)
  const [dragging, setDragging] = useState(false)
  const dragToClientX = (clientX: number) => {
    const svg = svgRef.current
    if (!svg) return
    const rect = svg.getBoundingClientRect()
    if (rect.width <= 0) return
    setGewinn(progPxToGewinn(clientX, rect.left, rect.width))
  }
  const onSvgPointerDown = (e: React.PointerEvent<SVGSVGElement>) => {
    // Pointer-Capture defensiv: in Umgebungen ohne aktiven Pointer (synthetische Events) kann
    // setPointerCapture werfen - das darf den Drag nicht blockieren.
    try { e.currentTarget.setPointerCapture(e.pointerId) } catch { /* kein aktiver Pointer */ }
    setDragging(true)
    dragToClientX(e.clientX)
  }
  const onSvgPointerMove = (e: React.PointerEvent<SVGSVGElement>) => {
    if (dragging) dragToClientX(e.clientX)
  }
  const onSvgPointerUp = (e: React.PointerEvent<SVGSVGElement>) => {
    setDragging(false)
    try {
      if (e.currentTarget.hasPointerCapture(e.pointerId)) e.currentTarget.releasePointerCapture(e.pointerId)
    } catch { /* kein aktiver Pointer */ }
  }

  // Ziel-Netto-Feld bei Aenderung der geteilten Steuer-Parameter resyncen - byte-treu zu
  // _syncMonField, das im Isolat ueber rlProgSyncParam bei jeder Parameter-Aenderung neu laeuft.
  // Bewusst NUR auf params, NICHT auf progGewinn: Slider/Gewinn-Eingabe resyncen schon in setGewinn,
  // und eine Ziel-Netto-Eingabe soll ihren getippten Wert behalten (kein Clobbering/Feedback-Loop).
  useEffect(() => {
    setZielNettoStr(progGewinn > 0 ? String(euNettoMonOf(progGewinn)) : '')
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params])

  const showEuCurve = chartMode === 'eu' || chartMode === 'compare'
  const showGmbhCurve = chartMode === 'gmbh' || chartMode === 'compare'

  // EU-Eff-Kurve + Dot (eu + compare).
  const curve = useMemo(() => progCurve(params.verheiratet), [params.verheiratet])
  const dot = useMemo(() => progDot(progGewinn, params.verheiratet), [progGewinn, params.verheiratet])
  const view = useMemo(() => buildProgView(progGewinn, params), [progGewinn, params])
  const curvePoints = useMemo(
    () => curve.map((pt) => `${xPx(pt.g).toFixed(1)},${yPx(pt.estRate).toFixed(1)}`).join(' '),
    [curve],
  )

  // Top-Widget eu-Zusatzdaten (Grenz/Gesamt/42%-Zone) nur im eu-Modus.
  const topView = useMemo(() => (chartMode === 'eu' ? buildProgTopView(progGewinn, params) : null), [chartMode, progGewinn, params])
  const grenzCurvePoints = useMemo(
    () => (topView ? topView.grenzCurve.map((pt) => `${xPx(pt.g).toFixed(1)},${yPx(pt.rate).toFixed(1)}`).join(' ') : ''),
    [topView],
  )
  const gesamtCurvePoints = useMemo(
    () => (topView && topView.showGesamt ? topView.gesamtCurve.map((pt) => `${xPx(pt.g).toFixed(1)},${yPx(pt.rate).toFixed(1)}`).join(' ') : ''),
    [topView],
  )

  // GmbH-Top-Kurve + Dot (gmbh solid / compare gestrichelt; gleiche Werte via computeGmbhKorpTop).
  const gmbhCurve = useMemo(() => (showGmbhCurve ? progGmbhTopCurve(params) : null), [showGmbhCurve, params])
  const gmbhCurvePoints = useMemo(
    () => (gmbhCurve ? gmbhCurve.map((pt) => `${xPx(pt.g).toFixed(1)},${yPx(pt.effRate).toFixed(1)}`).join(' ') : ''),
    [gmbhCurve],
  )
  const gmbhTopDot = useMemo(() => (showGmbhCurve ? progGmbhTopDot(progGewinn, params) : null), [showGmbhCurve, progGewinn, params])

  // Result-Panel-Daten je Modus.
  const gmbhResult = useMemo(() => (chartMode === 'gmbh' ? progGmbhTopResult(progGewinn, params) : null), [chartMode, progGewinn, params])
  const gmbhRows = useMemo(() => (gmbhResult ? gmbhTopResultRows(gmbhResult, params, NATIVE_TOP_FMT) : []), [gmbhResult, params])
  const gmbhInfoText = useMemo(() => (chartMode === 'gmbh' ? progGmbhTopInfoText(progGewinn, params, NATIVE_TOP_FMT) : null), [chartMode, progGewinn, params])

  const compareResult = useMemo(() => (chartMode === 'compare' ? progCompareResult(progGewinn, params) : null), [chartMode, progGewinn, params])
  const compareRows = useMemo(() => (compareResult ? compareResultRows(compareResult, params, NATIVE_TOP_FMT) : []), [compareResult, params])
  const compareInfo = useMemo(() => (chartMode === 'compare' ? progCompareInfo(progGewinn, params) : null), [chartMode, progGewinn, params])
  const compareInfoView = useMemo(() => (compareInfo ? buildCompareInfoView(compareInfo, NATIVE_TOP_FMT) : null), [compareInfo])
  const [showCmpPopup, setShowCmpPopup] = useState(false)

  // Dot-Geometrie + Label-Position (byte-treu: rechts vom Dot, links nahe dem rechten Rand).
  const dotX = dot ? xPx(progGewinn) : 0
  const dotY = dot ? yPx(dot.rate) : 0
  const labelRight = dotX > W - PAD_R - 80
  const labelX = labelRight ? dotX - 8 : dotX + 8

  // Anti-Kollisions-Labels (nur eu-Modus): eff/gesamt?/grenz.
  const topLabels = useMemo(() => {
    if (!topView || topView.labelSpecs.length === 0) return []
    const items = topView.labelSpecs.map((s) => ({
      role: s.role,
      text: s.text,
      y: parseFloat(yPx(s.rate).toFixed(1)) + PROG_TOP_LABEL_OFFSET[s.role],
    }))
    return spreadLabels(items, PAD_T, PAD_B, H)
  }, [topView])

  const grenzDotY = topView?.grenzDot ? yPx(topView.grenzDot.rate) : 0
  const gesamtDotY = topView?.gesamtDot ? yPx(topView.gesamtDot.rate) : 0
  const spitzPx = topView ? xPx(topView.spitzX) : 0
  const y42 = yPx(42)

  // GmbH-Top-Dot-Geometrie (gmbh r=5 + Label -7; compare r=4 + Label +14).
  const gmbhDotX = gmbhTopDot ? xPx(progGewinn) : 0
  const gmbhDotY = gmbhTopDot ? yPx(gmbhTopDot.rate) : 0
  const gmbhLabelStr = gmbhTopDot ? fmtPct(gmbhTopDot.rate) : ''

  const title = chartMode === 'gmbh'
    ? 'Steuerprogression - GmbH (Unternehmensebene)'
    : chartMode === 'compare'
      ? 'Steuerprogression - EU vs. GmbH'
      : 'Steuerprogression (Einzelunternehmen)'
  const subtitle = chartMode === 'gmbh'
    ? 'GmbH-Unternehmenssteuer (Körperschaftsteuer 15% + Gewerbesteuer) über den Jahresgewinn. Thesauriert, ohne Ausschüttung.'
    : chartMode === 'compare'
      ? 'Effektiver Steuersatz: EU (Einkommensteuer) vs. GmbH (Unternehmenssteuer KSt + GewSt) über denselben Jahresgewinn.'
      : 'Effektiver Steuersatz (Durchschnitt) + Grenzsteuersatz (nächster Euro) + 42%-Spitzenzone über den Jahresgewinn. Nutzt die Einstellungen oben; der Gewinn ist hier frei wählbar.'

  return (
    <div className="flex flex-col gap-4">
      <div
        className="grid gap-3 items-start"
        style={{ gridTemplateColumns: 'minmax(0, 1fr) auto' }}
      >
        <div className="flex flex-col gap-0.5" style={{ minWidth: 0 }}>
          <span className="flex items-center gap-1 text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>{title}<InfoButton popupKey="steuerprogression-chart" label="Wie lese ich diese Grafik?" /></span>
          {/* Feste Mindesthoehe (~2 Zeilen): der Untertitel ist je Modus (EU=2 Zeilen, GmbH/Vergleich=1)
              unterschiedlich lang - ohne Reserve springt das Layout darunter beim Umschalten. */}
          <span className="text-xs" style={{ color: 'var(--color-text-muted)', display: 'block', minHeight: '2.4em' }}>{subtitle}</span>
        </div>
        {/* Chart-Modus-Umschalter (Top-Widget: Einzelunternehmen / GmbH / Vergleich). */}
        <PillSwitch<ChartMode>
          value={chartMode}
          testIdPrefix="prog-mode"
          size="xs"
          style={{ width: 340, alignSelf: 'flex-start' }}
          options={CHART_MODES}
          onChange={(mode) => {
            if (mode === 'compare') {
              setChartMode('compare')
              return
            }
            onInputChange('rechtsform', mode)
            setChartMode(mode)
          }}
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-[1.6fr_1fr]">
        {/* ---- Chart + Eingaben ---- */}
        <div className="p-4 flex flex-col gap-3" style={cardStyle}>
          <svg
            ref={svgRef}
            viewBox={`0 0 ${W} ${H}`}
            width="100%"
            role="img"
            aria-label="Effektiver Steuersatz nach Jahresgewinn - ziehen zum Einstellen des Jahresgewinns"
            data-testid="prog-chart"
            onPointerDown={onSvgPointerDown}
            onPointerMove={onSvgPointerMove}
            onPointerUp={onSvgPointerUp}
            onPointerCancel={onSvgPointerUp}
            style={{ display: 'block', overflow: 'visible', cursor: 'ew-resize', touchAction: 'none' }}
          >
            {/* Horizontale Grid-Linien 0..50 % */}
            {[0, 1, 2, 3, 4, 5].map((yi) => {
              const pct = yi * 10
              const py = yPx(pct)
              return (
                <g key={`grid-${yi}`}>
                  <line x1={PAD_L} y1={py} x2={W - PAD_R} y2={py} stroke="var(--color-border)" strokeWidth={1} />
                  <text x={PAD_L - 5} y={py + 4} textAnchor="end" fontSize={9} fill="var(--color-text-muted)">{pct}%</text>
                </g>
              )
            })}
            {/* Steuerzonen-Milestones */}
            {PROG_MILESTONES.map((m) => {
              const mx = xPx(m.x)
              return (
                <g key={`ms-${m.lbl}`}>
                  <line x1={mx} y1={PAD_T} x2={mx} y2={H - PAD_B} stroke="var(--color-text-muted)" strokeWidth={1} strokeDasharray="3,3" opacity={0.6} />
                  <text x={mx} y={PAD_T - 4} textAnchor="middle" fontSize={8} fill="var(--color-text-muted)">{m.lbl}</text>
                </g>
              )
            })}
            {/* X-Achsen-Beschriftung */}
            {X_TICKS.map((g) => (
              <text key={`xt-${g}`} x={xPx(g)} y={H - PAD_B + 14} textAnchor="middle" fontSize={9} fill="var(--color-text-muted)">{g / 1000}k</text>
            ))}

            {/* EU-Eff-Kurve (eu + compare) */}
            {showEuCurve && (
              <polyline points={curvePoints} fill="none" stroke="var(--color-primary-600)" strokeWidth={2} strokeLinejoin="round" />
            )}
            {/* Top-Widget eu-Modus: optionale Gesamtlast-Kurve (slate gestrichelt) */}
            {topView && topView.showGesamt && (
              <polyline points={gesamtCurvePoints} fill="none" stroke="var(--color-text-muted)" strokeWidth={1.5} strokeDasharray="6,3" strokeLinejoin="round" opacity={0.75} data-testid="prog-gesamt-curve" />
            )}
            {/* Top-Widget eu-Modus: Grenzsteuersatz-Kurve (orange gestrichelt 4,3) */}
            {topView && (
              <polyline points={grenzCurvePoints} fill="none" stroke={AMBER} strokeWidth={1.5} strokeDasharray="4,3" strokeLinejoin="round" opacity={0.9} data-testid="prog-grenz-curve" />
            )}
            {/* 42%-Spitzenzone (eu-Modus) */}
            {topView && (
              <g data-testid="prog-spitz-zone">
                <rect x={spitzPx} y={PAD_T} width={W - PAD_R - spitzPx} height={H - PAD_T - PAD_B} fill={AMBER} opacity={0.04} />
                <line x1={spitzPx} y1={PAD_T} x2={spitzPx} y2={H - PAD_B} stroke={AMBER} strokeWidth={1.5} opacity={0.55} />
                <line x1={PAD_L} y1={y42} x2={W - PAD_R} y2={y42} stroke={AMBER} strokeWidth={1} strokeDasharray="2,5" opacity={0.3} />
                <text x={spitzPx + 3} y={y42 - 3} fontSize={8} fontWeight="bold" fill={AMBER} opacity={0.85}>42% ab hier</text>
              </g>
            )}

            {/* GmbH-Top-Kurve: gmbh solid (sw=2) / compare gestrichelt (6,3). NACH der EU-Kurve. */}
            {gmbhCurve && (
              <polyline
                points={gmbhCurvePoints}
                fill="none"
                stroke={AMBER}
                strokeWidth={2}
                strokeDasharray={chartMode === 'compare' ? '6,3' : undefined}
                strokeLinejoin="round"
                opacity={chartMode === 'compare' ? 0.85 : 0.9}
                data-testid="prog-gmbh-curve"
              />
            )}

            {/* EU-Positions-Dot + Linie (eu + compare). Eff-Label: compare direkt (-7), eu via Spreizung. */}
            {showEuCurve && dot && (
              <g>
                <line x1={dotX} y1={PAD_T} x2={dotX} y2={H - PAD_B} stroke="var(--color-primary-500)" strokeWidth={1.5} strokeDasharray="3,2" opacity={0.8} />
                <circle cx={dotX} cy={dotY} r={5} fill="var(--color-primary-500)" stroke="var(--color-surface)" strokeWidth={1.5} />
                {chartMode === 'compare' && (
                  <text x={labelX} y={dotY - 7} textAnchor={labelRight ? 'end' : 'start'} fontSize={9} fontWeight="bold" fill="var(--color-primary-600)" data-testid="prog-dot-label">
                    {view.dotPctStr}
                  </text>
                )}
              </g>
            )}
            {/* Top-Widget eu-Modus: Gesamtlast-Dot (slate r=4) + Grenz-Dot (orange r=4) */}
            {topView?.gesamtDot && (
              <circle cx={dotX} cy={gesamtDotY} r={4} fill="var(--color-text-muted)" stroke="var(--color-surface)" strokeWidth={1.5} data-testid="prog-gesamt-dot" />
            )}
            {topView?.grenzDot && (
              <circle cx={dotX} cy={grenzDotY} r={4} fill={AMBER} stroke="var(--color-surface)" strokeWidth={1.5} data-testid="prog-grenz-dot" />
            )}

            {/* GmbH-Top-Dot: gmbh r=5 + vertikale Amber-Linie + Label (-7); compare r=4 + Label (+14). */}
            {gmbhTopDot && chartMode === 'gmbh' && (
              <line x1={gmbhDotX} y1={PAD_T} x2={gmbhDotX} y2={H - PAD_B} stroke={AMBER} strokeWidth={1.5} strokeDasharray="3,2" opacity={0.8} />
            )}
            {gmbhTopDot && (
              <circle cx={gmbhDotX} cy={gmbhDotY} r={chartMode === 'gmbh' ? 5 : 4} fill={AMBER} stroke="var(--color-surface)" strokeWidth={1.5} data-testid="prog-gmbh-dot" />
            )}
            {gmbhTopDot && (
              <text
                x={labelX}
                y={chartMode === 'gmbh' ? gmbhDotY - 7 : gmbhDotY + 14}
                textAnchor={labelRight ? 'end' : 'start'}
                fontSize={9}
                fontWeight="bold"
                fill={AMBER}
                data-testid="prog-gmbh-label"
              >
                {gmbhLabelStr}
              </text>
            )}

            {/* Anti-Kollisions-Labels (eu-Modus): eff/gesamt?/grenz */}
            {topLabels.map((l) => (
              <text key={l.role} x={labelX} y={l.y} textAnchor={labelRight ? 'end' : 'start'} fontSize={9} fontWeight="bold" fill={TOP_LABEL_FILL[l.role]} data-testid={`prog-top-label-${l.role}`}>
                {l.text}
              </text>
            ))}
          </svg>

          {/* Legende je Modus */}
          {chartMode === 'compare' && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs" style={{ color: 'var(--color-text-muted)' }}>
              <span className="inline-flex items-center gap-1.5"><span style={{ width: 16, height: 2, background: 'var(--color-primary-600)', display: 'inline-block' }} />EU - Eff. ESt-Rate</span>
              <span className="inline-flex items-center gap-1.5"><span style={{ width: 16, borderTop: `2px dashed ${AMBER}`, display: 'inline-block' }} />GmbH - KSt + GewSt</span>
            </div>
          )}
          {chartMode === 'gmbh' && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs" style={{ color: 'var(--color-text-muted)' }}>
              <span className="inline-flex items-center gap-1.5"><span style={{ width: 16, height: 2, background: AMBER, display: 'inline-block' }} />GmbH - KSt + GewSt (Unternehmensebene)</span>
            </div>
          )}
          {chartMode === 'eu' && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs" style={{ color: 'var(--color-text-muted)' }}>
              <span className="inline-flex items-center gap-1.5"><span style={{ width: 16, height: 2, background: 'var(--color-primary-600)', display: 'inline-block' }} />Eff. Steuersatz (Durchschnitt)</span>
              <span className="inline-flex items-center gap-1.5"><span style={{ width: 16, borderTop: `2px dashed ${AMBER}`, display: 'inline-block' }} />Grenzsteuersatz (nächster Euro)</span>
              {topView?.showGesamt && (
                <span className="inline-flex items-center gap-1.5"><span style={{ width: 16, borderTop: '2px dashed var(--color-text-muted)', display: 'inline-block' }} />Gesamtlast (inkl. GewSt/Soli/KiSt)</span>
              )}
              <span className="inline-flex items-center gap-1.5"><span style={{ width: 12, height: 12, background: AMBER, opacity: 0.3, borderRadius: 2, display: 'inline-block' }} />Spitzensteuerzone (42%)</span>
            </div>
          )}

          <div className="flex flex-wrap items-center gap-3 rounded-lg px-3 py-2" data-testid="prog-param-controls" style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface-raised)' }}>
            <label className="flex items-center gap-2 text-xs cursor-pointer" style={{ color: 'var(--color-text-primary)' }}>
              <input
                type="checkbox"
                data-testid="prog-in-verheiratet"
                checked={input.verheiratet}
                onChange={(e) => onInputChange('verheiratet', e.target.checked)}
              />
              Verheiratet
            </label>
            <label className="flex items-center gap-2 text-xs cursor-pointer" style={{ color: 'var(--color-text-primary)' }}>
              <input
                type="checkbox"
                data-testid="prog-in-soli"
                checked={input.soliOn}
                onChange={(e) => onInputChange('soliOn', e.target.checked)}
              />
              Soli
            </label>
            <label className="flex items-center gap-2 text-xs cursor-pointer" style={{ color: 'var(--color-text-primary)' }}>
              <input
                type="checkbox"
                data-testid="prog-in-gewst"
                checked={input.gewStOn}
                onChange={(e) => onInputChange('gewStOn', e.target.checked)}
              />
              Gewerbesteuer
            </label>
          </div>

          {/* Jahresgewinn-Eingabe + Slider */}
          <div className="flex flex-col gap-1.5">
            <div className="flex items-center justify-between gap-3">
              <span className="text-xs font-medium" style={{ color: 'var(--color-text-secondary)' }}>Jahresgewinn</span>
              <div className="flex items-center gap-1.5">
                <input
                  type="text"
                  inputMode="numeric"
                  data-testid="prog-in-gewinn"
                  value={groupDE(progGewinn)}
                  placeholder="80.000"
                  onChange={(e) => {
                    const digits = e.target.value.replace(/[^\d]/g, '')
                    setGewinn(digits ? parseInt(digits, 10) : 0)
                  }}
                  className="w-28 rounded-md px-2.5 py-1.5 text-sm tabular-nums text-right outline-none"
                  style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
                />
                <span className="text-xs shrink-0" style={{ color: 'var(--color-text-muted)' }}>€</span>
              </div>
            </div>
            {/* Ziel-Netto-Eingang (EU-Monatsnetto -> benoetigter Jahresgewinn) */}
            <div className="flex items-center justify-between gap-3 pt-1">
              <span className="text-xs font-medium" style={{ color: 'var(--color-text-secondary)' }}>
                Ziel-Netto / Monat <span style={{ color: 'var(--color-text-muted)' }}>(rückwärts, EU)</span>
              </span>
              <div className="flex items-center gap-1.5">
                <input
                  type="text"
                  inputMode="numeric"
                  data-testid="prog-ziel-netto"
                  value={groupDE(zielNettoStr ? parseInt(zielNettoStr, 10) : 0)}
                  placeholder="4.000"
                  onChange={(e) => onZielNetto(e.target.value)}
                  className="w-28 rounded-md px-2.5 py-1.5 text-sm tabular-nums text-right outline-none"
                  style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
                />
                <span className="text-xs shrink-0" style={{ color: 'var(--color-text-muted)' }}>€</span>
              </div>
            </div>
            <input
              type="range"
              min={0}
              max={PROG_MAX_X}
              step={1000}
              value={Math.min(progGewinn, PROG_MAX_X)}
              data-testid="prog-slider"
              onChange={(e) => setGewinn(parseInt(e.target.value, 10) || 0)}
              className="fyn-range fyn-range--fill"
              style={{ width: '100%', ['--pct' as string]: `${PROG_MAX_X > 0 ? (Math.min(progGewinn, PROG_MAX_X) / PROG_MAX_X) * 100 : 0}%` }}
            />
          </div>
        </div>

        {/* ---- Result-Panel ---- */}
        <div className="p-4 flex flex-col gap-2" style={cardStyle}>
          {chartMode === 'eu' && (
            <>
              <span className="text-sm font-semibold" data-testid="prog-res-title" style={{ color: 'var(--color-text-primary)' }}>{view.title}</span>
              {view.hasResult && (
                <div className="flex flex-col">
                  {view.rows.map((row) => (
                    <div key={row.key} className="flex items-baseline justify-between gap-3 py-1" data-testid={`prog-res-row-${row.key}`} style={row.total ? { borderTop: '1px solid var(--color-border)', marginTop: 2 } : undefined}>
                      <span className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>{row.lbl}</span>
                      <span className="text-xs tabular-nums" style={{ color: 'var(--color-text-primary)', fontWeight: row.total ? 600 : 500 }}>{row.valStr}</span>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
          {chartMode === 'gmbh' && (
            <>
              <span className="text-sm font-semibold" data-testid="prog-res-title" style={{ color: 'var(--color-text-primary)' }}>
                {gmbhResult?.hasResult ? `Für ${NATIVE_TOP_FMT.eur(progGewinn)} Jahresgewinn (GmbH):` : 'Gewinn mit Slider wählen'}
              </span>
              {gmbhResult?.hasResult && <ResultGrid rows={gmbhRows} headers={['Steuer', '€/Jahr', '€/Mon']} testid="prog-res-grid-gmbh" />}
            </>
          )}
          {chartMode === 'compare' && (
            <>
              <span className="text-sm font-semibold" data-testid="prog-res-title" style={{ color: 'var(--color-text-primary)' }}>
                {compareResult?.hasResult ? `Für ${NATIVE_TOP_FMT.eur(progGewinn)} Jahresgewinn:` : 'Gewinn mit Slider wählen'}
              </span>
              {compareResult?.hasResult && <ResultGrid rows={compareRows} headers={['Steuerart', 'EU/Jahr', 'EU/Mon', 'GmbH/Jahr', 'GmbH/Mon']} testid="prog-res-grid-compare" />}
            </>
          )}
        </div>
      </div>

      {/* GmbH-Info (gmbh-Modus) */}
      {gmbhInfoText && (
        <div className="text-xs leading-relaxed px-4 py-3 rounded-lg" data-testid="prog-gmbh-info" style={{ background: `color-mix(in srgb, ${AMBER} 8%, transparent)`, border: `1px solid color-mix(in srgb, ${AMBER} 30%, transparent)`, color: 'var(--color-text-secondary)' }}>
          {gmbhInfoText}
        </div>
      )}

      {/* Abgeltung-Vergleichs-Card (compare-Modus) mit Info-Popup */}
      {compareInfo && compareInfoView && (
        <div className="rounded-lg px-4 py-3" data-testid="prog-compare-info" style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}>
          <div className="flex items-center justify-between gap-2 mb-2">
            <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
              Grundlage: <strong style={{ color: 'var(--color-text-primary)' }}>{compareInfoView.bruttoStr}</strong> Jahresgewinn
            </span>
            <button
              type="button"
              data-testid="prog-compare-info-btn"
              aria-expanded={showCmpPopup}
              onClick={() => setShowCmpPopup((v) => !v)}
              className="w-5 h-5 rounded-full text-xs cursor-pointer shrink-0"
              style={{ border: '1px solid var(--color-border)', color: 'var(--color-text-muted)' }}
              title="Wie lese ich diesen Vergleich?"
            >
              i
            </button>
          </div>
          {showCmpPopup && (
            <div className="text-xs leading-relaxed mb-3 p-3 rounded-md" data-testid="prog-compare-popup" style={{ background: 'color-mix(in srgb, var(--color-primary-500) 6%, transparent)', color: 'var(--color-text-secondary)' }}>
              <p className="mb-1.5">Dieser Vergleich zeigt, wie viel Steuern du als <strong>Einzelunternehmen (EU)</strong> oder als <strong>GmbH</strong> auf denselben Jahresgewinn zahlst - und wer am Ende mehr Geld behält.</p>
              <p className="mb-1.5"><strong>Szenario 1: Vollausschüttung</strong> - Du willst das Geld privat nutzen. Die GmbH schüttet ihren Gewinn als Dividende aus, das kostet zusätzlich 26,375% Abgeltungsteuer. Oft ist das EU günstiger.</p>
              <p><strong>Szenario 2: Thesaurierung</strong> - Das Geld bleibt in der GmbH. Keine Abgeltungsteuer. Hier gewinnt die GmbH, weil Körperschaftsteuer (15%) niedriger ist als Einkommensteuer (bis 42%).</p>
            </div>
          )}
          {/* Vergleichs-Mini-Tabelle */}
          <div className="grid gap-x-3 gap-y-1 text-xs" style={{ gridTemplateColumns: 'minmax(0,1.3fr) minmax(0,1fr) minmax(0,1fr)' }}>
            <div />
            <div className="text-right font-medium" style={{ color: 'var(--color-primary-600)' }}>Einzelunternehmen</div>
            <div className="text-right font-medium" style={{ color: AMBER }}>GmbH</div>

            <div style={{ color: 'var(--color-text-secondary)' }}>Steuern gesamt</div>
            <div className="text-right tabular-nums" style={{ color: 'var(--color-text-primary)' }}>{compareInfoView.euGesamtStr}</div>
            <div className="text-right tabular-nums" style={{ color: 'var(--color-text-primary)' }}>{compareInfoView.gmbhGesamtStr}</div>

            <div style={{ color: 'var(--color-text-muted)' }}>Eff. Steuersatz</div>
            <div className="text-right tabular-nums" style={{ color: 'var(--color-text-muted)' }}>{compareInfoView.euEffStr}</div>
            <div className="text-right tabular-nums" style={{ color: 'var(--color-text-muted)' }}>{compareInfoView.gmbhEffStr}</div>

            <div style={{ color: 'var(--color-text-secondary)' }}>Netto / Monat</div>
            <div className="text-right tabular-nums" style={{ color: 'var(--color-text-primary)' }}>{compareInfoView.euNettoMonStr}</div>
            <div className="text-right tabular-nums" style={{ color: 'var(--color-text-primary)' }}>{compareInfoView.gmbhNettoMonStr}</div>
          </div>
          {/* Szenarien */}
          <div className="mt-3 pt-2 flex flex-col gap-1.5" style={{ borderTop: '1px solid var(--color-border)' }}>
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>Szenario 1: Vollausschüttung (+ Abgeltungsteuer {compareInfoView.abgStr})</span>
              <span className="text-xs font-semibold" data-testid="prog-compare-winner-voll" style={{ color: compareInfo.diffVoll >= 0 ? 'var(--color-primary-600)' : AMBER }}>{compareInfoView.winnerVoll}</span>
            </div>
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>Szenario 2: Thesaurierung ({compareInfoView.keinEntzugStr})</span>
              <span className="text-xs font-semibold" data-testid="prog-compare-winner-thes" style={{ color: compareInfo.diffThes >= 0 ? AMBER : 'var(--color-primary-600)' }}>{compareInfoView.winnerThes}</span>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
