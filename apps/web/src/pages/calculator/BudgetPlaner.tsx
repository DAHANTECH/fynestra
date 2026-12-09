import { useEffect, useMemo, useRef, useState } from 'react'
import { kernResult, reverseResult, type KernInput } from './kernView'
import { budgetSummary, type BudgetCls } from './budgetView'
import { fmt } from './format'
import {
  useBudgetItemsQuery, useAddBudgetItem, useUpdateBudgetItem, useDeleteBudgetItem,
  useBudgetSettingQuery, useUpdateBudgetSetting,
  type BudgetItem, type BudgetItemBody,
} from '@/lib/api/budget'
import InfoButton from './InfoButton'

// ---- Konstanten (byte-treu zum Oracle-Budget-Planer) ----
const AMOUNT_SLIDER_MAX = 5000   // rl-set-slider je Item: step 50, max 5000
const AMOUNT_SLIDER_STEP = 50
const INCOME_SLIDER_MAX = 15000  // rlBgtIncomeSlider: max 15000, step 100
const INCOME_SLIDER_STEP = 100
const LABEL_MAXLEN = 40

const cardStyle = {
  borderRadius: 'var(--radius-card)',
  border: '1px solid var(--color-border)',
  background: 'var(--color-surface)',
} as const

/** Tausenderpunkt-Anzeige (de-DE); leer bei 0 (byte-treu zur Oracle-Eingabe-Optik). */
function groupDE(n: number): string {
  return n > 0 ? n.toLocaleString('de-DE') : ''
}

export function budgetKvMon(input: KernInput, manualIncome: number | null): number {
  const base = kernResult(input)
  if (manualIncome === null) return Math.round(base.kv.gesMon)

  const reverse = reverseResult(input, manualIncome)
  if (!reverse.hasResult) return Math.round(base.kv.gesMon)

  const derived = kernResult({ ...input, ...reverse.patch })
  return Math.round(derived.kv.gesMon)
}

function clsColor(cls: BudgetCls): string {
  // Positiv = Brand-Accent (byte-treu zum Oracle, das var(--accent-hover) nutzt) - im
  // FYNESTRA-Magenta-Theme der Plum-Ton, theme-aware ueber den Token statt hartem Gruen.
  if (cls === 'positive') return 'var(--color-primary-600)'
  if (cls === 'amber') return 'var(--color-warning, #d97706)'
  return 'var(--color-danger, #dc2626)'
}

/** Ziffern aus einem Eingabewert (de-DE-Gruppierung entfernen) -> Integer. */
function parseDigits(s: string): number {
  const d = s.replace(/[^\d]/g, '')
  return d ? parseInt(d, 10) : 0
}

/**
 * Clear-✕ in einem Text-/Betrags-Feld (byte-treu zum Oracle .rl-inp-clear, Symbol U+2715). Wird vom
 * Aufrufer nur gerendert, wenn das Feld nicht leer ist; sitzt absolut am rechten Rand des relativ
 * positionierten Feld-Wrappers. tabIndex -1 (wie die Spin-Buttons): stiehlt den Tab-Fokus nicht.
 */
function ClearBtn({ testid, onClick }: { testid: string; onClick: () => void }) {
  return (
    <button
      type="button"
      tabIndex={-1}
      data-testid={testid}
      onClick={onClick}
      title="Löschen"
      className="absolute top-1/2 right-1.5 -translate-y-1/2 text-xs leading-none cursor-pointer"
      style={{ color: 'var(--color-text-muted)' }}
    >
      ✕
    </button>
  )
}

// ---- User-Item-Zeile (voll kontrolliert: der Parent haelt die Wahrheit, die Zeile meldet
//      Live-Aenderungen hoch und committet an den Commit-Grenzen) ----
interface RowProps {
  item: BudgetItem
  idx: number
  onLocalChange: (id: string, patch: Partial<Pick<BudgetItem, 'label' | 'amount'>>) => void
  onCommit: (id: string) => void
  onDelete: (id: string) => void
}

