import { useEffect, useRef } from 'react'
import { useLocation } from 'react-router-dom'
import { PageContainer } from '@/components/layout/PageContainer'
import KernRechner from './KernRechner'
import LexikonContent from './LexikonContent'
import { useAppStore } from '@/app/store/appStore'
import { tarifFuer } from '@/lib/tax/estimate2026'


export default function Page() {
  const tarif = tarifFuer(useAppStore(s => s.selectedYear))
  const location = useLocation()
  const lexikonRef = useRef<HTMLDivElement>(null)

  // Deep-Link aus dem Break-Even-Rechner ("Weitere Ressourcen"): /calculator#lexikon
  // scrollt zur
  // Steuerwissens-Datenbank. KernRechner rendert Charts asynchron nach, wodurch das
  // Layout ueber dem Lexikon nach dem ersten Scroll noch waechst - daher mehrfach
  // gestaffelt nachscrollen, damit das Ziel am Ende sauber oben sitzt.
  useEffect(() => {
    if (location.hash !== '#lexikon') return
    const timers = [50, 250, 600].map((d) =>
      window.setTimeout(() => lexikonRef.current?.scrollIntoView({ behavior: 'auto', block: 'start' }), d),
    )
    return () => timers.forEach(clearTimeout)
  }, [location.hash])

  return (
    <>
      {/* Seitentitel */}
      <PageContainer
        title="Finanzrechner"
        description={`Steuerliche Rücklagen (EU / GmbH), Budget-Planung und Steuerprogression · ${tarif.hinweis}`}
      >
      </PageContainer>

      {/* Rechner und Erläuterungen */}
        <div style={{ marginTop: 20, maxWidth: 1200 }}>
          <KernRechner />
          <div className="mt-2" />
          <div id="lexikon" ref={lexikonRef} style={{ scrollMarginTop: 16 }}>
            <LexikonContent />
          </div>
        </div>

    </>
  )
}
