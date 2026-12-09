/** Ausschließlich erfundene Beispieldaten für die Erstbefüllung und Referenzansicht. */
export type CostCtrl = 'pflicht' | 'delivery' | 'revenue' | 'nice'

/** Eine Roh-Definition aus FIRM_VAL: [name, kat, m24, m25, m26, active, ctrl]. */
export interface FirmDef {
  name: string
  cat: string
  m24: number
  m25: number
  m26: number
  active: boolean
  ctrl: CostCtrl
}

/** Monats-Matrix je Anbieter: m25 = [Jan..Dez] (12), m26 = [Jan..Jun] (6). */
export interface FirmMonthly {
  m25: number[]
  m26: number[]
}

export const MON = ['Jan', 'Feb', 'Mär', 'Apr', 'Mai', 'Jun', 'Jul', 'Aug', 'Sep', 'Okt', 'Nov', 'Dez']

export const FIRM_VAL: FirmDef[] = [
  { name: 'Beispiel Entwicklung 01', cat: 'Entwicklung', m24: 600, m25: 750, m26: 900, active: true, ctrl: 'delivery' },
  { name: 'Beispiel Buchhaltung 02', cat: 'Buchhaltung', m24: 120, m25: 180, m26: 240, active: true, ctrl: 'pflicht' },
  { name: 'Beispiel KI 03', cat: 'KI', m24: 14, m25: 19, m26: 24, active: true, ctrl: 'revenue' },
  { name: 'Beispiel Cloud 04', cat: 'Cloud', m24: 16, m25: 21, m26: 26, active: true, ctrl: 'nice' },
  { name: 'Beispiel CRM 05', cat: 'CRM', m24: 18, m25: 23, m26: 28, active: true, ctrl: 'revenue' },
  { name: 'Beispiel KI 06', cat: 'KI', m24: 20, m25: 25, m26: 30, active: true, ctrl: 'revenue' },
  { name: 'Beispiel Buchhaltung 07', cat: 'Buchhaltung', m24: 22, m25: 27, m26: 32, active: true, ctrl: 'pflicht' },
  { name: 'Beispiel Telco 08', cat: 'Telco', m24: 24, m25: 29, m26: 34, active: true, ctrl: 'pflicht' },
  { name: 'Beispiel Telco 09', cat: 'Telco', m24: 26, m25: 31, m26: 36, active: true, ctrl: 'pflicht' },
  { name: 'Beispiel KI 10', cat: 'KI', m24: 28, m25: 33, m26: 38, active: true, ctrl: 'nice' },
  { name: 'Beispiel KI 11', cat: 'KI', m24: 30, m25: 35, m26: 40, active: false, ctrl: 'nice' },
  { name: 'Beispiel KI 12', cat: 'KI', m24: 32, m25: 37, m26: 42, active: false, ctrl: 'nice' },
  { name: 'Beispiel CRM 13', cat: 'CRM', m24: 34, m25: 39, m26: 44, active: false, ctrl: 'nice' },
  { name: 'Beispiel Web 14', cat: 'Web', m24: 36, m25: 41, m26: 46, active: true, ctrl: 'revenue' },
  { name: 'Beispiel Web 15', cat: 'Web', m24: 38, m25: 43, m26: 48, active: true, ctrl: 'revenue' },
  { name: 'Beispiel CRM 16', cat: 'CRM', m24: 40, m25: 45, m26: 50, active: true, ctrl: 'revenue' },
  { name: 'Beispiel Web 17', cat: 'Web', m24: 42, m25: 47, m26: 52, active: true, ctrl: 'revenue' },
  { name: 'Beispiel Buchhaltung 18', cat: 'Buchhaltung', m24: 44, m25: 49, m26: 54, active: true, ctrl: 'pflicht' },
  { name: 'Beispiel KI 19', cat: 'KI', m24: 46, m25: 51, m26: 56, active: true, ctrl: 'revenue' },
  { name: 'Beispiel Tool 20', cat: 'Tool', m24: 48, m25: 53, m26: 58, active: true, ctrl: 'pflicht' },
  { name: 'Beispiel Web 21', cat: 'Web', m24: 50, m25: 55, m26: 60, active: true, ctrl: 'revenue' },
  { name: 'Beispiel CRM 22', cat: 'CRM', m24: 52, m25: 57, m26: 62, active: true, ctrl: 'revenue' },
  { name: 'Beispiel Web 23', cat: 'Web', m24: 54, m25: 59, m26: 64, active: true, ctrl: 'pflicht' },
  { name: 'Beispiel Web 24', cat: 'Web', m24: 56, m25: 61, m26: 66, active: true, ctrl: 'revenue' },
  { name: 'Beispiel CRM 25', cat: 'CRM', m24: 58, m25: 63, m26: 68, active: true, ctrl: 'revenue' },
  { name: 'Beispiel Cloud 26', cat: 'Cloud', m24: 60, m25: 65, m26: 70, active: false, ctrl: 'nice' },
  { name: 'Beispiel Web 27', cat: 'Web', m24: 62, m25: 67, m26: 72, active: false, ctrl: 'nice' },
  { name: 'Beispiel Cloud 28', cat: 'Cloud', m24: 64, m25: 69, m26: 74, active: true, ctrl: 'nice' },
  { name: 'Beispiel CRM 29', cat: 'CRM', m24: 66, m25: 71, m26: 76, active: true, ctrl: 'nice' },
  { name: 'Beispiel KI 30', cat: 'KI', m24: 68, m25: 73, m26: 78, active: true, ctrl: 'nice' },
  { name: 'Beispiel KI 31', cat: 'KI', m24: 70, m25: 75, m26: 80, active: true, ctrl: 'revenue' },
  { name: 'Beispiel CRM 32', cat: 'CRM', m24: 72, m25: 77, m26: 82, active: true, ctrl: 'revenue' },
  { name: 'Beispiel Tool 33', cat: 'Tool', m24: 74, m25: 79, m26: 84, active: true, ctrl: 'nice' },
  { name: 'Beispiel Web 34', cat: 'Web', m24: 76, m25: 81, m26: 86, active: true, ctrl: 'revenue' },
  { name: 'Beispiel Web 35', cat: 'Web', m24: 78, m25: 83, m26: 88, active: false, ctrl: 'nice' },
  { name: 'Beispiel KI 36', cat: 'KI', m24: 80, m25: 85, m26: 90, active: false, ctrl: 'nice' },
  { name: 'Beispiel CRM 37', cat: 'CRM', m24: 82, m25: 87, m26: 92, active: true, ctrl: 'nice' },
  { name: 'Beispiel Buchhaltung 38', cat: 'Buchhaltung', m24: 84, m25: 89, m26: 94, active: true, ctrl: 'pflicht' },
  { name: 'Beispiel Cloud 39', cat: 'Cloud', m24: 86, m25: 91, m26: 96, active: true, ctrl: 'nice' },
  { name: 'Beispiel KI 40', cat: 'KI', m24: 88, m25: 93, m26: 98, active: true, ctrl: 'revenue' },
  { name: 'Beispiel KI 41', cat: 'KI', m24: 90, m25: 95, m26: 100, active: true, ctrl: 'nice' },
  { name: 'Beispiel Web 42', cat: 'Web', m24: 92, m25: 97, m26: 102, active: true, ctrl: 'revenue' },
  { name: 'Beispiel KI 43', cat: 'KI', m24: 94, m25: 99, m26: 104, active: false, ctrl: 'nice' },
  { name: 'Beispiel CRM 44', cat: 'CRM', m24: 96, m25: 101, m26: 106, active: false, ctrl: 'nice' },
  { name: 'Beispiel Web 45', cat: 'Web', m24: 98, m25: 103, m26: 108, active: false, ctrl: 'nice' },
  { name: 'Beispiel CRM 46', cat: 'CRM', m24: 100, m25: 105, m26: 110, active: true, ctrl: 'nice' },
  { name: 'Beispiel Reisekosten 47', cat: 'Reisekosten', m24: 102, m25: 107, m26: 112, active: true, ctrl: 'pflicht' },
  { name: 'Beispiel KI 48', cat: 'KI', m24: 104, m25: 109, m26: 114, active: true, ctrl: 'revenue' },
]

