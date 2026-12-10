import { StarteHier } from '@/components/erste-schritte/StarteHier'
import { useEffect, useState, type CSSProperties, type ReactNode } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { apiClient } from '@/lib/api/client'
import { belegImportText, belegErfolgText, belegMuster, type BelegImportSummary } from './belegImportText'
import { PageContainer } from '@/components/layout/PageContainer'
import {
  useCommitDocumentFyrstCsvDraft,
  useCreateDocumentFyrstCsvDraft,
} from '@/lib/api/documents'
import { fahrtenMuster, tankMuster } from './importMuster'
import { ablageText, bankImportText } from './importText'
import bankMuster from './muster/bankumsaetze.csv?raw'
import kundenMuster from './muster/kunden.csv?raw'
import fixkostenMuster from './muster/fixkosten.csv?raw'

// Kontoauszüge und Ausgabebelege werden hier geprüft und übernommen.
// Weitere Importe sind auf den jeweiligen Fachseiten verlinkt.

const knopf: CSSProperties = {
  border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)', padding: '6px 12px',
  background: 'var(--color-surface)', color: 'var(--color-text-primary)',
}
const karte: CSSProperties = { background: 'var(--color-surface)', border: '1px solid var(--color-border)' }
const leise: CSSProperties = { color: 'var(--color-text-muted)' }

function Muster({ name, inhalt }: { name: string; inhalt: string }) {
  return <a className="underline" download={name} href={`data:text/csv;charset=utf-8,${encodeURIComponent(inhalt)}`}>
    Beispieldatei {name}
  </a>
}

function Spalten({ zeilen }: { zeilen: [string, string][] }) {
  return <table className="w-full text-sm"><tbody>{zeilen.map(([spalte, text]) => <tr key={spalte}>
    <td className="py-1 pr-3 align-top font-mono whitespace-nowrap">{spalte}</td>
    <td className="py-1 align-top" style={leise}>{text}</td>
  </tr>)}</tbody></table>
}

function Abschnitt({ id, titel, wirkung, children }: { id?: string; titel: string; wirkung: string; children: ReactNode }) {
  return <section id={id} className="rounded-[var(--radius-card)] p-4 flex flex-col gap-3" style={karte}>
    <div>
      <h2 className="font-semibold">{titel}</h2>
      <p className="text-sm" style={leise}>{wirkung}</p>
    </div>
    {children}
  </section>
}

function BankUpload() {
  const [datei, setDatei] = useState<File>()
  const draftMutation = useCreateDocumentFyrstCsvDraft()
  const commitMutation = useCommitDocumentFyrstCsvDraft()
  const laeuft = draftMutation.isPending || commitMutation.isPending
  const entwurf = draftMutation.data?.draft
  const ablage = ablageText(draftMutation.data?.storage ?? null)
  const fehlerZeilen = (draftMutation.data?.preview_rows ?? []).filter(z => z.row_status === 'error').slice(0, 5)
  const fehler = draftMutation.error ?? commitMutation.error

  return <div className="flex flex-col gap-3">
    <label className="text-sm">CSV-Datei (höchstens 5 MB)<br />
      <input type="file" accept=".csv" disabled={laeuft} className="max-w-full"
        onChange={e => { setDatei(e.target.files?.[0]); draftMutation.reset(); commitMutation.reset() }} />
    </label>
    <div className="flex flex-wrap gap-2">
      <button style={knopf} disabled={!datei || laeuft} onClick={() => datei && draftMutation.mutate({ file: datei })}>Prüfen</button>
      <button style={knopf} disabled={!entwurf || entwurf.importable_count === 0 || laeuft || commitMutation.isSuccess}
        onClick={() => entwurf && commitMutation.mutate({ draftId: entwurf.id })}>
        {entwurf ? `${entwurf.importable_count} Buchungen übernehmen` : 'Übernehmen'}
      </button>
    </div>
    {fehler && <p role="alert" style={{ color: 'var(--color-danger)' }}>{fehler instanceof Error ? fehler.message : String(fehler)}</p>}
    {entwurf && <p role="status" className="text-sm">{bankImportText(entwurf)}</p>}
    {ablage && <p className="text-sm" style={leise}>{ablage}</p>}
    {fehlerZeilen.length > 0 && <ul className="text-sm list-disc pl-5" style={leise}>
      {fehlerZeilen.map(z => <li key={z.id}>Zeile {z.row_no}: {z.error_message}</li>)}
    </ul>}
    {commitMutation.data && <p role="status" className="text-sm">
      {commitMutation.data.inserted_count} Buchungen übernommen, {commitMutation.data.skipped_duplicate_count} Dubletten übersprungen.{' '}
      <Link className="underline" to="/finanz-cockpit">Zum Finanz-Cockpit</Link>
    </p>}
  </div>
}

interface BelegImportResult extends BelegImportSummary {
  rows: { row_no: number; status: 'neu' | 'schon vorhanden' | 'fehlerhaft'; reason: string | null }[]
}

