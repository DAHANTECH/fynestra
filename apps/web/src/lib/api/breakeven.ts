import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { apiClient } from './client'
import type { FreqOverride } from '@/lib/breakeven/freq'

// Break-Even-Kostenlisten (Phase 2 / Slice 2 Backend, Slice 3 UI). Persistiert die vom Nutzer
// editierbaren Firmen-Fixkosten (je Jahr) und privaten Ausgaben (Monat) in SQLite (Migration 030).
// Die Engine-/Schwellen-Mathematik liegt rein im Frontend (lib/breakeven) - diese API haelt nur
// die persistente Datenwahrheit.

/** Eine gespeicherte Firmen-Fixkostenzeile, wie sie das Backend zurueckgibt. */
export interface FirmCost {
  id: string
  name: string
  category: string
  /** Euro / Monat je Jahr (Float). */
  m24: number
  m25: number
  m26: number
  active: boolean
  /** manuell-einmalig (zaehlt nicht als laufende Last). */
  once: boolean
  /** Vorsteuer abzugsfaehig (DE-Rechnung mit 19 % USt). Editierbar (F3); treibt firmVstMon. */
  vst: boolean
  /** Kostenart fuer Hebel-/Entscheidungslogik: pflicht|delivery|revenue|nice. */
  ctrl: CostCtrl
  /** Expliziter Rhythmus-Override (B4): '' = auto (freqOf), sonst harter M/J/1x-Wert. */
  freq_override: FreqOverride
  /** stabiler Join-Schluessel in die statische Referenz (breakevenData). '' = Custom-Posten. */
  mkey: string
  /** Echte Monatsreihen je Jahr (Migration 090): {"24":[...],"25":[...],"26":[...]}. Optional/
   *  leer = keine echten Monatsdaten (Frontend faellt auf Legacy FIRM_MONTHLY bzw. Flachverteilung
   *  zurueck). Wird per Backfill gefuellt, nicht ueber die normalen Edit-Endpunkte. */
  month_amounts?: Record<string, number[]>
  position: number
  created_at: string
  updated_at: string | null
}

/** Kostenart-Steuerung (byte-treu zu FIRM_VAL/defFirm). */
export type CostCtrl = 'pflicht' | 'delivery' | 'revenue' | 'nice'

/** Eine gespeicherte private Ausgabenzeile. */
export interface PrivCost {
  id: string
  name: string
  /** Euro / Monat (Float). */
  amt: number
  active: boolean
  /** Echte Monatsreihen je Jahr (Migration 091): {"24":[...],"25":[...],"26":[...]}. Optional/leer =
   *  keine echten Monatsdaten (Sparkline faellt auf die Flachverteilung amt zurueck). Wird per
   *  Backfill gefuellt, nicht ueber die normalen Edit-Endpunkte (analog Firma month_amounts). */
  month_amounts?: Record<string, number[]>
  position: number
  created_at: string
  updated_at: string | null
}

/** POST/PUT-Body Firma (position vergibt das Backend). ctrl/mkey sind KEINE Body-Felder:
 *  beim Anlegen Default ctrl='nice'/mkey='', ein PUT laesst beide unangetastet (Rename
 *  erhaelt die Referenz-Bindung). */
export interface FirmCostBody {
  name: string
  category: string
  m24: number
  m25: number
  m26: number
  active: boolean
  once: boolean
  vst: boolean
}

/** Seed-Zeile Firma (Erstbefuellung aus breakevenData.defFirm - inkl. ctrl/mkey). */
export interface FirmSeedRow {
  name: string
  category: string
  m24: number
  m25: number
  m26: number
  active: boolean
  once: boolean
  ctrl: CostCtrl
  mkey: string
  vst: boolean
}

/** Seed-Zeile Privat (Erstbefuellung aus breakevenData.defPriv). */
export interface PrivSeedRow {
  name: string
  amt: number
  active: boolean
}

/** POST/PUT-Body Privat. */
export interface PrivCostBody {
  name: string
  amt: number
  active: boolean
}

/** Break-even-spezifische Parameter (031, Singleton). Hebesatz/GewSt-an liegen NICHT hier -
 *  die liest das Frontend kanonisch aus company_profile (keine zweite Wahrheit). */
