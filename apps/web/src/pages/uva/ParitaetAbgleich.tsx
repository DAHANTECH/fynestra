import { useUstvaParitaetMutation } from '@/lib/api/ustvaParitaet'
import { kennzahlAnzeige, paritaetStatusfarbe, paritaetStatustexte, passendeParitaet } from './paritaet'

export function ParitaetAbgleich({ monat }: { monat: string }) {
  const abgleich = useUstvaParitaetMutation()
  const antwort = passendeParitaet(abgleich.data, monat)
  return (
    <section className="flex flex-col gap-3" aria-label="Abgleich mit dem Steuerpaket-Generator">
      <h2 className="text-base font-semibold">Abgleich mit dem Steuerpaket-Generator</h2>
      <button
        type="button"
        className="self-start h-9 px-3 rounded-[var(--radius-sm)] text-sm font-semibold"
        style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
        disabled={abgleich.isPending}
        onClick={() => abgleich.mutate(monat)}
      >
        {abgleich.isPending ? 'Abgleich läuft …' : 'Abgleich starten (dauert einige Minuten)'}
      </button>
      {abgleich.isPending && <p role="status" className="text-sm">Der Steuerpaket-Generator rechnet. Bitte warten.</p>}
      {abgleich.isError && abgleich.variables === monat && (
        <p role="alert" className="text-sm" style={{ color: 'var(--color-danger)' }}>
          Abgleich fehlgeschlagen: {abgleich.error.message}
        </p>
      )}
      {antwort && !abgleich.isPending && !abgleich.isError && (
        <>
          <p role="status" className="text-sm font-semibold" style={{ color: paritaetStatusfarbe[antwort.ergebnis] }}>Gesamtergebnis: {paritaetStatustexte[antwort.ergebnis]}</p>
          {antwort.paket_gate_rot && (
            <p className="text-sm">Prüf-Gate des Probelaufs rot (Paket nicht versandfertig). Die Kennzahlen sind trotzdem vollständig gerechnet.</p>
          )}
          {antwort.soll_quelle && <p className="text-sm">Übermittelt: {antwort.soll_quelle.stand ?? 'Stand fehlt'}; Ticket: {antwort.soll_quelle.ticket ?? 'fehlt'}</p>}
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr>{['Kennzahl', 'Übermittelt', 'Generator', 'Differenz', 'Status'].map(text => (
                <th key={text} className={`p-2 ${['Übermittelt', 'Generator', 'Differenz'].includes(text) ? 'text-right' : 'text-left'}`} style={{ borderBottom: '1px solid var(--color-border)' }}>{text}</th>
              ))}</tr></thead>
              <tbody>{antwort.kennzahlen.map(zeile => (
                <tr key={zeile.kz}>
                  <td className="p-2" style={{ borderBottom: '1px solid var(--color-border)' }}>{zeile.kz}</td>
                  {[zeile.soll, zeile.ist, zeile.differenz].map((wert, index) => (
                    <td key={index} className="p-2 text-right tabular-nums" style={{ borderBottom: '1px solid var(--color-border)' }}>{kennzahlAnzeige(wert)}</td>
                  ))}
                  <td className="p-2 font-semibold" style={{ borderBottom: '1px solid var(--color-border)', color: paritaetStatusfarbe[zeile.status] }}>
                    {paritaetStatustexte[zeile.status]}
                  </td>
                </tr>
              ))}</tbody>
            </table>
          </div>
        </>
      )}
    </section>
  )
}
