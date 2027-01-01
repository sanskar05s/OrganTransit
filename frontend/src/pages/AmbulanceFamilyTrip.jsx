import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api'
import { ModuleHeader } from '../components/ModuleHeader'
import { AmbulanceMap } from '../components/ambulance/AmbulanceMap'
import { Trends } from '../components/ambulance/Trends'
import { useAuth } from '../context/AuthContext'

const FIELDS = [['hr', 'Heart rate', 'bpm'], ['spo2', 'SpO₂', '%'], ['sbp', 'Systolic BP', 'mmHg'],
  ['dbp', 'Diastolic BP', 'mmHg'], ['rr', 'Respiratory rate', '/min'], ['temp_c', 'Temperature', '°C']]

export default function AmbulanceFamilyTrip() {
  const { tripId } = useParams()
  const { session } = useAuth()
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [now, setNow] = useState(Date.now())
  const refresh = useCallback(async () => {
    try {
      setData(await api.ambulanceFamilyTrip(tripId, session))
      setError('')
    } catch (issue) {
      setData(null)
      setError(issue.message)
    }
  }, [tripId, session])
  useEffect(() => {
    refresh()
    const timer = window.setInterval(refresh, 10000)
    const clock = window.setInterval(() => setNow(Date.now()), 2000)
    return () => { window.clearInterval(timer); window.clearInterval(clock) }
  }, [refresh])
  const trip = data?.trip
  const latest = data?.latest
  return <div className="dashboard-screen">
    <ModuleHeader title="Shared Ambulance Trip" />
    <main className="module-page ambulance-detail">
      <Link to="/ambulance/family">← Shared trips</Link>
      {error && <p className="device-warning" role="alert">{error}</p>}
      {!trip && !error && <p role="status">Loading trip…</p>}
      {trip && <>
        <section className="panel ambulance-trip-head">
          <h2>{trip.code} · {trip.status}</h2>
          <p>{trip.patient_label} · {trip.complaint} · Simulated</p>
        </section>
        <section className="panel ambulance-vitals"><h2>Shared current vitals</h2>
          <div className="vital-tile-grid">{FIELDS.map(([key, label, unit]) =>
            <div className="vital-tile" key={key}><span>{label}</span>
              <strong>{latest?.[key] ?? '--'} <small>{latest?.[key] == null ? '' : unit}</small></strong></div>)}</div>
          <p>NEWS2 {latest?.news2 ?? '--'} · {latest?.level?.replace('_', ' ') || 'no data'}</p>
        </section>
        <Trends readings={data.readings} interventions={[]} historical={trip.status === 'completed'} />
        <AmbulanceMap route={data.route} latest={latest} trip={trip} now={now} />
        <section className="panel ambulance-list"><h2>Alerts</h2>
          {data.alerts.length ? data.alerts.map((alert) => <p key={alert.id}>
            {alert.resolved ? 'Resolved' : 'Active'} · {alert.message}</p>) : <p>No alerts.</p>}
        </section>
        <section className="panel ambulance-list"><h2>Transport timeline</h2>
          {data.events.length ? data.events.map((event) => <p key={event.id}>
            {new Date(event.ts).toLocaleString()} · {event.type.replaceAll('_', ' ')}</p>) : <p>No events yet.</p>}
        </section>
      </>}
    </main>
  </div>
}