export interface BreakevenSetting {
  marge_pct: number
  wunsch_mon: number
  verheiratet: boolean
  kinder: number
  /** Kirchensteuersatz in % (0 = nicht Mitglied, sonst 8 oder 9). */
  kist_satz: number
  soli_on: boolean
  ust_satz: number
  ust_mode: 'netto' | 'brutto'
  updated_at?: string | null
}

/** PUT-Body: partielles Update (nur gesetzte Felder werden geschrieben). */
export type BreakevenSettingBody = Partial<Omit<BreakevenSetting, 'updated_at'>>

export const FIRM_KEY = ['breakeven', 'firm-costs']
export const PRIV_KEY = ['breakeven', 'priv-costs']
export const SETTING_KEY = ['breakeven', 'setting']
/** mutationKey fuer alle Schreiber des Singleton breakeven_setting (ParameterPanel + HeroFlow-
 *  Entnahme). Erlaubt useIsMutating()-Serialisierung gegen konkurrierende Settings-Writes. */
export const SETTING_MUTATION_KEY = ['breakeven', 'setting', 'write']

// Konvergenz-Disziplin (modulweit): ALLE Schreiber invalidieren ihre Liste in onSettled, NICHT
// onSuccess. Begruendung: committet der Server, geht aber die Antwort verloren (Timeout/Abbruch),
// liefe bei onSuccess KEIN Refetch -> der Cache bliebe stale waehrend der Server den neuen Wert
// haelt (Divergenz). onSettled feuert auf Erfolg UND Fehler -> der Cache konvergiert immer zur
// Server-Wahrheit. (Reorder ist zusaetzlich optimistisch: onMutate/onError-Rollback + onSettled.)

// ---- Firmen-Fixkosten ----

export function useFirmCostsQuery() {
  return useQuery({
    // audit_synced (optional): Server-Marker, ob der Kostenabgleich in dieser DB schon
    // vermerkt ist. useBreakevenAuditSync gated darauf (EINE Wahrheit, kein Resurrect). Optional,
    // weil die optimistischen Cache-Updates der Listen nur { items } setzen - der Sync-Hook liest
    // den Wert nur beim ersten Server-Load (vor jeder Bearbeitung).
    queryKey: FIRM_KEY,
    queryFn: ({ signal }) => apiClient.get<{ items: FirmCost[]; audit_synced?: boolean }>('/breakeven/firm-costs', signal),
  })
}

export function useAddFirmCost() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: FirmCostBody) => apiClient.post<{ item: FirmCost }>('/breakeven/firm-costs', body),
    onSettled: () => qc.invalidateQueries({ queryKey: FIRM_KEY }),
  })
}

/** PUT-Body Firma: NUR die editierbaren Datenfelder. Die Flags active/once/vst sind bewusst NICHT
 *  enthalten - sie werden ausschliesslich ueber ihre fokussierten Endpoints geschrieben
 *  (useSetFirmActiveBulk / useToggleFirmOnce / useToggleFirmVst), damit ein Zeilen-Edit keinen
 *  gleichzeitigen Flag-Toggle ueberschreibt (Lost-Update). Server macht ein partielles Update
 *  (exclude_unset). */
export type FirmCostDataBody = Omit<FirmCostBody, 'active' | 'once' | 'vst'>

export function useUpdateFirmCost() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: FirmCostDataBody }) =>
      apiClient.put<{ item: FirmCost }>(`/breakeven/firm-costs/${id}`, body),
    onSettled: () => qc.invalidateQueries({ queryKey: FIRM_KEY }),
  })
}

export function useDeleteFirmCost() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => apiClient.delete<{ deleted: boolean }>(`/breakeven/firm-costs/${id}`),
    onSettled: () => qc.invalidateQueries({ queryKey: FIRM_KEY }),
  })
}

/** Aktiv-Schreiber der Firmen-Fixkosten (Master-"Alle aktiv"-Toggle UND Einzelzeilen-Checkbox,
 *  beide via Bulk-PATCH mit 1..n ids, eine Transaktion). Traegt SETTING-artigen mutationKey, damit
 *  alle active-Writes ueber useIsMutating() serialisiert werden: solange irgendein active-Write
 *  laeuft, sperren die Controls (Master + alle Zeilen) - so kann KEIN zweiter active-Write (egal
 *  ob bulk-vs-einzel oder einzel-vs-master, in beliebiger Reihenfolge) destruktiv dagegen rennen
 *  (last-writer-wins auf der active-Spalte). Invariante statt Einzelfall-Guard. */
