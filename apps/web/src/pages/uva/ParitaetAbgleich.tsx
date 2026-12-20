import { useUstvaParitaetMutation } from '@/lib/api/ustvaParitaet'
import { kennzahlAnzeige, paritaetStatusfarbe, paritaetStatustexte, passendeParitaet, steuerfallGruppen, steuerfallLabel, steuerfallPasstZurKennzahl } from './paritaet'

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
          {antwort.steuerfaelle && (
            <details className="text-sm">
              <summary className="cursor-pointer font-semibold">Steuerfälle je Bestellung ({antwort.steuerfaelle.length})</summary>
              {steuerfallGruppen(antwort.steuerfaelle).map(gruppe => {
                const passt = steuerfallPasstZurKennzahl(gruppe.kz, gruppe.summe, antwort.kennzahlen)
                return (
                  <div key={gruppe.kz} className="mt-3">
                    <h3 className="font-semibold">
                      {steuerfallLabel(gruppe.kz)} · {gruppe.anzahl} · {['AT', 'OSS', 'unbekannt'].includes(gruppe.kz) ? 'Brutto' : 'Netto'}: {kennzahlAnzeige(gruppe.summe)}
                      {passt !== null && (
                        <span className="ml-2" style={{ color: passt ? 'var(--color-success)' : 'var(--color-danger)' }}>
                          {passt ? '✓ Kennzahl stimmt überein' : '⚠ Kennzahl stimmt nicht überein oder Betrag fehlt'}
                        </span>
                      )}
                    </h3>
                    <div className="overflow-x-auto">
                      <table className="w-full text-sm">
                        <thead><tr>{['Bestellung', 'Land', 'Netto', 'USt', 'Brutto', 'Zahltag', 'Quelle', 'Teilsendung', 'Nachweis'].map(text => (
                          <th key={text} className={`p-2 ${['Netto', 'USt', 'Brutto'].includes(text) ? 'text-right' : 'text-left'}`} style={{ borderBottom: '1px solid var(--color-border)' }}>{text}</th>
                        ))}</tr></thead>
                        <tbody>{gruppe.faelle.map((fall, index) => (
                          <tr key={index} style={{ borderBottom: '1px solid var(--color-border)' }}>
                            <td className="p-2">{fall.bestellung}</td>
                            <td className="p-2">{fall.land ?? '–'}</td>
                            {[fall.netto, fall.ust, fall.brutto].map((wert, index) => (
                              <td key={index} className="p-2 text-right tabular-nums whitespace-nowrap">{kennzahlAnzeige(wert)}</td>
                            ))}
                            <td className="p-2 whitespace-nowrap">{fall.zahltag ?? '–'}{fall.zahltag_korrigiert ? ' (korrigiert)' : ''}</td>
                            <td className="p-2">{fall.quelle === 'automatik' ? 'Automatik' : fall.quelle === 'fynestra' ? 'Eigene Rechnung' : 'Prüfstand'}</td>
                            <td className="p-2">{fall.teilsendung ? 'Teilsendung' : '–'}</td>
                            <td className="p-2"><span className="block max-w-64 truncate" title={fall.nachweis ?? undefined}>{fall.nachweis ?? '–'}</span></td>
                          </tr>
                        ))}</tbody>
                      </table>
                    </div>
                  </div>
                )
              })}
            </details>
          )}
          {antwort.steuerfaelle_hinweis && <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>{antwort.steuerfaelle_hinweis}</p>}
        </>
      )}
    </section>
  )
}
