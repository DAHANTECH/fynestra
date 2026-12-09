import { csvField, csvNum } from '@/lib/csv'
import type {
  BeleglisteResponse,
  Period,
  TaxClassificationResponse,
  VatLedgerView,
  VorsteuerBelegItem,
  VorsteuerBeleglisteResponse,
} from '@/lib/api/taxReport'

function periodName(year: number, quarter?: number | null, month?: number | null): string {
  if (month) return `${String(month).padStart(2, '0')}/${year}`
  return quarter ? `Q${quarter}/${year}` : `Jahr ${year}`
}

function periodPrefix(period: Period): string {
  if (period.month != null && period.year != null) {
    return `${period.year}-${String(period.month).padStart(2, '0')}`
  }
  if (period.quarter != null && period.year != null) {
    return `${period.year}-Q${period.quarter}`
  }
  if (period.year != null) return String(period.year)
  return 'gesamt'
}

export function canExportOssSummary(data: TaxClassificationResponse | undefined): boolean {
  return !!data && data.period.quarter != null && data.ustva.oss.count > 0
}

export function buildOssSummaryCsv(
  data: TaxClassificationResponse,
  belegliste: BeleglisteResponse | undefined,
): string {
  const ossBelege = (belegliste?.belege ?? []).filter(b => b.status === 'oss')
  const lines: string[] = [
    csvField('OSS-Arbeitsliste (BZSt/BOP, nicht amtliche CSV)'),
    [csvField('Zeitraum'), csvField(periodName(data.period.year ?? 0, data.period.quarter))].join(';'),
    [csvField('OSS-Belege'), csvField(String(data.ustva.oss.count))].join(';'),
    [csvField('Bemessung EUR'), csvField(csvNum(data.ustva.oss.bemessung))].join(';'),
    [csvField('USt Bestimmungsland EUR'), csvField(csvNum(data.ustva.oss.ust_bestimmungsland))].join(';'),
    [csvField('Hinweis'), csvField('Echte Fynestra-OSS-Werte aus tax_report. Die amtliche BOP-CSV ist noch nicht angebunden.')].join(';'),
    '',
    ['Datum', 'Belegnummer', 'Kunde', 'Land', 'Netto EUR', 'USt EUR', 'Brutto EUR', 'Quelle', 'Externe ID']
      .map(csvField).join(';'),
  ]
  for (const b of ossBelege) {
    lines.push([
      csvField(b.date),
      csvField(b.invoice_number),
      csvField(b.customer_name),
      csvField(b.customer_land),
      csvField(b.netto == null ? '' : csvNum(b.netto)),
      csvField(b.ust_amount == null ? '' : csvNum(b.ust_amount)),
      csvField(b.brutto == null ? '' : csvNum(b.brutto)),
      csvField(b.source),
      csvField(b.external_id),
    ].join(';'))
  }
  return lines.join('\r\n')
}

export function ossSummaryFilename(year: number, quarter: number): string {
  return `OSS-Arbeitsliste_${year}-Q${quarter}.csv`
}

export function ossSummaryFilenameForPeriod(period: Period, fallbackYear?: number): string | undefined {
  const quarter = period.quarter ?? (period.month != null ? Math.ceil(period.month / 3) : null)
  const year = period.year ?? fallbackYear
  if (year == null || quarter == null) return undefined
  return ossSummaryFilename(year, quarter)
}

export function canExportAtLedger(vatLedger: VatLedgerView | undefined): boolean {
  return !!vatLedger?.jurisdictions.some(j => j.jurisdiction === 'AT' && j.count > 0)
}

export function buildAtLedgerCsv(
  vatLedger: VatLedgerView,
  belegliste: BeleglisteResponse | undefined,
  year: number,
  quarter: number,
): string {
  const at = vatLedger.jurisdictions.filter(j => j.jurisdiction === 'AT')
  const atBelege = (belegliste?.belege ?? []).filter(b => b.status === 'at_ledger' && b.ledger_jurisdiction === 'AT')
  const lines: string[] = [
    csvField('AT-UVA-Arbeitsliste (Ausgangsseite, nicht einreichbar)'),
    [csvField('Zeitraum'), csvField(periodName(year, quarter))].join(';'),
    [csvField('Hinweis'), csvField(vatLedger.hinweis)].join(';'),
    [csvField('Grenze'), csvField('AT-Vorsteuer und FinanzOnline-/Steuerberater-Upload sind noch nicht angebunden.')].join(';'),
    '',
    ['Jurisdiktion', 'Belege', 'Bemessung EUR', 'Steuer EUR'].map(csvField).join(';'),
  ]
  for (const j of at) {
    lines.push([
      csvField(j.jurisdiction),
      csvField(String(j.count)),
      csvField(csvNum(j.bemessung)),
      csvField(csvNum(j.steuer)),
    ].join(';'))
  }
  lines.push(
    '',
    ['Datum', 'Belegnummer', 'Kunde', 'Land', 'Netto EUR', 'USt EUR', 'Ledger', 'Quelle', 'Externe ID']
      .map(csvField).join(';'),
  )
  for (const b of atBelege) {
    lines.push([
      csvField(b.date),
      csvField(b.invoice_number),
      csvField(b.customer_name),
      csvField(b.customer_land),
      csvField(b.netto == null ? '' : csvNum(b.netto)),
      csvField(b.ust_amount == null ? '' : csvNum(b.ust_amount)),
      csvField(b.ledger_jurisdiction),
      csvField(b.source),
      csvField(b.external_id),
    ].join(';'))
  }
  return lines.join('\r\n')
}

export function atLedgerFilename(year: number, quarter: number): string {
  return `AT-UVA-Arbeitsliste_${year}-Q${quarter}.csv`
}

export function taxPackageManifestFilename(period: Period): string {
  return `${periodPrefix(period)}_00_Steuerberater-Uebergabe_Manifest.csv`
}

export function taxPackageBundlePlanFilename(period: Period): string {
  return `${periodPrefix(period)}_00_Steuerpaket-Bundle-Plan.csv`
}

export function taxPackageDescriptionFilename(): string {
  return '00_PAKET_BESCHREIBUNG.txt'
}

export function taxPackageAdvisorEmailFilename(): string {
  return '00_EMAIL_AN_STEUERBERATERIN.txt'
}

export function vorsteuerKontierungsbedarfFilename(period: Period): string {
  return `${periodPrefix(period)}_04_Sonstiges_Kontierungsbedarf_Vorsteuer.csv`
}

export function vorsteuerKontierungsentscheidungFilename(period: Period): string {
  return `${periodPrefix(period)}_05_Sonstiges_Kontierungsentscheidung_Vorsteuer.csv`
}

export interface BeleglisteWorkSummary {
  atLedgerCount: number
  ossCount: number
  nonBlockingOpenCount: number
  totalWorkItems: number
}

export function summarizeBeleglisteWorkItems(
  belegliste: BeleglisteResponse | undefined,
  blockingOpenCount = 0,
): BeleglisteWorkSummary {
  const belege = belegliste?.belege ?? []
  const atLedgerCount = belege.filter(b => b.status === 'at_ledger' && b.ledger_jurisdiction === 'AT').length
  const ossCount = belege.filter(b => b.status === 'oss' || b.ledger_jurisdiction === 'OSS').length
  const openCount = belege.filter(b => b.status === 'offen').length
  const nonBlockingOpenCount = Math.max(0, openCount - blockingOpenCount)
  return {
    atLedgerCount,
    ossCount,
    nonBlockingOpenCount,
    totalWorkItems: atLedgerCount + ossCount + nonBlockingOpenCount,
  }
}

export interface VorsteuerKontierungSummary {
  totalCount: number
  withSkr04AccountCount: number
  withoutSkr04AccountCount: number
  emptyGegenkontoCount: number
  emptyBuSchluesselCount: number
  missingCategoryCount: number
  categoryWithoutSkr04MappingCount: number
  mappingPresentCount: number
}

export interface VorsteuerKontierungVendorGroup {
  vendorId: string
  vendorName: string
  vendorLand: string
  count: number
  netto: number
  ust: number
  nettoRisk: number
  ustRisk: number
  missingCategoryCount: number
  categoryWithoutSkr04MappingCount: number
  mappingPresentCount: number
  primaryMappingStatus: VorsteuerBelegItem['mapping_status']
  categoryNames: string[]
}

export interface VorsteuerKontierungsentscheidungCandidate {
  matchBasis: 'gleicher_lieferant' | 'gleiche_kategorie' | 'gleicher_lieferant_und_kategorie' | 'kontierungsziel'
  categoryId: string
  categoryName: string
  datevKonto: string
  datevKontoName: string
  datevBuSchluessel: string
  count: number
  sampleVendors: string[]
  sampleInvoices: string[]
}

