import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useSidebarControl } from '@/app/layout/AppShell'
import { useAppStore } from '@/app/store/appStore'
import { isDemo } from '@/lib/api/client'
import { useJahresendIst, useJahresendPlan, useSpeichereJahresendPlan, type JahresendIst, type JahresendPlan } from '@/lib/api/jahresendrechner'
import { kategorien, rechne, type JahresendEingaben, type Kategorie } from './modell'
import { autospeicher, eingaben, euro, hinweise, initialisiere, istFelder, kategorieText, linien, vergleichText } from './hilfen'
import { Diagramm } from './Diagramm'
import { Positionen, Punkte, Regler, Zahl } from './Bedienung'

export default function Jahresendrechner() {
  const { setCollapsed } = useSidebarControl()
  useEffect(() => {
    if (window.matchMedia('(max-width: 600px)').matches) setCollapsed(true)
  }, [setCollapsed])
  const jahr = useAppStore(s => s.selectedYear)
  const plan = useJahresendPlan(jahr)
  const ist = useJahresendIst(jahr)
  if (plan.isPending || ist.isPending) return <p>Jahresendrechner wird geladen …</p>
  if (plan.isError) return <div role="alert">Plan konnte nicht geladen werden. <button onClick={() => void plan.refetch()}>Erneut laden</button></div>
  return <Arbeitsfläche key={jahr} jahr={jahr} gespeichert={plan.data ?? null} ist={ist.data} istFehler={ist.isError} />
}

