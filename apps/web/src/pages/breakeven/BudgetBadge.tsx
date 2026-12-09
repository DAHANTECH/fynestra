import { FIRM_BUDGET } from '@/lib/breakeven/breakevenData'

// "Budget"-Marker für die variablen KI-Posten (KI-Kosten Lösung 2): kennzeichnet, dass der
// Jahres-/Break-Even-Wert (m26) ein stabiler BUDGET-Planwert ist, während der echte Ist stark
// schwankt (Monatsansicht). Erklärt die zwei Wahrheiten per Tooltip. Reine Anzeige, mkey-Join wie
// FIRM_VST (EINE Wahrheit aus breakevenData) - rendert null, wenn der Posten kein Budget-Posten ist.
const TIP =
  'Budget-Planwert: die Break-Even-Rechnung nutzt diesen stabilen Wert. ' +
  'Der tatsächliche Ist schwankt stark - siehe Monatsansicht.'

export default function BudgetBadge({ mkey }: { mkey: string }) {
  if (!FIRM_BUDGET[mkey]) return null
  return (
    <span
      title={TIP}
      aria-label="Budget-Planwert (Ist schwankt, siehe Monatsansicht)"
      style={{
        flex: '0 0 auto',
        marginLeft: 6,
        fontSize: 10,
        fontWeight: 600,
        padding: '1px 5px',
        borderRadius: 10,
        whiteSpace: 'nowrap',
        cursor: 'help',
        lineHeight: 1.4,
        color: 'var(--color-accent-text)',
        background: 'color-mix(in srgb, var(--color-accent-text) 12%, transparent)',
        border: '1px solid color-mix(in srgb, var(--color-accent-text) 35%, transparent)',
      }}
    >
      Budget
    </span>
  )
}
