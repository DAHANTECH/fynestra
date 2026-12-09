import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import {
  dokumentUrl,
  useBelegpruefungDokumente,
  useBelegpruefungFall,
  useBelegpruefungFortschritt,
  useBelegpruefungMonatsbilanz,
  useEntferneEntscheidung,
  useSetzeEntscheidung,
  type EntscheidungEingabe,
  type Fall,
  type FallMitQuellen,
  type FallStatus,
} from '@/lib/api/belegpruefung'
import { fmtEur } from '@/lib/format'
import { KONFLIKT_TEXT, STATUS_LABEL } from './fallAnzeige'
import { monatsGruppen, monatsTitel, OHNE_DATUM, zahlenFuerGruppe, zeitSchlüssel, type KopfZahlen } from './monatsgruppierung'
import { bestimmeAktion, type TastenKontext } from './tastatur'
import { erstelleFallWarteschlange } from './autosaveWarteschlange'
import { ermittleVorbelegung, istBestaetigungDerVorbelegung, optionenZustand, type OptionZustand } from './vorbelegung'

interface ArbeitsansichtProps {
  /** Die insgesamt geladene, sortierte Auswahl - Grundlage für ←/→ und die
   * gruppierte Seitenspalte. */
  reihe: Fall[]
  startId: string
}

/** Wie StatusZeichen in index.tsx, aber als Text statt Badge (kompakte Listenzeile) -
 * absichtlich keine geteilte Komponente, weil das Rundungs-/Badge-Styling dort
 * anders ist als hier (siehe modulgrenzen.test.ts: keine Cross-Modul-Kopplung). */
const FALL_STATUS_FARBE: Record<FallStatus, string> = {
  konflikt: 'var(--color-danger)',
  offen: 'var(--color-warning)',
  vertagt: 'var(--color-warning)',
  entschieden: 'var(--color-success)',
}

/** Status-Symbole in den Listenzeilen - dieselbe Zeichensprache wie 8766s
 * `ZEICHEN`-Tabelle (○ offen, ▲ unsicher/vertagt, ● entschieden, ✖ Konflikt):
 * ein festes schmales Symbol vor dem Text statt eines breiten Text-Labels,
 * damit die Zeile einzeilig und scanbar bleibt (Fachregel:
 * Seitenspalte optisch 1:1 wie 8766). */
const FALL_STATUS_ZEICHEN: Record<FallStatus, string> = {
  konflikt: '✖',
  offen: '○',
  vertagt: '▲',
  entschieden: '●',
}

/** Gemeinsame Optik aller Kopfzeilen-Knöpfe. Vorher trug jeder Knopf seine
 * Klassen einzeln und KEINEN Hover-Zustand - anklickbare Flächen sahen aus wie
 * Beschriftungen (Fachregel). Hover und Cursor sitzen jetzt an einer
 * Stelle, `enabled:` schützt davor, dass gesperrte Knöpfe Klickbarkeit
 * vortäuschen. */
const KNOPF_KLASSE = 'inline-flex items-center rounded px-2.5 py-1 text-xs transition-colors '
  + 'cursor-pointer disabled:opacity-40 disabled:cursor-default '
  + 'enabled:hover:bg-[var(--color-surface-raised)] enabled:hover:border-[var(--color-text-muted)]'

function knopfStil() {
  return {
    border: '1px solid var(--color-border-strong)',
    color: 'var(--color-text-secondary)',
    background: 'transparent',
  }
}

/** Ein Statuszähler der Kopfzeile in der Zeichensprache der Seitenspalte:
 * dasselbe Symbol, dieselbe Farbe. Bei 0 bewusst gedämpft (wie 8766), damit
 * der Blick nur an dem hängen bleibt, wo noch Arbeit liegt. */
function StatusZaehler(
  { status, bezeichnung, wert }: { status: FallStatus; bezeichnung: string; wert: number },
) {
  const offen = wert > 0
  return (
    <span className="inline-flex items-center gap-1 whitespace-nowrap"
          style={{ color: offen ? FALL_STATUS_FARBE[status] : 'var(--color-text-muted)' }}>
      <span aria-hidden>{FALL_STATUS_ZEICHEN[status]}</span>
      {bezeichnung}: <b style={{ fontWeight: 600 }}>{wert}</b>
    </span>
  )
}

/**
 * Gruppierungsreihenfolge der Status-Ansicht - identisch zu `RANG` in
 * fallAnzeige.ts (Widersprüchlich zuerst, dort kostet ein übersehener Fehler
 * einen Beleg in DATEV). Bleibt der Standard-Modus: eine Jahres- oder
 * Monatsgruppierung würde Widerspruchsfälle mit erledigten Fällen vermischen.
 *
 * ⛔ Zu den beiden ZEIT-Modi (Jahr und, seit dem Monatsbilanz-Slice, Monat): Der
 * frühere Stand dieses Kommentars schloss eine Monatsgruppierung aus, weil
 * `periode_von` den Zeitraum des Prüflaufs trägt und nicht ein Belegdatum. Das gilt
 * unverändert und trifft den Jahr-Modus genauso: er gruppierte bis dahin selbst
 * nach `periode_von`. Beide Modi leiten ihren Zeitraum deshalb jetzt aus
 * `fall.monat` ab (frühestes Belegdatum der Gruppe aus
 * `datev_document_export_row`, ersatzweise aus dem Herkunft-Dateinamen).
 * Andernfalls beschriebe der Gruppenkopf eine andere Fallmenge als die
 * Kontobewegungs-Zahlen darunter, die aus eben diesen Belegdatum-Monaten kommen.
 * Fälle ohne jedes Belegdatum bekommen keinen geratenen Zeitraum, sondern die
 * eigene Gruppe "Ohne Datum".
 */
const STATUS_GRUPPEN_REIHENFOLGE: FallStatus[] = ['konflikt', 'offen', 'vertagt', 'entschieden']

/**
 * Zeileninhalt der Seitenspalte: zeigt Geschäftspartner-Name + Betrag, wenn
 * die Anreicherung (beleg_anzeige, aus datev_document_export_row) für
 * MINDESTENS einen Beleg der Gruppe einen Namen kennt - sonst ehrlich die
 * bisherige Fallback-Beschreibung ("N Belege"). Namen werden nur angezeigt,
 * wenn sie aus den Belegdaten bekannt sind.
 */
function anzeigeName(fall: Fall): string {
  const bekannt = fall.beleg_anzeige.find(b => b.name)
  if (!bekannt) {
    return fall.art === 'fachlich'
      ? (fall.frage || 'Fachlicher Prüffall')
      : `${fall.beleg_ids.length || fall.dateien.length} Belege`
  }
  const betrag = bekannt.betrag != null
    ? ` · ${bekannt.betrag.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €`
    : ''
  return `${bekannt.name}${betrag}`
}

type GruppierungsModus = 'status' | 'jahr' | 'monat'

/** Sichtbarer Ersatz für ein fehlendes Belegdatum in der Fallzeile. */
const OHNE_DATUM_TEXT = 'ohne Datum'

/**
 * Die Kontobewegungen eines Gruppen-Zeitraums unter dem Gruppenkopf.
 *
 * Die Beschriftung sagt ausdrücklich "Kontobewegungen": es sind die globalen
 * Monatssummen des Kontos, nicht die Beträge der Fälle in dieser Gruppe. Zu
 * einem einzelnen Fall gibt es keine Kontoumsatz-Zuordnung, jede fallgenaue
 * Zahl wäre erfunden.
 *
 * Ohne Kontodaten werden KEINE Beträge gezeigt - drei Nullen sähen aus wie ein
 * Monat, in dem nichts floss, statt wie einer, über den nichts bekannt ist.
 */
const KOPF_ZUSATZ_STIL = {
  padding: '3px 8px 6px 8px',
  background: 'var(--color-surface-raised)',
  borderBottom: '1px solid var(--color-border)',
  fontSize: '11px',
  color: 'var(--color-text-muted)',
} as const

function KontoZeile(
  { zahlen, sucheAktiv, jahresRaster }:
  { zahlen: KopfZahlen; sucheAktiv: boolean; jahresRaster: boolean },
) {
  return (
    <div style={KOPF_ZUSATZ_STIL}>
      {/* Die Beschriftung trägt zwei Einschränkungen, die man sonst nicht sieht:
          Der Kopf darüber zählt Fälle - bei aktiver Suche nur noch die TREFFER -,
          während die Zahlen hier global bleiben, weil Kontobewegungen nichts mit
          der Fallauswahl zu tun haben.
          Und im JAHRES-Raster summiert die Bilanz ausdrücklich nur die Monate, in
          denen Fälle liegen; Kontobewegungen fallfreier Monate fehlen. Im
          Monats-Raster stehen die einbezogenen Monate sichtbar darunter, dort
          genügt "im Zeitraum" - unter einem blossen "2025" läse sich dieselbe
          Zahl dagegen als Summe des Kalenderjahres. */}
      <div style={{ marginBottom: '1px' }}>
        {jahresRaster ? 'Kontobewegungen in den Monaten mit Fällen' : 'Kontobewegungen im Zeitraum'}
        {sucheAktiv ? ' (ungefiltert)' : ''}
      </div>
      {zahlen.hatDaten && (
        <div className="flex flex-wrap" style={{ columnGap: '8px', color: 'var(--color-text-secondary)' }}>
          <span>ein {fmtEur(zahlen.ein)}</span>
          <span>aus {fmtEur(zahlen.aus)}</span>
          <span>Saldo {fmtEur(zahlen.saldo)}</span>
        </div>
      )}
      {zahlen.vermerke.map(text => (
        <div key={text}>{text}</div>
      ))}
    </div>
  )
}

interface FallGruppe {
  schlüssel: string
  titel: string
  farbe: string | undefined
  faelle: Fall[]
}

/**
 * DIE Reihenfolge-Quelle der Seitenspalte - eine reine Funktion, damit auch
 * der Sprung zum ersten Suchtreffer (aufSuchtext) exakt dieselbe Gruppierung
 * und Sortierung verwendet wie die gerenderte Liste. Zwei getrennte
 * Reihenfolge-Definitionen sprangen sonst bei aktiver Umkehr-Sortierung auf
 * einen SPÄTEREN sichtbaren Treffer (Codex-Fund, Paritäts-Review Runde 2).
 */
function baueGruppen(faelle: Fall[], neuesteZuerst: boolean, modus: GruppierungsModus): FallGruppe[] {
  if (modus === 'monat' || modus === 'jahr') {
    // Beide Zeit-Modi laufen über dasselbe reine Modul und dieselbe Quelle
    // (`fall.monat`), nur in verschiedener Granularität. Die Fachlogik gehört
    // dorthin, weil sie über Datenwahrheit entscheidet - welcher Zeitraum, und
    // was mit Fällen ohne Datum passiert; genau wie vorbelegung.ts und
    // tastatur.ts es für ihre Bereiche tun.
    //
    // ⛔ Der Jahr-Modus gruppierte früher nach `periode_von`. Das war schon für
    // sich kein belastbarer Belegzeitraum und wurde falsch,
    // sobald sein Gruppenkopf die Kontobewegungen des Jahres zeigt: die kommen
    // aus den Belegdatum-Monaten, der Kopf zählte aber Fälle nach Prüflauf-Jahr.
    // Kopf und Zahlen beschrieben verschiedene Fallmengen.
    return monatsGruppen(faelle, neuesteZuerst, modus).map(gruppe => ({
      schlüssel: gruppe.schlüssel,
      titel: gruppe.titel,
      farbe: undefined,
      faelle: gruppe.faelle,
    }))
  }
  return STATUS_GRUPPEN_REIHENFOLGE
    .map(status => {
      const faelleDerGruppe = faelle.filter(f => f.status === status)
      return {
        schlüssel: status as string,
        titel: STATUS_LABEL[status],
        farbe: FALL_STATUS_FARBE[status] as string | undefined,
        faelle: neuesteZuerst ? [...faelleDerGruppe].reverse() : faelleDerGruppe,
      }
    })
    .filter(gruppe => gruppe.faelle.length > 0)
}