export interface VorsteuerKontierungsentscheidungBelegExample {
  date: string
  invoiceNumber: string
  categoryName: string
  netto: number | null
  ust: number | null
  description: string
  source: string
}

export interface VorsteuerKontierungsentscheidung {
  vendorId: string
  vendorName: string
  vendorLand: string
  currentCategoryId: string | null
  currentCategoryName: string
  count: number
  nettoRisk: number
  ustRisk: number
  primaryMappingStatus: VorsteuerBelegItem['mapping_status']
  categoryNames: string[]
  candidates: VorsteuerKontierungsentscheidungCandidate[]
  examples: VorsteuerKontierungsentscheidungBelegExample[]
}

export interface VorsteuerKontierungszielExportTarget {
  category_id: string
  category_name: string
  datev_konto: string
  datev_konto_name: string
}

export function summarizeVorsteuerKontierung(
  vorsteuer: VorsteuerBeleglisteResponse | undefined,
): VorsteuerKontierungSummary {
  const belege = vorsteuer?.belege ?? []
  const withSkr04AccountCount = belege.filter(b => !!b.datev_konto?.trim()).length
  const emptyGegenkontoCount = belege.filter(b => !b.datev_gegenkonto?.trim()).length
  const emptyBuSchluesselCount = belege.filter(b => !b.datev_bu_schluessel?.trim()).length
  const missingCategoryCount = belege.filter(b => b.mapping_status === 'kategorie_fehlt').length
  const categoryWithoutSkr04MappingCount = belege.filter(b => b.mapping_status === 'kategorie_ohne_skr04_mapping').length
  const mappingPresentCount = belege.filter(b => b.mapping_status === 'mapping_vorhanden').length
  return {
    totalCount: belege.length,
    withSkr04AccountCount,
    withoutSkr04AccountCount: belege.length - withSkr04AccountCount,
    emptyGegenkontoCount,
    emptyBuSchluesselCount,
    missingCategoryCount,
    categoryWithoutSkr04MappingCount,
    mappingPresentCount,
  }
}

function vorsteuerOhneSkr04(vorsteuer: VorsteuerBeleglisteResponse | undefined): VorsteuerBelegItem[] {
  return (vorsteuer?.belege ?? []).filter(b => !b.datev_konto?.trim())
}

function vendorGroupKey(b: Pick<VorsteuerBelegItem, 'vendor_id' | 'vendor_name'>): string {
  return b.vendor_id?.trim() || `vendor-name:${b.vendor_name || 'unbekannt'}`
}

function categoryGroupKey(b: Pick<VorsteuerBelegItem, 'category_id' | 'category_name'>): string {
  return b.category_id?.trim() || (b.category_name?.trim() ? `category-name:${b.category_name.trim()}` : '')
}

function bumpMappingStatus(
  group: Pick<VorsteuerKontierungVendorGroup, 'missingCategoryCount' | 'categoryWithoutSkr04MappingCount' | 'mappingPresentCount'>,
  status: VorsteuerBelegItem['mapping_status'],
): void {
  if (status === 'kategorie_fehlt') group.missingCategoryCount += 1
  else if (status === 'kategorie_ohne_skr04_mapping') group.categoryWithoutSkr04MappingCount += 1
  else group.mappingPresentCount += 1
}

function primaryMappingStatus(group: Pick<VorsteuerKontierungVendorGroup, 'missingCategoryCount' | 'categoryWithoutSkr04MappingCount'>): VorsteuerBelegItem['mapping_status'] {
  if (group.missingCategoryCount > 0) return 'kategorie_fehlt'
  if (group.categoryWithoutSkr04MappingCount > 0) return 'kategorie_ohne_skr04_mapping'
  return 'mapping_vorhanden'
}

export function aggregateVorsteuerKontierungsbedarfByVendor(
  vorsteuer: VorsteuerBeleglisteResponse | undefined,
): VorsteuerKontierungVendorGroup[] {
  const groups = new Map<string, VorsteuerKontierungVendorGroup & { categorySet: Set<string> }>()

  for (const b of vorsteuerOhneSkr04(vorsteuer)) {
    const vendorId = vendorGroupKey(b)
    const existing = groups.get(vendorId)
    const group = existing ?? {
      vendorId,
      vendorName: b.vendor_name || 'Unbekannter Lieferant',
      vendorLand: b.vendor_land || '',
      count: 0,
      netto: 0,
      ust: 0,
      nettoRisk: 0,
      ustRisk: 0,
      missingCategoryCount: 0,
      categoryWithoutSkr04MappingCount: 0,
      mappingPresentCount: 0,
      primaryMappingStatus: 'mapping_vorhanden' as const,
      categoryNames: [],
      categorySet: new Set<string>(),
    }

    group.count += 1
    group.netto += b.netto ?? 0
    group.ust += b.ust_amount ?? 0
    group.nettoRisk += Math.abs(b.netto ?? 0)
    group.ustRisk += Math.abs((b.ust_amount != null && b.ust_amount !== 0) ? b.ust_amount : b.vorsteuer_voll)
    bumpMappingStatus(group, b.mapping_status)
    if (b.category_name?.trim()) group.categorySet.add(b.category_name.trim())
    group.primaryMappingStatus = primaryMappingStatus(group)
    groups.set(vendorId, group)
  }

  return [...groups.values()]
    .map(({ categorySet, ...group }) => ({
      ...group,
      categoryNames: [...categorySet].sort((a, b) => a.localeCompare(b, 'de')),
    }))
    .sort((a, b) => {
      const ustDiff = b.ustRisk - a.ustRisk
      if (ustDiff !== 0) return ustDiff
      const nettoDiff = b.nettoRisk - a.nettoRisk
      if (nettoDiff !== 0) return nettoDiff
      if (b.count !== a.count) return b.count - a.count
      return a.vendorName.localeCompare(b.vendorName, 'de')
    })
}

function matchBasisLabel(basis: VorsteuerKontierungsentscheidungCandidate['matchBasis']): string {
  if (basis === 'gleicher_lieferant_und_kategorie') return 'Gleicher Lieferant + gleiche Kategorie'
  if (basis === 'gleicher_lieferant') return 'Gleicher Lieferant'
  if (basis === 'kontierungsziel') return 'Gültiges Kontierungsziel'
  return 'Gleiche Kategorie'
}

