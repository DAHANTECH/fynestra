import { describe, it, expect } from 'vitest'
import { buildFristenplan, planAusQuelle, artAusQuellId, quelleErledigt, type FristenProfil } from './fristen'

// §108-/Feiertags-Primitive (Computus, naechsterWerktag) sind in @/lib/feiertage
// ausgelagert und dort getestet (feiertage.test.ts). Hier nur die Kalender-Domaenenlogik.

// Erfundenes Testprofil von Beispiel (BE): monatliche UVA + Dauerfrist, OSS + GewSt aktiv.
const BEISPIELPROFIL: FristenProfil = {
  ust_rhythm: 'm',
  kleinunternehmer_19: 0,
  dauerfristverlaengerung_aktiv: 1,
  oss_aktiv: 1,
  gewst_active: 1,
  bundesland: 'BE',
  st_nr_at: '00 000/0000.0',
}

describe('buildFristenplan - UVA monatlich + Dauerfrist (Beispiel 2026)', () => {
  const plan = buildFristenplan(BEISPIELPROFIL, 2026)
  const uva = plan.events.filter((e) => e.kind === 'uva')

  it('liefert genau 12 UVA-Termine mit Faelligkeit in 2026 (Nov-Vorjahr bis Okt)', () => {
    expect(uva).toHaveLength(12)
    expect(uva.every((e) => e.faellig.startsWith('2026-'))).toBe(true)
  })

  it('die Dezember-UVA des Vorjahres ist erst im Folgejahr faellig (Jahreswechsel)', () => {
    const dez = uva.find((e) => e.zeitraum === 'Dezember 2025')
    expect(dez?.faellig).toBe('2026-02-10') // +2 Monate, Dienstag, kein Shift
    expect(dez?.verschoben).toBe(false)
  })

  it('die November-UVA des Vorjahres faellt auf Samstag und wird verschoben', () => {
    const nov = uva.find((e) => e.zeitraum === 'November 2025')
    expect(nov?.faellig).toBe('2026-01-12')
    expect(nov?.verschoben).toBe(true)
    expect(nov?.faelligGesetzlich).toBe('2026-01-10')
    expect(nov?.verschiebungsgrund).toBe('Samstag')
  })

  it('Maerz-UVA (faellig 10.05., Sonntag) wird auf Montag verschoben', () => {
    const mrz = uva.find((e) => e.zeitraum === 'März 2026')
    expect(mrz?.faellig).toBe('2026-05-11')
    expect(mrz?.verschiebungsgrund).toBe('Sonntag')
  })

  it('die Rechtsgrundlage nennt die Dauerfristverlaengerung', () => {
    expect(uva[0].rechtsgrundlage).toContain('Dauerfristverlaengerung')
    expect(uva[0].kanal).toContain('Finanzamt')
  })
})

describe('buildFristenplan - OSS (kein Werktags-Shift)', () => {
  const oss = buildFristenplan(BEISPIELPROFIL, 2026).events.filter((e) => e.kind === 'oss')

  it('liefert 4 OSS-Termine (Q4-Vorjahr bis Q3) mit festen EU-Daten', () => {
    expect(oss.map((e) => e.faellig).sort()).toEqual([
      '2026-01-31', // Q4/2025
      '2026-04-30', // Q1/2026
      '2026-07-31', // Q2/2026
      '2026-10-31', // Q3/2026
    ])
  })

  it('verschiebt NICHT, auch wenn die Frist auf einen Samstag faellt (31.01. + 31.10. = Sa)', () => {
    const samstagstermine = oss.filter((e) => e.faellig === '2026-01-31' || e.faellig === '2026-10-31')
    expect(samstagstermine).toHaveLength(2)
    expect(samstagstermine.every((e) => e.verschoben === false)).toBe(true)
  })

  it('weist BZSt als Kanal und §18j als Grundlage aus', () => {
    expect(oss[0].kanal).toContain('BZSt')
    expect(oss[0].rechtsgrundlage).toContain('§18j')
  })
})