/**
 * Der Zeitbezug, der in der Fallzeile VOR dem Namen steht - modusabhängig.
 *
 * EINE Quelle für Anzeige und Suche. Liefen beide auseinander, gälte ein Fall
 * als Treffer, ohne dass der Grund irgendwo auf dem Bildschirm steht: die Suche
 * nach einem Monat könnte im Zeit-Modus Fälle treffen, deren Zeile einen
 * anderen Monat zeigt.
 */
function zeitTextVon(fall: Fall, modus: GruppierungsModus): string {
  if (modus === 'status') return fall.periode_von
  return fall.monat ?? OHNE_DATUM_TEXT
}

/** Trifft die Suche diesen Fall? Wie 8766s passtSuche: die Seitenspalte wird
 * GEFILTERT, nicht nur zum ersten Treffer gesprungen - sonst müsste der Mensch
 * die restlichen Treffer selbst suchen. Durchsucht Zeilentext (Name/Betrag/
 * Frage), Fall-ID und den angezeigten Zeitbezug. */
function passtSuche(fall: Fall, suche: string, modus: GruppierungsModus): boolean {
  const s = suche.toLowerCase()
  return anzeigeName(fall).toLowerCase().includes(s)
    || fall.id.toLowerCase().includes(s)
    || fall.frage.toLowerCase().includes(s)
    // Genau der Text, der auch in der Zeile steht - nie ein anderer.
    || zeitTextVon(fall, modus).toLowerCase().includes(s)
    // Zusätzlich die gelesene Form des Gruppenkopfs ('Oktober 2025') - aber NUR
    // im Monats-Raster, wo sie wirklich auf dem Schirm steht. Im Jahres-Raster
    // zeigt weder der Kopf ('2025') noch die Zeile ('2025-10') einen
    // ausgeschriebenen Monatsnamen; ein Treffer auf 'Oktober' hätte dort keine
    // sichtbare Grundlage und liesse sich nicht hervorheben.
    || (modus === 'monat' && fall.monat
      ? monatsTitel(fall.monat).toLowerCase().includes(s)
      : false)
}

/** Hebt die Fundstelle im Zeilentext hervor - wie 8766s markiere(): beim
 * Scannen langer Trefferlisten der halbe Nutzen der Suche. */
function markiere(text: string, suche: string) {
  if (!suche) return text
  const i = text.toLowerCase().indexOf(suche.toLowerCase())
  if (i < 0) return text
  return (
    <>
      {text.slice(0, i)}
      <mark style={{ background: 'var(--status-paused-bg)', color: 'inherit', padding: '0 1px' }}>
        {text.slice(i, i + suche.length)}
      </mark>
      {text.slice(i + suche.length)}
    </>
  )
}

// Ohne konfigurierte Kennungen wird kein Mandantenlink angeboten.
const datevBerater = import.meta.env.VITE_DATEV_BERATER?.trim() ?? ''
const datevMandant = import.meta.env.VITE_DATEV_MANDANT?.trim() ?? ''
const DATEV_BELEGUEBERSICHT_URL = datevBerater && datevMandant
  ? `https://webapps.datev.de/duo-mydatev-apphost/app/1114?${new URLSearchParams({ beraterId: datevBerater, mandantId: datevMandant })}`
  : ''

/** Die geltende Entscheidung - ohne notiz, reines Vergleichsobjekt. */
type Eingabekern = Pick<EntscheidungEingabe, 'ergebnis' | 'antwort_text' | 'behalten_id' | 'entfernen_ids'>

function kernAusFall(fall: FallMitQuellen): Eingabekern | null {
  if (!fall.ergebnis) return null
  return {
    ergebnis: fall.ergebnis, antwort_text: fall.antwort_text,
    behalten_id: fall.behalten_id, entfernen_ids: fall.entfernen_ids,
  }
}

function kernAusEingabe(eingabe: EntscheidungEingabe): Eingabekern {
  return {
    ergebnis: eingabe.ergebnis, antwort_text: eingabe.antwort_text ?? '',
    behalten_id: eingabe.behalten_id ?? null, entfernen_ids: eingabe.entfernen_ids ?? [],
  }
}

function kerneGleich(a: Eingabekern | null, b: Eingabekern | null): boolean {
  if (a === null || b === null) return a === b
  return a.ergebnis === b.ergebnis
    && (a.behalten_id ?? null) === (b.behalten_id ?? null)
    && JSON.stringify([...(a.entfernen_ids ?? [])].sort()) === JSON.stringify([...(b.entfernen_ids ?? [])].sort())
    && (a.antwort_text ?? '') === (b.antwort_text ?? '')
}

function istGewaehlt(opt: OptionZustand, kern: Eingabekern | null): boolean {
  if (!kern) return false
  return opt.eingabe !== null
    && opt.eingabe.ergebnis === kern.ergebnis
    && (opt.eingabe.behalten_id ?? null) === (kern.behalten_id ?? null)
    && JSON.stringify([...(opt.eingabe.entfernen_ids ?? [])].sort()) === JSON.stringify([...(kern.entfernen_ids ?? [])].sort())
    && (opt.eingabe.antwort_text ?? '') === (kern.antwort_text ?? '')
}

/** Sentinel: speichereNotiz wurde aufgerufen, ohne dass für den Fall (mehr)
 * eine bestätigte Entscheidung existiert - kein Netzwerkfehler. */
class KeinKernFehler extends Error {}

/** Sentinel: die zum Zeitpunkt der Ausführung bestätigte Entscheidung weicht
 * von der optisch gewählten ab (z.B. eine zwischenzeitlich fehlgeschlagene
 * Auswahl) - die Notiz darf dann nicht stillschweigend an die alte
 * Entscheidung gehängt werden. Kein Netzwerkfehler. */
class KernAbweichungFehler extends Error {}