function Arbeitsfläche({ jahr, gespeichert, ist, istFehler }: {
  jahr: number; gespeichert: Partial<JahresendPlan> | null; ist?: JahresendIst; istFehler: boolean
}) {
  const [plan, setPlan] = useState(() => initialisiere(jahr, gespeichert, ist))
  const [status, setStatus] = useState(isDemo ? 'Demo: Änderungen nur lokal' : gespeichert ? 'gespeichert' : 'Noch kein Plan gespeichert')
  const queryClient = useQueryClient()
  const mutation = useSpeichereJahresendPlan(jahr)
  const schreibe = useRef(mutation.mutateAsync)
  schreibe.current = mutation.mutateAsync
  const aktiv = useRef(true)
  const speicher = useMemo(() => autospeicher<JahresendPlan>(s => schreibe.current(s), text => {
    if (aktiv.current) setStatus(text)
  }), [])
  useEffect(() => {
    aktiv.current = true
    return () => { aktiv.current = false; if (!isDemo) void speicher.flush() }
  }, [speicher])
  const ändern = (neu: JahresendPlan) => {
    setPlan(neu)
    queryClient.setQueryData(['jahresendrechner', jahr], neu)
    if (!isDemo) speicher.ändern(neu)
  }
  const patch = (werte: Partial<JahresendPlan>) => ändern({ ...plan, ...werte })
  const s = eingaben(plan)
  const r = rechne(s)
  const vergleich = plan.vergleich ? rechne(plan.vergleich) : undefined
  const meldungen = hinweise(r, s)
  const ohneZahlungsdatum = ist?.gewinnBisher.belegeNachRechnungsdatum
  if (ohneZahlungsdatum != null && ohneZahlungsdatum > 0) meldungen.push({
    kategorie: 'risiko',
    text: `Für ${ohneZahlungsdatum} Belege fehlt das Zahlungsdatum; im Dezember gestellte, im Januar bezahlte Rechnungen werden so noch diesem Jahr zugerechnet.`,
  })
  type Zahlenfeld = 'material' | 'investitionsabzug' | 'zusatzAbschreibung' | 'puffer' | 'entnahmeMonat' | 'vorsorgeMonat' | 'etfMonat' | 'ueberschussPlanMonat' | 'fixkostenMonat' | 'krankenkasseMonat' | 'lizenzMonat'
  const regler = (feld: Zahlenfeld, label: string, hilfe: string, monatlich = false) => {
    const ohne = rechne({ ...s, [feld]: 0 })
    const wirkung = monatlich ? r.steuerFolgejahr.summe - ohne.steuerFolgejahr.summe : r.steuer.summe - ohne.steuer.summe
    return <Regler key={feld} id={feld} label={label} hilfe={hilfe} wert={plan[feld]} ändern={v => patch({ [feld]: v })}
      negativ={feld === 'ueberschussPlanMonat'} wirkung={wirkung} monatlich={monatlich} {...(feld === 'material' ? { aktiv: plan.materialAktiv !== false, umschalten: (an: boolean) => patch({ materialAktiv: an }) } : {})} />
  }
  const zusatzfelder = [
    ['krankenkasseJahr', 'Krankenkasse dieses Jahr'], ['weitereOffeneSteuern', 'Weitere offene Steuern'],
    ['abzugsanteilKrankenkasse', 'Abzugsanteil Krankenkasse (0 bis 1)'], ['sonderausgabenPauschale', 'Sonderausgabenpauschale'],
  ] as const
  return <div className="jahresendrechner">
    <style>{styles}</style>
    <Diagramm reihen={linien(r, s, vergleich)} jahr={jahr} />
    <div className="je-kopf">
      <h1>Jahresendrechner {jahr}</h1>
      <button type="button" onClick={() => patch({ vergleich: structuredClone(s) })}>Als Vergleich merken</button>
      <span role="status">{status}</span>
      {status === 'Fehler' && <button type="button" onClick={() => speicher.ändern(plan)}>Speichern erneut versuchen</button>}
    </div>
    {vergleich && <p className="je-klein">{vergleichText(r, vergleich)}</p>}
    <section className="je-kennzahlen" aria-label="Kennzahlen">
      <div><span>Steuer {jahr}</span><strong>{euro(r.steuer.summe)}</strong><small>GewSt {euro(r.steuer.gewst)} · ESt nach § 35 {euro(r.steuer.est)} · Soli {euro(r.steuer.soli)}</small></div>
      <div><span>Nachzahlung / Erstattung (−)</span><strong>{euro(r.nach)}</strong><small>GewSt {euro(r.nachGewst)} · ESt/Soli {euro(r.nachEst)}</small></div>
      <div><span>Rücklage</span><strong>{euro(r.ruecklage)}</strong><small>Steuer, Puffer, weitere offene Steuern</small></div>
      <div><span>Firma frei Ende {jahr}</span><strong>{euro(r.frei)}</strong><small>Nach Rücklage und verschobenen Zahlungen</small></div>
      <div><span>Ende {jahr + 1} frei</span><strong>{euro(r.plan.monat[11].saldo)}</strong><small>Plan nach Entnahmen</small></div>
      <div><span>Geld reicht bis</span><strong>{r.leer.plan?.text ?? `Ende ${jahr + 1}`}</strong><small>Ohne Launch: {r.leer.ruhig?.text ?? `Ende ${jahr + 1}`} · Notfall: {r.leer.notfall?.text ?? `Ende ${jahr + 1}`}</small></div>
    </section>
    <div className="je-legende">{(Object.keys(kategorieText) as Kategorie[]).map(k => <span key={k}><Punkte kategorien={[k]} />{kategorieText[k]}</span>)}</div>
    <section className="je-entscheidungen" aria-label="Entscheidungen">
      <div><h2>Dieses Jahr</h2>
        <Regler id="familienLizenz" label="Vergütung an Angehörige" hilfe="Jahresbetrag; die Steuer beim Empfänger wird mit dessen übrigem zu versteuerndem Einkommen berechnet."
          wert={plan.familienLizenz.betragJahr} ändern={v => patch({ familienLizenz: { ...plan.familienLizenz, betragJahr: v } })} wirkung={r.wirkung.familienLizenz} />
        {regler('material', 'Material', 'Auszahlung dieses Jahr. Abwählen setzt die Rechenwirkung auf null und bewahrt den eingegebenen Betrag.')}
        {regler('investitionsabzug', 'Investitionsabzug', 'Rechnerischer Gewinnabzug ohne Auszahlung. Die rechtlichen Voraussetzungen müssen separat geprüft werden.')}
        {regler('zusatzAbschreibung', 'Zusätzliche Abschreibung', 'Zusätzlicher Gewinnabzug ohne erneute Auszahlung.')}
        {regler('puffer', 'Puffer', 'Zusätzlicher Betrag, der nicht als frei verfügbar gilt.')}
        {(['gewstRuecklage', 'estRuecklage', 'vzLueckeRuecklage'] as const).map((feld, i) => <label className="je-schalter" key={feld}>
          <input type="checkbox" checked={plan[feld]} onChange={e => patch({ [feld]: e.target.checked })} />
          <Punkte kategorien={kategorien[feld]} />
          <span>{['GewSt-Nachzahlung zurücklegen', 'ESt-/Soli-Nachzahlung zurücklegen', 'Vorauszahlungs-Lücke zurücklegen'][i]}</span>
          <small title="Rücklagen ändern die Liquidität, nicht die berechnete Steuer">Steuer {euro(0)}</small>
        </label>)}
      </div>
      <div><h2>Folgejahr · Steuerwirkung im Folgejahr</h2>
        {regler('ueberschussPlanMonat', 'Überschuss Plan', 'Monatlicher Überschuss vor den unten eingetragenen laufenden Kosten.', true)}
        {regler('entnahmeMonat', 'Entnahme', 'Monatliche Privatentnahme aus dem Firmenkonto.', true)}
        {regler('vorsorgeMonat', 'Vorsorge', 'Monatliche Altersvorsorge/ETF mindert hier nur die Liquidität und bewirkt keinen Steuerabzug.', true)}
        {regler('etfMonat', 'ETF', 'Monatlicher Sparbetrag, der nicht mehr auf dem Firmenkonto verfügbar ist.', true)}
        {regler('fixkostenMonat', 'Fixkosten', 'Laufende betriebliche Kosten, die vom Überschuss abgehen.', true)}
        {regler('krankenkasseMonat', 'Krankenkasse', 'Monatliche Auszahlung und Vorsorgeabzug entsprechend dem eingetragenen Abzugsanteil.', true)}
        {regler('lizenzMonat', 'Vergütung Angehörige', 'Monatliche Vergütung im Folgejahr.', true)}
      </div>
    </section>
    <div className="je-details">
      <div>
        <Positionen positionen={plan.positionen} ändern={positionen => patch({ positionen })} wirkung={r.wirkung.positionen} />
        <p className="je-klein">Für „dieses Jahr / Folgejahr“ ist der Zahlungstag maßgeblich (§ 11 EStG). Regelmäßig wiederkehrende Zahlungen bis 10 Tage um den Jahreswechsel gehören ins wirtschaftliche Jahr.</p>
      </div>
      <details><summary>Ist-Werte und weitere Grundlagen</summary>
        {istFehler && <p role="alert">Ist-Werte konnten nicht geladen werden. Bitte Werte manuell eintragen.</p>}
        <p className="je-klein">Fehlende Werte werden rechnerisch mit 0 angesetzt. Gewinn bisher ist keine Jahreshochrechnung. Steuerrechnung mit Tarifstand 2026 für beide Jahre.</p>
        <div className="je-istfelder">
          {istFelder.map(([feld, quelle, label]) => {
            const daten = ist?.[quelle]
            return <div key={feld}>
              <label>{label}<Zahl min={feld === 'kontostand' || feld === 'gewinnOhneEntscheidungen' || feld === 'ueberschussRuhigMonat' ? null : 0} label={label} wert={plan[feld] ?? 0} ändern={v => patch({ [feld]: v })} /></label>
              {quelle === 'gewinnBisher' && ist?.gewinnBisher.belegeMitZahlungsdatum != null && ohneZahlungsdatum != null && <small>
                {ist.gewinnBisher.belegeMitZahlungsdatum} Belege nach Zahlungsdatum, {ohneZahlungsdatum} ohne Zahlungsdatum nach Rechnungsdatum gezählt
              </small>}
              {feld === 'ueberschussRuhigMonat' && <small>Ist-Referenz: {daten?.wert == null ? 'nicht ermittelbar' : euro(daten.wert)}; enthält Fixkosten und Vergütung bereits; beim Übernehmen diese Felder nicht doppelt zählen</small>}
              <small>{daten?.wert == null ? 'nicht ermittelbar, bitte eintragen' : `${daten.quelle} · Stand: ${daten.stand ?? 'nicht angegeben'}${plan[feld] !== daten.wert ? ' · überschrieben' : ''}`}</small>
              <button type="button" disabled={daten?.wert == null} onClick={() => { if (daten?.wert != null) patch({ [feld]: daten.wert }) }}>{feld === 'ueberschussRuhigMonat' ? 'übernehmen' : 'Ist-Wert übernehmen'}</button>
            </div>
          })}
          {(Object.keys(plan.vorauszahlungenFolgejahr) as (keyof JahresendEingaben['vorauszahlungenFolgejahr'])[]).map((feld, i) => {
            const daten = ist?.vorauszahlungenFolgejahr
            const wert = daten?.wert?.[feld]
            const präfix = feld === 'gewstQuartal' ? 'gewst-vz-' : feld === 'estQuartal' ? 'est-vz-' : 'ust-svz-'
            const label = ['GewSt Folgejahr / Quartal', 'ESt Folgejahr / Quartal', 'USt-Sondervorauszahlung Folgejahr'][i]
            return <div key={feld}><label>{label}<Zahl label={label} wert={plan.vorauszahlungenFolgejahr[feld]}
              ändern={v => patch({ vorauszahlungenFolgejahr: { ...plan.vorauszahlungenFolgejahr, [feld]: v } })} /></label>
              <small>{wert == null ? 'nicht ermittelbar, bitte eintragen' : `${daten?.quelle} · Stand: ${daten?.stand ?? 'nicht angegeben'}${plan.vorauszahlungenFolgejahr[feld] !== wert ? ' · überschrieben' : ''}`}</small>
              <button type="button" disabled={wert == null} onClick={() => { if (wert != null) patch({ vorauszahlungenFolgejahr: { ...plan.vorauszahlungenFolgejahr, [feld]: wert } }) }}>Ist-Wert übernehmen</button>
              {daten?.eintraege?.filter(e => e.id.startsWith(präfix)).map(e => <small key={e.id} style={{ display: 'block', overflowWrap: 'anywhere' }}>
                {e.id} · Fällig: {e.faellig} · {e.betrag == null ? 'nicht ermittelbar' : e.betrag.toLocaleString('de-DE', { style: 'currency', currency: 'EUR' })}
              </small>)}
              {daten?.hinweise?.filter(h => h.startsWith(`${feld}:`)).map(h => <small key={h} style={{ display: 'block', overflowWrap: 'anywhere' }}>{h}</small>)}
            </div>
          })}
          {zusatzfelder.map(([feld, label]) => <label key={feld}>{label}<Zahl label={label} wert={plan[feld] ?? 0}
            ändern={v => patch({ [feld]: feld === 'abzugsanteilKrankenkasse' ? Math.min(1, v) : v })} /></label>)}
          <label>Übriges zu versteuerndes Einkommen des Empfängers<Zahl label="Übriges zu versteuerndes Einkommen des Empfängers" wert={plan.familienLizenz.empfaengerUebrigesZvE}
            ändern={v => patch({ familienLizenz: { ...plan.familienLizenz, empfaengerUebrigesZvE: v } })} /></label>
        </div>
      </details>
      <section><h2>Hinweise</h2>
        {!ist || Object.values(ist).some(quelle => quelle.wert === null) || (ist.vorauszahlungenFolgejahr.wert && Object.values(ist.vorauszahlungenFolgejahr.wert).some(wert => wert === null)) ? <p><Punkte kategorien={['risiko']} /> Ist-Werte sind unvollständig. Bitte Grundlagen prüfen und fehlende Werte eintragen.</p> : null}
        {meldungen.map((h, i) => <p key={i}><Punkte kategorien={[h.kategorie]} /> {h.text}</p>)}
        {!meldungen.length && <p>Aus dem eingegebenen Plan ergeben sich keine zusätzlichen Hinweise.</p>}
      </section>
    </div>
  </div>
}

