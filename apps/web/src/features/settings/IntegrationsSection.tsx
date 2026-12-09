import { useEffect, useState } from 'react'
import { Brain, Database, CheckCircle2, XCircle, CircleDashed, HelpCircle, ExternalLink, Plus, Save, Trash2, X, Search } from 'lucide-react'
import { useIntegrationsQuery, useSaveCredential, useTestIntegration, useResetCredential, useResetAllCredentials, startGoogleDriveOAuth, type IntegrationStatus, type FieldSpec } from '@/lib/api/integrations'
import type { CompanyProfileUpdate } from '@/lib/api/companyProfile'
import { useCreateCustomConnection, useCustomConnectionsQuery, useDeleteCustomConnection, useUpdateCustomConnection, type CustomConnection, type CustomConnectionCategory, type CustomConnectionGroupKey } from '@/lib/api/customSettings'
import { ApiError } from '@/lib/api/client'

type Cat = IntegrationStatus['category']
type DatevDeliveryValues = Pick<
  CompanyProfileUpdate,
  'datev_email_eingangsrechnung' | 'datev_email_ausgangsrechnung' | 'datev_email_sonstige'
>

const CATEGORY: { id: Cat; label: string; Icon: typeof Brain; hint: string }[] = [
  { id: 'data', label: 'Daten-Anbindungen', Icon: Database, hint: 'Externe Dienste, aus denen Belege, Zahlungen oder Kundendaten gelesen werden.' },
  { id: 'ai', label: 'KI-Modelle', Icon: Brain, hint: 'Sprachmodelle, die Daten analysieren und Texte erzeugen.' },
]

function hasFilledField(it: IntegrationStatus, key: string): boolean {
  return Boolean(it.fields.find((field) => field.key === key)?.filled)
}

function StatusBadge({ it }: { it: IntegrationStatus }) {
  if (it.service === 'receipt_upload') {
    const hasLocalFolder = hasFilledField(it, 'local_upload_folder_path') || hasFilledField(it, 'local_receipt_database_path')
    const hasDriveFolder = hasFilledField(it, 'upload_target_folder_url') || hasFilledField(it, 'receipt_database_folder_url')
    if (it.status === 'ok') return <span className="inline-flex items-center gap-1 text-xs" style={{ color: 'var(--color-success)' }}><CheckCircle2 size={14} /> Zugriff geprüft</span>
    if (it.status === 'error') return <span className="inline-flex items-center gap-1 text-xs" style={{ color: 'var(--color-danger)' }}><XCircle size={14} /> Zugriff fehlerhaft</span>
    if (hasLocalFolder) return <span className="inline-flex items-center gap-1 text-xs" style={{ color: 'var(--color-text-muted)' }}><CircleDashed size={14} /> Lokaler Ordner hinterlegt · Zugriff nicht geprüft</span>
    if (hasDriveFolder) return <span className="inline-flex items-center gap-1 text-xs" style={{ color: 'var(--color-text-muted)' }}><CircleDashed size={14} /> Drive-Ordner vorkonfiguriert · Zugriff nicht geprüft</span>
    return <span className="inline-flex items-center gap-1 text-xs" style={{ color: 'var(--color-text-muted)' }}><CircleDashed size={14} /> nicht eingerichtet</span>
  }
  if (it.status === 'ok') return <span className="inline-flex items-center gap-1 text-xs" style={{ color: 'var(--color-success)' }}><CheckCircle2 size={14} /> Verbunden</span>
  if (it.status === 'error') return <span className="inline-flex items-center gap-1 text-xs" style={{ color: 'var(--color-danger)' }}><XCircle size={14} /> Fehler</span>
  if (it.configured) return <span className="inline-flex items-center gap-1 text-xs" style={{ color: 'var(--color-success)' }}><CheckCircle2 size={14} /> hinterlegt</span>
  return <span className="inline-flex items-center gap-1 text-xs" style={{ color: 'var(--color-text-muted)' }}><CircleDashed size={14} /> nicht hinterlegt</span>
}

// Sichtbarer Feldwert: getippter Entwurf > gespeicherter (nicht-geheimer) Wert > leer.
function shownValue(draft: Record<string, string>, f: FieldSpec): string {
  if (draft[f.key] !== undefined) return draft[f.key]
  return f.secret ? '' : (f.value ?? '')
}
function fieldPlaceholder(f: FieldSpec): string {
  if (f.secret && f.filled) return '•••••• hinterlegt - neu eintippen zum Ersetzen'
  return ''
}

function fieldFilled(it: IntegrationStatus, key: string): boolean {
  return hasFilledField(it, key)
}

const RECEIPT_UPLOAD_DEFAULT_OPTIONS = [
  { value: '', label: 'Alle / automatisch' },
  { value: 'rechnungseingang', label: 'Rechnungseingang' },
  { value: 'rechnungsausgang', label: 'Rechnungsausgang' },
  { value: 'sonstige', label: 'Sonstige' },
  { value: 'kasse', label: 'Kasse' },
]

const DATA_GROUPS = [
  {
    id: 'accounting',
    title: 'Buchhaltung & Übergabe',
    hint: 'Kanzlei-, Export- und DATEV-nahe Einstellungen.',
    services: ['lexoffice', 'datev_delivery', 'receipt_upload', 'breakeven_costs'],
  },
  {
    id: 'receipts',
    title: 'Belegquellen',
    hint: 'Kontoauszüge, Zahlungsanbieter, Shops, Mail, Drive und CRM-Kontext.',
    services: ['fyrst_csv', 'paypal', 'stripe', 'woocommerce', 'gmail', 'google_drive', 'hubspot'],
  },
  {
    id: 'other',
    title: 'Weitere Datenquellen',
    hint: 'Weitere Anbindungen, die nicht direkt im Belege-Workflow liegen.',
    services: ['wordpress', 'typeform'],
  },
]