describe('buildFristenplan - GewSt-Vorauszahlung (§108-Shift)', () => {
  const gewst = buildFristenplan(BEISPIELPROFIL, 2026).events.filter((e) => e.kind === 'gewst_vz')

  it('liefert 4 Quartalstermine, Wochenend-Termine auf Montag verschoben', () => {
    const byZeitraum = Object.fromEntries(gewst.map((e) => [e.zeitraum, e.faellig]))
    expect(byZeitraum['Q1 2026']).toBe('2026-02-16') // 15.02 So -> Mo
    expect(byZeitraum['Q2 2026']).toBe('2026-05-15') // Fr, kein Shift
    expect(byZeitraum['Q3 2026']).toBe('2026-08-17') // 15.08 Sa -> Mo
    expect(byZeitraum['Q4 2026']).toBe('2026-11-16') // 15.11 So -> Mo
  })
})

describe('buildFristenplan - Sortierung & Gesamtmenge', () => {
  const plan = buildFristenplan(BEISPIELPROFIL, 2026)
  it('enthaelt laufende DE-Termine, AT-Termine und Jahreserklaerungen, nach Faelligkeit sortiert', () => {
    expect(plan.events).toHaveLength(30)
    const faellig = plan.events.map((e) => e.faellig)
    expect([...faellig].sort()).toEqual(faellig)
  })
})

describe('buildFristenplan - aus altem Beispiel-Steuerkalender uebernommene Termine', () => {
  it('uebernimmt AT-UVA plus interne Datenfristen inklusive Q4 des Vorjahres', () => {
    const plan = buildFristenplan(BEISPIELPROFIL, 2026)
    const atUva = plan.events.filter((e) => e.kind === 'at_uva')
    const atDaten = plan.events.filter((e) => e.kind === 'at_datenfrist')
    expect(atUva.map((e) => `${e.zeitraum}:${e.faellig}`)).toEqual([
      'Q4 2025:2026-02-16',
      'Q1 2026:2026-05-15',
      'Q2 2026:2026-08-17',
      'Q3 2026:2026-11-16',
    ])
    expect(atDaten.map((e) => `${e.zeitraum}:${e.faellig}`)).toEqual([
      'Q4 2025:2026-02-10',
      'Q1 2026:2026-05-10',
      'Q2 2026:2026-08-10',
      'Q3 2026:2026-11-10',
    ])
  })

  it('zeigt Jahreserklaerungen mit Steuerberater-Frist fuer VZ 2024 am 30.04.2026', () => {
    const plan = buildFristenplan(BEISPIELPROFIL, 2026)
    const jahres = plan.events.filter((e) => e.periodeArt === 'jahr')
    expect(jahres.map((e) => `${e.kind}:${e.zeitraum}:${e.faellig}`)).toEqual([
      'erk_ust:2024:2026-04-30',
      'erk_gewst:2024:2026-04-30',
    ])
  })

  it('zeigt ESt-Vorauszahlungen und ESt-Erklaerung fuer Einzelunternehmen', () => {
    const plan = buildFristenplan({ ...BEISPIELPROFIL, legal_form: 'EU' }, 2026)
    expect(plan.events.filter((e) => e.kind === 'est_vz').map((e) => e.faellig)).toEqual([
      '2026-03-10',
      '2026-06-10',
      '2026-09-10',
      '2026-12-10',
    ])
    expect(plan.events.some((e) => e.kind === 'erk_est' && e.zeitraum === '2024' && e.faellig === '2026-04-30')).toBe(true)
  })

  it('berechnet Fristen unabhängig von der Steuernummer', () => {
    for (const jahr of [2026, 2027]) {
      const basis = buildFristenplan(BEISPIELPROFIL, jahr)
      for (const st_nr_de of [null, '', '12/345/67890']) {
        expect(buildFristenplan({ ...BEISPIELPROFIL, st_nr_de }, jahr)).toEqual(basis)
      }
    }
  })

})

