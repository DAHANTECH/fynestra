export type InvoiceCustomerKind = 'b2c' | 'b2b'

export interface CountryOption {
  code: string
  name: string
}

export interface InvoiceVatDecision {
  countryCode: string
  customerKind: InvoiceCustomerKind
  rate: number
  label: string
  hint: string
  invoiceNote: string
  basis: 'de-domestic' | 'eu-b2c-destination' | 'eu-b2b-reverse-charge' | 'third-country-export'
}

export const EU_COUNTRY_CODES = new Set([
  'AT', 'BE', 'BG', 'HR', 'CY', 'CZ', 'DK', 'EE', 'FI', 'FR', 'DE', 'GR', 'HU',
  'IE', 'IT', 'LV', 'LT', 'LU', 'MT', 'NL', 'PL', 'PT', 'RO', 'SK', 'SI', 'ES',
  'SE',
])

export const EU_STANDARD_VAT_RATES: Record<string, number> = {
  AT: 0.20,
  BE: 0.21,
  BG: 0.20,
  HR: 0.25,
  CY: 0.19,
  CZ: 0.21,
  DK: 0.25,
  EE: 0.24,
  FI: 0.255,
  FR: 0.20,
  DE: 0.19,
  GR: 0.24,
  HU: 0.27,
  IE: 0.23,
  IT: 0.22,
  LV: 0.21,
  LT: 0.21,
  LU: 0.17,
  MT: 0.18,
  NL: 0.21,
  PL: 0.23,
  PT: 0.23,
  RO: 0.19,
  SK: 0.23,
  SI: 0.22,
  ES: 0.21,
  SE: 0.25,
}

