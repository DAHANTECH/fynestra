import { useSyncExternalStore } from 'react'
import { abonniere, momentaufnahmeLesen, type ModulLaufzeit } from './runtime'

/**
 * Der Modul-Zustand als React-Quelle.
 *
 * Wer hierüber liest, rendert nach jedem Schalten automatisch neu. Genau das
 * erspart das Neuladen der Seite: Vorher wurden Navigation und Routen einmalig
 * beim Start berechnet, weshalb eine Änderung nur über einen Reload sichtbar
 * wurde - für den Nutzer sprang die ganze Anwendung kurz weg.
 *
 * `useSyncExternalStore` ist hier richtig statt eines Context: der Zustand
 * lebt ausserhalb von React (er wird schon vor dem ersten Rendern geladen und
 * auch von der Fehlergrenze geschrieben), und React soll ihn nur beobachten.
 */
export function useModulZustand(): readonly ModulLaufzeit[] {
  return useSyncExternalStore(abonniere, momentaufnahmeLesen, momentaufnahmeLesen)
}

/** Ob ein einzelnes Modul aktiv ist - reaktiv. */
export function useModulAktiv(id: string): boolean {
  const module = useModulZustand()
  // Kein Eintrag = nicht schaltbar (dashboard, settings) und damit immer an.
  // Leere Liste = Zustand nicht geladen, dann gilt fail-open ebenfalls "an".
  const eintrag = module.find(m => m.id === id)
  return eintrag === undefined ? true : eintrag.aktiv
}