function BelegUpload() {
  const [datei, setDatei] = useState<File>()
  const qc = useQueryClient()
  const senden = (commit: boolean) => {
    if (!datei) throw new Error('Bitte eine CSV-Datei auswählen')
    if (datei.size > 5 * 1024 * 1024) throw new Error('CSV-Datei darf höchstens 5 MB groß sein')
    const form = new FormData()
    form.append('file', datei)
    return apiClient.upload<BelegImportResult>(`/expenses/import?commit=${commit}`, form)
  }
  const prüfen = useMutation({ mutationFn: () => senden(false) })
  const übernehmen = useMutation({
    mutationFn: () => senden(true),
    onSuccess: async () => {
      await Promise.all([
        'belegliste', 'vorsteuer-belegliste', 'tax-classification', 'steuerpaket-preview',
        'tax-package-source-readiness', 'tax-package', 'finance-cockpit', 'overview', 'vendors',
        'ustva-protokoll', 'tax-filing', 'tax-package-runs', 'steuerpaket-zahlungshistorie',
      ].map(key => qc.invalidateQueries({ queryKey: [key] })))
    },
  })
  const läuft = prüfen.isPending || übernehmen.isPending
  const entwurf = prüfen.data
  const ergebnis = übernehmen.data ?? entwurf
  const fehler = prüfen.error ?? übernehmen.error
  const fehlerZeilen = (ergebnis?.rows ?? []).filter(row => row.status === 'fehlerhaft').slice(0, 5)

  return <div className="flex flex-col gap-3">
    <label className="text-sm">CSV-Datei (höchstens 5 MB)<br />
      <input type="file" accept=".csv" disabled={läuft} className="max-w-full"
        onChange={event => { setDatei(event.target.files?.[0]); prüfen.reset(); übernehmen.reset() }} />
    </label>
    <div className="flex flex-wrap gap-2">
      <button style={knopf} disabled={!datei || läuft} onClick={() => { übernehmen.reset(); prüfen.mutate() }}>Prüfen</button>
      <button style={knopf} disabled={!entwurf || entwurf.new_count === 0 || läuft || übernehmen.isSuccess}
        onClick={() => übernehmen.mutate()}>
        {entwurf ? `${entwurf.new_count} Belege übernehmen` : 'Übernehmen'}
      </button>
    </div>
    {fehler && <p role="alert" style={{ color: 'var(--color-danger)' }}>{fehler.message}</p>}
    {ergebnis && <p role="status" className="text-sm">{belegImportText(ergebnis)}</p>}
    {fehlerZeilen.length > 0 && <ul className="text-sm list-disc pl-5" style={leise}>
      {fehlerZeilen.map(row => <li key={row.row_no}>Zeile {row.row_no}: {row.reason}</li>)}
    </ul>}
    {übernehmen.data && <p role="status" className="text-sm">
      {belegErfolgText(übernehmen.data)}{' '}
      <Link className="underline" to="/finanz-cockpit">Zum Finanz-Cockpit</Link>
    </p>}
  </div>
}

