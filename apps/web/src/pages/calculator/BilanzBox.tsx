import { appStorage } from '@/lib/storage'
import { useState } from 'react'
import type { BilanzInfo } from './kernView'
import InfoButton from './InfoButton'

/**
 * BilanzBox (Calculator-Paritaet P4) - Bilanzierungspflicht-Hinweis.
 * EU: erscheint ab 80.000 € Gewinn (§141 AO) mit den Erklaer-Popups bilanzpflicht-141ao +
 * thesaurierung-34a. GmbH: immer (§238 HGB), ohne Popups (byte-treu zum Oracle - der GmbH-Body
 * traegt keine i-Buttons). Sichtbarkeit/Titel/Variante kommen aus `bilanzInfo` (differential-bewiesen);
 * der Inhalt ist statisches, vertrauenswuerdiges JSX (1:1 zum Oracle-Body). Einklappbar wie das Oracle
 * (rlBilanzToggle), Default ausgeklappt. Token-basiert, Akzent = Warn-Farbe (semantisch, kein Slop).
 */

const boxStyle = {
  borderRadius: 8,
  border: '1px solid color-mix(in srgb, var(--color-danger, #dc2626) 35%, transparent)',
  background: 'color-mix(in srgb, var(--color-danger, #dc2626) 8%, transparent)',
} as const

const bilanzTone = 'var(--color-danger, #dc2626)'
const termStyle = { color: bilanzTone, fontWeight: 600 } as const

function SubList({ title, items }: { title: string; items: { text: string; tone?: 'pro' | 'con' }[] }) {
  return (
    <div className="flex-1 min-w-0">
      <p className="text-[9.5px] font-bold uppercase tracking-wide mb-1" style={{ color: bilanzTone }}>{title}</p>
      <ul className="flex flex-col gap-0.5 text-[10px]" style={{ color: 'var(--color-text-secondary)', listStyle: 'none', margin: 0, padding: 0 }}>
        {items.map((it, i) => (
          <li key={i} className="flex gap-1.5">
            <span aria-hidden style={{ flexShrink: 0, color: it.tone === 'pro' ? 'var(--color-primary-600)' : it.tone === 'con' ? bilanzTone : bilanzTone }}>
              {it.tone === 'pro' ? '✔' : it.tone === 'con' ? '✖' : '•'}
            </span>
            <span>{it.text}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

/** Einklapp-Zustand persistent (byte-treu zum Oracle rlBilanzCollapsed) - bleibt ueber Reloads. */
const BILANZ_COLLAPSE_KEY = 'rlBilanzCollapsed'

export default function BilanzBox({ info }: { info: BilanzInfo }) {
  const [collapsed, setCollapsed] = useState(() => {
    try { return appStorage.getItem(BILANZ_COLLAPSE_KEY) === '1' } catch { return false }
  })
  function toggle() {
    setCollapsed((c) => {
      const next = !c
      try { appStorage.setItem(BILANZ_COLLAPSE_KEY, next ? '1' : '0') } catch { /* private mode */ }
      return next
    })
  }
  if (!info.active) return null

  return (
    <div className="p-3 flex flex-col gap-1.5" data-testid="kern-bilanz-box" data-variant={info.variant} style={boxStyle}>
      <button
        type="button"
        className="flex items-center gap-1.5 cursor-pointer text-left"
        aria-expanded={!collapsed}
        onClick={toggle}
        style={{ background: 'none', border: 'none', padding: 0, width: '100%' }}
      >
        <span aria-hidden style={{ color: bilanzTone, flexShrink: 0 }}>⚠</span>
        <strong className="text-[11px]" data-testid="kern-bilanz-title" style={{ color: bilanzTone }}>{info.title}</strong>
        <span aria-hidden className="ml-auto text-[9px]" style={{ color: bilanzTone, opacity: 0.7 }}>{collapsed ? '▶' : '▼'}</span>
      </button>

      {!collapsed && (
        <div className="text-[10.5px]" style={{ color: 'var(--color-text-secondary)', lineHeight: 1.65 }}>
          {info.variant === 'eu' ? (
            <div className="flex flex-col gap-3 sm:flex-row sm:gap-4">
              <div className="flex-[1.4] min-w-0">
                Doppelte Buchführung erforderlich (<span style={termStyle}>§ 141 AO</span><InfoButton popupKey="bilanzpflicht-141ao" style={{ fontSize: 11 }} />)<br />
                Gilt ab: <strong>80.000 EUR Gewinn</strong> oder <strong>800.000 EUR Umsatz</strong><br />
                EÜR entfällt - Bilanzbuchhaltung wird Pflicht<br />
                <span style={termStyle}>Thesaurierungsbegünstigung</span><InfoButton popupKey="thesaurierung-34a" style={{ fontSize: 11 }} />: 28,25% statt 42% auf einbehaltene Gewinne
              </div>
              <SubList title="Zusatzkosten" items={[
                { text: 'StB-Mehraufwand: +1.500-3.000 EUR/Jahr' },
                { text: 'Buchhaltungssoftware (DATEV): +300-800 EUR/Jahr' },
              ]} />
              <SubList title="Vorteile / Nachteile" items={[
                { text: 'Thesaurierung spart bis zu 14% Steuern', tone: 'pro' },
                { text: 'Genauerer Vermögensüberblick', tone: 'pro' },
                { text: '+1.500-3.800 EUR Mehrkosten/Jahr', tone: 'con' },
                { text: 'Strenge Abgabefristen (Bilanz + GuV)', tone: 'con' },
              ]} />
            </div>
          ) : (
            <div className="flex flex-col gap-3 sm:flex-row sm:gap-4">
              <div className="flex-[1.4] min-w-0">
                Doppelte Buchführung nach <span style={termStyle}>§ 238 HGB</span> - gilt immer<br />
                Jahresabschluss (Bilanz + GuV) jährlich erstellen<br />
                Pflicht zur Veröffentlichung im Bundesanzeiger
              </div>
              <SubList title="Zusatzkosten" items={[
                { text: 'Jahresabschluss-Erstellung: 2.000-5.000 EUR/Jahr' },
                { text: 'Laufende Buchführung: 200-600 EUR/Mon' },
                { text: 'Bundesanzeiger-Veröffentlichung: 50-200 EUR/Jahr' },
              ]} />
              <SubList title="Vorteile / Nachteile" items={[
                { text: 'Klare Trennung Privat/Betrieb', tone: 'pro' },
                { text: 'Professionelle Außenwirkung', tone: 'pro' },
                { text: 'Immer Pflicht - kein Opt-out', tone: 'con' },
                { text: 'Hoher Verwaltungsaufwand', tone: 'con' },
              ]} />
            </div>
          )}
        </div>
      )}
    </div>
  )
}