export const WORLD_COUNTRIES: CountryOption[] = [
  ['DE', 'Deutschland'], ['AT', 'Österreich'], ['CH', 'Schweiz'], ['NL', 'Niederlande'], ['BE', 'Belgien'],
  ['FR', 'Frankreich'], ['ES', 'Spanien'], ['IT', 'Italien'], ['PT', 'Portugal'], ['DK', 'Dänemark'],
  ['SE', 'Schweden'], ['FI', 'Finnland'], ['NO', 'Norwegen'], ['PL', 'Polen'], ['CZ', 'Tschechien'],
  ['SK', 'Slowakei'], ['SI', 'Slowenien'], ['HR', 'Kroatien'], ['HU', 'Ungarn'], ['RO', 'Rumänien'],
  ['BG', 'Bulgarien'], ['GR', 'Griechenland'], ['IE', 'Irland'], ['LU', 'Luxemburg'], ['MT', 'Malta'],
  ['CY', 'Zypern'], ['EE', 'Estland'], ['LV', 'Lettland'], ['LT', 'Litauen'], ['IS', 'Island'],
  ['LI', 'Liechtenstein'], ['GB', 'Vereinigtes Königreich'], ['US', 'Vereinigte Staaten'], ['CA', 'Kanada'],
  ['AU', 'Australien'], ['NZ', 'Neuseeland'], ['AE', 'Vereinigte Arabische Emirate'], ['AF', 'Afghanistan'],
  ['AL', 'Albanien'], ['DZ', 'Algerien'], ['AD', 'Andorra'], ['AO', 'Angola'], ['AG', 'Antigua und Barbuda'],
  ['AR', 'Argentinien'], ['AM', 'Armenien'], ['AZ', 'Aserbaidschan'], ['BS', 'Bahamas'], ['BH', 'Bahrain'],
  ['BD', 'Bangladesch'], ['BB', 'Barbados'], ['BY', 'Belarus'], ['BZ', 'Belize'], ['BJ', 'Benin'],
  ['BT', 'Bhutan'], ['BO', 'Bolivien'], ['BA', 'Bosnien und Herzegowina'], ['BW', 'Botswana'], ['BR', 'Brasilien'],
  ['BN', 'Brunei'], ['BF', 'Burkina Faso'], ['BI', 'Burundi'], ['KH', 'Kambodscha'], ['CM', 'Kamerun'],
  ['CV', 'Kap Verde'], ['CF', 'Zentralafrikanische Republik'], ['TD', 'Tschad'], ['CL', 'Chile'], ['CN', 'China'],
  ['CO', 'Kolumbien'], ['KM', 'Komoren'], ['CG', 'Kongo'], ['CD', 'Kongo, Demokratische Republik'], ['CR', 'Costa Rica'],
  ['CI', 'Côte d’Ivoire'], ['CU', 'Kuba'], ['DJ', 'Dschibuti'], ['DM', 'Dominica'], ['DO', 'Dominikanische Republik'],
  ['EC', 'Ecuador'], ['EG', 'Ägypten'], ['SV', 'El Salvador'], ['GQ', 'Äquatorialguinea'], ['ER', 'Eritrea'],
  ['SZ', 'Eswatini'], ['ET', 'Äthiopien'], ['FJ', 'Fidschi'], ['GA', 'Gabun'], ['GM', 'Gambia'],
  ['GE', 'Georgien'], ['GH', 'Ghana'], ['GD', 'Grenada'], ['GT', 'Guatemala'], ['GN', 'Guinea'],
  ['GW', 'Guinea-Bissau'], ['GY', 'Guyana'], ['HT', 'Haiti'], ['HN', 'Honduras'], ['IN', 'Indien'],
  ['ID', 'Indonesien'], ['IR', 'Iran'], ['IQ', 'Irak'], ['IL', 'Israel'], ['JM', 'Jamaika'],
  ['JP', 'Japan'], ['JO', 'Jordanien'], ['KZ', 'Kasachstan'], ['KE', 'Kenia'], ['KI', 'Kiribati'],
  ['KW', 'Kuwait'], ['KG', 'Kirgisistan'], ['LA', 'Laos'], ['LB', 'Libanon'], ['LS', 'Lesotho'],
  ['LR', 'Liberia'], ['LY', 'Libyen'], ['MG', 'Madagaskar'], ['MW', 'Malawi'], ['MY', 'Malaysia'],
  ['MV', 'Malediven'], ['ML', 'Mali'], ['MH', 'Marshallinseln'], ['MR', 'Mauretanien'], ['MU', 'Mauritius'],
  ['MX', 'Mexiko'], ['FM', 'Mikronesien'], ['MD', 'Moldau'], ['MC', 'Monaco'], ['MN', 'Mongolei'],
  ['ME', 'Montenegro'], ['MA', 'Marokko'], ['MZ', 'Mosambik'], ['MM', 'Myanmar'], ['NA', 'Namibia'],
  ['NR', 'Nauru'], ['NP', 'Nepal'], ['NI', 'Nicaragua'], ['NE', 'Niger'], ['NG', 'Nigeria'],
  ['KP', 'Nordkorea'], ['MK', 'Nordmazedonien'], ['OM', 'Oman'], ['PK', 'Pakistan'], ['PW', 'Palau'],
  ['PA', 'Panama'], ['PG', 'Papua-Neuguinea'], ['PY', 'Paraguay'], ['PE', 'Peru'], ['PH', 'Philippinen'],
  ['QA', 'Katar'], ['RW', 'Ruanda'], ['KN', 'St. Kitts und Nevis'], ['LC', 'St. Lucia'], ['VC', 'St. Vincent und die Grenadinen'],
  ['WS', 'Samoa'], ['SM', 'San Marino'], ['ST', 'São Tomé und Príncipe'], ['SA', 'Saudi-Arabien'], ['SN', 'Senegal'],
  ['RS', 'Serbien'], ['SC', 'Seychellen'], ['SL', 'Sierra Leone'], ['SG', 'Singapur'], ['SB', 'Salomonen'],
  ['SO', 'Somalia'], ['ZA', 'Südafrika'], ['KR', 'Südkorea'], ['SS', 'Südsudan'], ['LK', 'Sri Lanka'],
  ['SD', 'Sudan'], ['SR', 'Suriname'], ['SY', 'Syrien'], ['TW', 'Taiwan'], ['TJ', 'Tadschikistan'],
  ['TZ', 'Tansania'], ['TH', 'Thailand'], ['TL', 'Timor-Leste'], ['TG', 'Togo'], ['TO', 'Tonga'],
  ['TT', 'Trinidad und Tobago'], ['TN', 'Tunesien'], ['TR', 'Türkei'], ['TM', 'Turkmenistan'], ['TV', 'Tuvalu'],
  ['UG', 'Uganda'], ['UA', 'Ukraine'], ['UY', 'Uruguay'], ['UZ', 'Usbekistan'], ['VU', 'Vanuatu'],
  ['VA', 'Vatikanstadt'], ['VE', 'Venezuela'], ['VN', 'Vietnam'], ['YE', 'Jemen'], ['ZM', 'Sambia'],
  ['ZW', 'Simbabwe'],
].map(([code, name]) => ({ code, name }))

function countryLookupKey(value: string): string {
  return value
    .trim()
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/ß/g, 'ss')
    .replace(/[^a-z0-9]/gi, '')
    .toLowerCase()
}

const COUNTRY_CODE_LOOKUP = new Map<string, string>()

for (const country of WORLD_COUNTRIES) {
  COUNTRY_CODE_LOOKUP.set(country.code.toLowerCase(), country.code)
  COUNTRY_CODE_LOOKUP.set(countryLookupKey(country.name), country.code)
}

Object.entries({
  germany: 'DE',
  federalrepublicofgermany: 'DE',
  austria: 'AT',
  switzerland: 'CH',
  swiss: 'CH',
  netherlands: 'NL',
  holland: 'NL',
  belgium: 'BE',
  france: 'FR',
  spain: 'ES',
  italy: 'IT',
  portugal: 'PT',
  denmark: 'DK',
  sweden: 'SE',
  finland: 'FI',
  norway: 'NO',
  poland: 'PL',
  czechia: 'CZ',
  czechrepublic: 'CZ',
  slovakia: 'SK',
  slovenia: 'SI',
  croatia: 'HR',
  hungary: 'HU',
  romania: 'RO',
  bulgaria: 'BG',
  greece: 'GR',
  ireland: 'IE',
  luxembourg: 'LU',
  unitedkingdom: 'GB',
  uk: 'GB',
  greatbritain: 'GB',
  unitedstates: 'US',
  usa: 'US',
}).forEach(([alias, code]) => COUNTRY_CODE_LOOKUP.set(alias, code))