export default function ImportSeite() {
  const { hash } = useLocation()
  useEffect(() => {
    if (hash) document.getElementById(hash.slice(1))?.scrollIntoView()
  }, [hash])
  return <PageContainer title="Daten importieren">
    <div className="flex flex-col gap-4" style={{ color: 'var(--color-text-primary)' }}>
      <details>
        <summary className="cursor-pointer font-semibold">Starte hier: Schritt für Schritt</summary>
        <StarteHier />
      </details>
      <p className="text-sm" style={leise}>
        So kommen deine eigenen Zahlen in FYNESTRA. Jede Datei wird erst geprüft, bevor Buchungen
        gespeichert werden; doppelte Zeilen werden erkannt. Verarbeitet wird nur in deiner eigenen
        Instanz. Ist in den Einstellungen eine Google-Drive-Ablage verbunden, legt FYNESTRA die
        Originaldatei des Kontoauszugs schon beim Prüfen dort ab.
      </p>

      <div className="grid gap-4 grid-cols-1 lg:grid-cols-2">
        <Abschnitt id="bankumsaetze" titel="Bankumsätze" wirkung="Füllt Kontostand, Ein- und Ausgänge je Monat und den Geschäftsverlauf.">
          <Spalten zeilen={[
            ['Datum', 'TT.MM.JJJJ, TT.MM.JJ oder JJJJ-MM-TT'],
            ['Betrag', 'positiv = Eingang, negativ = Ausgang; 1.234,56 oder 1,234.56'],
            ['Gegenpartei', 'optional: Name von Kunde oder Lieferant'],
            ['Verwendungszweck', 'optional'],
          ]} />
          <p className="text-sm" style={leise}>
            Trennzeichen Semikolon, Komma oder Tabulator. Die meisten Bankexporte passen direkt
            (Spalten wie Buchungstag, Betrag (€), Auftraggeber/Empfänger, Amount). Statt einer
            Betragsspalte gehen auch die Spalten Eingang und Ausgang, statt Vorzeichen eine Spalte Soll/Haben (S/H).
          </p>
          <Muster name="bankumsaetze.csv" inhalt={bankMuster} />
          <BankUpload />
        </Abschnitt>

        <Abschnitt titel="Ausgangsrechnungen" wirkung="Zählen als Umsatz im Cockpit, in der USt-Voranmeldung und in der EÜR.">
          <p className="text-sm">
            Rechnungen schreibst du direkt in FYNESTRA, dann sind Nummer, Steuer und PDF richtig.
            Ein Agent kann sie über die Schnittstelle anlegen.
          </p>
          <Link className="underline" to="/rechnung-erstellen">Rechnung erstellen</Link>
        </Abschnitt>

        <Abschnitt id="kunden" titel="Kunden" wirkung="Kundenliste und Rechnungsempfänger.">
          <Spalten zeilen={[
            ['name', 'Pflicht'],
            ['email', 'optional; gleiche E-Mail aktualisiert einen vorhandenen Kunden'],
            ['strasse, plz, ort, land', 'optional; land als DE, AT, ...'],
          ]} />
          <Muster name="kunden.csv" inhalt={kundenMuster} />
          <Link className="underline" to="/revenue">Zum Kunden-Import</Link>
        </Abschnitt>

        <Abschnitt titel="Fixkosten" wirkung="Monatliche Fixkosten von Firma und privat, Break-even.">
          <Spalten zeilen={[
            ['Name', 'Pflicht'],
            ['Betrag', 'Pflicht, Euro je Monat'],
            ['Kategorie, Vorsteuer, Einmalig', 'optional, nur Firma; ja oder nein'],
          ]} />
          <Muster name="fixkosten.csv" inhalt={fixkostenMuster} />
          <p className="text-sm" style={leise}>Auch Excel-Dateien (.xlsx) werden gelesen.</p>
          <Link className="underline" to="/breakeven">Zum Fixkosten-Import</Link>
        </Abschnitt>

        <Abschnitt titel="Fahrten und Tankbuchungen" wirkung="Fahrtenbuch und Kilometerpauschale.">
          <Spalten zeilen={[
            ['datum, km, betrieblich', 'Pflicht; betrieblich als ja oder nein'],
            ['start, ziel, zweck, abfahrt, ankunft', 'optional'],
            ['Tankbuchungen: datum, betrag', 'Pflicht; ort, anbieter, uhrzeit optional'],
          ]} />
          <div className="flex flex-wrap gap-4">
            <Muster name="fahrten.csv" inhalt={fahrtenMuster} />
            <Muster name="tankbuchungen.csv" inhalt={tankMuster} />
          </div>
          <Link className="underline" to="/fahrten">Zum Fahrten-Import</Link>
        </Abschnitt>

        <Abschnitt id="ausgabebelege" titel="Ausgabebelege" wirkung="Betriebsausgaben und Vorsteuer.">
          <Spalten zeilen={[
            ['Datum', 'Pflicht: TT.MM.JJJJ, TT.MM.JJ oder JJJJ-MM-TT'],
            ['Lieferant, Rechnungsnummer', 'Pflicht'],
            ['Brutto', 'Pflicht: positiver Euro-Betrag, z. B. 119,00'],
            ['USt-Satz', 'Pflicht: 0, 7 oder 19, auch mit Prozentzeichen'],
            ['Netto', 'optional: höchstens 1 Cent Abweichung vom berechneten Netto'],
            ['Beschreibung', 'optional'],
            ['Land', 'optional: Ländercode; ohne Spalte gilt das Lieferantenland, bei neuen Lieferanten DE'],
          ]} />
          <p className="text-sm" style={leise}>
            Semikolon, Komma oder Tabulator; UTF-8 oder Windows-1252. Vorsteuer zählt nur bei
            deutschem Lieferantenland und 7 oder 19 Prozent. Abweichende Lieferantenländer sind
            Zeilenfehler. Vorhandene Lieferantendaten werden nicht geändert.
          </p>
          <Muster name="ausgabebelege.csv" inhalt={belegMuster} />
          <BelegUpload />
        </Abschnitt>

        <Abschnitt titel="Per Skript oder KI-Agent" wirkung="Alle Importe gibt es auch als REST-Schnittstelle auf diesem Rechner.">
          <p className="text-sm">
            Die Beschreibung aller Endpunkte liegt unter{' '}
            <a className="underline" href="/api/docs" target="_blank" rel="noreferrer">/api/docs</a>,
            eine Anleitung mit Beispielen in{' '}
            <a className="underline" href="https://github.com/DAHANTECH/fynestra/blob/main/docs/API.md" target="_blank" rel="noreferrer">docs/API.md</a>.
            Die Schnittstelle hat keine Anmeldung; gib sie nie ins Internet frei.
          </p>
        </Abschnitt>
      </div>
    </div>
  </PageContainer>
}