export function buildVorsteuerKontierungsentscheidungen(
  vorsteuer: VorsteuerBeleglisteResponse | undefined,
  kontierungsziele: VorsteuerKontierungszielExportTarget[] = [],
): VorsteuerKontierungsentscheidung[] {
  const belege = vorsteuer?.belege ?? []
  const offene = vorsteuerOhneSkr04(vorsteuer)
  const mapped = belege.filter(b => !!b.datev_konto?.trim())
  const openByVendor = new Map<string, VorsteuerBelegItem[]>()

  for (const b of offene) {
    const vendorId = vendorGroupKey(b)
    openByVendor.set(vendorId, [...(openByVendor.get(vendorId) ?? []), b])
  }

  return aggregateVorsteuerKontierungsbedarfByVendor(vorsteuer).map(group => {
    const vendorOpen = openByVendor.get(group.vendorId) ?? []
    const openCategoryKeys = new Set(vendorOpen.map(categoryGroupKey).filter(Boolean))
    const currentCategoryIds = [...new Set(vendorOpen.map(b => b.category_id?.trim() || '').filter(Boolean))]
    const currentCategoryNames = [...new Set(vendorOpen.map(b => b.category_name?.trim() || '').filter(Boolean))]
    const candidates = new Map<string, VorsteuerKontierungsentscheidungCandidate & {
      sampleVendorSet: Set<string>
      sampleInvoiceSet: Set<string>
    }>()
    const candidateTargetKeys = new Set<string>()
    const addCandidate = (
      key: string,
      candidate: VorsteuerKontierungsentscheidungCandidate & {
        sampleVendorSet: Set<string>
        sampleInvoiceSet: Set<string>
      },
    ) => {
      candidates.set(key, candidate)
      candidateTargetKeys.add([
        candidate.categoryId,
        candidate.datevKonto,
        candidate.datevBuSchluessel,
      ].join('|'))
    }

    for (const b of mapped) {
      const sameVendor = vendorGroupKey(b) === group.vendorId
      const categoryKey = categoryGroupKey(b)
      const sameCategory = !!categoryKey && openCategoryKeys.has(categoryKey)
      if (!sameVendor && !sameCategory) continue

      const matchBasis = sameVendor && sameCategory
        ? 'gleicher_lieferant_und_kategorie'
        : sameVendor ? 'gleicher_lieferant' : 'gleiche_kategorie'
      const categoryId = b.category_id?.trim() || ''
      const categoryName = b.category_name?.trim() || 'Ohne Kategorienamen'
      const datevKonto = b.datev_konto?.trim() || ''
      const datevKontoName = b.datev_konto_name?.trim() || ''
      const datevBuSchluessel = b.datev_bu_schluessel?.trim() || ''
      const key = [matchBasis, categoryId, categoryName, datevKonto, datevKontoName, datevBuSchluessel].join('|')
      const candidate = candidates.get(key) ?? {
        matchBasis,
        categoryId,
        categoryName,
        datevKonto,
        datevKontoName,
        datevBuSchluessel,
        count: 0,
        sampleVendors: [],
        sampleInvoices: [],
        sampleVendorSet: new Set<string>(),
        sampleInvoiceSet: new Set<string>(),
      }

      candidate.count += 1
      if (b.vendor_name?.trim()) candidate.sampleVendorSet.add(b.vendor_name.trim())
      if (b.invoice_number?.trim()) candidate.sampleInvoiceSet.add(b.invoice_number.trim())
      addCandidate(key, candidate)
    }

    for (const ziel of kontierungsziele) {
      const categoryId = ziel.category_id?.trim() || ''
      const categoryName = ziel.category_name?.trim() || ''
      const datevKonto = ziel.datev_konto?.trim() || ''
      if (!categoryId || !categoryName || !datevKonto) continue
      const datevKontoName = ziel.datev_konto_name?.trim() || ''
      const datevBuSchluessel = ''
      const targetKey = [categoryId, datevKonto, datevBuSchluessel].join('|')
      if (candidateTargetKeys.has(targetKey)) continue
      const key = ['kontierungsziel', categoryId, categoryName, datevKonto, datevKontoName, datevBuSchluessel].join('|')
      addCandidate(key, {
        matchBasis: 'kontierungsziel',
        categoryId,
        categoryName,
        datevKonto,
        datevKontoName,
        datevBuSchluessel,
        count: 0,
        sampleVendors: [],
        sampleInvoices: [],
        sampleVendorSet: new Set<string>(),
        sampleInvoiceSet: new Set<string>(),
      })
    }

    return {
      vendorId: group.vendorId,
      vendorName: group.vendorName,
      vendorLand: group.vendorLand,
      currentCategoryId: currentCategoryIds.length === 1 ? currentCategoryIds[0] : null,
      currentCategoryName: currentCategoryNames.length === 1 ? currentCategoryNames[0] : '',
      count: group.count,
      nettoRisk: group.nettoRisk,
      ustRisk: group.ustRisk,
      primaryMappingStatus: group.primaryMappingStatus,
      categoryNames: group.categoryNames,
      candidates: [...candidates.values()]
        .map(({ sampleVendorSet, sampleInvoiceSet, ...candidate }) => ({
          ...candidate,
          sampleVendors: [...sampleVendorSet].sort((a, b) => a.localeCompare(b, 'de')).slice(0, 3),
          sampleInvoices: [...sampleInvoiceSet].sort((a, b) => a.localeCompare(b, 'de')).slice(0, 3),
        }))
        .sort((a, b) => {
          const basisRank = (c: VorsteuerKontierungsentscheidungCandidate) =>
            c.matchBasis === 'gleicher_lieferant_und_kategorie' ? 0
              : c.matchBasis === 'gleicher_lieferant' ? 1
                : c.matchBasis === 'gleiche_kategorie' ? 2 : 3
          const basisDiff = basisRank(a) - basisRank(b)
          if (basisDiff !== 0) return basisDiff
          if (b.count !== a.count) return b.count - a.count
          return a.categoryName.localeCompare(b.categoryName, 'de') || a.datevKonto.localeCompare(b.datevKonto, 'de')
        }),
      examples: vendorOpen
        .slice()
        .sort((a, b) => a.date.localeCompare(b.date) || (a.invoice_number ?? '').localeCompare(b.invoice_number ?? '', 'de'))
        .slice(0, 3)
        .map(b => ({
          date: b.date,
          invoiceNumber: b.invoice_number ?? '',
          categoryName: b.category_name ?? '',
          netto: b.netto,
          ust: b.ust_amount,
          description: b.description ?? '',
          source: b.source ?? '',
        })),
    }
  })
}

export function canExportVorsteuerKontierungsbedarf(
  vorsteuer: VorsteuerBeleglisteResponse | undefined,
): boolean {
  return vorsteuerOhneSkr04(vorsteuer).length > 0
}

export function canExportVorsteuerKontierungsentscheidung(
  vorsteuer: VorsteuerBeleglisteResponse | undefined,
  kontierungsziele: VorsteuerKontierungszielExportTarget[] = [],
): boolean {
  return buildVorsteuerKontierungsentscheidungen(vorsteuer, kontierungsziele).length > 0
}

export function buildVorsteuerKontierungsentscheidungCsv(
  vorsteuer: VorsteuerBeleglisteResponse,
  meta: { periodLabel: string },
  kontierungsziele: VorsteuerKontierungszielExportTarget[] = [],
): string {
  const entscheidungen = buildVorsteuerKontierungsentscheidungen(vorsteuer, kontierungsziele)
  const lines: string[] = [
    csvField('Kontierungsentscheidung Vorsteuer (Arbeitsliste, read-only, keine DATEV-EXTF)'),
    [csvField('Zeitraum'), csvField(meta.periodLabel)].join(';'),
    [csvField('Lieferanten mit Kontierungsbedarf'), csvField(String(entscheidungen.length))].join(';'),
    [csvField('Hinweis'), csvField('Kandidaten aus vorhandenen SKR04-Kontierungen und gueltigen Zielkategorien mit Default-SKR04-Mapping. Keine automatische Kategorie-Aenderung, keine Konto-Aenderung, keine BU-Schluessel-Ableitung, keine Steuer-KZ-Erzeugung.')].join(';'),
    '',
    csvField('Entscheidungsuebersicht'),
    [
      'Priorität', 'Lieferant', 'Land', 'Offene Belege', 'Netto Risiko abs. (EUR)', 'USt/Vorsteuer Risiko abs. (EUR)',
      'Mapping-Diagnose', 'Offene Kategorien', 'Kandidaten', 'Entscheidung Steuerberater', 'Freigabe',
    ].map(csvField).join(';'),
  ]

  entscheidungen.forEach((entscheidung, idx) => {
    lines.push([
      csvField(String(idx + 1)),
      csvField(entscheidung.vendorName),
      csvField(entscheidung.vendorLand),
      csvField(String(entscheidung.count)),
      csvField(csvNum(entscheidung.nettoRisk)),
      csvField(csvNum(entscheidung.ustRisk)),
      csvField(mappingStatusLabel(entscheidung.primaryMappingStatus)),
      csvField(entscheidung.categoryNames.join(', ')),
      csvField(String(entscheidung.candidates.length)),
      csvField(''),
      csvField(''),
    ].join(';'))
  })

  lines.push(
    '',
    csvField('Kandidaten'),
    [
      'Priorität', 'Lieferant', 'Basis', 'Kategorie-ID', 'Kategorie', 'SKR04-Konto', 'SKR04-Kontoname',
      'BU-Schlüssel', 'Beleganzahl Bestand', 'Beispiel-Lieferanten', 'Beispiel-Belege',
    ].map(csvField).join(';'),
  )

  entscheidungen.forEach((entscheidung, idx) => {
    if (entscheidung.candidates.length === 0) {
      lines.push([
        csvField(String(idx + 1)),
        csvField(entscheidung.vendorName),
        csvField('Keine Kandidaten'),
        csvField(''),
        csvField(''),
        csvField(''),
        csvField(''),
        csvField(''),
        csvField('0'),
        csvField(''),
        csvField(''),
      ].join(';'))
      return
    }

    for (const candidate of entscheidung.candidates) {
      lines.push([
        csvField(String(idx + 1)),
        csvField(entscheidung.vendorName),
        csvField(matchBasisLabel(candidate.matchBasis)),
        csvField(candidate.categoryId),
        csvField(candidate.categoryName),
        csvField(candidate.datevKonto),
        csvField(candidate.datevKontoName),
        csvField(candidate.datevBuSchluessel),
        csvField(String(candidate.count)),
        csvField(candidate.sampleVendors.join(', ')),
        csvField(candidate.sampleInvoices.join(', ')),
      ].join(';'))
    }
  })

  lines.push(
    '',
    csvField('Belegbeispiele offen'),
    [
      'Priorität', 'Lieferant', 'Datum', 'Belegnummer', 'Kategorie offen', 'Netto (EUR)', 'USt (EUR)', 'Beschreibung', 'Quelle',
    ].map(csvField).join(';'),
  )

  entscheidungen.forEach((entscheidung, idx) => {
    for (const example of entscheidung.examples) {
      lines.push([
        csvField(String(idx + 1)),
        csvField(entscheidung.vendorName),
        csvField(example.date),
        csvField(example.invoiceNumber),
        csvField(example.categoryName),
        csvField(example.netto == null ? '' : csvNum(example.netto)),
        csvField(example.ust == null ? '' : csvNum(example.ust)),
        csvField(example.description),
        csvField(example.source),
      ].join(';'))
    }
  })

  return lines.join('\r\n')
}

