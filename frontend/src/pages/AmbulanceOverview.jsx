import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { ModuleHeader } from '../components/ModuleHeader'
import { useAuth } from '../context/AuthContext'
import { supabase } from '../supabaseClient'

const STALE_AFTER_MS = 10000
const RouteMap = lazy(() => import('../components/RouteMap'))
const LEVEL_ORDER = { high: 3, medium: 2, low_medium: 1, low: 0 }
const SCENARIOS = [
  ['stable', 'Stable'], ['gradual_deterioration', 'Gradual deterioration'],
  ['sudden_emergency', 'Sudden emergency'], ['recovery_after_intervention', 'Recovery after intervention'],
]
const COMPLAINTS = ['chest pain', 'shortness of breath', 'road traffic accident', 'fever and confusion', 'fall with injury']
const initial = { ambulance_id: '', scenario: 'stable', time_scale: 1, complaint: COMPLAINTS[0],
  age_years: '', incident_name: '', origin_lat: '', origin_lng: '', dest_lat: '', dest_lng: '' }

const shown = (value, unit = '') => value == null ? '--' : `${value}${unit}`
const latestOf = (trip) => Array.isArray(trip.latest) ? trip.latest[0] : trip.latest

function Connection({ trip, latest, now }) {
  if (trip.status !== 'active') return <span>Not transmitting</span>
  const stale = !latest?.updated_at || now - new Date(latest.updated_at).getTime() > STALE_AFTER_MS
  if (trip.comm_state === 'offline' || stale) {
    const since = trip.offline_since || latest?.updated_at
    return <span className="fleet-offline">No signal since {since ? new Date(since).toLocaleTimeString() : 'unknown'}</span>
  }
  return <span className="fleet-online">Online</span>
}

function TripCard({ trip, now, busy, act }) {
  const latest = latestOf(trip)
  const level = latest?.level || 'unavailable'
  const eta = trip.status === 'arrived' ? 'Arrived'
    : latest?.eta_s != null && latest?.remaining_m != null
      ? `${Math.ceil(latest.eta_s / 60)} min, ${(latest.remaining_m / 1000).toFixed(1)} km`
      : 'ETA unavailable'
  return <article className={`panel fleet-card level-${level}`}>
    <Link className="fleet-card-link" to={`/ambulance/${trip.id}`}>
      <div className="fleet-card-top"><strong>{trip.unit?.call_sign || 'Ambulance'}</strong>
        <span className="status-badge">{trip.status}</span><span className="status-badge">Simulated</span></div>
      <h3>{trip.patient_label} · age {trip.age_years}</h3>
      <p>{trip.complaint}</p>
      <p className={`fleet-level level-${level}`}>NEWS2 {shown(latest?.news2)} · {level.replace('_', ' ')}</p>
      <div className="fleet-vitals">
        <span>HR {shown(latest?.hr)}</span><span>SpO₂ {shown(latest?.spo2, '%')}</span>
        <span>BP {shown(latest?.sbp)}/{shown(latest?.dbp)}</span>
        <span>RR {shown(latest?.rr)}</span><span>Temp {shown(latest?.temp_c, '°C')}</span>
      </div>
      <p>{eta} {latest?.remaining_m != null && trip.status !== 'arrived' ? '· Estimate' : ''}</p>
      <p>Alert: {latest?.open_alert_severity || 'none'} · {trip.department || 'Department not decided'}</p>
      <Connection trip={trip} latest={latest} now={now} />
    </Link>
    {trip.status === 'pending' && <div className="fleet-actions">
      <button disabled={busy} onClick={() => act(trip.id, 'start')}>Start</button>
      <button disabled={busy} onClick={() => act(trip.id, 'abort')}>Abort</button>
    </div>}
  </article>
}

