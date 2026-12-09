import { appStorage } from '@/lib/storage'
import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'

type Theme = 'light' | 'dark'
export type Accent = 'teal' | 'magenta' | 'slate'

// 3 clean-minimalistische Themes (Brand-abgeleitet). swatch = Akzentfarbe,
// cta = Call-to-Action-Farbe (zur Vorschau im Switcher).
export const ACCENTS: { id: Accent; label: string; swatch: string; cta: string }[] = [
  { id: 'teal',    label: 'Digital Office (Teal)', swatch: '#2d8a7a', cta: '#163832' },
  { id: 'magenta', label: 'Prompt-Hub (Magenta)',  swatch: '#8b4a8a', cta: '#231320' },
  { id: 'slate',   label: 'Slate (Mono)',          swatch: '#64748b', cta: '#0f172a' },
]
const ACCENT_IDS = ACCENTS.map(a => a.id)
const ACCENT_CLASSES = ACCENTS.map(a => `accent-${a.id}`)

interface ThemeContextValue {
  theme: Theme
  toggle: () => void
  isDark: boolean
  accent: Accent
  setAccent: (a: Accent) => void
  sidebarDark: boolean
  setSidebarDark: (v: boolean) => void
}

const ThemeContext = createContext<ThemeContextValue | null>(null)

function getInitialTheme(): Theme {
  const stored = appStorage.getItem('fynestra-theme')
  if (stored === 'dark' || stored === 'light') return stored
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

function getInitialAccent(): Accent {
  const stored = appStorage.getItem('fynestra-accent')
  return (ACCENT_IDS as string[]).includes(stored ?? '') ? (stored as Accent) : 'teal'
}

function getInitialSidebarDark(): boolean {
  return appStorage.getItem('fynestra-sidebar-dark') === 'true'
}

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(getInitialTheme)
  const [accent, setAccent] = useState<Accent>(getInitialAccent)
  const [sidebarDark, setSidebarDark] = useState<boolean>(getInitialSidebarDark)

  useEffect(() => {
    const root = document.documentElement
    root.classList.toggle('dark', theme === 'dark')
    appStorage.setItem('fynestra-theme', theme)
  }, [theme])

  // Accent: genau eine accent-*-Klasse auf <html>; orthogonal zu Light/Dark.
  useEffect(() => {
    const root = document.documentElement
    root.classList.remove(...ACCENT_CLASSES)
    root.classList.add(`accent-${accent}`)
    appStorage.setItem('fynestra-accent', accent)
  }, [accent])

  // Sidebar Dark: sidebar-dark Klasse auf <html>; orthogonal zu Accent + Light/Dark.
  useEffect(() => {
    document.documentElement.classList.toggle('sidebar-dark', sidebarDark)
    appStorage.setItem('fynestra-sidebar-dark', sidebarDark ? 'true' : 'false')
  }, [sidebarDark])

  const toggle = () => setTheme(t => (t === 'dark' ? 'light' : 'dark'))

  return (
    <ThemeContext.Provider value={{ theme, toggle, isDark: theme === 'dark', accent, setAccent, sidebarDark, setSidebarDark }}>
      {children}
    </ThemeContext.Provider>
  )
}

export function useTheme(): ThemeContextValue {
  const ctx = useContext(ThemeContext)
  if (!ctx) throw new Error('useTheme muss innerhalb von ThemeProvider verwendet werden')
  return ctx
}
