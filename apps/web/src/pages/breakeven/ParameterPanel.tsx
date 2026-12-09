import { useRef } from 'react'
import { useIsMutating, useQueryClient } from '@tanstack/react-query'
import {
  useBreakevenSettingQuery, useUpdateBreakevenSetting, SETTING_MUTATION_KEY, SETTING_KEY,
  useFirmCostsQuery, usePrivCostsQuery,
  type BreakevenSetting, type BreakevenSettingBody,
} from '@/lib/api/breakeven'
import { useCompanyProfileQuery, useUpdateCompanyProfile, type CompanyProfile } from '@/lib/api/companyProfile'
import type { YearKey } from '@/lib/breakeven/engine'
import { computeBreakeven, computeFlow } from './breakevenView'
import { useRowEditor, parseNum } from './rowEditor'
import { SegmentedToggle } from './SegmentedToggle'

// Settings-Strip (byte-treu zur Original-settings-strip): EINE kompakte horizontale Leiste -
// USt · verheiratet · Kinder · KiSt · Hebesatz (lesend aus company_profile) · Marge ·
// Ertragsteuer-Toggle (normal/sicher) · Brutto/Netto-Switch. Persistiert breakeven_setting (031)
// ueber den useRowEditor-Hook (Roh-String, Resync-when-idle, disable-while-pending) und ist
// gegen den HeroFlow-/Dashboard-Entnahme-Writer serialisiert (SETTING_MUTATION_KEY).

// Settings-Strip: bewusst EINE Zeile (Fachregel). flexWrap:nowrap + overflowX:auto =
// bricht NIE um (der Netto/Brutto-Switcher rutscht nie unter die Zeile); kompakte Abstaende +
// gekuerzter Hebesatz-Hinweis lassen ihn bei normaler Breite ohne Scrollbalken passen, bei sehr
// schmalem Fenster scrollt der Strip als Notnetz horizontal.
const strip: React.CSSProperties = {
  display: 'flex', alignItems: 'center', gap: 5, flexWrap: 'nowrap', overflowX: 'auto',
  border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)',
  background: 'var(--color-surface)', padding: '6px 10px', fontSize: 12,
}
const cp: React.CSSProperties = { display: 'flex', alignItems: 'center', gap: 3, color: 'var(--color-text-muted)', whiteSpace: 'nowrap' }
const cpLabel: React.CSSProperties = { fontSize: 10, fontWeight: 600 }
const numInput: React.CSSProperties = {
  width: 46, padding: '2px 4px', fontSize: 11.5, textAlign: 'right',
  border: '1px solid var(--color-border)', background: 'var(--color-surface)',
  color: 'var(--color-text-primary)', borderRadius: 'var(--radius-sm)',
}
const selInput: React.CSSProperties = { ...numInput, width: 'auto', textAlign: 'left' }
const sep: React.CSSProperties = { width: 1, alignSelf: 'stretch', background: 'var(--color-border)', margin: '0 1px' }
// C1: kuratierte DE-Gewerbesteuer-Hebesaetze (Region -> Hebesatz in %, aufsteigend). Reine
// UI-Auswahlhilfe - gespeichert wird NUR der Prozentwert in company_profile.gewst_hebesatz
// (kanonisch; die Stadt ist nicht persistiert, daher ist die Auswahl nur eine Eingabehilfe).
// AT hat keinen Hebesatz (GewSt 1994 abgeschafft). Quelle: Hebesatz-Research (Berlin 410 =
// Beispiel/Default; gesetzliches Minimum 200 % nach §16 GewStG).
const HEBESATZ_OPTIONS: ReadonlyArray<{ ort: string; satz: number }> = [
  { ort: 'Minimum (gesetzlich)', satz: 200 },
  { ort: 'Grünwald', satz: 240 },
  { ort: 'Monheim am Rhein', satz: 260 },
  { ort: 'Berlin', satz: 410 },
  { ort: 'Stuttgart', satz: 420 },
  { ort: 'Düsseldorf', satz: 440 },
  { ort: 'Frankfurt am Main', satz: 460 },
  { ort: 'Hamburg', satz: 470 },
  { ort: 'Köln', satz: 475 },
  { ort: 'München', satz: 490 },
]

