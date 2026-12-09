import type { CustomerReviewSummary } from './customerReview'

export type ReviewProgressKey = 'open' | 'duplicate' | 'sha' | 'critical'

export interface ReviewFocusCounts {
  open: number
  duplicate: number
  sha: number
  critical: number
}

export interface ReviewProgressItem {
  key: ReviewProgressKey
  label: string
  total: number
  open: number
  done: number
  ratio: number
}

export interface ReviewCompletionSummary {
  title: string
  detail: string
  note: string | null
}

export function collectReviewFocusCounts(summaries: Iterable<CustomerReviewSummary>): ReviewFocusCounts {
  const counts: ReviewFocusCounts = {
    open: 0,
    duplicate: 0,
    sha: 0,
    critical: 0,
  }

  for (const summary of summaries) {
    if (summary.open) counts.open += 1
    if (summary.hasDuplicateReview) counts.duplicate += 1
    if (summary.hasShaReview) counts.sha += 1
    if (summary.critical) counts.critical += 1
  }

  return counts
}

export function mergeReviewFocusBaseline(
  baseline: ReviewFocusCounts | null,
  current: ReviewFocusCounts,
): ReviewFocusCounts {
  if (!baseline) return current
  return {
    open: Math.max(baseline.open, current.open),
    duplicate: Math.max(baseline.duplicate, current.duplicate),
    sha: Math.max(baseline.sha, current.sha),
    critical: Math.max(baseline.critical, current.critical),
  }
}

export function buildReviewProgress(
  current: ReviewFocusCounts,
  baseline: ReviewFocusCounts | null,
): ReviewProgressItem[] {
  const effectiveBaseline = mergeReviewFocusBaseline(baseline, current)
  const labels: Record<ReviewProgressKey, string> = {
    open: 'Offen',
    duplicate: 'Dubletten',
    sha: 'Produktversion',
    critical: 'Kritisch',
  }

  return (Object.keys(labels) as ReviewProgressKey[]).map(key => {
    const total = effectiveBaseline[key]
    const open = current[key]
    const done = Math.max(total - open, 0)
    return {
      key,
      label: labels[key],
      total,
      open,
      done,
      ratio: total > 0 ? done / total : 0,
    }
  })
}

export function describeReviewCompletion({
  focus,
  pendingAfter,
  nextCustomerName,
}: {
  focus: 'sha' | 'duplicate'
  pendingAfter: number
  nextCustomerName?: string | null
}) {
  const label = focus === 'sha' ? 'Produktversion-Prüffall' : 'Dubletten-Prüffall'
  if (nextCustomerName) {
    return `${label} abgeschlossen. Weiter mit ${nextCustomerName}.`
  }
  if (pendingAfter > 0) {
    return `${label} abgeschlossen. ${pendingAfter.toLocaleString('de-DE')} offene Fälle bleiben in der Queue.`
  }
  return `${label} abgeschlossen. Die Queue ist für diesen Fokus leer.`
}

export function buildReviewCompletionSummary({
  focus,
  pendingAfter,
  nextCustomerName,
  processedCount = 1,
  blockedCount = 0,
}: {
  focus: 'sha' | 'duplicate'
  pendingAfter: number
  nextCustomerName?: string | null
  processedCount?: number
  blockedCount?: number
}): ReviewCompletionSummary {
  const title = describeReviewCompletion({ focus, pendingAfter, nextCustomerName })
  const focusLabel = focus === 'sha' ? 'Produktversion-Fälle' : 'Dubletten-Fälle'
  const detail = processedCount > 1
    ? `${processedCount.toLocaleString('de-DE')} ${focusLabel} verarbeitet. ${pendingAfter.toLocaleString('de-DE')} offen im aktuellen Filter.`
    : `${pendingAfter.toLocaleString('de-DE')} offene ${focusLabel} im aktuellen Filter.`
  const note = blockedCount > 0
    ? `${blockedCount.toLocaleString('de-DE')} komplexe Fälle blieben unverändert und warten weiter auf Einzelfallprüfung.`
    : nextCustomerName
      ? `Der nächste passende Prüffall ist bereits vorbereitet.`
      : pendingAfter > 0
        ? 'Die Queue bleibt im aktuellen Filter offen.'
        : 'Für diesen Fokus ist im aktuellen Filter nichts mehr offen.'
  return { title, detail, note }
}