describe('buildFristenplan - Rhythmus-Varianten & Flags', () => {
  it('quartalsweise UVA -> 4 Termine (10. des 2. Folgemonats bei Dauerfrist)', () => {
    const q = buildFristenplan({ ...BEISPIELPROFIL, ust_rhythm: 'q' }, 2026).events.filter((e) => e.kind === 'uva')
    expect(q).toHaveLength(4)
    // Q1/2026 endet Maerz -> +2 Monate Dauerfrist -> 10.05.2026 (So) -> Mo 11.05.
    const q1 = q.find((e) => e.zeitraum === 'Q1 2026')
    expect(q1?.faellig).toBe('2026-05-11')
  })

  it('Kleinunternehmer -> keine UVA, aber Hinweis', () => {
    const plan = buildFristenplan({ ...BEISPIELPROFIL, kleinunternehmer_19: 1 }, 2026)
    expect(plan.events.some((e) => e.kind === 'uva')).toBe(false)
    expect(plan.hinweise.some((h) => h.includes('Kleinunternehmer'))).toBe(true)
  })

  it('ust_rhythm "n" -> keine periodische UVA, Jahreserklaerung als "folgt"', () => {
    const plan = buildFristenplan({ ...BEISPIELPROFIL, ust_rhythm: 'n' }, 2026)
    expect(plan.events.some((e) => e.kind === 'uva')).toBe(false)
    expect(plan.folgt.some((f) => f.includes('Jahreserklaerung'))).toBe(true)
  })

  it('oss_aktiv=0 -> keine OSS-Termine; gewst_active=0 -> keine GewSt-Termine', () => {
    const plan = buildFristenplan({ ...BEISPIELPROFIL, oss_aktiv: 0, gewst_active: 0 }, 2026)
    expect(plan.events.some((e) => e.kind === 'oss')).toBe(false)
    expect(plan.events.some((e) => e.kind === 'gewst_vz')).toBe(false)
  })

  it('ohne hinterlegte AT-Steuernummer kein AT-Hinweis', () => {
    const plan = buildFristenplan({ ...BEISPIELPROFIL, st_nr_at: null }, 2026)
    expect(plan.events.some((e) => e.land === 'AT')).toBe(false)
  })

  it('Nicht-BE-Bundesland -> ehrlicher Feiertags-Caveat; BE -> kein Caveat', () => {
    const by = buildFristenplan({ ...BEISPIELPROFIL, bundesland: 'BY' }, 2026)
    expect(by.hinweise.some((h) => h.includes('nur fuer Berlin'))).toBe(true)
    const be = buildFristenplan(BEISPIELPROFIL, 2026)
    expect(be.hinweise.some((h) => h.includes('nur fuer Berlin'))).toBe(false)
  })

  it('kein Profil -> leere Termine + Hinweis', () => {
    const plan = buildFristenplan(null, 2026)
    expect(plan.events).toHaveLength(0)
    expect(plan.hinweise[0]).toContain('Firmenprofil')
  })
})

describe('planAusQuelle - fristen.yaml als einzige Quelle', () => {
  const antwort = {
    datei: 'fristen.yaml',
    stand: '2030-12-09T10:00:00',
    fristen: [
      { id: 'oss-2030-q3', titel: 'OSS-Meldung Q3/2030', faellig: '2030-10-15', status: 'erledigt' },
      { id: 'beispiel-honorar-pruefen', titel: 'Beispiel GmbH Honorarprüfung', faellig: '2030-11-15', status: 'offen' },
      { id: 'ustva-2030-12', titel: 'USt-Voranmeldung Dezember 2030', faellig: '2031-01-11', status: 'offen' },
    ],
    fehler: ['Eintrag 7 (kaputt): faellig fehlt'],
  }

  it('nimmt nur Fristen mit Faelligkeit im Jahr, Datum unveraendert', () => {
    const plan = planAusQuelle(antwort, 2030)
    expect(plan.events.map((e) => [e.quelle?.id, e.faellig])).toEqual([
      ['oss-2030-q3', '2030-10-15'],
      ['beispiel-honorar-pruefen', '2030-11-15'],
    ])
    expect(planAusQuelle(antwort, 2031).events.map((e) => e.quelle?.id)).toEqual(['ustva-2030-12'])
  })

  it('Status kommt aus der Datei, nur "erledigt" zaehlt als erledigt', () => {
    const [oss, honorar] = planAusQuelle(antwort, 2030).events
    expect(quelleErledigt(oss)).toBe(true)
    expect(quelleErledigt(honorar)).toBe(false)
  })

  it('ungueltige Eintraege werden als Hinweis ausgewiesen', () => {
    expect(planAusQuelle(antwort, 2030).hinweise).toEqual([
      'Ungültiger Eintrag in fristen.yaml, nicht angezeigt: Eintrag 7 (kaputt): faellig fehlt',
    ])
  })

  it('ordnet IDs Anzeige-Gruppen zu, Unbekanntes landet in sonstige', () => {
    expect(artAusQuellId('ustva-2030-10-zahlung')).toEqual({ kind: 'uva', land: 'DE' })
    expect(artAusQuellId('at-uva-2030-q4')).toEqual({ kind: 'at_uva', land: 'AT' })
    expect(artAusQuellId('gewst-vz-2031-q1')).toEqual({ kind: 'gewst_vz', land: 'DE' })
    expect(artAusQuellId('est-vz-2030-q4')).toEqual({ kind: 'est_vz', land: 'DE' })
    expect(artAusQuellId('zm-2030-q3')).toEqual({ kind: 'zm', land: 'DE' })
    expect(artAusQuellId('ust-erklaerung-2030')).toEqual({ kind: 'erk_ust', land: 'DE' })
    expect(artAusQuellId('est-gewst-euer-erklaerung-2030')).toEqual({ kind: 'erk_est', land: 'DE' })
    expect(artAusQuellId('vz-2025-nachtraeglich')).toEqual({ kind: 'sonstige', land: 'DE' })
  })
})


