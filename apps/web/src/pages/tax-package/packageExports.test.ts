import { describe, expect, it } from 'vitest'
import {
  aggregateVorsteuerKontierungsbedarfByVendor,
  buildAtLedgerCsv,
  buildOssSummaryCsv,
  buildTaxPackageAdvisorEmailText,
  buildTaxPackageBundlePlanCsv,
  buildTaxPackageDescriptionText,
  buildTaxPackageManifestCsv,
  buildVorsteuerKontierungsentscheidungen,
  buildVorsteuerKontierungsentscheidungCsv,
  buildVorsteuerKontierungsbedarfCsv,
  buildYearWorkspaceManifestCsv,
  canExportVorsteuerKontierungsentscheidung,
  canExportVorsteuerKontierungsbedarf,
  canExportAtLedger,
  canExportOssSummary,
  canExportYearWorkspace,
  ossSummaryFilenameForPeriod,
  summarizeBeleglisteWorkItems,
  summarizeVorsteuerKontierung,
  taxPackageAdvisorEmailFilename,
  taxPackageManifestFilename,
  taxPackageBundlePlanFilename,
  taxPackageDescriptionFilename,
  mappingStatusLabel,
  vorsteuerKontierungsentscheidungFilename,
  vorsteuerKontierungsbedarfFilename,
} from './packageExports'
import type {
  BelegItem,
  BeleglisteResponse,
  TaxClassificationResponse,
  VatLedgerView,
  VorsteuerBelegItem,
  VorsteuerBeleglisteResponse,
} from '@/lib/api/taxReport'

const baseData = (over: Partial<TaxClassificationResponse> = {}): TaxClassificationResponse => ({
  period: { scoped: true, year: 2026, quarter: 2, month: null, von: '2026-04-01', bis: '2026-07-01' },
  total: 3,
  classified: 3,
  unclassified: 0,
  cancelled: 0,
  coverage_pct: 100,
  by_treatment: [],
  by_open_reason: [],
  vorsteuer: {
    inland: { count: 0, vst_sum: 0 },
    reverse_charge_13b: { count: 0, vst_sum: 0 },
    review_auslands_ust: { count: 0, ust_sum: 0 },
    kz66_total: 0,
  },
  ustva: {
    ausgang: [],
    oss: { count: 0, bemessung: 0, ust_bestimmungsland: 0, kz: '45' },
    summen: {
      ausgangs_ust: 0,
      vorsteuer_kz66: 0,
      igerwerb_vorsteuer_kz61: 0,
      vorsteuer_total: 0,
      zahllast: 0,
    },
  },
  ausgang_luecke: {
    regime_grenze: '2021-01-01',
    historisch: { count: 0, netto: 0 },
    aktuell: {
      count: 0,
      netto: 0,
      ust: 0,
      by_muster: [],
      betrag_unbekannt: { count: 0, brutto: 0 },
    },
  },
  ...over,
})

function beleg(
  id: string,
  status: BelegItem['status'],
  ledger_jurisdiction: string | null,
): BelegItem {
  return {
    id,
    date: '2026-04-12',
    invoice_number: id,
    customer_name: 'Testkunde',
    customer_land: ledger_jurisdiction === 'AT' ? 'AT' : 'DE',
    netto: 100,
    ust_amount: 19,
    brutto: 119,
    treatment: status === 'oss' ? 'oss' : null,
    kz: status === 'oss' ? '45' : null,
    kategorie: null,
    in_zahllast: status === 'de_ustva',
    status,
    status_label: status,
    datev_konto: null,
    datev_konto_name: null,
    datev_gegenkonto: null,
    datev_bu_schluessel: null,
    datev_kontierungsstatus: 'Erlöskonto/Gegenkonto nicht aus Steuerpaket ableitbar',
    ledger_jurisdiction,
    beleg_path: null,
    external_id: null,
    source: 'test',
    shipment_origin: null,
    description: null,
  }
}

function vorsteuerBeleg(
  id: string,
  over: Partial<VorsteuerBelegItem> = {},
): VorsteuerBelegItem {
  return {
    id,
    date: '2026-04-12',
    invoice_number: id,
    vendor_id: 'vendor-test',
    vendor_name: 'Testlieferant',
    vendor_land: 'DE',
    category_id: 'cat-test',
    category_name: 'Testkategorie',
    cost_type: 'BETRIEBSAUSG',
    netto: 100,
    ust_amount: 19,
    brutto: 119,
    rate: 0.19,
    biz_share: 1,
    vorsteuer_gewichtet: 19,
    vorsteuer_voll: 19,
    status: 'vorsteuer_inland',
    status_label: 'Inlands-Vorsteuer (KZ 66)',
    kz: '66',
    datev_konto: null,
    datev_konto_name: null,
    datev_gegenkonto: null,
    datev_bu_schluessel: null,
    datev_kontierungsstatus: 'Kein SKR04-Kategorie-Konto-Mapping',
    mapping_status: 'kategorie_ohne_skr04_mapping',
    beleg_path: null,
    external_id: null,
    source: 'test',
    description: null,
    ...over,
  }
}

