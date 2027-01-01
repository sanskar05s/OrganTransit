import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api'
import { AlertToastStack } from '../components/AlertToastStack'
import { ModuleHeader } from '../components/ModuleHeader'
import { AmbulanceMap } from '../components/ambulance/AmbulanceMap'
import { AmbulanceSharing } from '../components/ambulance/AmbulanceSharing'
import { Controls } from '../components/ambulance/Controls'
import { EcgTrace } from '../components/ambulance/EcgTrace'
import { Trends } from '../components/ambulance/Trends'
import { Summary } from '../components/ambulance/Summary'
import { Vitals } from '../components/ambulance/Vitals'
import { useAuth } from '../context/AuthContext'
import { supabase } from '../supabaseClient'

const STALE_AFTER_MS = 10000
const ALERT_EVENTS = new Set(['alert_opened', 'alert_escalated', 'alert_resolved'])

export default function AmbulanceTrip() {
  const { tripId } = useParams()
  const { session } = useAuth()
  const [trip, setTrip] = useState(null)
  const [latest, setLatest] = useState(null)
  const [route, setRoute] = useState(null)
  const [readings, setReadings] = useState([])
  const [alerts, setAlerts] = useState([])
  const [interventions, setInterventions] = useState([])
  const [events, setEvents] = useState([])
  const [toasts, setToasts] = useState([])
  const [alertsOnly, setAlertsOnly] = useState(false)
  const [moreEvents, setMoreEvents] = useState(false)
  const [fallback, setFallback] = useState(false)
  const [busy, setBusy] = useState(true)
  const [error, setError] = useState('')
  const [now, setNow] = useState(Date.now())

  const refresh = useCallback(async () => {
    const [tripData, routeData, readingData, alertData, interventionData, eventData] = await Promise.all([
      api.ambulanceTrip(tripId, session),
      api.ambulanceRoute(tripId, session).catch((issue) => {
        if (issue.message === 'Route not found') return { route: null }
        throw issue
      }),
      api.ambulanceReadings(tripId, session), api.ambulanceAlerts(tripId, session),
      api.ambulanceInterventions(tripId, session), api.ambulanceEvents(tripId, session),
    ])
    setTrip(tripData.trip)
    setLatest(Array.isArray(tripData.trip.latest) ? tripData.trip.latest[0] : tripData.trip.latest)
    setRoute(routeData.route)
    setReadings(readingData.readings || [])
    setAlerts(alertData.alerts || [])
    setInterventions(interventionData.interventions || [])
    setEvents(eventData.events || [])
    setMoreEvents((eventData.events || []).length === 50)
  }, [tripId, session])
  useEffect(() => {
    let current = true
    setBusy(true)
    refresh().catch((issue) => { if (current) setError(issue.message) })
      .finally(() => { if (current) setBusy(false) })
    return () => { current = false }
  }, [refresh])
  useEffect(() => {
    if (trip?.status === 'completed' || trip?.status === 'aborted') refresh().catch(() => {})
  }, [trip?.status, refresh])
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 2000)
    return () => window.clearInterval(timer)
  }, [])
  useEffect(() => {
    const channel = supabase.channel(`ambulance-detail-${tripId}`)
      .on('postgres_changes', { event: '*', schema: 'public', table: 'ambulance_trips', filter: `id=eq.${tripId}` },
        (payload) => { if (payload.new?.id) setTrip((old) => ({ ...old, ...payload.new })) })
      .on('postgres_changes', { event: '*', schema: 'public', table: 'ambulance_latest', filter: `trip_id=eq.${tripId}` },
        (payload) => { if (payload.new?.trip_id) setLatest(payload.new) })
      .on('postgres_changes', { event: 'INSERT', schema: 'public', table: 'ambulance_readings', filter: `trip_id=eq.${tripId}` },
        (payload) => {
          if (!payload.new?.id) return
          setReadings((old) => [...old.filter((row) => new Date(row.ts).getTime() >= Date.now() - 900000), payload.new].slice(-300))
        })
      .on('postgres_changes', { event: '*', schema: 'public', table: 'ambulance_alerts', filter: `trip_id=eq.${tripId}` },
        (payload) => {
          if (!payload.new?.id) return
          setAlerts((old) => [payload.new, ...old.filter((row) => row.id !== payload.new.id)])
          if (payload.eventType === 'INSERT' && payload.new.resolved === false) setToasts((old) => [...old, payload.new].slice(-3))
        })
      .on('postgres_changes', { event: 'INSERT', schema: 'public', table: 'ambulance_interventions', filter: `trip_id=eq.${tripId}` },
        (payload) => { if (payload.new?.id) setInterventions((old) => [payload.new, ...old]) })
      .on('postgres_changes', { event: 'INSERT', schema: 'public', table: 'ambulance_events', filter: `trip_id=eq.${tripId}` },
        (payload) => { if (payload.new?.id) setEvents((old) => [payload.new, ...old]) })
      .subscribe((status) => {
        if (status === 'SUBSCRIBED') { setFallback(false); refresh().catch(() => setFallback(true)) }
        if (['CHANNEL_ERROR', 'TIMED_OUT', 'CLOSED'].includes(status)) setFallback(true)
      })
    return () => { supabase.removeChannel(channel) }
  }, [tripId, refresh])
  useEffect(() => {
    if (!fallback) return
    const timer = window.setInterval(() => refresh().catch(() => {}), 10000)
    return () => window.clearInterval(timer)
  }, [fallback, refresh])
  async function older() {
    if (!events.length) return
    try {
      const result = await api.ambulanceEvents(tripId, session, events[events.length - 1].id)
      setEvents((old) => [...old, ...(result.events || [])])
      setMoreEvents((result.events || []).length === 50)
    } catch (issue) { setError(issue.message) }
  }

  const signal = trip?.status === 'active' && trip.link_up !== false
    && latest?.updated_at && now - new Date(latest.updated_at).getTime() <= STALE_AFTER_MS
  useEffect(() => {
    if (trip?.status !== 'active' || signal) return
    const timer = window.setInterval(() => refresh().catch(() => {}), 5000)
    return () => window.clearInterval(timer)
  }, [trip?.status, signal, refresh])
  const timeline = alertsOnly ? events.filter((item) => ALERT_EVENTS.has(item.type)) : events
  const orderedAlerts = [...alerts].sort((a, b) => Number(a.resolved) - Number(b.resolved) || b.id - a.id)

  return <div className="dashboard-screen">
    <ModuleHeader title="Ambulance Monitoring" />
    <main className="module-page ambulance-detail">
      <Link to="/ambulance">← Fleet overview</Link>
      {busy && <p role="status">Loading monitor…</p>}
      {error && <p className="device-warning" role="alert">{error}</p>}
      {fallback && <p className="device-warning" role="status">Live updates paused. Checking every 10 seconds.</p>}
      {trip && <>
        <section className="panel ambulance-trip-head">
          <h2>{trip.unit?.call_sign || 'Ambulance'} · {trip.code}</h2>
          <p>{trip.patient_label} · age {trip.age_years} · {trip.complaint}</p>
          <p><span className="status-badge">{trip.status}</span> <span className="status-badge">Simulated</span>
            {' · '}{trip.scenario.replaceAll('_', ' ')} · {trip.time_scale}×</p>
          <p>{trip.department || 'Department not decided'} · {signal ? 'Online' : trip.status === 'active'
            ? `No signal since ${new Date(trip.offline_since || latest?.updated_at || now).toLocaleTimeString()}` : 'Not transmitting'}</p>
        </section>
        <div className="ambulance-monitor-grid">
          <Vitals reading={latest} />
          <EcgTrace rhythm={latest?.rhythm} hr={latest?.hr} signal={Boolean(signal)} status={trip.status} />
        </div>
        <Trends readings={readings} interventions={interventions} historical={['completed', 'aborted'].includes(trip.status)} />
        <div className="ambulance-monitor-grid">
          <section className="panel ambulance-list"><h2>Alerts</h2>
            {orderedAlerts.length ? orderedAlerts.map((item) => <p key={item.id} className={`alert-${item.severity}`}>
              {item.resolved ? 'Resolved' : 'Open'} · {item.severity} · {item.message}</p>) : <p>No alerts.</p>}
          </section>
          <section className="panel ambulance-list"><h2>Interventions</h2>
            {interventions.length ? interventions.map((item) => <p key={item.id}>
              {new Date(item.ts).toLocaleString()} · {item.type.replaceAll('_', ' ')}{item.detail ? ` · ${item.detail}` : ''}</p>)
              : <p>No interventions recorded.</p>}
          </section>
        </div>
        <section className="panel ambulance-list"><h2>Timeline</h2>
          <label><input type="checkbox" checked={alertsOnly} onChange={(event) => setAlertsOnly(event.target.checked)} /> Alerts only</label>
          {timeline.length ? timeline.map((item) => <p key={item.id}>
            {new Date(item.ts).toLocaleString()} · {item.type.replaceAll('_', ' ')}</p>) : <p>No events in this view.</p>}
          {moreEvents && <button onClick={older}>Load older</button>}
        </section>
        <AmbulanceMap route={route} latest={latest} trip={trip} now={now} />
        <AmbulanceSharing trip={trip} />
        <Controls trip={trip} refresh={refresh} />
        <Summary trip={trip} />
      </>}
      <AlertToastStack alerts={toasts} onDismiss={(id) => setToasts((old) => old.filter((item) => item.id !== id))} />
    </main>
  </div>
}
