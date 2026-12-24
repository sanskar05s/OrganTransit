import { useEffect, useState } from 'react'
import { useAuth } from '../context/AuthContext'
import { supabase } from '../supabaseClient'
import { api } from '../api'
import { SensorCards } from '../components/SensorCards'
import { AlertBanner } from '../components/AlertBanner'
import { AIChatWidget } from '../components/AIChatWidget'
import { AIStatusPanel } from '../components/AIStatusPanel'
import { SensorChart } from '../components/SensorChart'
import { TransportMap } from '../components/TransportMap'

const MODES = [
  { value: 'cold', label: 'Cold Storage', range: '2\u00b0C \u2013 8\u00b0C', bounds: [2, 8] },
  { value: 'perfusion', label: 'Perfusion', range: '20\u00b0C \u2013 37\u00b0C', bounds: [20, 37] },
  { value: 'demo', label: 'Demo', range: '25\u00b0C \u2013 30\u00b0C', bounds: [25, 30] },
]
const MODE_BOUNDS = Object.fromEntries(MODES.map((m) => [m.value, m.bounds]))
const CHART_POINTS = 20

// Recomputed per row from the row's own values — same thresholds the
// backend's evaluate_alerts() uses, so the CSV doesn't need to join
// against the alerts table to label each reading.
function rowAlertStatus(r, mode) {
  const [low, high] = MODE_BOUNDS[mode] || MODE_BOUNDS.cold
  if (r.temp != null && (r.temp < low || r.temp > high)) return 'ALERT'
  const mag = Math.sqrt((r.ax || 0) ** 2 + (r.ay || 0) ** 2 + (r.az || 0) ** 2)
  if (mag > 1.5) return 'ALERT'
  if (r.tilt != null && r.tilt > 45) return 'ALERT'
  if (r.ldr != null && r.ldr < 2000) return 'ALERT'
  return 'OK'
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
  const [blynkToken, setBlynkToken] = useState('')
  const [savingSecrets, setSavingSecrets] = useState(false)
  const [tokenSaved, setTokenSaved] = useState(false)
  const [deviceWarning, setDeviceWarning] = useState('')
  const [actionError, setActionError] = useState('')
  const [busy, setBusy] = useState(false)
  const [sourceChoice, setSourceChoice] = useState('blynk')
  const [loadingTransport, setLoadingTransport] = useState(true)

  const latestReading = readings[readings.length - 1] ?? null

  // Loads the most recent transport this user can see. RLS does the
  // filtering — a doctor only ever gets their own rows back, a family
  // account only gets ones they've been linked to.
  useEffect(() => {
    supabase
      .from('transports')
      .select('*')
      .order('created_at', { ascending: false })
      .limit(1)
      .then(({ data, error }) => {
        if (error) console.error(error)
        setTransport(data?.[0] ?? null)
        setLoadingTransport(false)
      })
  }, [])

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
  }, [transport?.id])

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
        () => refreshAlerts(transport.id)
      )
      .subscribe()

    return () => supabase.removeChannel(channel)
  }, [transport?.id])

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
      const result = await api.createTransport(session, sourceChoice)
      setTransport(result.transport)
      setTokenSaved(false)
      setDeviceWarning('')
      setActionError('')
    } catch (e) { setActionError(e.message || 'Could not create transport.') }
    finally { setBusy(false) }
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
    if (!transport) return
    const { data, error } = await supabase
      .from('sensor_readings')
      .select('*')
      .eq('transport_id', transport.id)
      .order('ts', { ascending: true })
    if (error || !data) return console.error(error)

    const headers = [
      'Timestamp', 'Temperature(C)', 'Humidity(%)', 'AccX(g)', 'AccY(g)', 'AccZ(g)',
      'Angle(deg)', 'Latitude', 'Longitude', 'LDR', 'Alert',
    ]
    const rows = data.map((r) =>
      [
        new Date(r.ts).toISOString(),
        r.temp, r.hum, r.ax, r.ay, r.az, r.tilt, r.lat, r.lng, r.ldr,
        rowAlertStatus(r, transport.temp_mode),
      ].join(',')
    )
    const csv = [headers.join(','), ...rows].join('\n')

    const blob = new Blob([csv], { type: 'text/csv' })
    const url = URL.createObjectURL(blob)
    const now = new Date()
    const pad = (n) => String(n).padStart(2, '0')
    const a = document.createElement('a')
    a.href = url
    a.download = `organ_data_${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}_${pad(now.getHours())}-${pad(now.getMinutes())}.csv`
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
    URL.revokeObjectURL(url)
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
          {role === 'doctor' && transport && <button onClick={downloadCsv}>CSV</button>}
          <button onClick={signOut}>Log out</button>
        </div>
      </header>

      <AlertBanner transportId={transport?.id} alerts={transport && ['pending', 'active'].includes(transport.status) ? alerts : []} />
      {deviceWarning && <div className="device-warning" role="status">{deviceWarning}</div>}
      {transport?.device_online === false && <div className="device-warning" role="status">Device offline{transport.last_error ? `: ${transport.last_error}` : ''}</div>}
      {latestReading?.ts && <div className="reading-time">Last reading: {new Date(latestReading.ts).toLocaleString()}</div>}
      {actionError && <div className="action-error" role="alert">{actionError}</div>}

      {loadingTransport ? null : !transport ? (
        <div className="empty-state">
          {role === 'doctor' ? (
            <>
              <p>No transport yet.</p>
              <label className="source-picker">Source
                <select value={sourceChoice} onChange={(e) => setSourceChoice(e.target.value)} disabled={busy}>
                  <option value="blynk">Hardware (Blynk)</option>
                  <option value="simulated">Simulated demo</option>
                </select>
              </label>
              <button className="btn-primary" onClick={createTransport} disabled={busy}>
                Create transport
              </button>
            </>
          ) : (
            <p>Ask your doctor for a share code to link this account to their transport.</p>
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

          {transport.status === 'completed' || transport.status === 'aborted' ? (
            <div className="control-panel lifecycle-panel">
              <strong>This transport is {transport.status}. It is read-only.</strong>
              {role === 'doctor' && <>
                <label className="source-picker">Source
                  <select value={sourceChoice} onChange={(e) => setSourceChoice(e.target.value)} disabled={busy}>
                    <option value="blynk">Hardware (Blynk)</option>
                    <option value="simulated">Simulated demo</option>
                  </select>
                </label>
                <button className="btn-primary" onClick={createTransport} disabled={busy}>New transport</button>
              </>}
            </div>
          ) : null}

          <SensorCards reading={latestReading} />

          <div className="main-grid">
            <SensorChart readings={readings} />
            <TransportMap reading={latestReading} />
          </div>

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
                {MODES.map((m) => (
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
                {MODES.map((m) => (
                  <button key={m.value} onClick={() => changeMode(m.value)} disabled={busy} style={{ opacity: transport.temp_mode === m.value ? 1 : 0.5 }}>
                    {m.label} ({m.range})
                  </button>
                ))}
              </div>
            </>
          )}

          <AIStatusPanel transportId={transport.id} />
          <AIChatWidget transportId={transport.id} />
        </>
      )}
    </div>
  )
}
