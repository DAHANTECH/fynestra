import { describe, it, expect } from 'vitest'
import {
  matchAdvice, naechsterSchritt, margeSaveMon, vermoegenZielVierProzent, ytEmbedUrl, ytVideoId, ytThumbnailUrl, STEUER_TIPPS_ADVICE, type Position,
} from './steuerTippsAdvice'

// Im Ziel: positiver Ueberschuss, Gewinn ueber GmbH-Schwelle, Grenzsteuersatz 42 %.
const ZIEL: Position = {
  gewinnJahr: 110000, grenzPct: 42, sparPct: 42, margePct: 35,
  firmMon: 5000, privMon: 4000, freiMon: 1200, netMon: 8000, umsMon: 18500, netto1000: 560, hebesatz: 438, gewStOn: true,
}
// Unterdeckung: Entnahme deckt Privatkosten nicht, kleiner Gewinn (keine GmbH-Schwelle).
const UNTER: Position = {
  gewinnJahr: 30000, grenzPct: 30, sparPct: 0, margePct: 33,
  firmMon: 3000, privMon: 4000, freiMon: -600, netMon: 3400, umsMon: 12000, netto1000: 700, hebesatz: 438, gewStOn: true,
}

describe('matchAdvice - Treffer + Priorisierung', () => {
  it('im Ziel: GmbH-Schwelle feuert und steht vor der Sparquote', () => {
    const ids = matchAdvice(ZIEL).map((a) => a.id)
    expect(ids).toContain('gmbh-schwelle')
    expect(ids).toContain('grenzsteuer-iab')
    expect(ids.indexOf('gmbh-schwelle')).toBeLessThan(ids.indexOf('sparquote'))
  })

  it('Unterdeckung: GmbH-Schwelle feuert NICHT (Gewinn < 60k); Marge/Sparquote ganz vorne', () => {
    const ids = matchAdvice(UNTER).map((a) => a.id)
    expect(ids).not.toContain('gmbh-schwelle')
    expect(ids.indexOf('marge')).toBeLessThan(ids.indexOf('betriebsausgaben'))
    expect(ids.indexOf('sparquote')).toBeLessThan(ids.indexOf('betriebsausgaben'))
  })

  it('vier-prozent nur bei positivem Ueberschuss', () => {
    expect(matchAdvice(ZIEL).map((a) => a.id)).toContain('vier-prozent')
    expect(matchAdvice(UNTER).map((a) => a.id)).not.toContain('vier-prozent')
  })

  it('IAB-Tipp nicht ueber der §7g-Gewinngrenze (200k)', () => {
    expect(matchAdvice(ZIEL).map((a) => a.id)).toContain('grenzsteuer-iab')
    const hoch: Position = { ...ZIEL, gewinnJahr: 250000 }
    expect(matchAdvice(hoch).map((a) => a.id)).not.toContain('grenzsteuer-iab')
  })
})

describe('naechsterSchritt', () => {
  it('im Ziel: kein Unterdeckungs-Flag, Sofort-Aktion (Marge)', () => {
    const ns = naechsterSchritt(ZIEL)
    expect(ns.istUnterdeckung).toBe(false)
    expect(ns.text).toContain('Marge um 2 Punkte')
  })
  it('Unterdeckung: Flag gesetzt, Luecke-schliessen mit fehlendem Betrag', () => {
    const ns = naechsterSchritt(UNTER)
    expect(ns.istUnterdeckung).toBe(true)
    expect(ns.text).toContain('600 €')
    expect(ns.text).toContain('schließen')
  })
})

