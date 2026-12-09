import { Sun, Moon, PanelLeft } from 'lucide-react'
import { useTheme, ACCENTS } from '@/app/providers/ThemeProvider'

/** Kompakter Pill-Container für alle Darstellungseinstellungen:
 *  Akzentfarben (3 Dots) · Hell/Dunkel (Sonne/Mond) · Sidebar-Stil (Panel-Icon).
 *  Text-frei, rein visuell – keine Labels. */
export function AppearancePod() {
  const { isDark, toggle, accent, setAccent, sidebarDark, setSidebarDark } = useTheme()

  return (
    <div
      className="flex items-center gap-0.5 rounded-full px-2"
      style={{
        height: 34,
        background: 'var(--color-surface)',
        border: '1px solid var(--color-border)',
      }}
      role="group"
      aria-label="Darstellungseinstellungen"
    >
      {/* ── Akzentfarben ── */}
      {ACCENTS.map(a => (
        <button
          key={a.id}
          onClick={() => setAccent(a.id)}
          title={`Farbschema: ${a.label}`}
          aria-label={`Farbschema ${a.label}`}
          aria-pressed={accent === a.id}
          className="w-[18px] h-[18px] rounded-full cursor-pointer shrink-0 transition-all"
          style={{
            background: a.swatch,
            border: accent === a.id
              ? '2px solid var(--color-text-primary)'
              : '2px solid transparent',
            outline: accent === a.id
              ? '1px solid var(--color-border-strong)'
              : 'none',
            boxSizing: 'border-box',
          }}
        />
      ))}

      {/* ── Trennlinie ── */}
      <div
        aria-hidden="true"
        className="w-px h-4 mx-1 shrink-0"
        style={{ background: 'var(--color-border-strong)' }}
      />

      {/* ── Hell / Dunkel Toggle ── */}
      <button
        onClick={toggle}
        title={isDark ? 'Helles Design aktivieren' : 'Dunkles Design aktivieren'}
        aria-label={isDark ? 'Helles Design aktivieren' : 'Dunkles Design aktivieren'}
        className="flex items-center justify-center w-7 h-7 rounded-md cursor-pointer transition-colors"
        style={{
          border: 'none',
          background: 'transparent',
          color: 'var(--color-text-muted)',
        }}
      >
        {isDark ? <Sun size={14} /> : <Moon size={14} />}
      </button>

      {/* ── Trennlinie ── */}
      <div
        aria-hidden="true"
        className="w-px h-4 mx-0.5 shrink-0"
        style={{ background: 'var(--color-border-strong)' }}
      />

      {/* ── Sidebar Dunkel Toggle ── */}
      <button
        onClick={() => setSidebarDark(!sidebarDark)}
        title={sidebarDark ? 'Helle Sidebar' : 'Dunkle Sidebar'}
        aria-label={sidebarDark ? 'Sidebar: Hell umschalten' : 'Sidebar: Dunkel umschalten'}
        aria-pressed={sidebarDark}
        className="flex items-center justify-center w-7 h-7 rounded-md cursor-pointer transition-colors"
        style={{
          border: 'none',
          background: sidebarDark
            ? 'var(--color-primary-50)'
            : 'transparent',
          color: sidebarDark
            ? 'var(--color-primary-600)'
            : 'var(--color-text-muted)',
        }}
      >
        <PanelLeft size={14} />
      </button>
    </div>
  )
}