export default function Arbeitsansicht({ reihe, startId }: ArbeitsansichtProps) {
  const [aktuelleId, setAktuelleId] = useState(startId)
  const [suchtext, setSuchtext] = useState('')
  const [notizEntwurf, setNotizEntwurf] = useState('')
  const [statusMeldung, setStatusMeldung] = useState<{ text: string; istFehler: boolean } | null>(null)
  // Seitenspalte gruppiert nach Status ODER nach Jahr.
  // Status startet mit "Entschieden"/"Zurückgestellt" eingeklappt.
  // Dadurch bleiben auch bei vielen erledigten Fällen die Gruppen mit
  // echtem Handlungsbedarf (Widersprüchlich/Offen) sollen sofort sichtbar
  // sein ("direkt im Prüfen drin"). Jahr startet vollständig aufgeklappt -
  // dort gibt es keine Prioritäts-Achse, die ein Zuklappen begründen würde.
  const [gruppierungsModus, setGruppierungsModus] = useState<GruppierungsModus>('status')
  const [eingeklapptGruppen, setEingeklapptGruppen] = useState<Set<string>>(
    () => new Set<string>(['entschieden', 'vertagt']),
  )
  const [neuesteZuerst, setNeuesteZuerst] = useState(false)
  // Seitenspalte komplett einklappbar (wie 8766s "‹ Liste"-Toggle) - auf
  // schmalen Fenstern gewinnt der Dokumentbereich die volle Breite.
  const [spalteZu, setSpalteZu] = useState(false)
  // Vom Menschen per "Rollen tauschen" bestimmter bleibender Beleg (wie 8766s
  // "↕ Rollen tauschen"). Rein lokal.
  //
  // ⛔ Die Fall-ID gehört ZWINGEND in denselben State-Wert: ein Reset per
  // useEffect läuft erst NACH dem Render mit der bereits neuen `aktuelleId`.
  // In diesem Fenster gälte der Keeper des VORIGEN Falls für den neuen - und
  // weil derselbe Beleg fachlich in mehreren Fällen vorkommen kann
  // (Rollenstreit ist ein eigener Konfliktgrund), hätte `optionenZustand` ihn
  // sogar als gültig akzeptiert. Ein schneller Tastendruck nach Auto-Advance
  // hätte so eine nie für diesen Fall gewählte Löschverteilung abgeschickt
  // (Codex-Fund P1, Bedienleisten-Review). Mit Fall-ID im Wert ist das
  // strukturell unmöglich statt nur zeitlich unwahrscheinlich.
  const [keeperWahl, setKeeperWahl] = useState<{ fallId: string; guid: string } | null>(null)
  const manuellerKeeper = keeperWahl?.fallId === aktuelleId ? keeperWahl.guid : null

  // Der Gruppierungs-Schlüssel eines Falls hängt vom aktiven Modus ab -
  // EINE Stelle statt an jeder Verwendungsstelle dieselbe Fallunterscheidung
  // zu wiederholen (Auto-Expand-Effekt, aktuelleGruppeOffen, gruppen-Aufbau
  // unten müssen alle denselben Schlüssel berechnen, sonst laufen sie
  // auseinander).
  function gruppenSchlüsselVon(fall: Fall): string {
    if (gruppierungsModus === 'status') return fall.status
    // Dieselbe Funktion, die auch `monatsGruppen` einsortiert - sonst laufen
    // Auto-Expand und Gruppen-Aufbau auseinander.
    return zeitSchlüssel(fall, gruppierungsModus)
  }

  // Rein optische Vorschau je Fall (Button-Hervorhebung, sofort bei
  // Tastendruck sichtbar). Wird NIE als Grundlage für einen Schreibauftrag
  // gelesen - dafür gilt ausschliesslich `bestaetigtRef` unten. Diese Trennung
  // ist der Kern des Architektur-Fixes nach sechs Codex-Runden zum selben
  // State-Race (Fachregel): Optik und Schreibgrundlage waren
  // vorher dieselbe Variable, jede Abweichung zwischen "was angezeigt wird"
  // und "was als nächstes geschrieben werden darf" wurde zur Fehlerquelle.
  const [anzeigeKernJeFall, setAnzeigeKernJeFall] = useState<Map<string, Eingabekern | null>>(new Map())
  // Fallbezogene Vorschau-Version: ein Fehlschlag darf die Vorschau nur dann
  // zurücksetzen, wenn seither KEINE neuere Vorschau für DENSELBEN Fall
  // gezeigt wurde - unabhängig davon, ob zwischenzeitlich navigiert wurde
  // oder eine andere Aktion (z.B. eine Notiz) die globale Generation erhöht
  // hat (Codex-Fund, S5-Review Runde 7: die globale Generation unterdrückte
  // den Rollback zu breit, ein nie bestätigter Button blieb markiert).
  const anzeigeVersionJeFall = useRef<Map<string, number>>(new Map())
  // Ref-Spiegel derselben Karte - für synchrone Lesezugriffe INNERHALB eines
  // Warteschlangen-Auftrags (React State ist dort nicht sicher aktuell
  // lesbar, da der Auftrag ggf. erst lange nach dem auslösenden Render läuft).
  const anzeigeKernRef = useRef<Map<string, Eingabekern | null>>(new Map())
  function zeigeOptimistisch(fallId: string, wert: Eingabekern | null): number {
    const version = (anzeigeVersionJeFall.current.get(fallId) ?? 0) + 1
    anzeigeVersionJeFall.current.set(fallId, version)
    anzeigeKernRef.current.set(fallId, wert)
    setAnzeigeKernJeFall(bisherige => new Map(bisherige).set(fallId, wert))
    return version
  }
  const anzeigeKern = anzeigeKernJeFall.get(aktuelleId) ?? null

  // Dieselbe Absicherung wie oben, aber für die Notiz-Anzeige: eine EIGENE,
  // unabhängige fallbezogene "Absichts"-Version (nicht dieselbe wie
  // `anzeigeVersionJeFall` - Tippen im Notizfeld darf einen Kern-Rollback
  // nicht unterdrücken und umgekehrt). Erhöht sich bei JEDER neuen lokalen
  // Notiz-Absicht für einen Fall - Tippen UND jeder neue Schreib-Dispatch
  // (auch ohne Tippen dazwischen). Letzteres ist entscheidend: drückt man z.B.
  // U und wählt sofort danach eine neue Option, reihen sich beide
  // Schreibaufträge für denselben Fall hintereinander in dieselbe
  // Warteschlange ein - ohne den Dispatch selbst als neue Absicht zu zählen,
  // hätte der ÄLTERE (U) beim eigenen, später eintreffenden Abschluss die vom
  // JÜNGEREN Auftrag inzwischen bereits sichtbar gewählte Notiz überschrieben
  // (Codex-Fund, S5-Review Runde 13 - zwei vorige Fassungen dieser Zählung
  // deckten das nicht ab: reines Tippen-Zählen ignorierte konkurrierende
  // Schreibaufträge, `?? 0` nur auf einer Seite des Vergleichs verglich 0 mit
  // `undefined` und ließ die Rekonziliation dadurch NIE greifen). Ein
  // Schreibauftrag reconciled seine eigene Notiz nach Abschluss NUR, wenn
  // diese Version sich seit seinem eigenen Dispatch nicht geändert hat - über
  // eine einzige Zugriffsfunktion, damit `?? 0` nicht an zwei Stellen
  // auseinanderlaufen kann.
  const notizAbsichtVersion = useRef<Map<string, number>>(new Map())
  function meineNotizAbsicht(fallId: string): number {
    return notizAbsichtVersion.current.get(fallId) ?? 0
  }
  function neueNotizAbsicht(fallId: string): number {
    const version = meineNotizAbsicht(fallId) + 1
    notizAbsichtVersion.current.set(fallId, version)
    return version
  }
  function bearbeiteNotiz(text: string) {
    neueNotizAbsicht(aktuelleId)
    setNotizEntwurf(text)
  }

  const notizRef = useRef<HTMLTextAreaElement>(null)
  const sucheRef = useRef<HTMLInputElement>(null)
  // Eine Instanz für die gesamte Lebensdauer des Fokus-Modus - nicht je Render neu
  // erzeugen, sonst schützt die Warteschlange nichts (autosaveWarteschlange.ts).
  const warteschlangeRef = useRef(erstelleFallWarteschlange())
  // Spiegel von `aktuelleId` für Lesezugriffe innerhalb spät abschliessender
  // Schreibaufträge - dort ist die per Closure erfasste `aktuelleId` (Stand
  // beim Dispatch) sonst veraltet, wenn zwischenzeitlich navigiert wurde.
  const aktuelleIdRef = useRef(aktuelleId)
  useEffect(() => { aktuelleIdRef.current = aktuelleId }, [aktuelleId])

  // Seitenspalte gruppiert statt einer flachen Liste - nach Status (s.
  // Kommentar bei STATUS_GRUPPEN_REIHENFOLGE) ODER nach Jahr (Fachregel, wie 8766s Archiv-Browser). `reihe` ist bereits nach
  // Status+Periode+ID sortiert (statusReihenfolge in fallAnzeige.ts) - je
  // Gruppe wird diese vorhandene Reihenfolge nur bei Bedarf umgedreht, keine
  // zweite Sortierregel.
  // Suche FILTERT die Seitenspalte (wie 8766s eintraege()) - Navigation,
  // Zähler und Auto-Advance laufen dann auf genau der sichtbaren Treffermenge,
  // Escape leert die Suche und stellt die volle Liste wieder her.
  const sichtbareReihe = useMemo(
    () => (suchtext.trim() ? reihe.filter(f => passtSuche(f, suchtext.trim(), gruppierungsModus)) : reihe),
    [reihe, suchtext, gruppierungsModus],
  )

  const gruppen = useMemo(
    () => baueGruppen(sichtbareReihe, neuesteZuerst, gruppierungsModus),
    [sichtbareReihe, neuesteZuerst, gruppierungsModus],
  )

  // Flache Anzeigereihenfolge = genau die Reihenfolge, in der die Seitenspalte
  // die Fälle rendert (Gruppen in `gruppen`, je Gruppe ggf. umgedreht bei
  // `neuesteZuerst`). ←/→/Auto-Advance/"Fall X von Y" navigieren auf DIESER
  // Reihenfolge, nicht auf der unveränderten `reihe` - sonst zeigt "nächster"
  // in eine andere Richtung als die sichtbare Seitenspalte, sobald
  // `neuesteZuerst` aktiv ist (Codex-Fund, Direkteinstieg-Review Runde 1).
  const anzeigeReihenfolge = useMemo(() => gruppen.flatMap(g => g.faelle), [gruppen])
  // Eigene Existenz-Checks statt fortschritt.data.offen: das Backend summiert dort
  // ALLE OFFENE_STATUS (offen+konflikt+vertagt) zu einer Zahl - ein Fall ohne
  // status==='offen', aber mit vertagten/Konflikt-Fällen, hätte den Knopf sonst
  // aktiv gelassen, obwohl springeZuNaechstem('offen') nichts findet (Codex-Fund,
  // Fachregel). Zusätzlich korrekt auf die SICHTBARE (ggf.
  // durchsuchte) Reihenfolge bezogen, nicht auf den ungefilterten Gesamtbestand.
  const gibtOffenenFall = useMemo(() => anzeigeReihenfolge.some(f => f.status === 'offen'), [anzeigeReihenfolge])
  const gibtKonfliktFall = useMemo(() => anzeigeReihenfolge.some(f => f.status === 'konflikt'), [anzeigeReihenfolge])
  // Ref-Spiegel für `gehe()` unten: ein VERZÖGERTER Sprung (Auto-Advance nach
  // 250ms) darf beim Abschluss nicht die `anzeigeReihenfolge` VOM ZEITPUNKT
  // DES DISPATCHS verwenden - schaltet der Mensch währenddessen die
  // Sortierrichtung um, wäre der Sprung sonst gegen eine bereits veraltete
  // Reihenfolge berechnet (Codex-Fund, Direkteinstieg-Review Runde 2).
  const anzeigeReihenfolgeRef = useRef(anzeigeReihenfolge)
  // useLayoutEffect statt useEffect: der Ref muss synchron zum Commit stehen,
  // BEVOR der Browser malt oder ein Tastendruck den (bereits neu installierten)
  // Keydown-Handler auslöst - ein passiver Effect liefe erst danach und ließe
  // ein enges Zeitfenster offen, in dem gehe() trotz Ref-Umstellung noch die
  // alte Reihenfolge läse (Codex-Fund, Direkteinstieg-Review Runde 3).
  useLayoutEffect(() => { anzeigeReihenfolgeRef.current = anzeigeReihenfolge }, [anzeigeReihenfolge])

  // Springt Navigation (←/→, Suche, Auto-Advance) in eine eingeklappte
  // Gruppe (Status ODER Jahr, je nach Modus), muss diese Gruppe automatisch
  // aufklappen - sonst wird die aktive Zeile gar nicht gerendert und der
  // scrollIntoView-Effekt darunter greift ins Leere. Bewusst NICHT von
  // `eingeklapptGruppen` abhängig (nur lesend darauf zugegriffen): sonst
  // hätte ein manuelles "alle zuklappen" - das die Gruppe des aktiven Falls
  // mit einschließt - sich selbst sofort wieder rückgängig gemacht, weil
  // dieser Effekt bei jeder Änderung von `eingeklapptGruppen` erneut prüft,
  // ob die Gruppe des (unveränderten) `aktuelleId` eingeklappt ist (Codex-
  // Fund, Direkteinstieg-Review Runde 1).
  //
  // Der Ref-Schlüssel kombiniert Modus+Fall-ID: ein Moduswechsel (Status <->
  // Jahr) ändert den Gruppen-Schlüssel eines Falls komplett, auch wenn sich
  // `aktuelleId` dabei nicht ändert - ohne den Modus im Schlüssel würde der
  // Guard einen fälligen erneuten Sichtbarkeits-Check nach einem Moduswechsel
  // überspringen.
  //
  // Zusätzlich per Ref gegen ECHTE Navigation abgesichert: `reihe` ändert
  // sich auch bei einem reinen Listen-Refetch (z.B. nach dem Speichern einer
  // Entscheidung), OHNE dass sich `aktuelleId` ändert. Ohne diesen Guard
  // hätte ein manuelles Zuklappen der aktiven Gruppe WÄHREND ein
  // Schreibvorgang noch läuft der nächste Refetch sofort wieder rückgängig
  // gemacht (Codex-Fund, Direkteinstieg-Review Runde 4).
  const zuletztAutoExpandiertRef = useRef<string | null>(null)
  useEffect(() => {
    const schlüssel = `${gruppierungsModus}:${aktuelleId}`
    if (zuletztAutoExpandiertRef.current === schlüssel) return
    zuletztAutoExpandiertRef.current = schlüssel
    const aktuellerFall = reihe.find(f => f.id === aktuelleId)
    if (!aktuellerFall) return
    const gruppenSchlüssel = gruppenSchlüsselVon(aktuellerFall)
    setEingeklapptGruppen(bisherige => {
      if (!bisherige.has(gruppenSchlüssel)) return bisherige
      const neu = new Set(bisherige)
      neu.delete(gruppenSchlüssel)
      return neu
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [aktuelleId, reihe, gruppierungsModus])

  // Aktive Zeile der Seitenleiste bei jedem Fallwechsel
  // in den Sichtbereich scrollen - sonst bleibt der ausgewählte Fall nach Suche,
  // Pfeilnavigation oder Auto-Advance oft ausserhalb des sichtbaren Bereichs
  // (Codex-Fund, S5-Layout-Review). Abhängig von `aktuelleGruppeOffen`
  // (Sichtbarkeit NUR der aktiven Zeile), NICHT vom gesamten
  // `eingeklapptGruppen`-Set - sonst hätte jedes manuelle Auf-/Zuklappen einer
  // BELIEBIGEN anderen Gruppe die Seitenspalte zur aktiven Zeile zurückspringen
  // lassen, während der Nutzer gerade eine andere Gruppe bedient (Codex-Fund,
  // Direkteinstieg-Review Runde 1).
  const aktiveZeileRef = useRef<HTMLButtonElement | null>(null)
  const aktuelleFallZeile = reihe.find(f => f.id === aktuelleId)
  const aktuelleGruppeOffen = aktuelleFallZeile ? !eingeklapptGruppen.has(gruppenSchlüsselVon(aktuelleFallZeile)) : true
  useEffect(() => {
    aktiveZeileRef.current?.scrollIntoView({ block: 'nearest' })
    // `reihe` zusätzlich: nach einer Entscheidung sortiert der Elternteil die
    // Liste neu (Status ändert sich), die aktive Zeile kann dadurch weit
    // springen, ohne dass sich `aktuelleId` ändert (Codex-Fund, S5-Layout-
    // Review Runde 2). `anzeigeReihenfolge` zusätzlich: schaltet der Mensch
    // die Sortierrichtung um, verschiebt sich die aktive Zeile INNERHALB
    // ihrer (unverändert geöffneten) Gruppe, ohne dass `aktuelleId`, `reihe`
    // oder `aktuelleGruppeOffen` sich ändern (Codex-Fund, Direkteinstieg-
    // Review Runde 2).
  }, [aktuelleId, reihe, aktuelleGruppeOffen, anzeigeReihenfolge])

  // Der zuletzt vom Server BESTÄTIGTE Kern bzw. die bestätigte Notiz je Fall.
  // Werden NUR aus einer erfolgreichen Serverantwort (initialer Refetch oder
  // eigener Schreibauftrag-Abschluss) geschrieben, nie optimistisch. Ein
  // neuer Schreibauftrag liest den Kern ERST INNERHALB des serialisierten
  // Schreibzugriffs (siehe autosaveWarteschlange.ts) - also garantiert erst,
  // NACHDEM alle vorherigen Schreibzugriffe für diesen Fall abgeschlossen
  // sind. Die Warteschlangen-Reihenfolge selbst ist damit die Versionierung;
  // ein zusätzlicher Zähler ist nicht mehr nötig.
  const bestaetigtRef = useRef<Map<string, Eingabekern | null>>(new Map())
  const bestaetigteNotizRef = useRef<Map<string, string>>(new Map())

  // Zählt jede neue Aktion sowie jede Navigation hoch. Rein für die
  // UI-Abschlusswirkung (Statusmeldung/Auto-Advance/Fokuswechsel/Vorschau-
  // Rücksetzung) zuständig - NICHT für Datenkorrektheit, die übernimmt
  // vollständig die Warteschlangen-Reihenfolge + `bestaetigtRef`.
  const aktionsGeneration = useRef(0)

  const index = anzeigeReihenfolge.findIndex(f => f.id === aktuelleId)
  // Trifft die Suche den aktuellen Fall nicht (0 Treffer oder Fall ausserhalb
  // der Treffermenge), bleibt `aktuelleId` zwar stehen, aber Detail UND
  // Aktionen sind gesperrt - sonst liesse sich per Ziffer/Klick eine
  // Entscheidung für einen Fall AUSSERHALB des sichtbaren Filters speichern
  // (Codex-Fund, Paritäts-Review Runde 3; 8766 blendet dort "Keine Punkte in
  // dieser Auswahl" ein).
  const fallAusgeblendet = Boolean(suchtext.trim()) && index === -1
  const fallQuery = useBelegpruefungFall(aktuelleId)
  const setzeEntscheidung = useSetzeEntscheidung()
  const entferneEntscheidung = useEntferneEntscheidung()

  const fortschritt = useBelegpruefungFortschritt()
  // Read-only Kontext für die Gruppenköpfe im Jahr- und Monats-Modus. Bewusst
  // ungefiltert geladen und nicht an den Modus gekoppelt: React Query hält das
  // Ergebnis, und ein Nachladen erst beim Umschalten liesse die Zahlen sichtbar
  // hinterherlaufen.
  const monatsbilanz = useBelegpruefungMonatsbilanz()
  const dokumente = useBelegpruefungDokumente(aktuelleId)

  const fall = fallQuery.data
  const vorbelegung = useMemo(() => (fall ? ermittleVorbelegung(fall) : null), [fall])
  const optionen = useMemo(
    () => (fall ? optionenZustand(fall, vorbelegung, manuellerKeeper) : []),
    [fall, vorbelegung, manuellerKeeper],
  )

  /** Der bleibende Beleg aus Sicht des Rollentauschs: erst die manuelle Wahl,
   * dann die Vorbelegung. Für die Beschriftung des Tausch-Knopfs und die
   * Rollenfarben an den PDF-Köpfen. */
  const keeperAnzeige = manuellerKeeper ?? anzeigeKern?.behalten_id ?? vorbelegung?.behalten_id ?? null

  /** Zählung je Status aus dem Serveraggregat über die GANZE Tabelle.
   *
   * Zwei Fallen stecken darin, beide bewusst behandelt:
   * 1. `fortschritt.offen` ist eine SUMME über alle offenen Status
   *    (`OFFENE_STATUS` = offen + konflikt + vertagt, beleg_pruefung_repo.py:170).
   *    Nebeneinander angezeigt zählte derselbe Fall doppelt und die Reihe ergäbe
   *    nicht die Gesamtzahl - deshalb wird der reine Offen-Anteil herausgerechnet.
   * 2. Die Fallliste `reihe` wäre die naheliegende Quelle, ist aber durch
   *    `FAELLE_MAX` gedeckelt. Ab mehr als 1.000 Fällen zeigte sie nur die erste
   *    Seite, beschriftet als Gesamtwert (Codex-Fund P2, Bedienleisten-Review).
   *    Das Aggregat kennt dagegen die ganze Tabelle. */
  const statusZaehlung = useMemo(() => {
    const f = fortschritt.data
    if (!f) return { entschieden: 0, offen: 0, konflikt: 0, vertagt: 0, gesamt: 0 }
    return {
      entschieden: f.erledigt,
      offen: Math.max(0, f.offen - f.konflikt - f.vertagt),
      konflikt: f.konflikt,
      vertagt: f.vertagt,
      gesamt: f.gesamt,
    }
  }, [fortschritt.data])

  /** "Bearbeitet" schliesst Zurückgestellte ein - eine bewusste Vertagung IST
   * eine Entscheidung. Sonst stünde "Prüfung abschliessen ✓" aktiv neben einem
   * Zähler wie "9/10" (Codex-Fund P2). */
  const bearbeitet = statusZaehlung.entschieden + statusZaehlung.vertagt

  /** Nichts Offenes und nichts Widersprüchliches mehr - erst dann ist ein
   * Abschluss überhaupt behauptbar. Zurückgestellte blockieren bewusst nicht. */
  const alleFaelleBearbeitet = statusZaehlung.gesamt > 0
    && statusZaehlung.offen === 0 && statusZaehlung.konflikt === 0

  /** Zeigt nur zusammen, was entschieden wurde. Schreibt nichts und stösst
   * nichts in DATEV an (Fachregel). */
  function zeigeAbschluss() {
    setStatusMeldung({
      text: `Prüfung vollständig: ${statusZaehlung.entschieden} von ${statusZaehlung.gesamt} entschieden, `
        + `${statusZaehlung.vertagt} zurückgestellt. `
        + 'Das Entfernen in DATEV bleibt ein eigener, bewusster Schritt.',
      istFehler: false,
    })
  }

  /** Rolle eines Belegs in der Dokumentansicht (wie 8766s BEHALTEN/
   * LÖSCHKANDIDAT-Spaltenköpfe): aus der geltenden - optimistisch
   * angezeigten - Entscheidung, sonst aus der Vorbelegung. Bei Konflikt
   * bewusst neutral: es gibt zwei widersprüchliche Stände, keine davon darf
   * optisch als "die richtige" auftreten - bis der Mensch per Rollentausch
   * selbst entscheidet, dann gilt seine Wahl (Fachregel). */
  function rolleFuer(guid: string | null): 'behalten' | 'löschen' | 'neutral' {
    if (!guid) return 'neutral'
    // Rangfolge: getroffene Entscheidung vor manueller Rollenwahl vor
    // Quellvorbelegung. Der Keeper darf NICHT vorne stehen - sonst zeigten die
    // Belegköpfe nach einem Rollentausch weiter BEHALTEN/LÖSCHKANDIDAT, obwohl
    // inzwischen "Alle behalten" oder "Komplett entfernen" gespeichert wurde
    // (Codex-Fund P1, Bedienleisten-Review).
    if (!anzeigeKern && manuellerKeeper) return guid === manuellerKeeper ? 'behalten' : 'löschen'
    const kern = anzeigeKern ?? vorbelegung ?? null
    if (!kern) return 'neutral'
    // "Alle behalten" führt bewusst LEERE behalten_id/entfernen_ids - die
    // Rolle kommt dann aus dem Ergebnis selbst, sonst stünde jedes Dokument
    // fälschlich neutral da (Codex-Fund, Paritäts-Review Runde 1). Analog
    // trägt "komplett entfernen" alle GUIDs in entfernen_ids - das deckt der
    // Listen-Check darunter bereits ab.
    if (kern.ergebnis === 'alle_behalten') return 'behalten'
    if (kern.behalten_id === guid) return 'behalten'
    if (kern.entfernen_ids?.includes(guid)) return 'löschen'
    return 'neutral'
  }

  // Zählt hoch, sobald `bestaetigtRef` für irgendeinen Fall neu gesetzt wird -
  // dient nur dazu, einen Re-Render zu erzwingen, damit `bereit` unten (das
  // direkt aus der Ref liest) den frischen Stand sieht. Kein fachlicher Wert.
  const [, erzwingeRerender] = useState(0)

  // Bei JEDEM Fallwechsel (auch bei Rückkehr zu einem schon bekannten Fall):
  // Notiz-Anzeige und Statusmeldung auf den aktuell BEKANNTEN Stand setzen.
  // Ist dieser Fall in dieser Sitzung schon einmal bestätigt worden, steht er
  // in `bestaetigteNotizRef` und erscheint sofort; sonst bleibt das Feld leer,
  // bis der Effekt darunter den ersten Refetch abgeschlossen hat (Codex-Fund,
  // S5-Review Runde 10: vorher wurde die Notiz nur beim ALLERERSTEN Besuch
  // gesetzt - bei A→B→A blieb die Notiz von B im Feld stehen).
  useEffect(() => {
    setNotizEntwurf(bestaetigteNotizRef.current.get(aktuelleId) ?? '')
    setStatusMeldung(null)
  }, [aktuelleId])

  // `bestaetigtRef`/`bestaetigteNotizRef` werden für einen Fall GENAU EINMAL
  // je Fokus-Modus-Sitzung initialisiert - und zwar aus einem AKTIV
  // angeforderten, frischen `refetch()`, nicht aus dem, was React Query
  // gerade passiv im Cache hat. Ohne das liefert React Query bei erneutem
  // Mounten/Query-Key-Wechsel zunächst synchron den (evtl. veralteten)
  // Cache-Stand zurück; selbst ein Warten auf `!isFetching` beweist nicht,
  // dass der Ladevorgang WIRKLICH den aktuellen Serverstand eingeholt hat.
  // Bis der Refetch zurück ist, bleiben Schreibaktionen für diesen Fall
  // gesperrt (`bereit` unten).
  //
  // Der einzige Wächter ist `bestaetigtRef.current.has(...)` - kein
  // zusätzliches "schon angefragt"-Flag: unter React 18 StrictMode (nur
  // Entwicklung) läuft dieser Effekt zweimal (Mount → Cleanup → erneuter
  // Mount); ein Flag, das schon beim ERSTEN, dann abgebrochenen Durchlauf
  // gesetzt würde, hätte den zweiten (echten) Durchlauf blockiert und den
  // Fall dauerhaft schreibgesperrt gelassen (Codex-Fund, S5-Review Runde 10).
  // Da `bestaetigtRef` nur bei echtem Erfolg gesetzt wird, darf der Effekt
  // beliebig oft neu anlaufen, ohne das Ergebnis zu verdoppeln.
  useEffect(() => {
    if (bestaetigtRef.current.has(aktuelleId)) return
    let abgebrochen = false
    fallQuery.refetch().then(ergebnis => {
      if (abgebrochen) return
      // `isError`: React Query behält bei einem fehlgeschlagenen Refetch die
      // ALTEN Cache-Daten in `data` - ohne diese Prüfung würde ein
      // Netzwerkfehler einen veralteten Stand trotzdem als bestätigt
      // durchwinken (Codex-Fund, S5-Review Runde 10).
      if (ergebnis.isError) return
      const frischerFall = ergebnis.data
      if (!frischerFall || frischerFall.id !== aktuelleId) return
      if (bestaetigtRef.current.has(frischerFall.id)) return // inzwischen anders bestätigt
      const kern = kernAusFall(frischerFall)
      bestaetigtRef.current.set(frischerFall.id, kern)
      bestaetigteNotizRef.current.set(frischerFall.id, frischerFall.notiz)
      zeigeOptimistisch(frischerFall.id, kern)
      if (frischerFall.id === aktuelleId) setNotizEntwurf(frischerFall.notiz)
      erzwingeRerender(n => n + 1)
    })
    return () => { abgebrochen = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [aktuelleId])
  // Solange `bestaetigtRef` für diesen Fall noch keinen bestätigten Eintrag
  // trägt, sind Schreibaktionen gesperrt (siehe wähleOption/speichereNotiz/
  // zurücknehmen).
  const bereit = bestaetigtRef.current.has(aktuelleId)

  function springeZu(fallId: string) {
    // Klick auf den bereits aktiven Fall (z.B. während ein Speichervorgang läuft)
    // ist keine Navigation - die Generation NICHT erhöhen, sonst unterdrückt das
    // die Abschlusswirkung der laufenden Aktion, ohne dass sich der Fall ändert
    // (Codex-Fund, S5-Layout-Review).
    if (fallId === aktuelleId) return
    aktionsGeneration.current += 1 // Navigation überholt jede noch laufende Aktion
    // Ref SYNCHRON mitführen, nicht erst im passiven Effect - sonst hält ein
    // zwischen setAktuelleId und dem Effect-Flush abschließendes Clipboard-Promise
    // (kopiereGuid) den alten Fall fälschlich für aktiv (Codex-Fund, S5-Layout-
    // Review Runde 4).
    aktuelleIdRef.current = fallId
    setAktuelleId(fallId)
  }

  function gehe(delta: number) {
    // Liest aus den Refs, NICHT aus `index`/`anzeigeReihenfolge` direkt: diese
    // Funktion wird auch aus einem verzögerten Callback (250ms-Auto-Advance)
    // aufgerufen, dessen Closure sonst den Stand vom Zeitpunkt des Dispatches
    // einfriert (Codex-Fund, Direkteinstieg-Review Runde 2).
    const aktuelle = anzeigeReihenfolgeRef.current
    const aktIndex = aktuelle.findIndex(f => f.id === aktuelleIdRef.current)
    const nächster = aktIndex + delta
    if (aktIndex < 0 || nächster < 0 || nächster >= aktuelle.length) return
    springeZu(aktuelle[nächster].id)
  }

  /** Wie 8766s Kopfzeilen-Knöpfe "Nächster offener"/"Nächster unsicherer": ab
   * dem aktuellen Fall vorwärts den nächsten Fall mit diesem Status suchen,
   * am Ende der (sichtbaren) Reihenfolge von vorn weitersuchen - so ist auch
   * der letzte offene/widersprüchliche Fall der Liste erreichbar. */
  function springeZuNaechstem(status: FallStatus) {
    const reihe = anzeigeReihenfolgeRef.current
    const aktIndex = reihe.findIndex(f => f.id === aktuelleIdRef.current)
    const startSuche = aktIndex < 0 ? 0 : aktIndex + 1
    const treffer = reihe.slice(startSuche).find(f => f.status === status)
      ?? reihe.slice(0, startSuche).find(f => f.status === status)
    if (treffer) springeZu(treffer.id)
  }

  /**
   * Auto-Advance-Ziel VOR dem Speichern fixieren (aus der zu diesem Zeitpunkt
   * sichtbaren Reihenfolge), nicht erst danach per gehe(1) neu berechnen: das
   * eigene Speichern verschiebt `fallId` gleich in eine andere Statusgruppe
   * (Listen-Refetch) - würde das Ziel erst NACH diesem Wechsel berechnet,
   * hinge das Ergebnis vom Timing des Refetches ab. Betrifft beide Pfade, die
   * nach einem erfolgreichen Speichern automatisch weiterspringen können
   * (wähleOption UND speichereNotiz) - dieselbe Race in nur einem der beiden
   * Pfade zu schliessen hätte sie im anderen unverändert gelassen (Codex-Fund,
   * Direkteinstieg-Review Runde 3+4).
   */
  function berechneAutoAdvanceZiel(fallId: string): string | null {
    const aktuelle = anzeigeReihenfolgeRef.current
    const aktIndex = aktuelle.findIndex(f => f.id === fallId)
    return aktIndex >= 0 ? (aktuelle[aktIndex + 1]?.id ?? null) : null
  }

  /**
   * Ein bereits fixiertes `autoAdvanceZielId` (s.o.) bezieht sich auf die zum
   * Fixierzeitpunkt sichtbare Reihenfolge. Schaltet der Mensch die
   * Sortierrichtung um, WÄHREND ein Speichervorgang noch läuft oder der
   * 250ms-Timer noch aussteht, wäre dieses Ziel gegen die neue Darstellung
   * falsch (springt zur vorherigen statt zur nächsten Zeile). Die Generation
   * hochzählen macht den ausstehenden Sprung zu einem No-Op - genau dieselbe
   * Überholen-Regel wie bei echter Navigation über springeZu() (Codex-Fund,
   * Direkteinstieg-Review Runde 4).
   */
  function schalteSortierung(neueste: boolean) {
    if (neueste === neuesteZuerst) return // Select feuert auch ohne echte Änderung nicht doppelt zählen
    aktionsGeneration.current += 1
    setNeuesteZuerst(neueste)
  }

  /**
   * Moduswechsel Status <-> Jahr (Fachregel: beide Ansichten sollen
   * wählbar sein). Wie schalteSortierung() zählt die Generation hoch, damit
   * ein ausstehender Auto-Advance nicht gegen eine inzwischen umgruppierte
   * Darstellung springt. Der Aufklapp-Zustand wird auf den sinnvollen
   * Default des ZIEL-Modus zurückgesetzt statt die alten Status-Schlüssel
   * (die im Jahr-Modus nichts mehr bedeuten) einfach stehen zu lassen.
   */
  function schalteGruppierung(ziel: GruppierungsModus) {
    if (ziel === gruppierungsModus) return
    aktionsGeneration.current += 1
    setGruppierungsModus(ziel)
    setEingeklapptGruppen(ziel === 'status' ? new Set(['entschieden', 'vertagt']) : new Set())
  }

  async function wähleOption(opt: OptionZustand) {
    if (fallAusgeblendet) return // Fall liegt ausserhalb des Suchfilters (s. Definition oben)
    if (!bereit) return // Serverstand für diesen Fall noch nicht bestätigt (siehe `bereit` oben)
    if (!opt.eingabe) {
      setStatusMeldung({ text: opt.grund, istFehler: true })
      return
    }
    const fallId = aktuelleId
    const meineGeneration = ++aktionsGeneration.current
    const meineNotizVersion = neueNotizAbsicht(fallId)
    const eingabe: EntscheidungEingabe = { ...opt.eingabe, notiz: notizEntwurf }
    const bestaetigung = istBestaetigungDerVorbelegung(opt.eingabe, vorbelegung)
    const neuerKern = kernAusEingabe(opt.eingabe)
    const autoAdvanceZielId = berechneAutoAdvanceZiel(fallId)
    const meineAnzeigeVersion = zeigeOptimistisch(fallId, neuerKern) // sofortige Vorschau, keine Schreibgrundlage
    try {
      await warteschlangeRef.current(fallId, async () => {
        await setzeEntscheidung.mutateAsync({ fallId, eingabe })
        bestaetigtRef.current.set(fallId, neuerKern) // erst JETZT bestätigt
        bestaetigteNotizRef.current.set(fallId, eingabe.notiz ?? '')
      })
      // Notiz-Anzeige nachziehen: nur wenn wir noch/wieder auf GENAU diesem
      // Fall stehen UND seit dem Dispatch keine neuere lokale Notiz-Absicht
      // (Tippen oder ein anderer Schreibauftrag) dazwischenkam - fallbezogen,
      // NICHT an die globale Aktionsgeneration gekoppelt (Codex-Fund,
      // S5-Review Runde 11+12: weder Fall-ID allein noch die Generation
      // reichten aus, um weder einen frischeren Entwurf zu überschreiben noch
      // eine späte Bestätigung dauerhaft zu unterdrücken).
      if (aktuelleIdRef.current === fallId && meineNotizAbsicht(fallId) === meineNotizVersion) {
        setNotizEntwurf(eingabe.notiz ?? '')
      }
      // Überholt (Navigation ODER eine neuere eigene Aktion seither): keine
      // Abschlusswirkung mehr - weder Statusmeldung noch Auto-Advance noch
      // Fokuswechsel.
      if (aktionsGeneration.current !== meineGeneration) return
      // Lehre 5 (Statusmeldung erst NACH dem await setzen): sonst überschreibt eine
      // spätere, aber langsamere Antwort die Meldung wieder.
      setStatusMeldung({ text: 'gespeichert', istFehler: false })
      if (bestaetigung) {
        // Lehre 3+4: Auto-Advance nur beim Bestätigen der Vorbelegung. Eine
        // abweichende, manuelle Entscheidung springt nicht automatisch weiter -
        // der Mensch soll noch eine Notiz ergänzen können, bevor der Fall wechselt.
        window.setTimeout(() => {
          // Auch hier: kein automatischer Sprung, wenn der Mensch in der
          // Zwischenzeit weitergetippt hat - sonst geht ein noch ungespeicherter
          // Notiz-Entwurf beim Fallwechsel verloren (Codex-Fund, S5-Review
          // Runde 13).
          if (autoAdvanceZielId && aktionsGeneration.current === meineGeneration && meineNotizAbsicht(fallId) === meineNotizVersion) {
            springeZu(autoAdvanceZielId)
          }
        }, 250)
      } else {
        notizRef.current?.focus()
      }
    } catch (err) {
      // Vorschau auf den zuletzt BESTÄTIGTEN Stand zurücksetzen - nicht auf
      // einen selbst nie bestätigten Zwischenwert. `bestaetigtRef` ist an
      // dieser Stelle garantiert korrekt: solange dieser Schreibauftrag läuft,
      // konnte kein weiterer für denselben Fall (Warteschlange) ihn verändern.
      // Fallbezogen statt an die globale Generation gekoppelt (Codex-Fund,
      // S5-Review Runde 7): eine andere Aktion (z.B. eine Notiz-Aktion auf
      // demselben Fall) darf diesen Rollback nicht unterdrücken, solange sie
      // die Vorschau dieses Falls nicht selbst schon ersetzt hat.
      if (anzeigeVersionJeFall.current.get(fallId) === meineAnzeigeVersion) {
        zeigeOptimistisch(fallId, bestaetigtRef.current.get(fallId) ?? null)
      }
      if (aktionsGeneration.current !== meineGeneration) return
      setStatusMeldung({ text: `⛔ NICHT gespeichert (${(err as Error).message})`, istFehler: true })
    }
  }

  async function speichereNotiz() {
    if (fallAusgeblendet) return // Fall liegt ausserhalb des Suchfilters (s. Definition oben)
    if (!bereit) return
    const beabsichtigterKern = anzeigeKern
    if (!beabsichtigterKern) {
      setStatusMeldung({ text: 'Erst eine Entscheidung wählen (1-5), dann speichert Enter die Notiz dazu', istFehler: true })
      return
    }
    const fallId = aktuelleId
    const meineGeneration = ++aktionsGeneration.current
    const meineNotizVersion = neueNotizAbsicht(fallId)
    const notizWert = notizEntwurf
    // Wie in wähleOption: Ziel VOR dem Speichern fixieren, nicht per gehe(1)
    // danach neu berechnen - eine VORHERIGE Entscheidung auf diesen Fall (die
    // Notiz kommt oft erst nach 1-5) kann den Refetch bereits ausgelöst und
    // die Statusgruppe gewechselt haben, während dieser Notiz-PUT noch läuft
    // (Codex-Fund, Direkteinstieg-Review Runde 4: derselbe Runde-3-Fund war
    // nur im Entscheidungspfad geschlossen, nicht im Notizpfad).
    const autoAdvanceZielId = berechneAutoAdvanceZiel(fallId)
    try {
      await warteschlangeRef.current(fallId, async () => {
        // Erst HIER lesen: garantiert erst, nachdem alle vorherigen
        // Schreibzugriffe für DIESEN Fall abgeschlossen sind - kann also
        // nicht mehr auf einem inzwischen fehlgeschlagenen oder überholten
        // Zwischenstand aufbauen.
        const kern = bestaetigtRef.current.get(fallId) ?? null
        if (!kern) throw new KeinKernFehler()
        // Weicht der jetzt bestätigte Kern von dem ab, was beim Drücken von
        // Enter sichtbar gewählt war (z.B. weil eine dazwischen ausgelöste
        // Auswahl inzwischen fehlgeschlagen ist), darf die Notiz NICHT
        // stillschweigend an die alte Entscheidung gehängt werden - der
        // Mensch ging von etwas anderem aus (Codex-Fund, S5-Review Runde 11).
        if (!kerneGleich(kern, beabsichtigterKern)) throw new KernAbweichungFehler()
        await setzeEntscheidung.mutateAsync({ fallId, eingabe: { ...kern, notiz: notizWert } })
        bestaetigteNotizRef.current.set(fallId, notizWert)
      })
      const notizUnveraendert = meineNotizAbsicht(fallId) === meineNotizVersion
      if (aktuelleIdRef.current === fallId && notizUnveraendert) {
        setNotizEntwurf(notizWert)
      }
      if (aktionsGeneration.current !== meineGeneration) return
      setStatusMeldung({ text: 'gespeichert', istFehler: false })
      // Kein Sprung, wenn währenddessen weitergetippt wurde - sonst verwirft
      // der Fallwechsel genau diesen noch ungespeicherten Text (Codex-Fund,
      // S5-Review Runde 14).
      if (autoAdvanceZielId && notizUnveraendert) springeZu(autoAdvanceZielId)
    } catch (err) {
      if (aktionsGeneration.current !== meineGeneration) return
      if (err instanceof KeinKernFehler) {
        setStatusMeldung({ text: 'Erst eine Entscheidung wählen (1-5), dann speichert Enter die Notiz dazu', istFehler: true })
      } else if (err instanceof KernAbweichungFehler) {
        setStatusMeldung({ text: 'Die Auswahl wurde inzwischen nicht gespeichert - bitte erneut wählen', istFehler: true })
      } else {
        setStatusMeldung({ text: `⛔ NICHT gespeichert (${(err as Error).message})`, istFehler: true })
      }
    }
  }

  /** Legt fest, welcher Beleg bleibt, und schaltet damit "Dublette(n) löschen"
   * frei. Ohne vorherige Wahl beginnt der Tausch beim ersten Beleg der Gruppe.
   * Rein lokal - gespeichert wird erst, wenn eine Option gewählt wird. */
  function tauscheRollen() {
    if (!fall) return
    const ids = fall.beleg_ids
    if (ids.length < 2) return
    const bisher = keeperAnzeige
    const position = bisher ? ids.indexOf(bisher) : -1
    setKeeperWahl({ fallId: aktuelleId, guid: ids[(position + 1) % ids.length] })
  }

  async function zurücknehmen() {
    if (fallAusgeblendet) return // Fall liegt ausserhalb des Suchfilters (s. Definition oben)
    if (!bereit) return
    if (!anzeigeKern) {
      setStatusMeldung({ text: 'Hier gibt es nichts zurückzunehmen', istFehler: true })
      return
    }
    const fallId = aktuelleId
    const meineGeneration = ++aktionsGeneration.current
    const meineNotizVersion = neueNotizAbsicht(fallId)
    const meineAnzeigeVersion = zeigeOptimistisch(fallId, null)
    try {
      await warteschlangeRef.current(fallId, async () => {
        // Erst HIER prüfen (wie speichereNotiz): ein vorheriger, noch
        // wartender Schreibauftrag für denselben Fall kann inzwischen
        // fehlgeschlagen sein - dann gibt es serverseitig nichts zum
        // Zurücknehmen, und das DELETE darf nicht ausgeführt werden, weil es
        // auch bei "nichts zu löschen" `von_mensch = 1` setzt (Codex-Fund,
        // S5-Review Runde 7).
        const kern = bestaetigtRef.current.get(fallId) ?? null
        if (!kern) throw new KeinKernFehler()
        await entferneEntscheidung.mutateAsync(fallId)
        bestaetigtRef.current.set(fallId, null)
        // Das DELETE entfernt die ganze Entscheidungszeile inkl. Notiz -
        // der Server kennt für diesen Fall danach keine Notiz mehr.
        bestaetigteNotizRef.current.set(fallId, '')
      })
      if (aktuelleIdRef.current === fallId && meineNotizAbsicht(fallId) === meineNotizVersion) {
        setNotizEntwurf('')
      }
      if (aktionsGeneration.current !== meineGeneration) return
      setStatusMeldung({ text: 'zurückgenommen', istFehler: false })
    } catch (err) {
      if (anzeigeVersionJeFall.current.get(fallId) === meineAnzeigeVersion) {
        zeigeOptimistisch(fallId, bestaetigtRef.current.get(fallId) ?? null)
      }
      if (aktionsGeneration.current !== meineGeneration) return
      if (err instanceof KeinKernFehler) {
        setStatusMeldung({ text: 'Hier gibt es nichts zurückzunehmen', istFehler: true })
      } else {
        setStatusMeldung({ text: `⛔ Zurücknehmen fehlgeschlagen (${(err as Error).message})`, istFehler: true })
      }
    }
  }

  /** Jede ECHTE Suchänderung (auch das Leeren per Escape) ändert die
   * gefilterte Anzeigereihenfolge und muss deshalb wie eine Navigation einen
   * ausstehenden Auto-Advance überholen - sonst springt der 250ms-Timer zu
   * einem Ziel, das aus der Reihenfolge VOR der Suchänderung stammt und in
   * der Seitenspalte gar nicht mehr sichtbar ist (Codex-Fund, Paritäts-Review
   * Runde 1: springeZu allein bumpte nur bei tatsächlichem Fallwechsel). */
  function setzeSuche(text: string) {
    if (text === suchtext) return
    aktionsGeneration.current += 1
    setSuchtext(text)
  }

  function aufSuchtext(text: string) {
    setzeSuche(text)
    if (!text.trim()) return
    // Zum ersten Treffer springen - über DIESELBE Gruppierung+Sortierung, die
    // die Seitenspalte gleich rendern wird (baueGruppen), nicht über die rohe
    // reihe: bei aktiver Umkehr-Sortierung oder Jahr-Gruppierung wäre der rohe
    // erste Treffer sonst ein SPÄTERER sichtbarer Eintrag (Codex-Fund,
    // Paritäts-Review Runde 2).
    const treffer = baueGruppen(
      reihe.filter(f => passtSuche(f, text.trim(), gruppierungsModus)), neuesteZuerst, gruppierungsModus,
    ).flatMap(g => g.faelle)[0]
    if (treffer) springeZu(treffer.id)
  }

  async function kopiereGuid(guid: string) {
    // Kopieren ist eine reine Lese-Nebenhandlung - sie darf NICHT die globale
    // Aktionsgeneration erhöhen (das würde die Abschlusswirkung einer parallel
    // laufenden Schreibaktion unterdrücken, ohne dass sich am Fall etwas ändert).
    // Stattdessen nur am eigenen Fall festmachen: löst das Clipboard-Promise erst
    // auf, nachdem weitergesprungen wurde, darf die Meldung nicht mehr den
    // inzwischen angezeigten Fall überschreiben (Codex-Fund, S5-Layout-Review).
    const fallId = aktuelleId
    try {
      await navigator.clipboard.writeText(guid)
      if (aktuelleIdRef.current !== fallId) return
      // Eine bereits sichtbare Fehlermeldung (z.B. ein fehlgeschlagenes Speichern)
      // ist wichtiger als eine Kopier-Rückmeldung - in BEIDEN Zweigen nicht
      // überschreiben (Codex-Fund, S5-Layout-Review Runde 3: der Erfolgs-Zweig
      // war zuvor geschützt, der Fehler-Zweig noch nicht - dieselbe Regel muss
      // für beide gelten). Der Vorrang-Check läuft als funktionales Update, NICHT
      // gegen `statusMeldungRef` - der Ref wird erst im passiven Effect gepflegt
      // und kann im selben Tick noch den alten Stand zeigen (Codex-Fund, S5-
      // Layout-Review Runde 4: sonst ist die Prüfung nicht atomar mit dem Setzen).
      setStatusMeldung(bisher => bisher?.istFehler ? bisher : { text: 'GUID kopiert', istFehler: false })
    } catch {
      if (aktuelleIdRef.current !== fallId) return
      setStatusMeldung(bisher => bisher?.istFehler ? bisher : { text: 'Kopieren nicht möglich - GUID von Hand markieren', istFehler: true })
    }
  }

  useEffect(() => {
    function aufTaste(ev: KeyboardEvent) {
      const kontext: TastenKontext = {
        imNotizfeld: document.activeElement === notizRef.current,
        inAnderemFeld: document.activeElement === sucheRef.current,
        shiftTaste: ev.shiftKey,
      }
      const aktion = bestimmeAktion(ev.key, kontext)
      if (!aktion) return

      if (aktion.typ === 'option') {
        // Lehre 1: preventDefault ist Pflicht - sonst landet die Ziffer als Text im
        // gerade fokussierten Feld.
        ev.preventDefault()
        const opt = optionen[aktion.index]
        if (opt) void wähleOption(opt)
        return
      }
      switch (aktion.typ) {
        case 'weiter': gehe(1); break
        case 'zurück': gehe(-1); break
        case 'suche':
          ev.preventDefault()
          window.setTimeout(() => sucheRef.current?.focus(), 0)
          break
        case 'escape':
          // Wie 8766 (Zeile 864: `if(ev.key==='Escape'&&(suche||ev.target===feld))`):
          // ein sichtbarer Suchtext ODER der Fokus im Suchfeld zählt als "in der
          // Suche" - nicht nur der Fokus allein. Kein "zurück zur Liste" mehr:
          // die Arbeitsansicht IST die Hauptansicht, es gibt keine separate
          // Übersichtsseite mehr, zu der Escape zurückkehren könnte
          // (Fachregel: "direkt im Prüfen drin" statt Zwischenklick).
          if (suchtext.trim() || kontext.inAnderemFeld) { setzeSuche(''); sucheRef.current?.blur() }
          break
        case 'notiz-speichern':
          ev.preventDefault()
          void speichereNotiz()
          break
        case 'zurücknehmen':
          void zurücknehmen()
          break
      }
    }
    document.addEventListener('keydown', aufTaste)
    return () => document.removeEventListener('keydown', aufTaste)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [optionen, aktuelleId, index, anzeigeReihenfolge, vorbelegung, notizEntwurf, anzeigeKern, bereit, suchtext])

  return (
    <div className="flex flex-col overflow-hidden" style={{ height: 'calc(100vh - var(--topbar-height) - 3rem)', background: 'var(--color-surface)' }}>
      {/* overflow-hidden auf der Wurzel: die Höhe ist ein fixer calc()-Wert (kein
          echtes Flex-Fill der übergeordneten AppShell). Ohne diese Klammer kann
          Inhalt, der minimal über diese Höhe hinauswächst (z.B. ein PDF-iframe
          mit eigener Mindestgrösse), aus der Box "herauslaufen" - AppShells
          <main overflow-auto> scrollt dann die GESAMTE Seite statt nur die
          interne Liste/PDF-Ansicht, und die Fussleiste mit den Entscheidungs-
          Buttons rutscht dabei unten aus dem Bild (Fachregel). */}
      {/* Kopfzeile: Navigation + Kennzahlen zusammen - wie 8766 oben über der
          ganzen Ansicht, nicht im Detailbereich versteckt. Die Kennzahlen
          standen vorher auf einer eigenen Zwischenseite (index.tsx); jetzt hier,
          weil die Arbeitsansicht selbst die Hauptansicht ist (Fachregel). */}
      <div className="flex items-center justify-between gap-4 px-6 py-4"
           style={{ borderBottom: '1px solid var(--color-border)' }}>
        <div className="flex items-center gap-4 flex-wrap">
          <nav className="flex items-center gap-1">
            {/* Blättern als reine Pfeile wie in 8766 - der Text davor kostete
                Breite, ohne etwas zu erklären, was der Pfeil nicht schon sagt. */}
            <button type="button" onClick={() => gehe(-1)} disabled={index <= 0}
                    title="Vorheriger Fall (Pfeil links)" aria-label="Vorheriger Fall"
                    className={KNOPF_KLASSE} style={knopfStil()}>
              ←
            </button>
            <button type="button" onClick={() => gehe(1)} disabled={index >= anzeigeReihenfolge.length - 1}
                    title="Nächster Fall (Pfeil rechts)" aria-label="Nächster Fall"
                    className={KNOPF_KLASSE} style={knopfStil()}>
              →
            </button>
            {/* Wie 8766s "Nächster offener"/"Nächster unsicherer" - direkt zum
                nächsten Fall mit Handlungsbedarf springen. Der farbige Punkt
                bindet sie an dieselbe Statusfarbe wie Zähler und Seitenspalte,
                damit sie sich von den reinen Blätter-Pfeilen abheben. */}
            <button type="button" onClick={() => springeZuNaechstem('offen')}
                    disabled={!gibtOffenenFall} title="Zum nächsten offenen Fall springen"
                    className={`${KNOPF_KLASSE} ml-1 gap-1.5`} style={knopfStil()}>
              <span aria-hidden style={{ color: FALL_STATUS_FARBE.offen }}>{FALL_STATUS_ZEICHEN.offen}</span>
              Nächster offener
            </button>
            <button type="button" onClick={() => springeZuNaechstem('konflikt')}
                    disabled={!gibtKonfliktFall} title="Zum nächsten widersprüchlichen Fall springen"
                    className={`${KNOPF_KLASSE} gap-1.5`} style={knopfStil()}>
              <span aria-hidden style={{ color: FALL_STATUS_FARBE.konflikt }}>{FALL_STATUS_ZEICHEN.konflikt}</span>
              Nächster Widerspruch
            </button>
          </nav>
          <span className="text-sm whitespace-nowrap" style={{ color: 'var(--color-text-primary)' }}>
            Fall {index + 1} von {anzeigeReihenfolge.length}
          </span>
          {/* Statushierarchie wie in 8766: jeder Zähler trägt Symbol und Farbe
              seines Status - dieselbe Zeichensprache wie die Seitenspalte, damit
              der Blick zwischen Zähler und Liste nicht umlernen muss. Bewusst
              NUR die vier Status, die der Fortschritt real liefert; 8766s
              Aufschlüsselung nach Entscheidungsart (löschen/behalten/komplett)
              gibt es hier nicht und wird nicht erfunden. */}
          <span className="text-sm flex items-center gap-3 flex-wrap">
            <StatusZaehler status="entschieden" bezeichnung="erledigt" wert={statusZaehlung.entschieden} />
            <StatusZaehler status="offen" bezeichnung="offen" wert={statusZaehlung.offen} />
            <StatusZaehler status="konflikt" bezeichnung="widersprüchlich" wert={statusZaehlung.konflikt} />
            <StatusZaehler status="vertagt" bezeichnung="zurückgestellt" wert={statusZaehlung.vertagt} />
            <span style={{ color: 'var(--color-text-muted)' }}>
              = {bearbeitet}/{statusZaehlung.gesamt} bearbeitet
            </span>
          </span>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <input ref={sucheRef} value={suchtext} onChange={e => aufSuchtext(e.target.value)}
                 placeholder="/ Suche: Fall-ID, Frage, Periode…" className="rounded px-3 py-1 text-sm"
                 style={{ border: '1px solid var(--color-border-strong)', background: 'var(--color-surface)', width: '240px' }} />
          {/* Reine Anzeige, KEIN Schreibvorgang (Fachregel):
              wird erst aktiv, wenn nichts Offenes und nichts Widersprüchliches
              mehr da ist, und fasst dann nur zusammen. Was in DATEV tatsächlich
              gelöscht wird, bleibt ein getrennter, bewusster Schritt. */}
          <button type="button" onClick={zeigeAbschluss}
                  disabled={!alleFaelleBearbeitet}
                  title={alleFaelleBearbeitet
                    ? 'Zusammenfassung der Prüfung anzeigen'
                    : 'Erst verfügbar, wenn keine offenen und keine widersprüchlichen Fälle mehr da sind'}
                  className="rounded px-3 py-1 text-sm whitespace-nowrap transition-colors cursor-pointer disabled:opacity-40 disabled:cursor-default enabled:hover:brightness-95"
                  style={{
                    border: '1px solid var(--color-border-strong)',
                    background: alleFaelleBearbeitet ? 'var(--status-active-bg)' : 'transparent',
                    color: alleFaelleBearbeitet ? 'var(--status-active-fg)' : 'var(--color-text-secondary)',
                    fontWeight: alleFaelleBearbeitet ? 600 : 400,
                  }}>
            Prüfung abschließen {alleFaelleBearbeitet ? '✓' : ''}
          </button>
        </div>
      </div>

      {/* Zweite Kopfzeile: Frage + Entscheidungs-Buttons + Notiz - wie 8766s
          <header><div class="zeile2"> direkt UNTER der Navigationszeile, NICHT
          unter den PDFs. Fachregel: "die müssen nach oben" meinte
          wörtlich diese Position (8766-Kopfbereich), nicht nur "ohne Scrollen
          sichtbar" (das war bereits durch das overflow-hidden-Fix von vorher
          erfüllt). Dieser Block steht damit AUSSERHALB von <main> - der PDF-
          Splitbereich darunter zeigt jetzt nur noch die Dokumente. */}
      {fall && !fallAusgeblendet && (
        <div className="px-4 py-2 flex flex-col gap-1.5" style={{ borderBottom: '1px solid var(--color-border)' }}>
          <div className="min-w-0">
            <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
              {fall.periode_von === fall.periode_bis ? fall.periode_von : `${fall.periode_von} bis ${fall.periode_bis}`}
              {' · '}{fall.art === 'fachlich' ? 'Fachlicher Fall' : 'Dublettengruppe'}
              {/* Grund: mindestens ein Beleg dieser Gruppe fehlt im lokalen
                  DATEV-Export-Abgleich (datev_document_export_row) - er wurde
                  entweder in DATEV gelöscht oder ist nur nicht im lokalen
                  Datenspiegel (siehe Handoff: 35 offene GUIDs). Ohne diesen
                  Beleg lässt sich die Entfernen-Option hier nicht sicher
                  ausführen. */}
              {!fall.vollziehbar && ' · Mindestens ein Beleg dieser Gruppe ist FYNESTRA nicht bekannt - hier keine Entscheidung möglich'}
            </span>
            <h2 className="text-base" style={{ color: 'var(--color-text-primary)' }}>
              {fall.frage || 'Fachlicher Prüffall'}
            </h2>
            {fall.status === 'konflikt' && (
              <p className="text-xs" style={{ color: 'var(--color-warning)' }}>
                {KONFLIKT_TEXT[fall.konflikt_grund]}
              </p>
            )}
            {fall.hinweis && (
              <p className="text-xs" style={{ color: 'var(--color-text-secondary)' }}>{fall.hinweis}</p>
            )}
          </div>
          <div className="flex gap-2 flex-wrap items-center">
            {optionen.map(opt => {
              const vorbelegt = opt.eingabe !== null && istBestaetigungDerVorbelegung(opt.eingabe, vorbelegung)
              const gewaehlt = istGewaehlt(opt, anzeigeKern)
              return (
                <button
                  key={opt.index}
                  type="button"
                  disabled={!opt.eingabe || !bereit}
                  title={bereit ? (opt.grund || undefined) : 'Serverstand wird noch bestätigt…'}
                  onClick={() => void wähleOption(opt)}
                  className="rounded px-3 py-1.5 text-sm text-left transition-[filter,background-color] cursor-pointer
                             disabled:opacity-40 disabled:cursor-default enabled:hover:brightness-95"
                  style={{
                    // Anti-Slop: kein farbiger Accent-RAND. Auswahl und Empfehlung
                    // unterscheiden sich über Flaeche und Schriftgewicht - die
                    // Empfehlung traegt jetzt denselben gruenen Ton wie in 8766
                    // (dort `.opt.empfohlen`), damit sie ohne Lesen erkennbar ist.
                    // Eigene Flaeche statt transparent: sonst sahen die Knoepfe
                    // wie Beschriftungen aus (Fachregel).
                    border: '1px solid var(--color-border-strong)',
                    background: gewaehlt ? 'var(--color-cta-bg)'
                      : vorbelegt ? 'var(--status-active-bg)'
                        : 'var(--color-surface)',
                    color: gewaehlt ? 'var(--color-cta-fg)'
                      : vorbelegt ? 'var(--status-active-fg)'
                        : 'var(--color-text-primary)',
                    fontWeight: gewaehlt || vorbelegt ? 600 : 400,
                  }}
                >
                  {/* Kein Zusatz, wenn das Label das Wort schon selbst trägt (z.B.
                      "Dublette(n) löschen (Empfehlung)") - sonst stünde es zweimal
                      auf dem Knopf (Fachregel, wie 8766s CSS-Kommentar
                      dazu: "der Optionstext trägt das Wort bereits"). */}
                  {opt.taste}. {opt.label}{vorbelegt && !gewaehlt && !opt.label.includes('(Empfehlung)') ? ' (Empfehlung)' : ''}
                </button>
              )
            })}
            {/* "Rollen tauschen" wie 8766: bestimmt, welcher Beleg bleibt. Das ist
                nicht nur Komfort - bei Widerspruchsfällen widersprechen sich die
                Quellläufe gegensätzlich, es gibt also keine Vorbelegung, und
                "Dublette(n) löschen" bleibt ohne diese Wahl gesperrt. Der Knopf
                ist damit der Schlüssel, der Option 1 überhaupt freischaltet. */}
            {fall.art === 'dublette' && fall.beleg_ids.length >= 2 && (
              <button type="button" onClick={tauscheRollen} disabled={!bereit}
                      title="Legt fest, welcher Beleg bleibt - schaltet damit „Dublette(n) löschen“ frei"
                      className={KNOPF_KLASSE} style={knopfStil()}>
                ↕ Rollen tauschen
              </button>
            )}
            {anzeigeKern && (
              <button type="button" onClick={() => void zurücknehmen()} disabled={!bereit}
                      title="Getroffene Entscheidung wieder aufheben"
                      className={KNOPF_KLASSE} style={knopfStil()}>
                Zurücknehmen (U)
              </button>
            )}
            {statusMeldung && (
              <span className="text-sm" style={{ color: statusMeldung.istFehler ? 'var(--color-danger)' : 'var(--color-success)' }}>
                {statusMeldung.text}
              </span>
            )}
          </div>
          <textarea
            id="fokus-notiz" ref={notizRef} value={notizEntwurf} rows={2} disabled={!bereit}
            onChange={e => bearbeiteNotiz(e.target.value)}
            placeholder="Notiz · Enter speichert und springt weiter, Shift+Enter = Zeilenumbruch"
            className="rounded px-2 py-1 text-sm disabled:opacity-60"
            style={{ border: '1px solid var(--color-border-strong)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
          />
        </div>
      )}

      {/* Rumpf: links die Fallliste (immer sichtbar, wie 8766s <aside id="liste">),
          rechts der Detailbereich - statt eines Vollbild-Overlays pro Einzelfall
          (Fachregel: "links die Fälle, rechts nebeneinander die
          Belege"). */}
      <div className="flex flex-1 overflow-hidden">
        {/* Seitenspalte in 8766s Designsprache (Fachregel, CSS-Referenz
            .liste-kopf/.monat-kopf/.pos in beleg_pruefung_server.py): eine schmale,
            klebende Bedienleiste mit 11px-Flachelementen und Sortierung als
            DROPDOWN (nicht als Umschalt-Button), Gruppenköpfe mit drehendem
            Chevron + Versal-Beschriftung + Anzahl rechts, 12px-Zeilen mit festem
            Status-Symbol vor dem Text. Die Bedienelemente treten zurück, der
            Inhalt dominiert - vorher war es umgekehrt. */}
        {spalteZu && (
          <button type="button" onClick={() => setSpalteZu(false)}
                  title="Fallliste einblenden"
                  className="shrink-0 cursor-pointer px-1"
                  style={{ borderRight: '1px solid var(--color-border)', background: 'var(--color-surface-raised)', color: 'var(--color-text-secondary)', fontSize: '12px' }}>
            ›
          </button>
        )}
        <aside className={`${spalteZu ? 'hidden' : 'flex'} w-72 shrink-0 overflow-y-auto flex-col`}
               style={{ borderRight: '1px solid var(--color-border)' }}>
          <div className="sticky top-0 z-10 flex items-center gap-1 px-2 py-1"
               style={{ background: 'var(--color-surface-raised)', borderBottom: '1px solid var(--color-border)' }}>
            {/* EIN Icon für Auf-/Zuklappen aller Gruppen (Fachregel:
                "alle zuklappen und alle öffnen müsste ein einziges Icon sein"):
                der Zustand entscheidet die Richtung. Ebenso EIN Icon für die
                Sortierrichtung - Pfeil zeigt den aktiven Zustand, Klick kehrt um. */}
            {/* Während einer Suche sind alle Gruppen erzwungen offen - der
                Toggle wäre dann wirkungslos und sein Icon würde lügen, also
                deaktiviert statt verwirrend (Codex-Fund, Paritäts-Review R1). */}
            <button type="button"
                    disabled={Boolean(suchtext.trim())}
                    onClick={() => setEingeklapptGruppen(
                      gruppen.every(g => eingeklapptGruppen.has(g.schlüssel))
                        ? new Set()
                        : new Set(gruppen.map(g => g.schlüssel)),
                    )}
                    title={suchtext.trim()
                      ? 'während der Suche sind alle Gruppen geöffnet'
                      : gruppen.every(g => eingeklapptGruppen.has(g.schlüssel)) ? 'alle Gruppen öffnen' : 'alle Gruppen zuklappen'}
                    className="cursor-pointer disabled:opacity-40 disabled:cursor-default"
                    style={{ font: 'inherit', fontSize: '12px', lineHeight: 1, padding: '3px 6px', border: '1px solid var(--color-border-strong)', background: 'var(--color-surface)', color: 'var(--color-text-secondary)' }}>
              {gruppen.every(g => eingeklapptGruppen.has(g.schlüssel)) ? '⊞' : '⊟'}
            </button>
            <button type="button" onClick={() => schalteSortierung(!neuesteZuerst)}
                    title={neuesteZuerst ? 'neueste zuerst - klicken für älteste zuerst' : 'älteste zuerst - klicken für neueste zuerst'}
                    className="cursor-pointer"
                    style={{ font: 'inherit', fontSize: '12px', lineHeight: 1, padding: '3px 6px', border: '1px solid var(--color-border-strong)', background: 'var(--color-surface)', color: 'var(--color-text-secondary)' }}>
              {neuesteZuerst ? '↓' : '↑'}
            </button>
            <select value={gruppierungsModus} title="Gruppierung"
                    onChange={e => schalteGruppierung(e.target.value as GruppierungsModus)}
                    className="cursor-pointer"
                    style={{ font: 'inherit', fontSize: '11px', padding: '2px 3px', border: '1px solid var(--color-border-strong)', background: 'var(--color-surface)', color: 'var(--color-text-secondary)' }}>
              <option value="status">nach Status</option>
              <option value="jahr">nach Jahr</option>
              <option value="monat">nach Monat</option>
            </select>
            <button type="button" onClick={() => setSpalteZu(true)}
                    title="Fallliste einklappen"
                    className="ml-auto cursor-pointer"
                    style={{ font: 'inherit', fontSize: '12px', lineHeight: 1, padding: '3px 6px', border: '1px solid var(--color-border-strong)', background: 'var(--color-surface)', color: 'var(--color-text-secondary)' }}>
              ‹
            </button>
          </div>
          {gruppen.length === 0 && suchtext.trim() && (
            <div className="px-3 py-4" style={{ fontSize: '12px', color: 'var(--color-text-muted)' }}>
              Kein Treffer für „{suchtext.trim()}”.
            </div>
          )}
          {gruppen.map(gruppe => {
            // Während einer Suche sind alle Gruppen offen (wie 8766) - Treffer
            // in zugeklappten Gruppen wären sonst unsichtbar.
            const eingeklappt = suchtext.trim() ? false : eingeklapptGruppen.has(gruppe.schlüssel)
            // Auch im Monats-Modus: sonst verriete der Gruppenkopf nicht, ob in
            // diesem Zeitraum noch Arbeit steckt.
            const offeneImJahr = gruppierungsModus !== 'status'
              ? gruppe.faelle.filter(f => f.status === 'konflikt' || f.status === 'offen').length
              : 0
            const zahlen = gruppierungsModus === 'status'
              ? null
              : zahlenFuerGruppe(monatsbilanz.data, gruppierungsModus, gruppe.schlüssel)
            const bilanzGescheitert = gruppierungsModus !== 'status' && monatsbilanz.isError
            return (
              <div key={gruppe.schlüssel}>
                <button
                  type="button"
                  onClick={() => setEingeklapptGruppen(bisherige => {
                    const neu = new Set(bisherige)
                    if (neu.has(gruppe.schlüssel)) neu.delete(gruppe.schlüssel)
                    else neu.add(gruppe.schlüssel)
                    return neu
                  })}
                  className="flex w-full items-center gap-1.5 text-left cursor-pointer hover:brightness-95"
                  style={{ padding: '6px 8px', borderBottom: '1px solid var(--color-border)', background: 'var(--color-surface-raised)' }}
                >
                  <span aria-hidden className="shrink-0 text-center"
                        style={{ width: '0.85rem', fontSize: '11px', color: 'var(--color-text-muted)',
                                 transform: eingeklappt ? 'none' : 'rotate(90deg)', transition: 'transform .15s' }}>
                    ▸
                  </span>
                  <span className="font-bold uppercase" style={{ fontSize: '11px', letterSpacing: '.04em', color: gruppe.farbe ?? 'var(--color-text-primary)' }}>
                    {gruppe.titel}
                  </span>
                  <span className="ml-auto" style={{ fontSize: '11px', color: 'var(--color-text-muted)' }}>
                    {gruppe.faelle.length}{' '}
                    {suchtext.trim() ? 'Treffer' : (gruppe.faelle.length === 1 ? 'Fall' : 'Fälle')}
                    {/* Im Jahr-Modus wie 8766s "X offen"-Zusatz: sonst verrät
                        der Gruppenkopf nicht, ob im Jahr noch Arbeit steckt. */}
                    {offeneImJahr > 0 && (
                      <> · <b style={{ color: 'var(--color-warning)', fontWeight: 600 }}>{offeneImJahr} offen</b></>
                    )}
                  </span>
                </button>
                {zahlen && (
                  <KontoZeile zahlen={zahlen} sucheAktiv={!!suchtext.trim()}
                              jahresRaster={gruppierungsModus === 'jahr'} />
                )}
                {/* Ein gescheiterter Abruf darf nicht so aussehen, als seien für
                    diesen Zeitraum gar keine Zahlen vorgesehen. Beim LADEN bleibt
                    die Zeile bewusst weg (sie kommt gleich), nur der Fehler wird
                    benannt. */}
                {!zahlen && bilanzGescheitert && gruppe.schlüssel !== OHNE_DATUM && (
                  <div style={KOPF_ZUSATZ_STIL}>Kontobewegungen nicht geladen</div>
                )}
                {!eingeklappt && gruppe.faelle.map(f => (
                  <button
                    key={f.id}
                    ref={f.id === aktuelleId ? aktiveZeileRef : undefined}
                    type="button"
                    onClick={() => springeZu(f.id)}
                    className="flex w-full items-baseline gap-1.5 text-left cursor-pointer overflow-hidden hover:bg-[var(--color-surface-raised)]"
                    style={{
                      padding: '4px 8px',
                      fontSize: '12px',
                      borderBottom: '1px solid var(--color-border)',
                      background: f.id === aktuelleId ? 'var(--status-active-bg)' : 'transparent',
                      fontWeight: f.id === aktuelleId ? 600 : 400,
                    }}
                  >
                    <span aria-hidden className="shrink-0" style={{ width: '0.75rem', color: FALL_STATUS_FARBE[f.status] }}>
                      {FALL_STATUS_ZEICHEN[f.status]}
                    </span>
                    {/* Reihenfolge wie 8766s Zeilentext (Datum · Name · Betrag) statt
                        Name links + Datum rechts (Fachregel). */}
                    <span className="truncate" style={{ color: 'var(--color-text-primary)' }}>
                      {/* Die Zeile nennt den Belegmonat der Gruppierung.
                          Denselben Text durchsucht `passtSuche`. */}
                      {markiere(`${zeitTextVon(f, gruppierungsModus)} · ${anzeigeName(f)}`, suchtext.trim())}
                    </span>
                  </button>
                ))}
              </div>
            )
          })}
        </aside>

        <main className="flex-1 flex flex-col overflow-hidden">
          {!fall && (
            <div className="flex h-full items-center justify-center text-sm" style={{ color: 'var(--color-text-muted)' }}>
              {fallQuery.isError ? 'Fall konnte nicht geladen werden.' : 'Wird geladen…'}
            </div>
          )}

          {fall && fallAusgeblendet && (
            <div className="flex h-full items-center justify-center text-sm" style={{ color: 'var(--color-text-muted)' }}>
              Kein Fall in dieser Auswahl - Suche anpassen oder mit Escape leeren.
            </div>
          )}

          {fall && !fallAusgeblendet && (
            // Die Dokumente Seite an Seite - echte lokale PDFs aus 8766s
            // Beleg-Manifest (Fachregel: "füge mal echte Daten
            // ein... damit wir sehen, wie das wirklich aussieht"). Rollen wie
            // in 8766: BEHALTEN grün / LÖSCHKANDIDAT rot, abgeleitet aus der
            // geltenden (optimistisch angezeigten) Entscheidung bzw. der
            // Vorbelegung; bei Konflikt bewusst neutral - genau diese
            // Entscheidung soll der Mensch hier ja erst treffen.
            <div className="flex-1 flex min-h-0">
                {dokumente.data?.length === 0 && (
                  <div className="flex-1 flex items-center justify-center text-sm" style={{ color: 'var(--color-text-muted)' }}>
                    Zu diesem Fall sind keine Beleg-Dokumente bekannt.
                  </div>
                )}
                {(dokumente.data ?? []).map(dok => {
                  const rolle = rolleFuer(dok.guid)
                  const rolleFarbe = rolle === 'behalten' ? 'var(--color-success)'
                    : rolle === 'löschen' ? 'var(--color-danger)' : 'var(--color-text-primary)'
                  const info = dok.guid ? fall.beleg_anzeige.find(b => b.guid === dok.guid) : undefined
                  const istBild = /[.](jpg|jpeg|png|tif|tiff|gif|webp)$/i.test(dok.datei)
                  return (
                    <div key={dok.nr} className="flex-1 flex flex-col min-w-0"
                         style={{ borderRight: '1px solid var(--color-border)' }}>
                      <div className="px-2 py-1" style={{ fontSize: '11px', borderBottom: '1px solid var(--color-border)', color: 'var(--color-text-secondary)' }}>
                        <span className="font-bold" style={{ color: rolleFarbe }}>
                          {rolle === 'behalten' ? 'BEHALTEN' : rolle === 'löschen' ? 'LÖSCHKANDIDAT' : 'BELEG'}
                        </span>
                        {info?.name && <> · {info.name}</>}
                        {info?.betrag != null && <> · {info.betrag.toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} €</>}
                        <div className="font-mono truncate" style={{ color: 'var(--color-text-muted)' }}>
                          {dok.datei || '(Dateiname unbekannt)'}
                        </div>
                        {dok.guid && (
                          <div className="flex items-center gap-1.5 font-mono" style={{ color: 'var(--color-text-muted)' }}>
                            <span className="truncate">{dok.guid}</span>
                            <button type="button" onClick={() => void kopiereGuid(dok.guid!)}
                                    className="shrink-0 cursor-pointer px-1"
                                    style={{ border: '1px solid var(--color-border-strong)', color: 'var(--color-text-muted)' }}>
                              kopieren
                            </button>
                            {DATEV_BELEGUEBERSICHT_URL && <a href={DATEV_BELEGUEBERSICHT_URL} target="_blank" rel="noreferrer"
                               className="shrink-0 px-1" style={{ border: '1px solid var(--color-border-strong)', color: 'var(--color-text-muted)' }}>
                              DATEV ↗
                            </a>}
                          </div>
                        )}
                      </div>
                      {dok.vorhanden ? (
                        istBild ? (
                          <div className="flex-1 overflow-auto flex items-start justify-center" style={{ background: 'var(--color-surface-raised)' }}>
                            <img src={dokumentUrl(fall.id, dok.nr)} alt={dok.datei} className="max-w-full h-auto" />
                          </div>
                        ) : (
                          <iframe title={dok.datei} src={dokumentUrl(fall.id, dok.nr)} className="flex-1 w-full" style={{ border: 'none' }} />
                        )
                      ) : (
                        <div className="flex-1 flex items-center justify-center px-4 text-center text-sm" style={{ color: 'var(--color-text-muted)' }}>
                          PDF lokal nicht auffindbar - bitte in DATEV UO ansehen{dok.datei ? ` (${dok.datei})` : ''}
                        </div>
                      )}
                    </div>
                  )
                })}
            </div>
          )}
        </main>
      </div>
    </div>
  )
}