const styles = `
.jahresendrechner{color:var(--color-text-primary);min-width:0;font-size:12px;line-height:1.4}
.jahresendrechner *{box-sizing:border-box;min-width:0}
.jahresendrechner h1,.jahresendrechner h2,.jahresendrechner p{margin:0}
.jahresendrechner h1{font-size:16px;font-weight:600}.jahresendrechner h2{font-size:13px;font-weight:600;margin-bottom:5px}
.jahresendrechner button,.jahresendrechner input:not([type=checkbox]):not([type=range]),.jahresendrechner select{font:inherit;color:var(--color-text-primary);background:var(--color-surface);border:1px solid var(--color-border-strong);border-radius:5px;padding:3px 6px}
.jahresendrechner button{cursor:pointer}.jahresendrechner button:disabled{opacity:.5;cursor:default}
.jahresendrechner input[type=number]{width:100%;text-align:right;font-variant-numeric:tabular-nums}
.jahresendrechner input[type=checkbox],.jahresendrechner input[type=range]{accent-color:var(--color-accent-text)}
.jahresendrechner input[type=range]{width:100%;margin:0;cursor:grab;height:25px}
.jahresendrechner :focus-visible{outline:2px solid var(--color-accent-text);outline-offset:2px}
.je-kopf{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin:7px 0}.je-kopf h1{margin-right:auto}.je-kopf label{display:flex;gap:5px;align-items:center}.je-kopf input[type=number]{width:76px}
.je-chips{display:flex;flex-wrap:wrap;gap:5px}.je-chips button{display:inline-flex;align-items:center;gap:5px;font-size:11px}.je-chips button[aria-pressed=false]{opacity:.55;border-style:dashed}
.je-chart{position:relative}.je-chart svg{display:block;width:100%;height:245px}.je-chart svg text{font-size:11px;fill:var(--color-text-secondary)}
.je-tooltip{position:absolute;z-index:10;right:5px;top:10px;width:min(380px,100%);max-height:350px;overflow:auto;background:var(--color-surface-overlay);border:1px solid var(--color-border-strong);padding:10px;overflow-wrap:anywhere}
.je-tooltip .je-kopf{justify-content:space-between}.je-tipzeile{display:flex;justify-content:space-between;gap:12px}.je-tipzeile b,.je-tipzeile>span:last-child{white-space:nowrap}.je-tipzahlungen{border-top:1px solid var(--color-border);padding-top:6px;margin-top:6px}
.je-klein,.jahresendrechner small{font-size:11px;color:var(--color-text-muted)}
.je-kennzahlen{display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:12px;border-block:1px solid var(--color-border);padding:8px 0;margin:6px 0}
.je-kennzahlen strong,.je-kennzahlen small{display:block}.je-kennzahlen strong{font-size:17px;font-variant-numeric:tabular-nums}
.je-legende{display:flex;flex-wrap:wrap;gap:12px;font-size:11px;margin:6px 0}.je-legende>span,.je-punkte{display:inline-flex;align-items:center;gap:4px}.je-punkt{display:inline-block;width:7px;height:7px;border-radius:50%;flex:none}
.je-entscheidungen{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:18px}
.je-regler{display:grid;grid-template-columns:minmax(0,1.7fr) minmax(50px,1fr) 80px 92px;align-items:center;gap:6px;min-height:32px;border-top:1px solid var(--color-border)}
.je-reglername{display:flex;align-items:center;gap:4px;font-size:11px}.je-wirkung{font-size:10px;text-align:right;font-variant-numeric:tabular-nums}
.je-schalter{display:flex;align-items:center;gap:5px;min-height:29px;border-top:1px solid var(--color-border)}.je-schalter small{margin-left:auto}
.je-details{display:grid;gap:14px;margin-top:14px}.je-details section,.je-details details{border-top:1px solid var(--color-border);padding-top:8px}.je-details summary{cursor:pointer;font-weight:600}.je-details p{margin:5px 0}
.je-position{display:grid;grid-template-columns:18px minmax(100px,1.5fr) 90px 90px 65px 150px minmax(100px,1fr) 28px;gap:6px;align-items:center;margin-bottom:5px}.je-position label{display:flex;align-items:center;gap:3px}.je-positionwirkung{display:flex;gap:5px;align-items:center;font-size:11px}
.je-istfelder{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:8px}.je-istfelder label,.je-istfelder small{display:block}.je-istfelder small{overflow-wrap:anywhere;margin:3px 0}.je-istfelder button{font-size:11px}
@media(max-width:1100px){.je-regler{grid-template-columns:minmax(0,1fr) 70px 75px}.je-reglername{grid-column:1/-1}.je-regler input[type=range]{grid-column:1}.je-regler{padding:4px 0}.je-position{grid-template-columns:18px minmax(90px,1fr) 80px 85px}.je-positionwirkung{grid-column:2/4}.je-kennzahlen{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(max-width:600px){.je-entscheidungen{grid-template-columns:minmax(0,1fr);gap:12px}.je-chart svg{height:245px}.je-kennzahlen{grid-template-columns:repeat(2,minmax(0,1fr))}.je-istfelder{grid-template-columns:1fr}.je-chips button{font-size:10px}.je-position{grid-template-columns:18px minmax(0,1fr) 85px}.je-position>input:not([type=checkbox]):not([type=number]){grid-column:2/-1}.je-positionwirkung{grid-column:1/3}.je-position select{width:100%}.je-kopf{gap:7px}.je-tooltip{position:relative;right:auto;top:auto;margin:6px 0;max-height:320px}.je-schalter{flex-wrap:wrap}.je-schalter small{margin-left:0}}
`
