import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { useAuth } from '../context/AuthContext'

export function ModuleHeader({ title, children }) {
  const { role, fullName, signOut } = useAuth()
  const location = useLocation()
  const [theme, setTheme] = useState(() => localStorage.getItem('theme') || 'dark')
  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    localStorage.setItem('theme', theme)
  }, [theme])
  return (
    <header className="dashboard-header module-header">
      <h1>{title}</h1>
      <nav aria-label="Modules" className="module-nav">
        <Link to="/home" aria-current={location.pathname === '/home' ? 'page' : undefined}>Home</Link>
        <Link to="/dashboard" aria-current={location.pathname === '/dashboard' ? 'page' : undefined}>Organ Transport</Link>
        {role === 'doctor' && <Link to="/ambulance" aria-current={location.pathname.startsWith('/ambulance') ? 'page' : undefined}>Ambulance Monitoring</Link>}
        {role !== 'doctor' && <Link to="/ambulance/demo" aria-current={location.pathname === '/ambulance/demo' ? 'page' : undefined}>Ambulance Demo</Link>}
        {role !== 'doctor' && <Link to="/ambulance/family" aria-current={location.pathname.startsWith('/ambulance/family') ? 'page' : undefined}>Shared Ambulance Trips</Link>}
      </nav>
      <div className="user-badge">
        <span>{fullName || 'User'} &middot; {role}</span>
        {children}
        <button onClick={() => setTheme((value) => value === 'dark' ? 'light' : 'dark')} title="Toggle theme">
          {theme === 'dark' ? '☀️' : '🌙'}
        </button>
        <button onClick={signOut}>Log out</button>
      </div>
    </header>
  )
}