export function buildVorsteuerKontierungsbedarfCsv(
  vorsteuer: VorsteuerBeleglisteResponse,
  meta: { periodLabel: string },
): string {
  const offene = vorsteuerOhneSkr04(vorsteuer)
  const vendorGroups = aggregateVorsteuerKontierungsbedarfByVendor(vorsteuer)
  const lines: string[] = [
    csvField('Kontierungsbedarf Vorsteuer (Arbeitsliste, keine DATEV-EXTF)'),
    [csvField('Zeitraum'), csvField(meta.periodLabel)].join(';'),
    [csvField('Eingangsrechnungen ohne SKR04-Sachkonto'), csvField(String(offene.length))].join(';'),
    [csvField('Hinweis'), csvField('Nur aus der vorhandenen Vorsteuer-Belegliste abgeleitet. Keine Kontovorschlaege, keine Kategorie-Aenderung, keine BU-Schluessel-Ableitung.')].join(';'),
    '',
    csvField('Priorisierung nach Lieferant'),
    [
      'Priorität', 'Lieferant', 'Land', 'Belege', 'Netto gesamt (EUR)', 'USt gesamt (EUR)',
      'Netto Risiko abs. (EUR)', 'USt/Vorsteuer Risiko abs. (EUR)', 'Primäre Mapping-Diagnose',
      'Kategorie fehlt', 'Kategorie ohne SKR04-Mapping',
      'Mapping vorhanden', 'Lieferant-ID', 'Kategorien',
    ].map(csvField).join(';'),
  ]

  vendorGroups.forEach((group, idx) => {
    lines.push([
      csvField(String(idx + 1)),
      csvField(group.vendorName),
      csvField(group.vendorLand),
      csvField(String(group.count)),
      csvField(csvNum(group.netto)),
      csvField(csvNum(group.ust)),
      csvField(csvNum(group.nettoRisk)),
      csvField(csvNum(group.ustRisk)),
      csvField(mappingStatusLabel(group.primaryMappingStatus)),
      csvField(String(group.missingCategoryCount)),
      csvField(String(group.categoryWithoutSkr04MappingCount)),
      csvField(String(group.mappingPresentCount)),
      csvField(group.vendorId),
      csvField(group.categoryNames.join(', ')),
    ].join(';'))
  })

  lines.push(
    '',
    csvField('Einzelbelege'),
    [
      'Datum', 'Lieferant', 'Land', 'Belegnummer', 'Netto (EUR)', 'USt (EUR)',
      'Status', 'Kontierungsstatus', 'Mapping-Diagnose', 'Lieferant-ID',
      'Kategorie-ID', 'Kategorie', 'Kostenart', 'Beschreibung', 'Quelle',
    ].map(csvField).join(';'),
  )

  for (const b of offene) {
    lines.push([
      csvField(b.date),
      csvField(b.vendor_name),
      csvField(b.vendor_land),
      csvField(b.invoice_number),
      csvField(b.netto == null ? '' : csvNum(b.netto)),
      csvField(b.ust_amount == null ? '' : csvNum(b.ust_amount)),
      csvField(b.status_label),
      csvField(b.datev_kontierungsstatus),
      csvField(mappingStatusLabel(b.mapping_status)),
      csvField(b.vendor_id),
      csvField(b.category_id),
      csvField(b.category_name),
      csvField(b.cost_type),
      csvField(b.description),
      csvField(b.source),
    ].join(';'))
  }

  return lines.join('\r\n')
}

export function mappingStatusLabel(status: VorsteuerBelegItem['mapping_status']): string {
  if (status === 'kategorie_fehlt') return 'Kategorie fehlt'
  if (status === 'kategorie_ohne_skr04_mapping') return 'Kategorie ohne SKR04-Mapping'
  return 'Mapping vorhanden'
}

export function buildTaxPackageManifestCsv(
  data: TaxClassificationResponse,
  belegliste: BeleglisteResponse | undefined,
  vorsteuer: VorsteuerBeleglisteResponse | undefined,
  files: {
    ustvaFilename: string
    beleglisteFilename: string
    vorsteuerFilename: string
    kontierungsbedarfFilename?: string
    kontierungsentscheidungFilename?: string
    packageDescriptionFilename?: string
    advisorEmailFilename?: string
    bundlePlanFilename?: string
    ustvaExportable: boolean
    beleglisteExportable?: boolean
    vorsteuerExportable?: boolean
    kontierungsbedarfExportable?: boolean
    kontierungsentscheidungExportable?: boolean
    ossExportable?: boolean
    statusTitel: string
  },
): string {
  const period = data.period
  const work = summarizeBeleglisteWorkItems(belegliste, data.ausgang_luecke.aktuell.count)
  const kontierung = summarizeVorsteuerKontierung(vorsteuer)
  const hasKontierungsbedarf = kontierung.withoutSkr04AccountCount > 0
  const lines: string[] = [
    csvField('Steuerberater-Uebergabe Manifest (DE Steuerpaket)'),
    [csvField('Zeitraum'), csvField(periodName(period.year ?? 0, period.quarter, period.month))].join(';'),
    [csvField('Status UStVA'), csvField(files.statusTitel)].join(';'),
    [csvField('Belege gesamt'), csvField(String(data.total))].join(';'),
    [csvField('DE-UStVA blockierende offene Ausgangsumsätze'), csvField(String(data.ausgang_luecke.aktuell.count))].join(';'),
    [csvField('Belegliste AT-Ledger (nachrichtlich)'), csvField(String(work.atLedgerCount))].join(';'),
    [csvField('Belegliste OSS (nachrichtlich)'), csvField(String(work.ossCount))].join(';'),
    [csvField('Belegliste offene nicht blockierende Klärfälle'), csvField(String(work.nonBlockingOpenCount))].join(';'),
    [csvField('Ungeklärte ausländische Vorsteuer-Belege'), csvField(String(data.vorsteuer.review_auslands_ust.count))].join(';'),
    [csvField('Vorsteuer-Kontierung Eingangsrechnungen gesamt'), csvField(String(kontierung.totalCount))].join(';'),
    [csvField('Vorsteuer-Kontierung mit SKR04-Sachkonto'), csvField(String(kontierung.withSkr04AccountCount))].join(';'),
    [csvField('Vorsteuer-Kontierung ohne SKR04-Sachkonto'), csvField(String(kontierung.withoutSkr04AccountCount))].join(';'),
    [csvField('Vorsteuer-Kontierung Gegenkonto leer'), csvField(String(kontierung.emptyGegenkontoCount))].join(';'),
    [csvField('Vorsteuer-Kontierung BU-Schlüssel leer'), csvField(String(kontierung.emptyBuSchluesselCount))].join(';'),
    [csvField('Hinweis'), csvField('Manifest fuer lokal heruntergeladene Einzeldateien. Kein ZIP, keine Steuer-KZ-Ableitung, keine Belegerzeugung. Die DE-UStVA-Readiness ist getrennt von nachrichtlichen/operativen Beleglisten-Faellen zu lesen. Kontierungswerte sind Reifegrad-Hinweise fuer die Arbeitsliste, kein DATEV-EXTF-Buchungsstapel.')].join(';'),
    '',
    ['Sortierung', 'Dokumentart', 'DATEV-Belegtyp', 'Dateiname', 'Status', 'Hinweis'].map(csvField).join(';'),
  ]

  const belegCount = belegliste?.summary.total ?? 0
  const vorsteuerCount = vorsteuer?.summary.total ?? 0
  const beleglisteExportable = files.beleglisteExportable ?? belegCount > 0
  const vorsteuerExportable = files.vorsteuerExportable ?? vorsteuerCount > 0
  const kontierungsbedarfExportable = files.kontierungsbedarfExportable ?? hasKontierungsbedarf
  const kontierungsentscheidungExportable = files.kontierungsentscheidungExportable ?? hasKontierungsbedarf
  const rows = [
    {
      sort: '00',
      dokumentart: 'Sonstiges',
      typ: 'manifest',
      filename: taxPackageManifestFilename(period),
      status: 'enthalten',
      hinweis: 'Diese Datei beschreibt die Steuerberater-Uebergabe.',
    },
    {
      sort: '00.10',
      dokumentart: 'Sonstiges',
      typ: 'paketbeschreibung',
      filename: files.packageDescriptionFilename ?? taxPackageDescriptionFilename(),
      status: 'enthalten',
      hinweis: 'Read-only Paketbeschreibung fuer die Steuerberater-Uebergabe.',
    },
    {
      sort: '00.20',
      dokumentart: 'Sonstiges',
      typ: 'berater_email_entwurf',
      filename: files.advisorEmailFilename ?? taxPackageAdvisorEmailFilename(),
      status: 'enthalten',
      hinweis: 'E-Mail-Entwurf als Textdatei. Kein Mailversand durch FYNESTRA.',
    },
    {
      sort: '00.30',
      dokumentart: 'Sonstiges',
      typ: 'bundle_plan',
      filename: files.bundlePlanFilename ?? taxPackageBundlePlanFilename(period),
      status: 'enthalten',
      hinweis: 'Read-only Zielordner- und Artefaktplan ohne Drive-Schreibzugriff.',
    },
    {
      sort: '01',
      dokumentart: 'Ausgangsrechnung',
      typ: 'ausgangsrechnung',
      filename: files.beleglisteFilename,
      status: beleglisteExportable ? 'enthalten' : 'nicht enthalten',
      hinweis: beleglisteExportable ? `${belegCount} Ausgangsbelege` : 'Ausgangsrechnungen-CSV ist fuer diese Periode nicht exportierbar.',
    },
    {
      sort: '02',
      dokumentart: 'Eingangsrechnung',
      typ: 'eingangsrechnung',
      filename: files.vorsteuerFilename,
      status: vorsteuerExportable ? 'enthalten' : 'nicht enthalten',
      hinweis: vorsteuerExportable ? `${vorsteuerCount} Vorsteuer-Belege` : 'Vorsteuer-CSV ist fuer diese Periode nicht exportierbar.',
    },
    {
      sort: '03',
      dokumentart: 'Sonstiges',
      typ: 'ustva_zusammenfassung',
      filename: files.ustvaFilename,
      status: files.ustvaExportable ? 'enthalten' : 'nicht enthalten',
      hinweis: files.ustvaExportable
        ? 'UStVA-KZ-Zusammenfassung ist exportierbar.'
        : 'UStVA ist nicht exportierbar, solange die Periode nicht einreichbar ist.',
    },
    ...(hasKontierungsbedarf ? [{
      sort: '04',
      dokumentart: 'Sonstiges',
      typ: 'kontierungsbedarf_vorsteuer',
      filename: files.kontierungsbedarfFilename ?? vorsteuerKontierungsbedarfFilename(period),
      status: kontierungsbedarfExportable ? 'enthalten' : 'nicht enthalten',
      hinweis: kontierungsbedarfExportable
        ? `${kontierung.withoutSkr04AccountCount} Eingangsrechnungen ohne SKR04-Sachkonto. Arbeitsliste ohne Kontovorschlaege.`
        : 'Kontierungsbedarf-CSV ist fuer diese Periode nicht exportierbar.',
    }, {
      sort: '05',
      dokumentart: 'Sonstiges',
      typ: 'kontierungsentscheidung_vorsteuer',
      filename: files.kontierungsentscheidungFilename ?? vorsteuerKontierungsentscheidungFilename(period),
      status: kontierungsentscheidungExportable ? 'enthalten' : 'nicht enthalten',
      hinweis: kontierungsentscheidungExportable
        ? 'Read-only Entscheidungsliste mit Kandidaten aus vorhandenen SKR04-Kontierungen und gueltigen Zielkategorien.'
        : 'Kontierungsentscheidung-CSV ist fuer diese Periode nicht exportierbar.',
    }] : []),
  ]

  for (const r of rows) {
    lines.push([
      csvField(r.sort),
      csvField(r.dokumentart),
      csvField(r.typ),
      csvField(r.filename),
      csvField(r.status),
      csvField(r.hinweis),
    ].join(';'))
  }
  return lines.join('\r\n')
}

