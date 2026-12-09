import { useState } from 'react'
import { useIsMutating } from '@tanstack/react-query'
import { useUpdateBreakevenSetting, SETTING_MUTATION_KEY } from '@/lib/api/breakeven'
import { calcMargeFromVk } from '@/lib/breakeven/engine'
import { parseNum } from './rowEditor'
import HoverButton from './HoverButton'

// Marge-Mini-Rechner (byte-treu calcMarge/applyMarge): VK (netto/brutto je ust_mode) + Wareneinsatz
// -> Deckungsmarge; "Übernehmen" schreibt sie auf den marge_pct-Parameter (clamp 5..100, 0,1-Schritt).
// Klappt unter dem Deckungsmarge-Regler auf (Toggle im Aufrufer). Der Schreibpfad teilt sich den
// SETTING_MUTATION_KEY mit dem Marge-Slider -> Übernehmen ist gesperrt, solange ein Settings-Write
// laeuft (kein Lost-Update auf marge_pct).

const input: React.CSSProperties = {
  padding: '6px 8px', fontSize: 13, border: '1px solid var(--color-border)',
  background: 'var(--color-surface)', color: 'var(--color-text-primary)',
  borderRadius: 'var(--radius-sm)', width: 96, boxSizing: 'border-box', textAlign: 'right',
}

export default function MargeRechner({ ustSatz, ustMode }: { ustSatz: number; ustMode: 'netto' | 'brutto' }) {
  const update = useUpdateBreakevenSetting()
  const settingWrites = useIsMutating({ mutationKey: SETTING_MUTATION_KEY })
  const [vk, setVk] = useState('')
  const [we, setWe] = useState('')
  const dm = vk.trim() && we.trim() ? calcMargeFromVk(parseNum(vk), ustSatz, parseNum(we), ustMode) : null
  const canApply = dm != null && Number.isFinite(dm) && settingWrites === 0

  const apply = () => {
    if (!canApply || dm == null) return
    const clamped = Math.max(5, Math.min(100, dm))
    update.mutate({ marge_pct: Math.round(clamped * 10) / 10 })
  }

  return (
    <div style={{ display: 'flex', alignItems: 'flex-end', gap: 12, flexWrap: 'wrap', marginTop: 8, padding: 10, borderRadius: 'var(--radius-sm)', background: 'var(--color-surface-muted, var(--color-bg, var(--color-surface)))', border: '1px solid var(--color-border)' }}>
      <label style={{ display: 'flex', flexDirection: 'column', gap: 3, fontSize: 11, color: 'var(--color-text-muted)' }}>
        VK ({ustMode === 'netto' ? 'netto' : 'brutto'})
        <input type="number" min={0} step="1" placeholder="z.B. 500" style={input} value={vk} onChange={(e) => setVk(e.target.value)} aria-label="Verkaufspreis" />
      </label>
      <label style={{ display: 'flex', flexDirection: 'column', gap: 3, fontSize: 11, color: 'var(--color-text-muted)' }}>
        Wareneinsatz (netto)
        <input type="number" min={0} step="1" placeholder="z.B. 200" style={input} value={we} onChange={(e) => setWe(e.target.value)} aria-label="Wareneinsatz" />
      </label>
      <div style={{ fontSize: 12, color: 'var(--color-text-primary)' }}>
        = Deckungsmarge{' '}
        <b style={{ color: 'var(--color-accent-text)' }}>{dm != null ? dm.toLocaleString('de-DE', { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + ' %' : '–'}</b>
      </div>
      <HoverButton type="button" onClick={apply} disabled={!canApply}
        style={{ padding: '6px 12px', fontSize: 12, borderRadius: 'var(--radius-md)', cursor: canApply ? 'pointer' : 'not-allowed',
          border: '1px solid var(--color-primary-500)',
          background: canApply ? 'var(--color-primary-500)' : 'var(--color-surface)',
          color: canApply ? 'var(--color-cta-fg)' : 'var(--color-text-muted)' }}
        hoverStyle={{ filter: 'brightness(1.08)' }}>
        Übernehmen
      </HoverButton>
    </div>
  )
}
