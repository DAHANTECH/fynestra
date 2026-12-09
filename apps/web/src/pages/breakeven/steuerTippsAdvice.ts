// SteuerTipps-Beratungs-Bibliothek: positionsabhängige Tipps als reine Daten + reine Funktionen.
//
// "kern" (Für dich)  = personalisierte Aussage, NUR aus der übergebenen Position abgeleitet.
// "bildung"          = eigenständig formulierte Erläuterung zur Modellrechnung.
// "aktion"           = konkreter nächster Handlungsschritt.
//
// WICHTIG (Faktentreue): Hier steckt KEINE Steuer-/GmbH-Berechnungslogik. Die GmbH-vs-Einzelunternehmen-
// Zahlen kommen aus `gmbhVergleich.ts` (Engine `lib/tax/estimate2026.ts`), die IAB-Schätzung aus
// `iabSchaetzung.ts`. Diese Datei rechnet nur triviale Anzeige-Ableitungen (Marge-Aufteilung,
// 4%-Regel-Faustformel) aus den bereits berechneten Positionswerten.

/** Aktuelle Lage des Nutzers, abgeleitet aus computeBreakeven/computeFlow/taxTrap (read-only). */
export interface Position {
  gewinnJahr: number  // Jahresgewinn (EÜR-Basis)
  grenzPct: number    // Grenzsteuersatz in %
  sparPct: number     // Sparquote in %
  margePct: number    // Deckungsmarge in %
  firmMon: number     // Firmen-Fixkosten pro Monat
  privMon: number     // Privatkosten pro Monat
  freiMon: number     // freier Überschuss pro Monat (negativ = Unterdeckung)
  netMon: number      // Privatentnahme pro Monat
  umsMon: number      // nötiger Netto-Umsatz pro Monat
  netto1000: number   // Netto je +1.000 € Gewinn (aus calcErtragSteuer-Differential der Engine)
  hebesatz: number    // GewSt-Hebesatz
  gewStOn: boolean    // ob Gewerbesteuer aktiv ist (company_profile.gewst_active) - Freiberufler: false
}

export type Gate = 'sofort' | 'stb'

export interface AdviceBildung {
  frage: string
  absaetze: string[]
  beispiele: string[]
}

/** Optionaler öffentlicher Video-Verweis. istKanal=true => allgemeiner Kanal/Blog, KEIN Themenvideo (ehrlich gekennzeichnet). */
export interface SteuerTippsVideo {
  url: string
  titel: string
  istKanal?: boolean
}

/**
 * Wandelt eine YouTube-URL in eine einbettbare nocookie-Embed-URL (fuer Modal/Lightbox).
 * Akzeptiert nur echte YouTube-Hosts (youtube.com / youtu.be / *-nocookie) und die Formen
 * watch?v=, youtu.be/<id>, /embed/<id>, /shorts/<id>. Sonst null (dann extern oeffnen).
 * Host-Check verhindert, dass eine Fremd-URL mit ?v=... faelschlich eingebettet wird.
 * youtube-nocookie.com = datensparsamer Embed (kein Tracking-Cookie vor Klick).
 */
/**
 * Extrahiert die 11-stellige YouTube-Video-ID aus einer echten YouTube-URL (Host-validiert wie
 * ytEmbedUrl). null bei Fremd-Host/ungueltiger Form. Basis fuer Embed-URL UND Thumbnail-URL.
 */
