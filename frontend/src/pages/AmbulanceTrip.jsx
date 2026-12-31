import { useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api'
import { ModuleHeader } from '../components/ModuleHeader'
import { useAuth } from '../context/AuthContext'

export default function AmbulanceTrip() {
  const { tripId } = useParams()
  const { session } = useAuth()
  const [trip, setTrip] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let current = true
    api.ambulanceTrip(tripId, session).then((value) => { if (current) setTrip(value.trip) })
      .catch((issue) => { if (current) setError(issue.message) })
    return () => { current = false }
  }, [tripId, session])
  return <div className="dashboard-screen">
    <ModuleHeader title="Ambulance Monitoring" />
    <main className="module-page"><Link to="/ambulance">← Fleet overview</Link>
      {error && <p className="device-warning" role="alert">{error}</p>}
      <h2>{trip?.code || 'Loading trip…'}</h2>
      {trip && <p>{trip.patient_label} · {trip.status} · Simulated</p>}
    </main>
  </div>
}
