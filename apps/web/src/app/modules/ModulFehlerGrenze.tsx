import { Component, type ErrorInfo, type ReactNode } from 'react'
import { istModulSchaltbar, schalteModul } from './runtime'

/**
 * Fehlergrenze um ein einzelnes Modul (Stabilitäts-Gate 4).
 *
 * Ohne diese Grenze reisst ein Modul, das beim Rendern bricht, den gesamten
 * React-Baum mit - das ist genau die Fehlerklasse, die ein Plugin-System sonst
 * mitbringt. Hier bleibt der Rest der Anwendung stehen: Navigation, Kopfzeile
 * und alle anderen Module funktionieren weiter.
 *
 * ⚠️ Bewusst KEIN automatisches Abschalten (Korrektur nach einem Vorfall am
 * 13.08.2026): Zuerst meldete diese Grenze den Fehler selbsttätig und das
 * Backend schaltete das Modul dauerhaft ab. Im Betrieb schaltete daraufhin ein
 * blosses Hot-Reload-Artefakt eines lang laufenden Dev-Servers zwei völlig
 * intakte Module ab - "Cannot read properties of null (reading 'useState')".
 * Nach einem Neustart des Servers rendern beide einwandfrei.
 *
 * Ein vorübergehender Fehler darf kein funktionierendes Modul dauerhaft
 * entfernen. Der Nutzer stünde sonst vor einer Anwendung, aus der Bereiche
 * ohne erkennbaren Grund verschwunden sind. Die Sicherheit liegt darin, dass
 * die Anwendung nicht mitbricht - nicht darin, dass etwas automatisch
 * verschwindet. Über das Abschalten entscheidet daher der Mensch.
 */

interface Props {
  modulId: string
  modulLabel: string
  children: ReactNode
}

interface State {
  fehler: Error | null
  schaltet: boolean
}

export class ModulFehlerGrenze extends Component<Props, State> {
  state: State = { fehler: null, schaltet: false }

  static getDerivedStateFromError(fehler: Error): Partial<State> {
    return { fehler }
  }

  componentDidCatch(fehler: Error, info: ErrorInfo): void {
    // Nur protokollieren. Kein Netzwerkaufruf, keine Zustandsänderung - siehe
    // die Begründung im Kopf dieser Datei.
    console.error(`[Modul ${this.props.modulId}] Renderfehler:`, fehler, info.componentStack)
  }

  private erneutVersuchen = () => {
    // Vollstaendiges Neuladen statt nur den Fehlerzustand zu leeren: bei einem
    // fehlgeschlagenen lazy-Import merkt sich React die abgelehnte Zusage im
    // Lazy-Objekt und wuerde denselben Fehler sofort erneut werfen. Genau
    // dieser Fall (veralteter Chunk nach einem Update) ist der haeufigste.
    window.location.reload()
  }

  private abschalten = async () => {
    this.setState({ schaltet: true })
    const ergebnis = await schalteModul(this.props.modulId, false)
    if (ergebnis === null) {
      // Kern-Module und unbekannte ids lassen sich nicht abschalten.
      this.setState({ schaltet: false })
      return
    }
    // Kein Sprung zur Startseite mehr: der ModulWaechter liegt innerhalb dieser
    // Grenze und beobachtet den Zustand. Sobald der Fehlerzustand hier fällt,
    // rendert er - und zeigt statt der defekten Komponente den Hinweis, dass
    // der Bereich abgeschaltet ist. Der Nutzer bleibt, wo er ist.
    this.setState({ fehler: null, schaltet: false })
  }

  render() {
    if (this.state.fehler === null) return this.props.children

    const knopf = {
      padding: '6px 12px',
      fontSize: 13,
      borderRadius: 6,
      border: '1px solid var(--color-border)',
      background: 'var(--color-surface)',
      color: 'var(--color-text-primary)',
      cursor: this.state.schaltet ? 'not-allowed' : 'pointer',
      opacity: this.state.schaltet ? 0.5 : 1,
    } as const

    return (
      <div style={{ padding: '32px 0', maxWidth: 640 }}>
        <h2 style={{ fontSize: 18, fontWeight: 600, color: 'var(--color-text-primary)', margin: 0 }}>
          {this.props.modulLabel} konnte nicht geladen werden
        </h2>
        <p style={{ color: 'var(--color-text-muted)', fontSize: 14, marginTop: 12, lineHeight: 1.6 }}>
          Alle anderen Bereiche arbeiten normal weiter. Häufig ist so ein Fehler
          vorübergehend - ein erneuter Versuch hilft meist. Bleibt er bestehen, lässt
          sich dieser Bereich abschalten, bis die Ursache behoben ist. Es gehen dabei
          keine Daten verloren.{!istModulSchaltbar(this.props.modulId)
            && ' Dieser Bereich gehört zum Kern und lässt sich nicht abschalten.'}
        </p>

        <div style={{ display: 'flex', gap: 8, marginTop: 16 }}>
          <button type="button" style={knopf} onClick={this.erneutVersuchen} disabled={this.state.schaltet}>
            Erneut versuchen
          </button>
          {/* Nur anbieten, wenn es auch wirken kann. Kern-Bereiche und solche
              ohne Backend-Eintrag liefen sonst in ein stilles 404. */}
          {istModulSchaltbar(this.props.modulId) && (
            <button type="button" style={knopf} onClick={this.abschalten} disabled={this.state.schaltet}>
              {this.state.schaltet ? 'Wird abgeschaltet…' : 'Bereich abschalten'}
            </button>
          )}
        </div>

        <pre
          style={{
            marginTop: 16,
            padding: 12,
            fontSize: 12,
            fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
            color: 'var(--color-text-muted)',
            background: 'var(--color-surface-raised)',
            overflowX: 'auto',
            whiteSpace: 'pre-wrap',
          }}
        >
          {this.state.fehler.message}
        </pre>
      </div>
    )
  }
}
