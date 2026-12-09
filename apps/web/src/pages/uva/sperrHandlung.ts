import type { SperrGrund, TaxClassificationResponse } from '@/lib/api/taxReport'
import { einnahmenKlaerungLink, steuerpaketKlaerungLink, zeitraumParams } from '@/lib/period'
import type { SperrLage } from './uvaExport'

// Reine Logik für die Sperrmeldung im UVA-Tab: aus dem Sperrbefund der Periode (dieselbe Regel,
// die den Paketbau stoppt) wird je Grund eine Handlungsanweisung und, wo es in FYNESTRA eine
// Arbeitsseite gibt, ein Knopf dorthin. Zugeordnet wird über die feste Art des Grunds, nie über
// den Text.

export interface SperrHandlung {
  /** Der Grund, wie ihn das Backend formuliert. */
  text: string
  /** Was zu tun ist. */
  todo: string
  /** Arbeitsseite mit Periodenfilter; null, wenn es in FYNESTRA keine gibt. */
  knopf: { label: string; pfad: string } | null
}

const OHNE_SEITE = 'Eine Arbeitsseite dafür gibt es in FYNESTRA noch nicht.'
const BELEGABGLEICH = 'Den Vorbehalt hebt bisher der Belegabgleich auf.'

// Was je Ausgangsgrund zu klären ist, bevor der Umsatz eine Steuerbehandlung bekommt.
const AUSGANG_TODO: Record<string, { todo: string; label: string; ohneListe?: string }> = {
  ausgang_mit_ust: { todo: 'Jedem Umsatz eine Steuerbehandlung zuordnen.', label: 'Einnahmen einordnen' },
  ausgang_drittland: { todo: 'Ausfuhrnachweis prüfen und die Umsätze als Ausfuhr einordnen.', label: 'Ausfuhren einordnen' },
  ausgang_eu_ohne_ust: {
    todo: 'Klären, ob eine steuerfreie innergemeinschaftliche Lieferung (mit Gelangensnachweis) oder ein OSS-Umsatz vorliegt, dann einordnen.',
    label: 'Einnahmen einordnen',
    // Die Einnahmen-Klärung listet EU-Umsätze ohne USt nur bei Kunden mit USt-IdNr; ohne sie
    // ist eine steuerfreie ig. Lieferung nicht möglich (§ 6a UStG).
    ohneListe: 'Hat der Kunde eine gültige USt-IdNr, sie und sein Land beim Kunden dieser Rechnung im Kundenstamm '
      + 'nachtragen oder prüfen (bei einer Dublette zuerst zusammenführen); dann listet die Einnahmen-Klärung den '
      + 'Umsatz und der Knopf dorthin erscheint. Ohne USt-IdNr läuft die Einordnung bisher über den Belegabgleich.',
  },
}

