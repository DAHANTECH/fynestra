import { useState } from 'react'
import { schalteModul, type ModulLaufzeit } from '@/app/modules/runtime'
import { useModulZustand } from '@/app/modules/useModulZustand'

/**
 * Module dieser Instanz ein- und ausschalten.
 *
 * Die Liste kommt aus dem beim Start geladenen Laufzeit-Zustand. Nach dem
 * Schalten wird die Seite neu geladen: Routen und Navigation werden einmalig
 * beim Start aus der Registry abgeleitet, ein Neuaufbau zur Laufzeit wäre
 * deutlich aufwendiger als ein Reload und brächte keinen Nutzen.
 */

/**
 * Schalter im Toggle-Stil.
 *
 * Der Zustand wird über die FORM getragen (Position des Knopfes), nicht über
 * eine eingefärbte Fläche - so verlangt es die Gestaltungsregel für
 * interaktive Zustände. `role="switch"` plus `aria-checked` macht ihn für
 * Tastatur und Screenreader gleichwertig bedienbar.
 */
function Schalter({
  an, ausgegraut, beschriftung, onClick,
}: {
  an: boolean
  ausgegraut: boolean
  /** Benennt nur das Objekt - den Zustand traegt aria-checked. Ein
   * wechselnder Name ("einschalten"/"abschalten") wuerde vom Screenreader
   * zusammen mit dem Zustand vorgelesen und klaenge widerspruechlich. */
  beschriftung: string
  onClick: () => void
}) {
  const BREITE = 40
  const HOEHE = 22
  const KNOPF = 16
  const rand = (HOEHE - KNOPF) / 2

  return (
    <button
      type="button"
      role="switch"
      aria-checked={an}
      aria-label={beschriftung}
      disabled={ausgegraut}
      onClick={onClick}
      style={{
        position: 'relative',
        width: BREITE,
        height: HOEHE,
        flexShrink: 0,
        padding: 0,
        // --color-accent gibt es in diesem Projekt NICHT (nur --color-accent-text);
        // die Fassung davor loeste ins Leere auf und alle Schalter sahen gleich aus.
        // primary-500 folgt der eingestellten Akzentfarbe, border-strong ist ein
        // deutlich sichtbares Grau - der Kontrast traegt den Zustand auf einen Blick.
        border: an ? '1px solid var(--color-primary-600)' : '1px solid var(--color-border-strong)',
        borderRadius: HOEHE / 2,
        background: an ? 'var(--color-primary-500)' : 'var(--color-border-strong)',
        cursor: ausgegraut ? 'not-allowed' : 'pointer',
        opacity: ausgegraut ? 0.4 : 1,
        transition: 'background 120ms ease',
      }}
    >
      <span
        style={{
          position: 'absolute',
          top: rand,
          left: an ? BREITE - KNOPF - rand - 1 : rand,
          width: KNOPF,
          height: KNOPF,
          borderRadius: '50%',
          background: '#ffffff',
          boxShadow: '0 1px 2px rgba(0,0,0,.25)',
          transition: 'left 120ms ease',
        }}
      />
    </button>
  )
}

export function ModulVerwaltung({ onToast }: { onToast: (msg: string, type?: 'success' | 'error') => void }) {
  // Direkt aus der gemeinsamen Quelle - kein eigener Zustand, der auseinanderlaufen kann.
  const module = useModulZustand()
  const [laufend, setLaufend] = useState<string | null>(null)

  if (module.length === 0) {
    return (
      <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>
        Der Modul-Zustand konnte nicht geladen werden. Solange das so ist, sind alle
        Module aktiv - die Anwendung schaltet im Zweifel nichts ab.
      </p>
    )
  }

  const umschalten = async (m: ModulLaufzeit) => {
    // Zweiter Klick während eines laufenden Schaltvorgangs würde zwei Requests
    // parallel fahren; das anschliessende Neuladen käme dem zweiten zuvor.
    if (laufend !== null) return
    setLaufend(m.id)
    const neu = await schalteModul(m.id, !m.aktiv)
    setLaufend(null)
    if (neu === null) {
      onToast(`${m.titel} konnte nicht umgeschaltet werden`, 'error')
      return
    }
    onToast(`${m.titel} ${m.aktiv ? 'abgeschaltet' : 'eingeschaltet'}`)
    // Kein Neuladen mehr: Navigation und Wächter beobachten den Zustand über
    // `useModulZustand` und ziehen von selbst nach.
  }

  const schaltbar = module.filter(m => !m.kern)
  const kern = module.filter(m => m.kern)

  return (
    <div className="flex flex-col gap-4" style={{ maxWidth: 720 }}>
      <p className="text-sm" style={{ color: 'var(--color-text-muted)', lineHeight: 1.6 }}>
        Abgeschaltete Module verschwinden aus der Navigation und sind nicht mehr aufrufbar.
        Es gehen dabei keine Daten verloren - beim Wiedereinschalten ist alles unverändert da.
      </p>

      <div className="flex flex-col">
        {schaltbar.map((m, i) => (
          <div
            key={m.id}
            className="flex items-center justify-between gap-4 py-3"
            style={{ borderTop: i === 0 ? 'none' : '1px solid var(--color-border)' }}
          >
            <div className="flex flex-col gap-1">
              {/* Abgeschaltetes wird gedaempft dargestellt - so ist der Zustand
                  auch beim Ueberfliegen der Liste sichtbar, nicht nur am Schalter. */}
              <span
                className="text-sm font-medium"
                style={{ color: m.aktiv ? 'var(--color-text-primary)' : 'var(--color-text-muted)' }}
              >
                {m.titel}
              </span>
              {!m.sperrt_api && (
                <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                  Schaltet nur die Oberfläche ab, die Schnittstelle bleibt erreichbar
                </span>
              )}
              {/* Der Router des Moduls liess sich beim Start nicht laden. Das
                  System schaltet bewusst NICHT selbst ab (eine Automatik hat im
                  August 2026 zwei intakte Module stillgelegt), also ist dieser
                  Hinweis das einzige Signal, das den Menschen erreicht. */}
              {m.stoerung && (
                <span className="text-xs" style={{ color: 'var(--color-warning)' }}>
                  Gestört: Schnittstelle nicht geladen ({m.stoerung}). Der Bereich ist
                  eingeschaltet, aber ohne Backend.
                </span>
              )}
            </div>
            <Schalter
              an={m.aktiv}
              ausgegraut={laufend !== null}
              beschriftung={m.titel}
              onClick={() => umschalten(m)}
            />
          </div>
        ))}
      </div>

      {kern.length > 0 && (
        <div className="flex flex-col gap-1 pt-2">
          <h3 className="text-[11px] uppercase tracking-wide font-semibold" style={{ color: 'var(--color-text-muted)' }}>
            Nicht abschaltbar
          </h3>
          <p className="text-xs" style={{ color: 'var(--color-text-muted)', lineHeight: 1.6 }}>
            {kern.map(m => m.titel).join(', ')} - ohne diese Bereiche ließen sich die
            Einstellungen nicht mehr erreichen und die Anwendung nicht mehr bedienen.
          </p>
        </div>
      )}
    </div>
  )
}