export const PRIV_SEED: Array<[string, number]> = [
  ['Miete / Wohnen', 850],
  ['Lebensmittel', 320],
  ['Auto - Versicherung', 65],
  ['Auto - Kfz-Steuer', 18],
  ['Auto - Tank / Sprit', 110],
  ['Internet', 35],
  ['Strom', 55],
  ['Haftpflicht', 7],
  ['Freizeit', 90],
]

export const FIRM_LAST: Record<string, string> = {
  'Beispiel Entwicklung 01': '2026-06-01',
  'Beispiel Buchhaltung 02': '2026-06-01',
  'Beispiel KI 03': '2026-06-01',
  'Beispiel Cloud 04': '2026-06-01',
  'Beispiel CRM 05': '2026-06-01',
  'Beispiel KI 06': '2026-06-01',
  'Beispiel Buchhaltung 07': '2026-06-01',
  'Beispiel Telco 08': '2026-06-01',
  'Beispiel Telco 09': '2026-06-01',
  'Beispiel KI 10': '2026-06-01',
  'Beispiel KI 11': '2026-06-01',
  'Beispiel KI 12': '2026-06-01',
  'Beispiel CRM 13': '2026-06-01',
  'Beispiel Web 14': '2026-06-01',
  'Beispiel Web 15': '2026-06-01',
  'Beispiel CRM 16': '2026-06-01',
  'Beispiel Web 17': '2026-06-01',
  'Beispiel Buchhaltung 18': '2026-06-01',
  'Beispiel KI 19': '2026-06-01',
  'Beispiel Tool 20': '2026-06-01',
  'Beispiel Web 21': '2026-06-01',
  'Beispiel CRM 22': '2026-06-01',
  'Beispiel Web 23': '2026-06-01',
  'Beispiel Web 24': '2026-06-01',
  'Beispiel CRM 25': '2026-06-01',
  'Beispiel Cloud 26': '2026-06-01',
  'Beispiel Web 27': '2026-06-01',
  'Beispiel Cloud 28': '2026-06-01',
  'Beispiel CRM 29': '2026-06-01',
  'Beispiel KI 30': '2026-06-01',
  'Beispiel KI 31': '2026-06-01',
  'Beispiel CRM 32': '2026-06-01',
  'Beispiel Tool 33': '2026-06-01',
  'Beispiel Web 34': '2026-06-01',
  'Beispiel Web 35': '2026-06-01',
  'Beispiel KI 36': '2026-06-01',
  'Beispiel CRM 37': '2026-06-01',
  'Beispiel Buchhaltung 38': '2026-06-01',
  'Beispiel Cloud 39': '2026-06-01',
  'Beispiel KI 40': '2026-06-01',
  'Beispiel KI 41': '2026-06-01',
  'Beispiel Web 42': '2026-06-01',
  'Beispiel KI 43': '2026-06-01',
  'Beispiel CRM 44': '2026-06-01',
  'Beispiel Web 45': '2026-06-01',
  'Beispiel CRM 46': '2026-06-01',
  'Beispiel Reisekosten 47': '2026-06-01',
  'Beispiel KI 48': '2026-06-01',
}