describe('kern - personalisierte Zahlen aus der Position', () => {
  it('Marge: Deckung 6.475 € und variable 12.025 € (35 % von 18.500)', () => {
    const marge = matchAdvice(ZIEL).find((a) => a.id === 'marge')!
    const text = marge.kern(ZIEL)
    expect(text).toContain('6.475 €')
    expect(text).toContain('12.025 €')
  })
  it('margeSaveMon ~1.000 € (18.500 bei 35 -> 37 %)', () => {
    expect(margeSaveMon(ZIEL)).toBeGreaterThanOrEqual(950)
    expect(margeSaveMon(ZIEL)).toBeLessThanOrEqual(1050)
  })
  it('4%-Regel: 4.000 €/Mon Privatkosten -> 1.200.000 € Ziel', () => {
    expect(vermoegenZielVierProzent(ZIEL)).toBe(1200000)
    expect(matchAdvice(ZIEL).find((a) => a.id === 'vier-prozent')!.kern(ZIEL)).toContain('1.200.000 €')
  })
  it('grenzsteuer-iab nutzt den Engine-netto1000 (kein eigenes 1000*(1-grenz))', () => {
    const iab = matchAdvice(ZIEL).find((a) => a.id === 'grenzsteuer-iab')!
    expect(iab.kern(ZIEL)).toContain('560 €')
  })
  it('Marge am Limit (100 %): kein +2, kein erfundener Save', () => {
    const maxed: Position = { ...ZIEL, margePct: 100 }
    expect(margeSaveMon(maxed)).toBe(0)
    const marge = matchAdvice(maxed).find((a) => a.id === 'marge')!
    expect(marge.kern(maxed)).toContain('sehr hoch')
    expect(marge.kern(maxed)).not.toContain('102')
  })
})

describe('neue 2026-Eintraege (§34a / Bilanzpflicht / Spenden / Lizenz-Angehoerige / Ruerup)', () => {
  // Erfundenes Szenario mit positivem Überschuss.
  const P91: Position = {
    gewinnJahr: 96000, grenzPct: 42, sparPct: 38, margePct: 71,
    firmMon: 4200, privMon: 3100, freiMon: 2000, netMon: 5100, umsMon: 17000, netto1000: 520, hebesatz: 410, gewStOn: true,
  }
  const get = (id: string) => STEUER_TIPPS_ADVICE.find((x) => x.id === id)!

  it('alle neuen Karten triggern fuer die Beispiel-Position', () => {
    const ids = matchAdvice(P91).map((a) => a.id)
    for (const id of ['thesaurierung-34a', 'bilanzpflicht', 'spenden-sponsoring', 'lizenz-angehoerige', 'ruerup', 'gewerbesteuer-info']) {
      expect(ids).toContain(id)
    }
  })

  it('Gewerbesteuer-Info: ab Freibetrag (24.500 €), aber NICHT wenn GewSt aus (Freiberufler)', () => {
    expect(get('gewerbesteuer-info').trigger({ ...P91, gewinnJahr: 24500 })).toBe(false)
    expect(get('gewerbesteuer-info').trigger({ ...P91, gewinnJahr: 24501 })).toBe(true)
    expect(get('gewerbesteuer-info').trigger({ ...P91, gewStOn: false })).toBe(false) // Freiberufler: keine Karte
    expect(get('gewerbesteuer-info').kern(P91)).toContain('Hebesatz')
    expect(get('gewerbesteuer-info').kern(P91)).toContain('Firmenprofil')
  })

  it('§34a + Bilanzpflicht ab 80.000 € Gewinn; Bilanzpflicht zusaetzlich ab 800.000 € Umsatz', () => {
    for (const id of ['thesaurierung-34a', 'bilanzpflicht']) {
      expect(get(id).trigger({ ...P91, gewinnJahr: 79999 })).toBe(false)
      expect(get(id).trigger({ ...P91, gewinnJahr: 80000 })).toBe(true)
    }
    // § 141 AO: auch der margenschwache Hochumsatz-Fall (Umsatz >= 800.000 €, Gewinn < 80.000 €) loest Bilanzpflicht aus.
    expect(get('bilanzpflicht').trigger({ ...P91, gewinnJahr: 50000, umsMon: 70000 })).toBe(true) // 70.000 * 12 = 840.000
    expect(get('thesaurierung-34a').trigger({ ...P91, gewinnJahr: 50000, umsMon: 70000 })).toBe(false) // §34a bleibt gewinnbasiert
  })

  it('Lizenz-Angehoerige ab 35 % Grenzsteuer; Ruerup nur bei Ueberschuss und >=30 %', () => {
    expect(get('lizenz-angehoerige').trigger({ ...P91, grenzPct: 34 })).toBe(false)
    expect(get('lizenz-angehoerige').trigger({ ...P91, grenzPct: 35 })).toBe(true)
    expect(get('ruerup').trigger({ ...P91, freiMon: -1 })).toBe(false)
    expect(get('ruerup').trigger({ ...P91, grenzPct: 29 })).toBe(false)
    expect(get('ruerup').trigger(P91)).toBe(true)
  })

  it('Hinweise nennen den Planungsstand und eine konkrete Prüfung', () => {
    expect(get('thesaurierung-34a').kern(P91)).toContain('96.000 €')
    expect(get('ruerup').kern(P91)).toContain('Beiträge')
    expect(get('spenden-sponsoring').kern(P91)).toContain('Nachweise')
    expect(get('lizenz-angehoerige').kern(P91)).toContain('Durchführung')
    expect(get('bilanzpflicht').kern(P91)).toContain('Bescheide')
  })

  it('jeder Eintrag hat valide Pflichtfelder', () => {
    for (const a of STEUER_TIPPS_ADVICE) {
      expect(a.id).toBeTruthy()
      expect(a.titel).toBeTruthy()
      expect(a.kern(P91).length).toBeGreaterThan(10)
      expect(a.aktion(P91).length).toBeGreaterThan(5)
      expect(a.bildung.frage).toBeTruthy()
      expect(a).not.toHaveProperty('buchref')
    }
  })
})

