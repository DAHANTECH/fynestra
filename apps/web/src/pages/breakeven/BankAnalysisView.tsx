import { Fragment, useMemo, useState } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import type { BankAnalysis, BankGroup, BankGroupType } from '@/lib/api/breakeven'

// G4 Slice 1: Read-only Zahlungsanalyse-Viewer fuer einen Kontobewegungs-Export. Volle
// Kostenkontrolle: nach Typ umschaltbar, je Empfaenger-Gruppe aufklappbarer Zahlungsverlauf +
// Schwankung. KEINE Uebernahme hier (Slice 2): nur Typ 'wiederkehrend' wird spaeter zu Fixkosten.
// Anti-slop: neutrale 1px-Linien, scharfe Ecken an Info-Containern, border-radius nur an
// interaktiven Elementen, Token-Farben, echte Umlaute.

const EUR = new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' })
const eur = (n: number) => EUR.format(n)

const TYPE_LABEL: Record<BankGroupType, string> = {
  wiederkehrend: 'Wiederkehrend',
  einmalig: 'Einmalig',
  steuer_termin: 'Steuer & Termin',
  karten_sammel: 'Karten-Sammel',
  umbuchung_entnahme: 'Umbuchung/Entnahme',
  einzahlung: 'Einzahlung',
}

const CADENCE_LABEL: Record<string, string> = {
  monatlich: 'monatlich', quartalsweise: 'quartalsweise', jaehrlich: 'jährlich',
  unregelmaessig: 'unregelmäßig', einmalig: 'einmalig',
}

// Filter-Reiter (volle Kostenkontrolle). 'sonstiges' buendelt Karten-Sammel + Umbuchung/Entnahme.
type Tab = 'wiederkehrend' | 'einmalig' | 'steuer_termin' | 'einzahlung' | 'sonstiges' | 'alle'

const TAB_LABEL: Record<Tab, string> = {
  wiederkehrend: 'Wiederkehrend', einmalig: 'Einmalig', steuer_termin: 'Steuer & Termin',
  einzahlung: 'Einzahlungen', sonstiges: 'Sonstiges', alle: 'Alle',
}

function inTab(g: BankGroup, tab: Tab): boolean {
  if (tab === 'alle') return true
  if (tab === 'sonstiges') return g.type === 'karten_sammel' || g.type === 'umbuchung_entnahme'
  return g.type === tab
}

// Fixkosten-Eignung (Slice 2, deterministisch): NUR wiederkehrende Posten, und davon nur die mit
// erkennbarem Takt und nicht-niedriger Konfidenz werden vorausgewaehlt. Steuer/Umbuchung/Karten/
// Einmaliges sind NIE Fixkosten. Der Nutzer kann jede wiederkehrende Zeile zusaetzlich an-/abwaehlen.
export function isFixedCandidate(g: BankGroup): boolean {
  // Vorauswahl nur fuer STABILE wiederkehrende Posten mit erkennbarem Takt + nicht-niedriger Konfidenz.
  // Schwankende Vendoren (stable=false, z.B. Strom/Porto) werden NICHT vorausgewaehlt (Codex P2) - der
  // Nutzer kann sie manuell als wiederkehrend uebernehmen, aber sie sind kein klarer Fixkosten-Default.
  return g.type === 'wiederkehrend' && g.stable === true
    && g.cadence !== 'unregelmaessig' && g.confidence !== 'niedrig'
}
function isAdoptable(g: BankGroup): boolean {
  return g.type === 'wiederkehrend'
}

function typeColor(t: BankGroupType): string {
  if (t === 'wiederkehrend') return 'var(--color-success, #16794a)'
  if (t === 'einzahlung') return 'var(--color-primary-600, var(--color-primary-500))'
  if (t === 'steuer_termin' || t === 'umbuchung_entnahme' || t === 'karten_sammel') return 'var(--color-warning)'
  return 'var(--color-text-muted)'
}