export function ytVideoId(url: string): string | null {
  let id: string | null = null
  try {
    const u = new URL(url)
    const host = u.hostname.replace(/^www\./, '').replace(/^m\./, '')
    if (host === 'youtu.be') {
      id = u.pathname.slice(1)
    } else if (host === 'youtube.com' || host === 'youtube-nocookie.com') {
      if (u.pathname === '/watch') {
        id = u.searchParams.get('v')
      } else {
        const m = u.pathname.match(/^\/(?:embed|shorts)\/([^/?#]+)/)
        if (m) id = m[1]
      }
    }
  } catch {
    return null
  }
  return id && /^[\w-]{11}$/.test(id) ? id : null
}

export function ytEmbedUrl(url: string): string | null {
  const id = ytVideoId(url)
  return id ? `https://www.youtube-nocookie.com/embed/${id}` : null
}

/**
 * Thumbnail-URL eines YouTube-Videos (i.ytimg.com, hqdefault = immer vorhanden). null fuer
 * Nicht-YouTube/Kanal-Links. ACHTUNG: laedt ein Bild von Google VOR dem Klick (Fachregel:
 * echte Vorschaubilder); das In-App-Modal nutzt weiterhin nocookie.
 */
export function ytThumbnailUrl(url: string): string | null {
  const id = ytVideoId(url)
  return id ? `https://i.ytimg.com/vi/${id}/hqdefault.jpg` : null
}

export interface SteuerTippsAdvice {
  id: string
  gate: Gate
  titel: string
  trigger: (p: Position) => boolean
  prio: (p: Position) => number   // höher = wichtiger
  kern: (p: Position) => string   // "Für dich"
  aktion: (p: Position) => string
  bildung: AdviceBildung
  video?: SteuerTippsVideo   // optionale externe Ergänzung
}

const eur = (n: number) => Math.round(n).toLocaleString('de-DE') + ' €'
const pct = (n: number) => n.toLocaleString('de-DE', { maximumFractionDigits: 1 }) + ' %'

/** Unterdeckung: die Entnahme deckt die Privatkosten nicht. */
const istUnter = (p: Position) => p.freiMon < 0

/** Realistischer Margen-Spielraum: +2 Punkte, aber nie ueber 100 % (geclamped). */
export function margeDelta(p: Position): number {
  return Math.min(2, Math.max(0, 100 - p.margePct))
}

/** Wie viel /Monat nötiger Umsatz die Margen-Erhoehung spart (nötiger Umsatz ist ~ 1/Marge). */
export function margeSaveMon(p: Position): number {
  const delta = margeDelta(p)
  if (delta <= 0 || p.margePct <= 0) return 0
  return Math.round(p.umsMon * (1 - p.margePct / (p.margePct + delta)))
}

/** Benötigtes Vermögen nach der 4%-Regel (jährliche Privatkosten / 0,04). */
export function vermoegenZielVierProzent(p: Position): number {
  return Math.round((p.privMon * 12) / 0.04)
}

export const STEUER_TIPPS_ADVICE: SteuerTippsAdvice[] = [
  {
    id: 'marge',
    gate: 'sofort',
    titel: "Deckungsbeitrag prüfen",
    trigger: () => true,
    prio: (p) => (istUnter(p) ? 95 : 75),
    kern: (p) => {
      const deckung = Math.round((p.umsMon * p.margePct) / 100)
      const variabel = Math.round(p.umsMon - deckung)
      const delta = margeDelta(p)
      if (delta <= 0) {
        return `${pct(p.margePct)} Marge: von ${eur(p.umsMon)}/Mon bleiben ${eur(deckung)} - deine Marge ist schon sehr hoch. Der Hebel liegt jetzt bei Kosten und Umsatz, nicht mehr bei der Marge.`
      }
      return `${pct(p.margePct)} Marge: von ${eur(p.umsMon)}/Mon gehen ${eur(variabel)} für direkte Kosten weg, ${eur(deckung)} bleiben. +${delta.toLocaleString('de-DE')} Punkte (${pct(p.margePct + delta)}) sparen ~${eur(margeSaveMon(p))}/Mon nötigen Umsatz - ohne Mehrarbeit.`
    },
    aktion: (p) => margeDelta(p) > 0
      ? `Marge um ${margeDelta(p)} Punkte vergleichen: rund ${eur(margeSaveMon(p))} weniger Umsatzbedarf pro Monat.`
      : "Prüfe Preise, Einkauf und direkte Auftragskosten.",
    bildung: { frage: "Deckungsbeitrag prüfen", absaetze: ["Preis und direkte Kosten bestimmen den Deckungsbeitrag. Vergleiche Änderungen mit dem aktuellen Umsatzbedarf."], beispiele: [] },
  },
  {
    id: 'gmbh-schwelle',
    gate: 'stb',
    titel: "Rechtsformen vergleichen",
    trigger: (p) => p.gewinnJahr >= 60000,
    prio: (p) => (istUnter(p) ? 10 : 70),
    kern: (p) => `Planungsstand: ${eur(p.gewinnJahr)} Jahresgewinn. Die Modellrechnung vergleicht Entnahme und Rücklagen. Gründungsaufwand und laufende Verwaltung gehören zusätzlich in die Entscheidung.`,
    aktion: () => "Vergleiche die Varianten unten mit deinem tatsächlichen Privatbedarf.",
    bildung: { frage: "Rechtsformen vergleichen", absaetze: ["Die Modellrechnung vergleicht Entnahme und Rücklagen. Gründungsaufwand und laufende Verwaltung gehören zusätzlich in die Entscheidung."], beispiele: [] },
    video: { url: 'https://www.youtube.com/watch?v=74yZzy3HUZE', titel: "Video: Rechtsformen vergleichen" },
  },
  {
    id: 'grenzsteuer-iab',
    gate: 'sofort',
    titel: "Geplante Investition durchrechnen",
    // §7g greift nur bis 200.000 € Gewinn - darueber keinen IAB-Tipp zeigen.
    trigger: (p) => p.grenzPct >= 42 && p.gewinnJahr < 200000,
    prio: (p) => (istUnter(p) ? 10 : 65),
    kern: (p) => `Von 1.000 € zusätzlichem Gewinn bleiben laut Modell ${eur(p.netto1000)}. Vergleiche geplante Investitionen im Rechner.`,
    aktion: () => "Erfasse eine geplante Anschaffung im Investitionsrechner.",
    bildung: { frage: "Geplante Investition durchrechnen", absaetze: ["Die Auswirkung einer Investition hängt von Zeitpunkt und steuerlicher Behandlung ab. Der Rechner zeigt eine Schätzung."], beispiele: [] },
  },
  {
    id: 'sparquote',
    gate: 'sofort',
    titel: "Privaten Überschuss prüfen",
    trigger: (p) => p.sparPct < 50,
    prio: (p) => (istUnter(p) ? 90 : 55),
    kern: (p) => `${pct(p.sparPct)} Sparquote: Prüfe, welcher Überschuss zu deinem Bedarf passt.`,
    aktion: () => "Prüfe wiederkehrende Privatkosten und lege ein eigenes Sparziel fest.",
    bildung: { frage: "Privaten Überschuss prüfen", absaetze: ["Die Sparquote beschreibt den Anteil der Einnahmen, der nach den erfassten Ausgaben verbleibt. Ein passendes Ziel hängt vom eigenen Bedarf ab."], beispiele: [] },
    video: { url: 'https://www.youtube.com/watch?v=iFxoXLeWMbk', titel: "Video: Privaten Überschuss prüfen" },
  },
  {
    id: 'betriebsausgaben',
    gate: 'sofort',
    titel: "Betriebliche Kosten prüfen",
    trigger: () => true,
    prio: (p) => (istUnter(p) ? 80 : 40),
    kern: (p) => `Planungsstand: ${eur(p.gewinnJahr)} Jahresgewinn. Vollständige Belege und eine nachvollziehbare Trennung privater und betrieblicher Ausgaben verbessern die Planungsgrundlage.`,
    aktion: () => "Prüfe die Kostenliste auf fehlende Belege und private Anteile.",
    bildung: { frage: "Betriebliche Kosten prüfen", absaetze: ["Vollständige Belege und eine nachvollziehbare Trennung privater und betrieblicher Ausgaben verbessern die Planungsgrundlage."], beispiele: [] },
    video: { url: 'https://www.youtube.com/watch?v=alb4mMo88jA', titel: "Video: Betriebliche Kosten prüfen" },
  },
  {
    id: 'vier-prozent',
    gate: 'sofort',
    titel: "Entnahmeszenario vergleichen",
    trigger: (p) => p.freiMon > 0,
    prio: () => 50,
    kern: (p) => `Modell mit 4 % Entnahme: ${eur(vermoegenZielVierProzent(p))} Kapital bei ${eur(p.privMon)} monatlichen Ausgaben. Keine Garantie für künftige Entnahmen.`,
    aktion: () => "Vergleiche mehrere Entnahmequoten und zusätzliche Rücklagen.",
    bildung: { frage: "Entnahmeszenario vergleichen", absaetze: ["Das Modell teilt die jährlichen Privatkosten durch eine angenommene Entnahmequote. Es berücksichtigt weder Marktschwankungen noch eine garantierte Laufzeit."], beispiele: [] },
  },
  {
    id: 'thesaurierung-34a',
    gate: 'sofort',
    titel: "Gewinn im Betrieb belassen",
    trigger: (p) => p.gewinnJahr >= 80000,
    prio: (p) => (istUnter(p) ? 10 : 60),
    kern: (p) => `Planungsstand: ${eur(p.gewinnJahr)} Jahresgewinn. Entnahme und Rücklage haben unterschiedliche Folgen. Vergleiche die heutige Belastung mit einer späteren Entnahme und den laufenden Kosten.`,
    aktion: () => "Lass die Voraussetzungen und die spätere Besteuerung prüfen.",
    bildung: { frage: "Gewinn im Betrieb belassen", absaetze: ["Entnahme und Rücklage haben unterschiedliche Folgen. Vergleiche die heutige Belastung mit einer späteren Entnahme und den laufenden Kosten."], beispiele: [] },
  },
  {
    id: 'bilanzpflicht',
    gate: 'sofort',
    titel: "Buchführungspflichten prüfen",
    // § 141 AO: 80.000 € Gewinn ODER 800.000 € Umsatz - beide Schwellen pruefen (umsMon = noetiger
    // Netto-Monatsumsatz, *12 als Jahresproxy), damit auch der margenschwache Hochumsatz-Fall die Karte sieht.
    trigger: (p) => p.gewinnJahr >= 80000 || p.umsMon * 12 >= 800000,
    prio: (p) => (istUnter(p) ? 5 : 35),
    kern: (p) => `Planungsstand: ${eur(p.gewinnJahr)} Jahresgewinn. Rechtsform, Tätigkeit und Bescheide bestimmen die Anforderungen an die Buchführung. Eine Umsatz- oder Gewinnschätzung allein klärt die Pflicht nicht.`,
    aktion: () => "Prüfe Bescheide und Buchführungsanforderungen mit der Steuerberatung.",
    bildung: { frage: "Buchführungspflichten prüfen", absaetze: ["Rechtsform, Tätigkeit und Bescheide bestimmen die Anforderungen an die Buchführung. Eine Umsatz- oder Gewinnschätzung allein klärt die Pflicht nicht."], beispiele: [] },
  },
  {
    id: 'spenden-sponsoring',
    gate: 'sofort',
    titel: "Zuwendungen einordnen",
    trigger: () => true,
    prio: (p) => (istUnter(p) ? 5 : 30),
    kern: (p) => `Planungsstand: ${eur(p.gewinnJahr)} Jahresgewinn. Eine Zahlung mit Werbegegenleistung unterscheidet sich von einer unentgeltlichen Zuwendung. Entscheidend sind Vereinbarung, Zweck und Nachweise.`,
    aktion: () => "Dokumentiere Zweck, Gegenleistung und Zahlungsbeleg.",
    bildung: { frage: "Zuwendungen einordnen", absaetze: ["Eine Zahlung mit Werbegegenleistung unterscheidet sich von einer unentgeltlichen Zuwendung. Entscheidend sind Vereinbarung, Zweck und Nachweise."], beispiele: [] },
  },
  {
    id: 'lizenz-angehoerige',
    gate: 'sofort',
    titel: "Verträge mit Angehörigen prüfen",
    trigger: (p) => p.grenzPct >= 35,
    prio: (p) => (istUnter(p) ? 5 : 45),
    kern: (p) => `Planungsstand: ${eur(p.gewinnJahr)} Jahresgewinn. Leistung, Vergütung und tatsächliche Durchführung müssen nachvollziehbar sein. Ein Vertrag allein belegt noch keine betriebliche Ausgabe.`,
    aktion: () => "Lass Vereinbarung und Durchführung fachlich prüfen.",
    bildung: { frage: "Verträge mit Angehörigen prüfen", absaetze: ["Leistung, Vergütung und tatsächliche Durchführung müssen nachvollziehbar sein. Ein Vertrag allein belegt noch keine betriebliche Ausgabe."], beispiele: [] },
    video: { url: 'https://www.youtube.com/watch?v=pq4HWhysulE', titel: "Video: Verträge mit Angehörigen prüfen" },
  },
  {
    id: 'ruerup',
    gate: 'sofort',
    titel: "Altersvorsorge planen",
    trigger: (p) => p.freiMon > 0 && p.grenzPct >= 30,
    prio: () => 48,
    kern: (p) => `Planungsstand: ${eur(p.gewinnJahr)} Jahresgewinn. Vergleiche verfügbares Einkommen, Beiträge, Bindung und spätere Auszahlungen. Eine heutige Entlastung ist nur ein Teil der Entscheidung.`,
    aktion: () => "Prüfe Laufzeit, Kosten und Liquiditätsbedarf vor einem Abschluss.",
    bildung: { frage: "Altersvorsorge planen", absaetze: ["Vergleiche verfügbares Einkommen, Beiträge, Bindung und spätere Auszahlungen. Eine heutige Entlastung ist nur ein Teil der Entscheidung."], beispiele: [] },
    video: { url: 'https://www.youtube.com/watch?v=m8Uyi-jSdRg', titel: "Video: Altersvorsorge planen" },
  },
  {
    id: 'gewerbesteuer-info',
    gate: 'sofort',
    titel: "Gewerbesteuer im Modell",
    // Nur wenn Gewerbesteuer ueberhaupt aktiv ist (Freiberufler: gewStOn=false -> keine GewSt, keine Karte)
    // UND ab dem GewSt-Freibetrag (darunter faellt gar keine Gewerbesteuer an).
    trigger: (p) => p.gewStOn && p.gewinnJahr > 24500,
    prio: () => 20,
    kern: (p) => `Planungsstand: ${eur(p.gewinnJahr)} Jahresgewinn. Der gewählte Hebesatz beeinflusst die Modellrechnung. Prüfe, ob Gewerbesteuerpflicht und Standort zum Firmenprofil passen.`,
    aktion: () => "Gleiche Hebesatz und Gewerbesteuerpflicht mit den Stammdaten ab.",
    bildung: { frage: "Gewerbesteuer im Modell", absaetze: ["Der gewählte Hebesatz beeinflusst die Modellrechnung. Prüfe, ob Gewerbesteuerpflicht und Standort zum Firmenprofil passen."], beispiele: [] },
    video: { url: 'https://www.youtube.com/watch?v=edmsTZnUJTg', titel: "Video: Gewerbesteuer im Modell" },
  },
  // --- Vermoegens-Endstufe (hohe Trigger-Schwellen) -------------------------------------------
  // Diese drei Strukturen lohnen erst ab grossem Gewinn/Vermoegen. Das Tool kennt kein "Vermoegen",
  // daher gewinnJahr als ehrlicher Proxy - im Text transparent ("lohnt erst ab grossem Vermoegen").
  // Alle gate: 'stb' -> Badge "grosse Entscheidung". 2026-verifiziert (Perplexity, Juni 2026).
  {
    id: 'holding-struktur',
    gate: 'stb',
    titel: "Beteiligungsstruktur prüfen",
    // Hoher Proxy: erst ab ~150.000 € Gewinn relevant (operative GmbH vorausgesetzt).
    trigger: (p) => p.gewinnJahr >= 150000,
    prio: (p) => (istUnter(p) ? 8 : 34),
    kern: (p) => `Große Entscheidung bei ${eur(p.gewinnJahr)} geplantem Jahresgewinn. Eine zusätzliche Gesellschaft verursacht Verwaltungsaufwand. Vergleiche langfristige Zahlungsströme und Kosten vor einer Strukturänderung.`,
    aktion: () => "Lass Beteiligungen, Ausschüttungen und laufende Kosten gemeinsam bewerten.",
    bildung: { frage: "Beteiligungsstruktur prüfen", absaetze: ["Eine zusätzliche Gesellschaft verursacht Verwaltungsaufwand. Vergleiche langfristige Zahlungsströme und Kosten vor einer Strukturänderung."], beispiele: [] },
    video: { url: 'https://www.youtube.com/watch?v=NtC-erh3tYo', titel: "Video: Beteiligungsstruktur prüfen" },
  },
  {
    id: 'familienstiftung',
    gate: 'stb',
    titel: "Vermögensnachfolge planen",
    // Noch höherer Proxy: erst ab ~200.000 € Gewinn (Stiftung braucht großes Grundstockvermögen).
    trigger: (p) => p.gewinnJahr >= 200000,
    prio: (p) => (istUnter(p) ? 6 : 32),
    kern: (p) => `Große Entscheidung bei ${eur(p.gewinnJahr)} geplantem Jahresgewinn. Nachfolge betrifft Verfügungsmöglichkeiten, Begünstigte und langfristige Verwaltung. Dafür reicht die laufende Gewinnplanung nicht aus.`,
    aktion: () => "Erfasse die Nachfolgeziele und hole eine individuelle Prüfung ein.",
    bildung: { frage: "Vermögensnachfolge planen", absaetze: ["Nachfolge betrifft Verfügungsmöglichkeiten, Begünstigte und langfristige Verwaltung. Dafür reicht die laufende Gewinnplanung nicht aus."], beispiele: [] },
    video: { url: 'https://www.youtube.com/watch?v=FWSf-Wr36uQ', titel: "Video: Vermögensnachfolge planen" },
  },
  {
    id: 'angehoerigen-immobilien',
    gate: 'stb',
    titel: "Immobilienverträge prüfen",
    // Trigger: hoher Grenzsteuersatz (Spitzensteuersatz) - nur dann lohnen AfA-Hebung/Verlagerung.
    trigger: (p) => p.grenzPct >= 42,
    prio: (p) => (istUnter(p) ? 6 : 28),
    kern: (p) => `Große Entscheidung bei ${eur(p.gewinnJahr)} geplantem Jahresgewinn. Übertragung, Vermietung und Finanzierung müssen zusammen betrachtet werden. Die finanziellen Folgen hängen vom konkreten Vertrag ab.`,
    aktion: () => "Lass Bewertung, Finanzierung und Vertragsbedingungen gemeinsam prüfen.",
    bildung: { frage: "Immobilienverträge prüfen", absaetze: ["Übertragung, Vermietung und Finanzierung müssen zusammen betrachtet werden. Die finanziellen Folgen hängen vom konkreten Vertrag ab."], beispiele: [] },
    // Verifiziertes SteuerTipps-Video (Ehegattenschaukel/Verkaeuferdarlehen) - oeffnet im In-App-Modal.
    video: { url: 'https://www.youtube.com/watch?v=pq4HWhysulE', titel: "Video: Immobilienverträge prüfen" },
  },
]

/** Treffer für die Position, nach Priorität absteigend. */
export function matchAdvice(p: Position): SteuerTippsAdvice[] {
  return STEUER_TIPPS_ADVICE.filter((a) => a.trigger(p)).sort((a, b) => b.prio(p) - a.prio(p))
}

/** Die EINE wichtigste Sofort-Handlung. Bei Unterdeckung gewinnt "Lücke schließen". */
export function naechsterSchritt(p: Position): { text: string; istUnterdeckung: boolean } {
  if (istUnter(p)) {
    return {
      text: `Erst die Lücke schließen - ${eur(-p.freiMon)}/Monat mehr Deckung (Marge/Umsatz) oder Privatkosten senken. Steuerstrategie kommt danach.`,
      istUnterdeckung: true,
    }
  }
  const sofort = matchAdvice(p).filter((a) => a.gate === 'sofort')
  return {
    text: sofort.length > 0 ? sofort[0].aktion(p) : 'Pflege deine Zahlen weiter, dann erscheinen hier Empfehlungen.',
    istUnterdeckung: false,
  }
}
