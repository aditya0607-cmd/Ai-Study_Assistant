import { Suspense, useEffect, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { useHealth } from '../hooks/useHealth'
import { useTheme } from '../hooks/useTheme'
import type { NavIcon } from '../types/api'
import { Icon } from './Icon'

const navItems: Array<{
  to: string
  label: string
  icon: NavIcon
  end?: boolean
}> = [
  { to: '/', label: 'Dashboard', icon: 'dashboard', end: true },
  { to: '/library', label: 'Library', icon: 'library' },
  { to: '/study', label: 'Study', icon: 'study' },
  { to: '/quiz', label: 'Quiz', icon: 'quiz' },
  { to: '/viva', label: 'Viva', icon: 'viva' },
]

function Brand() {
  return (
    <>
      <span className="brand-mark">
        <Icon name="library" className="h-5 w-5" />
      </span>
      <span>
        <span className="brand-name">AI Study Assistant</span>
        <span className="brand-caption">Your personal workspace</span>
      </span>
    </>
  )
}

function ApiStatus() {
  const health = useHealth()

  let state = 'checking'
  let label = 'Checking API'
  let detail = 'Connecting to the local workspace'

  if (health.isError) {
    state = 'error'
    label = 'API offline'
    detail = 'Backend on port 8000 is not responding'
  } else if (health.data) {
    if (health.data.database !== 'ok') {
      state = 'error'
      label = 'Database unavailable'
      detail = 'Check the backend status'
    } else if (!health.data.key_configured) {
      state = 'warning'
      label = 'AI setup needed'
      detail = 'Add an NVIDIA key to backend/.env'
    } else {
      state = 'ready'
      label = 'Workspace connected'
      detail = 'API and database are ready'
    }
  }

  return (
    <div className="api-status" aria-live="polite">
      <span className={`status-dot is-${state}`} aria-hidden="true" />
      <span className="status-copy">
        <span className="status-title">{label}</span>
        <span className="status-detail">{detail}</span>
        {health.isError ? (
          <button
            type="button"
            className="status-retry"
            onClick={() => void health.refetch()}
          >
            Retry connection
          </button>
        ) : null}
      </span>
    </div>
  )
}

export function AppShell() {
  const { theme, toggle } = useTheme()
  const health = useHealth()
  const location = useLocation()
  const [mobileNavigation, setMobileNavigation] = useState({
    open: false,
    pathname: location.pathname,
  })
  const mobileOpen =
    mobileNavigation.open && mobileNavigation.pathname === location.pathname

  useEffect(() => {
    document.body.style.overflow = mobileOpen ? 'hidden' : ''
    return () => {
      document.body.style.overflow = ''
    }
  }, [mobileOpen])

  return (
    <div className="app-shell">
      {mobileOpen ? (
        <button
          type="button"
          aria-label="Close navigation"
          className="mobile-backdrop lg:hidden"
          onClick={() =>
            setMobileNavigation({ open: false, pathname: location.pathname })
          }
        />
      ) : null}

      <aside
        className={`sidebar${mobileOpen ? ' is-open' : ''}`}
        aria-label="Sidebar"
      >
        <div className="sidebar-brand">
          <NavLink
            to="/"
            className="brand-link"
            onClick={() =>
              setMobileNavigation({ open: false, pathname: location.pathname })
            }
          >
            <Brand />
          </NavLink>
          <button
            type="button"
            onClick={() =>
              setMobileNavigation({ open: false, pathname: location.pathname })
            }
            className="sidebar-close lg:hidden"
            aria-label="Close menu"
          >
            <Icon name="close" className="h-5 w-5" />
          </button>
        </div>

        <nav className="sidebar-nav" aria-label="Workspace navigation">
          <p className="sidebar-label">Workspace</p>
          <ul className="nav-list">
            {navItems.map((item) => (
              <li key={item.to}>
                <NavLink
                  to={item.to}
                  end={item.end}
                  onClick={() =>
                    setMobileNavigation({ open: false, pathname: location.pathname })
                  }
                  className={({ isActive }) =>
                    `nav-link${isActive ? ' is-active' : ''}`
                  }
                >
                  <span className="nav-icon">
                    <Icon name={item.icon} className="h-[1.125rem] w-[1.125rem]" />
                  </span>
                  {item.label}
                </NavLink>
              </li>
            ))}
          </ul>
        </nav>

        <div className="sidebar-footer">
          <ApiStatus />
          <div className="sidebar-meta">
            <span>Version {health.data?.version ?? '0.1.0'}</span>
            <button
              type="button"
              onClick={toggle}
              className="theme-toggle"
              aria-label={
                theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'
              }
            >
              <Icon name={theme === 'dark' ? 'sun' : 'moon'} className="h-4 w-4" />
            </button>
          </div>
        </div>
      </aside>

      <div className="content-layout">
        <header className="mobile-header">
          <NavLink
            to="/"
            className="mobile-brand"
            onClick={() =>
              setMobileNavigation({ open: false, pathname: location.pathname })
            }
          >
            <Brand />
          </NavLink>
          <button
            type="button"
            onClick={() =>
              setMobileNavigation({ open: true, pathname: location.pathname })
            }
            className="mobile-menu-button"
            aria-label="Open menu"
            aria-expanded={mobileOpen}
          >
            <Icon name="menu" className="h-5 w-5" />
          </button>
        </header>

        <main className="page-content">
          <div className="content-inner">
            <Suspense fallback={<p className="stream-status">Loading…</p>}>
              <Outlet />
            </Suspense>
          </div>
        </main>
      </div>
    </div>
  )
}