export function resolveActiveReviewQueueCustomerId({
  queueIds,
  previousQueueIds,
  activeId,
}: {
  queueIds: string[]
  previousQueueIds: string[]
  activeId: string | null
}) {
  if (queueIds.length === 0) return null
  if (activeId && queueIds.includes(activeId)) return activeId
  if (!activeId) return queueIds[0]

  const previousIndex = previousQueueIds.indexOf(activeId)
  if (previousIndex === -1) return queueIds[0]
  if (queueIds[previousIndex]) return queueIds[previousIndex]
  return queueIds[Math.max(0, queueIds.length - 1)]
}

/**
 * Der einzige Grund, der sich NICHT durch einen weiteren Sync auflöst: `schreibfreigabe()`
 * sperrt die automatische AT-Zuordnung in 2023 bis 2025 dauerhaft, ein erneuter Lauf
 * erzeugt also wieder `fibu_protected`. Er bekommt deshalb einen eigenen Befund statt der
 * Nachtrag-Zusage (Codex-Review 26.08.2026, P2).
 *
 * ⛔ Muss wörtlich zu `GRUND_FIBU_GESCHUETZT` in woocommerce_customer_sync.py passen -
 * dort steht der Wert ebenfalls als benannte Konstante, und ein Backend-Test hält ihn
 * fest. Passt er nicht mehr, fällt dieser Fall stillschweigend unter die falsche Zusage.
 */
export const GRUND_FIBU_GESCHUETZT = 'Jahr gegen die FiBu abgestimmt'

export interface KlaerungsbestandMeldung {
  /** Was die Datenbank über den Bestand hergibt - steht immer. */
  zusammenfassung: string
  /** Je offener oder unbestimmter Lage eine Zeile. Leer heisst: nichts offen. */
  zeilen: string[]
  /**
   * Nur true, wenn KEINE Lage offen UND KEINE unbestimmt ist. Erst dann darf der Aufrufer
   * eine Erfolgsfarbe setzen.
   */
  alsGeklaert: boolean
}

/**
 * Baut die Anzeige des offenen Klärungsbestands.
 *
 * ⛔ Der Grund für diese Funktion: bis 26.08.2026 kannte die Revenue-Seite nur die
 * Ereigniszähler eines Sync-Laufs. Die melden, was EIN Lauf verändert hat - ein zweiter
 * Sync ohne Änderung im Shop meldet 0 ohne Herkunft und 0 Steuerdrift, obwohl dieselben
 * Belege unverändert offen sind. Die Seite durfte deshalb bewusst kein "alles geklärt" mehr
 * zeigen (Codex-Review 26.08.2026, Runde 4, P1). Sie konnte es auch nicht: die Zahl gab es
 * nicht. Jetzt gibt es sie.
 *
 * ⛔ Jede Lage hat eine unbestimmte Zwillingszahl, und die zählt weder als geklärt noch als
 * offen. Ein fehlender Herkunftszustand wird auch ohne Konflikt nicht als geprüft gewertet.
 */
