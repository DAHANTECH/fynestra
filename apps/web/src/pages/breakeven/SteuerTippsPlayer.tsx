import { useEffect } from 'react'
import { create } from 'zustand'
import { SteuerTippsVideoModal } from './SteuerTippsVideoModal'

// Aktives SteuerTipps-Video liegt außerhalb des Schrittinhalts: Schritt 3 darf zuklappen, der
// minimierte Player läuft weiter (SteuerTippsPlayer ist im Fixkostenrechner außerhalb der Schritte
// eingehängt). Verlässt man den Rechner, endet das Video.
type AktivesVideo = { embedUrl: string; titel: string }

export const useSteuerTippsPlayer = create<{ aktiv: AktivesVideo | null; setAktiv: (v: AktivesVideo | null) => void }>((set) => ({
  aktiv: null,
  setAktiv: (aktiv) => set({ aktiv }),
}))

export function SteuerTippsPlayer() {
  const aktiv = useSteuerTippsPlayer((s) => s.aktiv)
  const setAktiv = useSteuerTippsPlayer((s) => s.setAktiv)
  useEffect(() => () => setAktiv(null), [setAktiv])
  if (!aktiv) return null
  return <SteuerTippsVideoModal key={aktiv.embedUrl} embedUrl={aktiv.embedUrl} titel={aktiv.titel} onClose={() => setAktiv(null)} />
}
