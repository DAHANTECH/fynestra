import type { CSSProperties } from 'react'

type Size = 'xs' | 'sm'

export default function PillSwitch<T extends string>({
  value,
  options,
  onChange,
  testIdPrefix,
  size = 'sm',
  style,
}: {
  value: T
  options: { v: T; label: string }[]
  onChange: (v: T) => void
  testIdPrefix: string
  size?: Size
  style?: CSSProperties
}) {
  const idx = Math.max(0, options.findIndex((o) => o.v === value))
  const pad = size === 'xs' ? 2 : 2
  const btnPad = size === 'xs' ? '5px 8px' : '7px 10px'
  const fontSize = size === 'xs' ? 11 : 13

  return (
    <div
      role="tablist"
      aria-label={testIdPrefix}
      data-testid={`${testIdPrefix}-switch`}
      style={{
        maxWidth: '100%',
        position: 'relative',
        display: 'flex',
        padding: pad,
        borderRadius: 999,
        border: '1px solid var(--color-border)',
        background: 'var(--color-surface)',
        gap: 0,
        ...style,
      }}
    >
      <div
        aria-hidden
        style={{
          position: 'absolute',
          top: pad,
          left: pad,
          height: `calc(100% - ${pad * 2}px)`,
          width: `calc((100% - ${pad * 2}px) / ${options.length})`,
          borderRadius: 999,
          background: 'var(--color-primary-500)',
          boxShadow: '0 2px 6px color-mix(in srgb, var(--color-text-primary) 14%, transparent)',
          transform: `translateX(${idx * 100}%)`,
          transition: 'transform 0.18s ease',
        }}
      />
      {options.map((o) => {
        const active = o.v === value
        return (
          <button
            key={o.v}
            type="button"
            role="tab"
            aria-selected={active}
            data-testid={`${testIdPrefix}-${o.v}`}
            onClick={() => onChange(o.v)}
            className="cursor-pointer whitespace-nowrap"
            style={{
              flex: 1,
              position: 'relative',
              zIndex: 1,
              border: 'none',
              background: 'transparent',
              padding: btnPad,
              borderRadius: 999,
              fontSize,
              fontWeight: active ? 700 : 600,
              color: active ? 'var(--color-cta-fg)' : 'var(--color-text-primary)',
              opacity: active ? 1 : 0.65,
              fontFamily: 'inherit',
              lineHeight: 1.1,
            }}
          >
            {o.label}
          </button>
        )
      })}
    </div>
  )
}