// C2: USt-Satz-Auswahl mit Laenderbezug. DE=19 / AT=20 sind die fachlichen Standardsaetze; Label mit
// Land UND Prozentsatz (Fachregel). Geschrieben wird NUR der Prozentwert in breakeven_setting.ust_satz
// - das Land ist reines Label (nicht persistiert, wie bei der Hebesatz-Liste). Ein gespeicherter Satz
// ausserhalb der Liste (z.B. 21 % oder ermaessigt) wird per 'Aktuell'-Option mitgefuehrt.
const UST_OPTIONS: ReadonlyArray<{ satz: number; label: string }> = [
  { satz: 19, label: 'DE 19 %' },
  { satz: 20, label: 'AT 20 %' },
]

// wunsch_mon ist BEWUSST NICHT Teil dieses Forms: die Entnahme/Wunsch-Netto gehoert dem
// Geldfluss/Dashboard. Der Strip schreibt nur seine eigenen Felder (Partial-PUT) -> kann den
// Entnahme-Wert strukturell nicht ueberschreiben (Codex DL-P2, disjunkte Feldmengen).
interface SettingForm {
  marge_pct: string; ust_satz: string; kinder: string
  kist_satz: string; ust_mode: string; verheiratet: boolean; soli_on: boolean
}
function toForm(s: BreakevenSetting): SettingForm {
  return {
    marge_pct: String(s.marge_pct), ust_satz: String(s.ust_satz),
    kinder: String(s.kinder), kist_satz: String(s.kist_satz), ust_mode: s.ust_mode,
    verheiratet: s.verheiratet, soli_on: s.soli_on,
  }
}

