import { useState, useRef, useEffect, useCallback } from 'react'

// Gemeinsamer Editor-State fuer eine editierbare Kostenzeile (firm/priv). Behebt die
// Row-Editing-Klasse invariant-level (Codex Slice 3):
//  - RESYNC: der Draft uebernimmt die Server-Wahrheit, sobald sie sich aendert (Refetch nach
//    PUT, inkl. getrimmtem name/category) - ABER nur wenn die Zeile nicht im Fokus und keine
//    Mutation pending ist. Wurde ein Server-Update waehrend Fokus/Pending uebersprungen, wird
//    es beim naechsten Blur bzw. beim Settle (isPending-Wechsel) nachgeholt (appliedRef merkt
//    sich den zuletzt uebernommenen Stand, der Effekt feuert auch auf isPending).
//  - SERIALISIERUNG: solange ein PUT laeuft (isPending), sind die Felder disabled -> kein
//    zweiter, konkurrierender Full-Row-PUT (kein Lost-Update). Nach dem Settle resynct die Zeile.
//  - ROH-STRING fuer Zahlen: numerische Felder werden als String gehalten, damit '1.' oder ein
//    leeres Feld beim Tippen erhalten bleiben; Parsing erst beim Commit (parseNum).
//
// Grenze (bewusst, lokale Single-User-App): aendert ein EXTERNER Schreiber die Server-Zeile,
// waehrend der Nutzer sie editiert, kann ein Blur-Commit den getippten (alten) Stand schreiben.
// Es gibt hier keinen zweiten Schreiber, daher kein realer Konfliktfall.
export function useRowEditor<F extends object>(serverForm: F, isPending: boolean) {
  const [form, setForm] = useState<F>(serverForm)
  const formRef = useRef(form)
  formRef.current = form
  const focusCount = useRef(0)
  const serverRef = useRef(serverForm)
  serverRef.current = serverForm
  const pendingRef = useRef(isPending)
  pendingRef.current = isPending

  // Idle (nicht im Fokus, nicht pending) -> der sichtbare Draft MUSS die Server-Wahrheit sein.
  // Vergleicht Draft gegen Server (nicht nur den serverKey), damit auch ein No-op-Blur
  // (geleerter Name, nur Whitespace) den verworfenen Edit auf den Serverstand zuruecksetzt.
  const resync = useCallback(() => {
    if (focusCount.current !== 0 || pendingRef.current) return
    if (JSON.stringify(formRef.current) !== JSON.stringify(serverRef.current)) {
      setForm(serverRef.current)
    }
  }, [])

  const serverKey = JSON.stringify(serverForm)
  // Feuert bei Server-Aenderung UND bei isPending-Wechsel (Settle holt verpasste Resyncs nach).
  useEffect(() => { resync() }, [serverKey, isPending, resync])

  const set = useCallback(<K extends keyof F>(key: K, val: F[K]) => {
    setForm((f) => ({ ...f, [key]: val }))
  }, [])

  const onFocus = useCallback(() => { focusCount.current += 1 }, [])

  // Blur: Fokuszaehler senken, Commit ausfuehren. Feuerte der Commit KEINE Mutation
  // (No-op/ungueltig), den verworfenen Draft sofort auf den Serverstand zuruecksetzen;
  // bei gefeuerter Mutation uebernimmt der Settle-Effekt den Resync (kein Flicker).
  const onBlur = useCallback((commit: () => boolean) => {
    focusCount.current = Math.max(0, focusCount.current - 1)
    if (!commit()) resync()
  }, [resync])

  return { form, set, onFocus, onBlur }
}

/**
 * Roh-String einer Zahleneingabe -> Number fuers PUT-Body. Komma wird zu Punkt; der GANZE
 * String muss eine gueltige, nicht-negative Zahl sein (Number, nicht parseFloat - sonst
 * wuerde '1e'/'1.2.3' als Praefix 1 bzw. 1.2 durchrutschen). Leer/ungueltig/negativ -> 0.
 */
export function parseNum(raw: string): number {
  const s = String(raw).trim().replace(',', '.')
  if (s === '') return 0
  const n = Number(s)
  return Number.isFinite(n) && n >= 0 ? n : 0
}

/** Wie parseNum, ABER ein leeres/ungueltiges Feld behaelt den bisherigen Wert `prev` statt still auf
 *  0 zu fallen. Verhindert die stille Datenkorruption beim Bearbeiten (Feld geleert + weggeklickt
 *  ueberschrieb einen echten Betrag mit 0). Fuer NEUE Posten gilt weiter parseNum (0 = Default). */
export function parseNumKeep(raw: string, prev: number): number {
  const s = String(raw).trim()
  if (s === '' || !(Number.isFinite(Number(s.replace(',', '.'))) && Number(s.replace(',', '.')) >= 0)) return prev
  return parseNum(raw)
}