function BudgetRow({ item, idx, onLocalChange, onCommit, onDelete }: RowProps) {
  // Spin-Buttons (rlBgtSpinAmt, byte-treu): +/-50 EUR, geklemmt auf [0, AMOUNT_SLIDER_MAX].
  // Diskrete Aktion -> Live-Aenderung + sofortiger Commit (onLocalChange aktualisiert itemsRef
  // synchron, der direkt folgende onCommit liest also den frischen Wert).
  function spin(dir: number) {
    const nv = Math.max(0, Math.min(AMOUNT_SLIDER_MAX, item.amount + dir * AMOUNT_SLIDER_STEP))
    if (nv === item.amount) return
    onLocalChange(item.id, { amount: nv })
    onCommit(item.id)
  }
  return (
    <div className="grid items-center gap-2" style={{ gridTemplateColumns: '1.4fr 1fr auto' }}>
      <div className="relative">
        <input
          type="text"
          maxLength={LABEL_MAXLEN}
          data-testid={`budget-label-${idx}`}
          value={item.label}
          placeholder="Bezeichnung"
          onChange={(e) => onLocalChange(item.id, { label: e.target.value })}
          onBlur={() => onCommit(item.id)}
          className="w-full rounded-md pl-2.5 pr-7 py-1.5 text-sm outline-none"
          style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
        />
        {item.label.trim().length > 0 && (
          <ClearBtn testid={`budget-label-clear-${idx}`} onClick={() => onLocalChange(item.id, { label: '' })} />
        )}
      </div>
      <div className="flex items-center gap-1.5">
        <div className="relative w-full">
          <input
            type="text"
            inputMode="numeric"
            data-testid={`budget-amount-${idx}`}
            value={groupDE(item.amount)}
            placeholder="0"
            onChange={(e) => onLocalChange(item.id, { amount: parseDigits(e.target.value) })}
            onBlur={() => onCommit(item.id)}
            className="w-full rounded-md pl-2.5 pr-7 py-1.5 text-sm tabular-nums text-right outline-none"
            style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
          />
          {item.amount > 0 && (
            <ClearBtn testid={`budget-amount-clear-${idx}`} onClick={() => { onLocalChange(item.id, { amount: 0 }); onCommit(item.id) }} />
          )}
        </div>
        <div className="flex flex-col shrink-0 leading-none">
          <button
            type="button"
            tabIndex={-1}
            data-testid={`budget-spin-up-${idx}`}
            onClick={() => spin(1)}
            title="+50 €"
            className="text-[8px] px-1 rounded-t cursor-pointer"
            style={{ border: '1px solid var(--color-border)', borderBottom: 'none', background: 'var(--color-surface)', color: 'var(--color-text-muted)' }}
          >
            ▲
          </button>
          <button
            type="button"
            tabIndex={-1}
            data-testid={`budget-spin-down-${idx}`}
            onClick={() => spin(-1)}
            title="-50 €"
            className="text-[8px] px-1 rounded-b cursor-pointer"
            style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-muted)' }}
          >
            ▼
          </button>
        </div>
        <span className="text-xs shrink-0" style={{ color: 'var(--color-text-muted)' }}>€/Mon</span>
      </div>
      <button
        type="button"
        data-testid={`budget-delete-${idx}`}
        onClick={() => onDelete(item.id)}
        title="Zeile löschen"
        className="text-sm px-2 py-1 rounded-md cursor-pointer shrink-0"
        style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-muted)' }}
      >
        ×
      </button>
      <input
        type="range"
        min={0}
        max={AMOUNT_SLIDER_MAX}
        step={AMOUNT_SLIDER_STEP}
        data-testid={`budget-slider-${idx}`}
        value={Math.min(item.amount, AMOUNT_SLIDER_MAX)}
        onChange={(e) => onLocalChange(item.id, { amount: parseInt(e.target.value, 10) || 0 })}
        onMouseUp={() => onCommit(item.id)}
        onKeyUp={() => onCommit(item.id)}
        onTouchEnd={() => onCommit(item.id)}
        className="fyn-range fyn-range--fill"
        style={{ gridColumn: '1 / -1', width: '100%', ['--pct' as string]: `${AMOUNT_SLIDER_MAX > 0 ? (Math.min(item.amount, AMOUNT_SLIDER_MAX) / AMOUNT_SLIDER_MAX) * 100 : 0}%` }}
      />
    </div>
  )
}

