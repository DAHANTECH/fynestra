import { useState, useRef } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import { ChevronLeft } from 'lucide-react'
import type { NavEntry } from '@/app/modules/types'
import { MODULES } from '@/app/modules/registry'
import { deriveNavEntries, SECTION_LABEL } from '@/app/modules/derive'
import { getCurrentTier } from '@/app/modules/tier'
import { useModulZustand } from '@/app/modules/useModulZustand'

// Bewusst NICHT mehr einmalig beim Import: die Navigation muss dem
// Laufzeit-Zustand folgen, sonst wird ein Schalten erst nach einem Neuladen
// der Seite sichtbar.
function useNavEintraege(): NavEntry[] {
  useModulZustand()  // abonniert - loest ein Neurendern nach jedem Schalten aus
  return deriveNavEntries(MODULES, getCurrentTier())
}
const SETTINGS_SECTION_LABEL = SECTION_LABEL.EINSTELLUNGEN
const DRILLDOWN_PARENT_PATHS: Record<string, string> = {
  '/rechnung-erstellen': '/revenue',
}

interface Props { collapsed: boolean; onToggle: () => void }

interface TooltipState {
  visible: boolean
  label: string
  top: number
}

export function Sidebar({ collapsed, onToggle }: Props) {
  const location = useLocation()
  const [tooltip, setTooltip] = useState<TooltipState>({ visible: false, label: '', top: 0 })
  const sidebarRef = useRef<HTMLElement>(null)

  // Tooltip rechts neben der Sidebar positionieren (wie Monolith: sbr + 8px)
  function showTooltip(label: string, itemEl: HTMLElement) {
    if (!collapsed) return
    const sbRect = sidebarRef.current?.getBoundingClientRect()
    const itemRect = itemEl.getBoundingClientRect()
    if (!sbRect) return
    setTooltip({
      visible: true,
      label,
      top: itemRect.top + itemRect.height / 2,
    })
  }

  function hideTooltip() {
    setTooltip(t => ({ ...t, visible: false }))
  }

  const NAV = useNavEintraege()
  const settingsStart = NAV.findIndex(entry => entry.type === 'section' && entry.label === SETTINGS_SECTION_LABEL)
  const mainNav = settingsStart >= 0 ? NAV.slice(0, settingsStart) : NAV
  const footerNav = settingsStart >= 0 ? NAV.slice(settingsStart).filter(entry => entry.type === 'item') : []

  function renderNavEntry(entry: NavEntry, i: number, footer = false) {
    if (entry.type === 'section') {
      if (collapsed) return null
      return (
        <div
          key={i}
          className="px-2 pb-1 text-[9px] uppercase tracking-widest font-semibold select-none"
          style={{ paddingTop: 12, color: 'var(--color-nav-section)' }}
        >
          {entry.label}
        </div>
      )
    }

    const Icon = entry.icon
    return (
      <NavLink
        key={entry.path}
        to={entry.path}
        title={collapsed ? '' : entry.label}
        className={({ isActive }) => {
          const active = isActive || DRILLDOWN_PARENT_PATHS[location.pathname] === entry.path
          return [
            'nav-item group',
            'flex items-center rounded-md mb-px text-[13px] overflow-hidden',
            'transition-colors duration-100',
            collapsed ? 'justify-center px-0 py-[10px]' : 'gap-[10px] px-[10px] py-[9px]',
            active ? 'nav-item--active font-semibold' : 'font-normal',
          ].join(' ')
        }}
        style={({ isActive }) => {
          const active = isActive || DRILLDOWN_PARENT_PATHS[location.pathname] === entry.path
          return {
            color: active ? 'var(--color-nav-item-active)' : 'var(--color-nav-item)',
            background: active
              ? 'var(--color-nav-bg-active)'
              : footer
                ? 'var(--color-surface-raised)'
                : 'transparent',
            border: footer ? '1px solid var(--color-border)' : '1px solid transparent',
          }
        }}
        onMouseEnter={(e) => showTooltip(entry.label, e.currentTarget)}
        onMouseLeave={hideTooltip}
      >
        <Icon size={collapsed ? 18 : 15} className="shrink-0 opacity-75" />
        {!collapsed && (
          <>
            <span className="overflow-hidden text-ellipsis whitespace-nowrap flex-1">
              {entry.label}
            </span>
            {entry.status === 'stub' && (
              <span
                className="shrink-0 text-[9px] uppercase tracking-wide rounded px-1 py-0.5"
                style={{ color: 'var(--color-text-muted)', border: '1px solid var(--color-border)' }}
                title="Modul folgt - Datenbasis noch nicht real"
              >
                kommt noch
              </span>
            )}
          </>
        )}
      </NavLink>
    )
  }

  return (
    <>
      <aside
        ref={sidebarRef}
        className="nav-sidebar flex flex-col shrink-0 overflow-hidden"
        style={{
          width: collapsed ? 'var(--sidebar-width-collapsed)' : 'var(--sidebar-width)',
          background: 'var(--color-surface-sidebar)',
          borderRight: '1px solid var(--color-border)',
          transition: 'width 0.2s ease',
          position: 'sticky',
          top: 0,
          height: '100vh',
          zIndex: 50,
        }}
      >
        {/* Brand-Header: Logo + Toggle-Button (wie Monolith) */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: collapsed ? 0 : 9,
            padding: collapsed ? '14px 0' : '14px',
            justifyContent: collapsed ? 'center' : 'space-between',
            borderBottom: '1px solid var(--color-border)',
            flexShrink: 0,
            minHeight: 'var(--topbar-height)',
          }}
        >
          {/* Logo + Name */}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 1, minWidth: 0 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 9, minWidth: 0 }}>
              <span
                className="text-lg font-bold shrink-0"
                style={{ color: 'var(--color-accent-text)' }}
              >
                F
              </span>
              {!collapsed && (
                <span
                  className="text-[15px] font-bold whitespace-nowrap"
                  style={{ color: 'var(--color-text-primary)' }}
                >
                  ynestra
                </span>
              )}
            </div>
            {!collapsed && (
              <span
                className="text-[9.5px] font-semibold leading-tight"
                style={{ color: 'var(--color-text-muted)' }}
              >
                Financial <span style={{ color: 'var(--color-accent-text)' }}>Clarity</span>,
                <br />
                Without the <span style={{ color: 'var(--color-accent-text)' }}>Noise</span>.
              </span>
            )}
          </div>

          {/* Toggle-Button: dreht sich 180° im collapsed state (wie Monolith) */}
          {!collapsed && (
            <button
              onClick={onToggle}
              className="flex items-center justify-center w-7 h-7 rounded-md cursor-pointer shrink-0"
              style={{
                background: 'transparent',
                border: '1px solid var(--color-border)',
                color: 'var(--color-text-muted)',
                transition: 'color 0.15s',
              }}
              title="Einklappen"
            >
              <ChevronLeft size={14} />
            </button>
          )}

          {/* Im collapsed state: klick auf das "F" klappt auf */}
          {collapsed && (
            <button
              onClick={onToggle}
              style={{
                position: 'absolute',
                inset: 0,
                background: 'transparent',
                border: 'none',
                cursor: 'pointer',
                height: 'var(--topbar-height)',
              }}
              title="Aufklappen"
            />
          )}
        </div>

        {/* Nav */}
        <nav className="flex-1 overflow-y-auto overflow-x-hidden" style={{ padding: '4px 6px' }}>
          {mainNav.map((entry, i) => renderNavEntry(entry, i))}
        </nav>
        {footerNav.length > 0 && (
          <div
            style={{
              padding: '8px 6px 10px',
              borderTop: '1px solid var(--color-border)',
              background: 'color-mix(in srgb, var(--color-surface-sidebar) 88%, var(--color-surface-raised))',
              flexShrink: 0,
            }}
          >
            {footerNav.map((entry, i) => renderNavEntry(entry, i, true))}
          </div>
        )}
      </aside>

      {/* Floating Tooltip (wie Monolith: position fixed, rechts neben Sidebar) */}
      {tooltip.visible && collapsed && (
        <div
          style={{
            position: 'fixed',
            left: 'calc(var(--sidebar-width-collapsed) + 8px)',
            top: tooltip.top,
            transform: 'translateY(-50%)',
            background: '#1f2937',
            color: '#fff',
            fontSize: 12,
            fontWeight: 600,
            padding: '5px 10px',
            borderRadius: 6,
            pointerEvents: 'none',
            zIndex: 400,
            whiteSpace: 'nowrap',
          }}
        >
          {tooltip.label}
        </div>
      )}
    </>
  )
}
