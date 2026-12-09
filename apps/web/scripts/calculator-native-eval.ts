/**
 * calculator-native-eval.ts - vite-node-CLI für den nativen Differential-Beweis (B2 Slice 1 + 2).
 * Liest Inputs als JSON-Array von stdin (jeder mit `mode: 'eu' | 'gmbh'` und optional den
 * Umsatz-Sektion-Feldern umsatz/ausgaben/ustSatz/vstQuote), rechnet sie durch die GLEICHE
 * Anzeige-Projektion, die der native Kern-Rechner rendert (pages/calculator/kernView), und
 * schreibt die ANZEIGE-relevanten Werte als JSON nach stdout - exakt die Größen, die das
 * Isolat im DOM zeigt. Wird von zwei Harnessen genutzt:
 *   - verify-calculator-native-differential.py  (Ertragsteuer-Kern + USt-Auto-Schätzung)
 *   - verify-umsatz-native-differential.py       (Umsatz-Rechner-Pfad: Gewinn-Sync + USt)
 *
 *   npx vite-node scripts/calculator-native-eval.ts  < inputs.json  > native.json   (cwd=apps/web)
 */
import { kernResult, buildKernView, effectiveGewinn, effVstQuote, nettoUmsatz } from '../src/pages/calculator/kernView'
import { computeUmsatz } from '../src/lib/tax/estimate2026'
import { fmt } from '../src/pages/calculator/format'

function read(): Promise<string> {
  return new Promise((resolve) => {
    let buf = ''
    process.stdin.setEncoding('utf8')
    process.stdin.on('data', (c) => (buf += c))
    process.stdin.on('end', () => resolve(buf))
  })
}

const main = async () => {
  const inputs: Array<Record<string, unknown>> = JSON.parse(await read())
  const out = inputs.map((cfg) => {
    const rechtsform = cfg.mode === 'gmbh' ? 'gmbh' : 'eu'
    const input = {
      gewinn: Number(cfg.gewinn) || 0,
      hebesatz: Number(cfg.hebesatz) || 0,
      rechtsform: rechtsform as 'eu' | 'gmbh',
      gfGehalt: Number(cfg.gfGehalt) || 0,
      verheiratet: !!cfg.verheiratet,
      kinder: Number(cfg.kinder) || 0,
      kiStSatz: Number(cfg.kiStSatz) || 0,
      soliOn: !!cfg.soliOn,
      gewStOn: !!cfg.gewStOn,
      umsatz: Number(cfg.umsatz) || 0,
      ausgaben: Number(cfg.ausgaben) || 0,
      ustSatz: Number(cfg.ustSatz) || 19,
      vstQuote: cfg.vstQuote === undefined ? 100 : Number(cfg.vstQuote),
      bnMode: (cfg.bnMode === 'brutto' ? 'brutto' : 'netto') as 'netto' | 'brutto',
      ustManual: Number(cfg.ustManual) || 0,
    }
    const res = kernResult(input)
    const view = buildKernView(input) // gerenderte Anzeige-Sicht (hasResult-Gate + Headline-String)
    // Umsatz-Box-Rohwerte (computeUmsatz - dieselbe Quelle wie buildUmsatzView): fuer das
    // Umsatz-Differential gegen rlUmsatzResult. Im Brutto-Modus rechnet nettoUmsatz die USt heraus.
    const u = computeUmsatz({ umsatz: nettoUmsatz(input), ausgaben: input.ausgaben, ustSatz: input.ustSatz, vstQuote: effVstQuote(input.vstQuote) })
    const umsatzOut = {
      effGewinn: effectiveGewinn(input), // = rlGewinn nach rlAutoSync (max(0, round(umsatz-ausgaben)))
      ustMon: res.ust.mon, // = rlUst (USt-Ruecklage/Mon) + USt-Chip
      ustAuto: res.ust.auto,
      monatsRuecklage: res.monatsRuecklage, // = rlTotalMonthly (Gesamt-Ruecklage inkl. USt)
      hasResult: view.hasResult, // Anzeige-Gate: false -> KernRechner zeigt Platzhalter '-'
      ruecklageStr: view.ruecklageStr, // gerenderte Headline (Platzhalter ODER fmtM)
      nettoUmsatz: nettoUmsatz(input), // = rlUmsatzResult "Umsatz (netto)" (Brutto->Netto-Transform)
      boxGewinn: u.gewinn, // = rlUmsatzResult Gewinn (roh, kann negativ)
      boxUstKoll: u.ustKollektiert,
      boxVorsteuer: u.vorsteuer,
      boxUstNetto: u.ustNetto,
      viewZoneName: view.zoneName,
      viewZoneGrenzStr: view.zoneGrenzStr,
      viewZoneEffStr: view.effRateStr,
      viewKvGesMonStr: view.kvGesMonStr,
      viewKvGesJahrStr: view.kvGesJahrStr,
      viewKvBmgStr: view.kvBmgStr,
      viewStripZoneText: view.stripZoneText,
      viewStripKvText: view.stripKvText,
      viewCards: view.cards.map((card) => ({
        key: card.key,
        abbr: card.abbr,
        monStr: card.monStr,
        yearStr: card.yearStr,
        pctStr: card.pctStr,
      })),
    }
    if (res.mode === 'gmbh') {
      return {
        mode: 'gmbh',
        corpTax: res.corpTax,
        gfEstTotal: res.gfEst.total,
        gfNettoMonDisp: res.gfNettoMon, // bereits max(0, round(gfNetto/12))
        corpTaxStr: fmt(res.corpTax),
        ...umsatzOut,
      }
    }
    return {
      mode: 'eu',
      ertragSteuer: res.ertragSteuer,
      est: res.est,
      gewSt: res.gewSt,
      soli: res.soli,
      kiSt: res.kiSt,
      nettoMonDisp: res.nettoMon, // bereits max(0, round(nettoJahr/12))
      kvGesMonR: Math.round(res.kv.gesMon),
      kvGesJahr: res.kv.gesJahr,
      zoneGrenz: res.zone.grenz,
      zoneName: res.zone.name,
      ertragSteuerStr: fmt(res.ertragSteuer),
      ...umsatzOut,
    }
  })
  process.stdout.write(JSON.stringify(out))
}

main()
