import { useState, type ReactNode } from 'react'
import { Search, SlidersHorizontal, ChevronDown } from 'lucide-react'
import { NO_CATEGORY } from './vendorMath'

// Bereich (Betrieblich/Privat) und Status (Inaktive) laufen jetzt ueber die
// Checkboxen in suppliers/index.tsx - hier nur noch der Kategorie-Filter.
interface Props {
  categories: { id: string; name: string }[]
  hasNoCategoryVendors: boolean
  catCounts: Map<string, number>
  selCats: Set<string>;            toggleCat: (id: string) => void
  search: string;                  onSearch: (s: string) => void
}

function Chip({ label, count, active, onClick }: { label: string; count: number; active: boolean; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick}
      style={{
        display: 'inline-flex', alignItems: 'center', gap: 5,
        border: `1px solid ${active ? 'var(--color-primary-600)' : 'var(--color-border)'}`,
        background: active ? 'var(--color-primary-600)' : 'var(--color-surface)',
        color: active ? '#fff' : 'var(--color-text-secondary)',
        borderRadius: 999, padding: '4px 10px', fontSize: 12, fontWeight: 500,
        cursor: 'pointer', whiteSpace: 'nowrap',
      }}>
      {label}
      <span style={{
        fontSize: 10.5, fontWeight: 700, fontVariantNumeric: 'tabular-nums',
        opacity: active ? 0.85 : 0.5,
      }}>{count}</span>
    </button>
  )
}

function Group({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex items-center gap-2 flex-wrap">
      <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--color-text-muted)', textTransform: 'uppercase', letterSpacing: '0.04em', minWidth: 64 }}>{label}</span>
      {children}
    </div>
  )
}

export function VendorFilters({
  categories, hasNoCategoryVendors, catCounts,
  selCats, toggleCat, search, onSearch,
}: Props) {
  const catCount = selCats.size
  // Default eingeklappt - nur offen, wenn bereits eine Kategorie aktiv ist.
  const [expanded, setExpanded] = useState(catCount > 0)
  const sortedCats = [...categories].sort((a, b) => a.name.localeCompare(b.name, 'de'))

  return (
    <div className="flex flex-col gap-2.5 rounded-[var(--radius-card)] px-4 py-3"
      style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)' }}>
      {/* Suche + Kategorie-Toggle */}
      <div className="flex items-center gap-2 flex-wrap">
        <div className="relative">
          <Search size={13} className="absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" style={{ color: 'var(--color-text-muted)' }} />
          <input
            type="text" placeholder="Name oder Kategorie…" value={search}
            onChange={e => onSearch(e.target.value)}
            style={{
              border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)',
              background: 'var(--color-surface)', color: 'var(--color-text-primary)',
              fontSize: 13, height: 34, paddingLeft: 28, paddingRight: 10, width: 220,
            }} />
        </div>
        <button type="button" onClick={() => setExpanded(e => !e)}
          aria-expanded={expanded}
          className="flex items-center gap-1.5"
          style={{
            border: '1px solid var(--color-border)', borderRadius: 'var(--radius-md)',
            background: expanded ? 'var(--color-surface-raised)' : 'var(--color-surface)',
            color: 'var(--color-text-secondary)', height: 34, padding: '0 12px', fontSize: 13, cursor: 'pointer',
          }}>
          <SlidersHorizontal size={14} /> Kategorie
          {catCount > 0 && (
            <span style={{ fontSize: 11, fontWeight: 700, background: 'var(--color-primary-600)', color: '#fff', borderRadius: 999, padding: '0 6px', minWidth: 18, textAlign: 'center' }}>{catCount}</span>
          )}
          <ChevronDown size={14} style={{ transform: expanded ? 'rotate(180deg)' : 'none', transition: 'transform var(--transition-fast)' }} />
        </button>
      </div>

      {expanded && (
        <Group label="Kategorie">
          {sortedCats.map(c => (
            <Chip key={c.id} label={c.name} count={catCounts.get(c.id) ?? 0}
              active={selCats.has(c.id)} onClick={() => toggleCat(c.id)} />
          ))}
          {hasNoCategoryVendors && (
            <Chip label="Ohne Kategorie" count={catCounts.get(NO_CATEGORY) ?? 0}
              active={selCats.has(NO_CATEGORY)} onClick={() => toggleCat(NO_CATEGORY)} />
          )}
        </Group>
      )}
    </div>
  )
}