export const PRIV_LAST: Record<string, string> = {
  'Auto - Versicherung': '2026-05-01',
  'Auto - Kfz-Steuer': '2026-02-01',
}

export const FIRM_MONTHLY: Record<string, FirmMonthly> = {
  'Beispiel Entwicklung 01': { m25: [600, 700, 1600, 500, 700, 600, 800, 550, 750, 650, 850, 900], m26: [600, 700, 1600, 500, 700, 600] },
  'Beispiel Buchhaltung 02': { m25: [22, 22, 22, 22, 22, 22, 22, 22, 22, 22, 22, 22], m26: [22, 22, 22, 22, 22, 22] },
  'Beispiel KI 03': { m25: [40, 40, 40, 40, 40, 40, 40, 40, 40, 40, 40, 40], m26: [100, 100, 100, 100, 100, 300] },
  'Beispiel Cloud 04': { m25: [26, 26, 26, 26, 26, 26, 26, 26, 26, 26, 26, 26], m26: [26, 26, 26, 26, 26, 26] },
  'Beispiel CRM 05': { m25: [0, 120, 120, 120, 120, 120, 120, 120, 120, 120, 120, 120], m26: [120, 120, 120, 120, 120, 0] },
  'Beispiel KI 06': { m25: [30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30, 30], m26: [40, 40, 40, 40, 100, 0] },
  'Beispiel Buchhaltung 07': { m25: [32, 32, 32, 32, 32, 32, 32, 32, 32, 32, 32, 32], m26: [32, 32, 32, 32, 32, 32] },
  'Beispiel Telco 08': { m25: [34, 34, 34, 34, 34, 34, 34, 34, 34, 34, 34, 34], m26: [20, 20, 20, 20, 35, 0] },
  'Beispiel Telco 09': { m25: [36, 36, 36, 36, 36, 36, 36, 36, 36, 36, 36, 36], m26: [36, 36, 36, 36, 36, 36] },
  'Beispiel KI 10': { m25: [38, 38, 38, 38, 38, 38, 38, 38, 38, 38, 38, 38], m26: [50, 50, 50, 50, 50, 90] },
  'Beispiel KI 11': { m25: [40, 40, 40, 40, 40, 40, 40, 40, 40, 40, 40, 40], m26: [40, 40, 40, 40, 40, 40] },
  'Beispiel KI 12': { m25: [42, 42, 42, 42, 42, 42, 42, 42, 42, 42, 42, 42], m26: [42, 42, 42, 42, 42, 42] },
  'Beispiel Web 14': { m25: [46, 46, 46, 46, 46, 46, 46, 46, 46, 46, 46, 46], m26: [46, 46, 46, 46, 46, 46] },
  'Beispiel Web 15': { m25: [90, 0, 0, 90, 0, 0, 90, 0, 0, 0, 0, 0], m26: [90, 0, 0, 0, 0, 0] },
  'Beispiel CRM 16': { m25: [50, 50, 50, 50, 50, 50, 50, 50, 50, 50, 50, 50], m26: [50, 50, 50, 50, 50, 50] },
  'Beispiel Web 17': { m25: [52, 52, 52, 52, 52, 52, 52, 52, 52, 52, 52, 52], m26: [52, 52, 52, 52, 52, 52] },
  'Beispiel Buchhaltung 18': { m25: [54, 54, 54, 54, 54, 54, 54, 54, 54, 54, 54, 54], m26: [54, 54, 54, 54, 54, 54] },
  'Beispiel KI 19': { m25: [56, 56, 56, 56, 56, 56, 56, 56, 56, 56, 56, 56], m26: [56, 56, 56, 56, 56, 56] },
  'Beispiel Tool 20': { m25: [58, 58, 58, 58, 58, 58, 58, 58, 58, 58, 58, 58], m26: [58, 58, 58, 58, 58, 58] },
  'Beispiel Web 21': { m25: [60, 60, 60, 60, 60, 60, 60, 60, 60, 60, 60, 60], m26: [60, 60, 60, 60, 60, 60] },
  'Beispiel CRM 22': { m25: [62, 62, 62, 62, 62, 62, 62, 62, 62, 62, 62, 62], m26: [62, 62, 62, 62, 62, 62] },
  'Beispiel Web 23': { m25: [64, 64, 64, 64, 64, 64, 64, 64, 64, 64, 64, 64], m26: [64, 64, 64, 64, 64, 64] },
  'Beispiel Web 24': { m25: [240, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0], m26: [240, 0, 0, 0, 0, 0] },
  'Beispiel CRM 25': { m25: [0, 0, 0, 30, 30, 30, 30, 30, 30, 30, 30, 30], m26: [30, 30, 30, 30, 30, 30] },
  'Beispiel Cloud 26': { m25: [70, 70, 70, 70, 70, 70, 70, 70, 70, 70, 70, 70], m26: [70, 70, 70, 70, 70, 70] },
  'Beispiel Web 27': { m25: [72, 72, 72, 72, 72, 72, 72, 72, 72, 72, 72, 72], m26: [72, 72, 72, 72, 72, 72] },
  'Beispiel Cloud 28': { m25: [74, 74, 74, 74, 74, 74, 74, 74, 74, 74, 74, 74], m26: [74, 74, 74, 74, 74, 74] },
  'Beispiel CRM 29': { m25: [76, 76, 76, 76, 76, 76, 76, 76, 76, 76, 76, 76], m26: [76, 76, 76, 76, 76, 76] },
  'Beispiel KI 30': { m25: [78, 78, 78, 78, 78, 78, 78, 78, 78, 78, 78, 78], m26: [78, 78, 78, 78, 78, 78] },
  'Beispiel KI 31': { m25: [80, 80, 80, 80, 80, 80, 80, 80, 80, 80, 80, 80], m26: [80, 80, 80, 80, 80, 80] },
  'Beispiel CRM 32': { m25: [82, 82, 82, 82, 82, 82, 82, 82, 82, 82, 82, 82], m26: [82, 82, 82, 82, 82, 82] },
  'Beispiel Tool 33': { m25: [84, 84, 84, 84, 84, 84, 84, 84, 84, 84, 84, 84], m26: [84, 84, 84, 84, 84, 84] },
  'Beispiel Web 34': { m25: [86, 86, 86, 86, 86, 86, 86, 86, 86, 86, 86, 86], m26: [86, 86, 86, 86, 86, 86] },
  'Beispiel Web 35': { m25: [88, 88, 88, 88, 88, 88, 88, 88, 88, 88, 88, 88], m26: [88, 88, 88, 88, 88, 88] },
  'Beispiel KI 36': { m25: [90, 90, 90, 90, 90, 90, 90, 90, 90, 90, 90, 90], m26: [90, 90, 90, 90, 90, 90] },
  'Beispiel CRM 37': { m25: [92, 92, 92, 92, 92, 92, 92, 92, 92, 92, 92, 92], m26: [92, 92, 92, 92, 92, 92] },
  'Beispiel Buchhaltung 38': { m25: [94, 94, 94, 94, 94, 94, 94, 94, 94, 94, 94, 94], m26: [94, 94, 94, 94, 94, 94] },
  'Beispiel Cloud 39': { m25: [96, 96, 96, 96, 96, 96, 96, 96, 96, 96, 96, 96], m26: [96, 96, 96, 96, 96, 96] },
  'Beispiel KI 40': { m25: [98, 98, 98, 98, 98, 98, 98, 98, 98, 98, 98, 98], m26: [0, 0, 0, 0, 0, 80] },
  'Beispiel Web 42': { m25: [102, 102, 102, 102, 102, 102, 102, 102, 102, 102, 102, 102], m26: [102, 102, 102, 102, 102, 102] },
  'Beispiel KI 43': { m25: [104, 104, 104, 104, 104, 104, 104, 104, 104, 104, 104, 104], m26: [104, 104, 104, 104, 104, 104] },
  'Beispiel Web 45': { m25: [45, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0], m26: [0, 0, 0, 0, 0, 0] },
  'Beispiel CRM 46': { m25: [110, 110, 110, 110, 110, 110, 110, 110, 110, 110, 110, 110], m26: [110, 110, 110, 110, 110, 110] },
}

