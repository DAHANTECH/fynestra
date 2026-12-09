import { describe, expect, it } from 'vitest'
import type { LueckeBeleg, LueckeGruppe, LueckeMusterZeile } from '@/lib/api/einnahmenKlaerung'
import { buildLueckeMeldung, formatiere, jahreText, musterBetrag } from './luecke'

const gruppe = (count = 0, netto = 0, ust: number | null = 0, extra: Partial<LueckeGruppe> = {}) =>
  ({ count, netto, ust, count_ohne_netto: 0, brutto_ohne_netto: null,
     netto_belege: count, netto_vollstaendig: true, ust_vollstaendig: true, ...extra })

const leer = {
  gesamt: gruppe(),
  bearbeitbar: gruppe(),
  fibu_abgestimmt: gruppe(),
  nicht_schreibbar: gruppe(),
  historisch: gruppe(),
  regime_grenze: '2021-01-01',
  fibu_jahre: [2023, 2024, 2025],
}

function beleg(teil: Partial<LueckeBeleg>): LueckeBeleg {
  return {
    id: 'b1', datum: '2026-05-04', jahr: 2026, rechnungsnummer: null, quelle: 'woocommerce',
    kunde: 'Kunde', land: 'DE', netto: 100, brutto: 119, ust: 19, satz: 0.19,
    bucket: 'de_regelsatz', bucket_label: 'Inland 19 %/7 %', zur_pruefung: false,
    beleg_land: null, land_abweichung: false,
    herkunft_zustand: null, fibu_abgestimmt: false, schreibbar: true, sperrgrund: null,
    in_sperre: true, ...teil,
  }
}