export interface TaxPackageAdvisorTextFiles {
  manifestFilename?: string
  bundlePlanFilename?: string
  ustvaFilename?: string
  beleglisteFilename?: string
  vorsteuerFilename?: string
  kontierungsbedarfFilename?: string
  kontierungsentscheidungFilename?: string
  ossFilename?: string
  packageDescriptionFilename?: string
  advisorEmailFilename?: string
  ustvaExportable?: boolean
  beleglisteExportable?: boolean
  vorsteuerExportable?: boolean
  kontierungsbedarfExportable?: boolean
  kontierungsentscheidungExportable?: boolean
  ossExportable?: boolean
  statusTitel?: string
}

function packagePeriodLabel(period: Period): string {
  return periodName(period.year ?? 0, period.quarter, period.month)
}

function advisorTextArtifacts(
  data: TaxClassificationResponse,
  belegliste: BeleglisteResponse | undefined,
  vorsteuer: VorsteuerBeleglisteResponse | undefined,
  files: TaxPackageAdvisorTextFiles,
): Array<{ label: string; filename: string; status: string }> {
  const kontierung = summarizeVorsteuerKontierung(vorsteuer)
  const hasKontierungsbedarf = kontierung.withoutSkr04AccountCount > 0
  const work = summarizeBeleglisteWorkItems(belegliste, data.ausgang_luecke.aktuell.count)
  const beleglisteExportable = files.beleglisteExportable ?? (belegliste?.summary.total ?? 0) > 0
  const vorsteuerExportable = files.vorsteuerExportable ?? (vorsteuer?.summary.total ?? 0) > 0
  const kontierungsbedarfExportable = files.kontierungsbedarfExportable ?? hasKontierungsbedarf
  const kontierungsentscheidungExportable = files.kontierungsentscheidungExportable ?? hasKontierungsbedarf
  const ossExportable = files.ossExportable ?? work.ossCount > 0
  return [
    { label: 'Paketbeschreibung', filename: files.packageDescriptionFilename ?? taxPackageDescriptionFilename(), status: 'enthalten' },
    { label: 'E-Mail-Entwurf', filename: files.advisorEmailFilename ?? taxPackageAdvisorEmailFilename(), status: 'enthalten' },
    { label: 'Bundle-Plan', filename: files.bundlePlanFilename ?? taxPackageBundlePlanFilename(data.period), status: 'enthalten' },
    { label: 'Steuerberater-Manifest', filename: files.manifestFilename ?? taxPackageManifestFilename(data.period), status: 'enthalten' },
    {
      label: 'UStVA-Zusammenfassung',
      filename: files.ustvaFilename ?? ustvaCsvFilenameFallback(data.period),
      status: files.ustvaExportable ? 'enthalten' : 'nicht enthalten - Periode noch nicht einreichbar',
    },
    {
      label: 'Ausgangsrechnungen Belegliste',
      filename: files.beleglisteFilename ?? '',
      status: beleglisteExportable ? 'enthalten' : 'nicht enthalten - Belegliste nicht exportierbar',
    },
    {
      label: 'Eingangsrechnungen Vorsteuerliste',
      filename: files.vorsteuerFilename ?? '',
      status: vorsteuerExportable ? 'enthalten' : 'nicht enthalten - Vorsteuerliste nicht exportierbar',
    },
    {
      label: 'Kontierungsbedarf Vorsteuer',
      filename: files.kontierungsbedarfFilename ?? vorsteuerKontierungsbedarfFilename(data.period),
      status: hasKontierungsbedarf
        ? kontierungsbedarfExportable ? 'enthalten' : 'nicht enthalten - Kontierungsbedarf nicht exportierbar'
        : 'nicht erforderlich',
    },
    {
      label: 'Kontierungsentscheidung Vorsteuer',
      filename: files.kontierungsentscheidungFilename ?? vorsteuerKontierungsentscheidungFilename(data.period),
      status: hasKontierungsbedarf
        ? kontierungsentscheidungExportable ? 'enthalten' : 'nicht enthalten - Kontierungsentscheidung nicht exportierbar'
        : 'nicht erforderlich',
    },
    {
      label: 'OSS-Arbeitsliste',
      filename: files.ossFilename ?? ossSummaryFilenameForPeriod(data.period) ?? '',
      status: work.ossCount > 0
        ? ossExportable ? 'enthalten - nicht amtliche BOP-CSV' : 'nicht enthalten - OSS-Arbeitsliste nicht exportierbar'
        : 'nicht erforderlich',
    },
  ]
}