export function buildKlaerungsbestandMeldung(bestand: {
  gesamt: number
  herkunft_offen: number
  herkunft_fibu_gesperrt: number
  herkunft_unbestimmt: number
  zu_pruefen: number
  steuerdrift: number
  steuerdrift_unbestimmt: number
}): KlaerungsbestandMeldung {
  const n = (wert: number) => wert.toLocaleString('de-DE')
  const zeilen: string[] = []

  if (bestand.herkunft_offen > 0) {
    zeilen.push(
      `${n(bestand.herkunft_offen)} Belege haben keine Versandherkunft, obwohl eine `
      + 'Warenbewegung vorliegt. Der nächste Lauf bewertet sie neu, löst sie aber nur, wenn '
      + 'sich die Bestellung oder die Attributpflege im Shop geändert hat.',
    )
  }
  if (bestand.herkunft_fibu_gesperrt > 0) {
    // ⛔ Zählt als OFFEN, nicht als geklärt. Der Sync führt genau diese Belege in
    // `revenue_ohne_herkunft`, meldet den Lauf deswegen als `partial` und gibt ihnen einen
    // eigenen Befund. Sie hier zu verschweigen hiesse, dass die Seite "nichts offen"
    // meldet, während der Lauf denselben Beleg als Befund anzeigt (Codex-Review
    // 26.08.2026, P1).
    //
    // Der Text sagt zugleich, wie eng die Sperre wirklich ist: `schreibfreigabe()` greift
    // nur, wo AT im Spiel ist. Ergibt die Regel später eine deutsche Herkunft, trägt der
    // nächste Lauf sie ganz normal nach - das ist keine pauschale Heilungszusage, sondern
    // die Beschreibung der Sperre, und deshalb im Regel-Test ausgenommen wie schon beim
    // Sync-Meldungstext.
    zeilen.push(
      `${n(bestand.herkunft_fibu_gesperrt)} Belege liegen in einem gegen die FiBu `
      + 'abgestimmten Jahr (2023 bis 2025) und haben keine Versandherkunft. Gesperrt ist '
      + 'dort nur eine automatische österreichische Zuordnung, weil sie die Abstimmung '
      + 'gegen Konto 240 verschieben würde; ergibt die Regel eine deutsche Herkunft, trägt '
      + 'der nächste Lauf sie nach. Bleibt es bei Österreich, braucht es einen geprüften '
      + 'Korrekturlauf.',
    )
  }
  if (bestand.herkunft_unbestimmt > 0) {
    zeilen.push(
      `Für ${n(bestand.herkunft_unbestimmt)} Belege liegt keine Feststellung zur `
      + 'Versandherkunft vor. Sie gelten weder als geklärt noch als Lücke: aus einem '
      + 'fehlenden Zustand lässt sich nicht ableiten, dass jemand geprüft hat.',
    )
  }
  if (bestand.zu_pruefen > 0) {
    // ⛔ Der Text nennt KEINE Ursache als die eine. `needs_review` ist die projektweit
    // etablierte Markierung für "unklarer Fall, kein Raten"; der WooCommerce-Sync setzt sie
    // bei einem Herkunftskonflikt, andere Schreiber setzen sie aus anderen Gründen. Welcher
    // Grund an einem einzelnen Beleg hängt, weiss die Zählung nicht - eine pauschale
    // Aussage über heterogene Fälle war die Fehlerklasse, die den Sync-Meldepfad vier
    // Codex-Runden gekostet hat (Handoff 26.08.2026).
    zeilen.push(
      `${n(bestand.zu_pruefen)} Belege sind zur Prüfung markiert. Der WooCommerce-Sync `
      + 'setzt diese Markierung, wenn die Attributregel im Shop der Steuerkennzeichnung '
      + 'widerspricht, die der Beleg bereits trägt; welche Seite stimmt, entscheidet kein '
      + 'Sync.',
    )
  }
  if (bestand.steuerdrift > 0) {
    zeilen.push(
      `${n(bestand.steuerdrift)} Belege tragen eine steuerliche Einordnung, die für einen `
      + 'anderen Betrag vergeben wurde. Die Einordnung steht weiter, gilt aber nicht mehr '
      + 'für die heutige Zahl.',
    )
  }
  if (bestand.steuerdrift_unbestimmt > 0) {
    zeilen.push(
      `Für ${n(bestand.steuerdrift_unbestimmt)} eingeordnete Belege ist nicht festgehalten, `
      + 'zu welchem Betrag die Einordnung vergeben wurde. Ob ihr Betrag seither gewandert '
      + 'ist, lässt sich nicht feststellen und nicht rekonstruieren. Eine neue Einordnung '
      + 'hält den Betrag ab jetzt fest.',
    )
  }

  const alsGeklaert = zeilen.length === 0
  const zusammenfassung = alsGeklaert
    // ⛔ Der Satz nennt seinen Geltungsbereich, und das ist keine Floskel. Diese Zahlen
    // beantworten genau eine Frage: hat der WooCommerce-Sync etwas offen gelassen? Sie
    // beantworten nicht, ob jeder Beleg steuerlich eingeordnet ist. Auch eine
    // festgestellte Herkunft kann mit einer fehlenden Steuerklassifikation einhergehen.
    ? `Klärungsbestand: der WooCommerce-Sync hat nichts offen gelassen. Zu allen `
      + `${n(bestand.gesamt)} Belegen liegt eine Feststellung zu Herkunft, Prüfmarker und `
      + 'Bemessungsbasis vor. Ob jeder Beleg steuerlich eingeordnet ist, sagt diese Zählung '
      + 'nicht.'
    : `Klärungsbestand des WooCommerce-Syncs über alle Jahre, aus ${n(bestand.gesamt)} `
      + 'Belegen gezählt (ohne stornierte). Ob jeder Beleg steuerlich eingeordnet ist, sagt '
      + 'diese Zählung nicht:'
  return { zusammenfassung, zeilen, alsGeklaert }
}

export interface WooCommerceSyncMeldung {
  /** Was der Lauf getan hat - steht immer. */
  zusammenfassung: string
  /** Was danach offen ist. Leer heisst: der Lauf ist glatt durchgelaufen. */
  befunde: string[]
}