describe('buildLueckeMeldung', () => {
  it('meldet nichts offen, ohne eine Aussage über ALLE Belege zu machen', () => {
    // ⛔ Zweite Instanz derselben Klasse wie beim Klärungsbestand: ein Leersatz, der weiter
    // reicht als seine Daten. Bewusst herausgefiltert sind Null-Positionen und EU-B2C ohne
    // USt-IdNr mit 0 % - die tragen ebenfalls keine Behandlung, blockieren die UStVA aber
    // nicht (Codex-Review 26.08.2026, P2).
    const meldung = buildLueckeMeldung(leer)
    expect(meldung.alsGeklaert).toBe(true)
    expect(meldung.zeilen).toHaveLength(0)
    expect(meldung.zusammenfassung).toContain('erfüllt kein Beleg die Bedingungen')
    // ⛔ Der Satz macht KEINE Aussage über die Grundgesamtheit. Drei Anläufe waren zu weit:
    // "untererfasst" (Runde 7), "Gate ist frei" (Runde 8), "wartet auf eine Behandlung"
    // (Runde 9). Die Zählung sieht nur einen Ausschnitt.
    expect(meldung.zusammenfassung)
      .not.toMatch(/Gate ist frei|UStVA ist einreichbar|untererfasst|wartet auf/)
    expect(meldung.zusammenfassung).toContain('Im geprüften Zeitraum')
    expect(meldung.zusammenfassung).not.toMatch(/Jeder Einnahmebeleg|alle Belege/)
    // ⛔ Kein Satz behauptet, dass keine USt untererfasst ist - das Gate schliesst Lagen
    // bewusst aus, die trotzdem ungeklaert sein koennen (Runde 7, P2).
    expect(meldung.zusammenfassung).not.toMatch(/untererfasst|keine? Beleg untererfasst/)
    // Der Satz benennt seine Ausnahmen, statt still über sie hinwegzugehen.
    expect(meldung.zusammenfassung).toContain('Was die Prüfung ausnimmt')
  })

  it('addiert bearbeitbare und abgestimmte Belege NICHT zu einer Arbeitszahl', () => {
    // Erfundenes Beispiel: bearbeitbare und bereits abgestimmte Belege getrennt zählen.
    const meldung = buildLueckeMeldung({
      ...leer,
      gesamt: gruppe(15, 15000.5, 2850.1),
      bearbeitbar: gruppe(4, 4000.25, 760.05),
      fibu_abgestimmt: gruppe(11, 11000.00, 2090.05),
    })
    expect(meldung.alsGeklaert).toBe(false)
    expect(meldung.zeilen).toHaveLength(2)
    const [arbeit, abgestimmt] = meldung.zeilen
    expect(arbeit).toContain('4 Belege')
    expect(arbeit).toContain('heute aufgenommen werden kann')
    expect(abgestimmt).toContain('11 Belege')
    expect(abgestimmt).toContain('Konto 240')
    // Keine Zeile nennt die Summe 15 als abzuarbeitende Menge.
    for (const zeile of meldung.zeilen) {
      expect(zeile).not.toContain('15 Belege')
    }
  })

  it('behauptet für nicht schreibbare Belege KEINE Arbeit', () => {
    // ⛔ Codex-Review 26.08.2026, Runde 4, P2: `bearbeitbar` zählte vorher auch Belege, die
    // der Schreibpfad ablehnt (aktuell: AT-Warenherkunft) - die Kennzahl "Bearbeitbar"
    // täuschte damit mehr Arbeit vor, als tatsächlich aufnehmbar war. Diese Zeile macht die
    // dritte Gruppe sichtbar, statt sie zu verschweigen oder als Arbeit mitzuzählen.
    const meldung = buildLueckeMeldung({
      ...leer,
      gesamt: gruppe(3, 300, 57),
      bearbeitbar: gruppe(2, 200, 38),
      nicht_schreibbar: gruppe(1, 100, 19),
    })
    expect(meldung.zeilen).toHaveLength(2)
    const [arbeit, nichtSchreibbar] = meldung.zeilen
    expect(arbeit).toContain('2 Belege')
    expect(nichtSchreibbar).toContain('1 Belege')
    expect(nichtSchreibbar).not.toMatch(/aufgenommen werden kann|ist die Arbeit/)
    expect(nichtSchreibbar).toContain('Datenintegritäts')
  })

  it('behauptet für die abgestimmten Jahre KEINE Arbeit', () => {
    const meldung = buildLueckeMeldung({
      ...leer,
      gesamt: gruppe(11, 11000.00, 0),
      fibu_abgestimmt: gruppe(11, 11000.00, 0),
    })
    expect(meldung.zeilen).toHaveLength(1)
    expect(meldung.zeilen[0]).not.toMatch(/warten auf|kann heute|aufgenommen werden/)
    expect(meldung.zeilen[0]).toContain('entscheidet die Kanzlei')
  })

  it('weist historische Belege aus, zählt sie aber nicht gegen geklärt', () => {
    // Sie sind kein Rückstand, sondern ein abgeschlossenes Regime - sichtbar, aber keine
    // offene Arbeit. Ohne die Zeile wirkten 20 Belege wie verschwunden.
    const meldung = buildLueckeMeldung({
      ...leer, historisch: gruppe(20, 3000, 0),
    })
    expect(meldung.alsGeklaert).toBe(true)
    expect(meldung.zeilen).toHaveLength(1)
    expect(meldung.zeilen[0]).toContain('20 Belege')
    expect(meldung.zeilen[0]).toContain('keine offene Arbeit')
    expect(meldung.zeilen[0]).toContain('2021-01-01')
  })

  it('nennt die Regime-Grenze aus den Daten, nicht als feste Jahreszahl', () => {
    const meldung = buildLueckeMeldung({
      ...leer,
      regime_grenze: '2022-07-01',
      historisch: gruppe(5, 100, 0),
    })
    expect(meldung.zeilen[0]).toContain('2022-07-01')
  })
})

describe('musterBetrag', () => {
  const zeile = (teil: Partial<LueckeMusterZeile>): LueckeMusterZeile => ({
    bucket: 'de_regelsatz', label: 'Inland', count: 1,
    netto: 100, ust: 19, brutto_ohne_netto: null, count_ohne_netto: 0, ...teil,
  })

  it('gibt einen Beleg ohne Netto NICHT als 0,00 Euro aus', () => {
    // ⛔ Ein früherer Test verlangte hier netto 0 für einen Beleg, von dem 250 Euro brutto
    // bekannt sind, und schrieb den Fehler damit fest (Codex-Review 26.08.2026, P2).
    const betrag = musterBetrag(zeile({ netto: null, brutto_ohne_netto: 250, count_ohne_netto: 1 }))
    expect(betrag).toContain('250,00')
    expect(betrag).toContain('brutto')
    expect(betrag).not.toContain('0,00 €')
    expect(betrag).not.toContain('netto')
  })

  it('hält Netto und Brutto in einer gemischten Gruppe auseinander', () => {
    const betrag = musterBetrag(zeile({ netto: 100, brutto_ohne_netto: 250, count_ohne_netto: 1 }))
    expect(betrag).toContain('100,00')
    expect(betrag).toContain('netto')
    expect(betrag).toContain('250,00')
    expect(betrag).toContain('brutto')
  })

  it('gibt einen Strich aus, wenn kein Betrag bezifferbar ist', () => {
    expect(musterBetrag(zeile({ netto: null, brutto_ohne_netto: null }))).toBe('-')
  })
})

