import { useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import type { ReactNode } from 'react'
import { fetchJson } from '../lib/api'
import { userLabel, useAuthUser } from '../lib/auth'
import { NAV_SECTIONS } from '../lib/nav'
import type { NavSection } from '../lib/nav'

function NavSectionBlock({ section }: { section: NavSection }) {
  const [open, setOpen] = useState(section.defaultOpen !== false)
  return (
    <div className={`nav-section${open ? ' open' : ''}`}>
      <button
        type="button"
        className="nav-section-toggle"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
      >
        <span className="nav-title">{section.title}</span>
        <span className="nav-chevron" aria-hidden>
          {open ? '▾' : '▸'}
        </span>
      </button>
      {open && (
        <>
          <p className="nav-desc">{section.description}</p>
          {section.items.map((item) => (
            <NavLink
              key={item.path}
              to={item.path}
              end={item.path === '/'}
              title={item.helpText}
              className={({ isActive }) => (isActive ? 'nav-link active' : 'nav-link')}
            >
              <span className="nav-icon" aria-hidden>
                {item.icon}
              </span>
              <span className="nav-label">{item.label}</span>
            </NavLink>
          ))}
        </>
      )}
    </div>
  )
}

export default function AppShell({ children }: { children?: ReactNode }) {
  const user = useAuthUser()
  const navigate = useNavigate()

  async function logout() {
    try {
      await fetchJson('/api/auth/logout', { method: 'POST' })
    } finally {
      navigate('/login')
    }
  }

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">Auction ETL</div>
        <div className="spacer" />
        {user && (
          <>
            <span className="muted small">{userLabel(user)}</span>
            <button className="btn" onClick={logout}>
              Log out
            </button>
          </>
        )}
      </header>
      <nav className="sidenav" aria-label="Main">
        <div className="nav-brand-note muted small">
          My records · market prices · fresher sales — Yahoo, eBay, and Gripsweat.
        </div>
        {NAV_SECTIONS.map((section) => (
          <NavSectionBlock key={section.title} section={section} />
        ))}
      </nav>
      <main className="content">{children ?? <Outlet />}</main>
    </div>
  )
}
