import type {
  EinnahmenKlaerung, LueckeBeleg, LueckeGruppe, LueckeMusterZeile,
} from '@/lib/api/einnahmenKlaerung'

/**
 * Was die Seite über den Bestand sagen darf - als reine Funktion, damit es prüfbar ist.
 *
 * Offene Belege in bereits abgestimmten Jahren sind nicht automatisch bearbeitbar.
 * Beide Gruppen getrennt benennen, damit weder Arbeit vorgetäuscht noch eine Lücke
 * verschwiegen wird.
 */
export interface LueckeMeldung {
  /** Der Stand in einem Satz. Steht immer. */
  zusammenfassung: string
  /** Je Lage eine Zeile. Leer heisst: nichts offen. */
  zeilen: string[]
  /** Nur true, wenn KEINE Lage offen ist - weder bearbeitbar noch abgestimmt. */
  alsGeklaert: boolean
}

const eur = (wert: number) =>
  new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(wert)

const n = (wert: number) => wert.toLocaleString('de-DE')

/**
 * Die Materialität einer Lage als Satzteil.
 *
 * ⛔ Sobald Belege ohne bekanntes Netto dabei sind, koppelt "N Belege mit X netto" eine
 * Gesamtzahl an eine Summe, die nur einen Teil davon abdeckt, und verschweigt den bekannten
 * Bruttobetrag der übrigen (Codex-Review 26.08.2026, P2). Der Satz nennt dann beides.
 */
/** Setzt "mit ..." davor, wo eine Zahl steht - sonst bliebe "N Belege mit ohne ..." stehen. */
function satzteil(lage: LueckeGruppe): string {
  const text = materialitaet(lage)
  return text.startsWith('ohne') ? text : `mit ${text}`
}

function materialitaet(lage: LueckeGruppe): string {
  const teile: string[] = []
  // ⛔ Der Nettoteil entfällt, wenn kein einziger Betrag bekannt ist: das Aggregat liefert
  // wegen COALESCE(SUM(netto), 0) auch dann 0, und "N Belege mit 0,00 Euro netto" behauptete
  // eine beziffernde Null (Codex-Review 26.08.2026, Runde 5, P2).
  //
  // ⛔ Der BRUTTO-Teil hängt nicht daran. Der `betrag_unbekannt`-Filter garantiert dort einen
  // von null verschiedenen Bruttobetrag; ihn zu verschweigen, weil das Netto fehlt, ist der
  // umgekehrte Fehler zur erfundenen Nullsumme (Runde 6, P2). Ein früher Return über beide
  // Teile hatte genau das getan.
  if (lage.netto_belege !== 0 && lage.count_ohne_netto < lage.count) {
    // ⛔ Kein "mindestens". `ust_amount` und `netto` sind nicht auf nichtnegative Werte
    // beschränkt - ein unbekannter Wert kann eine Gutschrift sein, und dann ist die bekannte
    // Summe keine Untergrenze (Runde 4, P2). "bekannter Teil" sagt, was die Zahl ist.
    teile.push(`${eur(lage.netto)} netto${lage.netto_vollstaendig ? '' : ' (bekannter Teil)'}`)
  }
  if (lage.brutto_ohne_netto != null) {
    teile.push(
      `${eur(lage.brutto_ohne_netto)} brutto bei ${n(lage.count_ohne_netto)} Belegen ohne `
      + 'bekanntes Netto',
    )
  }
  if (teile.length === 0) return 'ohne bezifferbaren Betrag'
  return teile.join(' und ')
}

/** "2023 bis 2025" bei zusammenhängenden Jahren, sonst eine Aufzählung. */
export function jahreText(jahre: number[]): string {
  if (jahre.length === 0) return 'keine'
  const sortiert = [...jahre].sort((a, b) => a - b)
  const zusammenhaengend = sortiert.every((j, i) => i === 0 || j === sortiert[i - 1] + 1)
  if (sortiert.length > 1 && zusammenhaengend) {
    return `${sortiert[0]} bis ${sortiert[sortiert.length - 1]}`
  }
  return sortiert.join(', ')
}