const DATA_CUSTOM_GROUP_OPTIONS: { value: CustomConnectionGroupKey; label: string }[] = [
  { value: 'accounting', label: 'Buchhaltung & Übergabe' },
  { value: 'receipts', label: 'Belegquellen' },
  { value: 'other', label: 'Weitere Datenquellen' },
]

const AI_GROUPS = [
  {
    id: 'ai',
    title: 'KI-Modelle',
    hint: 'Modelle und Agenten für Analyse, Extraktion und Assistenz.',
    services: ['openai', 'anthropic', 'hermes', 'openclaw'],
  },
]

// Felder der synthetischen DATEV-Versand-Karte (Single Source of Truth fuer Render UND Suche -
// damit die Suche genau die sichtbaren Labels matcht, kein hand-gepflegter Heuhaufen).
const DATEV_DELIVERY_FIELDS: [string, string][] = [
  ['datev_email_eingangsrechnung', 'Eingangsrechnung'],
  ['datev_email_ausgangsrechnung', 'Ausgangsrechnung'],
  ['datev_email_sonstige', 'Sonstige'],
]
// Such-Heuhaufen der DATEV-Karte: die sichtbaren Titel-/Hinweis-Begriffe + alle Feld-Labels.
const DATEV_DELIVERY_HAYSTACK = ['datev', 'datev-versand', 'versand', 'zieladressen', 'uebergabe', 'abgabe', 'kanzlei', 'buchhaltung']
  .concat(DATEV_DELIVERY_FIELDS.map(([, label]) => label))
  .join(' ').toLowerCase()

function integrationLabel(it: IntegrationStatus): string {
  if (it.service === 'fyrst_csv') return 'Kontoauszug'
  if (it.service === 'receipt_upload') return 'Beleg-Upload'
  return it.label
}

/** Volltext-Match fuer die Settings-Suche: Anzeige-Label, Original-Label, Service-Id, Hinweis und
 *  alle Feld-Labels. q ist bereits getrimmt + lowercase. Leeres q matcht alles. */
function matchIntegration(it: IntegrationStatus, q: string): boolean {
  if (!q) return true
  const hay = [integrationLabel(it), it.label, it.service, it.note ?? '', ...it.fields.map((f) => f.label)]
    .join(' ').toLowerCase()
  return haystackMatchesQuery(hay, q)
}

/** Mehrwort-tauglicher Match: JEDES Token der Query muss im Heuhaufen vorkommen (nicht die ganze
 *  Query als zusammenhaengender Teilstring) - sonst faende 'datev versand' oder 'claude api' nichts,
 *  weil die Woerter im Heuhaufen nicht benachbart stehen. q ist bereits getrimmt + lowercase. */
function haystackMatchesQuery(haystack: string, q: string): boolean {
  return q.split(/\s+/).filter(Boolean).every((tok) => haystack.includes(tok))
}