export const FIRM_ACTIVE_MUTATION_KEY = ['breakeven', 'firm-costs', 'active', 'write']

export function useSetFirmActiveBulk() {
  const qc = useQueryClient()
  return useMutation({
    mutationKey: FIRM_ACTIVE_MUTATION_KEY,
    mutationFn: ({ ids, active }: { ids: string[]; active: boolean }) =>
      apiClient.patch<{ updated: number }>('/breakeven/firm-costs/active', { ids, active }),
    // Optimistische Konvergenz: active sofort in den Cache schreiben, damit alle Consumer (Summen/
    // Schwellen/Dashboard) live folgen statt erst beim onSettled-Refetch; cancelQueries verhindert,
    // dass ein laufender Refetch den optimistischen Stand ueberschreibt; onError rollt zurueck.
    onMutate: async ({ ids, active }) => {
      await qc.cancelQueries({ queryKey: FIRM_KEY })
      const prev = qc.getQueryData<{ items: FirmCost[] }>(FIRM_KEY)
      const idSet = new Set(ids)
      qc.setQueryData<{ items: FirmCost[] }>(FIRM_KEY, (old) =>
        old ? { items: old.items.map((it) => (idSet.has(it.id) ? { ...it, active } : it)) } : old)
      return { prev }
    },
    onError: (_e, _v, ctx) => { if (ctx?.prev) qc.setQueryData(FIRM_KEY, ctx.prev) },
    onSettled: () => qc.invalidateQueries({ queryKey: FIRM_KEY }),
  })
}

/** Fokussiertes Toggle des once-Flags (PATCH, beruehrt keine m-Werte -> kein Lost-Update
 *  gegen einen gleichzeitigen Zeilen-Edit). */
export function useToggleFirmOnce() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, once }: { id: string; once: boolean }) =>
      apiClient.patch<{ item: FirmCost }>(`/breakeven/firm-costs/${id}/once`, { once }),
    onSettled: () => qc.invalidateQueries({ queryKey: FIRM_KEY }),
  })
}

/** Fokussiertes Toggle des vst-Flags (Vorsteuer abzugsfaehig) - PATCH, beruehrt NUR die vst-
 *  Spalte (kein Lost-Update gegen einen gleichzeitigen Zeilen-Edit, gleiche Disziplin wie once). */
export function useToggleFirmVst() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, vst }: { id: string; vst: boolean }) =>
      apiClient.patch<{ item: FirmCost }>(`/breakeven/firm-costs/${id}/vst`, { vst }),
    onSettled: () => qc.invalidateQueries({ queryKey: FIRM_KEY }),
  })
}

/** Fokussiertes Setzen des Rhythmus-Overrides (B4) - PATCH, beruehrt NUR die freq_override-Spalte
 *  (kein Lost-Update, gleiche fokussierte Disziplin wie once/vst). Optimistisch: schreibt den Wert
 *  sofort in den Cache (Badge + Typ-Filter reagieren live), rollt bei Fehler zurueck, onSettled
 *  invalidiert -> Server bleibt die endgueltige Wahrheit. */
export function useToggleFirmFreq() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, freq_override }: { id: string; freq_override: FreqOverride }) =>
      apiClient.patch<{ item: FirmCost }>(`/breakeven/firm-costs/${id}/freq`, { freq_override }),
    onMutate: async ({ id, freq_override }) => {
      await qc.cancelQueries({ queryKey: FIRM_KEY })
      const prev = qc.getQueryData<{ items: FirmCost[] }>(FIRM_KEY)
      // Optimistisch freq_override setzen UND once loeschen (Server tut dasselbe -> freq_override ist
      // die EINE Wahrheit; ohne das once-Clearing fiele isOneOff bei einer Legacy-once-Zeile optimistisch
      // zurueck und das Badge flackerte bis zum Refetch).
      if (prev) qc.setQueryData(FIRM_KEY, { items: prev.items.map((it) => (it.id === id ? { ...it, freq_override, once: false } : it)) })
      return { prev }
    },
    onError: (_e, _v, ctx) => { if (ctx?.prev) qc.setQueryData(FIRM_KEY, ctx.prev) },
    onSettled: () => qc.invalidateQueries({ queryKey: FIRM_KEY }),
  })
}

