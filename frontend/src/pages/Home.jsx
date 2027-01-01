import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { ModuleHeader } from '../components/ModuleHeader'
import { useAuth } from '../context/AuthContext'

export default function Home() {
  const { session, role, profileLoading } = useAuth()
  const [summary, setSummary] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    if (role !== 'doctor') return
    let current = true
    api.homeSummary(session).then((value) => { if (current) setSummary(value) })
      .catch((issue) => { if (current) setError(issue.message) })
    return () => { current = false }
  }, [role, session])
  if (profileLoading) return null
  return (
    <div className="dashboard-screen">
      <ModuleHeader title="OrganTransit" />
      <main className="module-page">
        <h2>Choose a module</h2>
        {error && <p className="device-warning" role="alert">{error}</p>}
        <div className="module-grid">
          <Link className="panel module-card" to="/dashboard">
            <h3>Organ Transport</h3>
            <p>View transport readings, routes and alerts.</p>
            {role === 'doctor' && <p>{summary ? `${summary.organ.active} active · ${summary.organ.pending} pending` : 'Loading counts…'}</p>}
          </Link>
          <Link className="panel module-card" to={role === 'doctor' ? '/ambulance' : '/ambulance/family'}>
            <h3>{role === 'doctor' ? 'Ambulance Monitoring' : 'Shared Ambulance Trips'}</h3>
            <p>{role === 'doctor' ? 'Monitor simulated ambulance trips.' : 'View ambulance trips shared with your verified account.'}</p>
            {role === 'doctor' && <p>{summary ? `${summary.ambulance.active} active · ${summary.ambulance.open_alerts} open alerts · highest NEWS2: ${summary.ambulance.highest_level || 'none'}` : 'Loading counts…'}</p>}
          </Link>
          {role !== 'doctor' && <Link className="panel module-card" to="/ambulance/demo">
            <h3>Interactive Ambulance Demo</h3>
            <p>Explore synthetic vitals and NEWS2 scoring. No trip records are used.</p>
          </Link>}
        </div>
      </main>
    </div>
  )
}