function handlung(grund: SperrGrund, zeitraum: string): Omit<SperrHandlung, 'text'> {
  const ausgang = AUSGANG_TODO[grund.art]
  if (ausgang) {
    // Knopf nur, wenn das Backend gemessen hat, dass die Einnahmen-Klärung genau diese Umsätze
    // für dasselbe Fenster listet. Umsätze, die die Sperre nicht zählt, kennzeichnet die Seite.
    return grund.in_einnahmen_klaerung === true
      ? {
          todo: `${ausgang.todo} In der Einnahmen-Klärung; lässt sich ein Umsatz dort nicht einordnen, nennt die Liste den Grund. `
            + 'Umsätze, die die Sperre nicht zählt (etwa noch nicht bezahlte), sind dort gekennzeichnet.',
          knopf: { label: ausgang.label, pfad: einnahmenKlaerungLink(zeitraum) },
        }
      : {
          todo: ausgang.ohneListe
            ? `${ausgang.todo} Diese Umsätze stehen nicht in der Einnahmen-Klärung. ${ausgang.ohneListe}`
            : `${ausgang.todo} Diese Umsätze stehen nicht in der Einnahmen-Klärung; die Einordnung läuft bisher über den Belegabgleich.`,
          knopf: null,
        }
  }
  switch (grund.art) {
    case 'prüfvorbehalt':
    case 'prüfvorbehalt_13b':
      return { todo: `Die offene Frage zu diesen Belegen beantworten. ${BELEGABGLEICH} ${OHNE_SEITE}`, knopf: null }
    case 'klärungspunkt':
      return {
        todo: 'Den Punkt im Steuerpaket entscheiden oder das Versandhindernis aufheben.',
        knopf: grund.periode ? { label: 'Klärungspunkt öffnen', pfad: steuerpaketKlaerungLink(grund.periode) } : null,
      }
    case 'ausgang_at_ohne_meldung':
      return {
        todo: `Den Meldungsweg für die Lieferung ab Österreich klären (etwa in die Schweiz: österreichische UVA, Kanzlei); bis dahin bleibt der Umsatz offen. ${OHNE_SEITE}`,
        knopf: null,
      }
    case 'ausgang_zielland_abweichung':
      return {
        todo: `Das Zielland des Belegs an das Lieferland der Bestellung angleichen und die Steuerbehandlung dazu prüfen; das läuft bisher über den Belegabgleich. ${OHNE_SEITE}`,
        knopf: null,
      }
    case 'auslands_ust':
      return { todo: `Rechnung prüfen: ausländische Umsatzsteuer ist keine deutsche Vorsteuer. ${OHNE_SEITE}`, knopf: null }
    case 'land_unbekannt':
      return { todo: `Das Land des Lieferanten nachtragen. ${OHNE_SEITE}`, knopf: null }
    case 'fremdquelle':
      return { todo: `Die Rechnung aus DATEV oder LexOffice nachreichen; Belege ohne Belegquelle zählen nicht als Vorsteuer. ${OHNE_SEITE}`, knopf: null }
    case 'dublette':
      return { todo: `Prüfen, ob dieselbe Rechnung in beiden Belegquellen steht, und die doppelte entfernen. ${OHNE_SEITE}`, knopf: null }
    default:
      return { todo: `Diesen Punkt im Steuerpaket prüfen. ${OHNE_SEITE}`, knopf: null }
  }
}

/** Je Grund der Sperre Text, Handlungsanweisung und, falls vorhanden, der Knopf zur Arbeitsseite. */
export function sperrHandlungen(gruende: SperrGrund[], zeitraum: string): SperrHandlung[] {
  return gruende.map((grund) => ({ text: grund.text, ...handlung(grund, zeitraum) }))
}

/**
 * Daten einer Abfrage nur, wenn ihre Serverantwort nach `seit` abgeschlossen wurde, sonst null.
 *
 * Für den Klick auf ELSTER XML: ein abgebrochener Refetch (etwa beim Verlassen der Seite) gibt
 * den alten Cache-Stand ohne Fehler zurück; der zählt nicht als Prüfung. Gemessen am Zeitpunkt
 * der Antwort, nicht am Fehlerstatus.
 */
export function frischeAntwort<T>(
  ergebnis: { data: T | undefined; isError: boolean; dataUpdatedAt: number },
  seit: number,
): T | null {
  return !ergebnis.isError && ergebnis.data !== undefined && ergebnis.dataUpdatedAt >= seit ? ergebnis.data : null
}

/**
 * Stand der Paketsperre für den gewählten Zeitraum aus der Klassifikations-Abfrage.
 *
 * Freigabe gibt es nur mit einer geladenen Antwort genau dieser Periode. Eine Antwort für einen
 * anderen Zeitraum (etwa noch die vorherige Auswahl) gilt als nicht geladen, ein Fehler oder ein
 * fehlender Befund als Fehler - beides sperrt.
 */
export function sperrLageAus(
  zeitraum: string,
  abfrage: { isError: boolean; isFetching: boolean; data: TaxClassificationResponse | undefined },
): SperrLage {
  if (abfrage.isError) return { zustand: 'fehler' }
  const data = abfrage.data
  if (!data) return { zustand: 'lädt' }
  const soll = zeitraumParams(zeitraum)
  if (!soll) return { zustand: 'fehler' }
  const ist = data.period
  const passt = ist.scoped && ist.year === soll.year
    && (ist.month ?? null) === (soll.month ?? null)
    && (ist.quarter ?? null) === (soll.quarter ?? null)
  if (!passt) return { zustand: 'lädt' }
  if (!data.sperrbefund) return { zustand: 'fehler' }
  // Eine Freigabe aus dem Cache gilt nicht, solange neu abgefragt wird: nach einer Änderung
  // (invalidiert) kann die neue Antwort einen Sperrgrund bringen. Eine gecachte Sperre bleibt
  // sichtbar stehen, gesperrt ist die Datei in beiden Fällen.
  if (abfrage.isFetching && !data.sperrbefund.gesperrt) return { zustand: 'lädt' }
  return { zustand: 'geladen', befund: data.sperrbefund }
}
