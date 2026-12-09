import { useFirmCostsQuery, usePrivCostsQuery, useBreakevenSettingQuery } from '@/lib/api/breakeven'
import { useCompanyProfileQuery } from '@/lib/api/companyProfile'
import { bruttoVonNetto, type YearKey } from '@/lib/breakeven/engine'
import { computeBreakeven, thresholdBreakdown, thresholdStatus, type BreakRow } from './breakevenView'
import HoverButton from './HoverButton'

// Break-Even-Schwellen (byte-treu zur pane-goals "Wie viel Umsatz brauchst du wirklich?"):
// 3 Kacheln mit Monatsumsatz + Status (relativ zum aktuellen Umsatz U) + voller Rechenketten-
// Aufschluesselung (goalBreak) + Klick -> setzt den Umsatz-Treiber im Geldfluss (jumpTo). thrHint.
// Reine Projektion ueber lib/breakeven.

function PlaceholderInfo({ text, danger }: { text: string; danger?: boolean }) {
  return <div style={{ fontSize: 13, color: danger ? 'var(--color-danger, #C72626)' : 'var(--color-text-muted)' }}>{text}</div>
}

const toneColor: Record<string, string> = {
  ok: 'var(--color-success, #16794a)', near: 'var(--color-warning)', far: 'var(--color-danger, #C72626)',
}