export function buildLueckeMeldung(daten: {
  gesamt: LueckeGruppe
  bearbeitbar: LueckeGruppe
  fibu_abgestimmt: LueckeGruppe
  nicht_schreibbar: LueckeGruppe
  historisch: LueckeGruppe
  regime_grenze: string
  fibu_jahre: number[]
}): LueckeMeldung {
  const zeilen: string[] = []

  if (daten.bearbeitbar.count > 0) {
    zeilen.push(
      `${n(daten.bearbeitbar.count)} Belege ${satzteil(daten.bearbeitbar)} warten `
      + 'auf eine steuerliche Einordnung. Das ist die Arbeit, die heute aufgenommen werden '
      + 'kann.',
    )
  }
  if (daten.nicht_schreibbar.count > 0) {
    // ⛔ Diese Zeile behauptet KEINE Arbeit, wie die abgestimmten Jahre darunter - nur aus
    // einem anderen Grund: nicht die FiBu-Abstimmung sperrt, sondern eine Datenintegritäts-
    // Regel. Die Gruppe kann ZWEI verschiedene Ursachen mischen (österreichische
    // Warenherkunft, Migration 098; oder eine noch ungeklärte Warenherkunft ab 2026) - die
    // Zeile nennt beide statt eine als DIE Ursache zu behaupten. Der genaue Grund je Beleg
    // steht in der Tabelle (`sperrgrund`) (Codex-Review 26.08.2026, Runde 4/6, P2).
    zeilen.push(
      `${n(daten.nicht_schreibbar.count)} Belege ${satzteil(daten.nicht_schreibbar)} `
      + 'sind nicht abgestimmt, aber trotzdem nicht hier einzuordnen - eine Datenintegritäts-'
      + 'Regel verbietet die Zuordnung (österreichische Warenherkunft oder eine noch '
      + 'ungeklärte Warenherkunft). Sie sind offen, aber keine Arbeit für diese Seite.',
    )
  }
  if (daten.fibu_abgestimmt.count > 0) {
    // ⛔ Diese Zeile behauptet KEINE Arbeit. Eine nachträgliche Einordnung in 2023 bis 2025
    // verschöbe die Abstimmung gegen das Konto 240 der Kanzlei. Sie gehört sichtbar gemacht,
    // nicht abgearbeitet - und schon gar nicht mit der bearbeitbaren Lage verrechnet.
    zeilen.push(
      `${n(daten.fibu_abgestimmt.count)} Belege ${satzteil(daten.fibu_abgestimmt)} `
      + `liegen in den gegen die FiBu abgestimmten Jahren (${jahreText(daten.fibu_jahre)}). `
      + 'Sie sind offen, aber nicht ohne Weiteres nachzutragen: eine Einordnung dort '
      + 'verschiebt die Abstimmung gegen Konto 240. Was damit geschieht, entscheidet die '
      + 'Kanzlei, nicht diese Seite.',
    )
  }
  if (daten.historisch.count > 0) {
    zeilen.push(
      // ⛔ Auch hier kein "mindestens": das Aggregat zählt Belege ohne Netto mit, ohne ihre
      // Materialität zu erheben, und ein fehlender Betrag kann negativ sein. Die Zahl ist
      // ein bekannter Teil, keine Untergrenze.
      `${n(daten.historisch.count)} Belege ${daten.historisch.netto_belege === 0
        ? 'ohne bezifferbaren Nettobetrag'
        : `mit ${eur(daten.historisch.netto)} netto`
          + `${daten.historisch.netto_vollstaendig ? '' : ' (bekannter Teil)'}`} liegen vor `
      + `${daten.regime_grenze} und lassen sich mit den hinterlegten Steuersätzen gar nicht `
      + 'einordnen. Sie sind keine offene Arbeit und stehen deshalb nicht in der Liste.',
    )
  }

  // ⛔ `historisch` zählt NICHT gegen "geklärt". Diese Belege sind kein Rückstand, sondern ein
  // abgeschlossenes Regime - sie stehen als Zeile da, damit niemand sie für verschwunden hält.
  const alsGeklaert = daten.gesamt.count === 0
  const zusammenfassung = alsGeklaert
    // ⛔ Der Satz spricht nur über die Menge, die diese Seite kennt: Belege, die die deutsche
    // Ausgangs-USt untererfassen. Bewusst herausgefiltert sind Null-/0-Euro-Positionen und
    // EU-B2C ohne USt-IdNr mit 0 % - die tragen ebenfalls keine Behandlung, blockieren die
    // UStVA aber nicht. "Jeder Einnahmebeleg trägt eine Behandlung" wäre für sie falsch
    // (Codex-Review 26.08.2026, P2). Dieselbe Fehlerklasse hatte schon der
    // Klärungsbestand auf der Revenue-Seite: ein Leersatz, der weiter reicht als seine Daten.
    // ⛔ Der Satz sagt, was die PRÜFUNG ergeben hat - er sagt nichts über Belege. Drei
    // Anläufe waren zu weit: "kein Beleg untererfasst die deutsche USt" (Runde 7), "das
    // UStVA-Gate ist frei" (Runde 8, das Gate hat drei weitere Bedingungen und wird von
    // `assessEinreichbarkeit` in pages/tax-package/ustvaForm.ts entschieden), und "kein Beleg
    // wartet auf eine steuerliche Behandlung" (Runde 9 - ein bewusst ausgeschlossener
    // Inlandsbeleg ohne USt-Betrag und Satz wartet sehr wohl). Jede Aussage über die
    // Grundgesamtheit ist hier falsch, weil die Zählung nur einen Ausschnitt sieht.
    ? 'Im geprüften Zeitraum erfüllt kein Beleg die Bedingungen der Ausgangslücke. Was die '
      + 'Prüfung ausnimmt - Null- und 0-Prozent-Positionen, EU-B2C ohne USt-IdNr, alles vor '
      + 'der Regime-Grenze - sagt sie damit nicht. Ob die UStVA einreichbar ist, entscheidet '
      + 'das Steuerpaket, nicht diese Seite.'
    // ⛔ Die USt-Angabe entfällt, wenn sie nicht erhoben ist (`null`), statt als 0 Euro zu
    // erscheinen - das behauptete, auf diesen Belegen sei keine USt ausgewiesen.
    : `${n(daten.gesamt.count)} offene Ausgangsumsätze ${satzteil(daten.gesamt)}`
      // ⛔ Die USt-Angabe entfällt, sobald sie nicht alle gezählten Belege abdeckt. "Bekannter
      // Teil" war dafür der falsche Zusatz: er nennt einen Grund ("nicht jeder Beleg trägt
      // einen Betrag"), der im häufigeren Fall gar nicht zutrifft - ein Beleg ohne bekanntes
      // Netto trägt seinen USt-Betrag durchaus, das kanonische Aggregat lässt ihn nur aussen
      // vor. Die Seite zeigte dann "0,00 Euro ausgewiesene USt", während die Tabelle daneben
      // 19,00 Euro nennt (Codex-Review 26.08.2026, Runde 5, P1). Eine Summe, die nicht sagen
      // kann, worüber sie spricht, ist keine Aussage.
      + `${daten.gesamt.ust != null && daten.gesamt.ust_vollstaendig
        ? `, davon ${eur(daten.gesamt.ust)} ausgewiesene USt`
        : ''}. `
      // ⛔ Der Grund ist der Ausschluss, nicht fehlende Summierbarkeit: ein Beleg ohne
      // bekanntes Netto TRÄGT oft einen USt-Betrag, das kanonische Aggregat lässt ihn nur
      // aussen vor. "Lässt sich nicht summieren" behauptete etwas über die Daten, obwohl es
      // eine Regel der Auswertung ist (Codex-Review 26.08.2026, Runde 9, P2).
      + `${daten.gesamt.ust_vollstaendig
        ? ''
        : 'Nicht jeder dieser Belege geht in die USt-Summe ein: Belege ohne bekanntes Netto '
          + 'bleiben dort aussen vor, und wo kein Betrag hinterlegt ist, gibt es nichts zu '
          + 'summieren. '}`
      + 'Sie tragen keine steuerliche Behandlung und sind in keinem anderen Ledger geführt:'
  return { zusammenfassung, zeilen, alsGeklaert }
}