function advisorTextOpenItems(
  data: TaxClassificationResponse,
  belegliste: BeleglisteResponse | undefined,
  vorsteuer: VorsteuerBeleglisteResponse | undefined,
): string[] {
  const kontierung = summarizeVorsteuerKontierung(vorsteuer)
  const work = summarizeBeleglisteWorkItems(belegliste, data.ausgang_luecke.aktuell.count)
  const open: string[] = []
  if (data.ausgang_luecke.aktuell.count > 0) {
    open.push(`${data.ausgang_luecke.aktuell.count} blockierende offene Ausgangsumsätze, netto ${csvNum(data.ausgang_luecke.aktuell.netto)} EUR`)
  }
  if (kontierung.withoutSkr04AccountCount > 0) {
    open.push(`${kontierung.withoutSkr04AccountCount} Eingangsrechnungen ohne SKR04-Sachkonto`)
  }
  if (work.atLedgerCount > 0) open.push(`${work.atLedgerCount} AT-Ledger-Belege nachrichtlich`)
  if (work.ossCount > 0) open.push(`${work.ossCount} OSS-Belege nachrichtlich, separate BZSt/BOP-Meldung`)
  if (work.nonBlockingOpenCount > 0) open.push(`${work.nonBlockingOpenCount} offene nicht blockierende Klärfälle`)
  if (open.length === 0) open.push('Keine offenen Punkte aus den aktuellen Steuerpaket-Arbeitslisten.')
  return open
}

export function buildTaxPackageDescriptionText(
  data: TaxClassificationResponse,
  belegliste: BeleglisteResponse | undefined,
  vorsteuer: VorsteuerBeleglisteResponse | undefined,
  files: TaxPackageAdvisorTextFiles = {},
): string {
  const period = data.period
  const folder = dePackageFolder(period)
  const kontierung = summarizeVorsteuerKontierung(vorsteuer)
  const artifacts = advisorTextArtifacts(data, belegliste, vorsteuer, files)
  const openItems = advisorTextOpenItems(data, belegliste, vorsteuer)
  const lines = [
    'FYNESTRA Steuerpaket - Paketbeschreibung',
    '',
    `Zielpaket: ${folder}`,
    `Zeitraum: ${packagePeriodLabel(period)}`,
    `UStVA-Status: ${files.statusTitel ?? 'Unbekannt'}`,
    `Schreibmodus: Arbeitslisten aus FYNESTRA-Daten; ZIP/Drive-Ablage nur über die separaten bestätigten Übergabe-Aktionen.`,
    '',
    'Enthaltene und geplante Unterlagen',
    ...artifacts.map(a => `- ${a.label}: ${a.filename || '(kein Dateiname)'} - ${a.status}`),
    '',
    'Datenstand',
    `- Ausgangsbelege in Belegliste: ${belegliste?.summary.total ?? 0}`,
    `- Eingangs-/Vorsteuerbelege: ${vorsteuer?.summary.total ?? 0}`,
    `- Vorsteuerbelege mit SKR04-Sachkonto: ${kontierung.withSkr04AccountCount}`,
    `- Vorsteuerbelege ohne SKR04-Sachkonto: ${kontierung.withoutSkr04AccountCount}`,
    `- OSS-Belege: ${data.ustva.oss.count}`,
    '',
    'Offene Punkte / Hinweise',
    ...openItems.map(item => `- ${item}`),
    '',
    'Grenzen dieses Exports',
    '- Dieses Paket erzeugt Arbeitslisten und Übergabeunterlagen, aber keinen DATEV-EXTF-Buchungsstapel.',
    '- Beleg-PDFs werden in diesem Schritt nicht kopiert.',
    '- OSS ist eine Arbeitsliste und keine amtliche BOP-Importdatei.',
    '- Fachliche Endkontrolle durch die Steuerberaterin bleibt empfohlen.',
  ]
  return lines.join('\r\n')
}

export function buildTaxPackageAdvisorEmailText(
  data: TaxClassificationResponse,
  belegliste: BeleglisteResponse | undefined,
  vorsteuer: VorsteuerBeleglisteResponse | undefined,
  files: TaxPackageAdvisorTextFiles = {},
): string {
  const period = data.period
  const folder = dePackageFolder(period)
  const artifacts = advisorTextArtifacts(data, belegliste, vorsteuer, files)
  const openItems = advisorTextOpenItems(data, belegliste, vorsteuer)
  const lines = [
    `Betreff: Steuerpaket ${folder}`,
    '',
    'Hallo,',
    '',
    `anbei das FYNESTRA-Steuerpaket für ${packagePeriodLabel(period)}.`,
    `Status laut FYNESTRA: ${files.statusTitel ?? 'Unbekannt'}.`,
    '',
    'Enthaltene Unterlagen:',
    ...artifacts.filter(a => a.status.startsWith('enthalten')).map(a => `- ${a.filename} (${a.label})`),
    '',
    'Offene Punkte / Hinweise:',
    ...openItems.map(item => `- ${item}`),
    '',
    'Wichtige Grenzen:',
    '- FYNESTRA erzeugt keine Beleg-PDFs oder Steuer-KZ; ZIP/Drive-Ablage erfolgt nur über die separaten bestätigten Übergabe-Aktionen.',
    '- Die CSVs sind Arbeitslisten/Übergabeunterlagen, kein DATEV-EXTF-Buchungsstapel.',
    '- OSS/BOP und AT-UVA bleiben separate fachliche Folgeprozesse, soweit im Paket markiert.',
    '',
    'Viele Grüße',
  ]
  return lines.join('\r\n')
}

type BundlePlanRequirement = 'muss' | 'optional' | 'legacy'
type BundlePlanStatus = 'enthalten' | 'geplant' | 'fehlt' | 'nicht_erforderlich'

interface BundlePlanRow {
  sort: string
  zielordner: string
  artefakt: string
  datevBelegtyp: string
  dateiname: string
  requirement: BundlePlanRequirement
  status: BundlePlanStatus
  quelle: string
  hinweis: string
}

function monthName(month: number | null | undefined): string {
  if (!month) return ''
  const names = [
    'Januar', 'Februar', 'Maerz', 'April', 'Mai', 'Juni',
    'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember',
  ]
  return names[month - 1] ?? ''
}

function dePackageFolder(period: Period): string {
  if (period.year != null && period.month != null) {
    return `${period.year}-${String(period.month).padStart(2, '0')}_${monthName(period.month)}_Steuerpaket_DE`
  }
  if (period.year != null && period.quarter != null) return `${period.year}-Q${period.quarter}_Steuerpaket_DE`
  if (period.year != null) return `${period.year}_Steuerpaket_DE`
  return 'Steuerpaket_DE'
}

function atPackageFolder(period: Period): string {
  if (period.year != null && period.quarter != null) return `${period.year}-Q${period.quarter}_Steuerpaket_AT`
  if (period.year != null && period.month != null) return `${period.year}-${String(period.month).padStart(2, '0')}_Steuerpaket_AT`
  if (period.year != null) return `${period.year}_Steuerpaket_AT`
  return 'Steuerpaket_AT'
}

function addBundlePlanRow(rows: BundlePlanRow[], row: BundlePlanRow): void {
  rows.push(row)
}