function PanelBody({ setting, konsvMode, onKonsvMode, year, umsOverride }: {
  setting: BreakevenSetting; konsvMode: 'normal' | 'sicher'; onKonsvMode: (m: 'normal' | 'sicher') => void; year: YearKey; umsOverride: number | null
}) {
  const update = useUpdateBreakevenSetting()
  const qc = useQueryClient()
  const profileQuery = useCompanyProfileQuery()
  const firmQuery = useFirmCostsQuery()
  const privQuery = usePrivCostsQuery()
  const profile = profileQuery.data?.profile
  const hebesatz = profile?.gewst_hebesatz != null ? Number(profile.gewst_hebesatz) : null
  const gewstActive = !!profile?.gewst_active
  // C1: Hebesatz editierbar -> schreibt company_profile.gewst_hebesatz via useUpdateCompanyProfile
  // (EIN kanonischer Schreibpfad, kein neues Feld/zweite Wahrheit). Optimistisch in den geteilten
  // company-profile-Cache, damit das Select UND die GewSt-Rechnung (effRate/Schwellen lesen
  // profile.gewst_hebesatz) sofort folgen (kein Select-Snap-Back); onError-Rollback auf den Snapshot,
  // der Hook invalidiert onSuccess -> Server bleibt die endgueltige Wahrheit.
  const updateProfile = useUpdateCompanyProfile()
  const hebPending = updateProfile.isPending
  const onHebesatzChange = (satz: number) => {
    if (!Number.isFinite(satz)) return
    const prev = qc.getQueryData<{ profile: CompanyProfile | null }>(['company-profile'])
    if (prev?.profile) qc.setQueryData(['company-profile'], { profile: { ...prev.profile, gewst_hebesatz: satz } })
    updateProfile.mutate({ gewst_hebesatz: satz }, {
      // onError: optimistisch zuruecksetzen UND invalidieren - der Hook invalidiert NUR onSuccess,
      // also wuerde ohne dieses Invalidate ein "Server committet, Antwort verloren"-Fehler den Cache
      // bis zum Reload stale lassen. Der Refetch holt die echte Server-Wahrheit (alt ODER neu) nach
      // (Cross-Cutting-Review).
      onError: () => { if (prev) qc.setQueryData(['company-profile'], prev); qc.invalidateQueries({ queryKey: ['company-profile'] }) },
    })
  }

  // Effektiver Ertragsteuersatz fuer das Toggle (byte-treu hdKonsvNpc): reine Projektion.
  const effRate = (() => {
    if (!firmQuery.data || !privQuery.data) return null
    const c = computeBreakeven(firmQuery.data.items, privQuery.data.items, setting, profile, year)
    return Math.round(computeFlow(c, setting, 'normal', umsOverride ?? undefined).effRate)
  })()

  const settingWrites = useIsMutating({ mutationKey: SETTING_MUTATION_KEY })
  const pending = update.isPending || settingWrites > 0
  const { form, set, onFocus, onBlur } = useRowEditor<SettingForm>(toForm(setting), pending)
  // Server-bestaetigtes Setting (bei Focus erfasst) - Vergleichsbasis fuer den No-op-Check der LIVE-
  // Zahlenfelder (marge/ust/kinder), die den setting-Cache optimistisch ueberschreiben; ohne diese
  // Referenz saehe der Blur-Commit die Aenderung faelschlich als No-op und wuerde nie persistieren.
  const serverSettingRef = useRef(setting)
  const onFocusCapture = () => { serverSettingRef.current = setting; onFocus() }
  // B1b Live-Echtzeit: optimistischer Cache-Write eines Settings-Zahlenfelds beim Tippen/Spinner.
  const liveSetting = (key: 'marge_pct' | 'ust_satz' | 'kinder', raw: string) => {
    if (raw.trim() === '') return
    const v = key === 'kinder' ? Math.round(parseNum(raw)) : parseNum(raw)
    qc.setQueryData<BreakevenSetting>(SETTING_KEY, (old) => (old ? { ...old, [key]: v } : old))
  }
  // restoreSetting: optimistisch geschriebene LIVE-Zahlenfelder (marge/ust/kinder) im Cache auf den bei
  // Focus erfassten Servertand zuruecksetzen, wenn der Blur-Commit no-oppt (Zwischenwert sonst divergent).
  const restoreSetting = () => qc.setQueryData<BreakevenSetting>(SETTING_KEY, (old) =>
    (old ? { ...old, marge_pct: serverSettingRef.current.marge_pct, ust_satz: serverSettingRef.current.ust_satz, kinder: serverSettingRef.current.kinder } : old))

  // C2: USt-Satz via Dropdown (Land -> Satz). PARTIAL-PUT nur ust_satz (NICHT der volle commit() -
  // dessen serverSettingRef-No-op-Check wuerde bei Re-Auswahl eines Werts gleich der stale Ref
  // faelschlich no-oppen und die Auswahl verlieren). Optimistisch in den setting-Cache (B1-Live ->
  // USt-/Schwellen-/Geldfluss-Rechnung folgt sofort); der Hook invalidiert onSettled (Erfolg UND
  // Fehler -> Server-Wahrheit). Form-Sync, damit ein spaeterer Voll-Commit (marge/Checkbox) den
  // korrekten ust_satz traegt. Das Select ist disabled waehrend pending -> serialisiert (kein
  // Lost-Update auf dem Singleton). onChange feuert nur bei echter Aenderung -> kein No-op-Check noetig.
  const onUstChange = (raw: string) => {
    const satz = parseNum(raw)
    if (!Number.isFinite(satz)) return
    set('ust_satz', raw)
    qc.setQueryData<BreakevenSetting>(SETTING_KEY, (old) => (old ? { ...old, ust_satz: satz } : old))
    update.mutate({ ust_satz: satz })
  }

  const commit = (f: SettingForm): boolean => {
    if (settingWrites > 0) return false
    const body: BreakevenSettingBody = {
      marge_pct: parseNum(f.marge_pct), ust_satz: parseNum(f.ust_satz),
      kinder: Math.round(parseNum(f.kinder)), kist_satz: Number(f.kist_satz),
      ust_mode: f.ust_mode === 'brutto' ? 'brutto' : 'netto', verheiratet: f.verheiratet, soli_on: f.soli_on,
    }
    if (
      body.marge_pct === serverSettingRef.current.marge_pct &&
      body.ust_satz === serverSettingRef.current.ust_satz && body.kinder === serverSettingRef.current.kinder &&
      body.kist_satz === setting.kist_satz && body.ust_mode === setting.ust_mode &&
      body.verheiratet === setting.verheiratet && body.soli_on === setting.soli_on
    ) { restoreSetting(); return false }
    update.mutate(body)
    return true
  }

  const numField = (key: 'marge_pct' | 'ust_satz' | 'kinder', suffix?: string, width?: number) => (
    <span style={cp}>
      <span style={cpLabel}>{LABELS[key]}</span>
      <input type="number" min={0} step={key === 'kinder' ? 1 : 0.1} style={{ ...numInput, width: width ?? numInput.width }}
        value={form[key]} disabled={pending} aria-label={LABELS[key]}
        onFocus={onFocusCapture} onChange={(e) => { set(key, e.target.value); liveSetting(key, e.target.value) }} onBlur={() => onBlur(() => commit(form))} />
      {suffix && <span>{suffix}</span>}
    </span>
  )

  return (
    <div style={strip}>
      {/* C2: USt-Satz als Dropdown mit Laenderbezug (DE 19 / AT 20). Schreibt ust_satz live. Ein
          gespeicherter Satz ausserhalb der Liste (z.B. 21 % oder ermaessigt) wird per 'Aktuell'-Option
          mitgefuehrt, geht also nicht verloren. */}
      <span style={cp}>
        <span style={cpLabel}>USt</span>
        <select style={selInput} value={form.ust_satz} disabled={pending}
          aria-label="Umsatzsteuersatz (Land)" title="Umsatzsteuersatz: DE 19 % / AT 20 %"
          onChange={(e) => onUstChange(e.target.value)}>
          {!UST_OPTIONS.some((o) => String(o.satz) === form.ust_satz) && (
            <option value={form.ust_satz}>Aktuell - {form.ust_satz} %</option>
          )}
          {UST_OPTIONS.map((o) => <option key={o.satz} value={String(o.satz)}>{o.label}</option>)}
        </select>
      </span>
      <span style={sep} />
      <label style={{ ...cp, cursor: pending ? 'default' : 'pointer', color: 'var(--color-text-primary)' }}>
        <input type="checkbox" checked={form.verheiratet} disabled={pending} aria-label="verheiratet (Ehegatten-Splitting)"
          onChange={(e) => { set('verheiratet', e.target.checked); commit({ ...form, verheiratet: e.target.checked }) }} />
        <span style={cpLabel} title="verheiratet (Ehegatten-Splitting)">verh.</span>
      </label>
      {numField('kinder', undefined, 40)}
      <span style={cp}>
        <span style={cpLabel}>KiSt</span>
        <select style={selInput} value={form.kist_satz} disabled={pending}
          onChange={(e) => { set('kist_satz', e.target.value); commit({ ...form, kist_satz: e.target.value }) }}>
          <option value="0">kein</option><option value="8">8 % (BY/BW)</option><option value="9">9 %</option>
        </select>
      </span>
      <label style={{ ...cp, cursor: pending ? 'default' : 'pointer', color: 'var(--color-text-primary)' }}>
        <input type="checkbox" checked={form.soli_on} disabled={pending}
          onChange={(e) => { set('soli_on', e.target.checked); commit({ ...form, soli_on: e.target.checked }) }} />
        <span style={cpLabel}>Soli</span>
      </label>
      {/* C1: Hebesatz-Dropdown (Region je Eintrag) - schreibt company_profile.gewst_hebesatz
          (kanonisch, EIN Schreibpfad). Nur wenn GewSt aktiv; sonst 'GewSt aus' (Hebesatz irrelevant).
          Ein gespeicherter Satz ausserhalb der kuratierten Liste wird per 'Aktuell'-Option
          mitgefuehrt (kein Verlust eines individuellen Werts). */}
      <span style={cp} title="Gewerbesteuer-Hebesatz der Betriebsstätte (bestimmt die GewSt: 3,5 % x Hebesatz). Wird im Firmenprofil gespeichert.">
        <span style={cpLabel}>Heb.</span>
        {gewstActive ? (
          // Fachregel: geschlossenes Dropdown nur so breit wie der Wert (width 78); das Label zeigt den
          // Prozentsatz ZUERST (im schmalen Feld sichtbar), die Region erscheint voll im offenen Menue.
          <select style={{ ...selInput, width: 64 }} value={hebesatz != null ? String(hebesatz) : ''} disabled={hebPending}
            aria-label="Gewerbesteuer-Hebesatz (Region)"
            onChange={(e) => { if (e.target.value !== '') onHebesatzChange(Number(e.target.value)) }}>
            {hebesatz == null && <option value="" disabled>Region…</option>}
            {hebesatz != null && !HEBESATZ_OPTIONS.some((o) => o.satz === hebesatz) && (
              <option value={String(hebesatz)}>{hebesatz} % (aktuell)</option>
            )}
            {HEBESATZ_OPTIONS.map((o) => (
              <option key={o.ort} value={String(o.satz)}>{o.satz} % - {o.ort}</option>
            ))}
          </select>
        ) : (
          <b style={{ color: 'var(--color-text-primary)' }}>GewSt aus</b>
        )}
      </span>
      <span style={sep} />
      {/* Marge - B1/B1b Live: numField schreibt onChange optimistisch in den setting-Cache (sofort live). */}
      {numField('marge_pct', '%')}
      {/* Ertragsteuer + Netto/Brutto als zusammengehoerige Gruppe, rechts gepinnt (marginLeft:auto)
          und intern NICHT umbrechend (nowrap) - so steht der Netto/Brutto-Switcher immer oben
          rechts direkt neben der Ertragsteuer und rutscht nicht in eine zweite Zeile. */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginLeft: 'auto', flexWrap: 'nowrap' }}>
        <span style={cp}>
          <span style={cpLabel}>Ertragsteuer</span>
          <span role="img" aria-label="Wie kommt der Ertragsteuersatz zustande?" style={{ cursor: 'help', color: 'var(--color-text-muted)', fontSize: 12, lineHeight: 1 }}
            title="Effektiver Ertragsteuersatz = (ESt + GewSt + Soli + KiSt) ÷ Gewinn beim aktuellen Gewinnniveau. Er STEIGT mit dem Gewinn (ESt-Progression) sowie mit Hebesatz / KiSt / Soli; er SINKT mit Verheiratet (Ehegatten-Splitting) und Kindern. Ändert sich live beim Ziehen der Umsatz-/Entnahme-Schieber. 'Sicher' rechnet stattdessen pauschal mit 42 % Grenzsteuersatz.">ⓘ</span>
          <SegmentedToggle
            ariaLabel="Ertragsteuer-Modus" size="sm" value={konsvMode} onChange={onKonsvMode}
            options={[
              { value: 'normal', label: effRate != null ? `${effRate} %` : 'Effektiv', title: 'Effektiver Satz aus ESt + GewSt + Soli + KiSt, gemessen am aktuellen Gewinn' },
              { value: 'sicher', label: '42 %', title: 'Sicher: Grenzsatz 42 %' },
            ]}
          />
        </span>
        <span style={sep} />
        {/* Brutto/Netto-Switch (byte-treu setUstMode): steuert nur die Anzeige (netto/brutto). */}
        <span style={cp} title="Umsatz netto oder brutto anzeigen">
          <SegmentedToggle
            ariaLabel="Umsatz netto oder brutto anzeigen" size="sm" disabled={pending}
            value={form.ust_mode === 'brutto' ? 'brutto' : 'netto'}
            onChange={(m) => { set('ust_mode', m); commit({ ...form, ust_mode: m }) }}
            options={[{ value: 'netto', label: 'netto' }, { value: 'brutto', label: 'brutto' }]}
          />
        </span>
      </div>
    </div>
  )
}

const LABELS: Record<string, string> = {
  ust_satz: 'USt', marge_pct: 'Marge', wunsch_mon: 'Wunsch-Netto', kinder: 'Kinder',
}

export default function ParameterPanel({ konsvMode, onKonsvMode, year, umsOverride }: {
  konsvMode: 'normal' | 'sicher'; onKonsvMode: (m: 'normal' | 'sicher') => void; year: YearKey; umsOverride: number | null
}) {
  const query = useBreakevenSettingQuery()
  if (query.isError) {
    return <div style={{ fontSize: 13, color: 'var(--color-danger, #C72626)' }}>Konnte Parameter nicht laden.</div>
  }
  if (query.isLoading || !query.data) {
    return <div style={{ fontSize: 13, color: 'var(--color-text-muted)' }}>Parameter werden geladen…</div>
  }
  return <PanelBody setting={query.data} konsvMode={konsvMode} onKonsvMode={onKonsvMode} year={year} umsOverride={umsOverride} />
}