export default function BankAnalysisView(
  { analysis, onAdopt }: { analysis: BankAnalysis; onAdopt?: (groups: BankGroup[]) => void },
) {
  const [tab, setTab] = useState<Tab>('wiederkehrend')
  const [open, setOpen] = useState<Record<number, boolean>>({})
  // Auswahl fuer die Fixkosten-Uebernahme (Slice 2). Vorausgewaehlt = klare Fixkosten-Kandidaten;
  // jede wiederkehrende Zeile bleibt zusaetzlich an-/abwaehlbar. Index = Position in analysis.groups.
  const [sel, setSel] = useState<Record<number, boolean>>(() => {
    const s: Record<number, boolean> = {}
    analysis.groups.forEach((g, i) => { if (isFixedCandidate(g)) s[i] = true })
    return s
  })

  const selectedGroups = useMemo(
    () => analysis.groups.filter((g, i) => isAdoptable(g) && sel[i]),
    [analysis.groups, sel],
  )
  const selectedMonthly = useMemo(
    () => selectedGroups.reduce((sum, g) => sum + g.amount_monthly, 0),
    [selectedGroups],
  )

  // Zaehler je Reiter (aus dem vollen Gruppensatz - der Reiter filtert nur die Anzeige).
  const counts = useMemo(() => {
    const c: Record<Tab, number> = { wiederkehrend: 0, einmalig: 0, steuer_termin: 0, einzahlung: 0, sonstiges: 0, alle: analysis.groups.length }
    for (const g of analysis.groups) {
      if (g.type === 'wiederkehrend') c.wiederkehrend++
      else if (g.type === 'einmalig') c.einmalig++
      else if (g.type === 'steuer_termin') c.steuer_termin++
      else if (g.type === 'einzahlung') c.einzahlung++
      else c.sonstiges++
    }
    return c
  }, [analysis.groups])

  const shown = useMemo(() => analysis.groups
    .map((g, i) => ({ g, i }))
    .filter(({ g }) => inTab(g, tab)), [analysis.groups, tab])

  const th: React.CSSProperties = {
    fontSize: 10.5, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)',
    fontWeight: 600, padding: '6px 8px', borderBottom: '1px solid var(--color-border)', textAlign: 'left',
  }
  const td: React.CSSProperties = { padding: '6px 8px', borderBottom: '1px solid var(--color-border)', verticalAlign: 'top' }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
      {/* Kennzahlen-Kopf */}
      <div style={{ display: 'flex', gap: 18, flexWrap: 'wrap', fontSize: 12, color: 'var(--color-text-secondary)' }}>
        <span>Zeitraum <b style={{ color: 'var(--color-text-primary)' }}>
          {analysis.period_from ?? '?'} - {analysis.period_to ?? '?'}</b> ({analysis.months_covered} Monate)</span>
        <span>Ausgaben <b style={{ color: 'var(--color-text-primary)' }}>{eur(analysis.outgoing_sum)}</b> ({analysis.outgoing_count})</span>
        <span>Eingaenge <b style={{ color: 'var(--color-text-primary)' }}>{eur(analysis.incoming_sum)}</b> ({analysis.incoming_count})</span>
      </div>

      <p style={{ fontSize: 11.5, lineHeight: 1.5, margin: 0, color: 'var(--color-text-muted)' }}>
        Das ist ein <b>Kontobewegungs-Export</b> - kein fertiger Fixkostenrahmen. Die Bewegungen sind je Empfänger
        gruppiert und klassifiziert. Nur <b>Wiederkehrend</b> sind Fixkosten-Kandidaten; Steuer/Termin, Umbuchungen,
        Karten-Sammelbuchungen und Einmaliges werden hier nur zur Kostenkontrolle gezeigt.
      </p>

      {/* Typ-Switch */}
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
        {(['wiederkehrend', 'einmalig', 'steuer_termin', 'einzahlung', 'sonstiges', 'alle'] as Tab[]).map((t) => {
          const active = tab === t
          return (
            <button key={t} type="button" onClick={() => setTab(t)}
              style={{ padding: '4px 11px', fontSize: 12, fontWeight: active ? 600 : 400, cursor: 'pointer',
                border: `1px solid ${active ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
                borderRadius: 'var(--radius-sm)',
                background: active ? 'var(--color-primary-500)' : 'var(--color-surface)',
                color: active ? 'var(--color-cta-fg)' : 'var(--color-text-secondary)' }}>
              {TAB_LABEL[t]} <span style={{ opacity: 0.75 }}>({counts[t]})</span>
            </button>
          )
        })}
      </div>

      {analysis.warnings.map((w, i) => (
        <div key={i} style={{ fontSize: 11.5, color: 'var(--color-warning)' }}>{w}</div>
      ))}

      <div style={{ border: '1px solid var(--color-border)' }}>
        <div style={{ maxHeight: 360, overflowY: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr>
                <th style={{ ...th, width: 26 }} title="Als Fixkosten übernehmen (nur wiederkehrend)">Fix</th>
                <th style={{ ...th, width: 24 }}></th>
                <th style={th}>Empfänger</th>
                <th style={th}>Typ</th>
                <th style={th}>Takt</th>
                <th style={{ ...th, textAlign: 'right' }}>Typisch</th>
                <th style={{ ...th, textAlign: 'right' }}>≈ / Monat</th>
                <th style={{ ...th, textAlign: 'right' }}>Schwankung</th>
                <th style={{ ...th, textAlign: 'right' }}>Anz.</th>
              </tr>
            </thead>
            <tbody>
              {shown.length === 0 && (
                <tr><td style={{ ...td, color: 'var(--color-text-muted)', fontSize: 12 }} colSpan={9}>
                  Keine Bewegungen in dieser Kategorie.</td></tr>
              )}
              {shown.map(({ g, i }) => {
                const isOpen = !!open[i]
                const fluct = g.amount_min === g.amount_max ? 'stabil' : `${eur(g.amount_min)} - ${eur(g.amount_max)}`
                const adoptable = isAdoptable(g)
                return (
                  <Fragment key={i}>
                    <tr style={{ cursor: 'pointer' }} onClick={() => setOpen((o) => ({ ...o, [i]: !o[i] }))}>
                      <td style={td} onClick={(e) => e.stopPropagation()}>
                        {adoptable ? (
                          <input type="checkbox" checked={!!sel[i]} aria-label={`${g.name} als Fixkosten übernehmen`}
                            onChange={(e) => setSel((s) => ({ ...s, [i]: e.target.checked }))}
                            style={{ accentColor: 'var(--color-primary-500)', cursor: 'pointer' }} />
                        ) : (
                          <span style={{ color: 'var(--color-border-strong)' }} title="Keine Fixkosten (nur wiederkehrende Posten sind übernehmbar)">-</span>
                        )}
                      </td>
                      <td style={{ ...td, color: 'var(--color-text-muted)' }}>
                        {isOpen ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />}
                      </td>
                      <td style={{ ...td, fontSize: 12.5, color: 'var(--color-text-primary)' }}>
                        {g.name}
                        {g.sample_zweck && (
                          <div style={{ fontSize: 10.5, color: 'var(--color-text-muted)', maxWidth: 240, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                            {g.sample_zweck}
                          </div>
                        )}
                      </td>
                      <td style={{ ...td, fontSize: 11.5, fontWeight: 600, color: typeColor(g.type) }}>
                        {TYPE_LABEL[g.type]}
                        {g.type === 'wiederkehrend' && g.stable === false && (
                          <span style={{ fontWeight: 400, color: 'var(--color-text-muted)' }}> (schwankend)</span>
                        )}
                      </td>
                      <td style={{ ...td, fontSize: 11.5, color: 'var(--color-text-secondary)' }}>
                        {CADENCE_LABEL[g.cadence] ?? g.cadence}
                        {g.confidence === 'hoch' && <span style={{ color: 'var(--color-success, #16794a)' }}> ●</span>}
                      </td>
                      <td style={{ ...td, textAlign: 'right', fontSize: 12.5, fontFamily: 'var(--font-mono, monospace)', color: 'var(--color-text-primary)' }}>{eur(g.amount_typical)}</td>
                      <td style={{ ...td, textAlign: 'right', fontSize: 12.5, fontFamily: 'var(--font-mono, monospace)', color: g.type === 'wiederkehrend' ? 'var(--color-text-primary)' : 'var(--color-text-muted)' }}>
                        {g.type === 'wiederkehrend' ? eur(g.amount_monthly) : '-'}
                      </td>
                      <td style={{ ...td, textAlign: 'right', fontSize: 11, color: 'var(--color-text-muted)' }}>{fluct}</td>
                      <td style={{ ...td, textAlign: 'right', fontSize: 12, color: 'var(--color-text-secondary)' }}>{g.occurrences}</td>
                    </tr>
                    {isOpen && (
                      <tr>
                        <td style={{ ...td, borderBottom: '1px solid var(--color-border-strong)' }}></td>
                        <td style={{ ...td, borderBottom: '1px solid var(--color-border-strong)' }}></td>
                        <td colSpan={7} style={{ ...td, borderBottom: '1px solid var(--color-border-strong)', background: 'var(--color-surface-raised)' }}>
                          <div style={{ fontSize: 10.5, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--color-text-muted)', marginBottom: 4 }}>
                            Zahlungsverlauf {g.iban ? `· ${g.iban}` : ''} {g.transactions.length < g.occurrences ? `(${g.transactions.length} von ${g.occurrences})` : ''}
                          </div>
                          {g.transactions.map((t, k) => (
                            <div key={k} style={{ display: 'flex', gap: 10, fontSize: 11.5, padding: '2px 0', color: 'var(--color-text-secondary)' }}>
                              <span style={{ width: 78, color: 'var(--color-text-muted)', flex: '0 0 auto' }}>
                                {t.date ? new Date(t.date).toLocaleDateString('de-DE') : '-'}
                              </span>
                              <span style={{ width: 92, textAlign: 'right', flex: '0 0 auto', fontFamily: 'var(--font-mono, monospace)', color: 'var(--color-text-primary)' }}>
                                {eur(t.amount)}
                              </span>
                              <span style={{ flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{t.zweck}</span>
                            </div>
                          ))}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                )
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* Uebernahme: nur ausgewaehlte wiederkehrende Posten -> Fixkosten-Vorschau (Firma/Privat-Pruefung
          + Commit laufen danach im bestehenden Import-Flow). Monatsnormierter Betrag wird uebergeben. */}
      {onAdopt && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap', borderTop: '1px solid var(--color-border)', paddingTop: 12 }}>
          <span style={{ fontSize: 12, color: 'var(--color-text-secondary)' }}>
            <b style={{ color: 'var(--color-text-primary)' }}>{selectedGroups.length}</b> wiederkehrende Posten ausgewählt
            {selectedGroups.length > 0 && <> · zus. <b style={{ color: 'var(--color-text-primary)' }}>{eur(selectedMonthly)}</b>/Monat</>}
          </span>
          <span style={{ flex: 1 }} />
          <button type="button" disabled={selectedGroups.length === 0}
            onClick={() => onAdopt(selectedGroups)}
            style={{ padding: '8px 16px', border: 0, borderRadius: 'var(--radius-sm)', fontSize: 13, fontWeight: 600,
              background: 'var(--color-primary-500)', color: 'var(--color-cta-fg)',
              opacity: selectedGroups.length ? 1 : 0.5, cursor: selectedGroups.length ? 'pointer' : 'not-allowed' }}>
            Als Fixkosten übernehmen
          </button>
        </div>
      )}
    </div>
  )
}