export function buildTaxPackageBundlePlanCsv(
  packageType: 'de_paket' | 'at_uva',
  data: TaxClassificationResponse,
  belegliste: BeleglisteResponse | undefined,
  vorsteuer: VorsteuerBeleglisteResponse | undefined,
  files: {
    ustvaFilename?: string
    beleglisteFilename?: string
    vorsteuerFilename?: string
    manifestFilename?: string
    bundlePlanFilename?: string
    ossFilename?: string
    atFilename?: string
    kontierungsbedarfFilename?: string
    kontierungsentscheidungFilename?: string
    packageDescriptionFilename?: string
    advisorEmailFilename?: string
    ustvaExportable?: boolean
    beleglisteExportable?: boolean
    vorsteuerExportable?: boolean
    kontierungsbedarfExportable?: boolean
    kontierungsentscheidungExportable?: boolean
    ossExportable?: boolean
    atExportable?: boolean
    statusTitel?: string
  } = {},
): string {
  const period = data.period
  const folder = packageType === 'at_uva' ? atPackageFolder(period) : dePackageFolder(period)
  const belegCount = belegliste?.summary.total ?? 0
  const vorsteuerCount = vorsteuer?.summary.total ?? 0
  const work = summarizeBeleglisteWorkItems(belegliste, data.ausgang_luecke.aktuell.count)
  const kontierung = summarizeVorsteuerKontierung(vorsteuer)
  const hasKontierungsbedarf = kontierung.withoutSkr04AccountCount > 0
  const beleglisteExportable = files.beleglisteExportable ?? belegCount > 0
  const vorsteuerExportable = files.vorsteuerExportable ?? vorsteuerCount > 0
  const kontierungsbedarfExportable = files.kontierungsbedarfExportable ?? hasKontierungsbedarf
  const kontierungsentscheidungExportable = files.kontierungsentscheidungExportable ?? hasKontierungsbedarf
  const ossExportable = files.ossExportable ?? work.ossCount > 0
  const rows: BundlePlanRow[] = []

  addBundlePlanRow(rows, {
    sort: '00.00',
    zielordner: folder,
    artefakt: 'Bundle-Plan',
    datevBelegtyp: 'sonstiges',
    dateiname: files.bundlePlanFilename ?? taxPackageBundlePlanFilename(period),
    requirement: 'muss',
    status: 'enthalten',
    quelle: 'FYNESTRA /tax-package',
    hinweis: 'Arbeitsplan aus FYNESTRA-Daten. Drive wird nur ueber die separate bestaetigte Upload-Aktion beschrieben.',
  })

  if (packageType === 'at_uva') {
    addBundlePlanRow(rows, {
      sort: '00.10',
      zielordner: folder,
      artefakt: 'AT-Zusammenfassung',
      datevBelegtyp: 'sonstiges',
      dateiname: '00_AT-ZUSAMMENFASSUNG.xlsx',
      requirement: 'muss',
      status: 'fehlt',
      quelle: 'noch nicht angebunden',
      hinweis: 'Legacy-Referenz ist XLSX. Die neue App erzeugt aktuell nur eine AT-Arbeitsliste als CSV.',
    })
    addBundlePlanRow(rows, {
      sort: '00.20',
      zielordner: folder,
      artefakt: 'AT-Rechnungsliste (Steuerberatung AT)',
      datevBelegtyp: 'ausgangsrechnung',
      dateiname: files.atFilename ?? (period.year != null && period.quarter != null ? atLedgerFilename(period.year, period.quarter) : ''),
      requirement: 'muss',
      status: files.atExportable ? 'enthalten' : 'fehlt',
      quelle: files.atExportable ? 'AT-Ledger Export' : 'AT-Ledger leer oder nicht angebunden',
      hinweis: files.atExportable
        ? 'CSV-Arbeitsliste ersetzt die Legacy-XLSX noch nicht vollstaendig.'
        : 'AT-Paket bleibt unvollstaendig, bis AT-Umsaetze/AT-Ledger vorhanden sind.',
    })
    for (const [sort, zielordner, artefakt] of [
      ['01.00', '01_AT-Einnahmen', 'AT-Einnahmen Belege'],
      ['02.00', '02_Steuerberater-Honorar', 'Steuerberater-Honorar AT'],
      ['03.00', '03_Sonstiges', 'Sonstige AT-Unterlagen'],
    ] as const) {
      addBundlePlanRow(rows, {
        sort,
        zielordner,
        artefakt,
        datevBelegtyp: zielordner === '01_AT-Einnahmen' ? 'ausgangsrechnung' : 'sonstiges',
        dateiname: '',
        requirement: 'optional',
        status: 'geplant',
        quelle: 'Drive-Belege spaeter',
        hinweis: 'Zielordner aus bestehendem AT-Paket. Dieser Export plant nur die Struktur.',
      })
    }
  } else {
    addBundlePlanRow(rows, {
      sort: '00.10',
      zielordner: folder,
      artefakt: 'Paketbeschreibung',
      datevBelegtyp: 'sonstiges',
      dateiname: files.packageDescriptionFilename ?? taxPackageDescriptionFilename(),
      requirement: 'muss',
      status: 'enthalten',
      quelle: 'FYNESTRA Text-Export',
      hinweis: 'Read-only Paketbeschreibung aus Manifestdaten, ohne Drive-Schreibzugriff.',
    })
    addBundlePlanRow(rows, {
      sort: '00.20',
      zielordner: folder,
      artefakt: 'E-Mail an Steuerberaterin',
      datevBelegtyp: 'sonstiges',
      dateiname: files.advisorEmailFilename ?? taxPackageAdvisorEmailFilename(),
      requirement: 'muss',
      status: 'enthalten',
      quelle: 'FYNESTRA Text-Export',
      hinweis: 'E-Mail-Entwurf als Textdatei. Kein Mailversand in diesem Bundle-Plan.',
    })
    addBundlePlanRow(rows, {
      sort: '00.30',
      zielordner: folder,
      artefakt: 'Steuerberater-Manifest',
      datevBelegtyp: 'manifest',
      dateiname: files.manifestFilename ?? taxPackageManifestFilename(period),
      requirement: 'muss',
      status: 'enthalten',
      quelle: 'FYNESTRA CSV-Export',
      hinweis: 'Bereits als CSV in der neuen App vorhanden.',
    })
    addBundlePlanRow(rows, {
      sort: '00.40',
      zielordner: folder,
      artefakt: 'Steuer-Zusammenfassung',
      datevBelegtyp: 'sonstiges',
      dateiname: files.ustvaFilename ?? ustvaCsvFilenameFallback(period),
      requirement: 'muss',
      status: files.ustvaExportable ? 'enthalten' : 'fehlt',
      quelle: files.ustvaExportable ? 'UStVA-CSV' : 'UStVA noch nicht abgabereif',
      hinweis: files.ustvaExportable
        ? `Status: ${files.statusTitel ?? 'exportierbar'}. CSV statt Legacy-XLSX.`
        : 'Pflichtartefakt bleibt gesperrt, solange die Periode nicht einreichbar ist.',
    })
    addBundlePlanRow(rows, {
      sort: '00.50',
      zielordner: folder,
      artefakt: 'Belege-Mapping Steuerberater',
      datevBelegtyp: 'sonstiges',
      dateiname: `DE_00_BELEGE_MAPPING_Steuerberater-DE_${periodPrefix(period)}.csv`,
      requirement: 'muss',
      status: 'geplant',
      quelle: 'Belegliste + Vorsteuerliste',
      hinweis: 'Legacy-XLSX wird zunaechst als CSV-Plan aus bestehenden Einzelbeleglisten modelliert.',
    })
    addBundlePlanRow(rows, {
      sort: '01.00',
      zielordner: '01_Einnahmen/WooCommerce-Rechnungen',
      artefakt: 'Ausgangsrechnungen Belegliste',
      datevBelegtyp: 'ausgangsrechnung',
      dateiname: files.beleglisteFilename ?? '',
      requirement: 'muss',
      status: beleglisteExportable ? 'enthalten' : 'fehlt',
      quelle: 'Ausgangsrechnungen-CSV',
      hinweis: beleglisteExportable ? `${belegCount} Ausgangsbelege. CSV verweist auf Beleg-Pfade, kopiert aber keine PDFs.` : 'Ausgangsrechnungen-CSV ist fuer diese Periode nicht exportierbar.',
    })
    addBundlePlanRow(rows, {
      sort: '02.00',
      zielordner: '02_Ausgaben',
      artefakt: 'Eingangsrechnungen Vorsteuerliste',
      datevBelegtyp: 'eingangsrechnung',
      dateiname: files.vorsteuerFilename ?? '',
      requirement: 'muss',
      status: vorsteuerExportable ? 'enthalten' : 'fehlt',
      quelle: 'Vorsteuer-CSV',
      hinweis: vorsteuerExportable ? `${vorsteuerCount} Vorsteuer-Belege. Fachliche Unterordner werden spaeter aus Kategorie/Vendor abgeleitet.` : 'Vorsteuer-CSV ist fuer diese Periode nicht exportierbar.',
    })
    for (const [sort, filename, label] of [
      ['03.10', `DE_FYRST_${periodPrefix(period)}_Girokonto_Kontoauszug.csv`, 'FYRST Girokonto Kontoauszug'],
      ['03.20', `DE_Stripe_${periodPrefix(period)}_Zahlungseingang.csv`, 'Stripe Zahlungseingang'],
      ['03.30', `DE_Stripe_${periodPrefix(period)}_Uebersicht.xlsx`, 'Stripe Übersicht'],
      ['03.40', `DE_PayPal_${periodPrefix(period)}_Zahlungseingang.csv`, 'PayPal Zahlungseingang'],
      ['03.50', `DE_PayPal_${periodPrefix(period)}_Uebersicht.xlsx`, 'PayPal Übersicht'],
    ] as const) {
      addBundlePlanRow(rows, {
        sort,
        zielordner: '03_Bankbelege',
        artefakt: label,
        datevBelegtyp: 'sonstiges',
        dateiname: filename,
        requirement: filename.includes('FYRST') ? 'muss' : 'optional',
        status: 'fehlt',
        quelle: 'Bank-/Payment-Importer noch nicht als Paketdatei angebunden',
        hinweis: 'Bestehende neue App validiert FYRST-Drafts, erzeugt aber noch keine physische Bankbeleg-Datei im Paket.',
      })
    }
    addBundlePlanRow(rows, {
      sort: '04.00',
      zielordner: '04_OSS',
      artefakt: 'OSS-Arbeitsliste',
      datevBelegtyp: 'sonstiges',
      dateiname: files.ossFilename ?? ossSummaryFilenameForPeriod(period) ?? '',
      requirement: 'optional',
      status: work.ossCount > 0 ? ossExportable ? 'enthalten' : 'fehlt' : 'nicht_erforderlich',
      quelle: work.ossCount > 0 ? ossExportable ? 'OSS-Arbeitsliste CSV' : 'OSS-Arbeitsliste nicht exportierbar' : 'keine OSS-Belege',
      hinweis: 'Nicht amtliche BOP-CSV. Amtlicher OSS-Export bleibt eigener Folgeslice.',
    })
    addBundlePlanRow(rows, {
      sort: '05.00',
      zielordner: '05_Offene-Posten',
      artefakt: 'Offene Posten und Kontierungsbedarf',
      datevBelegtyp: 'sonstiges',
      dateiname: files.kontierungsbedarfFilename ?? vorsteuerKontierungsbedarfFilename(period),
      requirement: hasKontierungsbedarf ? 'muss' : 'optional',
      status: hasKontierungsbedarf ? kontierungsbedarfExportable ? 'enthalten' : 'fehlt' : 'nicht_erforderlich',
      quelle: hasKontierungsbedarf ? kontierungsbedarfExportable ? 'Kontierungsbedarf-CSV' : 'Kontierungsbedarf nicht exportierbar' : 'keine offenen Vorsteuer-Kontierungsfaelle',
      hinweis: hasKontierungsbedarf
        ? kontierungsbedarfExportable
          ? `${kontierung.withoutSkr04AccountCount} Eingangsrechnungen ohne SKR04-Sachkonto.`
          : 'Kontierungsbedarf-CSV ist fuer diese Periode nicht exportierbar.'
        : 'Keine separate Arbeitsliste erforderlich.',
    })
    addBundlePlanRow(rows, {
      sort: '05.10',
      zielordner: '05_Offene-Posten',
      artefakt: 'Kontierungsentscheidung Vorsteuer',
      datevBelegtyp: 'sonstiges',
      dateiname: files.kontierungsentscheidungFilename ?? vorsteuerKontierungsentscheidungFilename(period),
      requirement: hasKontierungsbedarf ? 'muss' : 'optional',
      status: hasKontierungsbedarf ? kontierungsentscheidungExportable ? 'enthalten' : 'fehlt' : 'nicht_erforderlich',
      quelle: hasKontierungsbedarf ? kontierungsentscheidungExportable ? 'Kontierungsentscheidung-CSV' : 'Kontierungsentscheidung nicht exportierbar' : 'keine offenen Vorsteuer-Kontierungsfaelle',
      hinweis: hasKontierungsbedarf
        ? kontierungsentscheidungExportable
          ? 'Read-only Kandidaten aus vorhandenen SKR04-Kontierungen.'
          : 'Kontierungsentscheidung-CSV ist fuer diese Periode nicht exportierbar.'
        : 'Keine separate Entscheidungsliste erforderlich.',
    })
    addBundlePlanRow(rows, {
      sort: '06.10',
      zielordner: '06_Datev-Upload/01_Rechnungseingang',
      artefakt: 'DATEV Eingangsrechnungen',
      datevBelegtyp: 'eingangsrechnung',
      dateiname: files.vorsteuerFilename ?? '',
      requirement: 'muss',
      status: vorsteuerExportable ? 'geplant' : 'fehlt',
      quelle: 'Vorsteuer-Belegliste mit Beleg-Pfad',
      hinweis: 'Plan fuer spaeteres PDF-Kopieren. Dieser Slice kopiert keine Belege.',
    })
    addBundlePlanRow(rows, {
      sort: '06.20',
      zielordner: '06_Datev-Upload/02_Rechnungsausgang',
      artefakt: 'DATEV Ausgangsrechnungen',
      datevBelegtyp: 'ausgangsrechnung',
      dateiname: files.beleglisteFilename ?? '',
      requirement: 'muss',
      status: beleglisteExportable ? 'geplant' : 'fehlt',
      quelle: 'Ausgangsrechnungen-Belegliste mit Beleg-Pfad',
      hinweis: 'Plan fuer spaeteres PDF-Kopieren. Dieser Slice kopiert keine Belege.',
    })
    addBundlePlanRow(rows, {
      sort: '06.30',
      zielordner: '06_Datev-Upload/03_Sonstige',
      artefakt: 'DATEV Sonstige Unterlagen',
      datevBelegtyp: 'sonstiges',
      dateiname: files.manifestFilename ?? taxPackageManifestFilename(period),
      requirement: 'muss',
      status: 'geplant',
      quelle: 'Manifest, UStVA, OSS, Bankbelege',
      hinweis: 'Sammelziel fuer Unterlagen ohne Eingangs-/Ausgangsrechnungscharakter.',
    })
    addBundlePlanRow(rows, {
      sort: '07.00',
      zielordner: '07_Eigenbelege',
      artefakt: 'Eigenbelege',
      datevBelegtyp: 'eingangsrechnung',
      dateiname: '',
      requirement: 'optional',
      status: 'fehlt',
      quelle: 'Eigenbeleg-Erzeugung noch nicht angebunden',
      hinweis: 'Legacy-Pakete enthalten PDFs. Neue App plant diesen Ordner, erzeugt aber keine Eigenbelege.',
    })
  }

  const lines = [
    csvField(packageType === 'at_uva' ? 'AT-Steuerpaket Bundle-Plan' : 'DE-Steuerpaket Bundle-Plan'),
    [csvField('Zielpaket'), csvField(folder)].join(';'),
    [csvField('Zeitraum'), csvField(periodName(period.year ?? 0, period.quarter, period.month))].join(';'),
    [csvField('Schreibmodus'), csvField('Arbeitslisten aus FYNESTRA-Daten; ZIP/Drive-Ablage nur ueber separate bestaetigte Uebergabe-Aktionen')].join(';'),
    '',
    ['Sortierung', 'Zielordner', 'Artefakt', 'DATEV-Belegtyp', 'Dateiname', 'Pflicht', 'Status', 'Quelle', 'Hinweis'].map(csvField).join(';'),
  ]
  for (const row of rows.sort((a, b) => a.sort.localeCompare(b.sort))) {
    lines.push([
      csvField(row.sort),
      csvField(row.zielordner),
      csvField(row.artefakt),
      csvField(row.datevBelegtyp),
      csvField(row.dateiname),
      csvField(row.requirement),
      csvField(row.status),
      csvField(row.quelle),
      csvField(row.hinweis),
    ].join(';'))
  }
  return lines.join('\r\n')
}

