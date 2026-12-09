import { describe, expect, it } from 'vitest'
import type { CustomerReviewSummary } from './customerReview'
import {
  buildKlaerungsbestandMeldung,
  buildReviewProgress,
  buildReviewCompletionSummary,
  buildWooCommerceSyncMeldung,
  GRUND_FIBU_GESCHUETZT,
  collectReviewFocusCounts,
  describeReviewCompletion,
  mergeReviewFocusBaseline,
  resolveActiveReviewQueueCustomerId,
} from './customerReviewQueue'

function summary(overrides: Partial<CustomerReviewSummary> = {}): CustomerReviewSummary {
  return {
    customerId: 'cust-1',
    customerName: 'Erika Musterfrau',
    hasDuplicateReview: false,
    hasShaReview: false,
    critical: false,
    open: false,
    duplicateCount: 0,
    maxDuplicateConfidence: 0,
    urgencyScore: 0,
    urgencyLabel: 'Kein Prüffall',
    detailLabel: 'Keine offenen Datenqualitätsfälle',
    lastRelevantDate: null,
    shaStatusLabel: 'Kein zugeordnetes Produkt erkannt',
    ...overrides,
  }
}

describe('customer review queue helpers', () => {
  it('zaehlt offene Review-Foki korrekt', () => {
    const counts = collectReviewFocusCounts([
      summary({ open: true, hasShaReview: true, urgencyLabel: 'Produktversion fehlt' }),
      summary({ open: true, hasDuplicateReview: true, duplicateCount: 2, urgencyLabel: 'Dubletten prüfen' }),
      summary({ open: true, hasDuplicateReview: true, hasShaReview: true, critical: true, urgencyLabel: 'Kritisch' }),
    ])

    expect(counts).toEqual({
      open: 3,
      duplicate: 2,
      sha: 2,
      critical: 1,
    })
  })

  it('haelt pro Fokus die groesste Baseline und berechnet Fortschritt', () => {
    const baseline = mergeReviewFocusBaseline(
      { open: 5, duplicate: 3, sha: 4, critical: 1 },
      { open: 4, duplicate: 1, sha: 4, critical: 0 },
    )

    expect(baseline).toEqual({ open: 5, duplicate: 3, sha: 4, critical: 1 })

    const progress = buildReviewProgress(
      { open: 2, duplicate: 1, sha: 1, critical: 0 },
      baseline,
    )
    expect(progress.find(item => item.key === 'open')).toMatchObject({ total: 5, open: 2, done: 3 })
    expect(progress.find(item => item.key === 'sha')).toMatchObject({ total: 4, open: 1, done: 3 })
  })

  it('formuliert Abschlussmeldungen orientierend', () => {
    expect(describeReviewCompletion({
      focus: 'sha',
      pendingAfter: 4,
      nextCustomerName: 'Max Mustermann',
    })).toBe('Produktversion-Prüffall abgeschlossen. Weiter mit Max Mustermann.')

    expect(describeReviewCompletion({
      focus: 'duplicate',
      pendingAfter: 0,
    })).toBe('Dubletten-Prüffall abgeschlossen. Die Queue ist für diesen Fokus leer.')
  })

  it('baut klarere Abschluss-Feedbacks fuer Einzel- und Sammelaktionen', () => {
    expect(buildReviewCompletionSummary({
      focus: 'sha',
      pendingAfter: 3,
      nextCustomerName: 'Max Mustermann',
    })).toEqual({
      title: 'Produktversion-Prüffall abgeschlossen. Weiter mit Max Mustermann.',
      detail: '3 offene Produktversion-Fälle im aktuellen Filter.',
      note: 'Der nächste passende Prüffall ist bereits vorbereitet.',
    })

    expect(buildReviewCompletionSummary({
      focus: 'duplicate',
      pendingAfter: 2,
      processedCount: 4,
      blockedCount: 1,
    })).toEqual({
      title: 'Dubletten-Prüffall abgeschlossen. 2 offene Fälle bleiben in der Queue.',
      detail: '4 Dubletten-Fälle verarbeitet. 2 offen im aktuellen Filter.',
      note: '1 komplexe Fälle blieben unverändert und warten weiter auf Einzelfallprüfung.',
    })
  })

  it('haelt den aktiven Queue-Fall stabil oder springt weich weiter', () => {
    expect(resolveActiveReviewQueueCustomerId({
      queueIds: ['a', 'b', 'c'],
      previousQueueIds: ['a', 'b', 'c'],
      activeId: 'b',
    })).toBe('b')

    expect(resolveActiveReviewQueueCustomerId({
      queueIds: ['a', 'c'],
      previousQueueIds: ['a', 'b', 'c'],
      activeId: 'b',
    })).toBe('c')

    expect(resolveActiveReviewQueueCustomerId({
      queueIds: ['a', 'b'],
      previousQueueIds: ['a', 'b', 'c'],
      activeId: 'c',
    })).toBe('b')

    expect(resolveActiveReviewQueueCustomerId({
      queueIds: ['x', 'y'],
      previousQueueIds: [],
      activeId: null,
    })).toBe('x')
  })
})

