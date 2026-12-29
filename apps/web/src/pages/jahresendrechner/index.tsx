import { useEffect, useMemo, useRef, useState } from 'react'
import { useSidebarControl } from '@/app/layout/AppShell'
import { useAppStore } from '@/app/store/appStore'
import { isDemo } from '@/lib/api/client'
import { useJahresendIst, useJahresendPlan, useSpeichereJahresendPlan, type JahresendIst, type JahresendPlan } from '@/lib/api/jahresendrechner'
import { rechne, zeit, type JahresendEingaben, type Kategorie } from './modell'
import { autospeicher, eingaben, euro, hinweise, initialisiere, istFelder, kategorieText, linien, vergleichText } from './hilfen'
import { Diagramm } from './Diagramm'
import { Positionen, Punkte, Regler, Schalter, Zahl } from './Bedienung'

export default function Jahresendrechner() {
  const { setCollapsed } = useSidebarControl()
  useEffect(() => {
    if (window.matchMedia('(max-width: 600px)').matches) setCollapsed(true)
  }, [setCollapsed])
  const [generation, setGeneration] = useState(0)
  const jahr = useAppStore(s => s.selectedYear)
  const plan = useJahresendPlan(jahr)
  const ist = useJahresendIst(jahr)
  if (plan.isPending || ist.isPending) return <p>Jahresendrechner wird geladen …</p>
  if (plan.isError) return <div role="alert">Plan konnte nicht geladen werden. <button onClick={() => void plan.refetch()}>Erneut laden</button></div>
  return <Arbeitsfläche key={`${jahr}:${generation}`} neuLaden={async () => {
    const antwort = await plan.refetch()
    if (!antwort.isError) setGeneration(v => v + 1)
  }} jahr={jahr} gespeichert={plan.data ?? null} ist={ist.data} istFehler={ist.isError} />
}

