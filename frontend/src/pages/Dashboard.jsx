import { lazy, Suspense, useEffect, useState } from 'react'
import { useAuth } from '../context/AuthContext'
import { supabase } from '../supabaseClient'
import { api } from '../api'
import { SensorCards } from '../components/SensorCards'
import { AlertBanner } from '../components/AlertBanner'
import { AIChatWidget } from '../components/AIChatWidget'
import { AIStatusPanel } from '../components/AIStatusPanel'
import { SensorChart } from '../components/SensorChart'
import { FamilyJoinPanel, SharePanel } from '../components/FamilySharing'
import { TransportSummary, TransportTimeline } from '../components/TransportAnalytics'
import { SensorHealthPanel } from '../components/SensorHealth'
import { SensorGauges } from '../components/SensorGauges'
import { AlertToastStack } from '../components/AlertToastStack'
import { TEMP_MODES } from '../constants/temperatureModes'

const RouteMap = lazy(() => import('../components/RouteMap'))

const CHART_POINTS = 20
const ORGAN_TYPES = ['kidney', 'liver', 'heart', 'lung', 'pancreas', 'intestine', 'cornea', 'other']

const emptyDetails = () => ({
  organ_type: '', origin_name: '', destination_name: '', case_ref: '', notes: '',
})
const emptyRouteDraft = () => ({ origin_lat: '', origin_lng: '', dest_lat: '', dest_lng: '', dest_name: '' })

function RouteEtaPanel({ eta, route }) {
  let message = 'Set a route to see an ETA.'
  if (eta?.status === 'no_gps') message = 'Waiting for a valid GPS reading.'
  if (eta?.status === 'off_route') message = `Off route by ${Math.round(eta.off_route_m)} m. ETA is paused until the route is set again.`
  if (eta?.status === 'arrived') message = 'Arrived at destination.'
  if (eta?.status === 'ok') {
    const basis = eta.basis === 'recent_speed' ? 'based on current speed' : 'planned route average'
    message = `${eta.remaining_km.toFixed(2)} km remaining · arrival around ${new Date(eta.eta_at).toLocaleTimeString()} · ${basis} · Estimate`
  }
  return (
    <section className="panel route-eta-panel" aria-live="polite">
      <div className="panel-header"><h2>Route and ETA</h2>{route?.source === 'demo' && <span className="status-badge">Demo route</span>}</div>
      <p>{message}</p>
      {eta?.status === 'ok' && <small>Speed used: {eta.speed_kmh_used} km/h · Updated {eta.updated_at ? new Date(eta.updated_at).toLocaleTimeString() : 'unknown'}</small>}
    </section>
  )
}

function TransportDetailsFields({ details, onChange, disabled = false }) {
  const set = (field) => (event) => onChange((current) => ({ ...current, [field]: event.target.value }))
  return (
    <div className="transport-details-form">
      <label>Organ type <span aria-hidden="true">*</span>
        <select required value={details.organ_type} onChange={set('organ_type')} disabled={disabled}>
          <option value="">Select organ type</option>
          {ORGAN_TYPES.map((organ) => <option key={organ} value={organ}>{organ[0].toUpperCase() + organ.slice(1)}</option>)}
        </select>
      </label>
      <label>Origin hospital
        <input value={details.origin_name} onChange={set('origin_name')} maxLength={120} disabled={disabled} />
      </label>
      <label>Destination hospital <span aria-hidden="true">*</span>
        <input required value={details.destination_name} onChange={set('destination_name')} maxLength={120} disabled={disabled} />
      </label>
      <label>Case reference
        <input value={details.case_ref} onChange={set('case_ref')} maxLength={60} disabled={disabled} />
        <small>Do not enter patient names or ID numbers.</small>
      </label>
      <label>Notes
        <textarea value={details.notes} onChange={set('notes')} maxLength={500} rows={2} disabled={disabled} />
      </label>
    </div>
  )
}