/**
 * Fasst die Belege nach Klärungsmuster zusammen.
 *
 * Die Gruppen kommen aus dem Backend als `bucket`/`bucket_label` mit - sie hier neu zu
 * benennen hiesse, dieselbe Einteilung zweimal zu pflegen.
 */
/**
 * Der Betrag einer Muster-Zeile, mit der Herkunft der Zahl.
 *
 * ⛔ Die Zeilen kommen fertig gerechnet aus dem Backend. Diese Datei bildet KEINE Summe mehr:
 * `Intl.NumberFormat` rundet die halbe Cent-Grenze nach oben (0,015 zu 0,02), Pythons `round`
 * zur geraden Ziffer (0,01) - eine im Frontend gebildete Summe widerspräche dem kanonischen
 * Aggregat für dieselben Zeilen (Codex-Review 26.08.2026, Runde 3, P2). Formatiert wird nur,
 * was schon entschieden ist.
 */
export function musterBetrag(zeile: LueckeMusterZeile): string {
  if (zeile.netto != null && zeile.brutto_ohne_netto != null) {
    return `${eur(zeile.netto)} netto + ${eur(zeile.brutto_ohne_netto)} brutto`
  }
  if (zeile.netto != null) return eur(zeile.netto)
  if (zeile.brutto_ohne_netto != null) return `${eur(zeile.brutto_ohne_netto)} brutto`
  return '-'
}