function ustvaCsvFilenameFallback(period: Period): string {
  const base = '03_Sonstiges_UStVA-Zusammenfassung'
  if (period.month != null && period.year != null) {
    return `${period.year}-${String(period.month).padStart(2, '0')}_${base}.csv`
  }
  if (period.quarter != null && period.year != null) return `${period.year}-Q${period.quarter}_${base}.csv`
  if (period.year != null) return `${period.year}_${base}.csv`
  return `gesamt_${base}.csv`
}

export function canExportYearWorkspace(
  data: TaxClassificationResponse | undefined,
  belegliste: BeleglisteResponse | undefined,
  vorsteuer: VorsteuerBeleglisteResponse | undefined,
): boolean {
  return !!data && data.period.year != null && data.period.quarter == null && data.period.month == null
    && (data.total > 0 || (belegliste?.summary.total ?? 0) > 0 || (vorsteuer?.summary.total ?? 0) > 0)
}

export function buildYearWorkspaceManifestCsv(
  data: TaxClassificationResponse,
  belegliste: BeleglisteResponse | undefined,
  vorsteuer: VorsteuerBeleglisteResponse | undefined,
): string {
  const year = data.period.year ?? 0
  return [
    csvField('Jahresabschluss-Arbeitsmappe (Manifest, nicht EÜR-Abgabe)'),
    [csvField('Zeitraum'), csvField(periodName(year))].join(';'),
    [csvField('Belege gesamt'), csvField(String(data.total))].join(';'),
    [csvField('Klassifiziert'), csvField(String(data.classified))].join(';'),
    [csvField('Offen'), csvField(String(data.unclassified))].join(';'),
    [csvField('Ausgangs-Belegliste'), csvField(String(belegliste?.summary.total ?? 0))].join(';'),
    [csvField('Vorsteuer-Belegliste'), csvField(String(vorsteuer?.summary.total ?? 0))].join(';'),
    [csvField('Vorsteuer KZ 66 EUR'), csvField(csvNum(vorsteuer?.summary.kz66_total ?? 0))].join(';'),
    [csvField('Hinweis'), csvField('Dieses Paket sammelt echte Jahres-Arbeitslisten. Die finale EÜR/Jahresabschluss-Erklärung ist noch nicht angebunden.')].join(';'),
  ].join('\r\n')
}

export function yearWorkspaceManifestFilename(year: number): string {
  return `Jahresabschluss-Arbeitsmappe_${year}.csv`
}
