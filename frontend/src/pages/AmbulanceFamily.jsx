import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { ModuleHeader } from '../components/ModuleHeader'
import { useAuth } from '../context/AuthContext'

export default function AmbulanceFamily() {
  const { session } = useAuth()
  const [trips, setTrips] = useState([])
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const refresh = useCallback(async () => {
    const result = await api.ambulanceFamilyTrips(session)
    setTrips(result.trips || [])
  }, [session])
  useEffect(() => {
    refresh().catch((issue) => { setTrips([]); setError(issue.message) })
    const timer = window.setInterval(() => refresh().catch(() => setTrips([])), 10000)
    return () => window.clearInterval(timer)
  }, [refresh])
  async function join(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await api.ambulanceFamilyJoin(session, code)
      setCode('')
      await refresh()
    } catch (issue) { setError(issue.message) }
    finally { setBusy(false) }
  }
  return <div className="dashboard-screen">
    <ModuleHeader title="Shared Ambulance Trips" />
    <main className="module-page">
      <h2>Ambulance trips shared with you</h2>
      <p>These are synthetic trips. Access ends four hours after completion or when a doctor removes your account.</p>
      {error && <p className="device-warning" role="alert">{error}</p>}
      <section className="panel sharing-panel">
        <h3>Join a trip</h3>
        <p>Sign in with one of the two verified email addresses allowed by the doctor.</p>
        <form className="share-code-form" onSubmit={join}>
          <label>Share code <input value={code} maxLength={32} autoComplete="off"
            onChange={(event) => setCode(event.target.value.toUpperCase())} /></label>
          <button className="btn-primary" disabled={busy || !code.trim()}>{busy ? 'Joining…' : 'Join trip'}</button>
        </form>
      </section>
      {trips.length ? <div className="fleet-grid">{trips.map((trip) =>
        <Link className="panel module-card" key={trip.id} to={`/ambulance/family/${trip.id}`}>
          <h3>{trip.code} · {trip.status}</h3>
          <p>{trip.patient_label} · {trip.complaint}</p>
          <p>View shared trip →</p>
        </Link>)}</div> : <p className="panel fleet-empty">No shared ambulance trips yet.</p>}
    </main>
  </div>
}