export default function Schwellen({ year, umsOverride, onPickThreshold }: {
  year: YearKey
  umsOverride: number | null
  onPickThreshold: (netMonthly: number) => void
}) {
  const firmQ = useFirmCostsQuery()
  const privQ = usePrivCostsQuery()
  const settingQ = useBreakevenSettingQuery()
  const profileQ = useCompanyProfileQuery()

  if (firmQ.isError || privQ.isError || settingQ.isError || profileQ.isError) {
    return <PlaceholderInfo danger text="Konnte die Schwellen-Daten nicht laden." />
  }
  if (!firmQ.data || !privQ.data || !settingQ.data || profileQ.isLoading) {
    return <PlaceholderInfo text="Schwellen werden berechnet…" />
  }

  const setting = settingQ.data
  const c = computeBreakeven(firmQ.data.items, privQ.data.items, setting, profileQ.data?.profile, year)
  const t = c.thresholds
  const brutto = setting.ust_mode === 'brutto'
  // Aktueller Monats-Netto-Umsatz: Override (Slider/Schwellen-Klick) oder Wunsch-getrieben (u3/12).
  const U = umsOverride ?? t.u3 / 12

  const fmtUms = (nettoJahr: number): string => {
    if (!Number.isFinite(nettoJahr)) return '-'
    const val = brutto ? bruttoVonNetto(nettoJahr, setting.ust_satz) : nettoJahr
    return Math.round(val).toLocaleString('de-DE') + ' €'
  }
  const fmtEur = (n: number) => (Number.isFinite(n) ? Math.round(n).toLocaleString('de-DE') + ' €' : '-')

  // Sparbetrag/Mon im Wunsch-Szenario = Wunschgehalt - Privatkosten (fester Anker). Treibt den
  // K3-Titel ("X/Mon sparen") und die Sparen-Deckung der Kacheln.
  const sparMon = setting.wunsch_mon - c.privMon
  // sub: erklaert in einem Satz, was jede Schwelle bedeutet. cov = Deckungs-Ampel (Aufgabe 8):
  // Firma deckt jede Schwelle, Privat ab K2, Sparen nur K3 und nur wenn ein Sparbetrag > 0 bleibt.
  // isWunsch: K3 nimmt exakt das Wunschgehalt (setting.wunsch_mon) als Entnahme-Endwert (byte-treu u3).
  const cards = [
    { key: 'u1', n: 1, label: 'Break-Even der Firma', sub: 'Deckt genau die Firmenkosten - Gewinn 0, du entnimmst nichts.', val: t.u1, mode: 'firma' as const, endLabel: '', isWunsch: false, cov: { firma: true, privat: false, sparen: false } },
    { key: 'u2', n: 2, label: 'Break-Even Firma + Privat', sub: 'Deckt Firma + Privat nach Steuern - du kannst davon leben. Zum Sparen bleibt nichts.', val: t.u2, mode: 'entnahme' as const, endLabel: 'Entnahme', isWunsch: false, cov: { firma: true, privat: true, sparen: false } },
    // Edge (Codex P2): wenn das Wunschgehalt UNTER den Privatkosten liegt (Entnahme-Eingabe < privMon),
    // deckt u3 das Privat NICHT mehr - dann ehrliche Ampel (Privat ✗) + ehrlicher Sub, statt fälschlich
    // "Firma + Privat gedeckt" zu behaupten. sparMon >= 0 = Privat gedeckt, sparMon > 0 = zusätzlich Sparen.
    { key: 'u3', n: 3,
      label: sparMon > 0 ? `${fmtEur(sparMon)}/Mon sparen` : 'Dein Wunschgehalt',
      sub: sparMon > 0 ? 'Firma + Privat gedeckt, dieser Betrag bleibt zusätzlich zum Sparen.'
        : sparMon === 0 ? 'Firma + Privat exakt gedeckt - zum Sparen bleibt nichts.'
          : 'Dein Wunschgehalt liegt unter den Privatkosten - Privat ist noch nicht gedeckt.',
      val: t.u3, mode: 'entnahme' as const, endLabel: 'Entnahme', isWunsch: true,
      cov: { firma: true, privat: sparMon >= 0, sparen: sparMon > 0 } },
  ]

  // Deckungs-Ampel-Item (Aufgabe 8): gruener Haken bei Deckung, gedaempftes Kreuz sonst.
  const covItem = (label: string, ok: boolean) => (
    <span style={{ color: ok ? 'var(--color-success, #16794a)' : 'var(--color-border-strong)' }}>{ok ? '✓' : '✗'} {label}</span>
  )

  const renderBreak = (rows: BreakRow[]) => (
    <div style={{ marginTop: 8, borderTop: '1px dashed var(--color-border)', paddingTop: 6 }}>
      {rows.map((r, i) => (
        <div key={i} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 6, fontSize: 10.5, padding: '1px 0',
          color: r.kind === 'minus' ? 'var(--color-danger, #C72626)' : r.kind === 'total' ? 'var(--color-text-primary)' : 'var(--color-text-muted)',
          fontWeight: r.kind === 'total' ? 700 : 400,
          borderTop: r.kind === 'total' ? '1px solid var(--color-border)' : 'none', marginTop: r.kind === 'total' ? 2 : 0, paddingTop: r.kind === 'total' ? 3 : 1 }}>
          <span>{r.label}{r.hint && <span style={{ color: 'var(--color-text-muted)', fontWeight: 400, fontSize: 9.5 }}> ({r.hint})</span>}</span>
          <span style={{ fontFamily: 'var(--font-mono, monospace)', whiteSpace: 'nowrap' }}>{fmtEur(r.value)}</span>
        </div>
      ))}
    </div>
  )

  return (
    <div>
      <h2 style={{ fontSize: 15, fontWeight: 600, margin: '0 0 8px', color: 'var(--color-text-primary)' }}>
        Wie viel Umsatz brauchst du wirklich? <span style={{ fontWeight: 400, fontSize: 12, color: 'var(--color-text-muted)' }}>
          ({brutto ? 'Brutto' : 'Netto'}-Umsatz, 20{year})
        </span>
      </h2>
      {/* Affordance-Anleitung (Owner: die Kacheln waren nicht als klickbar erkennbar) - macht
          explizit, dass es Auswahlfelder sind und was ein Klick bewirkt. */}
      <div style={{ fontSize: 12, color: 'var(--color-text-muted)', background: 'var(--color-surface-raised)', border: '1px dashed var(--color-border-strong)', borderRadius: 'var(--radius-sm)', padding: '8px 12px', margin: '0 0 12px', lineHeight: 1.5 }}>
        <b style={{ color: 'var(--color-text-primary)' }}>Deine Wahl - klick auf eine der Kacheln:</b> Der Klick übernimmt dieses Umsatzziel oben in den Geldfluss, sodass du dein Ziel festlegst und durchrechnen kannst.
      </div>
      {/* alignItems:start - sonst streckt das Grid alle Kacheln auf die Hoehe der laengsten (Kachel 2/3
          mit voller Aufschluesselung), und der native <button> zentriert den kuerzeren Inhalt von Kachel 1
          (firma-Modus, weniger Zeilen) vertikal -> Leerraum oben. Top-bündig = konsistenter Abstand. */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 14, alignItems: 'start' }}>
        {cards.map((card) => {
          const threshMon = card.val / 12
          const st = thresholdStatus(U, threshMon)
          // Aktiv (Aufgabe 2): diese Kachel ist die aktuell im Geldfluss gewaehlte, wenn der
          // Umsatz-Override (Klick/Slider) ihrem Monatswert entspricht. Toleranz < 1 € deckt die
          // Anzeige-Rundung ab - der Klick setzt exakt threshMon, der Match ist damit stabil.
          const active = umsOverride != null && Math.abs(umsOverride - threshMon) < 1
          return (
            <HoverButton key={card.key} type="button" onClick={() => onPickThreshold(threshMon)}
              title={active ? 'Diese Schwelle ist aktuell im Geldfluss aktiv' : 'Klick: diesen Umsatz in den Geldfluss übernehmen'}
              style={{ textAlign: 'left', cursor: 'pointer', borderWidth: active ? 2 : 1, borderStyle: 'solid', borderColor: active ? 'var(--color-primary-500)' : 'var(--color-border)', borderRadius: 'var(--radius-md)', padding: active ? 13 : 14, background: active ? 'var(--color-primary-50)' : 'var(--color-surface)', display: 'block', width: '100%' }}
              hoverStyle={{ borderColor: 'var(--color-primary-500)', background: active ? 'var(--color-primary-50)' : 'var(--color-surface-raised)', boxShadow: '0 2px 12px color-mix(in srgb, var(--color-primary-500) 20%, transparent)' }}>
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 8 }}>
                <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--color-text-muted)' }}>
                  <span style={{ display: 'inline-flex', width: 16, height: 16, borderRadius: '50%', background: 'var(--color-primary-500)', color: 'var(--color-cta-fg)', alignItems: 'center', justifyContent: 'center', fontSize: 10, marginRight: 6 }}>{card.n}</span>
                  {card.label}
                </div>
                {/* Aufgabe 1+2: aktive Kachel zeigt die "Aktiv"-Marke (Akzent-Rahmen-Look), sonst den
                    gefuellten "→ Auswählen"-Button (Pfeil = "kommt nach oben in den Geldfluss"). */}
                {active ? (
                  <span style={{ fontSize: 9.5, fontWeight: 700, color: 'var(--color-accent-text)', whiteSpace: 'nowrap', textTransform: 'uppercase', letterSpacing: '0.04em', border: '1px solid var(--color-primary-500)', borderRadius: 'var(--radius-sm)', padding: '2px 9px', background: 'var(--color-surface)' }}>✓ Aktiv</span>
                ) : (
                  <span style={{ fontSize: 9.5, fontWeight: 700, color: 'var(--color-cta-fg)', whiteSpace: 'nowrap', textTransform: 'uppercase', letterSpacing: '0.04em', borderRadius: 'var(--radius-sm)', padding: '3px 9px', background: 'var(--color-primary-500)' }}>→ Auswählen</span>
                )}
              </div>
              <div style={{ fontSize: 11, color: 'var(--color-text-muted)', margin: '3px 0 0', lineHeight: 1.4 }}>{card.sub}</div>
              {/* Aufgabe 8: Deckungs-Ampel Firma · Privat · Sparen. */}
              <div style={{ fontSize: 10.5, fontWeight: 600, margin: '6px 0 0', display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                {covItem('Firma', card.cov.firma)}<span style={{ color: 'var(--color-border-strong)' }}>·</span>
                {covItem('Privat', card.cov.privat)}<span style={{ color: 'var(--color-border-strong)' }}>·</span>
                {covItem('Sparen', card.cov.sparen)}
              </div>
              <div style={{ fontSize: 22, fontWeight: 700, color: 'var(--color-accent-text)', margin: '6px 0 2px' }}>
                {fmtUms(threshMon)} <span style={{ fontSize: 12, fontWeight: 400, color: 'var(--color-text-muted)' }}>/ Monat</span>
              </div>
              <div style={{ fontSize: 11, color: 'var(--color-text-muted)' }}>{fmtUms(card.val)} / Jahr</div>
              {/* Aktive Kachel: klarer "ausgewählt"-Hinweis statt des Bereits-darueber/fehlt-Status. */}
              {active ? (
                <div style={{ fontSize: 11, fontWeight: 600, marginTop: 5, color: 'var(--color-accent-text)' }}>✓ Aktuell ausgewählt (im Geldfluss oben)</div>
              ) : st ? (
                <div style={{ fontSize: 11, fontWeight: 600, marginTop: 5, color: toneColor[st.tone] }}>{st.text}</div>
              ) : null}
              {renderBreak(thresholdBreakdown(c, setting, threshMon, card.mode, card.endLabel, card.isWunsch))}
            </HoverButton>
          )
        })}
      </div>
      <div style={{ fontSize: 11, color: 'var(--color-text-muted)', marginTop: 10, lineHeight: 1.5 }}>
        <b>Schwellen ändern sich bei:</b> Deckungsmarge ({setting.marge_pct} %) · Firmenkosten ({fmtEur(c.firmMon)}/Mon) · Privatkosten ({fmtEur(c.privMon)}/Mon) · Steuerparameter. <b>Kachel 3</b> reagiert zusätzlich auf das Entnahme-Ziel ({fmtEur(setting.wunsch_mon)}). Der <b>Umsatz-Slider/Kachel-Klick</b> ändert die Kette oben - die Schwellen zeigen, was du mindestens <i>brauchst</i>.
      </div>
    </div>
  )
}