function GmailHelp() {
  const [open, setOpen] = useState(false)
  return (
    <div className="mt-3 text-xs">
      <button onClick={() => setOpen((o) => !o)} className="inline-flex items-center gap-1" style={{ color: 'var(--color-accent-text, var(--color-primary-600))' }}>
        <HelpCircle size={13} /> {open ? 'Anleitung ausblenden' : 'Wie erstelle ich ein App-Passwort?'}
      </button>
      {open && (
        <div className="mt-2 flex flex-col gap-1.5" style={{ padding: '10px 12px', borderRadius: 'var(--radius-card)', border: '1px solid var(--color-border)', color: 'var(--color-text-muted)' }}>
          <p>Ein App-Passwort ist ein 16-stelliger Code, mit dem FYNESTRA per IMAP deine Belege/Mails lesen kann (sicherer als dein normales Passwort).</p>
          <ol className="list-decimal pl-4 flex flex-col gap-1">
            <li>In deinem Google-Konto muss die <b>2-Faktor-Bestätigung aktiv</b> sein.</li>
            <li>Öffne die Seite <b>App-Passwörter</b>, vergib einen Namen (z.B. „FYNESTRA") und erstelle es.</li>
            <li>Trage das 16-stellige Passwort (ohne Leerzeichen) hier ins Feld „App-Passwort" ein.</li>
          </ol>
          <div className="flex flex-col gap-1 mt-1">
            <a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noreferrer" className="inline-flex items-center gap-1" style={{ color: 'var(--color-accent-text, var(--color-primary-600))' }}><ExternalLink size={12} /> App-Passwörter erstellen</a>
            <a href="https://myaccount.google.com/security" target="_blank" rel="noreferrer" className="inline-flex items-center gap-1" style={{ color: 'var(--color-accent-text, var(--color-primary-600))' }}><ExternalLink size={12} /> 2-Faktor-Bestätigung aktivieren</a>
          </div>
        </div>
      )}
    </div>
  )
}

function Row({ it, draft, onChange, onSave, onTest, onReset, busy, locked }: {
  it: IntegrationStatus
  draft: Record<string, string>
  onChange: (fieldKey: string, v: string) => void
  onSave: () => void
  onTest: () => void
  onReset: () => void
  busy: boolean    // genau diese Zeile arbeitet (fuer '...'-Anzeige)
  locked: boolean  // irgendeine Aktion laeuft -> alle Buttons sperren (keine Races)
}) {
  const hasFields = it.fields.length > 0
  const canStartGoogleDriveOAuth = it.service === 'google_drive'
    && fieldFilled(it, 'client_id')
    && fieldFilled(it, 'client_secret')
  return (
    <div
      className="h-full rounded-[var(--radius-card)] p-3"
      style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
    >
      <div className="flex items-start justify-between gap-3">
        <div className="flex flex-col gap-0.5">
          <span className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>{integrationLabel(it)}</span>
          <div className="flex items-center gap-2">
            <StatusBadge it={it} />
          </div>
          {it.last_message && it.status !== 'untested' && (
            <span className="text-xs line-clamp-2" style={{ color: 'var(--color-text-muted)' }}>{it.last_message}</span>
          )}
        </div>
        {it.configured && (
          <button onClick={onReset} disabled={locked} title="Zugangsdaten entfernen" className="rounded-md px-2 py-1 text-xs disabled:opacity-50 shrink-0" style={{ border: '1px solid var(--color-border)', color: 'var(--color-text-muted)' }}>
            Zurücksetzen
          </button>
        )}
      </div>

      {it.note && (
        <p className="text-xs mt-2" style={{ color: 'var(--color-text-muted)', lineHeight: 1.35 }}>{it.note}</p>
      )}

      <div className="flex flex-wrap items-center gap-2 mt-3">
        {hasFields && (
          <>
            <button onClick={onSave} disabled={locked} className="rounded-md px-2.5 py-1.5 text-xs font-medium disabled:opacity-50" style={{ border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}>Speichern</button>
            <button onClick={onTest} disabled={locked || !it.testable || !it.configured} title={!it.testable ? 'Verbindungstest noch nicht verfügbar' : !it.configured ? 'Erst speichern' : 'Verbindung testen'} className="rounded-md px-2.5 py-1.5 text-xs font-medium disabled:opacity-50" style={{ background: 'var(--color-primary-600)', color: '#fff' }}>{busy ? '...' : 'Testen'}</button>
            {it.service === 'google_drive' && it.configured && (
              <button
                onClick={() => startGoogleDriveOAuth().catch(() => {})}
                disabled={locked || !canStartGoogleDriveOAuth}
                title={canStartGoogleDriveOAuth ? 'Google-Anmeldung starten' : 'Erst OAuth Client-ID und Client-Secret speichern'}
                className="rounded-md px-2.5 py-1.5 text-xs font-medium disabled:opacity-50"
                style={{ background: 'var(--color-primary-600)', color: '#fff' }}
              >
                {it.oauth_authorized ? 'Neu verbinden' : 'Mit Google verbinden'}
              </button>
            )}
          </>
        )}
      </div>

      {hasFields && (
        <div className="grid gap-2 mt-3 grid-cols-1">
          {it.fields.map((f) => (
            <label key={f.key} className="flex flex-col gap-1">
              <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
                {f.label}{f.filled && <span style={{ color: 'var(--color-success)' }}> ✓</span>}
              </span>
              {it.service === 'receipt_upload' && f.key === 'default_document_type' ? (
                <select
                  name={`${it.service}-${f.key}`}
                  value={shownValue(draft, f)}
                  onChange={(e) => onChange(f.key, e.target.value)}
                  className="rounded-md px-2.5 py-1.5 text-sm"
                  style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
                >
                  {RECEIPT_UPLOAD_DEFAULT_OPTIONS.map((option) => (
                    <option key={option.value || 'auto'} value={option.value}>{option.label}</option>
                  ))}
                </select>
              ) : (
                <input
                  type={f.secret ? 'password' : 'text'}
                  autoComplete="new-password"
                  spellCheck={false}
                  autoCapitalize="none"
                  name={`${it.service}-${f.key}`}
                  value={shownValue(draft, f)}
                  placeholder={fieldPlaceholder(f)}
                  onChange={(e) => onChange(f.key, e.target.value)}
                  className="rounded-md px-2.5 py-1.5 text-sm"
                  style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
                />
              )}
            </label>
          ))}
        </div>
      )}

      {it.service === 'gmail' && <GmailHelp />}
    </div>
  )
}

function DatevDeliveryCard({
  values,
  onChange,
  onSave,
  busy,
}: {
  values: DatevDeliveryValues
  onChange: (field: keyof DatevDeliveryValues, value: string) => void
  onSave: () => void
  busy: boolean
}) {
  const filledCount = [
    values.datev_email_eingangsrechnung,
    values.datev_email_ausgangsrechnung,
    values.datev_email_sonstige,
  ].filter((value) => String(value || '').trim()).length

  return (
    <div
      className="h-full rounded-[var(--radius-card)] p-3"
      style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <span className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>DATEV-Versand</span>
          <div className="mt-1">
            {filledCount > 0 ? (
              <span className="inline-flex items-center gap-1 text-xs" style={{ color: 'var(--color-success)' }}>
                <CheckCircle2 size={14} /> {filledCount}/3 Zieladressen
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 text-xs" style={{ color: 'var(--color-text-muted)' }}>
                <CircleDashed size={14} /> nicht hinterlegt
              </span>
            )}
          </div>
        </div>
        <button
          onClick={onSave}
          disabled={busy}
          className="rounded-md px-2.5 py-1.5 text-xs font-medium disabled:opacity-50"
          style={{ border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
        >
          {busy ? 'Speichert...' : 'Speichern'}
        </button>
      </div>
      <p className="text-xs mt-2" style={{ color: 'var(--color-text-muted)', lineHeight: 1.35 }}>
        Zieladressen für manuelles Einsenden an DATEV Unternehmen online.
      </p>
      <div className="grid gap-2 mt-3">
        {DATEV_DELIVERY_FIELDS.map(([field, label]) => (
          <label key={field} className="flex flex-col gap-1">
            <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>{label}</span>
            <input
              type="email"
              value={String(values[field as keyof DatevDeliveryValues] || '')}
              onChange={(event) => onChange(field as keyof DatevDeliveryValues, event.target.value)}
              className="rounded-md px-2.5 py-1.5 text-sm"
              style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
            />
          </label>
        ))}
      </div>
    </div>
  )
}

function CustomConnectionSection({ category, onToast, openCreateSignal }: {
  category: CustomConnectionCategory
  onToast: (msg: string, type?: 'success' | 'error') => void
  openCreateSignal: number
}) {
  const { data = [], isLoading } = useCustomConnectionsQuery(category)
  const createConnection = useCreateCustomConnection()
  const updateConnection = useUpdateCustomConnection()
  const deleteConnection = useDeleteCustomConnection()
  const [modalOpen, setModalOpen] = useState(false)
  const [draft, setDraft] = useState<{
    category: CustomConnectionCategory
    group_key: CustomConnectionGroupKey
    label: string
    endpoint_url: string
    api_key: string
    notes: string
  }>({ category, group_key: category === 'ai' ? 'ai' : 'receipts', label: '', endpoint_url: '', api_key: '', notes: '' })
  const [edits, setEdits] = useState<Record<string, { label: string; group_key: CustomConnectionGroupKey; endpoint_url: string; api_key: string; notes: string }>>({})
  const busy = createConnection.isPending || updateConnection.isPending || deleteConnection.isPending
  const title = category === 'ai' ? 'Eigene KI-Modelle' : 'Eigene Datenanbindungen'

  useEffect(() => {
    setDraft((prev) => ({ ...prev, category, group_key: category === 'ai' ? 'ai' : prev.group_key === 'ai' ? 'receipts' : prev.group_key }))
  }, [category])

  useEffect(() => {
    if (openCreateSignal > 0) setModalOpen(true)
  }, [openCreateSignal])

  useEffect(() => {
    setEdits((prev) => {
      const next = { ...prev }
      for (const connection of data) {
        if (!next[connection.id]) {
          next[connection.id] = {
            label: connection.label,
            group_key: connection.group_key ?? (connection.category === 'ai' ? 'ai' : 'other'),
            endpoint_url: connection.endpoint_url ?? '',
            api_key: '',
            notes: '',
          }
        }
      }
      for (const id of Object.keys(next)) {
        if (!data.some((connection) => connection.id === id)) delete next[id]
      }
      return next
    })
  }, [data])

  const fieldsFromDraft = (values: { api_key: string; notes: string }) => {
    const fields: Record<string, string> = {}
    if (values.api_key.trim()) fields.api_key = values.api_key.trim()
    if (values.notes.trim()) fields.notes = values.notes.trim()
    return fields
  }

  const onCreate = async () => {
    if (!draft.label.trim()) {
      onToast('Bitte eine Bezeichnung eingeben.', 'error')
      return
    }
    const createCategory = draft.category
    const groupKey = createCategory === 'ai' ? 'ai' : draft.group_key === 'ai' ? 'receipts' : draft.group_key
    try {
      await createConnection.mutateAsync({
        category: createCategory,
        group_key: groupKey,
        label: draft.label.trim(),
        endpoint_url: draft.endpoint_url.trim() || null,
        fields: fieldsFromDraft(draft),
      })
      setDraft({ category, group_key: category === 'ai' ? 'ai' : 'receipts', label: '', endpoint_url: '', api_key: '', notes: '' })
      setModalOpen(false)
      onToast(createCategory === 'ai' ? 'KI-Modell hinterlegt.' : 'Datenanbindung hinterlegt.')
    } catch (e) {
      onToast(e instanceof ApiError ? e.message : 'Verbindung konnte nicht angelegt werden.', 'error')
    }
  }

  const onSave = async (connection: CustomConnection) => {
    const edit = edits[connection.id]
    if (!edit) return
    const fields = fieldsFromDraft(edit)
    try {
      await updateConnection.mutateAsync({
        id: connection.id,
        category,
        group_key: edit.group_key,
        label: edit.label.trim(),
        endpoint_url: edit.endpoint_url.trim() || null,
        ...(Object.keys(fields).length > 0 ? { fields } : {}),
      })
      setEdits((prev) => ({ ...prev, [connection.id]: { ...edit, api_key: '', notes: '' } }))
      onToast('Eigene Verbindung gespeichert.')
    } catch (e) {
      onToast(e instanceof ApiError ? e.message : 'Verbindung konnte nicht gespeichert werden.', 'error')
    }
  }

  const onDelete = async (connection: CustomConnection) => {
    try {
      await deleteConnection.mutateAsync({ id: connection.id, category })
      onToast('Eigene Verbindung entfernt.')
    } catch (e) {
      onToast(e instanceof ApiError ? e.message : 'Verbindung konnte nicht entfernt werden.', 'error')
    }
  }

  const groups = category === 'data'
    ? DATA_CUSTOM_GROUP_OPTIONS.map((option) => ({
        ...option,
        items: data.filter((connection) => (connection.group_key ?? 'other') === option.value),
      })).filter((group) => group.items.length > 0)
    : [{ value: 'ai' as CustomConnectionGroupKey, label: 'Eigene KI-Modelle', items: data }]

  const renderConnectionCard = (connection: CustomConnection) => {
    const edit = edits[connection.id] ?? {
      label: connection.label,
      group_key: connection.group_key ?? (connection.category === 'ai' ? 'ai' : 'other'),
      endpoint_url: connection.endpoint_url ?? '',
      api_key: '',
      notes: '',
    }
    return (
      <div key={connection.id} className="rounded-[var(--radius-card)] p-3" style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}>
        <div className="flex items-start justify-between gap-3">
          <div>
            <span className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>{connection.label}</span>
            <div className="mt-1">
              {connection.configured ? (
                <span className="inline-flex items-center gap-1 text-xs" style={{ color: 'var(--color-success)' }}><CheckCircle2 size={14} /> Schlüssel hinterlegt</span>
              ) : (
                <span className="inline-flex items-center gap-1 text-xs" style={{ color: 'var(--color-text-muted)' }}><CircleDashed size={14} /> ohne Schlüssel</span>
              )}
            </div>
          </div>
          <button
            type="button"
            onClick={() => onDelete(connection)}
            disabled={busy}
            title="Eigene Verbindung löschen"
            className="rounded-md px-2 py-1 disabled:opacity-50"
            style={{ border: '1px solid var(--color-border)', color: 'var(--color-danger)' }}
          >
            <Trash2 size={14} />
          </button>
        </div>
        <div className="grid gap-2 mt-3">
          <input
            type="text"
            value={edit.label}
            onChange={(event) => setEdits((prev) => ({ ...prev, [connection.id]: { ...edit, label: event.target.value } }))}
            className="rounded-md px-2.5 py-1.5 text-sm"
            style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
          />
          {category === 'data' && (
            <select
              value={edit.group_key}
              onChange={(event) => setEdits((prev) => ({ ...prev, [connection.id]: { ...edit, group_key: event.target.value as CustomConnectionGroupKey } }))}
              className="rounded-md px-2.5 py-1.5 text-sm"
              style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
            >
              {DATA_CUSTOM_GROUP_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>{option.label}</option>
              ))}
            </select>
          )}
          <input
            type="text"
            value={edit.endpoint_url}
            placeholder="Endpoint / Basis-URL"
            onChange={(event) => setEdits((prev) => ({ ...prev, [connection.id]: { ...edit, endpoint_url: event.target.value } }))}
            className="rounded-md px-2.5 py-1.5 text-sm"
            style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
          />
          <input
            type="password"
            value={edit.api_key}
            placeholder={connection.configured ? '•••••• hinterlegt - neu eintippen zum Ersetzen' : 'API-Key / Token'}
            autoComplete="new-password"
            onChange={(event) => setEdits((prev) => ({ ...prev, [connection.id]: { ...edit, api_key: event.target.value } }))}
            className="rounded-md px-2.5 py-1.5 text-sm"
            style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
          />
          <input
            type="text"
            value={edit.notes}
            placeholder={connection.field_keys.includes('notes') ? 'Notiz hinterlegt - neu eintippen zum Ersetzen' : 'Notiz / Zweck'}
            onChange={(event) => setEdits((prev) => ({ ...prev, [connection.id]: { ...edit, notes: event.target.value } }))}
            className="rounded-md px-2.5 py-1.5 text-sm"
            style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
          />
        </div>
        <button
          type="button"
          onClick={() => onSave(connection)}
          disabled={busy}
          className="mt-3 inline-flex items-center justify-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium disabled:opacity-50"
          style={{ border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
        >
          <Save size={14} /> Speichern
        </button>
      </div>
    )
  }

  return (
    <section className="flex flex-col gap-2">
      <div className="flex items-center justify-between gap-3">
        <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>{title}</h2>
      </div>
      {isLoading && <p className="text-xs" style={{ color: 'var(--color-text-muted)' }}>Lade eigene Verbindungen...</p>}
      <div className="flex flex-col gap-3">
        {groups.map((group) => (
          <div key={group.value} className="flex flex-col gap-2">
            {category === 'data' && (
              <h3 className="text-xs font-semibold uppercase tracking-wide" style={{ color: 'var(--color-text-muted)' }}>{group.label}</h3>
            )}
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4 gap-3">
              {group.items.map(renderConnectionCard)}
            </div>
          </div>
        ))}
      </div>
      {modalOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center px-4"
          style={{ background: 'rgba(15, 23, 42, 0.35)' }}
          role="dialog"
          aria-modal="true"
          aria-label="Neue Verbindung einrichten"
        >
          <div className="w-full max-w-lg rounded-[var(--radius-card)] p-4 shadow-xl" style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}>
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 className="text-base font-semibold" style={{ color: 'var(--color-text-primary)' }}>Neue Verbindung einrichten</h2>
              </div>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="rounded-md p-1.5"
                style={{ border: '1px solid var(--color-border)', color: 'var(--color-text-muted)' }}
                title="Schließen"
              >
                <X size={16} />
              </button>
            </div>
            <div className="grid gap-3 mt-4">
              <label className="grid gap-1 text-xs font-medium" style={{ color: 'var(--color-text-muted)' }}>
                Typ
                <select
                  value={draft.category}
                  onChange={(event) => {
                    const nextCategory = event.target.value as CustomConnectionCategory
                    setDraft((prev) => ({
                      ...prev,
                      category: nextCategory,
                      group_key: nextCategory === 'ai' ? 'ai' : 'receipts',
                    }))
                  }}
                  className="rounded-md px-2.5 py-1.5 text-sm"
                  style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
                >
                  <option value="data">Datenanbindung</option>
                  <option value="ai">KI-Modell</option>
                </select>
              </label>
              {draft.category === 'data' && (
                <label className="grid gap-1 text-xs font-medium" style={{ color: 'var(--color-text-muted)' }}>
                  Themenbereich
                  <select
                    value={draft.group_key}
                    onChange={(event) => setDraft((prev) => ({ ...prev, group_key: event.target.value as CustomConnectionGroupKey }))}
                    className="rounded-md px-2.5 py-1.5 text-sm"
                    style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
                  >
                    {DATA_CUSTOM_GROUP_OPTIONS.map((option) => (
                      <option key={option.value} value={option.value}>{option.label}</option>
                    ))}
                  </select>
                </label>
              )}
              <label className="grid gap-1 text-xs font-medium" style={{ color: 'var(--color-text-muted)' }}>
                Bezeichnung
                <input
                  type="text"
                  value={draft.label}
                  onChange={(event) => setDraft((prev) => ({ ...prev, label: event.target.value }))}
                  className="rounded-md px-2.5 py-1.5 text-sm"
                  style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
                />
              </label>
              <label className="grid gap-1 text-xs font-medium" style={{ color: 'var(--color-text-muted)' }}>
                Endpoint / Basis-URL
                <input
                  type="text"
                  value={draft.endpoint_url}
                  onChange={(event) => setDraft((prev) => ({ ...prev, endpoint_url: event.target.value }))}
                  className="rounded-md px-2.5 py-1.5 text-sm"
                  style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
                />
              </label>
              <label className="grid gap-1 text-xs font-medium" style={{ color: 'var(--color-text-muted)' }}>
                API-Key / Token
                <input
                  type="password"
                  value={draft.api_key}
                  autoComplete="new-password"
                  onChange={(event) => setDraft((prev) => ({ ...prev, api_key: event.target.value }))}
                  className="rounded-md px-2.5 py-1.5 text-sm"
                  style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
                />
              </label>
              <label className="grid gap-1 text-xs font-medium" style={{ color: 'var(--color-text-muted)' }}>
                Notiz / Zweck
                <input
                  type="text"
                  value={draft.notes}
                  onChange={(event) => setDraft((prev) => ({ ...prev, notes: event.target.value }))}
                  className="rounded-md px-2.5 py-1.5 text-sm"
                  style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
                />
              </label>
            </div>
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="rounded-md px-3 py-1.5 text-sm"
                style={{ border: '1px solid var(--color-border)', color: 'var(--color-text-primary)' }}
              >
                Abbrechen
              </button>
              <button
                type="button"
                onClick={onCreate}
                disabled={busy}
                className="inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium disabled:opacity-50"
                style={{ background: 'var(--color-primary-600)', color: '#fff' }}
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

export function IntegrationsSection({ onToast, category, showTabs = true, focusService, datevDelivery, onDatevDeliveryChange, onDatevDeliverySave, datevDeliveryBusy = false }: {
  onToast: (msg: string, type?: 'success' | 'error') => void
  category?: Cat
  showTabs?: boolean
  focusService?: string
  datevDelivery?: DatevDeliveryValues
  onDatevDeliveryChange?: (field: keyof DatevDeliveryValues, value: string) => void
  onDatevDeliverySave?: () => void
  datevDeliveryBusy?: boolean
}) {
  const { data, isLoading } = useIntegrationsQuery()
  const save = useSaveCredential()
  const test = useTestIntegration()
  const reset = useResetCredential()
  const resetAll = useResetAllCredentials()
  const [drafts, setDrafts] = useState<Record<string, Record<string, string>>>({})
  const [busy, setBusy] = useState<string | null>(null)
  const [tab, setTab] = useState<Cat>(category ?? 'data')
  const [customConnectionOpenSignal, setCustomConnectionOpenSignal] = useState(0)
  // Settings-Suche: filtert die Anbindungs-Karten live (bleibt beim Tab-Wechsel erhalten -> Treffer
  // aus dem anderen Tab schnell erreichbar).
  const [query, setQuery] = useState('')
  const activeTab = category ?? tab

  // Rueckkehr vom Google-OAuth-Flow (?drive=...) auswerten -> Toast + URL bereinigen.
  useEffect(() => {
    const p = new URLSearchParams(window.location.search)
    const drive = p.get('drive')
    if (!drive) return
    const msg: Record<string, [string, 'success' | 'error']> = {
      connected: ['Google Drive verbunden ✓', 'success'],
      denied: ['Google-Anmeldung abgebrochen.', 'error'],
      invalid: ['Sitzung abgelaufen - bitte erneut verbinden.', 'error'],
      tokenfail: ['Verbindung fehlgeschlagen - Client-ID/Secret prüfen.', 'error'],
    }
    const m = msg[drive]
    if (m) onToast(m[0], m[1])
    window.history.replaceState({}, '', window.location.pathname)
  }, [onToast])

  const setField = (service: string, fieldKey: string, v: string) =>
    setDrafts((p) => ({ ...p, [service]: { ...(p[service] ?? {}), [fieldKey]: v } }))

  const onSave = async (it: IntegrationStatus) => {
    const draft = drafts[it.service] ?? {}
    const fields: Record<string, string> = {}
    for (const f of it.fields) {
      const v = (draft[f.key] ?? '').trim()
      if (it.service === 'receipt_upload' && f.key === 'default_document_type' && draft[f.key] !== undefined) {
        fields[f.key] = v
        continue
      }
      if (v) fields[f.key] = v  // nur getippte Werte; ungeaenderte bleiben per Backend-Merge
    }
    if (Object.keys(fields).length === 0) { onToast('Bitte mindestens ein Feld ausfüllen.', 'error'); return }
    setBusy(it.service)
    try {
      await save.mutateAsync({ service: it.service, fields })
      setDrafts((p) => ({ ...p, [it.service]: {} }))
      onToast(`${it.label}: gespeichert ✓`)
    } catch (e) {
      onToast(e instanceof ApiError ? e.message : 'Speichern fehlgeschlagen.', 'error')
    } finally { setBusy(null) }
  }

  const onTest = async (it: IntegrationStatus) => {
    setBusy(it.service)
    try {
      const res = await test.mutateAsync(it.service)
      onToast(`${it.label}: ${res.message}`, res.ok ? 'success' : 'error')
    } catch (e) {
      onToast(e instanceof ApiError ? e.message : 'Test fehlgeschlagen.', 'error')
    } finally { setBusy(null) }
  }

  const onReset = async (it: IntegrationStatus) => {
    setBusy(it.service)
    try {
      await reset.mutateAsync(it.service)
      setDrafts((p) => ({ ...p, [it.service]: {} }))
      onToast(`${it.label}: Zugangsdaten entfernt.`)
    } catch (e) {
      onToast(e instanceof ApiError ? e.message : 'Zurücksetzen fehlgeschlagen.', 'error')
    } finally { setBusy(null) }
  }

  const onResetAll = async () => {
    if (!window.confirm('Wirklich ALLE gespeicherten Zugangsdaten (alle Dienste) löschen? Das kann nicht rückgängig gemacht werden.')) return
    setBusy('__all__')
    try {
      const res = await resetAll.mutateAsync()
      setDrafts({})
      onToast(`${res.removed_count} Anbindung(en) gelöscht.`)
    } catch (e) {
      onToast(e instanceof ApiError ? e.message : 'Löschen fehlgeschlagen.', 'error')
    } finally { setBusy(null) }
  }

  const items = (data ?? []).filter((it) => it.category === activeTab)
  const anyConfigured = (data ?? []).some((it) => it.configured)
  const integrationByService = new Map(items.map((it) => [it.service, it]))
  const groups = activeTab === 'data' ? DATA_GROUPS : AI_GROUPS
  const groupedServices = new Set(groups.flatMap((group) => group.services))
  const fallbackItems = items.filter((it) => !groupedServices.has(it.service))

  // --- Suche ---
  const q = query.trim().toLowerCase()
  const allByService = new Map((data ?? []).map((it) => [it.service, it]))
  // DATEV-Versand ist eine SYNTHETISCHE Karte (aus den datevDelivery-Props, kein Backend-Service).
  const datevDeliveryShown = activeTab === 'data' && !!datevDelivery && !!onDatevDeliveryChange && !!onDatevDeliverySave
  const serviceMatchesQuery = (service: string): boolean => {
    if (!q) return true
    if (service === 'datev_delivery') return haystackMatchesQuery(DATEV_DELIVERY_HAYSTACK, q)
    const it = integrationByService.get(service) ?? allByService.get(service)
    return it ? matchIntegration(it, q) : false
  }
  const otherTab: Cat = activeTab === 'data' ? 'ai' : 'data'
  const otherTabLabel = CATEGORY.find((c) => c.id === otherTab)?.label ?? ''
  const otherMatches = q ? (data ?? []).filter((it) => it.category === otherTab && matchIntegration(it, q)).length : 0
  // activeMatches inkl. der synthetischen DATEV-Karte (sonst zeigt die UI faelschlich "Keine Treffer",
  // obwohl die DATEV-Karte sichtbar ist).
  const datevMatches = datevDeliveryShown && serviceMatchesQuery('datev_delivery') ? 1 : 0
  const activeMatches = q ? items.filter((it) => matchIntegration(it, q)).length + datevMatches : items.length
  const createLabel = activeTab === 'ai' ? 'KI-Modell hinzufügen' : 'Neue Datenanbindung'
  const actionBar = (
    <div className="flex items-center justify-end gap-2">
      <button
        type="button"
        onClick={() => setCustomConnectionOpenSignal((value) => value + 1)}
        className="inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium"
        style={{ background: 'var(--color-primary-600)', color: 'var(--color-cta-fg, #fff)' }}
      >
        <Plus size={14} /> {createLabel}
      </button>
      {anyConfigured && (
        <button
          type="button"
          onClick={onResetAll}
          disabled={busy !== null}
          className="rounded-md px-3 py-1.5 text-xs disabled:opacity-50"
          style={{ border: '1px solid var(--color-danger)', color: 'var(--color-danger)' }}
        >
          {busy === '__all__' ? 'Lösche...' : 'Alle Anbindungen löschen'}
        </button>
      )}
    </div>
  )

  const renderIntegrationCard = (service: string) => {
    if (!serviceMatchesQuery(service)) return null
    if (service === 'datev_delivery') {
      if (!datevDelivery || !onDatevDeliveryChange || !onDatevDeliverySave) return null
      return (
        <div
          key={service}
          id={`integration-${service}`}
          style={{
            outline: focusService === service ? '2px solid var(--color-primary-600)' : 'none',
            outlineOffset: 2,
            borderRadius: 'var(--radius-card)',
          }}
        >
          <DatevDeliveryCard
            values={datevDelivery}
            onChange={onDatevDeliveryChange}
            onSave={onDatevDeliverySave}
            busy={datevDeliveryBusy}
          />
        </div>
      )
    }

    const it = integrationByService.get(service)
    if (!it) return null
    return (
      <div
        key={it.service}
        id={`integration-${it.service}`}
        style={{
          outline: focusService === it.service ? '2px solid var(--color-primary-600)' : 'none',
          outlineOffset: 2,
          borderRadius: 'var(--radius-card)',
        }}
      >
        <Row
          it={it}
          draft={drafts[it.service] ?? {}}
          onChange={(fk, v) => setField(it.service, fk, v)}
          onSave={() => onSave(it)}
          onTest={() => onTest(it)}
          onReset={() => onReset(it)}
          busy={busy === it.service}
          locked={busy !== null || datevDeliveryBusy}
        />
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-4 max-w-none">
      {showTabs ? (
        <div className="flex items-end justify-between gap-3" style={{ borderBottom: '1px solid var(--color-border)' }}>
          <div className="flex gap-1" role="tablist" aria-label="Einstellungsbereich">
            {CATEGORY.map(({ id, label, Icon }) => (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={activeTab === id}
                onClick={() => setTab(id)}
                className="inline-flex items-center gap-1.5 px-3 py-2 text-sm font-medium"
                style={{
                  color: activeTab === id ? 'var(--color-text-primary)' : 'var(--color-text-muted)',
                  borderBottom: activeTab === id ? '2px solid var(--color-primary-600)' : '2px solid transparent',
                  marginBottom: -1,
                }}
              >
                <Icon size={15} /> {label}
              </button>
            ))}
          </div>
          <div className="pb-1">{actionBar}</div>
        </div>
      ) : (
        actionBar
      )}

      {/* Suche: filtert die Anbindungs-Karten live; findet auch Treffer im anderen Tab. */}
      <div style={{ position: 'relative', maxWidth: 360 }}>
        <Search size={15} aria-hidden style={{ position: 'absolute', left: 10, top: '50%', transform: 'translateY(-50%)', color: 'var(--color-text-muted)' }} />
        <input
          type="search"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Anbindung suchen (z.B. Claude, Fixkosten, Drive)..."
          aria-label="Einstellungen durchsuchen"
          className="w-full text-sm rounded-md"
          style={{ padding: '7px 30px 7px 32px', border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
        />
        {query && (
          <button type="button" onClick={() => setQuery('')} aria-label="Suche leeren"
            style={{ position: 'absolute', right: 8, top: '50%', transform: 'translateY(-50%)', border: 0, background: 'none', cursor: 'pointer', color: 'var(--color-text-muted)', lineHeight: 0 }}>
            <X size={15} />
          </button>
        )}
      </div>

      {/* Tab-uebergreifender Hinweis: Treffer im anderen Tab schnell erreichbar (z.B. 'Claude' liegt
          unter KI-Modelle, nicht unter Datenanbindung). */}
      {q && otherMatches > 0 && !category && (
        <p className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
          {otherMatches} {otherMatches === 1 ? 'Treffer' : 'Treffer'} auch unter{' '}
          <button type="button" onClick={() => setTab(otherTab)} className="font-medium underline" style={{ color: 'var(--color-accent-text, var(--color-primary-600))' }}>
            {otherTabLabel}
          </button>.
        </p>
      )}

      {isLoading && <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>Lade...</p>}

      {q && activeMatches === 0 && (
        <p className="text-sm" style={{ color: 'var(--color-text-muted)' }}>
          Keine Anbindung in diesem Tab gefunden{otherMatches > 0 ? ` - aber ${otherMatches} unter ${otherTabLabel}.` : '.'}
        </p>
      )}

      <div className="flex flex-col gap-5">
        {groups.map((group) => {
          const cards = group.services.map(renderIntegrationCard)
          if (cards.every((card) => card === null)) return null
          return (
            <section key={group.id} className="flex flex-col gap-2">
              <div>
                <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>{group.title}</h2>
                <p className="text-xs mt-0.5" style={{ color: 'var(--color-text-muted)' }}>{group.hint}</p>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4 gap-3">
                {cards}
              </div>
            </section>
          )
        })}

        {fallbackItems.length > 0 && (
          <section className="flex flex-col gap-2">
            <div>
              <h2 className="text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>Sonstige Anbindungen</h2>
              <p className="text-xs mt-0.5" style={{ color: 'var(--color-text-muted)' }}>Weitere im System vorhandene Integrationen.</p>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4 gap-3">
              {fallbackItems.map((it) => renderIntegrationCard(it.service))}
            </div>
          </section>
        )}

        {!q && (
          <CustomConnectionSection
            category={activeTab}
            openCreateSignal={customConnectionOpenSignal}
            onToast={onToast}
          />
        )}
      </div>
    </div>
  )
}