describe('formatiere', () => {
  it('gibt einen fehlenden Nettobetrag als Brutto aus und sagt das dazu', () => {
    // ⛔ Den Bruttobetrag stillschweigend als Netto auszugeben wäre eine erfundene Zahl.
    expect(formatiere.betrag(beleg({ netto: null, brutto: 250 }))).toContain('brutto')
    expect(formatiere.betrag(beleg({ netto: null, brutto: null }))).toBe('-')
  })

  it('zeigt einen fehlenden Steuersatz als Strich, nicht als 0 %', () => {
    // 0 % ist eine Aussage (steuerfrei), ein fehlender Satz ist keine.
    expect(formatiere.satz(null)).toBe('-')
    expect(formatiere.satz(0)).toBe('0 %')
    expect(formatiere.satz(0.19)).toBe('19 %')
  })
})

describe('Materialität in den Statussätzen', () => {
  it('nennt den bekannten Bruttobetrag, statt ihn zu verschweigen', () => {
    // ⛔ "5 Belege mit 100 EUR netto" koppelt eine Gesamtzahl an eine Summe, die nur drei
    // davon abdeckt (Codex-Review 26.08.2026, P2).
    const meldung = buildLueckeMeldung({
      ...leer,
      gesamt: gruppe(5, 100, 19, { count_ohne_netto: 2, brutto_ohne_netto: 500 }),
      bearbeitbar: gruppe(5, 100, 19, { count_ohne_netto: 2, brutto_ohne_netto: 500 }),
    })
    expect(meldung.zeilen[0]).toContain('500,00')
    expect(meldung.zeilen[0]).toContain('2 Belegen ohne bekanntes Netto')
    expect(meldung.zusammenfassung).toContain('500,00')
  })

  it('nennt eine unvollständige Summe "bekannter Teil", nicht "mindestens"', () => {
    // ⛔ "Mindestens" behauptet eine Untergrenze. Weder netto noch ust_amount sind auf
    // nichtnegative Werte beschränkt - ein unbekannter Wert kann eine Gutschrift sein, dann
    // ist die bekannte Summe grösser als die wahre (Codex-Review 26.08.2026, Runde 4, P2).
    const meldung = buildLueckeMeldung({
      ...leer,
      historisch: gruppe(20, 3000, 0, { netto_vollstaendig: false }),
    })
    expect(meldung.zeilen[0]).toContain('bekannter Teil')
    expect(meldung.zeilen[0]).not.toMatch(/mindestens|mind\./)
  })

  it('gibt gar keine USt-Zahl aus, wenn sie nicht alle Belege abdeckt', () => {
    // ⛔ Der frühere Zusatz "bekannter Teil, nicht jeder Beleg trägt einen Betrag" nannte einen
    // Grund, der meist nicht zutrifft: ein Beleg ohne bekanntes Netto TRÄGT seinen USt-Betrag,
    // das kanonische Aggregat lässt ihn nur aussen vor. Die Seite zeigte dann 0,00 Euro,
    // während die Tabelle 19,00 Euro nannte (Codex-Review 26.08.2026, Runde 5, P1).
    const meldung = buildLueckeMeldung({
      ...leer,
      gesamt: gruppe(3, 100, 0, { ust_vollstaendig: false }),
      bearbeitbar: gruppe(3, 100, 0, { ust_vollstaendig: false }),
    })
    expect(meldung.zusammenfassung).not.toContain('ausgewiesene USt')
    // ⛔ Der Grund ist der Ausschluss, nicht fehlende Summierbarkeit (Runde 9, P2).
    expect(meldung.zusammenfassung).toContain('geht in die USt-Summe ein')
    expect(meldung.zusammenfassung).not.toContain('lässt sich nicht')
    expect(meldung.zusammenfassung).not.toMatch(/mindestens|mind\./)
  })

  it('lässt den Nettobetrag weg, wenn kein einziger bekannt ist', () => {
    // ⛔ Das Aggregat liefert wegen COALESCE(SUM(netto), 0) auch dann 0, wenn überhaupt kein
    // Betrag beziffert ist - "20 Belege mit 0,00 Euro netto" wäre eine erfundene Zahl.
    const meldung = buildLueckeMeldung({
      ...leer,
      historisch: gruppe(20, 0, 0, { netto_belege: 0, netto_vollstaendig: false }),
    })
    expect(meldung.zeilen[0]).toContain('ohne bezifferbaren Nettobetrag')
    expect(meldung.zeilen[0]).not.toContain('0,00')
  })
})