/**
 * Baut die Meldung nach einem WooCommerce-Sync.
 *
 * ⛔ Der Grund für diese Funktion: bis 26.08.2026 rendete die Revenue-Seite JEDEN
 * erfolgreichen Sync als grüne Bestätigung. Die Antwort trägt aber drei Zähler, an denen
 * fachliche Klärung hängt - neu angelegte Belege ohne Versandherkunft, bestehende Belege
 * mit widersprüchlicher Steuerkennzeichnung, und bereits eingeordnete Belege mit neuen
 * Beträgen. Keiner davon erreichte den Nutzer: der Frontend-Typ trug die Felder nicht,
 * und der Verbindungsstatus, in dem sie sonst landen, wird auf dieser Seite nicht
 * gezeigt. Ein Lauf, der Klärungsfälle hinterlässt, ist kein glatter Erfolg und darf
 * nicht so aussehen (Codex-Review 25.08.2026, Runde 8, P2).
 *
 * Die Zähler sind optional getypt, weil eine ältere API-Antwort sie nicht trägt - dann
 * gilt 0, nicht "unbekannt". Das ist hier zulässig: fehlende Felder heissen, dass der
 * Server die Zählung gar nicht kennt, nicht dass er sie verschweigt.
 *
 * ⛔ Kein Befundtext behauptet, ein weiterer Sync helfe nicht. Seit Migration 099
 * revalidiert `upsert_woocommerce_order_transactions` jeden Zustand, den ein Lauf selbst
 * abgeleitet hat, und trägt die Herkunft nach, sobald die Bestellung sie hergibt. Der
 * frühere Satz "ein Resync setzt das nicht nach" stammt aus der Zeit davor und war seit
 * dem Provenienz-Slice falsch (Codex-Review 26.08.2026, P2).
 */