/** Fokussiertes Setzen der Kostenart (ctrl, G2) - PATCH, beruehrt NUR die ctrl-Spalte (kein
 *  Lost-Update gegen einen gleichzeitigen Zeilen-Edit, gleiche fokussierte Disziplin wie once/vst/
 *  freq). Optimistisch: schreibt den Wert sofort in den Cache (Dropdown + Kosten-Audit-Gruppierung
 *  reagieren live), rollt bei Fehler zurueck, onSettled invalidiert -> Server bleibt die endgueltige
 *  Wahrheit. ctrl ist unabhaengig von once/freq_override -> kein Begleit-Clearing (anders als freq). */
export function useToggleFirmCtrl() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, ctrl }: { id: string; ctrl: CostCtrl }) =>
      apiClient.patch<{ item: FirmCost }>(`/breakeven/firm-costs/${id}/ctrl`, { ctrl }),
    onMutate: async ({ id, ctrl }) => {
      await qc.cancelQueries({ queryKey: FIRM_KEY })
      const prev = qc.getQueryData<{ items: FirmCost[] }>(FIRM_KEY)
      if (prev) qc.setQueryData(FIRM_KEY, { items: prev.items.map((it) => (it.id === id ? { ...it, ctrl } : it)) })
      return { prev }
    },
    onError: (_e, _v, ctx) => { if (ctx?.prev) qc.setQueryData(FIRM_KEY, ctx.prev) },
    onSettled: () => qc.invalidateQueries({ queryKey: FIRM_KEY }),
  })
}

/** Erstbefuellung der Firmenkosten (nur wirksam, wenn die DB leer ist - Server-Guard). */
export function useSeedFirmCosts() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (items: FirmSeedRow[]) =>
      apiClient.post<{ seeded: boolean; count: number }>('/breakeven/firm-costs/seed', { items }),
    onSettled: () => qc.invalidateQueries({ queryKey: FIRM_KEY }),
  })
}

// ---- Private Ausgaben ----

export function usePrivCostsQuery() {
  return useQuery({
    queryKey: PRIV_KEY,
    queryFn: ({ signal }) => apiClient.get<{ items: PrivCost[] }>('/breakeven/priv-costs', signal),
  })
}

export function useAddPrivCost() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: PrivCostBody) => apiClient.post<{ item: PrivCost }>('/breakeven/priv-costs', body),
    onSettled: () => qc.invalidateQueries({ queryKey: PRIV_KEY }),
  })
}

/** PUT-Body Privat: NUR die editierbaren Datenfelder (name/amt). active ist bewusst NICHT
 *  enthalten - nur ueber useSetPrivActiveBulk aenderbar (kein Lost-Update via Zeilen-Edit). */
export type PrivCostDataBody = Omit<PrivCostBody, 'active'>

export function useUpdatePrivCost() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: PrivCostDataBody }) =>
      apiClient.put<{ item: PrivCost }>(`/breakeven/priv-costs/${id}`, body),
    onSettled: () => qc.invalidateQueries({ queryKey: PRIV_KEY }),
  })
}

export function useDeletePrivCost() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => apiClient.delete<{ deleted: boolean }>(`/breakeven/priv-costs/${id}`),
    onSettled: () => qc.invalidateQueries({ queryKey: PRIV_KEY }),
  })
}

/** Aktiv-Schreiber der Privatliste (Master-"Alle aktiv"-Toggle, Bulk-PATCH 1..n ids). Traegt
 *  PRIV_ACTIVE_MUTATION_KEY -> useIsMutating()-Serialisierung aller active-Writes (wie Firma). */
export const PRIV_ACTIVE_MUTATION_KEY = ['breakeven', 'priv-costs', 'active', 'write']

export function useSetPrivActiveBulk() {
  const qc = useQueryClient()
  return useMutation({
    mutationKey: PRIV_ACTIVE_MUTATION_KEY,
    mutationFn: ({ ids, active }: { ids: string[]; active: boolean }) =>
      apiClient.patch<{ updated: number }>('/breakeven/priv-costs/active', { ids, active }),
    // Optimistische Konvergenz (wie Firma): active sofort in den Cache, cancelQueries gegen Refetch-
    // Ueberschreiben, onError-Rollback.
    onMutate: async ({ ids, active }) => {
      await qc.cancelQueries({ queryKey: PRIV_KEY })
      const prev = qc.getQueryData<{ items: PrivCost[] }>(PRIV_KEY)
      const idSet = new Set(ids)
      qc.setQueryData<{ items: PrivCost[] }>(PRIV_KEY, (old) =>
        old ? { items: old.items.map((it) => (idSet.has(it.id) ? { ...it, active } : it)) } : old)
      return { prev }
    },
    onError: (_e, _v, ctx) => { if (ctx?.prev) qc.setQueryData(PRIV_KEY, ctx.prev) },
    onSettled: () => qc.invalidateQueries({ queryKey: PRIV_KEY }),
  })
}