describe('jahreText', () => {
  it('bildet die abgestimmten Jahre aus den Daten, nicht aus festem Text', () => {
    // ⛔ Eine zweite Jahresliste im UI würde die alte Periode behaupten, sobald sich die
    // SSOT ändert (Codex-Review 26.08.2026, P2).
    expect(jahreText([2023, 2024, 2025])).toBe('2023 bis 2025')
    expect(jahreText([2023, 2025])).toBe('2023, 2025')
    expect(jahreText([2023])).toBe('2023')
    expect(jahreText([])).toBe('keine')
  })

  it('zieht die Jahre der FiBu-Zeile aus fibu_jahre', () => {
    const meldung = buildLueckeMeldung({
      ...leer,
      fibu_jahre: [2024, 2025, 2026],
      gesamt: gruppe(1, 100, 19),
      fibu_abgestimmt: gruppe(1, 100, 19),
    })
    expect(meldung.zeilen[0]).toContain('2024 bis 2026')
    expect(meldung.zeilen[0]).not.toContain('2023')
  })
})

describe('leere Menge gegen unbekannten Betrag', () => {
  it('beziffert die leere Lage mit null, statt sie als unbezifferbar auszugeben', () => {
    // ⛔ "Es gibt nichts" ist nicht "es ist nichts bekannt". Die Summe der leeren Menge ist
    // bekannt und null - das kanonische Aggregat liefert für dasselbe Fenster ebenfalls 0
    // (Codex-Review 26.08.2026, Runde 6, P3).
    expect(formatiere.gruppe(gruppe(0, 0, 0, { netto_belege: 0 }))).toContain('0,00')
    expect(formatiere.gruppe(gruppe(0, 0, 0, { netto_belege: 0 }))).not.toContain('bezifferbar')
  })

  it('nennt den bekannten Bruttobetrag, auch wenn kein Netto bekannt ist', () => {
    // ⛔ Der betrag_unbekannt-Filter garantiert dort einen von null verschiedenen
    // Bruttobetrag. Ihn zu verschweigen, weil das Netto fehlt, ist der umgekehrte Fehler
    // zur erfundenen Nullsumme (Codex-Review 26.08.2026, Runde 6, P2).
    const lage = gruppe(1, 0, 0, {
      netto_belege: 0, count_ohne_netto: 1, brutto_ohne_netto: 250,
    })
    const meldung = buildLueckeMeldung({ ...leer, gesamt: lage, bearbeitbar: lage })
    expect(meldung.zeilen[0]).toContain('250,00')
    expect(meldung.zeilen[0]).toContain('brutto')
    expect(formatiere.gruppe(lage)).toContain('250,00')
  })
})

describe('historische Lage', () => {
  it('gibt die nicht erhobene USt als unbekannt aus, nicht als vollständig', () => {
    // ⛔ Die historische Query erhebt keine USt. `ust_vollstaendig=true` auf dem Default
    // hätte behauptet, die (fehlende) Summe decke alle Belege ab (Runde 7, P2).
    const meldung = buildLueckeMeldung({
      ...leer,
      historisch: gruppe(20, 3000, null, {
        netto_belege: 20, ust_vollstaendig: false, count_ohne_netto: 0,
      }),
    })
    expect(meldung.zeilen[0]).toContain('20 Belege')
    expect(meldung.zeilen[0]).not.toContain('USt')
  })
})
