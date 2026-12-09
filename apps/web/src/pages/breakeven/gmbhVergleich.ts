// GmbH-vs-Einzelunternehmen-Vergleich fuer die aktuelle Position - NUR aus der getesteten Engine.
//   EU-Seite:   calcErtragSteuer (ESt + GewSt + §35-Anrechnung + Soli)
//   GmbH-Seite: calcGFEst (Personalsteuer auf das GF-Gehalt) + calcGmbH (Koerperschaftsebene auf den Rest)
// Annahme (Fachregel): GF-Gehalt = Lebensbedarf (Privatkosten) + ~2.000 €/Mon Puffer, gedeckelt auf den
// Jahresgewinn; der Rest wird thesauriert. KEINE eigene Steuerformel - nur Engine-Aufrufe + Differenzbildung.
// Naeherung wie im Finanzrechner (calcGFEst: ohne SV-Abzuege) -> im UI als Schaetzung markieren.

import { calcGFEst, calcGmbH } from '@/lib/tax/estimate2026'
import { calcErtragSteuer, type BreakEvenTaxParams } from '@/lib/breakeven/engine'
import type { Position } from './steuerTippsAdvice'

/** Pauschale Modellannahme für jährliche Verwaltungskosten; individuell prüfen. */
export const GMBH_VERWALTUNG_JAHR = 4000
/** Puffer ueber dem reinen Lebensbedarf, der ins GF-Gehalt geht (~2.000 €/Mon, Fachregel). */
export const GF_PUFFER_JAHR = 24000

export type GmbhVerdikt = 'lohnt' | 'grenzwertig' | 'lohnt-nicht'

export interface GmbhVergleich {
  gfGehalt: number
  eu: { steuer: number; privat: number }
  gmbh: { steuer: number; verwaltung: number; privat: number; aufbau: number }
  ersparnis: number // EU-Steuer − (GmbH-Steuer + Verwaltung); > 0 = GmbH guenstiger
  verdikt: GmbhVerdikt
}

export function gmbhVergleich(p: Position, params: BreakEvenTaxParams): GmbhVergleich {
  const gfGehalt = Math.min(p.privMon * 12 + GF_PUFFER_JAHR, Math.max(0, p.gewinnJahr))

  // Einzelunternehmen: voller Gewinn trifft die Progression.
  const eu = calcErtragSteuer(Math.max(0, p.gewinnJahr), params)

  // GmbH: GF-Gehalt persoenlich + Restgewinn auf Koerperschaftsebene.
  const gf = calcGFEst(gfGehalt, params.kiStSatz, params.soliOn, params.verheiratet)
  const gmbhProfit = Math.max(0, p.gewinnJahr - gfGehalt)
  const corp = calcGmbH(gmbhProfit, params.hebesatz)
  const gmbhSteuer = gf.total + corp.corpTax

  const ersparnis = eu.sum - gmbhSteuer - GMBH_VERWALTUNG_JAHR
  const verdikt: GmbhVerdikt = ersparnis > 1000 ? 'lohnt' : ersparnis >= -1000 ? 'grenzwertig' : 'lohnt-nicht'

  return {
    gfGehalt,
    eu: { steuer: eu.sum, privat: p.gewinnJahr - eu.sum },
    gmbh: {
      steuer: gmbhSteuer,
      verwaltung: GMBH_VERWALTUNG_JAHR,
      privat: gfGehalt - gf.total,
      aufbau: corp.remaining,
    },
    ersparnis,
    verdikt,
  }
}