function Arbeitsfläche({ jahr, gespeichert, ist, istFehler, neuLaden }: {
  neuLaden: () => Promise<void>; jahr: number; gespeichert: Partial<JahresendPlan> | null; ist?: JahresendIst; istFehler: boolean
}) {
  const [plan, setPlan] = useState(() => initialisiere(jahr, gespeichert, ist))
  const [status, setStatus] = useState(isDemo ? 'Demo: Änderungen nur lokal' : gespeichert ? 'gespeichert' : 'Noch kein Plan gespeichert')
  const revision = useRef(gespeichert?.revision ?? 0)
  const mutation = useSpeichereJahresendPlan(jahr)
  const schreibe = useRef(mutation.mutateAsync)
  schreibe.current = mutation.mutateAsync
  const aktiv = useRef(true)
  const speicher = useMemo(() => autospeicher<JahresendPlan>(async stand => {
    const antwort = await schreibe.current({ ...stand, revision: revision.current })
    revision.current = antwort.revision ?? 0
  }, text => {
    if (aktiv.current) setStatus(text)
  }), [])
  useEffect(() => {
    aktiv.current = true
    return () => { aktiv.current = false; if (!isDemo) void speicher.flush() }
  }, [speicher])
  const ändern = (neu: JahresendPlan) => {
    setPlan(neu)
    if (!isDemo) speicher.ändern(neu)
  }
  const patch = (werte: Partial<JahresendPlan>) => ändern({ ...plan, ...werte })
  const s = eingaben(plan)
  const r = rechne(s)
  const vergleich = plan.vergleich ? rechne(eingaben(plan.vergleich)) : undefined
  const meldungen = hinweise(r, s)
  const ohneZahlungsdatum = ist?.gewinnBisher.belegeNachRechnungsdatum
  const unklar = ist?.gewinnBisher.unklarAnzahl
  if (unklar != null && unklar > 0) meldungen.push({
    kategorie: 'risiko',
    text: `${unklar} Bankumsätze sind nicht eindeutig zuzuordnen und fehlen im Gewinn bisher.`,
  })
  type Zahlenfeld = 'material' | 'investitionsabzug' | 'zusatzAbschreibung' | 'puffer' | 'entnahmeMonat' | 'vorsorgeMonat' | 'etfMonat' | 'ueberschussPlanMonat' | 'fixkostenMonat' | 'krankenkasseMonat' | 'lizenzMonat'
  const abwahlen = { material: 'materialAktiv', investitionsabzug: 'investitionsabzugAktiv', zusatzAbschreibung: 'zusatzAbschreibungAktiv' } as const
  const steuerWirkung = (wirkung: number, folgejahr = false) => wirkung < -0.5 ? `Steuer${folgejahr ? ` ${jahr + 1}` : ''} ${euro(wirkung)}` : ''
  const regler = (feld: Zahlenfeld, label: string, hilfe: string, max = 50000, schritt = 50) => {
    const abwahl = abwahlen[feld as keyof typeof abwahlen]
    const wirkung = abwahl ? r.wirkung[feld as keyof typeof abwahlen]
      : feld === 'lizenzMonat' ? r.steuerFolgejahr.summe - rechne({ ...s, lizenzMonat: 0 }).steuerFolgejahr.summe : 0
    return <Regler key={feld} id={feld} label={label} hilfe={hilfe} wert={plan[feld]} ändern={v => patch({ [feld]: v })}
      negativ={feld === 'ueberschussPlanMonat'} max={max} schritt={schritt} wirkung={steuerWirkung(wirkung, feld === 'lizenzMonat')}
      {...(abwahl ? { aktiv: plan[abwahl] !== false, umschalten: (an: boolean) => patch({ [abwahl]: an }) } : {})} />
  }
  const verteilung = [
    { name: 'Firma frei', wert: Math.max(0, r.frei), farbe: 'var(--je-primary)' },
    { name: 'Rücklage Finanzamt', wert: r.ruecklage, farbe: 'var(--jahresend-est)' },
    { name: 'Angehörige netto', wert: r.familienNetto, farbe: 'var(--jahresend-familie)' },
    { name: 'Steuer Angehörige', wert: r.familienSteuer, farbe: 'var(--jahresend-soli)' },
    { name: 'Material', wert: s.material, farbe: 'var(--jahresend-verschoben)' },
    { name: 'Zahlungen, Käufe', wert: s.positionen.filter(p => zeit(p) !== 'entfällt').reduce((summe, p) => summe + p.betrag, 0), farbe: 'var(--je-border-strong)' },
  ].filter(teil => teil.wert > 0.5)
  const verteilt = verteilung.reduce((summe, teil) => summe + teil.wert, 0)
  const ende = r.plan.monat[11].saldo
  const zusatzfelder = [
    ['krankenkasseJahr', 'Krankenkasse dieses Jahr'], ['weitereOffeneSteuern', 'Weitere offene Steuern'],
    ['abzugsanteilKrankenkasse', 'Abzugsanteil Krankenkasse (0 bis 1)'], ['sonderausgabenPauschale', 'Sonderausgabenpauschale'],
  ] as const
  return <div className="jahresendrechner">
    <style>{styles}</style>
    <div className="band"><div className="bandgrid">
      <Diagramm reihen={linien(r, s, vergleich)} jahr={jahr} ruecklage={r.ruecklage} offenFolgejahr={r.offenFolgejahr} vzLueckeRuecklage={s.vzLueckeRuecklage} />
      <section className="flaeche" aria-label="Kennzahlen und Verteilung">
        <div className="kpis">
          <div className="kpi"><div className="label">Firma frei</div><div className="wert" style={{ color: r.frei < 0 ? 'var(--je-risiko)' : undefined }}>{euro(r.frei)}</div><div className="neben">Ende Dezember {jahr}</div></div>
          <div className="kpi"><div className="label">Familie</div><div className="wert" style={{ color: 'var(--je-familie)' }}>{euro(r.familie)}</div>
            <div className="neben" style={{ color: vergleich && r.familie - vergleich.familie <= -50 ? 'var(--je-risiko)' : undefined }}>{vergleich ? vergleichText(r, vergleich) : 'Firma frei, Puffer, Angehörige netto'}</div></div>
          <div className="kpi" title={`GewSt ${euro(r.steuer.gewst)} · ESt nach § 35 ${euro(r.steuer.est)} · Soli ${euro(r.steuer.soli)}`}>
            <div className="label">Steuer {jahr}</div><div className="wert">{euro(r.steuer.summe)}</div><div className="neben">Rücklage {euro(r.ruecklage)}</div></div>
          <div className="kpi"><div className="label">Ende {jahr + 1} frei</div><div className="wert" style={{ color: ende < 0 ? 'var(--je-risiko)' : undefined }}>{euro(ende)}</div>
            <div className="neben">an dich entnommen {euro(12 * s.entnahmeMonat)}; schwaches Jahr {r.leer.ruhig ? `leer ${r.leer.ruhig.text}` : `reicht ${jahr + 1}`}; ohne Einnahmen {r.leer.notfall ? `leer ${r.leer.notfall.text}` : `nicht ${jahr + 1}`}</div></div>
        </div>
        <div className="balken" title={`Wohin die ${euro(s.kontostand)} gehen`}>
          {verteilung.map(teil => <div key={teil.name} style={{ width: `${teil.wert / verteilt * 100}%`, background: teil.farbe }} title={`${teil.name} ${euro(teil.wert)}`} />)}
        </div>
        <div className="bleg">{verteilung.map(teil => <span key={teil.name}><span className="punkt" style={{ background: teil.farbe }} /> {teil.name} <b>{euro(teil.wert)}</b></span>)}</div>
        {r.frei < 0 && <p className="warn">Konto reicht nicht: es fehlen {euro(-r.frei)}.</p>}
        {r.pflichtOffen.map(p => <p className="warn" key={p.id}>{p.name || 'Ohne Bezeichnung'} ist eine Pflichtzahlung: sie entfällt nicht, gerechnet wie Januar; bei Krankenkasse und Finanzamt kommen Säumniszuschläge von 1 % je Monat dazu.</p>)}
        {r.ungedeckt > 1 && <p className="warn">Nicht zurückgelegt: {euro(r.ungedeckt)} Nachzahlung {jahr} kommt trotzdem.</p>}
      </section>
    </div></div>
    <section className="regler" aria-label="Entscheidungen">
      <div className="flaeche">
        <div className="kopfzeile"><span className="label">Dezember {jahr}</span>
          <div className="leg">{(Object.keys(kategorieText) as Kategorie[]).map(k => <span key={k}><Punkte kategorien={[k]} />{kategorieText[k]}</span>)}</div>
        </div>
        <Regler id="familienLizenz" label="Vergütung an Angehörige (Lizenzgebühren)" hilfe="Jahresbetrag; die Steuer beim Empfänger wird mit dessen übrigem zu versteuerndem Einkommen berechnet."
          wert={plan.familienLizenz.betragJahr} ändern={v => patch({ familienLizenz: { ...plan.familienLizenz, betragJahr: v } })} wirkung={steuerWirkung(r.wirkung.familienLizenz)}
          aktiv={plan.lizenzAktiv !== false} umschalten={lizenzAktiv => patch({ lizenzAktiv })} schritt={10} />
        <Positionen jahr={jahr} positionen={plan.positionen} ändern={positionen => patch({ positionen })} wirkung={r.wirkung.positionen} />
        {regler('material', 'Weiteres Material', 'Auszahlung dieses Jahr. Abwählen setzt die Rechenwirkung auf null und bewahrt den eingegebenen Betrag.', 10000)}
        {regler('investitionsabzug', 'Investitionsabzug', 'Rechnerischer Gewinnabzug ohne Auszahlung. Die rechtlichen Voraussetzungen müssen separat geprüft werden.', 15000, 100)}
        {regler('zusatzAbschreibung', 'Zusätzliche Abschreibung', 'Zusätzlicher Gewinnabzug ohne erneute Auszahlung.')}
        <Schalter id="gewstRuecklage" label="GewSt-Nachzahlung zurücklegen" hilfe="Gewerbesteuer dieses Jahr minus gezahlte Vorauszahlungen. Rücklagen ändern die Liquidität, nicht die Steuer."
          wert={plan.gewstRuecklage} ändern={gewstRuecklage => patch({ gewstRuecklage })} wirkung={r.nachGewst < 0 ? `Erstattung ${euro(-r.nachGewst)}` : euro(r.nachGewst)} />
        <Schalter id="estRuecklage" label="ESt-Nachzahlung zurücklegen" hilfe="Einkommensteuer und Soli dieses Jahr minus gezahlte Vorauszahlungen. Rücklagen ändern die Liquidität, nicht die Steuer."
          wert={plan.estRuecklage} ändern={estRuecklage => patch({ estRuecklage })} wirkung={r.nachEst < 0 ? `Erstattung ${euro(-r.nachEst)}` : euro(r.nachEst)} />
        {regler('puffer', 'Puffer in der Rücklage', 'Zusätzlicher Betrag, der nicht als frei verfügbar gilt.', 12000, 100)}
      </div>
      <div className="flaeche">
        <div className="kopfzeile"><span className="label">{jahr + 1} je Monat</span><span className="leg">Name antippen oder überfahren für Erklärung</span></div>
        {regler('ueberschussPlanMonat', 'Rein je Monat', 'Was je Monat reinkommt: Einnahmen ohne Umsatzsteuer, abzüglich Ware. Fixkosten, Entnahme und Steuer-Vorauszahlungen stehen darunter und werden abgezogen.', 20000, 250)}
        {regler('entnahmeMonat', 'Privatentnahme', 'Monatliche Privatentnahme aus dem Firmenkonto.', 6000)}
        {regler('fixkostenMonat', 'Fixkosten Firma', 'Laufende betriebliche Kosten, die vom Überschuss abgehen.', 6000)}
        {regler('krankenkasseMonat', 'Krankenkasse laufend', 'Monatliche Auszahlung und Vorsorgeabzug entsprechend dem eingetragenen Abzugsanteil.', 1600, 1)}
        {regler('lizenzMonat', 'Vergütung an Angehörige (Lizenzgebühren)', 'Monatliche Vergütung im Folgejahr.', 1100)}
        {regler('etfMonat', 'Freier ETF-Sparplan', 'Monatlicher Sparbetrag, der nicht mehr auf dem Firmenkonto verfügbar ist.', 3000)}
        {regler('vorsorgeMonat', 'Altersvorsorge', 'Monatliche Altersvorsorge mindert hier nur die Liquidität und bewirkt keinen Steuerabzug.', 10000)}
        <Schalter id="vzLueckeRuecklage" label="Vorauszahlungs-Lücke zurücklegen" hilfe="Deckt die Differenz zwischen der geschätzten Steuer und den festgesetzten Vorauszahlungen im Folgejahr."
          wert={plan.vzLueckeRuecklage} ändern={vzLueckeRuecklage => patch({ vzLueckeRuecklage })} wirkung={r.vzLuecke > 0 ? `${euro(r.vzLuecke / 12)}/Mon.` : 'keine Lücke'} />
      </div>
    </section>
    <section className="empf" aria-label="Hinweise">
      <div className="empf-kopf"><Punkte kategorien={['gespart']} /><strong>Hinweise</strong>
        <span role="status">{status}</span>
        {status === 'In einem anderen Tab geändert: bitte neu laden' && <button type="button" className="link" onClick={() => void neuLaden()}>Neu laden</button>}
        {status === 'Fehler' && <button type="button" className="link" onClick={() => speicher.ändern(plan)}>Speichern erneut versuchen</button>}
      </div>
      <ul>
        <li><Punkte kategorien={['verschoben']} /> Für „dieses Jahr / Folgejahr“ ist der Zahlungstag maßgeblich (§ 11 EStG). Regelmäßig wiederkehrende Zahlungen bis 10 Tage um den Jahreswechsel gehören ins wirtschaftliche Jahr.</li>
        {!ist || Object.values(ist).some(quelle => quelle.wert === null) || (ist.vorauszahlungenFolgejahr.wert && Object.values(ist.vorauszahlungenFolgejahr.wert).some(wert => wert === null)) ? <li><Punkte kategorien={['risiko']} /> Ist-Werte sind unvollständig. Bitte Grundlagen prüfen und fehlende Werte eintragen.</li> : null}
        {meldungen.map((h, i) => <li key={i}><Punkte kategorien={[h.kategorie]} /> {h.text}</li>)}
        {!meldungen.length && <li>Aus dem eingegebenen Plan ergeben sich keine zusätzlichen Hinweise.</li>}
      </ul>
    </section>
      <details className="grundlagen"><summary>Ist-Werte und weitere Grundlagen</summary>
        {istFehler && <p role="alert">Ist-Werte konnten nicht geladen werden. Bitte Werte manuell eintragen.</p>}
        <p className="je-klein">Fehlende Werte werden rechnerisch mit 0 angesetzt. Gewinn bisher ist keine Jahreshochrechnung. Steuerrechnung {jahr} mit Einkommensteuer-Tarifstand {r.tarif.estStand}, {jahr + 1} mit Tarifstand {r.tarifFolgejahr.estStand}{r.tarifFolgejahr.estStand !== jahr + 1 ? ` (${jahr + 1} noch nicht amtlich)` : ''}.</p>
        <div className="je-istfelder">
          {istFelder.map(([feld, quelle, label]) => {
            const daten = ist?.[quelle]
            return <div key={feld}>
              <label>{label}<Zahl min={feld === 'kontostand' || feld === 'gewinnOhneEntscheidungen' || feld === 'ueberschussRuhigMonat' ? null : 0} label={label} wert={plan[feld] ?? 0} ändern={v => patch({ [feld]: v })} /></label>
              {quelle === 'gewinnBisher' && ist?.gewinnBisher.kanzlei && <small>
                Januar bis {new Date(jahr, ist.gewinnBisher.kanzlei.bisMonat - 1, 1).toLocaleDateString('de-DE', { month: 'long' })} laut Kanzlei: {euro(ist.gewinnBisher.kanzlei.ergebnis + ist.gewinnBisher.kanzlei.nichtAbziehbareGewst)} (Kontoauszug: {euro(ist.gewinnBisher.kanzlei.bankVergleich)})
              </small>}
              {quelle === 'gewinnBisher' && ist?.gewinnBisher.belegeMitZahlungsdatum != null && ohneZahlungsdatum != null && <small>
                Belegsicht zum Vergleich: {ist.gewinnBisher.belegeMitZahlungsdatum} Belege nach Zahlungsdatum, {ohneZahlungsdatum} ohne Zahlungsdatum nach Rechnungsdatum gezählt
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
    <p className="fakten">Grundlage: Kontostand {euro(s.kontostand)}, Gewinn bisher ohne die Entscheidungen {euro(s.gewinnOhneEntscheidungen)}, Vorauszahlungen {jahr} ESt {euro(s.vorauszahlungenEst)} und GewSt {euro(s.vorauszahlungenGewst)}, Hebesatz {s.hebesatz} %. Rücklage = Nachzahlung {jahr} + Puffer + weitere offene Steuern. Gewinn bisher ist keine Jahreshochrechnung; Einkommensteuer-Tarifstand {r.tarif.estStand}.</p>
  </div>
}

const styles = `
.jahresendrechner{--je-bg:var(--color-surface-raised);--je-surface:var(--color-surface);--je-border:var(--color-border);--je-border-strong:var(--color-border-strong);--je-text:var(--color-text-primary);--je-text2:var(--color-text-secondary);--je-muted:var(--color-text-muted);--je-grid:var(--color-border);--je-zero:var(--color-text-placeholder);--je-primary:var(--color-primary-500);--je-primary-l:var(--color-accent-text);--je-cta:var(--color-cta-bg);--je-cta-fg:var(--color-cta-fg);--je-track:var(--color-border-strong);--je-gespart:var(--jahresend-gespart);--je-verschoben:var(--jahresend-verschoben);--je-familie:var(--jahresend-familie);--je-risiko:var(--jahresend-risiko);--je-est:var(--jahresend-est);--je-soli:var(--jahresend-soli);container-type:inline-size;color:var(--je-text);min-width:0;font:13px/1.4 Inter,system-ui,sans-serif}
.jahresendrechner *{box-sizing:border-box;min-width:0}

.jahresendrechner .seg{display:inline-flex;border:1px solid var(--je-border-strong);border-radius:6px;overflow:hidden;flex:none}
.jahresendrechner .seg button{background:transparent;border:0;color:var(--je-text2);padding:5px 11px;font:inherit;cursor:pointer;white-space:nowrap}
.jahresendrechner .seg button[aria-selected=true],.jahresendrechner .seg button[aria-pressed=true]{background:var(--je-cta);color:var(--je-cta-fg)}
.jahresendrechner button:focus-visible,.jahresendrechner input:focus-visible{outline:2px solid var(--je-primary-l);outline-offset:1px}
main:has(> .jahresendrechner){overflow:visible}
.jahresendrechner .band{position:sticky;top:0;z-index:5;background:var(--je-bg);padding:6px 0 10px;border-bottom:1px solid var(--je-border)}
.jahresendrechner .bandgrid{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);gap:12px}
.jahresendrechner .flaeche{background:var(--je-surface);border:1px solid var(--je-border);border-radius:8px;padding:10px 12px}
.jahresendrechner .umschalter{display:inline-flex;border:1px solid var(--je-border-strong);border-radius:6px;overflow:hidden}
.jahresendrechner .umschalter button{background:transparent;font-size:11px;padding:3px 10px;color:var(--je-text2);border:0;cursor:pointer}
.jahresendrechner .umschalter button[aria-pressed=true]{background:var(--je-primary);color:var(--je-surface)}
.jahresendrechner .kopfzeile{display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:4px;flex-wrap:wrap}
.jahresendrechner .label{font-size:11px;text-transform:uppercase;letter-spacing:.08em;color:var(--je-muted)}
.jahresendrechner .leg{display:flex;flex-wrap:wrap;gap:10px;font-size:11px;color:var(--je-text2)}
.jahresendrechner .leg span{display:inline-flex;align-items:center;gap:5px}
.jahresendrechner .punkt{width:9px;height:9px;border-radius:2px;display:inline-block;flex:none}
.jahresendrechner .strich{width:14px;height:0;border-top:2px solid;display:inline-block}
.jahresendrechner svg text{fill:var(--je-muted);font-size:10px}
.jahresendrechner .chips{display:flex;flex-wrap:wrap;gap:6px;margin:4px 0 2px}
.jahresendrechner .chip{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--je-border-strong);border-radius:6px;background:transparent;color:var(--je-text2);font:inherit;font-size:11px;padding:3px 8px;cursor:pointer}
.jahresendrechner .chip[aria-pressed=false]{opacity:.5;border-style:dashed}
.jahresendrechner .chip::before{content:'';width:12px;height:12px;border:1px solid var(--je-border-strong);border-radius:3px;display:inline-block;flex:none}
.jahresendrechner .chip[aria-pressed=true]::before{background:var(--je-primary);border-color:var(--je-primary);box-shadow:inset 0 0 0 2px var(--je-surface)}
.jahresendrechner .cwrap{position:relative}
.jahresendrechner .cwrap svg{display:block;cursor:crosshair}
.jahresendrechner .tip{position:absolute;top:6px;z-index:3;background:var(--je-surface);border:1px solid var(--je-border-strong);border-radius:6px;padding:8px 10px;font-size:12px;min-width:240px;box-shadow:0 6px 18px color-mix(in srgb,var(--color-overlay-scrim) 62.5%,transparent);pointer-events:none}
.jahresendrechner .tip .tk{font-weight:600;margin-bottom:4px}
.jahresendrechner .tip .z{display:flex;justify-content:space-between;gap:14px;font-variant-numeric:tabular-nums}
.jahresendrechner .tip .tt{border-top:1px solid var(--je-border);margin-top:6px;padding-top:4px;color:var(--je-text2);font-size:11px}
.jahresendrechner .chinweis{font-size:11px;color:var(--je-muted);margin:2px 0 0}
.jahresendrechner .fluss-leg{display:flex;gap:14px;flex-wrap:wrap;font-size:11px;color:var(--je-muted);margin:2px 0 0}
.jahresendrechner .sub{text-transform:none;letter-spacing:0;margin-left:6px}
.jahresendrechner svg .wl{fill:var(--je-text2);font-size:10px}
.jahresendrechner svg .end{fill:var(--je-text);font-size:12px;font-weight:600}
.jahresendrechner svg .leer{fill:var(--je-muted);font-size:10px}
.jahresendrechner svg .flagge{fill:var(--je-risiko);font-size:10px;font-weight:600;paint-order:stroke;stroke:var(--je-surface);stroke-width:3px;stroke-linejoin:round}
.jahresendrechner .kpis{display:grid;grid-template-columns:1fr 1fr;gap:8px 14px}
.jahresendrechner .kpi .wert{font-size:19px;font-weight:600;font-variant-numeric:tabular-nums;line-height:1.2}
.jahresendrechner .kpi .neben{font-size:11px;color:var(--je-muted)}
.jahresendrechner .balken{display:flex;height:12px;border-radius:3px;overflow:hidden;margin:8px 0 4px}
.jahresendrechner .balken div{height:100%}
.jahresendrechner .bleg{display:flex;flex-wrap:wrap;gap:3px 10px;font-size:11px;color:var(--je-text2)}
.jahresendrechner .bleg b{font-weight:500;color:var(--je-text);font-variant-numeric:tabular-nums}
.jahresendrechner .warn{color:var(--je-risiko);font-size:12px;margin:4px 0 0}
.jahresendrechner .regler{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr);gap:12px;margin-top:8px}
.jahresendrechner .rz.pz{grid-template-columns:22px minmax(0,1fr) 72px 104px 60px auto 96px 14px;gap:6px;padding:0 4px}
.jahresendrechner .rz.pz.pflicht{border:1px solid var(--je-verschoben);border-radius:6px;margin:2px 0}
.jahresendrechner .rz.aus > :not(.pan):not(.px){opacity:.45}
.jahresendrechner input[type=checkbox]{accent-color:var(--je-primary);width:15px;height:15px;margin:0;cursor:pointer}
.jahresendrechner .pfl input[type=checkbox]{width:13px;height:13px}
.jahresendrechner .pz .seg button{padding:5px 8px}
.jahresendrechner .pz input[type=text]{width:100%;background:transparent;color:var(--je-text);border:1px solid transparent;border-radius:6px;padding:4px 6px;font:inherit}
.jahresendrechner .pz input[type=text]:hover,.jahresendrechner .pz input[type=text]:focus{border-color:var(--je-border-strong);background:var(--je-bg)}
.jahresendrechner select{appearance:none;-webkit-appearance:none;width:100%;background-color:var(--je-bg);background-image:linear-gradient(45deg,transparent 40%,var(--je-muted) 40%,var(--je-muted) 60%,transparent 60%),linear-gradient(135deg,transparent 40%,var(--je-muted) 40%,var(--je-muted) 60%,transparent 60%);background-size:5px 5px;background-position:right 17px center,right 12px center;background-repeat:no-repeat;color:var(--je-text);border:1px solid var(--je-border-strong);border-radius:6px;padding:4px 28px 4px 6px;font:inherit;cursor:pointer}
.jahresendrechner .pfl{display:inline-flex;align-items:center;gap:4px;font-size:11px;color:var(--je-text2);cursor:pointer}
.jahresendrechner .px{background:transparent;border:0;color:var(--je-muted);font-size:16px;line-height:1;cursor:pointer;padding:0}
.jahresendrechner .px:hover{color:var(--je-risiko)}
.jahresendrechner .pneu{display:flex;gap:10px;align-items:center;justify-content:space-between;padding:8px 0 2px;border-top:1px solid var(--je-border);font-size:11px;color:var(--je-muted)}
.jahresendrechner .neu-knopf{background:var(--je-cta);color:var(--je-cta-fg);border:0;border-radius:var(--radius-md);font:inherit;font-size:13px;font-weight:600;padding:6px 12px;cursor:pointer;white-space:nowrap}
.jahresendrechner .neu-knopf:hover{filter:brightness(1.08)}
.jahresendrechner .neu-knopf:disabled{opacity:.5;cursor:not-allowed}
.jahresendrechner .link{background:transparent;border:0;color:var(--je-primary-l);font:inherit;font-size:13px;cursor:pointer;padding:0}
.jahresendrechner .rz{display:grid;grid-template-columns:22px minmax(100px,1fr) minmax(60px,150px) 86px 112px;align-items:center;gap:8px;height:30px;border-top:1px solid var(--je-border)}
.jahresendrechner .kopfzeile + .rz{border-top:0}
.jahresendrechner .rz .n{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;cursor:help}
.jahresendrechner .rz .w{font-size:11px;color:var(--je-text2);text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
.jahresendrechner .rz .dots{display:flex;gap:2px}
.jahresendrechner .rz .voll{grid-column:3/5}
.jahresendrechner input[type=range]{-webkit-appearance:none;appearance:none;width:100%;height:22px;background:transparent;cursor:pointer;margin:0;touch-action:pan-y}
.jahresendrechner input[type=range]::-webkit-slider-runnable-track{height:4px;border-radius:2px;background:var(--je-track)}
.jahresendrechner input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:16px;height:16px;border-radius:50%;background:var(--je-primary);border:2px solid var(--je-surface);margin-top:-6px;cursor:grab}
.jahresendrechner input[type=range]:active::-webkit-slider-thumb{cursor:grabbing}
.jahresendrechner input[type=range]::-moz-range-track{height:4px;border-radius:2px;background:var(--je-track)}
.jahresendrechner input[type=range]::-moz-range-thumb{width:14px;height:14px;border-radius:50%;background:var(--je-primary);border:2px solid var(--je-surface)}
.jahresendrechner input[type=number]{width:100%;background:var(--je-bg);color:var(--je-text);border:1px solid var(--je-border-strong);border-radius:6px;padding:4px 6px;font:inherit;text-align:right;font-variant-numeric:tabular-nums}
.jahresendrechner .empf{margin-top:8px;background:color-mix(in srgb,var(--je-primary) 8%,var(--je-surface));border:1px solid var(--je-border-strong);border-top:2px solid var(--je-primary);border-radius:0;padding:10px 14px}
.jahresendrechner .empf-kopf{display:flex;gap:10px;align-items:center;flex-wrap:wrap;list-style:none}
.jahresendrechner .empf ul{margin:8px 0 6px;padding-left:0;list-style:none;color:var(--je-text2)}
.jahresendrechner .cta{background:var(--je-cta);color:var(--je-cta-fg);border:1px solid var(--je-primary);border-radius:6px;padding:4px 12px;font:inherit;cursor:pointer;margin-left:auto}
.jahresendrechner .fakten{font-size:11px;color:var(--je-muted);margin-top:10px}
.jahresendrechner .empf li{display:flex;align-items:baseline;gap:6px;margin:4px 0}
.jahresendrechner .dots{display:inline-flex;gap:2px;align-items:center;flex:none}
.jahresendrechner .tip .z b,.jahresendrechner .tip .z > span:last-child{white-space:nowrap}
.jahresendrechner .je-klein,.jahresendrechner small{font-size:11px;color:var(--je-muted)}
.jahresendrechner .grundlagen{margin-top:8px;background:var(--je-surface);border:1px solid var(--je-border);border-radius:8px;padding:10px 12px}
.jahresendrechner .grundlagen summary{cursor:pointer;font-weight:600}
.jahresendrechner .grundlagen p{margin:5px 0}
.jahresendrechner .je-istfelder{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:8px}
.jahresendrechner .je-istfelder label,.jahresendrechner .je-istfelder small{display:block}
.jahresendrechner .je-istfelder small{overflow-wrap:anywhere;margin:3px 0}
.jahresendrechner .je-istfelder button{font:inherit;font-size:11px;background:var(--je-bg);color:var(--je-text);border:1px solid var(--je-border-strong);border-radius:6px;padding:4px 6px;cursor:pointer}
.jahresendrechner button:disabled{opacity:.5;cursor:default}
.jahresendrechner select:focus-visible,.jahresendrechner summary:focus-visible,.jahresendrechner .n:focus-visible{outline:2px solid var(--je-primary-l);outline-offset:1px}
@container (max-width:960px){
.jahresendrechner .regler{grid-template-columns:1fr}
.jahresendrechner .band,.jahresendrechner .bandgrid{display:contents}
.jahresendrechner .chartfix{position:sticky;top:0;z-index:5;box-shadow:0 1px 3px color-mix(in srgb,var(--color-overlay-scrim) 20%,transparent)}
.jahresendrechner .band .flaeche:not(.chartfix){margin-top:10px}
.jahresendrechner .rz{grid-template-columns:22px minmax(0,1fr) 84px;height:auto;padding:6px 0;row-gap:4px}
.jahresendrechner .rz .n{grid-column:2/-1;white-space:normal}
.jahresendrechner .rz input[type=range]{grid-column:1/3}
.jahresendrechner .rz .voll{grid-column:1/-1}
.jahresendrechner .rz .w{grid-column:1/-1;text-align:left}
.jahresendrechner .rz.pz{display:flex;flex-wrap:wrap;align-items:center}
.jahresendrechner .pz .pname{flex:1 1 calc(100% - 60px)}
.jahresendrechner .pz .pbetrag{flex:0 0 90px}
.jahresendrechner .pz select{flex:1 1 120px;width:auto}
.jahresendrechner .pz .w{flex:1 1 100%}
.jahresendrechner .chips{flex-wrap:nowrap;overflow-x:auto;padding-bottom:2px}
.jahresendrechner .chip{flex:none}
.jahresendrechner .chinweis{display:none}
.jahresendrechner .je-istfelder{grid-template-columns:1fr}
}
`