/**
 * BudgetPlaner - native Budget-Planer-Sektion (B2 Slice 5) mit Backend-Persistenz. Konsumiert das
 * Kern-Netto + KV/PV aus dem geteilten `input` (kernResult), persistiert die User-Items ueber die
 * budget-API. Die KV/PV-Auto-Zeile wird VORANGESTELLT (aus kernResult.kv.gesMon abgeleitet, nicht
 * persistiert). Manuelles Budget-Netto nutzt den bestehenden Ziel-Netto-Reverse-Pfad des Kernrechners,
 * damit die Nachbarkacheln dieselbe Planungsbasis sehen. KEINE Steuermathematik hier - die Anzeige-
 * Mathematik liegt in budgetView.budgetSummary.
 */
export default function BudgetPlaner({
  input,
  targetNetto = 0,
  onLebenskosten,
  onTargetNetto,
  onTargetNettoReset,
}: {
  input: KernInput
  targetNetto?: number
  onLebenskosten?: (sum: number) => void
  onTargetNetto?: (nettoMon: number) => void
  onTargetNettoReset?: () => void
}) {
  // Kern-Werte (eine Wahrheit, aus dem geteilten input abgeleitet - kein zweiter State).
  const result = useMemo(() => kernResult(input), [input])
  const kernNetto = result.mode === 'gmbh' ? result.gfNettoMon : result.nettoMon  // Einkommens-Default

  // Server-Items, lokal gespiegelt (live fuer Slider/Eingabe + Summary). Einmal aus der Query
  // geseedet; jede Aenderung aktualisiert lokal optimistisch + feuert die Mutation. Reload-Beweis:
  // beim Remount frische Query. Keine Re-Seed nach dem ersten Laden (sonst Flicker mid-drag).
  const itemsQuery = useBudgetItemsQuery()
  const addMut = useAddBudgetItem()
  const updateMut = useUpdateBudgetItem()
  const deleteMut = useDeleteBudgetItem()
  // items (State) treibt Anzeige + Summary; itemsRef haelt denselben Stand SYNCHRON (ohne auf den
  // naechsten Render zu warten) - so liest onCommit den frisch eingetippten Wert auch dann, wenn
  // Eingabe (onChange) und Commit (onBlur/Slider-Release) im selben Tick passieren (keine
  // Stale-Closure auf den vorherigen Render-Stand). applyItems aktualisiert immer beide.
  const [items, setItems] = useState<BudgetItem[]>([])
  const itemsRef = useRef<BudgetItem[]>([])
  const seeded = useRef(false)
  // Spiegelt den userTouched-Guard des Einkommens-Overrides auf die Items: legt der Nutzer eine Zeile
  // an, BEVOR der erste GET /budget-items resolved (langsames Netz), wird der Add NICHT sofort als
  // Server-Schreibvorgang gefeuert. Sonst entstuende eine pre-Seed Zeile mit Server-id, deren Edit/
  // Delete gegen den noch ausstehenden (evtl. aelteren) Seed-Snapshot raest - ein Reconcile-Problem,
  // das sich weder per Overwrite noch per Merge sauber loesen laesst. Stattdessen wird der Add
  // zwischengespeichert und direkt NACH dem Seed persistiert (gleiche Defer-und-dann-Schreiben-
  // Disziplin wie income userTouched). So existieren pre-Seed gar keine Server-id-Zeilen.
  const pendingAdds = useRef<BudgetItemBody[]>([])
  function applyItems(next: BudgetItem[]) {
    itemsRef.current = next
    setItems(next)
  }

  // Schreib-Serialisierung je Item: zwei schnelle Commits derselben Zeile (z.B. Label-Blur, dann
  // Amount-Blur) duerfen NICHT als parallele PUTs out-of-order ankommen - sonst koennte der aeltere
  // Request den neueren Serverstand ueberschreiben (versteckter Datenverlust nach Reload). Pro id
  // wird die naechste Mutation an die vorherige gekettet -> garantierte Reihenfolge, der letzte
  // Commit gewinnt zuletzt. Ein Fehler bricht die Kette nicht (catch), loest aber resync aus.
  const writeChain = useRef<Map<string, Promise<unknown>>>(new Map())
  // Monotone Schreib-Sequenz: jeder Commit/Delete erhoeht sie. resync darf einen Server-Snapshot nur
  // dann anwenden, wenn seit resync-Beginn KEIN neuer Write kam - sonst waere der Snapshot aelter als
  // die lokale Wahrheit (Invariante: nie einen aelteren Server-Stand ueber neuere lokale Writes legen).
  const writeSeq = useRef(0)
  function enqueue(id: string, op: () => Promise<unknown>): Promise<unknown> {
    writeSeq.current += 1
    const prev = writeChain.current.get(id) ?? Promise.resolve()
    const next = prev.catch(() => {}).then(op)
    writeChain.current.set(id, next)
    return next
  }
  useEffect(() => {
    if (itemsQuery.data && !seeded.current) {
      seeded.current = true
      // Server-Baseline IMMER unbedingt etablieren (defaults + persistierte Zeilen). Kein Merge/resync
      // hier: pre-Seed gibt es dank pendingAdds keine konkurrierende lokale Item-Wahrheit zu schuetzen.
      applyItems(itemsQuery.data.items)
      // Pre-Seed vorgemerkte Adds jetzt persistieren - an dieselbe Schreibkette gehaengt wie normale
      // Adds (writeSeq-Bump, der Fehler-resync wartet sie mit ab), Reihenfolge bleibt erhalten.
      const queued = pendingAdds.current
      pendingAdds.current = []
      for (const body of queued) {
        enqueue('__add__', () => addMut.mutateAsync(body).then((data) => {
          applyItems([...itemsRef.current, data.item])
        })).catch(resync)
      }
    }
  }, [itemsQuery.data])

  // Bei einem Mutation-Fehler: autoritativ aus dem Server resynchronisieren (Wahrheit = DB). Erst die
  // noch eingereihten Schreibvorgaenge je Item abwarten (writeChain), sonst koennte der Refetch einen
  // Stand VOR einem bereits gequeueten Write lesen und ihn danach ueberschreiben (UI bliebe stale bis
  // Remount). Danach den Serverstand DIREKT uebernehmen - ohne den Seed-Guard zu toggeln (der bleibt
  // rein fuer den Erst-Seed), sodass kein konkurrierender Refetch die Re-Synchronisierung verliert.
  async function resync() {
    const startSeq = writeSeq.current
    try {
      await Promise.allSettled([...writeChain.current.values()])
      const r = await itemsQuery.refetch()
      // Nur uebernehmen, wenn waehrend des Drains/Refetch KEIN neuer Write kam. Sonst traegt der
      // lokale optimistische Stand bereits die neuere Wahrheit, und dieser Write konvergiert selbst
      // (sein Erfolg steht im Cache; sein Fehler loest seinerseits ein resync aus). Check + apply
      // laufen synchron (kein await dazwischen) -> kein TOCTOU.
      if (r.data && writeSeq.current === startSeq) applyItems(r.data.items)
    } catch {
      /* Refetch-Fehler: lokaler Stand bleibt, der naechste Reload synchronisiert. */
    }
  }

  // Manuelle Einkommens-Eingabe (Override). null = "auto" = Kern-Netto bleibt einzige Default-Quelle.
  // Ein gesetzter Wert ist ein bewusstes Ziel-Netto und wird an den vorhandenen Kern-Reverse-Pfad
  // gemeldet, damit Netto-/Sparrate-/4%-Kacheln dieselbe Planungsbasis nutzen.
  // Persistiert in budget_setting (026): aus der Query geseedet, an Commit-Grenzen (Blur / Slider-
  // Release / auto-Button) per PUT geschrieben. manualIncomeRef haelt denselben Stand SYNCHRON, damit
  // der Commit auch im selben Tick wie die Eingabe den frischen Wert liest (keine Stale-Closure).
  const [manualIncome, setManualIncome] = useState<number | null>(null)
  const manualIncomeRef = useRef<number | null>(null)
  const incomeSourceRef = useRef<'server' | 'budget' | 'target'>('server')
  // applyIncome = interner Setter (Seed/resync) - aktualisiert State + Ref synchron, OHNE den
  // userTouched-Guard zu setzen. userSetIncome = jede echte Nutzeraenderung - markiert zusaetzlich
  // userTouched, damit ein verspaeteter Seed eine bereits getaetigte Eingabe nicht ueberschreibt.
  function applyIncome(v: number | null, source: 'server' | 'budget' | 'target' = 'server') {
    manualIncomeRef.current = v
    incomeSourceRef.current = source
    setManualIncome(v)
  }
  const userTouched = useRef(false)
  function userSetIncome(v: number | null) {
    userTouched.current = true
    applyIncome(v, 'budget')
    if (v === null) onTargetNettoReset?.()
    else onTargetNetto?.(v)
  }
  const settingQuery = useBudgetSettingQuery()
  const updateSettingMut = useUpdateBudgetSetting()
  const settingSeeded = useRef(false)
  useEffect(() => {
    if (settingQuery.data && !settingSeeded.current) {
      // settingSeeded markiert "der Serverstand ist eingetroffen" - ab jetzt darf commitIncome
      // schreiben. Hat der Nutzer aber schon vor dem GET-Resolve editiert (langsames Netz), darf
      // der Seed seinen Stand NICHT ueberschreiben (Konvergenz: kein aelterer Snapshot ueber neueren
      // lokalen Write). Stattdessen wird sein Stand jetzt nachtraeglich persistiert - der davor
      // ausgeloeste commitIncome war ja noch ein No-op (nicht geseedet).
      settingSeeded.current = true
      if (userTouched.current) commitIncome()
      else if (targetNetto > 0) applyIncome(targetNetto, 'target')
      else {
        applyIncome(settingQuery.data.manual_income, 'server')
        if (settingQuery.data.manual_income !== null) onTargetNetto?.(settingQuery.data.manual_income)
      }
    }
  }, [settingQuery.data])

  useEffect(() => {
    if (targetNetto > 0) {
      if (manualIncomeRef.current !== targetNetto) applyIncome(targetNetto, 'target')
      return
    }
    if (incomeSourceRef.current === 'target') {
      applyIncome(settingQuery.data?.manual_income ?? null, 'server')
    }
  }, [targetNetto, settingQuery.data?.manual_income])

  // Schreib-Serialisierung des Singleton-Overrides: zwei schnelle Commits (z.B. Feld-Blur, dann
  // Slider-Release) duerfen NICHT als out-of-order PUTs ankommen - sonst koennte der aeltere den
  // neueren Serverstand ueberschreiben (Lost-Update, nach Reload sichtbar). Jeder Commit wird an
  // den vorherigen gekettet -> der letzte gewinnt zuletzt. settingSeq erlaubt resync, einen
  // Server-Snapshot NUR anzuwenden, wenn seither kein neuer Write kam (nie aelteren ueber neueren).
  const settingChain = useRef<Promise<unknown>>(Promise.resolve())
  const settingSeq = useRef(0)
  function commitIncome() {
    if (!settingSeeded.current) return  // vor dem Seed nichts schreiben (kein Phantom-PUT beim Mount)
    settingSeq.current += 1
    const v = manualIncomeRef.current  // frischer Stand, auch im selben Tick wie onChange
    const next = settingChain.current.catch(() => {}).then(
      () => updateSettingMut.mutateAsync({ manual_income: v })
    )
    settingChain.current = next
    next.catch(resyncIncome)
  }
  // Bei Schreibfehler autoritativ aus dem Server resynchronisieren (Wahrheit = DB). Erst die noch
  // offene Schreibkette abwarten, dann refetch; den Serverstand nur uebernehmen, wenn waehrenddessen
  // kein neuer Write kam (sonst traegt der lokale optimistische Stand bereits die neuere Wahrheit).
  async function resyncIncome() {
    const startSeq = settingSeq.current
    try {
      await settingChain.current.catch(() => {})
      const r = await settingQuery.refetch()
      if (r.data && settingSeq.current === startSeq) applyIncome(r.data.manual_income, 'server')
    } catch {
      /* Refetch-Fehler: lokaler Stand bleibt, der naechste Reload synchronisiert. */
    }
  }

  const nettoVal = manualIncome ?? kernNetto
  const kvMon = useMemo(() => budgetKvMon(input, manualIncome), [input, manualIncome])

  // Sichtbare Liste = KV/PV-Auto (vorangestellt) + User-Items. Summary ueber ALLE Betraege.
  const amounts = useMemo(() => [kvMon, ...items.map((i) => i.amount)], [kvMon, items])
  const summary = useMemo(() => budgetSummary(nettoVal, amounts), [nettoVal, amounts])

  // 4%-Regel-Sync (byte-treu zum Oracle rlBgtUpdateUeberschuss): die Summe der NICHT-Auto-Items
  // (also OHNE KV/PV) speist die Lebenshaltung des 4%-Rechners - aber NUR wenn > 0 (das Oracle
  // schreibt das Feld bei lebensTotal===0 bewusst nicht zurueck, sodass eine manuelle Eingabe dort
  // erhalten bleibt, bis der Budget-Planer wieder Items > 0 hat). Fachregel: der Sync
  // wird nachgezogen. onLkMon ist in KernRechner geliftet (eine Wahrheit). Nicht persistiert - er
  // re-derived nach Reload, weil der Budget-Seed diesen Effekt erneut feuert.
  const nonAutoSum = useMemo(() => items.reduce((sum, i) => sum + (i.amount || 0), 0), [items])
  useEffect(() => {
    if (onLebenskosten && nonAutoSum > 0) onLebenskosten(nonAutoSum)
  }, [nonAutoSum, onLebenskosten])

  // ---- Handler ----
  function onLocalChange(id: string, patch: Partial<Pick<BudgetItem, 'label' | 'amount'>>) {
    applyItems(itemsRef.current.map((i) => (i.id === id ? { ...i, ...patch } : i)))
  }
  function onCommit(id: string) {
    const it = itemsRef.current.find((i) => i.id === id)  // frischer Stand, auch im selben Tick
    if (!it) return
    const label = it.label.trim()
    if (!label) return  // leeres Label nicht persistieren (422-Vermeidung); Nutzer korrigiert
    // Lokalen Stand auf den getrimmten Wert ziehen, sonst zeigte die UI (die Refetches nach dem
    // Seed ignoriert) fuehrende/abschliessende Leerzeichen, waehrend die DB getrimmt speichert.
    if (label !== it.label) applyItems(itemsRef.current.map((i) => (i.id === id ? { ...i, label } : i)))
    const body = { label, amount: it.amount }
    enqueue(id, () => updateMut.mutateAsync({ id, body })).catch(resync)
  }
  function onDelete(id: string) {
    applyItems(itemsRef.current.filter((i) => i.id !== id))
    // ueber dieselbe je-id-Kette wie die Updates -> ein DELETE ueberholt keinen noch offenen PUT.
    enqueue(id, () => deleteMut.mutateAsync(id)).catch(resync)
  }

  const [newLabel, setNewLabel] = useState('')
  const [newAmount, setNewAmount] = useState(0)
  // Synchroner Guard gegen Doppel-POST: ein zweiter Klick auf "+" (langsames Netz, bevor onSuccess
  // die Felder leert) wuerde sonst dieselbe Zeile doppelt anlegen. addMut.isPending deckt nur den
  // Re-Render-Fall ab; der Ref greift auch im selben Tick.
  const addingRef = useRef(false)
  function addItem() {
    const label = newLabel.trim()
    if (!label || addingRef.current) return
    // VOR dem Seed: nur vormerken (kein POST), der Seed-Effekt flusht direkt danach. Felder leeren wie
    // bei Erfolg. So entsteht pre-Seed keine Server-id-Zeile -> kein Edit/Delete-Race gegen den Seed.
    if (!seeded.current) {
      pendingAdds.current.push({ label, amount: newAmount })
      setNewLabel('')
      setNewAmount(0)
      return
    }
    addingRef.current = true
    // ueber dieselbe Schreibkette/-sequenz wie Update/Delete (Konstanten-Key, da ein neues Item noch
    // keine id hat): so wartet der Fehler-resync den POST mit ab (writeSeq-Bump), statt einen aelteren
    // Snapshot ueber den frisch angelegten Eintrag zu legen. Der synchrone addingRef-Doppel-POST-Guard
    // bleibt.
    enqueue('__add__', () => addMut.mutateAsync({ label, amount: newAmount }).then((data) => {
      applyItems([...itemsRef.current, data.item])
      setNewLabel('')
      setNewAmount(0)
    }))
      .catch(resync)
      .finally(() => { addingRef.current = false })
  }

  return (
    <div className="flex flex-col gap-4">
      {/* ---- Einspalten-Summary-Karte (byte-treu zum Oracle rlBgtCard): Einkommen -> Liste -> Add
              -> Ausgaben gesamt -> Überschuss -> Hint, vertikal gestapelt ---- */}
      {/* D5: Kopf (Titel + Beschreibung) sitzt IN der Karte (erstes Kind), damit die Karte oben
          buendig mit den Ergebnis-Karten der linken Spalte startet (vorher schob der Kopf sie tiefer). */}
      <div className="p-4 flex flex-col gap-3" style={{ ...cardStyle, maxWidth: 460 }}>
        <div className="flex flex-col gap-0.5">
          <span className="flex items-center gap-1 text-sm font-semibold" style={{ color: 'var(--color-text-primary)' }}>Monats-Budget-Planer<InfoButton popupKey="monatsbudget-planer" label="Wie nutze ich den Budget-Planer?" /></span>
          <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>
            Monatliche Ausgaben gegen dein Netto - Überschuss und Sparquote (Darstellung der erfassten Überschüsse).
            Das Einkommen kommt automatisch aus dem Rechner (überschreibbar), KV/PV wird automatisch
            übernommen. Änderungen werden gespeichert.
          </span>
        </div>
        {/* Netto verfügbar / Monat (Default aus dem Kern, lokal ueberschreibbar) */}
        <div className="flex flex-col gap-1.5">
          <span className="text-sm font-medium" style={{ color: 'var(--color-text-secondary)' }}>
            Netto verfügbar / Monat:{manualIncome === null ? ' (aus Rechner)' : ' (manuell)'}
          </span>
          <div className="flex items-center gap-1.5">
            <input
              type="text"
              inputMode="numeric"
              data-testid="budget-income"
              value={groupDE(nettoVal)}
              placeholder="aus Rechner"
              onChange={(e) => {
                // Leeres Feld -> null = Auto (Kern-Netto), NICHT manuell 0. Eine getippte "0"
                // bleibt dagegen manuell 0 (explizite Eingabe). Byte-treu zum Oracle-Reset-Verhalten.
                const d = e.target.value.replace(/[^\d]/g, '')
                userSetIncome(d ? parseInt(d, 10) : null)
              }}
              onBlur={commitIncome}
              className="flex-1 rounded-md px-2.5 py-1.5 text-sm tabular-nums text-right outline-none"
              style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
            />
            <span className="text-xs shrink-0" style={{ color: 'var(--color-text-muted)' }}>€/Mon</span>
            {/* Auto-Reset (byte-treu zum Oracle rlBgtIncomeReset, Symbol U+21BA): IMMER sichtbar,
                aktiv-Styling (Accent) nur bei gesetztem Override. Klick = zurueck auf Kern-Netto
                (null=auto); bei bereits auto ein harmloser No-op. */}
            <button
              type="button"
              data-testid="budget-income-reset"
              onClick={() => { userSetIncome(null); commitIncome() }}
              title="Automatisch aus dem Rechner übernehmen"
              className="text-sm leading-none w-7 h-7 flex items-center justify-center rounded-md cursor-pointer shrink-0"
              style={manualIncome !== null
                ? { border: '1px solid var(--color-primary-500)', background: 'color-mix(in srgb, var(--color-primary-500) 12%, transparent)', color: 'var(--color-primary-600)' }
                : { border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-muted)' }}
            >
              ↺
            </button>
          </div>
          <input
            type="range"
            min={0}
            max={INCOME_SLIDER_MAX}
            step={INCOME_SLIDER_STEP}
            data-testid="budget-income-slider"
            value={Math.min(nettoVal, INCOME_SLIDER_MAX)}
            onChange={(e) => userSetIncome(parseInt(e.target.value, 10) || 0)}
            onMouseUp={commitIncome}
            onKeyUp={commitIncome}
            onTouchEnd={commitIncome}
            className="fyn-range fyn-range--fill"
            style={{ width: '100%', ['--pct' as string]: `${INCOME_SLIDER_MAX > 0 ? (Math.min(nettoVal, INCOME_SLIDER_MAX) / INCOME_SLIDER_MAX) * 100 : 0}%` }}
          />
        </div>

        <div style={{ borderTop: '1px solid var(--color-border)' }} />

        {/* KV/PV-Auto-Zeile (vorangestellt, readonly, aus dem Kern abgeleitet - nicht persistiert) */}
        <div className="grid items-center gap-2" style={{ gridTemplateColumns: '1.4fr 1fr auto' }}>
          <div className="flex flex-col">
            <span className="flex items-center gap-1 text-sm" style={{ color: 'var(--color-text-primary)' }}>KV/PV<InfoButton popupKey="kv-pv-auto" label="Wie wird KV/PV berechnet?" /></span>
            <span className="text-[10px]" style={{ color: 'var(--color-text-muted)' }}>automatisch berechnet</span>
          </div>
          <div className="flex items-center gap-1.5">
            <span
              className="w-full text-sm tabular-nums text-right px-2.5 py-1.5 rounded-md"
              data-testid="budget-kv-amount"
              style={{ background: 'var(--color-surface-raised)', color: 'var(--color-text-secondary)' }}
            >
              {groupDE(kvMon)}
            </span>
            <span className="text-xs shrink-0" style={{ color: 'var(--color-text-muted)' }}>€/Mon</span>
          </div>
          <span style={{ width: 28 }} />
        </div>

        {/* User-Items */}
        {items.map((it, idx) => (
          <BudgetRow key={it.id} item={it} idx={idx} onLocalChange={onLocalChange} onCommit={onCommit} onDelete={onDelete} />
        ))}

        {/* Hinzufuegen (mit Clear-✕ in Label + Betrag, byte-treu zum Oracle) */}
        <div className="grid items-center gap-2 pt-1" style={{ gridTemplateColumns: '1.4fr 1fr auto' }}>
          <div className="relative">
            <input
              type="text"
              maxLength={LABEL_MAXLEN}
              data-testid="budget-add-label"
              value={newLabel}
              placeholder="Ausgabe hinzufügen..."
              onChange={(e) => setNewLabel(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') addItem() }}
              className="w-full rounded-md pl-2.5 pr-7 py-1.5 text-sm outline-none"
              style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
            />
            {newLabel.trim().length > 0 && (
              <ClearBtn testid="budget-add-label-clear" onClick={() => setNewLabel('')} />
            )}
          </div>
          <div className="relative">
            <input
              type="text"
              inputMode="numeric"
              data-testid="budget-add-amount"
              value={groupDE(newAmount)}
              placeholder="€"
              onChange={(e) => setNewAmount(parseDigits(e.target.value))}
              onKeyDown={(e) => { if (e.key === 'Enter') addItem() }}
              className="w-full rounded-md pl-2.5 pr-7 py-1.5 text-sm tabular-nums text-right outline-none"
              style={{ border: '1px solid var(--color-border)', background: 'var(--color-surface)', color: 'var(--color-text-primary)' }}
            />
            {newAmount > 0 && (
              <ClearBtn testid="budget-add-amount-clear" onClick={() => setNewAmount(0)} />
            )}
          </div>
          <button
            type="button"
            data-testid="budget-add-btn"
            onClick={addItem}
            disabled={addMut.isPending}
            title="Ausgabe hinzufügen"
            className="text-sm px-3 py-1.5 rounded-md shrink-0"
            style={{ border: '1px solid var(--color-primary-500)', background: 'color-mix(in srgb, var(--color-primary-500) 10%, transparent)', color: 'var(--color-text-primary)', cursor: addMut.isPending ? 'wait' : 'pointer', opacity: addMut.isPending ? 0.6 : 1 }}
          >
            +
          </button>
        </div>

        <div style={{ borderTop: '1px solid var(--color-border)' }} />

        {/* Ausgaben gesamt */}
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>Ausgaben gesamt:</span>
          <span className="text-sm font-semibold tabular-nums" data-testid="budget-ausgaben" style={{ color: 'var(--color-text-primary)' }}>
            {summary.ausgabenStr}
          </span>
        </div>

        {/* Überschuss / freies Netto */}
        <div className="flex items-baseline justify-between gap-3">
          <span className="text-xs" style={{ color: 'var(--color-text-muted)' }}>Überschuss / freies Netto:</span>
          <span className="text-lg font-semibold tabular-nums" data-testid="budget-ueberschuss" style={{ color: clsColor(summary.cls) }}>
            {summary.ueberschussStr}
          </span>
        </div>

        <span
          className="text-xs"
          data-testid="budget-hint"
          style={{ color: nettoVal <= 0 ? 'var(--color-text-muted)' : clsColor(summary.cls) }}
        >
          {summary.hintText}
        </span>
        {nettoVal > 0 && (
          <span className="text-[11px]" style={{ color: 'var(--color-text-muted)' }}>
            Netto {fmt(nettoVal)} / Monat{manualIncome === null ? ' (aus dem Rechner)' : ''}
          </span>
        )}
      </div>
    </div>
  )
}