export function buildWooCommerceSyncMeldung(data: {
  orders_seen: number
  created: number
  updated: number
  snapshots: number
  revenue_ohne_herkunft?: number
  revenue_herkunft_konflikte?: number
  revenue_steuerdrift?: number
  herkunft_gruende?: Record<string, number>
  herkunft_prueffaelle?: {
    bestellung: string
    art: string
    verbindlich?: boolean
    teilbelege?: boolean
    nicht_aufteilbar?: string | null
    teile: { herkunft: string; netto: number }[]
    gruende: string[]
  }[]
  errors?: string[]
}): WooCommerceSyncMeldung {
  const n = (wert: number) => wert.toLocaleString('de-DE')
  const zusammenfassung = `WooCommerce synchronisiert: ${n(data.orders_seen)} Einkäufe gelesen, `
    + `${n(data.created)} Kunden neu, ${n(data.updated)} aktualisiert, `
    + `${n(data.snapshots)} Einkaufsprofile gespeichert.`

  const befunde: string[] = []
  const ohneHerkunft = data.revenue_ohne_herkunft ?? 0
  const konflikte = data.revenue_herkunft_konflikte ?? 0
  const drift = data.revenue_steuerdrift ?? 0

  if (ohneHerkunft > 0) {
    // ⛔ Die Meldung behauptet KEINE Heilbarkeit. Von den vier Gründen löst nur ein
    // Teilfall sich durch Datenpflege im Shop - der fehlende Attributwert. `gemischte
    // Bestellung` und `Betragsgleichstand zwischen DE und AT` lösen sich erst, wenn sich
    // die BESTELLUNG ändert; `Position ohne Attributwert oder Drittanbieter` deckt auch
    // den Drittanbieter ab, den die Regel bewusst auf `MANUELL` abbildet; und das
    // FiBu-Jahr löst sich nie. Zwei Anläufe haben hier eine Zusage gegeben, die für den
    // jeweiligen Fall falsch war (Codex-Review 26.08.2026, Runden 2 und 3) - deshalb steht
    // jetzt nur, was für jeden dieser Fälle gilt: der nächste Lauf bewertet neu.
    const alle = { ...(data.herkunft_gruende ?? {}) }
    const fibuAnzahl = alle[GRUND_FIBU_GESCHUETZT] ?? 0
    delete alle[GRUND_FIBU_GESCHUETZT]
    // Ohne Aufschlüsselung bleibt der Gesamtzähler die einzige Aussage - dann steht die
    // Zahl ohne Gründe da, nicht eine geratene Einordnung.
    const uebrige = Object.keys(data.herkunft_gruende ?? {}).length === 0
      ? ohneHerkunft
      : Object.values(alle).reduce((summe, wert) => summe + wert, 0)
    const gruende = Object.entries(alle)
      .sort(([a], [b]) => a.localeCompare(b, 'de-DE'))
      .map(([grund, anzahl]) => `${grund}: ${n(anzahl)}`)
      .join(', ')
    if (uebrige > 0) {
      befunde.push(
        `${n(uebrige)} neu angelegte Belege haben keine Versandherkunft bekommen`
        + `${gruende ? ` (${gruende})` : ''}. Der nächste Lauf bewertet sie neu, löst sie `
        + 'aber nur, wenn sich die Bestellung oder die Attributpflege im Shop geändert hat.',
      )
    }
    if (fibuAnzahl > 0) {
      // ⛔ Der Schutz ist enger, als er klingt: `schreibfreigabe()` sperrt nur, wo AT im
      // Spiel ist (`if AT in (alt, neu)`). Ergibt die Regel später DE, trägt der nächste
      // Lauf sie ganz normal nach - `fibu_protected` ist revalidierbar. Ein früherer Text
      // hier verwies pauschal auf "den geprüften Korrekturlauf"; den gibt es für einen neu
      // eingefügten Beleg gar nicht (Codex-Review 26.08.2026, Runde 4, P2).
      befunde.push(
        `${n(fibuAnzahl)} neu angelegte Belege liegen in einem gegen die FiBu abgestimmten `
        + 'Jahr (2023 bis 2025). Gesperrt ist dort nur eine automatische österreichische '
        + 'Zuordnung, weil sie die Abstimmung gegen Konto 240 verschieben würde; ergibt die '
        + 'Regel eine deutsche Herkunft, trägt der nächste Lauf sie nach.',
      )
    }
  }

  if (konflikte > 0) {
    befunde.push(
      `${n(konflikte)} bestehende Belege: die Attributregel im Shop widerspricht der `
      + 'Steuerkennzeichnung, die der Beleg bereits trägt. Welche Seite stimmt, '
      + 'entscheidet der Sync nicht - er hat die Belege mit needs_review markiert.',
    )
  }
  if (drift > 0) {
    befunde.push(
      `${n(drift)} bereits eingeordnete Belege haben neue Beträge bekommen. Ihre `
      + 'steuerliche Einordnung bleibt stehen, gilt jetzt aber für eine andere Zahl.',
    )
  }
  // Aufteilungen und Prüffälle der Versandherkunft (P2-2, P2-5), in denselben Sätzen wie die
  // Meldung des Syncs (`prüffall_meldung`). Eine als Teilbelege angelegte Aufteilung ist erledigt
  // und gehört zur Zusammenfassung; alles andere wartet und ist ein Befund. Ohne diese Zeilen
  // stand die Aufteilung nur in der API-Antwort (Codex-Kettenreview 11.09.2026, P2).
  const euro = (wert: number) => wert.toLocaleString('de-DE', {
    minimumFractionDigits: 2, maximumFractionDigits: 2,
  })
  const angelegt: string[] = []
  for (const fall of data.herkunft_prueffaelle ?? []) {
    const entwurf = fall.verbindlich === false ? ' (Sendungen noch nicht versendet)' : ''
    if (fall.art === 'gemischt') {
      const teile = fall.teile.map((t) => `${t.herkunft} ${euro(t.netto)} EUR netto`).join(', ')
      const satz = `Bestellung ${fall.bestellung}: Aufteilung aus den Sendungen${entwurf} (${teile}),`
      if (fall.teilbelege) angelegt.push(`${satz} als Teilbelege angelegt.`)
      else if (fall.nicht_aufteilbar) {
        befunde.push(`${satz} wird nicht automatisch aufgeteilt (${fall.nicht_aufteilbar}), erst prüfen.`)
      } else befunde.push(`${satz} bleibt offen bis zu den Teilbelegen.`)
    } else if (fall.art === 'teilbelege_abweichung') {
      befunde.push(`Bestellung ${fall.bestellung}: die Bestellung weicht von ihren Teilbelegen ab `
        + `(${fall.gruende.join('; ')}); die Teilbeträge bleiben stehen und gehören erneut geprüft.`)
    } else {
      befunde.push(`Bestellung ${fall.bestellung}: Prüffall Versandherkunft${entwurf} `
        + `(${fall.gruende.join('; ')}).`)
    }
  }
  for (const fehler of data.errors ?? []) {
    befunde.push(fehler)
  }
  return { zusammenfassung: [zusammenfassung, ...angelegt].join(' '), befunde }
}