describe('Profilregeln für UVA-Jahre und Einzelfristen', () => {
  const profil: FristenProfil = {
    ust_rhythm: 'm', dauerfristverlaengerung_aktiv: 0, bundesland: 'BE',
    ust_fristen: {
      jahre: [
        { jahr: 2026, ab_monat: 1, ust_rhythm: 'q', dauerfristverlaengerung_aktiv: 0 },
        { jahr: 2026, ab_monat: 10, ust_rhythm: 'm', dauerfristverlaengerung_aktiv: 0 },
      ],
      fristen: [{ periode: '2026-Q1', datum: '2026-06-10' }],
    },
  }
  it('bildet den unterjährigen Wechsel und die bestätigte Einzelfrist ohne Identitätsprüfung ab', () => {
    const uva = buildFristenplan(profil, 2026).events.filter((e) => e.kind === 'uva' && e.periodeJahr === 2026)
    expect(uva.map((e) => [e.zeitraum, e.faellig])).toEqual([
      ['Q1 2026', '2026-06-10'], ['Q2 2026', '2026-07-10'], ['Q3 2026', '2026-10-12'],
      ['Oktober 2026', '2026-11-10'], ['November 2026', '2026-12-10'],
    ])
    expect(uva[0].rechtsgrundlage).toContain('Firmenprofil')
  })
  it('berechnet Vorjahresperioden mit deren Regeln und Folgejahre wieder nach dem Standard', () => {
    const uva = buildFristenplan(profil, 2027).events.filter((e) => e.kind === 'uva')
    expect(uva).toHaveLength(12)
    expect(uva[0]).toMatchObject({ periodeJahr: 2026, periodeArt: 'monat', periodeIndex: 12, faellig: '2027-01-11' })
    const mitDauerfrist = { ...profil, ust_fristen: { jahre: [
      { jahr: 2026, ab_monat: 1 as const, ust_rhythm: 'q' as const, dauerfristverlaengerung_aktiv: 1 as const },
    ], fristen: [] } }
    const vorjahr = buildFristenplan(mitDauerfrist, 2027).events.find((e) => e.kind === 'uva' && e.periodeJahr === 2026)
    expect(vorjahr).toMatchObject({ periodeArt: 'quartal', periodeIndex: 4, faellig: '2027-02-10' })
  })
  it('lässt Profile ohne Einträge unverändert', () => {
    const basis = { ust_rhythm: 'q', dauerfristverlaengerung_aktiv: 1, bundesland: 'BE' }
    expect(buildFristenplan({ ...basis, ust_fristen: { jahre: [], fristen: [] } }, 2028))
      .toEqual(buildFristenplan(basis, 2028))
  })
})