/** Drag&Drop-Umsortierung (byte-treu dPrivDrop): persistiert die neue Reihenfolge (position).
 *  Optimistisch (kanonisches react-query-Muster): onMutate ordnet den Cache sofort um + setzt
 *  position; bei Fehler Rollback auf den Snapshot; onSettled invalidiert IMMER -> der Server
 *  ist die endgueltige Wahrheit (keine dauerhafte Divergenz). */
export function useReorderPrivCosts() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (ids: string[]) => apiClient.patch<{ updated: number }>('/breakeven/priv-costs/reorder', { ids }),
    onMutate: async (ids: string[]) => {
      await qc.cancelQueries({ queryKey: PRIV_KEY })
      const prev = qc.getQueryData<{ items: PrivCost[] }>(PRIV_KEY)
      if (prev) {
        const byId = new Map(prev.items.map((it) => [it.id, it]))
        const reordered = ids
          .map((id, i) => { const it = byId.get(id); return it ? { ...it, position: i } : null })
          .filter((it): it is PrivCost => it != null)
        qc.setQueryData(PRIV_KEY, { items: reordered })
      }
      return { prev }
    },
    onError: (_e, _ids, ctx) => { if (ctx?.prev) qc.setQueryData(PRIV_KEY, ctx.prev) },
    onSettled: () => qc.invalidateQueries({ queryKey: PRIV_KEY }),
  })
}

/** Erstbefuellung der privaten Ausgaben (nur wirksam, wenn die DB leer ist - Server-Guard). */
export function useSeedPrivCosts() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (items: PrivSeedRow[]) =>
      apiClient.post<{ seeded: boolean; count: number }>('/breakeven/priv-costs/seed', { items }),
    onSettled: () => qc.invalidateQueries({ queryKey: PRIV_KEY }),
  })
}

// ---- Singleton-Parameter (031) ----

export function useBreakevenSettingQuery() {
  return useQuery({
    queryKey: SETTING_KEY,
    queryFn: ({ signal }) => apiClient.get<BreakevenSetting>('/breakeven/setting', signal),
  })
}

export function useUpdateBreakevenSetting() {
  const qc = useQueryClient()
  return useMutation({
    mutationKey: SETTING_MUTATION_KEY,
    mutationFn: (body: BreakevenSettingBody) => apiClient.put<BreakevenSetting>('/breakeven/setting', body),
    onSettled: () => qc.invalidateQueries({ queryKey: SETTING_KEY }),
  })
}

// ---- Fixkosten-Quellen-Import (G3 Slice 1: CSV-Upload Firma) ----
// preview = stateless parsen + Duplikate erkennen; commit = bestaetigte Zeilen schreiben; last =
// "zuletzt aktualisiert". Die DB breakeven_firm_cost bleibt einzige Verarbeitungswahrheit.

export type ImportYear = '24' | '25' | '26'
export type ImportRowStatus = 'new' | 'duplicate'
export type ImportSourceKind = 'upload' | 'drive' | 'local'

export interface ImportPreviewRow {
  name: string
  category: string
  amount: number
  vst: boolean
  once: boolean
  row_status: ImportRowStatus
}

export interface ImportPreviewResponse {
  rows: ImportPreviewRow[]
  warnings: string[]
  counts: { total: number; new: number; duplicate: number }
  filename: string
  source_format: 'csv' | 'xlsx' | 'pdf' | 'md'
  source_kind: ImportSourceKind
}

export interface ImportCommitRow {
  name: string
  category: string
  amount: number
  vst: boolean
  once: boolean
}

export interface ImportLogEntry {
  id: string
  list_kind: 'firm' | 'priv'
  source_format: 'csv' | 'xlsx' | 'pdf' | 'md'
  source_kind: 'upload' | 'drive' | 'local'
  filename: string
  target_year: ImportYear
  inserted_count: number
  updated_count: number
  committed_at: string
}

export interface ImportCommitResponse {
  inserted: number
  updated: number
  last_import: ImportLogEntry
}