export function normalizeCountryCode(country: string | null | undefined): string {
  const value = (country || 'DE').trim()
  if (!value) return 'DE'
  const upper = value.toUpperCase()
  if (/^[A-Z]{2}$/.test(upper)) return upper
  return COUNTRY_CODE_LOOKUP.get(countryLookupKey(value)) ?? upper
}

export function invoiceCustomerKindFromVatId(vatId: string | null | undefined): InvoiceCustomerKind {
  return vatId?.trim() ? 'b2b' : 'b2c'
}

export function countryName(code: string): string {
  const normalized = normalizeCountryCode(code)
  return WORLD_COUNTRIES.find(country => country.code === normalized)?.name ?? normalized
}

export function formatVatRate(rate: number): string {
  const percent = Math.round(rate * 1000) / 10
  return Number.isInteger(percent) ? `${percent.toFixed(0)} %` : `${percent.toFixed(1).replace('.', ',')} %`
}

export function resolveInvoiceVat(
  countryCode: string | null | undefined,
  customerKind: InvoiceCustomerKind,
): InvoiceVatDecision {
  const code = normalizeCountryCode(countryCode)
  if (code === 'DE') {
    return {
      countryCode: code,
      customerKind,
      rate: 0.19,
      label: 'DE Inland · 19 %',
      hint: 'Deutschland: Regelsteuersatz 19 %, 7 % oder 0 % kann pro Position überschrieben werden.',
      invoiceNote: 'Steuerhinweis: Deutscher Inlandsvorgang, Umsatzsteuer nach deutschem UStG ausgewiesen.',
      basis: 'de-domestic',
    }
  }
  if (EU_COUNTRY_CODES.has(code)) {
    if (customerKind === 'b2b') {
      return {
        countryCode: code,
        customerKind,
        rate: 0,
        label: `EU B2B · Reverse Charge · ${countryName(code)}`,
        hint: 'EU B2B: 0 % vorbelegt. USt-IdNr. prüfen und Reverse-Charge-Hinweis auf die Rechnung setzen.',
        invoiceNote: 'Steuerhinweis: Innergemeinschaftliche B2B-Leistung/Lieferung mit Reverse-Charge; Steuerschuldnerschaft des Leistungsempfängers.',
        basis: 'eu-b2b-reverse-charge',
      }
    }
    const rate = EU_STANDARD_VAT_RATES[code] ?? 0.19
    return {
      countryCode: code,
      customerKind,
      rate,
      label: `EU B2C · Zielland ${formatVatRate(rate)}`,
      hint: 'EU B2C: Zielland-Regelsteuersatz vorbelegt. Prüfe OSS/Produktsatz bei Sonderfällen.',
      invoiceNote: `Steuerhinweis: EU-B2C-Umsatz nach Ziellandprinzip; angewendeter Standardsteuersatz ${formatVatRate(rate)} für ${countryName(code)}.`,
      basis: 'eu-b2c-destination',
    }
  }
  return {
    countryCode: code,
    customerKind,
    rate: 0,
    label: `Drittland Export · 0 % · ${countryName(code)}`,
    hint: 'Nicht-EU: 0 % vorbelegt. Ausfuhr-/Leistungsnachweis prüfen.',
    invoiceNote: 'Steuerhinweis: Drittlands-/Exportvorgang ohne deutschen Umsatzsteuerausweis; Nachweise aufbewahren.',
    basis: 'third-country-export',
  }
}

export function vatRateOptions(decision: InvoiceVatDecision): Array<{ value: number; label: string }> {
  const rates = new Map<number, string>([
    [decision.rate, `Auto: ${decision.label}`],
    [0.19, 'DE 19 %'],
    [0.07, 'DE 7 %'],
    [0, '0 % / steuerfrei'],
  ])
  return Array.from(rates.entries()).map(([value, label]) => ({ value, label }))
}

export function resolveProductInvoiceVatRate(productVatRate: number, decision: InvoiceVatDecision): number {
  return decision.basis === 'de-domestic' ? productVatRate : decision.rate
}

export function shouldReplaceAutomaticVatRate(lineRate: number, previousAutomaticRate: number): boolean {
  return Math.abs(lineRate - previousAutomaticRate) <= 0.0001
}

export function resolveVatRateForRegimeChange(
  lineRate: number,
  previousDecision: InvoiceVatDecision,
  nextDecision: InvoiceVatDecision,
  productVatRate?: number | null,
): number | null {
  if (typeof productVatRate === 'number') {
    const previousProductRate = resolveProductInvoiceVatRate(productVatRate, previousDecision)
    if (shouldReplaceAutomaticVatRate(lineRate, previousProductRate)) {
      return resolveProductInvoiceVatRate(productVatRate, nextDecision)
    }
  }
  return shouldReplaceAutomaticVatRate(lineRate, previousDecision.rate) ? nextDecision.rate : null
}
