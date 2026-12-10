import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { Blocks, Brain, Database, Plus, Save, ShieldCheck, Trash2, UserRound, X } from 'lucide-react'
import { ModulVerwaltung } from './ModulVerwaltung'
import { PageContainer } from '@/components/layout/PageContainer'
import { Toast, mkToast, type ToastMsg } from '@/components/ui/Toast'
import { useCompanyProfileQuery, useUpdateCompanyProfile, type CompanyProfileUpdate, type CompanyProfileWriteBody, type UstFristen, type UstJahresregel } from '@/lib/api/companyProfile'
import { useCreateCustomField, useCustomFieldsQuery, useDeleteCustomField, useUpdateCustomField, type CustomField } from '@/lib/api/customSettings'
import { IntegrationsSection } from '@/features/settings/IntegrationsSection'
import { DatensicherungSection } from '@/features/settings/DatensicherungSection'
import { ApiError } from '@/lib/api/client'

type FieldKey = keyof CompanyProfileUpdate
type SettingsTab = 'customers' | 'data' | 'ai' | 'module' | 'backup'

interface FieldDef { key: FieldKey; label: string; placeholder?: string; help?: string }
interface Group { title: string; fields: FieldDef[] }

const GROUPS: Group[] = [
  {
    title: 'Firma',
    fields: [
      { key: 'company_name', label: 'Firmenname (Rechnungsabsender)' },
      { key: 'inhaber', label: 'Inhaber / Ansprechpartner' },
      { key: 'legal_form', label: 'Rechtsform', placeholder: 'EU oder GmbH' },
    ],
  },
  {
    title: 'Adresse',
    fields: [
      { key: 'strasse', label: 'Straße + Nr.' },
      { key: 'plz', label: 'PLZ' },
      { key: 'ort', label: 'Ort' },
      { key: 'land', label: 'Land', placeholder: 'DE' },
    ],
  },
  {
    title: 'Kontakt',
    fields: [
      { key: 'email', label: 'E-Mail' },
      { key: 'telefon', label: 'Telefon' },
      { key: 'website', label: 'Website' },
    ],
  },
  {
    title: 'Bankverbindung',
    fields: [
      { key: 'iban', label: 'IBAN' },
      { key: 'bic', label: 'BIC' },
      { key: 'bank_name', label: 'Bank' },
      { key: 'paypal_me_handle', label: 'PayPal.Me-Name', placeholder: 'MeineFirma' },
    ],
  },
  {
    title: 'Rechnungs-Mail',
    fields: [
      { key: 'invoice_mail_subject_template', label: 'Betreff-Vorlage', placeholder: 'Rechnung {invoice_number} von {company_name}' },
      { key: 'invoice_mail_signature', label: 'Signatur' },
    ],
  },
  {
    title: 'Steuer-Identifikatoren',
    fields: [
      { key: 'st_nr_de', label: 'Steuernummer (DE)' },
      { key: 'ust_idnr', label: 'USt-IdNr.' },
      { key: 'st_nr_at', label: 'Steuernummer (AT)' },
      { key: 'finanzamt_nr', label: 'Finanzamt-Nr.' },
      { key: 'bundesland', label: 'Bundesland', help: 'Länderkürzel, etwa BE, BY, NW oder BW.' },
      { key: 'ust_idnr_at', label: 'USt-IdNr. (AT)', help: 'Österreichische UID für Meldungen und Steuerpakete.' },
      { key: 'finanzamt_name', label: 'Finanzamt', help: 'Name des zuständigen Finanzamts.' },
      { key: 'oss_kassenzeichen', label: 'OSS-Kassenzeichen', help: 'Kassenzeichen aus der OSS-Registrierung beim BZSt.' },
    ],
  },
  {
    title: 'Steuerberatung Deutschland',
    fields: [
      { key: 'steuerberater_de_name', label: 'Name', help: 'Name der Kanzlei oder Ansprechperson.' },
      { key: 'steuerberater_de_email', label: 'E-Mail', help: 'Empfängeradresse für deutsche Steuerpakete.' },
      { key: 'steuerberater_de_anrede', label: 'Anrede', help: 'Anrede für den Mailentwurf.' },
    ],
  },
  {
    title: 'Steuerberatung Österreich',
    fields: [
      { key: 'steuerberater_at_name', label: 'Name', help: 'Name der Kanzlei oder Ansprechperson.' },
      { key: 'steuerberater_at_email', label: 'E-Mail', help: 'Empfängeradresse für österreichische Steuerpakete.' },
      { key: 'steuerberater_at_cc', label: 'Kopie an', help: 'Optionale weitere Empfänger für den Mailentwurf.' },
      { key: 'steuerberater_at_anrede', label: 'Anrede', help: 'Anrede für den Mailentwurf.' },
    ],
  },
]