export const FIRM_IMPORT_LAST_KEY = ['breakeven', 'firm-costs', 'import', 'last']

/** Stateless-Parse + Duplikat-Erkennung einer hochgeladenen Datei (kein Schreiben). */
export function useFirmImportPreview() {
  return useMutation({
    mutationFn: ({ file, year }: { file: File; year: ImportYear }) => {
      const form = new FormData()
      form.append('file', file)
      form.append('target_year', year)
      return apiClient.upload<ImportPreviewResponse>('/breakeven/firm-costs/import/preview', form)
    },
  })
}

/** Bestaetigte Zeilen schreiben (Update bei Dup, sonst Insert) + Import-Log. */
export function useFirmImportCommit() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: { target_year: ImportYear; source_format: ImportPreviewResponse['source_format']; source_kind: ImportSourceKind; filename: string; rows: ImportCommitRow[] }) =>
      apiClient.post<ImportCommitResponse>('/breakeven/firm-costs/import/commit', body),
    onSettled: () => {
      qc.invalidateQueries({ queryKey: FIRM_KEY })
      qc.invalidateQueries({ queryKey: FIRM_IMPORT_LAST_KEY })
    },
  })
}

/** "Zuletzt aktualisiert" der Firmenliste (null, wenn noch nie importiert). */
export function useFirmImportLastQuery() {
  return useQuery({
    queryKey: FIRM_IMPORT_LAST_KEY,
    queryFn: ({ signal }) => apiClient.get<{ last_import: ImportLogEntry | null }>('/breakeven/firm-costs/import/last', signal),
  })
}

// ---- Privat-Quellen-Import (G3 Slice 2: CSV-Upload Privat) ----
// Privat hat kein Ziel-Jahr/Kategorie - nur Name + Monatsbetrag (-> amt). Dedup per Name.

export interface PrivImportPreviewRow {
  name: string
  amount: number
  row_status: ImportRowStatus
}

export interface PrivImportPreviewResponse {
  rows: PrivImportPreviewRow[]
  warnings: string[]
  counts: { total: number; new: number; duplicate: number }
  filename: string
  source_format: 'csv' | 'xlsx' | 'pdf' | 'md'
  source_kind: ImportSourceKind
}

export const PRIV_IMPORT_LAST_KEY = ['breakeven', 'priv-costs', 'import', 'last']

/** Stateless-Parse + Duplikat-Erkennung (Name) einer hochgeladenen Privat-Datei. */
export function usePrivImportPreview() {
  return useMutation({
    mutationFn: ({ file }: { file: File }) => {
      const form = new FormData()
      form.append('file', file)
      return apiClient.upload<PrivImportPreviewResponse>('/breakeven/priv-costs/import/preview', form)
    },
  })
}

/** Bestaetigte Privat-Zeilen schreiben (Update bei Namens-Dup, sonst Insert) + Import-Log. */
export function usePrivImportCommit() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: { audit_year: ImportYear; source_format: PrivImportPreviewResponse['source_format']; source_kind: ImportSourceKind; filename: string; rows: { name: string; amount: number }[] }) =>
      apiClient.post<ImportCommitResponse>('/breakeven/priv-costs/import/commit', body),
    onSettled: () => {
      qc.invalidateQueries({ queryKey: PRIV_KEY })
      qc.invalidateQueries({ queryKey: PRIV_IMPORT_LAST_KEY })
    },
  })
}

/** "Zuletzt aktualisiert" der Privatliste. */
export function usePrivImportLastQuery() {
  return useQuery({
    queryKey: PRIV_IMPORT_LAST_KEY,
    queryFn: ({ signal }) => apiClient.get<{ last_import: ImportLogEntry | null }>('/breakeven/priv-costs/import/last', signal),
  })
}

// ---- Quellen-Import aus Drive-/lokalem Ordner (G3 Slice 3) ----
// Verbindung/Ordner in den Einstellungen (Service breakeven_costs); source listet die Dateien der
// aktiven Quelle, source-draft liest eine gewaehlte Datei -> dieselbe Vorschau wie ein Upload.

export interface ImportSourceFile {
  ref: string
  name: string
  modified_time: string | null
  size: number | null
}

export interface ImportSourceListing {
  source_type: 'drive' | 'local' | null
  message: string
  files: ImportSourceFile[]
}

export const IMPORT_SOURCE_KEY = ['breakeven', 'import', 'source']