describe('buildWooCommerceSyncMeldung', () => {
  const glatt = { orders_seen: 1039, created: 3, updated: 12, snapshots: 1039 }

  it('meldet einen glatten Lauf ohne Befunde', () => {
    const meldung = buildWooCommerceSyncMeldung(glatt)
    expect(meldung.befunde).toEqual([])
    expect(meldung.zusammenfassung).toContain('1.039 Einkäufe gelesen')
    expect(meldung.zusammenfassung).toContain('3 Kunden neu')
  })

  it('nennt neu angelegte Belege ohne Versandherkunft mit den echten Gründen', () => {
    // ⛔ Der Kern des Slice: dieser Zähler stand seit dem 21.08.2026 in der Antwort und
    // erreichte den Nutzer nie - die Seite zeigte jeden Lauf grün.
    const meldung = buildWooCommerceSyncMeldung({
      ...glatt,
      revenue_ohne_herkunft: 9,
      herkunft_gruende: { 'gemischte Bestellung': 6, 'Betragsgleichstand zwischen DE und AT': 3 },
    })
    expect(meldung.befunde).toHaveLength(1)
    expect(meldung.befunde[0]).toContain('9 neu angelegte Belege')
    expect(meldung.befunde[0]).toContain('Betragsgleichstand zwischen DE und AT: 3')
    expect(meldung.befunde[0]).toContain('gemischte Bestellung: 6')
  })

  it('behauptet NICHT, dass ein weiterer Sync nichts nachträgt', () => {
    // ⛔ Regressionsschutz: der Satz "ein Resync setzt das nicht nach" stammt aus der Zeit
    // vor Migration 099 und ist seit der Revalidierung falsch. Er hätte den Nutzer vom
    // Sync abgehalten, der die Herkunft gerade nachträgt (Codex-Review 26.08.2026, P2).
    const meldung = buildWooCommerceSyncMeldung({ ...glatt, revenue_ohne_herkunft: 1 })
    expect(meldung.befunde[0]).not.toMatch(/nicht nach|nicht nachtr/)
    expect(meldung.befunde[0]).toContain('bewertet sie neu')
  })

  it('zeigt eine wartende Aufteilung aus den Sendungen als Befund', () => {
    const meldung = buildWooCommerceSyncMeldung({
      ...glatt,
      herkunft_prueffaelle: [{
        bestellung: '1001', art: 'gemischt', verbindlich: false, gruende: [],
        teile: [{ herkunft: 'DE', netto: 120.00 }, { herkunft: 'AT', netto: 6300.00 }],
      }],
    })
    expect(meldung.befunde).toEqual([
      'Bestellung 1001: Aufteilung aus den Sendungen (Sendungen noch nicht versendet) '
      + '(DE 120,00 EUR netto, AT 6.300,00 EUR netto), bleibt offen bis zu den Teilbelegen.',
    ])
  })

  it('nennt angelegte Teilbelege in der Zusammenfassung und nicht als Befund', () => {
    const meldung = buildWooCommerceSyncMeldung({
      ...glatt,
      herkunft_prueffaelle: [{
        bestellung: '9820', art: 'gemischt', verbindlich: true, teilbelege: true, gruende: [],
        teile: [{ herkunft: 'DE', netto: 120.00 }, { herkunft: 'AT', netto: 6300.00 }],
      }],
    })
    expect(meldung.befunde).toEqual([])
    expect(meldung.zusammenfassung).toContain(
      'Bestellung 9820: Aufteilung aus den Sendungen (DE 120,00 EUR netto, AT 6.300,00 EUR netto),'
      + ' als Teilbelege angelegt.')
  })

  it('verspricht keine Teilbelege, wenn der Sync die Bestellung nie aufteilt', () => {
    const meldung = buildWooCommerceSyncMeldung({
      ...glatt,
      herkunft_prueffaelle: [{
        bestellung: '9840', art: 'gemischt', verbindlich: true, gruende: [],
        nicht_aufteilbar: 'Jahr gegen die FiBu abgestimmt',
        teile: [{ herkunft: 'DE', netto: 120.00 }, { herkunft: 'AT', netto: 6300.00 }],
      }],
    })
    expect(meldung.befunde).toEqual([
      'Bestellung 9840: Aufteilung aus den Sendungen (DE 120,00 EUR netto, AT 6.300,00 EUR netto),'
      + ' wird nicht automatisch aufgeteilt (Jahr gegen die FiBu abgestimmt), erst prüfen.',
    ])
  })

  it('meldet Prüffall und abweichende Teilbelege als Befunde', () => {
    const meldung = buildWooCommerceSyncMeldung({
      ...glatt,
      herkunft_prueffaelle: [
        { bestellung: '9803', art: 'prüffall', verbindlich: true, teile: [],
          gruende: ['Position 3 (Beispielprodukt D): Regel "de" in einer Sendung ab AT'] },
        { bestellung: '9824', art: 'teilbelege_abweichung', verbindlich: true, teile: [],
          gruende: ['Steuerdrift: die Bestellsumme weicht von der Summe der Teilbelege ab'] },
      ],
    })
    expect(meldung.befunde).toHaveLength(2)
    expect(meldung.befunde[0]).toContain('Bestellung 9803: Prüffall Versandherkunft (Position 3')
    expect(meldung.befunde[1]).toContain('Bestellung 9824: die Bestellung weicht von ihren Teilbelegen ab')
  })

  it('verspricht in KEINER Grundlage ein automatisches Nachtragen', () => {
    // ⛔ Die Invariante hinter drei Codex-Runden: die Meldung darf keine Heilbarkeit
    // behaupten, die sie aus den Daten nicht belegen kann. Von den vier Gründen löst nur
    // ein Teilfall sich durch Datenpflege - `gemischte Bestellung` und `Betragsgleichstand`
    // erst bei geänderter Bestellung, der Drittanbieter im kombinierten String gar nicht
    // automatisch, das FiBu-Jahr nie. Dieser Test prüft die Regel, nicht den Einzelfall:
    // KEIN Befundtext sagt zu, dass ein Lauf die Herkunft nachträgt.
    const lagen: Record<string, number>[] = [
      {},
      { 'gemischte Bestellung': 2 },
      { 'Betragsgleichstand zwischen DE und AT': 1 },
      { 'Position ohne Attributwert oder Drittanbieter': 3 },
      { [GRUND_FIBU_GESCHUETZT]: 4 },
      { 'gemischte Bestellung': 1, [GRUND_FIBU_GESCHUETZT]: 1 },
    ]
    for (const herkunft_gruende of lagen) {
      const meldung = buildWooCommerceSyncMeldung({
        ...glatt, revenue_ohne_herkunft: 5, herkunft_gruende,
      })
      // Der FiBu-Befund ist ausgenommen: dort IST eine konkrete Aussage belegbar, weil
      // der Schutz ausschliesslich die österreichische Zuordnung sperrt.
      for (const befund of meldung.befunde.filter(b => !b.includes('FiBu'))) {
        expect(befund, `Lage ${JSON.stringify(herkunft_gruende)}`)
          .not.toMatch(/trägt (sie|die Herkunft) nach|sobald die Bestellung sie hergibt/)
      }
    }
  })

  it('gibt ohne Aufschlüsselung nur die Zahl aus, ohne Einordnung zu raten', () => {
    // ⛔ Fehlt `herkunft_gruende`, ist unbekannt, welcher Anteil FiBu-geschützt ist. Eine
    // Zusage wäre dann geraten (Codex-Review 26.08.2026, Runde 3, P2).
    const meldung = buildWooCommerceSyncMeldung({ ...glatt, revenue_ohne_herkunft: 7 })
    expect(meldung.befunde).toHaveLength(1)
    expect(meldung.befunde[0]).toContain('7 neu angelegte Belege')
    expect(meldung.befunde[0]).not.toContain('(')
  })

  it('verspricht dem FiBu-geschützten Jahr KEINE automatische Heilung', () => {
    // ⛔ schreibfreigabe() sperrt 2023 bis 2025 dauerhaft - ein weiterer Lauf erzeugt wieder
    // fibu_protected. Die pauschale Nachtrag-Zusage hätte den Nutzer auf eine Heilung
    // warten lassen, die nicht kommen kann (Codex-Review 26.08.2026, P2).
    const meldung = buildWooCommerceSyncMeldung({
      ...glatt,
      revenue_ohne_herkunft: 4,
      herkunft_gruende: { [GRUND_FIBU_GESCHUETZT]: 4 },
    })
    expect(meldung.befunde).toHaveLength(1)
    expect(meldung.befunde[0]).toContain('gegen die FiBu abgestimmten Jahr')
    // ⛔ Der Schutz greift nur, wo AT im Spiel ist (`schreibfreigabe`: if AT in (alt, neu)).
    // Eine deutsche Herkunft trägt der nächste Lauf sehr wohl nach - ein früherer Text
    // behauptete hier pauschal, kein Lauf setze eine Herkunft, und verwies auf einen
    // Korrekturlauf, den es für neue Belege nicht gibt (Runde 4, P2).
    expect(meldung.befunde[0]).toContain('österreichische Zuordnung')
    expect(meldung.befunde[0]).not.toContain('Korrekturlauf')
  })

  it('trennt heilbare Gründe vom FiBu-Jahr in zwei Befunde', () => {
    const meldung = buildWooCommerceSyncMeldung({
      ...glatt,
      revenue_ohne_herkunft: 5,
      herkunft_gruende: { 'gemischte Bestellung': 3, [GRUND_FIBU_GESCHUETZT]: 2 },
    })
    expect(meldung.befunde).toHaveLength(2)
    expect(meldung.befunde[0]).toContain('3 neu angelegte Belege')
    expect(meldung.befunde[0]).toContain('gemischte Bestellung: 3')
    expect(meldung.befunde[0]).not.toContain('FiBu')
    expect(meldung.befunde[1]).toContain('2 neu angelegte Belege')
    expect(meldung.befunde[1]).toContain('FiBu abgestimmten Jahr')
  })

  it('kommt ohne gelieferte Gründe aus', () => {
    const meldung = buildWooCommerceSyncMeldung({ ...glatt, revenue_ohne_herkunft: 2 })
    expect(meldung.befunde).toHaveLength(1)
    expect(meldung.befunde[0]).toContain('2 neu angelegte Belege')
    expect(meldung.befunde[0]).not.toContain('()')
  })

  it('nennt den Herkunftskonflikt samt needs_review-Markierung', () => {
    const meldung = buildWooCommerceSyncMeldung({ ...glatt, revenue_herkunft_konflikte: 2 })
    expect(meldung.befunde).toHaveLength(1)
    expect(meldung.befunde[0]).toContain('2 bestehende Belege')
    expect(meldung.befunde[0]).toContain('needs_review')
  })

  it('nennt die Steuerdrift bereits eingeordneter Belege', () => {
    const meldung = buildWooCommerceSyncMeldung({ ...glatt, revenue_steuerdrift: 4 })
    expect(meldung.befunde).toHaveLength(1)
    expect(meldung.befunde[0]).toContain('4 bereits eingeordnete Belege')
  })

  it('sammelt mehrere Befunde und hängt Serverfehler hinten an', () => {
    const meldung = buildWooCommerceSyncMeldung({
      ...glatt,
      revenue_ohne_herkunft: 1,
      revenue_herkunft_konflikte: 2,
      revenue_steuerdrift: 3,
      errors: ['Bestellung 90042 ohne Kundenzuordnung'],
    })
    expect(meldung.befunde).toHaveLength(4)
    expect(meldung.befunde[3]).toBe('Bestellung 90042 ohne Kundenzuordnung')
  })

  it('behandelt fehlende Zähler einer älteren Antwort als null, nicht als Befund', () => {
    // Fehlt das Feld, kennt der Server die Zählung nicht - das ist kein Klärungsfall.
    const meldung = buildWooCommerceSyncMeldung(glatt)
    expect(meldung.befunde).toEqual([])
  })

  it('meldet einen Zählerstand von null nicht als Befund', () => {
    const meldung = buildWooCommerceSyncMeldung({
      ...glatt,
      revenue_ohne_herkunft: 0,
      revenue_herkunft_konflikte: 0,
      revenue_steuerdrift: 0,
      errors: [],
    })
    expect(meldung.befunde).toEqual([])
  })
})