describe('packageExports', () => {
  it('gibt OSS nur fuer Quartale mit echten OSS-Werten frei', () => {
    expect(canExportOssSummary(baseData())).toBe(false)
    expect(canExportOssSummary(baseData({
      ustva: {
        ...baseData().ustva,
        oss: { count: 2, bemessung: 1000, ust_bestimmungsland: 190, kz: '45' },
      },
    }))).toBe(true)
    expect(canExportOssSummary(baseData({
      period: { scoped: true, year: 2026, quarter: null, month: null, von: '2026-01-01', bis: '2027-01-01' },
      ustva: {
        ...baseData().ustva,
        oss: { count: 2, bemessung: 1000, ust_bestimmungsland: 190, kz: '45' },
      },
    }))).toBe(false)
  })

  it('kennzeichnet OSS-Export ehrlich als nicht amtliche BOP-CSV', () => {
    const csv = buildOssSummaryCsv(baseData({
      ustva: {
        ...baseData().ustva,
        oss: { count: 1, bemessung: 1000, ust_bestimmungsland: 190, kz: '45' },
      },
    }), {
      period: baseData().period,
      summary: { total: 1, by_status: [] },
      belege: [{
        id: 'b1',
        date: '2026-04-12',
        invoice_number: 'R-1',
        customer_name: 'EU Kunde',
        customer_land: 'FR',
        netto: 1000,
        ust_amount: 190,
        brutto: 1190,
        treatment: 'oss',
        kz: '45',
        kategorie: null,
        in_zahllast: false,
        status: 'oss',
        status_label: 'OSS',
        datev_konto: null,
        datev_konto_name: null,
        datev_gegenkonto: null,
        datev_bu_schluessel: null,
        datev_kontierungsstatus: 'Erlöskonto/Gegenkonto nicht aus Steuerpaket ableitbar',
        ledger_jurisdiction: null,
        beleg_path: null,
        external_id: null,
        source: 'woocommerce',
        shipment_origin: null,
        description: null,
      }],
    } satisfies BeleglisteResponse)
    expect(csv).toContain('nicht amtliche CSV')
    expect(csv).toContain('EU Kunde')
  })

  it('gibt AT-Ledger nur bei echten AT-Ledgerwerten frei', () => {
    const empty: VatLedgerView = { jurisdictions: [], hinweis: 'x' }
    const at: VatLedgerView = {
      jurisdictions: [{ jurisdiction: 'AT', count: 1, bemessung: 100, steuer: 20, einreichbar: false }],
      hinweis: 'x',
    }
    expect(canExportAtLedger(empty)).toBe(false)
    expect(canExportAtLedger(at)).toBe(true)
  })

  it('exportiert in der AT-Arbeitsliste nur AT-Ledger-Belege', () => {
    const vatLedger: VatLedgerView = {
      jurisdictions: [{ jurisdiction: 'AT', count: 1, bemessung: 100, steuer: 20, einreichbar: false }],
      hinweis: 'AT nur Ausgangsseite',
    }
    const beleg = {
      id: 'b-at',
      date: '2026-04-12',
      invoice_number: 'R-AT',
      customer_name: 'AT Kunde',
      customer_land: 'AT',
      netto: 100,
      ust_amount: 20,
      brutto: 120,
      treatment: null,
      kz: null,
      kategorie: null,
      in_zahllast: false,
      status: 'at_ledger' as const,
      status_label: 'AT-Ledger',
      datev_konto: null,
      datev_konto_name: null,
      datev_gegenkonto: null,
      datev_bu_schluessel: null,
      datev_kontierungsstatus: 'Erlöskonto/Gegenkonto nicht aus Steuerpaket ableitbar',
      ledger_jurisdiction: 'AT',
      beleg_path: null,
      external_id: null,
      source: 'woocommerce',
      shipment_origin: 'AT',
      description: null,
    }
    const csv = buildAtLedgerCsv(vatLedger, {
      period: baseData().period,
      summary: { total: 2, by_status: [] },
      belege: [
        beleg,
        { ...beleg, id: 'b-oss', customer_name: 'OSS Kunde', ledger_jurisdiction: 'OSS' },
      ],
    } satisfies BeleglisteResponse, 2026, 2)
    expect(csv).toContain('AT Kunde')
    expect(csv).not.toContain('OSS Kunde')
  })

  it('Jahresarbeitsmappe bleibt Jahreslogik und kein Quartalsersatz', () => {
    const annual = baseData({ period: { scoped: true, year: 2026, quarter: null, month: null, von: '2026-01-01', bis: '2027-01-01' } })
    const q = baseData()
    const vorsteuer: VorsteuerBeleglisteResponse = {
      period: annual.period,
      belege: [],
      summary: { total: 1, by_status: [], kz66_total: 12, igerwerb_vorsteuer_kz61: 0 },
    }
    expect(canExportYearWorkspace(annual, undefined, vorsteuer)).toBe(true)
    expect(canExportYearWorkspace(q, undefined, vorsteuer)).toBe(false)
    expect(buildYearWorkspaceManifestCsv(annual, undefined, vorsteuer)).toContain('nicht EÜR-Abgabe')
  })

  it('baut ein sortierbares Steuerberater-Manifest fuer das DE-Steuerpaket', () => {
    const data = baseData({
      ausgang_luecke: {
        ...baseData().ausgang_luecke,
        aktuell: { ...baseData().ausgang_luecke.aktuell, count: 0 },
      },
      vorsteuer: {
        ...baseData().vorsteuer,
        review_auslands_ust: { count: 0, ust_sum: 0 },
      },
    })
    const belegliste: BeleglisteResponse = {
      period: data.period,
      belege: [
        beleg('de-1', 'de_ustva', null),
        beleg('at-1', 'at_ledger', 'AT'),
        beleg('at-2', 'at_ledger', 'AT'),
        beleg('oss-1', 'oss', null),
        beleg('oss-ledger-1', 'at_ledger', 'OSS'),
        beleg('open-1', 'offen', null),
        beleg('open-2', 'offen', null),
      ],
      summary: {
        total: 7,
        by_status: [
          { status: 'de_ustva', label: 'Deutsche UStVA', count: 1, netto: 1000, ust: 190 },
          { status: 'at_ledger', label: 'Ledger', count: 3, netto: 3000, ust: 600 },
          { status: 'oss', label: 'OSS', count: 1, netto: 1000, ust: 200 },
          { status: 'offen', label: 'Nicht klassifiziert', count: 2, netto: 50, ust: 0 },
        ],
      },
    }
    const vorsteuer: VorsteuerBeleglisteResponse = {
      period: data.period,
      belege: [
        vorsteuerBeleg('er-mapped', {
          datev_konto: '6815',
          datev_konto_name: 'Bürobedarf',
          datev_kontierungsstatus: 'Sachkonto aus SKR04-Kategorie-Mapping',
        }),
        vorsteuerBeleg('er-open'),
      ],
      summary: { total: 2, by_status: [], kz66_total: 38, igerwerb_vorsteuer_kz61: 0 },
    }

    expect(taxPackageManifestFilename(data.period)).toBe('2026-Q2_00_Steuerberater-Uebergabe_Manifest.csv')
    const csv = buildTaxPackageManifestCsv(data, belegliste, vorsteuer, {
      packageDescriptionFilename: '00_PAKET_BESCHREIBUNG.txt',
      advisorEmailFilename: '00_EMAIL_AN_STEUERBERATERIN.txt',
      bundlePlanFilename: '2026-Q2_00_Steuerpaket-Bundle-Plan.csv',
      ustvaFilename: '2026-Q2_03_Sonstiges_UStVA-Zusammenfassung.csv',
      beleglisteFilename: '2026-Q2_01_Ausgangsrechnungen_Belegliste.csv',
      vorsteuerFilename: '2026-Q2_02_Eingangsrechnungen_Vorsteuer.csv',
      kontierungsbedarfFilename: '2026-Q2_04_Sonstiges_Kontierungsbedarf_Vorsteuer.csv',
      kontierungsentscheidungFilename: '2026-Q2_05_Sonstiges_Kontierungsentscheidung_Vorsteuer.csv',
      ustvaExportable: true,
      statusTitel: 'Einreichbar',
    })

    expect(csv).toContain('Steuerberater-Uebergabe Manifest')
    expect(csv).toContain('"DE-UStVA blockierende offene Ausgangsumsätze";"0"')
    expect(csv).toContain('"Belegliste AT-Ledger (nachrichtlich)";"2"')
    expect(csv).toContain('"Belegliste OSS (nachrichtlich)";"2"')
    expect(csv).toContain('"Belegliste offene nicht blockierende Klärfälle";"2"')
    expect(csv).toContain('"Vorsteuer-Kontierung Eingangsrechnungen gesamt";"2"')
    expect(csv).toContain('"Vorsteuer-Kontierung mit SKR04-Sachkonto";"1"')
    expect(csv).toContain('"Vorsteuer-Kontierung ohne SKR04-Sachkonto";"1"')
    expect(csv).toContain('"Vorsteuer-Kontierung Gegenkonto leer";"2"')
    expect(csv).toContain('"Vorsteuer-Kontierung BU-Schlüssel leer";"2"')
    expect(csv).toContain('kein DATEV-EXTF-Buchungsstapel')
    expect(csv).toContain('getrennt von nachrichtlichen/operativen Beleglisten-Faellen')
    expect(csv).toContain('"00";"Sonstiges";"manifest";"2026-Q2_00_Steuerberater-Uebergabe_Manifest.csv";"enthalten"')
    expect(csv).toContain('"00.10";"Sonstiges";"paketbeschreibung";"00_PAKET_BESCHREIBUNG.txt";"enthalten"')
    expect(csv).toContain('"00.20";"Sonstiges";"berater_email_entwurf";"00_EMAIL_AN_STEUERBERATERIN.txt";"enthalten"')
    expect(csv).toContain('"00.30";"Sonstiges";"bundle_plan";"2026-Q2_00_Steuerpaket-Bundle-Plan.csv";"enthalten"')
    expect(csv).toContain('"01";"Ausgangsrechnung";"ausgangsrechnung";"2026-Q2_01_Ausgangsrechnungen_Belegliste.csv";"enthalten"')
    expect(csv).toContain('"02";"Eingangsrechnung";"eingangsrechnung";"2026-Q2_02_Eingangsrechnungen_Vorsteuer.csv";"enthalten"')
    expect(csv).toContain('"03";"Sonstiges";"ustva_zusammenfassung";"2026-Q2_03_Sonstiges_UStVA-Zusammenfassung.csv";"enthalten"')
    expect(csv).toContain('"04";"Sonstiges";"kontierungsbedarf_vorsteuer";"2026-Q2_04_Sonstiges_Kontierungsbedarf_Vorsteuer.csv";"enthalten"')
    expect(csv).toContain('"05";"Sonstiges";"kontierungsentscheidung_vorsteuer";"2026-Q2_05_Sonstiges_Kontierungsentscheidung_Vorsteuer.csv";"enthalten"')
  })

  it('baut Paketbeschreibung und E-Mail-Entwurf aus echten Steuerpaketdaten', () => {
    const data = baseData({
      period: { scoped: true, year: 2026, quarter: null, month: 2, von: '2026-02-01', bis: '2026-03-01' },
      ustva: {
        ...baseData().ustva,
        oss: { count: 1, bemessung: 100, ust_bestimmungsland: 20, kz: '45' },
      },
    })
    const belegliste: BeleglisteResponse = {
      period: data.period,
      belege: [beleg('ar-1', 'de_ustva', null), beleg('oss-1', 'oss', null)],
      summary: {
        total: 2,
        by_status: [
          { status: 'de_ustva', label: 'Deutsche UStVA', count: 1, netto: 100, ust: 19 },
          { status: 'oss', label: 'OSS', count: 1, netto: 100, ust: 20 },
        ],
      },
    }
    const vorsteuer: VorsteuerBeleglisteResponse = {
      period: data.period,
      belege: [vorsteuerBeleg('er-open', { datev_konto: null })],
      summary: { total: 1, by_status: [], kz66_total: 19, igerwerb_vorsteuer_kz61: 0 },
    }
    const files = {
      packageDescriptionFilename: taxPackageDescriptionFilename(),
      advisorEmailFilename: taxPackageAdvisorEmailFilename(),
      manifestFilename: '2026-02_00_Steuerberater-Uebergabe_Manifest.csv',
      bundlePlanFilename: '2026-02_00_Steuerpaket-Bundle-Plan.csv',
      ustvaFilename: '2026-02_03_Sonstiges_UStVA-Zusammenfassung.csv',
      beleglisteFilename: '2026-02_01_Ausgangsrechnungen_Belegliste.csv',
      vorsteuerFilename: '2026-02_02_Eingangsrechnungen_Vorsteuer.csv',
      kontierungsbedarfFilename: '2026-02_04_Sonstiges_Kontierungsbedarf_Vorsteuer.csv',
      kontierungsentscheidungFilename: '2026-02_05_Sonstiges_Kontierungsentscheidung_Vorsteuer.csv',
      ossFilename: 'OSS-Arbeitsliste_2026-Q1.csv',
      ustvaExportable: true,
      statusTitel: 'Einreichbar',
    }

    expect(taxPackageDescriptionFilename()).toBe('00_PAKET_BESCHREIBUNG.txt')
    expect(taxPackageAdvisorEmailFilename()).toBe('00_EMAIL_AN_STEUERBERATERIN.txt')

    const description = buildTaxPackageDescriptionText(data, belegliste, vorsteuer, files)
    expect(description).toContain('FYNESTRA Steuerpaket - Paketbeschreibung')
    expect(description).toContain('Zielpaket: 2026-02_Februar_Steuerpaket_DE')
    expect(description).toContain('UStVA-Status: Einreichbar')
    expect(description).toContain('- Paketbeschreibung: 00_PAKET_BESCHREIBUNG.txt - enthalten')
    expect(description).toContain('- E-Mail-Entwurf: 00_EMAIL_AN_STEUERBERATERIN.txt - enthalten')
    expect(description).toContain('- OSS-Belege: 1')
    expect(description).toContain('ZIP/Drive-Ablage nur über die separaten bestätigten Übergabe-Aktionen')

    const email = buildTaxPackageAdvisorEmailText(data, belegliste, vorsteuer, files)
    expect(email).toContain('Betreff: Steuerpaket 2026-02_Februar_Steuerpaket_DE')
    expect(email).toContain('anbei das FYNESTRA-Steuerpaket für 02/2026.')
    expect(email).toContain('- 00_PAKET_BESCHREIBUNG.txt (Paketbeschreibung)')
    expect(email).toContain('- OSS-Arbeitsliste_2026-Q1.csv (OSS-Arbeitsliste)')
    expect(email).toContain('kein DATEV-EXTF-Buchungsstapel')
  })

  it('markiert vorhandene, aber nicht freigegebene Paketdateien nicht als enthalten', () => {
    const data = baseData({
      period: { scoped: true, year: 2026, quarter: null, month: 2, von: '2026-02-01', bis: '2026-03-01' },
      ustva: {
        ...baseData().ustva,
        oss: { count: 1, bemessung: 100, ust_bestimmungsland: 20, kz: '45' },
      },
    })
    const belegliste: BeleglisteResponse = {
      period: data.period,
      belege: [beleg('ar-1', 'de_ustva', null), beleg('oss-1', 'oss', null)],
      summary: { total: 2, by_status: [{ status: 'oss', label: 'OSS', count: 1, netto: 100, ust: 20 }] },
    }
    const vorsteuer: VorsteuerBeleglisteResponse = {
      period: data.period,
      belege: [vorsteuerBeleg('er-open', { datev_konto: null })],
      summary: { total: 1, by_status: [], kz66_total: 19, igerwerb_vorsteuer_kz61: 0 },
    }
    const files = {
      manifestFilename: '2026-02_00_Steuerberater-Uebergabe_Manifest.csv',
      bundlePlanFilename: '2026-02_00_Steuerpaket-Bundle-Plan.csv',
      ustvaFilename: '2026-02_03_Sonstiges_UStVA-Zusammenfassung.csv',
      beleglisteFilename: '2026-02_01_Ausgangsrechnungen_Belegliste.csv',
      vorsteuerFilename: '2026-02_02_Eingangsrechnungen_Vorsteuer.csv',
      kontierungsbedarfFilename: '2026-02_04_Sonstiges_Kontierungsbedarf_Vorsteuer.csv',
      kontierungsentscheidungFilename: '2026-02_05_Sonstiges_Kontierungsentscheidung_Vorsteuer.csv',
      ossFilename: 'OSS-Arbeitsliste_2026-Q1.csv',
      ustvaExportable: false,
      beleglisteExportable: false,
      vorsteuerExportable: false,
      kontierungsbedarfExportable: false,
      kontierungsentscheidungExportable: false,
      ossExportable: false,
      statusTitel: 'Noch nicht einreichbar',
    }

    const description = buildTaxPackageDescriptionText(data, belegliste, vorsteuer, files)
    const email = buildTaxPackageAdvisorEmailText(data, belegliste, vorsteuer, files)
    const manifest = buildTaxPackageManifestCsv(data, belegliste, vorsteuer, files)
    const bundlePlan = buildTaxPackageBundlePlanCsv('de_paket', data, belegliste, vorsteuer, files)

    expect(description).toContain('- Ausgangsrechnungen Belegliste: 2026-02_01_Ausgangsrechnungen_Belegliste.csv - nicht enthalten - Belegliste nicht exportierbar')
    expect(description).toContain('- OSS-Arbeitsliste: OSS-Arbeitsliste_2026-Q1.csv - nicht enthalten - OSS-Arbeitsliste nicht exportierbar')
    expect(email).not.toContain('- 2026-02_01_Ausgangsrechnungen_Belegliste.csv (Ausgangsrechnungen Belegliste)')
    expect(email).not.toContain('- OSS-Arbeitsliste_2026-Q1.csv (OSS-Arbeitsliste)')
    expect(manifest).toContain('"01";"Ausgangsrechnung";"ausgangsrechnung";"2026-02_01_Ausgangsrechnungen_Belegliste.csv";"nicht enthalten"')
    expect(manifest).toContain('"04";"Sonstiges";"kontierungsbedarf_vorsteuer";"2026-02_04_Sonstiges_Kontierungsbedarf_Vorsteuer.csv";"nicht enthalten"')
    expect(bundlePlan).toContain('"01.00";"01_Einnahmen/WooCommerce-Rechnungen";"Ausgangsrechnungen Belegliste";"ausgangsrechnung";"2026-02_01_Ausgangsrechnungen_Belegliste.csv";"muss";"fehlt"')
    expect(bundlePlan).toContain('"04.00";"04_OSS";"OSS-Arbeitsliste";"sonstiges";"OSS-Arbeitsliste_2026-Q1.csv";"optional";"fehlt"')
  })

  it('haelt OSS-Fallbackjahr und nicht erforderliche Kontierungsentscheidung konsistent', () => {
    const data = baseData({
      period: { scoped: true, year: null, quarter: null, month: 2, von: '2026-02-01', bis: '2026-03-01' },
      ustva: {
        ...baseData().ustva,
        oss: { count: 1, bemessung: 100, ust_bestimmungsland: 20, kz: '45' },
      },
    })
    const belegliste: BeleglisteResponse = {
      period: data.period,
      belege: [beleg('oss-1', 'oss', null)],
      summary: { total: 1, by_status: [{ status: 'oss', label: 'OSS', count: 1, netto: 100, ust: 20 }] },
    }
    const vorsteuer: VorsteuerBeleglisteResponse = {
      period: data.period,
      belege: [vorsteuerBeleg('er-mapped', { datev_konto: '6815' })],
      summary: { total: 1, by_status: [], kz66_total: 19, igerwerb_vorsteuer_kz61: 0 },
    }

    expect(ossSummaryFilenameForPeriod(data.period)).toBeUndefined()
    expect(ossSummaryFilenameForPeriod(data.period, 2026)).toBe('OSS-Arbeitsliste_2026-Q1.csv')

    const bundlePlan = buildTaxPackageBundlePlanCsv('de_paket', data, belegliste, vorsteuer, {
      ossFilename: ossSummaryFilenameForPeriod(data.period, 2026),
      beleglisteFilename: '2026-02_01_Ausgangsrechnungen_Belegliste.csv',
      vorsteuerFilename: '2026-02_02_Eingangsrechnungen_Vorsteuer.csv',
      ustvaExportable: false,
      beleglisteExportable: true,
      vorsteuerExportable: true,
      ossExportable: true,
      statusTitel: 'Noch nicht einreichbar',
    })

    expect(bundlePlan).toContain('"04.00";"04_OSS";"OSS-Arbeitsliste";"sonstiges";"OSS-Arbeitsliste_2026-Q1.csv";"optional";"enthalten"')
    expect(bundlePlan).toContain('"05.10";"05_Offene-Posten";"Kontierungsentscheidung Vorsteuer";"sonstiges";"gesamt_05_Sonstiges_Kontierungsentscheidung_Vorsteuer.csv";"optional";"nicht_erforderlich";"keine offenen Vorsteuer-Kontierungsfaelle";"Keine separate Entscheidungsliste erforderlich."')
    expect(bundlePlan).not.toContain('Kontierungsentscheidung-CSV ist fuer diese Periode nicht exportierbar.')
  })

  it('baut einen read-only Bundle-Plan fuer die DE-Paketordnerstruktur', () => {
    const data = baseData({
      period: { scoped: true, year: 2026, quarter: null, month: 2, von: '2026-02-01', bis: '2026-03-01' },
      ustva: {
        ...baseData().ustva,
        oss: { count: 1, bemessung: 100, ust_bestimmungsland: 20, kz: '45' },
      },
    })
    const belegliste: BeleglisteResponse = {
      period: data.period,
      belege: [beleg('ar-1', 'de_ustva', null), beleg('oss-1', 'oss', null)],
      summary: {
        total: 2,
        by_status: [
          { status: 'de_ustva', label: 'Deutsche UStVA', count: 1, netto: 100, ust: 19 },
          { status: 'oss', label: 'OSS', count: 1, netto: 100, ust: 20 },
        ],
      },
    }
    const vorsteuer: VorsteuerBeleglisteResponse = {
      period: data.period,
      belege: [
        vorsteuerBeleg('er-open', {
          datev_konto: null,
          mapping_status: 'kategorie_ohne_skr04_mapping',
        }),
      ],
      summary: { total: 1, by_status: [], kz66_total: 19, igerwerb_vorsteuer_kz61: 0 },
    }

    expect(taxPackageBundlePlanFilename(data.period)).toBe('2026-02_00_Steuerpaket-Bundle-Plan.csv')
    expect(ossSummaryFilenameForPeriod(data.period)).toBe('OSS-Arbeitsliste_2026-Q1.csv')
    const csv = buildTaxPackageBundlePlanCsv('de_paket', data, belegliste, vorsteuer, {
      manifestFilename: '2026-02_00_Steuerberater-Uebergabe_Manifest.csv',
      bundlePlanFilename: '2026-02_00_Steuerpaket-Bundle-Plan.csv',
      packageDescriptionFilename: '00_PAKET_BESCHREIBUNG.txt',
      advisorEmailFilename: '00_EMAIL_AN_STEUERBERATERIN.txt',
      ustvaFilename: '2026-02_03_Sonstiges_UStVA-Zusammenfassung.csv',
      beleglisteFilename: '2026-02_01_Ausgangsrechnungen_Belegliste.csv',
      vorsteuerFilename: '2026-02_02_Eingangsrechnungen_Vorsteuer.csv',
      kontierungsbedarfFilename: '2026-02_04_Sonstiges_Kontierungsbedarf_Vorsteuer.csv',
      kontierungsentscheidungFilename: '2026-02_05_Sonstiges_Kontierungsentscheidung_Vorsteuer.csv',
      ustvaExportable: true,
      statusTitel: 'Einreichbar',
    })

    expect(csv).toContain('DE-Steuerpaket Bundle-Plan')
    expect(csv).toContain('"Zielpaket";"2026-02_Februar_Steuerpaket_DE"')
    expect(csv).toContain('"Schreibmodus";"Arbeitslisten aus FYNESTRA-Daten; ZIP/Drive-Ablage nur ueber separate bestaetigte Uebergabe-Aktionen"')
    expect(csv).toContain('"00.10";"2026-02_Februar_Steuerpaket_DE";"Paketbeschreibung";"sonstiges";"00_PAKET_BESCHREIBUNG.txt";"muss";"enthalten"')
    expect(csv).toContain('"00.20";"2026-02_Februar_Steuerpaket_DE";"E-Mail an Steuerberaterin";"sonstiges";"00_EMAIL_AN_STEUERBERATERIN.txt";"muss";"enthalten"')
    expect(csv).toContain('"01.00";"01_Einnahmen/WooCommerce-Rechnungen";"Ausgangsrechnungen Belegliste";"ausgangsrechnung";"2026-02_01_Ausgangsrechnungen_Belegliste.csv";"muss";"enthalten"')
    expect(csv).toContain('"02.00";"02_Ausgaben";"Eingangsrechnungen Vorsteuerliste";"eingangsrechnung";"2026-02_02_Eingangsrechnungen_Vorsteuer.csv";"muss";"enthalten"')
    expect(csv).toContain('"03.10";"03_Bankbelege";"FYRST Girokonto Kontoauszug";"sonstiges";"DE_FYRST_2026-02_Girokonto_Kontoauszug.csv";"muss";"fehlt"')
    expect(csv).toContain('"04.00";"04_OSS";"OSS-Arbeitsliste";"sonstiges";"OSS-Arbeitsliste_2026-Q1.csv";"optional";"enthalten"')
    expect(csv).not.toContain('Q0')
    expect(csv).toContain('"05.00";"05_Offene-Posten";"Offene Posten und Kontierungsbedarf";"sonstiges";"2026-02_04_Sonstiges_Kontierungsbedarf_Vorsteuer.csv";"muss";"enthalten"')
    expect(csv).toContain('"06.10";"06_Datev-Upload/01_Rechnungseingang";"DATEV Eingangsrechnungen";"eingangsrechnung";"2026-02_02_Eingangsrechnungen_Vorsteuer.csv";"muss";"geplant"')
    expect(csv).toContain('"06.20";"06_Datev-Upload/02_Rechnungsausgang";"DATEV Ausgangsrechnungen";"ausgangsrechnung";"2026-02_01_Ausgangsrechnungen_Belegliste.csv";"muss";"geplant"')
    expect(csv).toContain('"07.00";"07_Eigenbelege";"Eigenbelege";"eingangsrechnung";"";"optional";"fehlt"')
  })

  it('baut einen schlanken AT-Bundle-Plan mit XLSX-Luecke', () => {
    const data = baseData({
      period: { scoped: true, year: 2026, quarter: 1, month: null, von: '2026-01-01', bis: '2026-04-01' },
    })
    const csv = buildTaxPackageBundlePlanCsv('at_uva', data, undefined, undefined, {
      atFilename: 'AT-UVA-Arbeitsliste_2026-Q1.csv',
      atExportable: true,
    })

    expect(csv).toContain('AT-Steuerpaket Bundle-Plan')
    expect(csv).toContain('"Zielpaket";"2026-Q1_Steuerpaket_AT"')
    expect(csv).toContain('"00.10";"2026-Q1_Steuerpaket_AT";"AT-Zusammenfassung";"sonstiges";"00_AT-ZUSAMMENFASSUNG.xlsx";"muss";"fehlt"')
    expect(csv).toContain('"00.20";"2026-Q1_Steuerpaket_AT";"AT-Rechnungsliste (Steuerberatung AT)";"ausgangsrechnung";"AT-UVA-Arbeitsliste_2026-Q1.csv";"muss";"enthalten"')
    expect(csv).toContain('"01.00";"01_AT-Einnahmen";"AT-Einnahmen Belege";"ausgangsrechnung";"";"optional";"geplant"')
    expect(csv).toContain('CSV-Arbeitsliste ersetzt die Legacy-XLSX noch nicht vollstaendig')
  })

  it('erzeugt beim AT-Bundle-Plan keinen 0-Q0 Dateinamen fuer nicht-quartalsfaehige Perioden', () => {
    const data = baseData({
      period: { scoped: true, year: 2026, quarter: null, month: 2, von: '2026-02-01', bis: '2026-03-01' },
    })
    const csv = buildTaxPackageBundlePlanCsv('at_uva', data, undefined, undefined, {
      atExportable: false,
    })

    expect(csv).not.toContain('0-Q0')
    expect(csv).toContain('"00.20";"2026-02_Steuerpaket_AT";"AT-Rechnungsliste (Steuerberatung AT)";"ausgangsrechnung";"";"muss";"fehlt"')
  })

  it('exportiert nur Eingangsrechnungen ohne SKR04-Sachkonto als Kontierungsbedarf-Arbeitsliste', () => {
    const vorsteuer: VorsteuerBeleglisteResponse = {
      period: baseData().period,
      belege: [
        vorsteuerBeleg('mapped', { datev_konto: '6815', vendor_name: 'Hat Konto' }),
        vorsteuerBeleg('open', {
          vendor_name: 'Ohne Konto GmbH',
          vendor_id: 'vendor-open',
          vendor_land: 'DE',
          invoice_number: 'ER-42',
          category_id: null,
          category_name: null,
          cost_type: null,
          mapping_status: 'kategorie_fehlt',
          netto: 123.45,
          ust_amount: 23.46,
          description: 'Noch zu kontieren',
          source: 'lexoffice',
        }),
      ],
      summary: { total: 2, by_status: [], kz66_total: 42.46, igerwerb_vorsteuer_kz61: 0 },
    }
    const csv = buildVorsteuerKontierungsbedarfCsv(vorsteuer, { periodLabel: 'Q2/2026' })

    expect(vorsteuerKontierungsbedarfFilename(vorsteuer.period)).toBe('2026-Q2_04_Sonstiges_Kontierungsbedarf_Vorsteuer.csv')
    expect(canExportVorsteuerKontierungsbedarf(vorsteuer)).toBe(true)
    expect(csv).toContain('Kontierungsbedarf Vorsteuer (Arbeitsliste, keine DATEV-EXTF)')
    expect(csv).toContain('"Priorisierung nach Lieferant"')
    expect(csv).toContain('"Priorität";"Lieferant";"Land";"Belege";"Netto gesamt (EUR)";"USt gesamt (EUR)";"Netto Risiko abs. (EUR)";"USt/Vorsteuer Risiko abs. (EUR)";"Primäre Mapping-Diagnose";"Kategorie fehlt";"Kategorie ohne SKR04-Mapping";"Mapping vorhanden";"Lieferant-ID";"Kategorien"')
    expect(csv).toContain('"1";"Ohne Konto GmbH";"DE";"1";"123,45";"23,46";"123,45";"23,46";"Kategorie fehlt";"1";"0";"0";"vendor-open";""')
    expect(csv).toContain('"Einzelbelege"')
    expect(csv).toContain('"Datum";"Lieferant";"Land";"Belegnummer";"Netto (EUR)";"USt (EUR)";"Status";"Kontierungsstatus";"Mapping-Diagnose";"Lieferant-ID";"Kategorie-ID";"Kategorie";"Kostenart";"Beschreibung";"Quelle"')
    expect(csv).toContain('"2026-04-12";"Ohne Konto GmbH";"DE";"ER-42";"123,45";"23,46";"Inlands-Vorsteuer (KZ 66)";"Kein SKR04-Kategorie-Konto-Mapping";"Kategorie fehlt";"vendor-open";"";"";"";"Noch zu kontieren";"lexoffice"')
    expect(csv).not.toContain('Hat Konto')
    expect(csv).toContain('Keine Kontovorschlaege')
    expect(mappingStatusLabel('kategorie_fehlt')).toBe('Kategorie fehlt')
    expect(mappingStatusLabel('kategorie_ohne_skr04_mapping')).toBe('Kategorie ohne SKR04-Mapping')
    expect(mappingStatusLabel('mapping_vorhanden')).toBe('Mapping vorhanden')
  })

  it('priorisiert Kontierungsbedarf nach Lieferant und groesstem USt-Risiko', () => {
    const groups = aggregateVorsteuerKontierungsbedarfByVendor({
      period: baseData().period,
      belege: [
        vorsteuerBeleg('mapped', { vendor_id: 'vendor-mapped', vendor_name: 'Hat Konto', datev_konto: '6815' }),
        vorsteuerBeleg('small-1', {
          vendor_id: 'vendor-small',
          vendor_name: 'Klein GmbH',
          netto: 100,
          ust_amount: 19,
          category_id: 'cat-office',
          category_name: 'Buero',
          mapping_status: 'kategorie_ohne_skr04_mapping',
        }),
        vorsteuerBeleg('big-1', {
          vendor_id: 'vendor-big',
          vendor_name: 'Gross AG',
          netto: 500,
          ust_amount: 95,
          category_id: null,
          category_name: null,
          mapping_status: 'kategorie_fehlt',
        }),
        vorsteuerBeleg('big-2', {
          vendor_id: 'vendor-big',
          vendor_name: 'Gross AG',
          netto: 250,
          ust_amount: 47.5,
          category_id: 'cat-cloud',
          category_name: 'Cloud',
          mapping_status: 'kategorie_ohne_skr04_mapping',
        }),
      ],
      summary: { total: 4, by_status: [], kz66_total: 161.5, igerwerb_vorsteuer_kz61: 0 },
    })

    expect(groups).toHaveLength(2)
    expect(groups[0]).toMatchObject({
      vendorId: 'vendor-big',
      vendorName: 'Gross AG',
      count: 2,
      netto: 750,
      ust: 142.5,
      nettoRisk: 750,
      ustRisk: 142.5,
      missingCategoryCount: 1,
      categoryWithoutSkr04MappingCount: 1,
      primaryMappingStatus: 'kategorie_fehlt',
      categoryNames: ['Cloud'],
    })
    expect(groups[1]).toMatchObject({
      vendorId: 'vendor-small',
      ust: 19,
      ustRisk: 19,
      primaryMappingStatus: 'kategorie_ohne_skr04_mapping',
      categoryNames: ['Buero'],
    })
  })

  it('priorisiert nach absolutem Risiko statt saldierte Gutschriften kleinzurechnen', () => {
    const groups = aggregateVorsteuerKontierungsbedarfByVendor({
      period: baseData().period,
      belege: [
        vorsteuerBeleg('credit-a', {
          vendor_id: 'vendor-netted',
          vendor_name: 'Saldo GmbH',
          netto: 1000,
          ust_amount: 190,
          mapping_status: 'kategorie_fehlt',
        }),
        vorsteuerBeleg('credit-b', {
          vendor_id: 'vendor-netted',
          vendor_name: 'Saldo GmbH',
          netto: -1000,
          ust_amount: -190,
          mapping_status: 'kategorie_fehlt',
        }),
        vorsteuerBeleg('small', {
          vendor_id: 'vendor-small',
          vendor_name: 'Klein GmbH',
          netto: 20,
          ust_amount: 3.8,
          mapping_status: 'kategorie_fehlt',
        }),
      ],
      summary: { total: 3, by_status: [], kz66_total: 3.8, igerwerb_vorsteuer_kz61: 0 },
    })

    expect(groups[0]).toMatchObject({
      vendorId: 'vendor-netted',
      netto: 0,
      ust: 0,
      nettoRisk: 2000,
      ustRisk: 380,
    })
    expect(groups[1]).toMatchObject({ vendorId: 'vendor-small', ustRisk: 3.8 })
  })

  it('bereitet Kontierungsentscheidungen nur aus vorhandenen Bestandskontierungen vor', () => {
    const vorsteuer: VorsteuerBeleglisteResponse = {
      period: baseData().period,
      belege: [
        vorsteuerBeleg('open-same-vendor-category', {
          vendor_id: 'vendor-cloud',
          vendor_name: 'Cloud GmbH',
          category_id: 'cat-cloud',
          category_name: 'Cloud Tools',
          datev_konto: null,
          mapping_status: 'kategorie_ohne_skr04_mapping',
          netto: 300,
          ust_amount: 57,
          invoice_number: 'ER-OPEN-1',
          description: 'Monatsabo',
        }),
        vorsteuerBeleg('mapped-same-vendor-category', {
          vendor_id: 'vendor-cloud',
          vendor_name: 'Cloud GmbH',
          category_id: 'cat-cloud',
          category_name: 'Cloud Tools',
          datev_konto: '6815',
          datev_konto_name: 'Software',
          datev_bu_schluessel: '9',
          mapping_status: 'mapping_vorhanden',
          invoice_number: 'ER-MAPPED-1',
        }),
        vorsteuerBeleg('mapped-same-category', {
          vendor_id: 'vendor-other',
          vendor_name: 'Andere Cloud AG',
          category_id: 'cat-cloud',
          category_name: 'Cloud Tools',
          datev_konto: '6815',
          datev_konto_name: 'Software',
          datev_bu_schluessel: '9',
          mapping_status: 'mapping_vorhanden',
          invoice_number: 'ER-MAPPED-2',
        }),
        vorsteuerBeleg('mapped-unrelated', {
          vendor_id: 'vendor-office',
          vendor_name: 'Office GmbH',
          category_id: 'cat-office',
          category_name: 'Buerobedarf',
          datev_konto: '6810',
          datev_konto_name: 'Buerobedarf',
          mapping_status: 'mapping_vorhanden',
        }),
      ],
      summary: { total: 4, by_status: [], kz66_total: 95, igerwerb_vorsteuer_kz61: 0 },
    }
    const before = JSON.stringify(vorsteuer)

    const entscheidungen = buildVorsteuerKontierungsentscheidungen(vorsteuer)

    expect(JSON.stringify(vorsteuer)).toBe(before)
    expect(canExportVorsteuerKontierungsentscheidung(vorsteuer)).toBe(true)
    expect(entscheidungen).toHaveLength(1)
    expect(entscheidungen[0]).toMatchObject({
      vendorId: 'vendor-cloud',
      vendorName: 'Cloud GmbH',
      currentCategoryId: 'cat-cloud',
      currentCategoryName: 'Cloud Tools',
      count: 1,
      nettoRisk: 300,
      ustRisk: 57,
      categoryNames: ['Cloud Tools'],
    })
    expect(entscheidungen[0].candidates).toHaveLength(2)
    expect(entscheidungen[0].candidates[0]).toMatchObject({
      matchBasis: 'gleicher_lieferant_und_kategorie',
      categoryId: 'cat-cloud',
      categoryName: 'Cloud Tools',
      datevKonto: '6815',
      datevKontoName: 'Software',
      datevBuSchluessel: '9',
      count: 1,
      sampleVendors: ['Cloud GmbH'],
      sampleInvoices: ['ER-MAPPED-1'],
    })
    expect(entscheidungen[0].candidates[1]).toMatchObject({
      matchBasis: 'gleiche_kategorie',
      datevKonto: '6815',
      sampleVendors: ['Andere Cloud AG'],
    })
    expect(entscheidungen[0].examples[0]).toMatchObject({
      invoiceNumber: 'ER-OPEN-1',
      categoryName: 'Cloud Tools',
      description: 'Monatsabo',
    })
    expect(entscheidungen[0].candidates).not.toEqual(expect.arrayContaining([
      expect.objectContaining({ categoryName: 'Buerobedarf' }),
    ]))
  })

  it('nutzt Kontierungsziele als Kandidaten, wenn Bestandskontierungen im Report fehlen', () => {
    const vorsteuer: VorsteuerBeleglisteResponse = {
      period: baseData().period,
      belege: [
        vorsteuerBeleg('open', {
          vendor_id: 'vendor-cloud',
          vendor_name: 'Cloud GmbH',
          category_id: 'cat-unmapped',
          category_name: 'Unklare Software',
          datev_konto: null,
          mapping_status: 'kategorie_ohne_skr04_mapping',
          invoice_number: 'ER-OPEN',
        }),
      ],
      summary: { total: 1, by_status: [], kz66_total: 19, igerwerb_vorsteuer_kz61: 0 },
    }

    const entscheidungen = buildVorsteuerKontierungsentscheidungen(vorsteuer, [
      {
        category_id: 'cat-cloud',
        category_name: 'Cloud Tools',
        datev_konto: '6815',
        datev_konto_name: 'Software',
      },
    ])

    expect(canExportVorsteuerKontierungsentscheidung(vorsteuer, [
      {
        category_id: 'cat-cloud',
        category_name: 'Cloud Tools',
        datev_konto: '6815',
        datev_konto_name: 'Software',
      },
    ])).toBe(true)
    expect(entscheidungen).toHaveLength(1)
    expect(entscheidungen[0].candidates).toEqual([
      expect.objectContaining({
        matchBasis: 'kontierungsziel',
        categoryId: 'cat-cloud',
        categoryName: 'Cloud Tools',
        datevKonto: '6815',
        datevKontoName: 'Software',
        count: 0,
      }),
    ])
  })

  it('exportiert eine read-only Kontierungsentscheidungsliste fuer den Steuerberater', () => {
    const vorsteuer: VorsteuerBeleglisteResponse = {
      period: baseData().period,
      belege: [
        vorsteuerBeleg('open', {
          vendor_id: 'vendor-cloud',
          vendor_name: 'Cloud GmbH',
          category_id: 'cat-cloud',
          category_name: 'Cloud Tools',
          datev_konto: null,
          mapping_status: 'kategorie_ohne_skr04_mapping',
          invoice_number: 'ER-OPEN',
        }),
        vorsteuerBeleg('mapped', {
          vendor_id: 'vendor-cloud',
          vendor_name: 'Cloud GmbH',
          category_id: 'cat-cloud',
          category_name: 'Cloud Tools',
          datev_konto: '6815',
          datev_konto_name: 'Software',
          datev_bu_schluessel: '9',
          mapping_status: 'mapping_vorhanden',
          invoice_number: 'ER-MAPPED',
        }),
      ],
      summary: { total: 2, by_status: [], kz66_total: 38, igerwerb_vorsteuer_kz61: 0 },
    }

    const csv = buildVorsteuerKontierungsentscheidungCsv(vorsteuer, { periodLabel: 'Q2/2026' })

    expect(vorsteuerKontierungsentscheidungFilename(vorsteuer.period)).toBe('2026-Q2_05_Sonstiges_Kontierungsentscheidung_Vorsteuer.csv')
    expect(csv).toContain('Kontierungsentscheidung Vorsteuer (Arbeitsliste, read-only, keine DATEV-EXTF)')
    expect(csv).toContain('Keine automatische Kategorie-Aenderung')
    expect(csv).toContain('keine Konto-Aenderung')
    expect(csv).toContain('keine BU-Schluessel-Ableitung')
    expect(csv).toContain('keine Steuer-KZ-Erzeugung')
    expect(csv).toContain('"Entscheidungsuebersicht"')
    expect(csv).toContain('"Priorität";"Lieferant";"Land";"Offene Belege";"Netto Risiko abs. (EUR)";"USt/Vorsteuer Risiko abs. (EUR)";"Mapping-Diagnose";"Offene Kategorien";"Kandidaten";"Entscheidung Steuerberater";"Freigabe"')
    expect(csv).toContain('"1";"Cloud GmbH";"DE";"1";"100,00";"19,00";"Kategorie ohne SKR04-Mapping";"Cloud Tools";"1";"";""')
    expect(csv).toContain('"Kandidaten"')
    expect(csv).toContain('"1";"Cloud GmbH";"Gleicher Lieferant + gleiche Kategorie";"cat-cloud";"Cloud Tools";"6815";"Software";"9";"1";"Cloud GmbH";"ER-MAPPED"')
    expect(csv).toContain('"Belegbeispiele offen"')
    expect(csv).toContain('"1";"Cloud GmbH";"2026-04-12";"ER-OPEN";"Cloud Tools";"100,00";"19,00"')
  })

  it('fasst den Vorsteuer-Kontierungs-Reifegrad ohne Kontenraten zusammen', () => {
    const summary = summarizeVorsteuerKontierung({
      period: baseData().period,
      belege: [
        vorsteuerBeleg('mapped-full', {
          datev_konto: '6815',
          datev_gegenkonto: '1200',
          datev_bu_schluessel: '9',
          mapping_status: 'mapping_vorhanden',
        }),
        vorsteuerBeleg('mapped-missing-bu', {
          datev_konto: '6825',
          datev_gegenkonto: '1200',
          mapping_status: 'mapping_vorhanden',
        }),
        vorsteuerBeleg('unmapped', {
          category_id: null,
          category_name: null,
          cost_type: null,
          mapping_status: 'kategorie_fehlt',
        }),
      ],
      summary: { total: 3, by_status: [], kz66_total: 57, igerwerb_vorsteuer_kz61: 0 },
    })

    expect(summary).toEqual({
      totalCount: 3,
      withSkr04AccountCount: 2,
      withoutSkr04AccountCount: 1,
      emptyGegenkontoCount: 1,
      emptyBuSchluesselCount: 2,
      missingCategoryCount: 1,
      categoryWithoutSkr04MappingCount: 0,
      mappingPresentCount: 2,
    })
  })

  it('fasst nachrichtliche und operative Beleglisten-Faelle getrennt von der UStVA-Readiness zusammen', () => {
    const summary = summarizeBeleglisteWorkItems({
      period: baseData().period,
      belege: [
        beleg('de-1', 'de_ustva', null),
        beleg('oss-taxrate', 'oss', null),
        beleg('oss-ledger', 'at_ledger', 'OSS'),
        beleg('at-ledger', 'at_ledger', 'AT'),
        beleg('de-ledger', 'at_ledger', 'DE'),
        beleg('blocking-open', 'offen', null),
        beleg('nonblocking-open-1', 'offen', null),
        beleg('nonblocking-open-2', 'offen', null),
      ],
      summary: {
        total: 8,
        by_status: [
          { status: 'de_ustva', label: 'Deutsche UStVA', count: 1, netto: 1000, ust: 190 },
          { status: 'oss', label: 'OSS', count: 1, netto: 1000, ust: 200 },
          { status: 'at_ledger', label: 'Ledger', count: 3, netto: 3000, ust: 600 },
          { status: 'offen', label: 'Nicht klassifiziert', count: 3, netto: 50, ust: 0 },
        ],
      },
    }, 1)

    expect(summary).toEqual({
      atLedgerCount: 1,
      ossCount: 2,
      nonBlockingOpenCount: 2,
      totalWorkItems: 5,
    })
  })
})