function NewTransportForm({ source, onSourceChange, details, onDetailsChange, busy, onCreate, buttonText }) {
  return (
    <div className="control-panel transport-create-panel">
      <label className="source-picker">Source
        <select value={source} onChange={(event) => onSourceChange(event.target.value)} disabled={busy}>
          <option value="blynk">Hardware (Blynk)</option>
          <option value="simulated">Simulated demo</option>
        </select>
      </label>
      <TransportDetailsFields details={details} onChange={onDetailsChange} disabled={busy} />
      <button className="btn-primary" onClick={onCreate} disabled={busy || !details.organ_type || !details.destination_name.trim()}>
        {buttonText}
      </button>
    </div>
  )
}

function useTheme() {
  const [theme, setTheme] = useState(() => localStorage.getItem('theme') || 'dark')
  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    localStorage.setItem('theme', theme)
  }, [theme])
  return [theme, () => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))]
}

export default function Dashboard() {
  const { session, role, fullName, signOut } = useAuth()
  const [theme, toggleTheme] = useTheme()
  const [transport, setTransport] = useState(null)
  const [readings, setReadings] = useState([]) // rolling window, oldest -> newest
  const [alerts, setAlerts] = useState([])
  const [toastAlerts, setToastAlerts] = useState([])
  const [blynkToken, setBlynkToken] = useState('')
  const [savingSecrets, setSavingSecrets] = useState(false)
  const [tokenSaved, setTokenSaved] = useState(false)
  const [deviceWarning, setDeviceWarning] = useState('')
  const [actionError, setActionError] = useState('')
  const [csvBusy, setCsvBusy] = useState(false)
  const [csvNotice, setCsvNotice] = useState('')
  const [familyTransports, setFamilyTransports] = useState([])
  const [showJoinPanel, setShowJoinPanel] = useState(false)
  const [busy, setBusy] = useState(false)
  const [sourceChoice, setSourceChoice] = useState('blynk')
  const [newDetails, setNewDetails] = useState(emptyDetails)
  const [detailsEditing, setDetailsEditing] = useState(false)
  const [detailsDraft, setDetailsDraft] = useState(emptyDetails)
  const [loadingTransport, setLoadingTransport] = useState(true)
  const [route, setRoute] = useState(null)
  const [eta, setEta] = useState(null)
  const [routeDraft, setRouteDraft] = useState(emptyRouteDraft)
  const [routeEditing, setRouteEditing] = useState(false)
  const [routePointTarget, setRoutePointTarget] = useState('origin')
  const [routeBusy, setRouteBusy] = useState(false)
  const [routeError, setRouteError] = useState('')

  const newestReading = readings[readings.length - 1] ?? null
  const latestReading = transport?.source_type === 'blynk'
    && transport?.device_online === false
    && newestReading?.upload_seq != null
    ? null : newestReading
  const visibleAlerts = transport && ['pending', 'active'].includes(transport.status) ? alerts : []

  useEffect(() => {
    if (!role || !session) return
    let active = true
    setLoadingTransport(true)
    if (role === 'doctor') {
      supabase.from('transports').select('*').order('created_at', { ascending: false }).limit(1)
        .then(({ data, error }) => {
          if (!active) return
          if (error) setActionError(error.message)
          setTransport(data?.[0] ?? null)
          setLoadingTransport(false)
        })
    } else {
      api.myTransports(session)
        .then(({ transports: rows }) => {
          if (!active) return
          const items = rows || []
          setFamilyTransports(items)
          setTransport(items.length === 1 ? items[0] : null)
          setLoadingTransport(false)
        })
        .catch((error) => {
          if (!active) return
          setActionError(error.message)
          setLoadingTransport(false)
        })
    }
    return () => { active = false }
  }, [role, session])

  async function loadFamilyTransports(preferredId) {
    const { transports: rows } = await api.myTransports(session)
    const items = rows || []
    setFamilyTransports(items)
    const preferred = items.find((item) => item.id === preferredId)
    setTransport(preferred || (items.length === 1 ? items[0] : null))
    setShowJoinPanel(false)
  }

  useEffect(() => {
    if (!transport?.id) return
    let active = true
    let refetched = false
    const channel = supabase
      .channel(`transport-status-${transport.id}`)
      .on('postgres_changes', {
        event: '*', schema: 'public', table: 'transports', filter: `id=eq.${transport.id}`,
      }, (payload) => {
        if (payload.eventType === 'DELETE' || !payload.new?.id) return
        setTransport(payload.new)
        if (role !== 'doctor') {
          setFamilyTransports((items) => items.map((item) => item.id === payload.new.id ? payload.new : item))
        }
      })
      .subscribe((status) => {
        if (status !== 'SUBSCRIBED' || refetched) return
        refetched = true
        supabase.from('transports').select('*').eq('id', transport.id).maybeSingle()
          .then(({ data }) => {
            if (active && data?.id) setTransport(data)
          })
      })
    return () => {
      active = false
      supabase.removeChannel(channel)
    }
  }, [transport?.id, role])

  useEffect(() => {
    if (role !== 'doctor' || !transport?.id || transport.status !== 'pending') return
    api.secretsStatus(transport.id, session)
      .then((result) => setTokenSaved(result.has_blynk_token))
      .catch(() => setTokenSaved(false))
  }, [role, transport?.id, transport?.status, session])

  // Last 20 readings for the chart/cards, open alerts, then subscribe
  // to realtime updates so nothing in the browser has to poll anything.
  useEffect(() => {
    if (!transport) return
    setToastAlerts([])

    supabase
      .from('sensor_readings')
      .select('*')
      .eq('transport_id', transport.id)
      .order('ts', { ascending: false })
      .limit(CHART_POINTS)
      .then(({ data }) => setReadings((data || []).slice().reverse()))

    refreshAlerts(transport.id)

    const channel = supabase
      .channel(`transport-${transport.id}`)
      .on(
        'postgres_changes',
        { event: 'INSERT', schema: 'public', table: 'sensor_readings', filter: `transport_id=eq.${transport.id}` },
        (payload) => setReadings((rs) => [...rs, payload.new].slice(-CHART_POINTS))
      )
      .on(
        'postgres_changes',
        { event: '*', schema: 'public', table: 'alerts', filter: `transport_id=eq.${transport.id}` },
        (payload) => {
          if (payload.eventType === 'INSERT' && payload.new && payload.new.resolved === false && payload.new.id) {
            setAlerts((current) => [payload.new, ...current.filter((item) => item.id !== payload.new.id)])
            setToastAlerts((current) => [...current.filter((item) => item.id !== payload.new.id), payload.new].slice(-3))
          } else {
            refreshAlerts(transport.id)
            if (payload.eventType === 'UPDATE' && payload.new?.resolved) {
              setToastAlerts((current) => current.filter((item) => item.id !== payload.new.id))
            }
          }
        }
      )
      .subscribe()

    return () => supabase.removeChannel(channel)
  }, [transport?.id])

  useEffect(() => {
    if (!transport?.id) {
      setRoute(null)
      setEta(null)
      return undefined
    }
    let active = true
    setRoute(null)
    setEta(null)
    setRouteDraft(emptyRouteDraft())
    setRouteEditing(false)
    setRoutePointTarget('origin')
    api.getRoute(transport.id, session)
      .then((result) => {
        if (!active) return
        setRoute(result.route)
        setRouteDraft({
          origin_lat: String(result.route.origin_lat), origin_lng: String(result.route.origin_lng),
          dest_lat: String(result.route.dest_lat), dest_lng: String(result.route.dest_lng),
          dest_name: result.route.dest_name || '',
        })
        setRoutePointTarget('destination')
      })
      .catch(() => { if (active) setRoute(null) })
    return () => { active = false }
  }, [transport?.id, session])

  useEffect(() => {
    if (!transport?.id) return undefined
    let active = true
    const loadEta = () => api.getEta(transport.id, session)
      .then((result) => { if (active) { setEta(result); setRouteError('') } })
      .catch((error) => { if (active) setRouteError(error.message || 'Could not load ETA.') })
    if (document.visibilityState === 'visible') loadEta()
    if (transport.status !== 'active') return () => { active = false }
    const timer = window.setInterval(() => {
      if (document.visibilityState === 'visible') loadEta()
    }, 10000)
    const onVisibilityChange = () => {
      if (document.visibilityState === 'visible') loadEta()
    }
    document.addEventListener('visibilitychange', onVisibilityChange)
    return () => {
      active = false
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisibilityChange)
    }
  }, [transport?.id, transport?.status, route?.fetched_at, session])

  function refreshAlerts(transportId) {
    supabase
      .from('alerts')
      .select('*')
      .eq('transport_id', transportId)
      .eq('resolved', false)
      .then(({ data }) => setAlerts(data ?? []))
  }

  async function createTransport() {
    setBusy(true)
    try {
      const result = await api.createTransport(session, sourceChoice, newDetails)
      setTransport(result.transport)
      setNewDetails(emptyDetails())
      setTokenSaved(false)
      setDeviceWarning('')
      setActionError('')
    } catch (e) { setActionError(e.message || 'Could not create transport.') }
    finally { setBusy(false) }
  }

  function beginDetailsEdit() {
    setDetailsDraft({
      organ_type: transport.organ_type || '',
      origin_name: transport.origin_name || '',
      destination_name: transport.destination_name || '',
      case_ref: transport.case_ref || '',
      notes: transport.notes || '',
    })
    setDetailsEditing(true)
  }

  async function saveTransportDetails() {
    if (!transport) return
    setBusy(true)
    try {
      const result = await api.updateTransportDetails(transport.id, session, detailsDraft)
      setTransport(result.transport)
      setDetailsEditing(false)
      setActionError('')
    } catch (e) {
      setActionError(e.message || 'Could not save transport details.')
    } finally { setBusy(false) }
  }

  async function toggleSystem() {
    if (!transport) return
    const next = !transport.system_active
    setBusy(true)
    try {
      const result = await api.setSystem(transport.id, session, next)
      setTransport((t) => ({ ...t, system_active: next }))
      setDeviceWarning(result.device_synced ? '' : 'System state was saved, but the device did not confirm the update.')
      setActionError('')
    } catch (e) {
      setActionError(e.message || 'Could not update system state.')
    } finally { setBusy(false) }
  }

  async function changeMode(mode) {
    if (!transport) return
    setBusy(true)
    try {
      const result = await api.setMode(transport.id, session, mode)
      setTransport((t) => ({ ...t, temp_mode: mode }))
      setDeviceWarning(result.device_synced ? '' : 'Mode was saved, but the device did not confirm the update.')
      setActionError('')
    } catch (e) {
      setActionError(e.message || 'Could not update temperature mode.')
    } finally { setBusy(false) }
  }

  async function saveBlynkToken() {
    if (!transport || !blynkToken.trim()) return
    setBusy(true)
    setSavingSecrets(true)
    try {
      await api.setSecrets(transport.id, session, { blynk_auth_token: blynkToken.trim() })
      setBlynkToken('')
      setTokenSaved(true)
      setActionError('')
    } catch (e) {
      setActionError(e.message || 'Could not save Blynk token.')
    } finally {
      setSavingSecrets(false)
      setBusy(false)
    }
  }

  async function startTransport() {
    setBusy(true)
    try {
      const result = await api.startTransport(transport.id, session)
      setTransport(result.transport)
      setDeviceWarning(result.device_synced ? '' : 'Transport started, but the device did not confirm the system ON command.')
      setActionError('')
    } catch (e) { setActionError(e.message || 'Could not start transport.') }
    finally { setBusy(false) }
  }

  async function endTransport(action) {
    const verb = action === 'complete' ? 'complete' : 'abort'
    if (!window.confirm(`Are you sure you want to ${verb} this transport?`)) return
    setBusy(true)
    try {
      const result = action === 'complete'
        ? await api.completeTransport(transport.id, session)
        : await api.abortTransport(transport.id, session)
      setTransport(result.transport)
      setAlerts([])
      const pendingAbortWithoutToken = action === 'abort' && transport.status === 'pending' && !tokenSaved
      const warnings = []
      if (!result.device_synced && !pendingAbortWithoutToken) {
        warnings.push('Transport status was saved, but the device did not confirm the system OFF command.')
      }
      if (result.alerts_resolved === false) {
        warnings.push('Transport ended, but some alerts could not be marked resolved.')
      }
      setDeviceWarning(warnings.join(' '))
      setActionError('')
    } catch (e) { setActionError(e.message || `Could not ${verb} transport.`) }
    finally { setBusy(false) }
  }

  async function downloadCsv() {
    if (!transport || csvBusy) return
    setCsvBusy(true)
    setCsvNotice('')
    setActionError('')
    try {
      const result = await api.exportCsv(transport.id, session)
      const url = URL.createObjectURL(result.blob)
      const a = document.createElement('a')
      a.href = url
      a.download = result.filename
      document.body.appendChild(a)
      a.click()
      document.body.removeChild(a)
      window.setTimeout(() => URL.revokeObjectURL(url), 10000)
      if (!result.hasData) setCsvNotice('No readings yet. The file contains the header row only.')
      setActionError('')
    } catch (e) {
      setActionError(e.message || 'Could not export CSV.')
    } finally {
      setCsvBusy(false)
    }
  }

  async function setTransportRoute(values = routeDraft) {
    if (!transport || !values.dest_lat || !values.dest_lng) return
    if ((values.origin_lat === '') !== (values.origin_lng === '')) {
      setRouteError('Enter both origin coordinates, or leave both blank.')
      return
    }
    setRouteBusy(true)
    setRouteError('')
    try {
      const body = {
        dest_lat: Number(values.dest_lat),
        dest_lng: Number(values.dest_lng),
        dest_name: values.dest_name.trim() || null,
      }
      if (values.origin_lat !== '' && values.origin_lng !== '') {
        body.origin_lat = Number(values.origin_lat)
        body.origin_lng = Number(values.origin_lng)
      }
      const result = await api.setRoute(transport.id, session, body)
      setRoute(result.route)
      setRouteDraft({
        origin_lat: String(result.route.origin_lat), origin_lng: String(result.route.origin_lng),
        dest_lat: String(result.route.dest_lat), dest_lng: String(result.route.dest_lng),
        dest_name: result.route.dest_name || '',
      })
      setRouteEditing(false)
      setRoutePointTarget('destination')
      setActionError('')
    } catch (error) {
      setRouteError(error.message || 'Could not set route.')
    } finally {
      setRouteBusy(false)
    }
  }

  function selectRouteMapPoint([lat, lng]) {
    const field = routePointTarget === 'origin' ? 'origin' : 'dest'
    setRouteDraft((current) => {
      const value = (number) => Number(number).toFixed(6)
      if (field === 'origin') {
        return { ...current, origin_lat: value(lat), origin_lng: value(lng) }
      }
      return { ...current, dest_lat: value(lat), dest_lng: value(lng) }
    })
    if (field === 'origin' && !routeDraft.dest_lat) setRoutePointTarget('destination')
  }

  function editRoute() {
    if (!route) return
    const currentLat = latestReading?.lat
    const currentLng = latestReading?.lng
    const hasCurrentGps = Number.isFinite(currentLat) && Number.isFinite(currentLng)
      && currentLat >= -90 && currentLat <= 90 && currentLng >= -180 && currentLng <= 180
      && (currentLat !== 0 || currentLng !== 0)
    const activeOrigin = transport.status === 'active'
      ? (hasCurrentGps ? [String(currentLat), String(currentLng)] : ['', ''])
      : [String(route.origin_lat), String(route.origin_lng)]
    setRouteDraft({
      origin_lat: activeOrigin[0], origin_lng: activeOrigin[1],
      dest_lat: String(route.dest_lat), dest_lng: String(route.dest_lng),
      dest_name: route.dest_name || '',
    })
    setRoutePointTarget('destination')
    setRouteEditing(true)
  }

  function rerouteFromHere() {
    if (!route) return
    const currentLat = latestReading?.lat
    const currentLng = latestReading?.lng
    const validGps = Number.isFinite(currentLat) && Number.isFinite(currentLng)
      && currentLat >= -90 && currentLat <= 90 && currentLng >= -180 && currentLng <= 180
      && (currentLat !== 0 || currentLng !== 0)
    setTransportRoute({
      origin_lat: validGps ? currentLat : '', origin_lng: validGps ? currentLng : '',
      dest_lat: route.dest_lat, dest_lng: route.dest_lng, dest_name: route.dest_name || '',
    })
  }

  return (
    <div className="dashboard-screen">
      <header className="dashboard-header">
        <h1>Organ Transportation Monitor</h1>
        <div className="user-badge">
          <span>
            {fullName || 'User'} &middot; {role}
          </span>
          <button onClick={toggleTheme} title="Toggle theme">
            {theme === 'dark' ? '\u2600\ufe0f' : '\ud83c\udf19'}
          </button>
          {role !== 'doctor' && familyTransports.length > 1 && (
            <select aria-label="Select transport" value={transport?.id || ''}
              onChange={(event) => setTransport(familyTransports.find((item) => item.id === event.target.value) || null)}>
              <option value="">Select a transport</option>
              {familyTransports.map((item) => (
                <option key={item.id} value={item.id}>{item.transport_code || item.id.slice(0, 8)} · {item.status}</option>
              ))}
            </select>
          )}
          {role !== 'doctor' && transport && <button onClick={() => setShowJoinPanel((value) => !value)}>Join another transport</button>}
          {role === 'doctor' && transport && <button onClick={downloadCsv} disabled={csvBusy}>{csvBusy ? 'Preparing CSV…' : 'CSV'}</button>}
          <button onClick={signOut}>Log out</button>
        </div>
      </header>

      <AlertBanner transportId={transport?.id} alerts={visibleAlerts} />
      <AlertToastStack alerts={toastAlerts} onDismiss={(id) => setToastAlerts((current) => current.filter((item) => item.id !== id))} />
      {deviceWarning && <div className="device-warning" role="status">{deviceWarning}</div>}
      {transport?.device_online === false && <div className="device-warning" role="status">Device offline{transport.last_error ? `: ${transport.last_error}` : ''}</div>}
      {latestReading?.ts && <div className="reading-time">Last reading: {new Date(latestReading.ts).toLocaleString()}</div>}
      {actionError && <div className="action-error" role="alert">{actionError}</div>}
      {csvNotice && <div className="device-warning" role="status">{csvNotice}</div>}
      {role !== 'doctor' && showJoinPanel && transport && (
        <FamilyJoinPanel session={session} onJoined={loadFamilyTransports} />
      )}

      {loadingTransport ? null : !transport ? (
        <div className="empty-state">
          {role === 'doctor' ? (
            <>
              <p>No transport yet.</p>
              <NewTransportForm source={sourceChoice} onSourceChange={setSourceChoice}
                details={newDetails} onDetailsChange={setNewDetails} busy={busy}
                onCreate={createTransport} buttonText="Create transport" />
            </>
          ) : (
            <>
              <p>{familyTransports.length > 1 ? 'Select one of your linked transports above, or join another.' : 'Enter the share code your doctor gave you.'}</p>
              <FamilyJoinPanel session={session} onJoined={loadFamilyTransports} />
            </>
          )}
        </div>
      ) : (
        <>
          <div className="control-panel lifecycle-panel">
            <strong>Transport status</strong>
            <span className={`status-badge status-${transport.status}`}>{transport.status}</span>
            {transport.source_type === 'simulated' && <span className="status-badge">Simulated</span>}
            {role !== 'doctor' && transport.status === 'pending' && <span>Waiting for the doctor to start</span>}
          </div>

          <section className="transport-details-panel panel" aria-label="Transport details">
            <div className="panel-header">
              <h2>{transport.transport_code || 'Transport details'}</h2>
              {role === 'doctor' && ['pending', 'active'].includes(transport.status) && !detailsEditing && (
                <button onClick={beginDetailsEdit} disabled={busy}>Edit details</button>
              )}
            </div>
            {detailsEditing ? (
              <div className="transport-details-edit">
                <TransportDetailsFields details={detailsDraft} onChange={setDetailsDraft} disabled={busy} />
                <div className="details-actions">
                  <button className="btn-primary" onClick={saveTransportDetails} disabled={busy || !detailsDraft.organ_type || !detailsDraft.destination_name.trim()}>
                    {busy ? 'Saving…' : 'Save details'}
                  </button>
                  <button onClick={() => setDetailsEditing(false)} disabled={busy}>Cancel</button>
                </div>
              </div>
            ) : (
              <div className="transport-details-summary">
                <strong>{transport.organ_type || 'Organ not set'}</strong>
                <span>{transport.origin_name || 'Origin not set'} → {transport.destination_name || 'Destination not set'}</span>
                {transport.case_ref && <span>Case reference: {transport.case_ref}</span>}
                {transport.notes && <p>{transport.notes}</p>}
              </div>
            )}
          </section>

          {transport.status === 'completed' || transport.status === 'aborted' ? (
            <div className="control-panel lifecycle-panel">
              <strong>This transport is {transport.status}. It is read-only.</strong>
              {role === 'doctor' && <NewTransportForm source={sourceChoice} onSourceChange={setSourceChoice}
                details={newDetails} onDetailsChange={setNewDetails} busy={busy}
                onCreate={createTransport} buttonText="New transport" />}
            </div>
          ) : null}

          {role === 'doctor' && ['pending', 'active'].includes(transport.status) && (
            <SharePanel transportId={transport.id} session={session} />
          )}

          <SensorGauges reading={latestReading} sensorHealth={transport.sensor_health} tempMode={transport.temp_mode} alerts={visibleAlerts} />
          <SensorCards reading={latestReading} sensorHealth={transport.sensor_health} alerts={visibleAlerts} />
          <SensorHealthPanel
            sensorHealth={transport.sensor_health}
            ended={transport.status === 'completed' || transport.status === 'aborted'}
          />

          {role === 'doctor' && ['pending', 'active'].includes(transport.status) && (
            <section className="panel route-controls-panel" aria-label="Route setup">
              <div className="panel-header">
                <h2>Destination and route</h2>
                {route && !routeEditing && <button onClick={editRoute} disabled={routeBusy}>Edit route</button>}
              </div>
              {route && !routeEditing ? (
                <p className="route-locked">Route is set and locked. Choose <strong>Edit route</strong> to change its points.</p>
              ) : (
                <>
                  <div className="route-map-pickers" aria-label="Choose a map point">
                    <button type="button" aria-pressed={routePointTarget === 'origin'} onClick={() => setRoutePointTarget('origin')}>Select start on map</button>
                    <button type="button" aria-pressed={routePointTarget === 'destination'} onClick={() => setRoutePointTarget('destination')}>Select destination on map</button>
                  </div>
                  <div className="route-fields">
                    <label>Destination name
                      <input value={routeDraft.dest_name} maxLength={120} onChange={(event) => setRouteDraft((current) => ({ ...current, dest_name: event.target.value }))} />
                    </label>
                    <label>Destination latitude
                      <input type="number" step="any" min="-90" max="90" value={routeDraft.dest_lat} onChange={(event) => setRouteDraft((current) => ({ ...current, dest_lat: event.target.value }))} />
                    </label>
                    <label>Destination longitude
                      <input type="number" step="any" min="-180" max="180" value={routeDraft.dest_lng} onChange={(event) => setRouteDraft((current) => ({ ...current, dest_lng: event.target.value }))} />
                    </label>
                    <label>Origin latitude (optional)
                      <input type="number" step="any" min="-90" max="90" value={routeDraft.origin_lat} onChange={(event) => setRouteDraft((current) => ({ ...current, origin_lat: event.target.value }))} />
                    </label>
                    <label>Origin longitude (optional)
                      <input type="number" step="any" min="-180" max="180" value={routeDraft.origin_lng} onChange={(event) => setRouteDraft((current) => ({ ...current, origin_lng: event.target.value }))} />
                    </label>
                    <button className="btn-primary" onClick={() => setTransportRoute()} disabled={routeBusy || !routeDraft.dest_lat || !routeDraft.dest_lng}>
                      {routeBusy ? 'Setting route…' : 'Set route'}
                    </button>
                    {eta?.status === 'off_route' && <button onClick={rerouteFromHere} disabled={routeBusy}>Reroute from here</button>}
                  </div>
                </>
              )}
              {routeError && <p className="route-error" role="alert">{routeError}</p>}
            </section>
          )}

          <div className="main-grid">
            <SensorChart readings={readings} />
            <Suspense fallback={<div className="panel map-panel">Loading map…</div>}>
              <RouteMap route={route} reading={latestReading}
                editable={role === 'doctor' && ['pending', 'active'].includes(transport.status) && (!route || routeEditing)}
                draftOrigin={[routeDraft.origin_lat, routeDraft.origin_lng]}
                draftDestination={[routeDraft.dest_lat, routeDraft.dest_lng]}
                showDraft={role === 'doctor' && ['pending', 'active'].includes(transport.status) && (!route || routeEditing)}
                onMapSelect={selectRouteMapPoint} />
            </Suspense>
          </div>
          <RouteEtaPanel eta={eta} route={route} />

          <TransportTimeline transportId={transport.id} />
          {['active', 'completed', 'aborted'].includes(transport.status) && (
            <TransportSummary transportId={transport.id} status={transport.status} />
          )}

          {role === 'doctor' && transport.status === 'pending' && (
            <>
              <div className="control-panel lifecycle-panel">
                <strong>Transport setup</strong>
                {transport.source_type !== 'simulated' && <input
                  type="password"
                  autoComplete="off"
                  placeholder="Blynk auth token"
                  value={blynkToken}
                  onChange={(e) => setBlynkToken(e.target.value)}
                />}
                {transport.source_type !== 'simulated' && <>
                  <button onClick={saveBlynkToken} disabled={busy || savingSecrets || !blynkToken.trim()}>
                    {savingSecrets ? 'Saving\u2026' : 'Save Blynk token'}
                  </button>
                  <span>{tokenSaved ? 'Blynk token saved' : 'Save a Blynk token before starting.'}</span>
                </>}
              </div>
              <div className="control-panel">
                {TEMP_MODES.map((m) => (
                  <button
                    key={m.value}
                    onClick={() => changeMode(m.value)}
                    disabled={busy}
                    style={{ opacity: transport.temp_mode === m.value ? 1 : 0.5 }}
                  >
                    {m.label} ({m.range})
                  </button>
                ))}
                <button className="btn-primary" onClick={startTransport} disabled={busy || (transport.source_type !== 'simulated' && !tokenSaved)}>Start transport</button>
                <button onClick={() => endTransport('abort')} disabled={busy}>Cancel transport</button>
              </div>
            </>
          )}

          {role === 'doctor' && transport.status === 'active' && (
            <>
              <div className="control-panel">
                <span>System {transport.system_active ? 'ON' : 'OFF'}</span>
                <button onClick={toggleSystem} disabled={busy}>{transport.system_active ? 'Turn off' : 'Turn on'}</button>
                <button onClick={() => endTransport('complete')} disabled={busy}>Complete</button>
                <button onClick={() => endTransport('abort')} disabled={busy}>Abort</button>
              </div>
              <div className="control-panel">
                {TEMP_MODES.map((m) => (
                  <button key={m.value} onClick={() => changeMode(m.value)} disabled={busy} style={{ opacity: transport.temp_mode === m.value ? 1 : 0.5 }}>
                    {m.label} ({m.range})
                  </button>
                ))}
              </div>
            </>
          )}

          <AIStatusPanel transportId={transport.id} active={transport.status === 'active'} />
          <AIChatWidget transportId={transport.id} />
        </>
      )}
    </div>
  )
}