describe('buildKlaerungsbestandMeldung', () => {
  const leer = {
    gesamt: 100,
    herkunft_offen: 0,
    herkunft_fibu_gesperrt: 0,
    herkunft_unbestimmt: 0,
    zu_pruefen: 0,
    steuerdrift: 0,
    steuerdrift_unbestimmt: 0,
  }

  it('darf "nichts offen" sagen, wenn keine Lage offen und keine unbestimmt ist', () => {
    // ⛔ Das ist die Aussage, die die Seite bis 26.08.2026 nicht treffen durfte, weil ihr
    // die Datengrundlage fehlte - die Zähler des Sync-Laufs können sie nicht tragen.
    const meldung = buildKlaerungsbestandMeldung(leer)
    expect(meldung.alsGeklaert).toBe(true)
    expect(meldung.zeilen).toHaveLength(0)
    expect(meldung.zusammenfassung).toContain('nichts offen gelassen')
  })

  it('gilt NICHT als geklärt, solange auch nur eine Lage unbestimmt ist', () => {
    // Ein fehlender Herkunftszustand bleibt unbestimmt, auch ohne offenen Konflikt.
    const unbestimmte = [
      { ...leer, herkunft_unbestimmt: 7 },
      { ...leer, steuerdrift_unbestimmt: 4 },
    ]

    for (const bestand of unbestimmte) {
      const meldung = buildKlaerungsbestandMeldung(bestand)
      expect(meldung.alsGeklaert, JSON.stringify(bestand)).toBe(false)
      expect(meldung.zeilen.length, JSON.stringify(bestand)).toBeGreaterThan(0)
    }
  })

  it('nennt jede offene Lage mit ihrer Zahl', () => {
    const meldung = buildKlaerungsbestandMeldung({
      ...leer, herkunft_offen: 3, zu_pruefen: 8, steuerdrift: 12,
    })
    expect(meldung.alsGeklaert).toBe(false)
    expect(meldung.zeilen).toHaveLength(3)
    expect(meldung.zeilen.join(' ')).toContain('3 Belege')
    expect(meldung.zeilen.join(' ')).toContain('8 Belege')
    expect(meldung.zeilen.join(' ')).toContain('12 Belege')
  })

  it('sagt in KEINER Lage eine automatische Auflösung zu', () => {
    // Dieselbe Regel wie beim Sync-Meldungstext, hier auf den Bestand angewandt: kein
    // Text darf den Nutzer auf eine Heilung warten lassen, die kein Lauf leisten kann.
    // Der Herkunfts-Befund nennt ausdrücklich die Bedingung ("nur, wenn sich die
    // Bestellung ... geändert hat") und ist deshalb keine Zusage.
    const lagen = [
      { ...leer, herkunft_offen: 1 },
      { ...leer, herkunft_unbestimmt: 1 },
      { ...leer, zu_pruefen: 1 },
      { ...leer, steuerdrift: 1 },
      { ...leer, steuerdrift_unbestimmt: 1 },
      { ...leer, herkunft_fibu_gesperrt: 1 },
    ]
    for (const bestand of lagen) {
      // Der FiBu-Befund ist ausgenommen, wie schon beim Sync-Meldungstext: dort IST eine
      // konkrete Aussage belegbar, weil die Sperre ausschliesslich die österreichische
      // Zuordnung betrifft und eine deutsche Herkunft der nächste Lauf nachträgt.
      for (const zeile of buildKlaerungsbestandMeldung(bestand).zeilen
        .filter(z => !z.includes('FiBu'))) {
        expect(zeile, JSON.stringify(bestand))
          .not.toMatch(/trägt (sie|das|die) nach|wird automatisch|löst sich von selbst/)
      }
    }
  })

  it('nennt in BEIDEN Lagen den Geltungsbereich der Zählung', () => {
    // Die Zählung des Syncs belegt keine vollständige Steuerklassifikation.
    for (const bestand of [leer, { ...leer, steuerdrift: 12 }]) {
      const meldung = buildKlaerungsbestandMeldung(bestand)
      expect(meldung.zusammenfassung, JSON.stringify(bestand))
        .toContain('Ob jeder Beleg steuerlich eingeordnet ist, sagt diese Zählung nicht')
    }
  })

  it('beziffert die Grundgesamtheit, aus der gezählt wurde', () => {
    // Ohne Bezugsgrösse ist "12 offen" nicht einzuordnen - 12 von 20 ist etwas anderes
    // als 12 von 100.
    const meldung = buildKlaerungsbestandMeldung({ ...leer, steuerdrift: 12 })
    expect(meldung.zusammenfassung).toContain('100')
    expect(meldung.zusammenfassung).toContain('ohne stornierte')
  })

  it('führt FiBu-gesperrte Belege als offen, nicht als geklärt', () => {
    // ⛔ Der Sync zählt genau diese Belege in `revenue_ohne_herkunft` und meldet den Lauf
    // deswegen als `partial`. Wären sie hier geklärt, meldete die Seite "nichts offen",
    // während derselbe Lauf sie als Befund anzeigt - zwei Sichten, zwei Antworten
    // (Codex-Review 26.08.2026, P1).
    const meldung = buildKlaerungsbestandMeldung({ ...leer, herkunft_fibu_gesperrt: 41 })
    expect(meldung.alsGeklaert).toBe(false)
    expect(meldung.zeilen).toHaveLength(1)
    expect(meldung.zeilen[0]).toContain('41 Belege')
    expect(meldung.zeilen[0]).toContain('Konto 240')
  })
})
