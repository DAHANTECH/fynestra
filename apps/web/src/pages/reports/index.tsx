import { useState } from 'react'
import { FileBarChart, CheckCircle2, CircleDashed, GitCompareArrows, AlertTriangle, Download } from 'lucide-react'
import { PageContainer } from '@/components/layout/PageContainer'
import { MetricCard } from '@/components/ui/MetricCard'
import { useAppStore } from '@/app/store/appStore'
import { useTaxClassificationQuery, useVatLedgerQuery, summarizeLedger, useDatevAbgleichQuery, type DatevAbgleichFehltItem } from '@/lib/api/taxReport'
import { downloadCsv, csvField, csvNum } from '@/lib/csv'
import { MONATE, GRAN_LABEL, buildPeriodParams, periodLabel, type Granularitaet } from './periodLogic'

const eur = (n: number) =>
  new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR', minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n)
const num = (n: number) => new Intl.NumberFormat('de-DE').format(n)

export default function Page() {
  // Jahr-Dimension aus dem globalen Store (eine Year-Wahrheit, von der Topbar gesteuert);
  // Quartal/Monat sind reports-lokale Verfeinerung. Default 'gesamt' = all-time (ehrlich).
  const selectedYear = useAppStore(s => s.selectedYear)
  const [granularitaet, setGranularitaet] = useState<Granularitaet>('gesamt')
  const [quartal, setQuartal] = useState(1)
  const [monat, setMonat] = useState(1)

  const periodParams = buildPeriodParams(granularitaet, selectedYear, quartal, monat)

  const { data, isLoading, isError, error } = useTaxClassificationQuery(periodParams)
  const { data: ledgerData, isLoading: ledgerLoading, isError: ledgerIsError } = useVatLedgerQuery(periodParams)

  // DATEV-Soll-Ist-Abgleich: rein monatlich (Steuerpaket-Monat). Nur bei Monats-Granularitaet
  // aktiv - keine zweite Perioden-Wahrheit, sonst ehrlicher Hinweis statt Schein-Ergebnis.
  const datevMonatlich = granularitaet === 'monat'
  const { data: datevData, isLoading: datevLoading, isError: datevIsError } =
    useDatevAbgleichQuery(selectedYear, monat, datevMonatlich)

  const exportDatevFehlt = (items: DatevAbgleichFehltItem[]) => {
    const head = ['Datum', 'Rechnungsnummer', 'Brutto', 'Klassifikation', 'Quelle', 'Beleg_vorhanden', 'Beschreibung']
    const rows = items.map(i => [
      csvField(i.date), csvField(i.invoice_number),
      i.brutto != null ? csvNum(i.brutto) : '',
      csvField(i.classification), csvField(i.source),
      i.has_beleg ? 'ja' : 'nein', csvField(i.description),
    ].join(';'))
    downloadCsv(`datev-fehlt_${selectedYear}-${String(monat).padStart(2, '0')}.csv`, [head.join(';'), ...rows].join('\n'))
  }

  return (
    <PageContainer
      title="Auswertungen"
      description="Steuerliche Klassifikation der Belege - ehrlicher Abdeckungsstand"
    >
      {/* Zeitraum-Filter: Jahr aus der Topbar (globaler selectedYear), Quartal/Monat lokal.
          Gesamt = all-time. Segment-Stil wie die Vendor-Filter (Primary-Tint, kein Solid-Fill). */}
      <div className="flex flex-wrap items-center gap-2 mb-5">
        <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>Zeitraum:</span>
        {(['gesamt', 'jahr', 'quartal', 'monat'] as const).map(g => {
          const active = granularitaet === g
          return (
            <button
              key={g}
              type="button"
              onClick={() => setGranularitaet(g)}
              className="text-sm px-3 py-1 rounded-md cursor-pointer"
              style={{
                border: `1px solid ${active ? 'var(--color-primary-500)' : 'var(--color-border)'}`,
                background: active
                  ? 'color-mix(in srgb, var(--color-primary-500) 10%, transparent)'
                  : 'var(--color-surface)',
                color: 'var(--color-text-primary)',
                fontWeight: active ? 600 : 400,
              }}
            >
              {GRAN_LABEL[g]}
            </button>
          )
        })}
        {granularitaet !== 'gesamt' && (
          <span className="text-sm tabular-nums px-1" style={{ color: 'var(--color-text-muted)' }}>
            {selectedYear} <span className="text-xs">(Jahr via Topbar)</span>
          </span>
        )}
        {granularitaet === 'quartal' && (
          <select
            value={quartal}
            onChange={e => setQuartal(Number(e.target.value))}
            className="text-sm px-2 py-1 rounded-md cursor-pointer"
            style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
          >
            {[1, 2, 3, 4].map(q => <option key={q} value={q}>Q{q}</option>)}
          </select>
        )}
        {granularitaet === 'monat' && (
          <select
            value={monat}
            onChange={e => setMonat(Number(e.target.value))}
            className="text-sm px-2 py-1 rounded-md cursor-pointer"
            style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
          >
            {MONATE.map((m, i) => <option key={i + 1} value={i + 1}>{m}</option>)}
          </select>
        )}
      </div>

      {isLoading && (
        <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>Lade Klassifikationsstand...</p>
      )}
      {isError && (
        <p className="text-sm" style={{ color: 'var(--color-danger)' }}>
          Fehler: {(error as Error)?.message ?? 'unbekannt'}
        </p>
      )}

      {data && (
        <div className="flex flex-col gap-6">
          {/* KPI-Zeile (responsive: 1 Spalte mobil, 3 ab sm) */}
          <div className="grid gap-4 grid-cols-1 sm:grid-cols-3">
            <MetricCard
              title="Belege gesamt"
              value={num(data.total)}
              subtitle={data.cancelled > 0
                ? `ohne ${num(data.cancelled)} stornierte (ausgeschlossen)`
                : 'alle erfassten belegtransaktion'}
              icon={<FileBarChart size={18} />}
            />
            <MetricCard
              title="Steuerlich klassifiziert"
              value={`${num(data.classified)} (${data.coverage_pct}%)`}
              subtitle="tax_rate_id deterministisch gesetzt"
              icon={<CheckCircle2 size={18} />}
              accent
            />
            <MetricCard
              title="Noch offen"
              value={num(data.unclassified)}
              subtitle="bewusst nicht geraten"
              icon={<CircleDashed size={18} />}
            />
          </div>

          {/* Ehrlicher Hinweis */}
          <div
            className="text-[13px] leading-relaxed"
            style={{
              padding: '14px 16px',
              borderRadius: 'var(--radius-card)',
              border: '1px solid var(--color-border)',
              background: 'var(--color-surface)',
              color: 'var(--color-text-muted)',
            }}
          >
            Die UStVA-Kennziffern unten sind <strong>{data.period.scoped
              ? `Klassifikations-Summen für ${periodLabel(data.period)}`
              : 'kumulierte Klassifikations-Summen über alle erfassten Jahre'}</strong>.
            {' '}{data.period.scoped ? `Für ${periodLabel(data.period)}` : 'Insgesamt'} sind
            {' '}{num(data.classified)} von {num(data.total)} Belegen
            {' '}({data.coverage_pct} %) klassifiziert; solange das unter 100 % liegt, ist dies
            {' '}<strong>keine einreichbare UStVA</strong> (eine echte Voranmeldung ist monats- oder
            quartalsweise), sondern bildet nur den klassifizierten Ausschnitt ab. Es werden nur Belege
            gezeigt, deren Behandlung sich eindeutig aus den Daten ergibt; die offene Aufschlüsselung unten
            zeigt, was noch fehlt.
            {data.cancelled > 0 && (
              <> {' '}Stornierte Belege (LexOffice voided) sind aus der Steuerbasis ausgeschlossen
              ({num(data.cancelled)} Belege) und hier nicht enthalten.</>
            )}
          </div>

          {/* UStVA-Ausgangsseite + Zahllast */}
          <section className="flex flex-col gap-3">
            <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
              Umsatzsteuer-Voranmeldung - Ausgangsseite und Zahllast
            </h2>

            {/* Zahllast prominent: Ausgangs-USt - Vorsteuer = Zahllast */}
            <div
              className="grid gap-3 grid-cols-1 sm:grid-cols-3"
              style={{ alignItems: 'stretch' }}
            >
              <div
                style={{
                  padding: '14px 16px',
                  borderRadius: 'var(--radius-card)',
                  border: '1px solid var(--color-border)',
                  background: 'var(--color-surface)',
                }}
              >
                <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                  Umsatzsteuer (Ausgangsseite)
                </div>
                <div className="text-lg font-semibold tabular-nums" style={{ color: 'var(--color-text-primary)' }}>
                  {eur(data.ustva.summen.ausgangs_ust)}
                </div>
                <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                  KZ 81/86 + §13b-Schuld (47/85)
                </div>
              </div>
              <div
                style={{
                  padding: '14px 16px',
                  borderRadius: 'var(--radius-card)',
                  border: '1px solid var(--color-border)',
                  background: 'var(--color-surface)',
                }}
              >
                <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                  abzueglich Vorsteuer
                </div>
                <div className="text-lg font-semibold tabular-nums" style={{ color: 'var(--color-text-primary)' }}>
                  - {eur(data.ustva.summen.vorsteuer_total)}
                </div>
                <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                  KZ 66{data.ustva.summen.igerwerb_vorsteuer_kz61 > 0 ? ' + KZ 61 (i.g. Erwerb)' : ''}
                </div>
              </div>
              <div
                style={{
                  padding: '14px 16px',
                  borderRadius: 'var(--radius-card)',
                  border: '1px solid var(--color-primary-500)',
                  background: 'var(--color-surface)',
                }}
              >
                <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                  Zahllast ({data.period.scoped ? periodLabel(data.period) : 'kumuliert'})
                </div>
                <div className="text-lg font-semibold tabular-nums" style={{ color: 'var(--color-primary-600, var(--color-text-primary))' }}>
                  {eur(data.ustva.summen.zahllast)}
                </div>
                <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                  {data.ustva.summen.zahllast >= 0 ? 'an das Finanzamt' : 'Erstattung'}
                </div>
              </div>
            </div>

            {/* KZ-Zeilen der Ausgangsseite */}
            <div
              style={{
                borderRadius: 'var(--radius-card)',
                border: '1px solid var(--color-border)',
                background: 'var(--color-surface)',
                overflow: 'hidden',
              }}
            >
              {data.ustva.ausgang.map((r, i) => {
                const abweichung = r.kategorie === 'steuerpflichtig'
                  ? Math.abs(r.steuer - r.ust_gebucht) : 0
                return (
                  <div
                    key={`${r.kz_base}-${r.kz_tax ?? ''}`}
                    className="flex items-center justify-between gap-4"
                    style={{ padding: '12px 16px', borderTop: i === 0 ? 'none' : '1px solid var(--color-border)' }}
                  >
                    <div>
                      <div className="text-sm font-medium" style={{ color: 'var(--color-text-primary)' }}>
                        {r.label}
                      </div>
                      <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                        {num(r.count)} Belege - Bemessung {eur(r.bemessung)}
                        {r.kategorie === 'steuerfrei' && ' - steuerfrei, nicht in Zahllast'}
                        {r.kategorie === 'reverse_charge' && ' - Steuerschuld, Vorsteuerabzug in KZ 66'}
                        {abweichung >= 0.01 && ` - gebucht ${eur(r.ust_gebucht)} (Rundungsdiff. ${eur(abweichung)})`}
                      </div>
                    </div>
                    <div className="text-sm font-semibold tabular-nums" style={{ color: 'var(--color-text-primary)' }}>
                      {r.kategorie === 'steuerfrei' ? '-' : eur(r.steuer)}
                    </div>
                  </div>
                )
              })}
            </div>

            {/* OSS nachrichtlich */}
            {data.ustva.oss.count > 0 && (
              <div className="text-xs leading-relaxed" style={{ color: 'var(--color-text-muted)' }}>
                OSS (EU-B2C): {num(data.ustva.oss.count)} Belege, Bemessung {eur(data.ustva.oss.bemessung)},
                USt des Bestimmungslands {eur(data.ustva.oss.ust_bestimmungsland)} - laeuft ueber die separate
                BZSt-OSS-Meldung und ist <strong>nicht</strong> Teil der deutschen UStVA-Zahllast (in der UStVA nur
                KZ 45 nachrichtlich).
              </div>
            )}
            <div className="text-xs leading-relaxed" style={{ color: 'var(--color-text-muted)' }}>
              §13b: Ihr Unternehmen schuldet die Steuer auf den Leistungsbezug (Schuld voll) und zieht sie zugleich als
              Vorsteuer ab (KZ 66, biz_share-gewichtet) - bei voller betrieblicher Nutzung hebt sich das auf.
              Inlands-Steuer (KZ 81/86) ist aus der Bemessung mit dem Satz berechnet; die real gebuchte USt dient
              nur als Plausibilitaetswert.
            </div>
          </section>

          {/* Noch nicht in der Zahllast erfasste Ausgangsumsaetze (ehrliche Luecke) */}
          {(data.ausgang_luecke.aktuell.count > 0 || data.ausgang_luecke.historisch.count > 0) && (
            <section className="flex flex-col gap-3">
              <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                Noch nicht in der Zahllast - offene Ausgangsumsaetze
              </h2>
              <div className="text-[13px] leading-relaxed" style={{ color: 'var(--color-text-muted)' }}>
                Diese Einnahmen sind noch nicht steuerlich klassifiziert und daher <strong>nicht</strong> in der
                Zahllast oben enthalten - die Ausgangs-USt ist insoweit untererfasst. Sie werden bewusst nicht
                geraten, sondern hier offen ausgewiesen.
              </div>

              {data.ausgang_luecke.aktuell.count > 0 && (
                <div
                  style={{
                    borderRadius: 'var(--radius-card)',
                    border: '1px solid var(--color-border)',
                    background: 'var(--color-surface)',
                    overflow: 'hidden',
                  }}
                >
                  <div
                    className="flex items-center justify-between gap-4"
                    style={{ padding: '14px 16px', borderBottom: '1px solid var(--color-border)' }}
                  >
                    <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                      Aktuell (ab {data.ausgang_luecke.regime_grenze.slice(0, 4)}) - zu klaeren
                    </div>
                    <div className="text-sm font-semibold tabular-nums" style={{ color: 'var(--color-text-primary)' }}>
                      {num(data.ausgang_luecke.aktuell.count)} - Netto {eur(data.ausgang_luecke.aktuell.netto)}
                    </div>
                  </div>
                  {data.ausgang_luecke.aktuell.by_muster.map((m, i) => (
                    <div
                      key={m.key}
                      className="flex items-center justify-between gap-4"
                      style={{ padding: '12px 16px', borderTop: i === 0 ? 'none' : '1px solid var(--color-border)' }}
                    >
                      <div>
                        <div className="text-sm font-medium" style={{ color: 'var(--color-text-primary)' }}>
                          {m.label}
                        </div>
                        <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                          {num(m.count)} Belege - Netto {eur(m.netto)}
                          {m.ust > 0 && ` - ausgewiesene USt ${eur(m.ust)}`}
                        </div>
                      </div>
                      <div className="text-sm font-semibold tabular-nums" style={{ color: 'var(--color-text-primary)' }}>
                        {eur(m.netto)}
                      </div>
                    </div>
                  ))}
                  {data.ausgang_luecke.aktuell.betrag_unbekannt.count > 0 && (
                    <div
                      className="flex items-center justify-between gap-4"
                      style={{ padding: '12px 16px', borderTop: '1px solid var(--color-border)' }}
                    >
                      <div>
                        <div className="text-sm font-medium" style={{ color: 'var(--color-text-primary)' }}>
                          Betrag unbekannt (nur Brutto, Netto-/USt-Aufteilung fehlt)
                        </div>
                        <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                          {num(data.ausgang_luecke.aktuell.betrag_unbekannt.count)} Belege - Brutto
                          {' '}{eur(data.ausgang_luecke.aktuell.betrag_unbekannt.brutto)} (nicht in den Netto-Summen oben)
                        </div>
                      </div>
                      <div className="text-sm font-semibold tabular-nums" style={{ color: 'var(--color-text-muted)' }}>
                        ?
                      </div>
                    </div>
                  )}
                </div>
              )}

              {data.ausgang_luecke.historisch.count > 0 && (
                <div className="text-xs leading-relaxed" style={{ color: 'var(--color-text-muted)' }}>
                  Zusaetzlich {num(data.ausgang_luecke.historisch.count)} historische Umsaetze vor
                  {' '}{data.ausgang_luecke.regime_grenze.slice(0, 4)} (Netto {eur(data.ausgang_luecke.historisch.netto)}) -
                  diese liegen vor dem fruehesten hinterlegten Steuersatz und gehoeren zu einem abgeschlossenen,
                  frueheren Regime; sie sind bewusst nicht als offene Arbeit gezaehlt.
                </div>
              )}
            </section>
          )}

          {/* Klassifiziert nach Behandlung */}
          <section className="flex flex-col gap-3">
            <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
              Klassifiziert nach Behandlung
            </h2>
            <div
              style={{
                borderRadius: 'var(--radius-card)',
                border: '1px solid var(--color-border)',
                background: 'var(--color-surface)',
                overflow: 'hidden',
              }}
            >
              {data.by_treatment.map((t, i) => (
                <div
                  key={t.treatment}
                  className="flex items-center justify-between gap-4"
                  style={{
                    padding: '12px 16px',
                    borderTop: i === 0 ? 'none' : '1px solid var(--color-border)',
                  }}
                >
                  <div>
                    <div className="text-sm font-medium" style={{ color: 'var(--color-text-primary)' }}>
                      {t.label}
                    </div>
                    <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                      {num(t.count)} Belege - Netto {eur(t.netto_sum)} - USt {eur(t.ust_sum)}
                    </div>
                  </div>
                  <div className="text-sm font-semibold tabular-nums" style={{ color: 'var(--color-text-primary)' }}>
                    {num(t.count)}
                  </div>
                </div>
              ))}
            </div>
          </section>

          {/* Vorsteuer (KZ 66) - abziehbare Vorsteuer aus den belastbaren Daten */}
          <section className="flex flex-col gap-3">
            <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
              Vorsteuer (UStVA-Kennziffer 66)
            </h2>
            <div
              style={{
                borderRadius: 'var(--radius-card)',
                border: '1px solid var(--color-border)',
                background: 'var(--color-surface)',
                overflow: 'hidden',
              }}
            >
              <div
                className="flex items-center justify-between gap-4"
                style={{ padding: '14px 16px', borderBottom: '1px solid var(--color-border)' }}
              >
                <div className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                  Abziehbare Vorsteuer gesamt (KZ 66)
                </div>
                <div className="text-base font-semibold tabular-nums" style={{ color: 'var(--color-primary-600, var(--color-text-primary))' }}>
                  {eur(data.vorsteuer.kz66_total)}
                </div>
              </div>
              <div className="flex items-center justify-between gap-4" style={{ padding: '12px 16px' }}>
                <div>
                  <div className="text-sm font-medium" style={{ color: 'var(--color-text-primary)' }}>
                    Inlaendische Vorsteuer
                  </div>
                  <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                    {num(data.vorsteuer.inland.count)} Belege - deutsche USt, betrieblich (biz_share-gewichtet)
                  </div>
                </div>
                <div className="text-sm font-semibold tabular-nums" style={{ color: 'var(--color-text-primary)' }}>
                  {eur(data.vorsteuer.inland.vst_sum)}
                </div>
              </div>
              <div className="flex items-center justify-between gap-4" style={{ padding: '12px 16px', borderTop: '1px solid var(--color-border)' }}>
                <div>
                  <div className="text-sm font-medium" style={{ color: 'var(--color-text-primary)' }}>
                    Reverse-Charge §13b
                  </div>
                  <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                    {num(data.vorsteuer.reverse_charge_13b.count)} Belege - gleichzeitiger Vorsteuerabzug (netto x Satz)
                  </div>
                </div>
                <div className="text-sm font-semibold tabular-nums" style={{ color: 'var(--color-text-primary)' }}>
                  {eur(data.vorsteuer.reverse_charge_13b.vst_sum)}
                </div>
              </div>
            </div>
            {data.vorsteuer.review_auslands_ust.count > 0 && (
              <div className="text-xs leading-relaxed" style={{ color: 'var(--color-text-muted)' }}>
                Nicht eingerechnet: {num(data.vorsteuer.review_auslands_ust.count)} Belege auslaendischer
                Lieferanten mit gebuchter USt ({eur(data.vorsteuer.review_auslands_ust.ust_sum)}) - auslaendische
                USt ist keine abziehbare deutsche Vorsteuer und gehoert zur manuellen Klaerung, nicht in KZ 66.
              </div>
            )}
            <div className="text-xs leading-relaxed" style={{ color: 'var(--color-text-muted)' }}>
              KZ 66 ist die biz_share-gewichtete Vorsteuer betrieblich genutzter Eingangsrechnungen. Eine
              kategorie-genaue Abgrenzung (teil-/nicht abziehbare Kategorien wie Bewirtung) folgt mit dem
              Konto-Mapping und ist hier noch nicht angewandt.
            </div>
          </section>

          {/* Noch offen - nach Grund */}
          <section className="flex flex-col gap-3">
            <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
              Noch offen - nach Grund
            </h2>
            <div className="flex flex-col gap-2">
              {data.by_open_reason.map((r) => {
                const pct = data.unclassified ? Math.round((100 * r.count) / data.unclassified) : 0
                return (
                  <div key={r.key} className="flex flex-col gap-1">
                    <div className="flex items-center justify-between text-xs">
                      <span style={{ color: 'var(--color-text-primary)' }}>{r.label}</span>
                      <span className="tabular-nums" style={{ color: 'var(--color-text-muted)' }}>
                        {num(r.count)} ({pct}%)
                      </span>
                    </div>
                    <div style={{ height: 6, borderRadius: 3, background: 'var(--color-border)' }}>
                      <div
                        style={{
                          width: `${pct}%`,
                          height: '100%',
                          borderRadius: 3,
                          background: 'var(--color-primary-500)',
                        }}
                      />
                    </div>
                  </div>
                )
              })}
            </div>
          </section>
        </div>
      )}
      {/* Mehrlaender-Ausgangssicht (VAT Ledger) - additiv, veraendert keine bestehende Sektion */}
      <section className="flex flex-col gap-3 mt-6">
        <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
          Mehrlaender-Ausgangssicht
        </h2>

        {ledgerLoading && (
          <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>Lade VAT-Ledger...</p>
        )}
        {ledgerIsError && (
          <p className="text-sm" style={{ color: 'var(--color-danger)' }}>
            Fehler beim Laden des VAT-Ledgers
          </p>
        )}

        {ledgerData && (() => {
          const summary = summarizeLedger(ledgerData)
          return (
            <div className="flex flex-col gap-3">
              {/* Hinweis-Banner */}
              <div
                className="text-[13px] leading-relaxed"
                style={{
                  padding: '10px 14px',
                  borderRadius: 'var(--radius-card)',
                  border: '1px solid var(--color-border)',
                  background: 'var(--color-surface)',
                  color: 'var(--color-text-muted)',
                }}
              >
                {ledgerData.hinweis}
              </div>

              {/* Einreichbar (DE) */}
              {summary.einreichbar.length > 0 && (
                <div className="flex flex-col gap-1">
                  <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>
                    Einreichbar (DE)
                  </div>
                  <div
                    style={{
                      borderRadius: 'var(--radius-card)',
                      border: '1px solid var(--color-border)',
                      background: 'var(--color-surface)',
                      overflow: 'hidden',
                    }}
                  >
                    {summary.einreichbar.map((j, i) => (
                      <div
                        key={j.jurisdiction}
                        className="flex items-center justify-between gap-4"
                        style={{ padding: '12px 16px', borderTop: i === 0 ? 'none' : '1px solid var(--color-border)' }}
                      >
                        <div>
                          <div className="text-sm font-medium" style={{ color: 'var(--color-text-primary)' }}>
                            {j.jurisdiction}
                          </div>
                          <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                            {j.count} Belege - Bemessung {eur(j.bemessung)}
                          </div>
                        </div>
                        <div className="text-sm font-semibold tabular-nums" style={{ color: 'var(--color-text-primary)' }}>
                          {eur(j.steuer)}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Nur Abgleich (AT/OSS) */}
              {summary.abgleich.length > 0 && (
                <div className="flex flex-col gap-1">
                  <div className="text-xs font-semibold" style={{ color: 'var(--color-text-muted)' }}>
                    Nur Abgleich (AT/OSS)
                  </div>
                  <div
                    style={{
                      borderRadius: 'var(--radius-card)',
                      border: '1px solid var(--color-border)',
                      background: 'var(--color-surface)',
                      overflow: 'hidden',
                    }}
                  >
                    {summary.abgleich.map((j, i) => (
                      <div
                        key={j.jurisdiction}
                        className="flex items-center justify-between gap-4"
                        style={{ padding: '12px 16px', borderTop: i === 0 ? 'none' : '1px solid var(--color-border)' }}
                      >
                        <div>
                          <div className="text-sm font-medium" style={{ color: 'var(--color-text-primary)' }}>
                            {j.jurisdiction}
                          </div>
                          <div className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                            {j.count} Belege - Bemessung {eur(j.bemessung)}
                          </div>
                        </div>
                        <div className="text-sm font-semibold tabular-nums" style={{ color: 'var(--color-text-primary)' }}>
                          {eur(j.steuer)}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {summary.einreichbar.length === 0 && summary.abgleich.length === 0 && (
                <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>
                  Noch keine VAT-Ledger-Eintraege vorhanden.
                </p>
              )}
            </div>
          )
        })()}
      </section>

      {/* DATEV-Soll-Ist-Abgleich: welche belegpflichtigen Belege fehlen in DATEV? */}
      <section className="flex flex-col gap-3 mt-6">
        <div className="flex items-center gap-2">
          <GitCompareArrows size={16} style={{ color: 'var(--color-text-muted)' }} />
          <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>
            DATEV-Soll-Ist-Abgleich
          </h2>
        </div>
        <p className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
          Belegpflichtige App-Belege (Rechnungseingang/-ausgang) des Monats gegen die importierte
          DATEV-Belegliste. Zeigt, welche Belege in DATEV nicht nachweisbar sind - Kandidaten zum Nachreichen.
        </p>

        {!datevMonatlich ? (
          <p className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
            Nur monatlich verfuegbar - bitte oben als Zeitraum <strong>Monat</strong> waehlen.
          </p>
        ) : datevLoading ? (
          <p className="text-xs" style={{ color: 'var(--color-text-muted)' }}>Wird geladen ...</p>
        ) : datevIsError || !datevData ? (
          <p className="text-xs" style={{ color: 'var(--color-danger)' }}>
            Abgleich konnte nicht geladen werden.
          </p>
        ) : datevData.datev_rows_total === 0 ? (
          <p className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
            Keine DATEV-Belegliste importiert - ein Soll-Ist-Abgleich ist erst moeglich, wenn ein
            DATEV-Belegexport geladen wurde. (Sonst wuerden alle Belege faelschlich als "fehlt" erscheinen.)
          </p>
        ) : (
          <>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <MetricCard
                title="In DATEV"
                value={num(datevData.summary.in_datev)}
                subtitle="eindeutig nachweisbar"
                icon={<CheckCircle2 size={16} style={{ color: 'var(--color-success)' }} />}
              />
              <MetricCard
                title="Wahrscheinlich in DATEV"
                value={num(datevData.summary.wahrscheinlich)}
                subtitle="Betrag belegt, Zeile mehrdeutig - kein Handlungsbedarf"
                icon={<CircleDashed size={16} style={{ color: 'var(--color-text-muted)' }} />}
              />
              <MetricCard
                title="Fehlt in DATEV"
                value={num(datevData.summary.fehlt)}
                subtitle="kein Treffer - bitte pruefen/nachreichen"
                icon={<AlertTriangle size={16} style={{ color: 'var(--color-danger)' }} />}
              />
            </div>

            {datevData.summary.fehlt === 0 ? (
              <p className="text-xs" style={{ color: 'var(--color-success)' }}>
                Alle {num(datevData.summary.total)} belegpflichtigen Belege dieses Monats sind in DATEV nachweisbar.
              </p>
            ) : (
              <div className="flex flex-col gap-2">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-medium" style={{ color: 'var(--color-text-primary)' }}>
                    {num(datevData.summary.fehlt)} Beleg(e) nicht in DATEV nachweisbar
                  </span>
                  <button
                    type="button"
                    onClick={() => exportDatevFehlt(datevData.fehlt_items)}
                    className="inline-flex items-center gap-1.5 text-xs px-2.5 py-1.5"
                    title="Fehlt-Liste als CSV exportieren"
                    style={{
                      color: 'var(--color-primary-700)',
                      backgroundColor: 'var(--color-primary-50)',
                      border: '1px solid var(--color-primary-200)',
                    }}
                  >
                    <Download size={13} /> CSV
                  </button>
                </div>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs" style={{ borderCollapse: 'collapse' }}>
                    <thead>
                      <tr style={{ color: 'var(--color-text-muted)', textAlign: 'left' }}>
                        <th className="py-1.5 pr-3 font-medium">Datum</th>
                        <th className="py-1.5 pr-3 font-medium">Rechnungsnr.</th>
                        <th className="py-1.5 pr-3 font-medium text-right">Brutto</th>
                        <th className="py-1.5 pr-3 font-medium">Klassifikation</th>
                        <th className="py-1.5 pr-3 font-medium">Quelle</th>
                        <th className="py-1.5 pr-3 font-medium">Beleg</th>
                      </tr>
                    </thead>
                    <tbody>
                      {datevData.fehlt_items.map(item => (
                        <tr key={item.id} style={{ borderTop: '1px solid var(--color-border)' }}>
                          <td className="py-1.5 pr-3" style={{ color: 'var(--color-text-secondary)' }}>{item.date ?? '-'}</td>
                          <td className="py-1.5 pr-3" style={{ color: 'var(--color-text-secondary)' }}>{item.invoice_number || '-'}</td>
                          <td className="py-1.5 pr-3 text-right" style={{ color: 'var(--color-text-primary)' }}>
                            {item.brutto != null ? eur(item.brutto) : '-'}
                          </td>
                          <td className="py-1.5 pr-3" style={{ color: 'var(--color-text-secondary)' }}>{item.classification}</td>
                          <td className="py-1.5 pr-3" style={{ color: 'var(--color-text-secondary)' }}>{item.source ?? '-'}</td>
                          <td className="py-1.5 pr-3" style={{ color: 'var(--color-text-muted)' }}>
                            {item.has_beleg ? 'vorhanden' : 'fehlt'}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            <p className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
              Hinweis: Die Fehlt-Liste sind Kandidaten, kein Urteil (Beleg-Luecke ist nicht gleich Buchungs-Luecke).
              {' '}{num(datevData.datev_rows_ohne_betrag)} von {num(datevData.datev_rows_total)} DATEV-Zeilen
              haben keinen Betrag und sind nur ueber die Rechnungsnummer abgleichbar.
            </p>
          </>
        )}
      </section>

    </PageContainer>
  )
}