describe('Vermoegens-Endstufe (Holding / Familienstiftung / Angehoerigen-Immobilien)', () => {
  const get = (id: string) => STEUER_TIPPS_ADVICE.find((x) => x.id === id)!
  // Hochverdiener im Ziel: 250k Gewinn, 45 % Grenzsteuer, positiver Ueberschuss.
  const HIGH: Position = {
    gewinnJahr: 250000, grenzPct: 45, sparPct: 55, margePct: 70,
    firmMon: 8000, privMon: 5000, freiMon: 4000, netMon: 9000, umsMon: 30000, netto1000: 480, hebesatz: 410, gewStOn: true,
  }
  // Erfundenes Szenario (96.000 € / 42 %): Endstufe-Gewinnkarten duerfen NICHT zumuellen.
  const P91: Position = {
    gewinnJahr: 96000, grenzPct: 42, sparPct: 38, margePct: 71,
    firmMon: 4200, privMon: 3100, freiMon: 2000, netMon: 5100, umsMon: 17000, netto1000: 520, hebesatz: 410, gewStOn: true,
  }

  it('alle drei sind "grosse Entscheidung" (gate stb)', () => {
    for (const id of ['holding-struktur', 'familienstiftung', 'angehoerigen-immobilien']) {
      expect(get(id).gate).toBe('stb')
    }
  })

  it('Holding: erst ab 150.000 € Gewinn (hohe Schwelle, nicht bei 91k)', () => {
    expect(get('holding-struktur').trigger({ ...HIGH, gewinnJahr: 149999 })).toBe(false)
    expect(get('holding-struktur').trigger({ ...HIGH, gewinnJahr: 150000 })).toBe(true)
    expect(matchAdvice(P91).map((a) => a.id)).not.toContain('holding-struktur')
  })

  it('Familienstiftung: erst ab 200.000 € Gewinn (noch hoehere Schwelle)', () => {
    expect(get('familienstiftung').trigger({ ...HIGH, gewinnJahr: 199999 })).toBe(false)
    expect(get('familienstiftung').trigger({ ...HIGH, gewinnJahr: 200000 })).toBe(true)
    expect(matchAdvice(P91).map((a) => a.id)).not.toContain('familienstiftung')
  })

  it('Angehoerigen-Immobilien: ab 42 % Grenzsteuer (Spitzensteuersatz)', () => {
    expect(get('angehoerigen-immobilien').trigger({ ...HIGH, grenzPct: 41 })).toBe(false)
    expect(get('angehoerigen-immobilien').trigger({ ...HIGH, grenzPct: 42 })).toBe(true)
  })

  it('alle drei feuern fuer den Hochverdiener und sind nach Prio einsortiert (nicht ganz oben)', () => {
    const ids = matchAdvice(HIGH).map((a) => a.id)
    for (const id of ['holding-struktur', 'familienstiftung', 'angehoerigen-immobilien']) {
      expect(ids).toContain(id)
      // Endstufe sitzt unter der Marge (Top-Hebel), muellt also nicht die Spitze zu.
      expect(ids.indexOf(id)).toBeGreaterThan(ids.indexOf('marge'))
    }
  })

  it('Prio sinkt bei Unterdeckung (Struktur ist dann zweitrangig)', () => {
    const unter: Position = { ...HIGH, freiMon: -500 }
    for (const id of ['holding-struktur', 'familienstiftung', 'angehoerigen-immobilien']) {
      expect(get(id).prio(unter)).toBeLessThan(get(id).prio(HIGH))
    }
  })

  it('weist bei Strukturentscheidungen auf Aufwand und Prüfung hin', () => {
    expect(get('holding-struktur').kern(HIGH)).toContain('Verwaltungsaufwand')
    expect(get('familienstiftung').bildung.absaetze.join(' ')).toContain('Begünstigte')
    expect(get('angehoerigen-immobilien').bildung.absaetze.join(' ')).toContain('konkreten Vertrag')
  })

  it('Immobilienhinweise geben keine pauschale Steuerersparnis vor', () => {
    expect(get('angehoerigen-immobilien').aktion(HIGH)).toContain('prüfen')
    expect(get('angehoerigen-immobilien').bildung.beispiele).toEqual([])
  })

  it('alle drei sind transparent: "lohnt erst ab gross/selbst durchrechnen"', () => {
    for (const id of ['holding-struktur', 'familienstiftung', 'angehoerigen-immobilien']) {
      expect(get(id).kern(HIGH)).toContain('Große Entscheidung')
    }
  })

  // Hinweis: die inhaltliche Video-Verifikation lief vorab (Recherche), nicht im Test - hier nur Form/Shape.
  it('Holding + Familienstiftung tragen eine YouTube-watch-URL (kein istKanal)', () => {
    for (const id of ['holding-struktur', 'familienstiftung']) {
      const v = get(id).video!
      expect(v).toBeTruthy()
      expect(v.url).toMatch(/^https:\/\/www\.youtube\.com\/watch\?v=/)
      expect(v.titel).toContain('Video:')
      expect(v.istKanal).toBeFalsy()
    }
  })

  it('Angehoerigen-Immobilien hat jetzt ein verifiziertes SteuerTipps-Video (kein Hub-Link mehr)', () => {
    const v = get('angehoerigen-immobilien').video!
    expect(v.url).toMatch(/^https:\/\/www\.youtube\.com\/watch\?v=/)
    expect(v.titel).toContain('Video:')
    expect(v.istKanal).toBeFalsy()
  })

  it('kein Eintrag verlinkt mehr nur den Hub - jedes Video ist eine kanonische, embedbare YouTube-URL', () => {
    for (const a of STEUER_TIPPS_ADVICE) {
      if (!a.video) continue
      expect(a.video.istKanal).toBeFalsy()
      expect(a.video.url).toMatch(/^https:\/\/www\.youtube\.com\/watch\?v=[\w-]{11}$/)
      expect(ytEmbedUrl(a.video.url)).not.toBeNull()
    }
  })

  it('jeder video.url ist https (kein toter/unsicherer Link)', () => {
    for (const a of STEUER_TIPPS_ADVICE) {
      if (a.video) expect(a.video.url).toMatch(/^https:\/\//)
    }
  })
})

describe('ytEmbedUrl - watch-URL zu nocookie-Embed (fuer In-App-Modal)', () => {
  const get = (id: string) => STEUER_TIPPS_ADVICE.find((x) => x.id === id)!

  it('macht aus einer watch-URL eine nocookie-Embed-URL mit korrekter ID', () => {
    expect(ytEmbedUrl('https://www.youtube.com/watch?v=NtC-erh3tYo')).toBe('https://www.youtube-nocookie.com/embed/NtC-erh3tYo')
    expect(ytEmbedUrl('https://www.youtube.com/watch?v=FWSf-Wr36uQ')).toBe('https://www.youtube-nocookie.com/embed/FWSf-Wr36uQ')
  })

  it('ignoriert Zusatzparameter und nimmt nur die 11-stellige ID', () => {
    expect(ytEmbedUrl('https://www.youtube.com/watch?v=NtC-erh3tYo&t=42s')).toBe('https://www.youtube-nocookie.com/embed/NtC-erh3tYo')
  })

  it('gibt null fuer Nicht-watch-URLs (Hub/Blog) -> kein Embed, extern oeffnen', () => {
    expect(ytEmbedUrl('https://example.com')).toBeNull()
    expect(ytEmbedUrl('https://www.youtube.com/channel/abc')).toBeNull()
  })

  it('prueft den Host: Fremd-URL mit ?v=... wird NICHT eingebettet (kein false positive)', () => {
    expect(ytEmbedUrl('https://example.com/path?v=NtC-erh3tYo')).toBeNull()
    expect(ytEmbedUrl('https://evil.com/watch?v=NtC-erh3tYo')).toBeNull()
    expect(ytEmbedUrl('not-a-url')).toBeNull()
  })

  it('akzeptiert alternative YouTube-Formen (youtu.be, /embed/, /shorts/)', () => {
    expect(ytEmbedUrl('https://youtu.be/NtC-erh3tYo')).toBe('https://www.youtube-nocookie.com/embed/NtC-erh3tYo')
    expect(ytEmbedUrl('https://www.youtube.com/embed/NtC-erh3tYo')).toBe('https://www.youtube-nocookie.com/embed/NtC-erh3tYo')
    expect(ytEmbedUrl('https://www.youtube.com/shorts/NtC-erh3tYo')).toBe('https://www.youtube-nocookie.com/embed/NtC-erh3tYo')
  })

  it('alle drei Endstufe-Themen-Videos sind jetzt embedbar (oeffnen im Modal)', () => {
    expect(ytEmbedUrl(get('holding-struktur').video!.url)).not.toBeNull()
    expect(ytEmbedUrl(get('familienstiftung').video!.url)).not.toBeNull()
    expect(ytEmbedUrl(get('angehoerigen-immobilien').video!.url)).not.toBeNull()
  })
})

describe('ytVideoId / ytThumbnailUrl - echtes Vorschaubild', () => {
  it('ytVideoId extrahiert die 11-stellige ID (Host-validiert)', () => {
    expect(ytVideoId('https://www.youtube.com/watch?v=NtC-erh3tYo')).toBe('NtC-erh3tYo')
    expect(ytVideoId('https://youtu.be/NtC-erh3tYo')).toBe('NtC-erh3tYo')
    expect(ytVideoId('https://evil.com/watch?v=NtC-erh3tYo')).toBeNull()
    expect(ytVideoId('not-a-url')).toBeNull()
  })

  it('ytThumbnailUrl baut die i.ytimg-hqdefault-URL, null bei Nicht-YouTube', () => {
    expect(ytThumbnailUrl('https://www.youtube.com/watch?v=NtC-erh3tYo')).toBe('https://i.ytimg.com/vi/NtC-erh3tYo/hqdefault.jpg')
    expect(ytThumbnailUrl('https://example.com')).toBeNull()
  })
})