export default function AmbulanceOverview() {
  const { session } = useAuth()
  const [trips, setTrips] = useState([])
  const [completedTrips, setCompletedTrips] = useState([])
  const [showHistory, setShowHistory] = useState(false)
  const [historyBusy, setHistoryBusy] = useState(false)
  const [historyError, setHistoryError] = useState('')
  const [units, setUnits] = useState([])
  const [presets, setPresets] = useState(null)
  const [draft, setDraft] = useState(initial)
  const [callSign, setCallSign] = useState('')
  const [mapTarget, setMapTarget] = useState('origin')
  const [filter, setFilter] = useState('all')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [fallback, setFallback] = useState(false)
  const [now, setNow] = useState(Date.now())

  const refresh = useCallback(async () => {
    const data = await api.ambulanceTrips(session)
    setTrips(data.trips || [])
  }, [session])
  const refreshHistory = useCallback(async () => {
    setHistoryBusy(true)
    setHistoryError('')
    try {
      const data = await api.ambulanceHistory(session)
      setCompletedTrips((data.trips || []).filter((trip) => trip.status === 'completed'))
    } catch (issue) { setHistoryError(issue.message || 'Could not load trip history') }
    finally { setHistoryBusy(false) }
  }, [session])
  useEffect(() => {
    let current = true
    Promise.all([api.ambulanceTrips(session), api.ambulanceUnits(session), api.ambulancePresets(session)])
      .then(([fleet, unitList, places]) => {
        if (!current) return
        setTrips(fleet.trips || [])
        setUnits(unitList.units || [])
        setPresets(places)
      }).catch((issue) => { if (current) setError(issue.message) })
    return () => { current = false }
  }, [session])
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 2000)
    return () => window.clearInterval(timer)
  }, [])
  useEffect(() => {
    const channel = supabase.channel('ambulance-overview')
      .on('postgres_changes', { event: '*', schema: 'public', table: 'ambulance_trips' }, (payload) => {
        if (payload.eventType === 'DELETE' || !payload.new?.id) return
        if (payload.eventType === 'INSERT') {
          refresh().catch(() => setFallback(true))
          return
        }
        if (showHistory && payload.new.status === 'completed') refreshHistory()
        setTrips((rows) => {
          if (payload.new.status === 'completed' || payload.new.status === 'aborted') return rows.filter((row) => row.id !== payload.new.id)
          return rows.map((row) => row.id === payload.new.id ? { ...row, ...payload.new } : row)
        })
      })
      .on('postgres_changes', { event: '*', schema: 'public', table: 'ambulance_latest' }, (payload) => {
        if (payload.eventType === 'DELETE' || !payload.new?.trip_id) return
        setTrips((rows) => rows.map((row) => row.id === payload.new.trip_id ? { ...row, latest: payload.new } : row))
      })
      .subscribe((status) => {
        if (status === 'SUBSCRIBED') { setFallback(false); refresh().catch(() => setFallback(true)) }
        if (['CHANNEL_ERROR', 'TIMED_OUT', 'CLOSED'].includes(status)) setFallback(true)
      })
    return () => { supabase.removeChannel(channel) }
  }, [refresh, refreshHistory, showHistory])
  useEffect(() => {
    if (!fallback) return
    const timer = window.setInterval(() => refresh().catch(() => {}), 10000)
    return () => window.clearInterval(timer)
  }, [fallback, refresh])

  async function run(task) {
    if (busy) return
    setBusy(true)
    setError('')
    setNotice('')
    try { await task(); await refresh() }
    catch (issue) { setError(issue.message || 'Request failed') }
    finally { setBusy(false) }
  }
  function act(id, action) {
    if (action === 'abort' && !window.confirm('Abort this ambulance trip?')) return
    run(() => api.ambulanceAction(id, action, session))
  }
  function createUnit(event) {
    event.preventDefault()
    run(async () => {
      const result = await api.createAmbulanceUnit(session, callSign.trim().toUpperCase())
      setUnits((old) => [...old, result.unit])
      setCallSign('')
    })
  }
  function dispatch(event) {
    event.preventDefault()
    const numbers = ['age_years', 'origin_lat', 'origin_lng', 'dest_lat', 'dest_lng']
    const fields = { ...draft, time_scale: Number(draft.time_scale) }
    numbers.forEach((key) => { fields[key] = draft[key] === '' ? null : Number(draft[key]) })
    if (!fields.incident_name.trim()) fields.incident_name = null
    run(async () => {
      const result = await api.dispatchAmbulance(session, fields)
      setNotice(result.warning || `Dispatched ${result.trip.code}`)
    })
  }
  function selectRoutePoint([lat, lng]) {
    const prefix = mapTarget === 'origin' ? 'origin' : 'dest'
    setDraft((old) => ({ ...old, [`${prefix}_lat`]: lat.toFixed(6), [`${prefix}_lng`]: lng.toFixed(6) }))
    if (prefix === 'origin') setMapTarget('destination')
  }
  const visible = useMemo(() => trips.filter((row) => filter !== 'active' || row.status === 'active')
    .sort((a, b) => (LEVEL_ORDER[latestOf(b)?.level] ?? 0) - (LEVEL_ORDER[latestOf(a)?.level] ?? 0)
      || (latestOf(a)?.eta_s ?? Infinity) - (latestOf(b)?.eta_s ?? Infinity)), [trips, filter])

  return <div className="dashboard-screen">
    <ModuleHeader title="Ambulance Monitoring" />
    <main className="module-page">
      <div className="fleet-heading"><h2>Open ambulance trips</h2>
        <label>Show <select value={filter} onChange={(event) => setFilter(event.target.value)}>
          <option value="all">All open</option><option value="active">Active only</option>
        </select></label>
      </div>
      {fallback && <p className="device-warning" role="status">Live updates paused. Checking every 10 seconds.</p>}
      {error && <p className="device-warning" role="alert">{error}</p>}
      {notice && <p className="reading-time" role="status">{notice}</p>}
      {visible.length ? <div className="fleet-grid">{visible.map((row) => <TripCard key={row.id} trip={row} now={now} busy={busy} act={act} />)}</div>
        : <p className="panel fleet-empty">No open trips in this view. Dispatch a simulated trip below.</p>}
      <section className="panel ambulance-history">
        <div className="fleet-heading"><h2>Completed Trips / Trip History</h2>
          <div className="fleet-actions"><button aria-expanded={showHistory} onClick={() => {
            if (!showHistory) refreshHistory()
            setShowHistory(!showHistory)
          }}>{showHistory ? 'Hide history' : 'Show completed trips'}</button></div>
        </div>
        {showHistory && <>
          {historyBusy && <p role="status">Loading completed trips…</p>}
          {historyError && <p className="device-warning" role="alert">{historyError}</p>}
          {!historyBusy && <>
            {completedTrips.length ? <div className="fleet-grid">{completedTrips.map((trip) =>
              <article className="panel fleet-card" key={trip.id}>
                <Link className="fleet-card-link" to={`/ambulance/${trip.id}`}>
                  <div className="fleet-card-top"><strong>{trip.unit?.call_sign || 'Ambulance'}</strong>
                    <span className="status-badge">completed</span></div>
                  <h3>{trip.patient_label} · age {trip.age_years}</h3>
                  <p>{trip.code} · {trip.complaint}</p>
                  <p>Completed {trip.ended_at ? new Date(trip.ended_at).toLocaleString() : 'time unavailable'}</p>
                  <p>View trip history →</p>
                </Link>
              </article>)}</div> : !historyError && <p>No completed trips yet.</p>}
          </>}
        </>}
      </section>
      <section className="panel fleet-dispatch">
        <h2>Dispatch a simulated trip</h2>
        <form onSubmit={createUnit} className="fleet-unit-form">
          <label>New unit call sign <input value={callSign} onChange={(event) => setCallSign(event.target.value)} maxLength={12} required /></label>
          <button disabled={busy}>Create unit</button>
        </form>
        <form onSubmit={dispatch}>
          <div className="dispatch-grid">
            <label>Ambulance <select required value={draft.ambulance_id} onChange={(event) => setDraft((old) => ({ ...old, ambulance_id: event.target.value }))}>
              <option value="">Select a unit</option>
              {units.map((unit) => <option key={unit.id} value={unit.id}>{unit.call_sign}</option>)}
            </select></label>
            <label>Scenario <select value={draft.scenario} onChange={(event) => setDraft((old) => ({ ...old, scenario: event.target.value }))}>
              {SCENARIOS.map(([key, text]) => <option key={key} value={key}>{text}</option>)}
            </select></label>
            <label>Simulation speed <select value={draft.time_scale} onChange={(event) => setDraft((old) => ({ ...old, time_scale: event.target.value }))}>
              {[1, 2, 5, 10].map((value) => <option key={value} value={value}>{value}×</option>)}
            </select></label>
            <label>Complaint <select value={draft.complaint} onChange={(event) => setDraft((old) => ({ ...old, complaint: event.target.value }))}>
              {COMPLAINTS.map((item) => <option key={item}>{item}</option>)}
            </select></label>
            <label>Age (optional) <input type="number" min="16" max="100" value={draft.age_years} onChange={(event) => setDraft((old) => ({ ...old, age_years: event.target.value }))} /></label>
            <label>Incident label <input value={draft.incident_name} maxLength={80} onChange={(event) => setDraft((old) => ({ ...old, incident_name: event.target.value }))} /></label>
          </div>
          <fieldset className="route-picker-controls">
            <legend>Choose route points on the map</legend>
            <button type="button" aria-pressed={mapTarget === 'origin'} disabled={busy}
              onClick={() => setMapTarget('origin')}>Select origin</button>
            <span>{draft.origin_lat ? `Origin selected (${draft.origin_lat}, ${draft.origin_lng})` : 'Origin not selected'}</span>
            <button type="button" aria-pressed={mapTarget === 'destination'} disabled={busy}
              onClick={() => setMapTarget('destination')}>Select destination</button>
            <span>{draft.dest_lat ? `Destination selected (${draft.dest_lat}, ${draft.dest_lng})` : 'Destination not selected'}</span>
          </fieldset>
          <Suspense fallback={<p>Loading map picker…</p>}>
            <RouteMap route={null} reading={null} editable showDraft
              draftOrigin={[draft.origin_lat, draft.origin_lng]}
              draftDestination={[draft.dest_lat, draft.dest_lng]} onMapSelect={selectRoutePoint} />
          </Suspense>
          <p className="fleet-help">{presets?.hospital ? `Configured hospital: ${presets.hospital.name}. Select the destination on the map to use it.` : 'No verified location presets are configured. Select both points on the map to plan a route; you can dispatch without a route.'} Currently selecting: {mapTarget}.</p>
          <button className="btn-primary" disabled={busy || !draft.ambulance_id}>Dispatch</button>
        </form>
      </section>
    </main>
  </div>
}