export const FIRM_VST: Record<string, boolean> = {
  'Beispiel Buchhaltung 02': true,
  'Beispiel Telco 08': true,
  'Beispiel Buchhaltung 18': true,
  'Beispiel Tool 20': true,
  'Beispiel Web 23': true,
  'Beispiel Buchhaltung 38': true,
}

export const FIRM_BUDGET: Record<string, boolean> = {
  'Beispiel KI 03': true,
  'Beispiel KI 06': true,
  'Beispiel KI 40': true,
}

export const FIRM_INFO: Record<string, string> = {
  'Beispiel Entwicklung 01': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Buchhaltung 02': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel KI 03': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Cloud 04': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel CRM 05': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel KI 06': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Buchhaltung 07': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Telco 08': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Telco 09': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel KI 10': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel KI 11': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel KI 12': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel CRM 13': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Web 14': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Web 15': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel CRM 16': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Web 17': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Buchhaltung 18': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel KI 19': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Tool 20': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Web 21': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel CRM 22': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Web 23': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Web 24': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel CRM 25': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Cloud 26': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Web 27': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Cloud 28': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel CRM 29': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel KI 30': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel KI 31': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel CRM 32': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Tool 33': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Web 34': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Web 35': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel KI 36': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel CRM 37': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Buchhaltung 38': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Cloud 39': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel KI 40': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel KI 41': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Web 42': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel KI 43': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel CRM 44': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Web 45': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel CRM 46': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel Reisekosten 47': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
  'Beispiel KI 48': 'Erfundener Beispielposten. Beträge und Verlauf dienen nur zur Veranschaulichung.',
}

/** Seed-Objekt je Firmenposten. */
export interface FirmSeed {
  name: string
  cat: string
  m24: number
  m25: number
  m26: number
  active: boolean
  last: string
  once: boolean
  mkey: string
  vst: boolean
  ctrl: CostCtrl
}

/** Default-Firmenliste (Seed). */
export function defFirm(): FirmSeed[] {
  return FIRM_VAL.map((x) => ({
    name: x.name, cat: x.cat, m24: x.m24, m25: x.m25, m26: x.m26,
    active: x.active, last: FIRM_LAST[x.name] || '', once: false,
    mkey: x.name, vst: FIRM_VST[x.name] === true, ctrl: x.ctrl,
  }))
}

export interface PrivSeed {
  name: string
  amt: number
  active: boolean
  last: string
}

/** Default-Privatliste (Seed). */
export function defPriv(): PrivSeed[] {
  return PRIV_SEED.map((x) => ({ name: x[0], amt: x[1], active: true, last: PRIV_LAST[x[0]] || '' }))
}
