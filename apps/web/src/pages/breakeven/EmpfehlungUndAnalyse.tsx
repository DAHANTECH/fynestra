import type { BreakevenSetting } from '@/lib/api/breakeven'
import {
  computeFlow, computeLevers, LEVER_RANKS, type BreakevenComputed,
} from './breakevenView'
import { calcEstGrenzsatzMitSplitting, calcErtragSteuer } from '@/lib/breakeven/engine'
import { SteuerTippsBerater } from './SteuerTippsBerater'
import type { Position } from './steuerTippsAdvice'

// Geteilter Inhalt von Wizard-Schritt 3 "Tipps & Videos" (Standard- + Entscheidungs-Dashboard-Ansicht).
// Reihenfolge (Ansichtsreihenfolge, answer-first): zuerst das scannbare Hebel-Band
// "Was bewegt das Ziel am staerksten?", dann der SteuerTipps-Berater (Naechster Schritt + positions-
// abhaengige Tipps + Bildungs-Boxen + GmbH-Vergleich/IAB-Rechner + Video-Karten), dann die Quellen.
//
// KEIN eigener Einklapp-Rahmen mehr: der Wizard-Schritt-3-Kopf (index.tsx) traegt jetzt Titel +
// Auf-/Zuklappen. Anti-slop: scharfe Ecken, neutrale Trennlinien, kein Akzent-Rand/Gradient als Deko.

const fmtEur0 = (n: number) => (Number.isFinite(n) ? Math.round(n).toLocaleString('de-DE') + ' €' : '-')

export default function EmpfehlungUndAnalyse({ computed, setting, konsvMode, umsOverride }: {
  computed: BreakevenComputed; setting: BreakevenSetting; konsvMode: 'normal' | 'sicher'; umsOverride: number | null
}) {
  const f = computeFlow(computed, setting, konsvMode, umsOverride ?? undefined)
  // Hebel + Berater nur sinnvoll, wenn ein positiver Ziel-Umsatz existiert (byte-treu zur Gate-Regel f.U>0).
  if (f.U <= 0) {
    return <div style={{ fontSize: 12.5, color: 'var(--color-text-muted)' }}>Gib dein Ziel ein - dann erscheint hier die Empfehlung.</div>
  }

  const { base, rows } = computeLevers(computed.firmMon, setting.marge_pct, setting.wunsch_mon, computed.params)

  // Grenzsteuersatz + Netto je +1.000 € aus dem AKTUELLEN Flow-Gewinn (nicht aus taxTrap/wunsch_mon) -
  // konsistent zu gewinnJahr auch im ums-Override-Modus, beide aus der getesteten Engine.
  const gewinnJahr = Math.max(0, Math.round(f.gew * 12))
  const grenzPct = calcEstGrenzsatzMitSplitting(gewinnJahr, computed.params.verheiratet)
  const netto1000 = Math.round(
    1000 - (calcErtragSteuer(gewinnJahr + 1000, computed.params).sum - calcErtragSteuer(gewinnJahr, computed.params).sum),
  )

  // Position fuer den Berater - nur aus bereits berechneten Werten + Engine (keine eigene Steuerformel).
  const position: Position = {
    gewinnJahr,
    grenzPct,
    sparPct: f.sparPct,
    margePct: setting.marge_pct,
    firmMon: computed.firmMon,
    privMon: computed.privMon,
    freiMon: f.frei,
    netMon: f.net,
    umsMon: f.U,
    netto1000,
    hebesatz: computed.params.hebesatz,
    gewStOn: computed.params.gewStOn,
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column' }}>
      {/* 1. Hebel-Band "Was bewegt das Ziel am staerksten?" - answer-first, scannbar (Owner-Mockup V1).
          Karten-Layout mit Farbabstufung: Rang-Label in Akzent (Top = weiss-auf-Primary-Pille),
          Ersparnis in Gruen, Hover-Schatten. Diese gestufte Farbcodierung macht die Stellschrauben
          auf einen Blick scannbar (Fachregel: Lesbarkeit wiederherstellen). */}
      <div>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 4 }}>
          <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--color-text-primary)' }}>Was bewegt das Ziel am stärksten?</span>
          <span style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>Ziel: {fmtEur0(setting.wunsch_mon)} netto</span>
        </div>
        <div style={{ fontSize: 12, color: 'var(--color-text-muted)', marginBottom: 10 }}>
          Aktuell nötig (nichts ändern): <b style={{ color: 'var(--color-text-primary)' }}>{fmtEur0(base)}</b> / Monat
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))', gap: 12 }}>
          {rows.map((r, i) => {
            const positive = r.save > 0
            const isTop = i === 0 && positive
            return (
              <div key={r.label}
                onMouseEnter={(e) => { e.currentTarget.style.boxShadow = 'var(--shadow-card)'; e.currentTarget.style.borderColor = 'var(--color-border-strong)' }}
                onMouseLeave={(e) => { e.currentTarget.style.boxShadow = 'none'; e.currentTarget.style.borderColor = isTop ? 'var(--color-primary-500)' : 'var(--color-border)' }}
                style={{ border: `1px solid ${isTop ? 'var(--color-primary-500)' : 'var(--color-border)'}`, borderRadius: 'var(--radius-md)', padding: '12px 13px', background: 'var(--color-surface-raised)', transition: 'box-shadow .15s, border-color .15s' }}>
                {/* Rang: Top als gefuellte Pille (weiss auf Primary), sonst Akzent-Label. */}
                {isTop ? (
                  <span style={{ fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-cta-fg)', background: 'var(--color-primary-500)', padding: '2px 7px', borderRadius: 'var(--radius-sm)', display: 'inline-block' }}>{LEVER_RANKS[i] ?? 'größter Hebel'}</span>
                ) : (
                  <span style={{ fontSize: 10, fontWeight: 700, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-accent-text)' }}>{LEVER_RANKS[i] ?? ''}</span>
                )}
                <div style={{ fontSize: 13, fontWeight: 700, margin: '6px 0 2px', color: 'var(--color-text-primary)' }}>{r.label}</div>
                <div style={{ fontSize: 12, fontWeight: 700, fontFamily: 'var(--font-mono, monospace)', color: positive ? 'var(--color-success)' : 'var(--color-text-muted)' }}>
                  {positive ? '-' : '+'}{fmtEur0(Math.abs(r.save))}/Mon Umsatz
                </div>
                <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginTop: 3, lineHeight: 1.4 }}>{r.hint}</div>
              </div>
            )
          })}
        </div>
      </div>

      {/* 2. Empfehlung + Tipps + Video-Karten (SteuerTipps-Berater) */}
      <div style={{ marginTop: 16, paddingTop: 16, borderTop: '1px solid var(--color-border)' }}>
        <SteuerTippsBerater position={position} params={computed.params} />
      </div>

      {/* 3. Quellenangabe (nur Text; die Bücher werden nicht mit der App ausgeliefert). */}
      <div style={{ marginTop: 16, paddingTop: 12, borderTop: '1px solid var(--color-border)', fontSize: 11, color: 'var(--color-text-muted)', lineHeight: 1.6 }}>
        Die Modellrechnung dient der Planung. Individuelle Entscheidungen bitte anhand der eigenen Unterlagen prüfen.
      </div>
    </div>
  )
}