/** Zahlenformate der Seite an einer Stelle, damit Tabelle und Meldung gleich aussehen. */
export const formatiere = {
  eur,
  /** ⛔ Ein fehlender USt-Betrag ist keine ausgewiesene Null. */
  ust: (wert: number | null) => (wert == null ? '-' : eur(wert)),
  /** Materialität einer Lage: bekanntes Netto, und getrennt davon bekanntes Brutto. */
  gruppe: (lage: LueckeGruppe) => {
    const teile: string[] = []
    // ⛔ Die leere Menge zuerst: ihre Summe ist bekannt und null. Sie mit "nicht bezifferbar"
    // zu beschriften verwechselte "es gibt nichts" mit "es ist nichts bekannt"
    // (Codex-Review 26.08.2026, Runde 6, P3).
    if (lage.count === 0) return eur(0)
    if (lage.netto_belege === 0 && lage.brutto_ohne_netto == null) return 'nicht bezifferbar'
    if (lage.netto_belege !== 0 && lage.count_ohne_netto < lage.count) {
      teile.push(`${eur(lage.netto)} netto${lage.netto_vollstaendig ? '' : ' (bekannter Teil)'}`)
    }
    if (lage.brutto_ohne_netto != null) {
      teile.push(`${eur(lage.brutto_ohne_netto)} brutto (${lage.count_ohne_netto} ohne Netto)`)
    }
    return teile.length > 0 ? teile.join(' + ') : 'Betrag nicht bezifferbar'
  },
  satz: (wert: number | null) =>
    wert == null ? '-' : `${(wert * 100).toLocaleString('de-DE', { maximumFractionDigits: 2 })} %`,
  betrag: (beleg: LueckeBeleg) =>
    // ⛔ Fehlt netto, ist der Bruttobetrag alles, was bekannt ist. Ihn als Netto auszugeben
    // wäre eine erfundene Zahl; die Herkunft steht deshalb dabei.
    beleg.netto != null ? eur(beleg.netto)
      : beleg.brutto != null ? `${eur(beleg.brutto)} brutto` : '-',
}

export type { EinnahmenKlaerung }
