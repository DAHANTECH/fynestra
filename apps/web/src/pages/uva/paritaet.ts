import type { GeneratorStatus, ParitaetAntwort, ParitaetStatus, Steuerfall, SteuerfallKennzahl } from '@/lib/api/ustvaParitaet'

export const GENERATOR_SPERRE = 'Eigener UStVA-Rechner: abweichend, gesperrt. Maßgeblich ist der Steuerpaket-Generator.'

export function eigenerRechnerGesperrt(status: {
  data?: GeneratorStatus; isError: boolean; isFetching: boolean
}): boolean {
  return status.isError || status.isFetching || status.data?.generator_eingerichtet !== false
}

export const paritaetStatustexte: Record<ParitaetStatus, string> = {
  gleich: 'gleich',
  abweichend: 'abweichend',
  nicht_geprueft: 'nicht geprüft',
  kein_soll: 'kein Sollwert',
  fehlt_im_generator: 'fehlt im Generator',
}

export function istMonatszeitraum(zeitraum: string): boolean {
  return /^\d{4}-(0[1-9]|1[0-2])$/.test(zeitraum)
}

export function passendeParitaet(antwort: ParitaetAntwort | undefined, zeitraum: string): ParitaetAntwort | undefined {
  return istMonatszeitraum(zeitraum) && antwort?.monat === zeitraum ? antwort : undefined
}

/** Betrag deutsch anzeigen, rein über den Text: Tausenderpunkt, Komma, mindestens zwei
 * Nachkommastellen bei Beträgen mit Nachkommateil. Nie runden oder kürzen (Datenwahrheit). */
export function kennzahlAnzeige(wert: string | null): string {
  if (wert === null) return '–'
  const treffer = /^(-?)(\d+)(?:\.(\d+))?$/.exec(wert)
  if (!treffer) return wert
  const [, vorzeichen, ganz, bruch] = treffer
  const gruppiert = ganz.replace(/\B(?=(\d{3})+(?!\d))/g, '.')
  return vorzeichen + gruppiert + (bruch === undefined ? '' : ',' + bruch.padEnd(2, '0'))
}

export const paritaetStatusfarbe: Record<ParitaetStatus, string> = {
  gleich: 'var(--color-success)',
  abweichend: 'var(--color-danger)',
  fehlt_im_generator: 'var(--color-danger)',
  nicht_geprueft: 'var(--color-text-muted)',
  kein_soll: 'var(--color-text-muted)',
}


const steuerfallReihenfolge: SteuerfallKennzahl[] = ['81', '86', '41', '43', 'AT', 'OSS', 'unklar', 'ohne_satz', 'unbekannt']
const steuerfallLabels: Record<SteuerfallKennzahl, string> = {
  '81': 'Inland 19 %', '86': 'Inland 7 %', '41': 'innergem. Lieferung', '43': 'Ausfuhr',
  AT: 'AT-UVA', OSS: 'OSS', unklar: 'Satz unklar', ohne_satz: 'ohne Steuersatz', unbekannt: 'Land unbekannt',
}

export function steuerfallLabel(kz: SteuerfallKennzahl): string {
  return steuerfallLabels[kz]
}

/** Beliebig viele Nachkommastellen erhalten, auch bei negativen Beträgen. */
function dezimalAddition(a: string, b: string): string {
  const stellen = Math.max(a.split('.')[1]?.length ?? 0, b.split('.')[1]?.length ?? 0)
  const ganzzahl = (wert: string) => {
    const [ganz, bruch = ''] = wert.split('.')
    return BigInt(ganz + bruch.padEnd(stellen, '0'))
  }
  const summe = ganzzahl(a) + ganzzahl(b)
  const ziffern = (summe < 0n ? -summe : summe).toString().padStart(stellen + 1, '0')
  return (summe < 0n ? '-' : '') + (stellen ? ziffern.slice(0, -stellen) + '.' + ziffern.slice(-stellen) : ziffern)
}

export function steuerfallGruppen(faelle: readonly Steuerfall[]) {
  return steuerfallReihenfolge.flatMap(kz => {
    const gruppe = faelle.filter(fall => fall.kz === kz).sort((a, b) => a.bestellung.localeCompare(b.bestellung, 'de'))
    if (!gruppe.length) return []
    const betrag = ['AT', 'OSS', 'unbekannt'].includes(kz) ? 'brutto' : 'netto'
    const summe = gruppe.reduce<string | null>((summe, fall) =>
      summe === null || fall[betrag] === null ? null : dezimalAddition(summe, fall[betrag]), '0')
    return [{ kz, anzahl: gruppe.length, summe, faelle: gruppe }]
  })
}

export function steuerfallPasstZurKennzahl(
  kz: SteuerfallKennzahl, summe: string | null, kennzahlen: ParitaetAntwort['kennzahlen'],
): boolean | null {
  if (!['81', '86', '41', '43'].includes(kz)) return null
  const ist = kennzahlen.find(zeile => zeile.kz === kz)?.ist
  if (summe === null || ist == null) return false
  // Nur die Gruppensumme abschneiden; ein nicht ganzzahliges Ist darf nicht gleich werden.
  const treffer = /^([+-]?)(\d+)(?:\.(\d+))?(?:[eE]([+-]?\d+))?$/.exec(ist)
  if (!treffer) return false
  const [, vorzeichen, ganz, bruch = '', exponent = '0'] = treffer
  const stellen = BigInt(bruch.length) - BigInt(exponent)
  // Absurde Exponenten nicht ausrechnen (BigInt-Grenze, Rechenzeit im Render).
  if (stellen > 1000n || stellen < -1000n) return false
  const wert = BigInt(vorzeichen + ganz + bruch)
  const abgeschnitten = BigInt(summe.split('.')[0])
  return stellen >= 0n
    ? abgeschnitten * 10n ** stellen === wert
    : abgeschnitten === wert * 10n ** -stellen
}