/** Dateien der konfigurierten Fixkosten-Quelle (Drive/lokal). enabled steuerbar (nur bei Bedarf laden). */
export function useBreakevenImportSourceQuery(enabled: boolean) {
  return useQuery({
    queryKey: IMPORT_SOURCE_KEY,
    queryFn: ({ signal }) => apiClient.get<ImportSourceListing>('/breakeven/import/source', signal),
    enabled,
  })
}

/** Eine Datei aus der Quelle lesen -> Firma-Vorschau (gleiche Form wie Upload-Preview). */
export function useFirmImportSourceDraft() {
  return useMutation({
    mutationFn: ({ ref }: { ref: string }) =>
      apiClient.post<ImportPreviewResponse>('/breakeven/firm-costs/import/source/draft', { ref }),
  })
}

/** Eine Datei aus der Quelle lesen -> Privat-Vorschau. */
export function usePrivImportSourceDraft() {
  return useMutation({
    mutationFn: ({ ref }: { ref: string }) =>
      apiClient.post<PrivImportPreviewResponse>('/breakeven/priv-costs/import/source/draft', { ref }),
  })
}

// ---- KI-Vorschlag Firma/Privat (G3 Slice 4) ----
// Nur Vorschlag fuer die Vorschau; Default 'priv' ohne Schluessel/Fehler. Nie Auto-Commit.

export interface ClassifySuggestion {
  name: string
  target: 'firm' | 'priv'
  category: string
  source: 'ki' | 'default'
}

export interface ClassifyResponse {
  suggestions: ClassifySuggestion[]
  used_ki: boolean
}

export function useClassifyImport() {
  return useMutation({
    mutationFn: (rows: { name: string; category?: string }[]) =>
      apiClient.post<ClassifyResponse>('/breakeven/import/classify', { rows }),
  })
}

// ---- G4 Slice 1: Bank-Bewegungs-Analyse (Kontobewegungs-Export -> Zahlungsanalyse) ----
// Erkennt einen DATEV-Kontobewegungs-Export und liefert eine deterministisch klassifizierte
// Analyse (volle Kostenkontrolle). KEINE Persistenz - rein lesend. Ist es KEIN Bank-Export, kommt
// {kind:'grid'} zurueck (der Dialog faellt dann auf die bestehende Bezeichnung/Betrag-Vorschau zurueck).

export type BankGroupType =
  | 'einzahlung' | 'umbuchung_entnahme' | 'karten_sammel' | 'steuer_termin' | 'wiederkehrend' | 'einmalig'
export type BankCadence = 'monatlich' | 'quartalsweise' | 'jaehrlich' | 'unregelmaessig' | 'einmalig'

export interface BankTransaction {
  date: string | null
  amount: number
  zweck: string
}

export interface BankGroup {
  name: string
  iban: string
  type: BankGroupType
  cadence: BankCadence
  stable: boolean | null
  occurrences: number
  months: number
  amount_typical: number
  amount_min: number
  amount_max: number
  amount_monthly: number
  total: number
  confidence: 'hoch' | 'mittel' | 'niedrig'
  sample_zweck: string
  first_date: string | null
  last_date: string | null
  transactions: BankTransaction[]
}

export interface BankAnalysis {
  kind: 'bank'
  period_from: string | null
  period_to: string | null
  months_covered: number
  incoming_count: number
  incoming_sum: number
  outgoing_count: number
  outgoing_sum: number
  groups: BankGroup[]
  warnings: string[]
}

/** Antwort beider Analyse-Endpunkte: entweder eine Bank-Analyse oder der Grid-Fallback-Hinweis. */
export type BankAnalyzeResponse = BankAnalysis | { kind: 'grid' }

/** Hochgeladene Datei auf Kontobewegungs-Export pruefen + analysieren. */
export function useBankAnalyzeUpload() {
  return useMutation({
    mutationFn: ({ file }: { file: File }) => {
      const form = new FormData()
      form.append('file', file)
      return apiClient.upload<BankAnalyzeResponse>('/breakeven/import/bank/analyze', form)
    },
  })
}

/** Datei aus der konfigurierten Quelle (Drive/lokal) auf Kontobewegungs-Export pruefen + analysieren. */
export function useBankAnalyzeSource() {
  return useMutation({
    mutationFn: ({ ref }: { ref: string }) =>
      apiClient.post<BankAnalyzeResponse>('/breakeven/import/bank/analyze/source', { ref }),
  })
}
