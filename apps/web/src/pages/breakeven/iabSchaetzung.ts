// Grobe IAB-Schaetzung (§ 7g EStG) - bewusst KEIN Steuerbescheid; im UI als Schaetzung markieren.
//   iab       = bis 50 % der geplanten Anschaffungskosten (heute abziehbar)
//   stundung  = Liquiditaet im laufenden Jahr = iab × Grenzsteuersatz (Steuer-Stundung, kein Geschenk)
//   sonderAfa = Sonderabschreibung § 7g Abs. 5, bis 40 % im Kaufjahr (Stand 2026, Wachstumschancengesetz)

export interface IabSchaetzung {
  iab: number
  stundung: number
  sonderAfa: number
}

export function iabSchaetzung(invest: number, grenzPct: number): IabSchaetzung {
  const i = Math.max(0, invest)
  const g = Math.max(0, grenzPct)
  const iab = Math.round(i * 0.5)
  const stundung = Math.round((iab * g) / 100)
  const sonderAfa = Math.round(i * 0.4)
  return { iab, stundung, sonderAfa }
}