const CUSTOMER_KEYS = GROUPS.flatMap((g) => g.fields.map((f) => f.key))
const DATEV_DELIVERY_KEYS: FieldKey[] = [
  'datev_email_eingangsrechnung',
  'datev_email_ausgangsrechnung',
  'datev_email_sonstige',
]
const PROFILE_KEYS = [...CUSTOMER_KEYS, ...DATEV_DELIVERY_KEYS, 'ust_rhythm', 'dauerfristverlaengerung_aktiv', 'ust_fristen']

const SETTINGS_TABS: { id: SettingsTab; label: string; Icon: typeof UserRound }[] = [
  { id: 'customers', label: 'Kundendaten', Icon: UserRound },
  { id: 'data', label: 'Datenanbindung', Icon: Database },
  { id: 'ai', label: 'KI-Modelle', Icon: Brain },
  { id: 'module', label: 'Module', Icon: Blocks },
  { id: 'backup', label: 'Datensicherung', Icon: ShieldCheck },
]

function CustomCustomerFields({
  onToast,
  openCreateSignal,
}: {
  onToast: (msg: string, type?: 'success' | 'error') => void
  openCreateSignal: number
}) {
  const { data = [], isLoading } = useCustomFieldsQuery()
  const createField = useCreateCustomField()
  const updateField = useUpdateCustomField()
  const deleteField = useDeleteCustomField()
  const [draft, setDraft] = useState({ label: '', value: '' })
  const [edits, setEdits] = useState<Record<string, { label: string; value: string }>>({})
  const [modalOpen, setModalOpen] = useState(false)
  const busy = createField.isPending || updateField.isPending || deleteField.isPending

  useEffect(() => {
    setEdits((prev) => {
      const next = { ...prev }
      for (const field of data) {
        if (!next[field.id]) next[field.id] = { label: field.label, value: field.value ?? '' }
      }
      for (const id of Object.keys(next)) {
        if (!data.some((field) => field.id === id)) delete next[id]
      }
      return next
    })
  }, [data])

  useEffect(() => {
    if (openCreateSignal > 0) setModalOpen(true)
  }, [openCreateSignal])

  const onCreate = async () => {
    if (!draft.label.trim()) {
      onToast('Bitte eine Bezeichnung fuer das eigene Feld eingeben.', 'error')
      return
    }
    try {
      await createField.mutateAsync({ label: draft.label.trim(), value: draft.value.trim() || null })
      setDraft({ label: '', value: '' })
      setModalOpen(false)
      onToast('Eigenes Feld angelegt.')
    } catch (e) {
      onToast(e instanceof ApiError ? e.message : 'Eigenes Feld konnte nicht angelegt werden.', 'error')
    }
  }

  const onSave = async (field: CustomField) => {
    const edit = edits[field.id] ?? { label: field.label, value: field.value ?? '' }
    try {
      await updateField.mutateAsync({
        id: field.id,
        label: edit.label.trim(),
        value: edit.value.trim() || null,
      })
      onToast('Eigenes Feld gespeichert.')
    } catch (e) {
      onToast(e instanceof ApiError ? e.message : 'Eigenes Feld konnte nicht gespeichert werden.', 'error')
    }
  }

  const onDelete = async (field: CustomField) => {
    try {
      await deleteField.mutateAsync(field.id)
      onToast('Eigenes Feld entfernt.')
    } catch (e) {
      onToast(e instanceof ApiError ? e.message : 'Eigenes Feld konnte nicht entfernt werden.', 'error')
    }
  }

  return (
    <section className="flex flex-col gap-2">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-[11px] uppercase tracking-wide font-semibold" style={{ color: 'var(--color-text-muted)' }}>
          Eigene Felder
        </h2>
      </div>

      {data.length > 0 && (
        <div className="grid gap-2 grid-cols-1" style={{ maxWidth: 860 }}>
          {data.map((field) => {
            const edit = edits[field.id] ?? { label: field.label, value: field.value ?? '' }
            return (
              <div key={field.id} className="grid gap-2 grid-cols-1 sm:grid-cols-[minmax(140px,1fr)_minmax(160px,1.6fr)_auto_auto]">
                <input
                  type="text"
                  value={edit.label}
                  onChange={(event) => setEdits((prev) => ({ ...prev, [field.id]: { ...edit, label: event.target.value } }))}
                  className="rounded-md px-2.5 py-1.5 text-sm"
                  style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
                />
                <input
                  type="text"
                  value={edit.value}
                  onChange={(event) => setEdits((prev) => ({ ...prev, [field.id]: { ...edit, value: event.target.value } }))}
                  className="rounded-md px-2.5 py-1.5 text-sm"
                  style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
                />
                <button
                  type="button"
                  onClick={() => onSave(field)}
                  disabled={busy}
                  title="Eigenes Feld speichern"
                  className="inline-flex items-center justify-center rounded-md px-2.5 py-1.5 disabled:opacity-50"
                  style={{ border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
                >
                  <Save size={15} />
                </button>
                <button
                  type="button"
                  onClick={() => onDelete(field)}
                  disabled={busy}
                  title="Eigenes Feld löschen"
                  className="inline-flex items-center justify-center rounded-md px-2.5 py-1.5 disabled:opacity-50"
                  style={{ border: '1px solid var(--color-border)', color: 'var(--color-danger)' }}
                >
                  <Trash2 size={15} />
                </button>
              </div>
            )
          })}
        </div>
      )}

      {modalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center px-4"
          style={{ background: 'rgba(15, 23, 42, 0.35)' }}
          role="dialog"
          aria-modal="true"
          aria-label="Eigenes Feld hinzufügen"
        >
          <div
            className="w-full max-w-md rounded-[var(--radius-card)] p-4 shadow-xl"
            style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold" style={{ color: 'var(--color-text-primary)' }}>
                  Eigenes Feld hinzufügen
                </h2>
              </div>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                title="Schließen"
                className="inline-flex items-center justify-center rounded-md p-1.5"
                style={{ border: '1px solid var(--color-border)', color: 'var(--color-text-muted)' }}
              >
                <X size={16} />
              </button>
            </div>

            <div className="mt-4 grid gap-3">
              <label className="flex flex-col gap-1">
                <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>Feldname</span>
                <input
                  type="text"
                  value={draft.label}
                  autoFocus
                  onChange={(event) => setDraft((prev) => ({ ...prev, label: event.target.value }))}
                  className="rounded-md px-2.5 py-1.5 text-sm"
                  style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
                />
              </label>
              <label className="flex flex-col gap-1">
                <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>Wert</span>
                <input
                  type="text"
                  value={draft.value}
                  onChange={(event) => setDraft((prev) => ({ ...prev, value: event.target.value }))}
                  className="rounded-md px-2.5 py-1.5 text-sm"
                  style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
                />
              </label>
            </div>

            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="inline-flex items-center justify-center rounded-md px-3 py-1.5 text-sm font-medium"
                style={{ border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
              >
                Abbrechen
              </button>
              <button
                type="button"
                onClick={onCreate}
                disabled={busy || isLoading}
                className="inline-flex items-center justify-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium disabled:opacity-50"
                style={{ background: 'var(--color-cta-bg, var(--color-primary-600))', color: 'var(--color-cta-fg, #fff)' }}
              >
                <Save size={14} /> Speichern
              </button>
            </div>
          </div>
        </div>
      )}
    </section>
  )
}

export default function Page() {
  const location = useLocation()
  const { data, isLoading, isError, error } = useCompanyProfileQuery()
  const mutation = useUpdateCompanyProfile()
  const [form, setForm] = useState<Record<string, string>>({})
  const [initial, setInitial] = useState<Record<string, string>>({})
  const [activeTab, setActiveTab] = useState<SettingsTab>('customers')
  const [toast, setToast] = useState<ToastMsg | null>(null)
  const [customFieldOpenSignal, setCustomFieldOpenSignal] = useState(0)
  const loaded = data !== undefined  // Query fertig (auch wenn profile null)
  const isCustomerTab = activeTab === 'customers'
  const settingsParams = new URLSearchParams(location.search)
  const focusSource = settingsParams.get('source') ?? undefined

  // Profil -> Formular + Referenz fuer Dirty-Tracking (null -> '').
  useEffect(() => {
    if (!loaded) return
    const p = data?.profile
    const next: Record<string, string> = {}
    for (const k of PROFILE_KEYS) next[k] = k === 'ust_fristen'
      ? JSON.stringify(p?.ust_fristen ?? { jahre: [], fristen: [] })
      : String(p?.[k] ?? '')
    setForm((prev) => {
      const merged = { ...next }
      for (const k of PROFILE_KEYS) {
        if ((prev[k] ?? '') !== (initial[k] ?? '')) merged[k] = prev[k] ?? ''
      }
      return merged
    })
    setInitial(next)
  }, [data, loaded])

  useEffect(() => {
    const tab = new URLSearchParams(location.search).get('tab')
    if (tab === 'data' || tab === 'ai' || tab === 'customers' || tab === 'module' || tab === 'backup') setActiveTab(tab)
  }, [location.search])

  const onSave = async () => {
    // Dirty-Tracking: nur tatsaechlich geaenderte Felder senden, damit unveraenderte
    // (oder nicht geladene) Werte nie versehentlich genullt werden. Leer -> null.
    const body: CompanyProfileWriteBody = {}
    for (const k of CUSTOMER_KEYS) {
      const cur = form[k] ?? ''
      if (cur === (initial[k] ?? '')) continue
      body[k] = cur.trim() ? cur.trim() : null
    }
    if (form.ust_rhythm !== initial.ust_rhythm) body.ust_rhythm = form.ust_rhythm
    if (form.dauerfristverlaengerung_aktiv !== initial.dauerfristverlaengerung_aktiv) {
      body.dauerfristverlaengerung_aktiv = Number(form.dauerfristverlaengerung_aktiv)
    }
    if (form.ust_fristen !== initial.ust_fristen) body.ust_fristen = JSON.parse(form.ust_fristen)
    if (Object.keys(body).length === 0) {
      setToast(mkToast('Keine Aenderungen.'))
      return
    }
    try {
      await mutation.mutateAsync(body)
      setToast(mkToast('Stammdaten gespeichert.'))
    } catch (e) {
      const msg = e instanceof ApiError ? e.message : 'Speichern fehlgeschlagen.'
      setToast(mkToast(msg, 'error'))
    }
  }

  const onSaveDatevDelivery = async () => {
    const body: CompanyProfileUpdate = {}
    for (const k of DATEV_DELIVERY_KEYS) {
      const cur = form[k] ?? ''
      if (cur === (initial[k] ?? '')) continue
      body[k] = cur.trim() ? cur.trim() : null
    }
    if (Object.keys(body).length === 0) {
      setToast(mkToast('Keine Änderungen.'))
      return
    }
    try {
      await mutation.mutateAsync(body)
      setToast(mkToast('DATEV-Zieladressen gespeichert.'))
    } catch (e) {
      const msg = e instanceof ApiError ? e.message : 'Speichern fehlgeschlagen.'
      setToast(mkToast(msg, 'error'))
    }
  }

  return (
    <PageContainer
      title="Einstellungen"
      description="Firmen-Stammdaten - werden bei Rechnungen und Auswertungen verwendet"
    >
      <div className="flex flex-col gap-4 max-w-none">
        <div className="flex items-end justify-between gap-3" style={{ minHeight: 42, borderBottom: '1px solid var(--color-border)' }}>
          <div className="flex gap-1" role="tablist" aria-label="Einstellungen">
            {SETTINGS_TABS.map(({ id, label, Icon }) => {
              const active = activeTab === id
              return (
                <button
                  key={id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  aria-controls={`settings-panel-${id}`}
                  id={`settings-tab-${id}`}
                  onClick={() => setActiveTab(id)}
                  className="inline-flex items-center gap-1.5 px-3 py-2 text-sm font-medium"
                  style={{
                    color: active ? 'var(--color-text-primary)' : 'var(--color-text-muted)',
                    borderBottom: active ? '2px solid var(--color-primary-600)' : '2px solid transparent',
                    marginBottom: -1,
                    cursor: 'pointer',
                  }}
                >
                  <Icon size={15} /> {label}
                </button>
              )
            })}
          </div>
          <div className="flex justify-end items-center gap-2 shrink-0 pb-1">
            {isCustomerTab && (
              <>
                <button
                  type="button"
                  onClick={() => setCustomFieldOpenSignal((value) => value + 1)}
                  className="inline-flex items-center gap-1.5 rounded-md px-3 py-2 text-sm font-medium"
                  style={{ border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
                >
                  <Plus size={15} /> Eigenes Feld
                </button>
                <button
                  onClick={onSave}
                  disabled={mutation.isPending || isLoading}
                  className="inline-flex items-center gap-2 rounded-md px-3 py-2 text-sm font-medium disabled:opacity-50"
                  style={{ background: 'var(--color-cta-bg, var(--color-primary-600))', color: 'var(--color-cta-fg, #fff)' }}
                >
                  <Save size={16} /> {mutation.isPending ? 'Speichern...' : 'Speichern'}
                </button>
              </>
            )}
          </div>
        </div>

        <div
          role="tabpanel"
          id="settings-panel-customers"
          aria-labelledby="settings-tab-customers"
          hidden={activeTab !== 'customers'}
        >
          {isLoading && <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>Lade Stammdaten...</p>}
          {isError && <p className="text-sm" style={{ color: 'var(--color-danger)' }}>Fehler: {(error as Error)?.message}</p>}
          {loaded && !data?.profile && (
            <p className="text-sm mb-2" style={{ color: 'var(--color-text-muted)' }}>
              Noch kein Firmenprofil angelegt - fülle die Felder aus und speichere, um es anzulegen.
            </p>
          )}

          {loaded && (
            <div className="flex flex-col gap-4">
              {GROUPS.map((group) => (
                <section key={group.title} className="flex flex-col gap-2">
                  <h2 className="text-[11px] uppercase tracking-wide font-semibold" style={{ color: 'var(--color-text-muted)' }}>
                    {group.title}
                  </h2>
                  <div className="grid gap-2 grid-cols-1 sm:grid-cols-2" style={{ maxWidth: 860 }}>
                    {group.fields.map((f) => (
                      <label key={f.key} className="flex flex-col gap-1">
                        <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{f.label}</span>
                        <input
                          type="text"
                          name={f.key}
                          value={form[f.key] ?? ''}
                          placeholder={f.placeholder}
                          onChange={(e) => setForm((prev) => ({ ...prev, [f.key]: e.target.value }))}
                          className="rounded-md px-2.5 py-1.5 text-sm"
                          style={{
                            background: 'var(--color-surface)',
                            border: '1px solid var(--color-border)',
                            color: 'var(--color-text-primary)',
                          }}
                        />
                        {f.help && <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{f.help}</span>}
                      </label>
                    ))}
                  </div>
                </section>
              ))}
              <UvaFristenForm form={form} onChange={(key, value) => setForm((prev) => ({ ...prev, [key]: value }))} />
              <CustomCustomerFields
                openCreateSignal={customFieldOpenSignal}
                onToast={(msg, type) => setToast(mkToast(msg, type))}
              />
            </div>
          )}
        </div>

        <div
          role="tabpanel"
          id="settings-panel-data"
          aria-labelledby="settings-tab-data"
          hidden={activeTab !== 'data'}
        >
          {activeTab === 'data' && (
            <div className="flex flex-col gap-4">
              <IntegrationsSection
                category="data"
                showTabs={false}
                focusService={focusSource}
                datevDelivery={loaded ? {
                  datev_email_eingangsrechnung: form.datev_email_eingangsrechnung ?? '',
                  datev_email_ausgangsrechnung: form.datev_email_ausgangsrechnung ?? '',
                  datev_email_sonstige: form.datev_email_sonstige ?? '',
                } : undefined}
                onDatevDeliveryChange={(field, value) => setForm((prev) => ({ ...prev, [field]: value }))}
                onDatevDeliverySave={onSaveDatevDelivery}
                datevDeliveryBusy={mutation.isPending}
                onToast={(msg, type) => setToast(mkToast(msg, type))}
              />
            </div>
          )}
        </div>

        <div
          role="tabpanel"
          id="settings-panel-ai"
          aria-labelledby="settings-tab-ai"
          hidden={activeTab !== 'ai'}
        >
          {activeTab === 'ai' && <IntegrationsSection category="ai" showTabs={false} onToast={(msg, type) => setToast(mkToast(msg, type))} />}
        </div>

        <div
          role="tabpanel"
          id="settings-panel-module"
          aria-labelledby="settings-tab-module"
          hidden={activeTab !== 'module'}
        >
          {activeTab === 'module' && <ModulVerwaltung onToast={(msg, type) => setToast(mkToast(msg, type))} />}
        </div>

        <div
          role="tabpanel"
          id="settings-panel-backup"
          aria-labelledby="settings-tab-backup"
          hidden={activeTab !== 'backup'}
        >
          <DatensicherungSection active={activeTab === 'backup'} onToast={(msg, type) => setToast(mkToast(msg, type))} />
        </div>
      </div>

      {toast && <Toast toast={toast} onDismiss={() => setToast(null)} />}
    </PageContainer>
  )
}


function UvaFristenForm({ form, onChange }: { form: Record<string, string>; onChange: (key: string, value: string) => void }) {
  const regeln: UstFristen = JSON.parse(form.ust_fristen || '{"jahre":[],"fristen":[]}')
  const setRegeln = (value: UstFristen) => onChange('ust_fristen', JSON.stringify(value))
  const inputStyle = { background: 'var(--color-surface)', border: '1px solid var(--color-border)', padding: 6, minWidth: 0 }
  return <section className="flex flex-col gap-2" style={{ maxWidth: 860 }}>
    <h2 className="text-sm font-semibold">Umsatzsteuer-Fristen</h2>
    <div className="grid gap-2 sm:grid-cols-2">
      <label className="flex flex-col gap-1">Voranmeldungsrhythmus
        <select aria-label="Voranmeldungsrhythmus" style={inputStyle} value={form.ust_rhythm || 'm'} onChange={(e) => onChange('ust_rhythm', e.target.value)}>
          <option value="m">Monatlich</option><option value="q">Quartalsweise</option><option value="n">Jährlich</option><option value="kleinunternehmer">Kleinunternehmer</option>
        </select>
      </label>
      <label className="flex flex-col gap-1">Dauerfristverlängerung
        <select aria-label="Dauerfristverlängerung" style={inputStyle} value={form.dauerfristverlaengerung_aktiv || '0'} onChange={(e) => onChange('dauerfristverlaengerung_aktiv', e.target.value)}>
          <option value="0">Nein</option><option value="1">Ja</option>
        </select>
      </label>
    </div>
    <p className="text-xs">Ohne Jahresregel gelten die Einstellungen oben. Jahresregeln gelten nur im angegebenen Jahr, ab dem gewählten Quartalsbeginn.</p>
    {regeln.jahre.map((regel, i) => {
      const update = (patch: Partial<UstJahresregel>) => setRegeln({ ...regeln, jahre: regeln.jahre.map((r, n) => n === i ? { ...r, ...patch } : r) })
      return <div key={i} className="grid gap-2 sm:grid-cols-5">
        <input aria-label="Jahr der UVA-Regel" style={inputStyle} type="number" placeholder="Jahr" value={regel.jahr || ''} onChange={(e) => update({ jahr: Number(e.target.value) })} />
        <select aria-label="Gültig ab" style={inputStyle} value={regel.ab_monat} onChange={(e) => update({ ab_monat: Number(e.target.value) as UstJahresregel['ab_monat'] })}>
          <option value={1}>Ab Januar</option><option value={4}>Ab April</option><option value={7}>Ab Juli</option><option value={10}>Ab Oktober</option>
        </select>
        <select aria-label="Rhythmus im Jahr" style={inputStyle} value={regel.ust_rhythm} onChange={(e) => update({ ust_rhythm: e.target.value as UstJahresregel['ust_rhythm'] })}>
          <option value="m">Monatlich</option><option value="q">Quartalsweise</option><option value="n">Jährlich</option>
        </select>
        <select aria-label="Dauerfrist im Jahr" style={inputStyle} value={regel.dauerfristverlaengerung_aktiv} onChange={(e) => update({ dauerfristverlaengerung_aktiv: Number(e.target.value) as 0 | 1 })}>
          <option value={0}>Ohne Dauerfrist</option><option value={1}>Mit Dauerfrist</option>
        </select>
        <button type="button" onClick={() => setRegeln({ ...regeln, jahre: regeln.jahre.filter((_, n) => n !== i) })}>Entfernen</button>
      </div>
    })}
    <button type="button" className="text-sm self-start" onClick={() => setRegeln({ ...regeln, jahre: [...regeln.jahre, { jahr: 0, ab_monat: 1, ust_rhythm: 'm', dauerfristverlaengerung_aktiv: 0 }] })}>Jahresregel hinzufügen</button>
    <p className="text-xs">Einzelfristen nur nach bestätigter Verlängerung eintragen. Periode: JJJJ-MM oder JJJJ-Q1 bis JJJJ-Q4.</p>
    {regeln.fristen.map((frist, i) => {
      const update = (patch: Partial<typeof frist>) => setRegeln({ ...regeln, fristen: regeln.fristen.map((r, n) => n === i ? { ...r, ...patch } : r) })
      return <div key={i} className="grid gap-2 sm:grid-cols-3">
        <input aria-label="Periode der Einzelfrist" style={inputStyle} placeholder="JJJJ-MM oder JJJJ-Q1" value={frist.periode} onChange={(e) => update({ periode: e.target.value })} />
        <input aria-label="Verlängerte Frist" style={inputStyle} type="date" value={frist.datum} onChange={(e) => update({ datum: e.target.value })} />
        <button type="button" onClick={() => setRegeln({ ...regeln, fristen: regeln.fristen.filter((_, n) => n !== i) })}>Entfernen</button>
      </div>
    })}
    <button type="button" className="text-sm self-start" onClick={() => setRegeln({ ...regeln, fristen: [...regeln.fristen, { periode: '', datum: '' }] })}>Einzelfrist hinzufügen</button>
  </section>
}
