import type { ReactNode, ChangeEvent } from 'react'
import { Search } from 'lucide-react'

export interface SelectOption {
  value: string
  label: string
}

export type FilterConfig =
  | { type: 'search'; key: string; placeholder?: string }
  | { type: 'select'; key: string; label: string; options: SelectOption[] }

interface FilterBarProps {
  filters: FilterConfig[]
  values: Record<string, string>
  onChange: (key: string, value: string) => void
  actions?: ReactNode
  compact?: boolean
  searchWidth?: number
  selectWidth?: number
}

const inputBase: React.CSSProperties = {
  border: '1px solid var(--color-border)',
  borderRadius: 'var(--radius-md)',
  background: 'var(--color-surface)',
  color: 'var(--color-text-primary)',
  fontSize: 13,
  height: 34,
  paddingTop: 0,
  paddingBottom: 0,
}

export function FilterBar({
  filters,
  values,
  onChange,
  actions,
  compact = false,
  searchWidth = 200,
  selectWidth,
}: FilterBarProps) {
  const height = compact ? 30 : 34
  const fontSize = compact ? 12 : 13
  const gap = compact ? 'gap-1' : 'gap-2'

  return (
    <div className={`flex items-center ${gap} ${compact ? 'flex-nowrap' : 'flex-wrap'}`}>
      {filters.map(f => {
        if (f.type === 'search') {
          return (
            <div key={f.key} className="relative shrink-0">
              <Search
                size={13}
                className="absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none"
                style={{ color: 'var(--color-text-muted)' }}
              />
              <input
                type="text"
                placeholder={f.placeholder ?? 'Suche…'}
                value={values[f.key] ?? ''}
                onChange={(e: ChangeEvent<HTMLInputElement>) => onChange(f.key, e.target.value)}
                style={{ ...inputBase, height, fontSize, paddingLeft: 28, paddingRight: 10, width: searchWidth }}
              />
            </div>
          )
        }

        if (f.type === 'select') {
          return (
            <select
              key={f.key}
              value={values[f.key] ?? ''}
              onChange={(e: ChangeEvent<HTMLSelectElement>) => onChange(f.key, e.target.value)}
              className="shrink-0"
              style={{ ...inputBase, height, fontSize, paddingLeft: 8, paddingRight: 24, cursor: 'pointer', ...(selectWidth ? { width: selectWidth } : {}) }}
            >
              <option value="">{f.label}</option>
              {f.options.map(o => (
                <option key={o.value} value={o.value}>{o.label}</option>
              ))}
            </select>
          )
        }

        return null
      })}

      {actions && (
        <div className={`ml-auto flex items-center justify-end ${gap} ${compact ? 'flex-nowrap shrink-0' : 'flex-wrap'}`}>
          {actions}
        </div>
      )}
    </div>
  )
}
