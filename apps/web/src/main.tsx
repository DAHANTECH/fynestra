import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@/styles/globals.css'
import { ladeModulZustand } from '@/app/modules/runtime'

// Der Modul-Zustand muss stehen, BEVOR `App` (und darüber der Router) geladen
// wird: der Router baut seine Routen einmalig beim Import aus der Registry.
// Daher der dynamische Import erst nach dem Laden.
//
// `ladeModulZustand` wirft nicht - schlägt der Abruf fehl, gilt alles als aktiv
// (fail-open). Die Anwendung startet also auch ohne erreichbares Backend.
async function start() {
  await ladeModulZustand()
  const { default: App } = await import('./App')
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>
  )
}

void start()
