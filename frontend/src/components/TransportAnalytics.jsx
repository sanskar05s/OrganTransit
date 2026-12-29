import { useEffect, useState } from 'react'
import { useAuth } from '../context/AuthContext'
import { supabase } from '../supabaseClient'
import { api } from '../api'

const EVENT_LABELS = {
  created: ['📦', 'Transport created'], started: ['🚚', 'Transport started'],
  completed: ['✅', 'Transport completed'], aborted: ['⏹️', 'Transport aborted'],
  mode_changed: ['🌡️', 'Temperature mode changed'], system_toggled: ['⚙️', 'System toggled'],
  details_updated: ['📝', 'Transport details updated'], share_code_created: ['🔗', 'Family share code created'],
  share_code_revoked: ['🚫', 'Family share code revoked'], viewer_joined: ['👤', 'Family viewer joined'],
  viewer_removed: ['👤', 'Family viewer removed'], alert_opened: ['⚠️', 'Alert opened'],
  alert_resolved: ['✓', 'Alert resolved'], device_offline: ['📡', 'Device offline'],
  device_online: ['📡', 'Device online'], sensor_fault: ['🛠️', 'Sensor fault'],
  sensor_recovered: ['✓', 'Sensor recovered'],
}
const FAMILY_TYPES = new Set([
  'created', 'started', 'completed', 'aborted', 'mode_changed', 'alert_opened',
  'alert_resolved', 'device_offline', 'device_online', 'sensor_fault', 'sensor_recovered',
])

function relativeTime(value) {
  const seconds = Math.max(0, Math.round((Date.now() - new Date(value).getTime()) / 1000))
  if (seconds < 60) return `${seconds} seconds ago`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes} minute${minutes === 1 ? '' : 's'} ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} hour${hours === 1 ? '' : 's'} ago`
  const days = Math.floor(hours / 24)
  return `${days} day${days === 1 ? '' : 's'} ago`
}

function formatDuration(value) {
  if (value == null) return '--'
  const seconds = Math.max(0, Math.floor(value))
  const hours = Math.floor(seconds / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  const remainder = seconds % 60
  return hours ? `${hours}h ${minutes}m` : minutes ? `${minutes}m ${remainder}s` : `${remainder}s`
}

function EventDetails({ event }) {
  const payload = event.payload || {}
  if (event.type === 'mode_changed') return <span>{payload.from} → {payload.to}</span>
  if (event.type === 'system_toggled') return <span>System {payload.on ? 'ON' : 'OFF'}</span>
  if (event.type === 'alert_opened' || event.type === 'alert_resolved') return <span>{payload.alert_type}</span>
  if (event.type === 'aborted' && payload.reason) return <span>{payload.reason}</span>
  if (event.type === 'details_updated' && Array.isArray(payload.fields)) return <span>{payload.fields.join(', ')}</span>
  if ((event.type === 'sensor_fault' || event.type === 'sensor_recovered') && payload.sensor) return <span>{payload.sensor}</span>
  return null
}

export function TransportTimeline({ transportId }) {
  const { session, role } = useAuth()
  const [events, setEvents] = useState([])
  const [alertsOnly, setAlertsOnly] = useState(false)
  const [loading, setLoading] = useState(true)
  const [loadingOlder, setLoadingOlder] = useState(false)
  const [hasMore, setHasMore] = useState(false)
  const [error, setError] = useState('')
  const [refreshKey, setRefreshKey] = useState(0)

  useEffect(() => {
    let active = true
    setLoading(true)
    setEvents([])
    setHasMore(false)
    setError('')
    api.transportEvents(transportId, session, 50)
      .then(({ events: page }) => {
        if (!active) return
        setEvents((current) => {
          const byId = new Map([...(page || []), ...current].map((item) => [item.id, item]))
          return [...byId.values()].sort((a, b) => b.id - a.id)
        })
        setHasMore((page || []).length === 50)
      })
      .catch((e) => { if (active) setError(e.message || 'Timeline unavailable.') })
      .finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [transportId, session, refreshKey])

  useEffect(() => {
    const channel = supabase.channel(`transport-events-${transportId}`)
      .on('postgres_changes', {
        event: 'INSERT', schema: 'public', table: 'transport_events', filter: `transport_id=eq.${transportId}`,
      }, (payload) => {
        const row = payload.new
        if (!row?.id || (role === 'patient_family' && !FAMILY_TYPES.has(row.type))) return
        setEvents((current) => current.some((item) => item.id === row.id)
          ? current : [row, ...current].sort((a, b) => b.id - a.id))
      })
      .subscribe()
    return () => { supabase.removeChannel(channel) }
  }, [transportId, role])

  async function loadOlder() {
    if (loadingOlder || !events.length) return
    setLoadingOlder(true)
    setError('')
    try {
      const { events: page } = await api.transportEvents(transportId, session, 50, Math.min(...events.map((item) => item.id)))
      setEvents((current) => [...current, ...(page || []).filter((row) => !current.some((item) => item.id === row.id))])
      setHasMore((page || []).length === 50)
    } catch (e) {
      setError(e.message || 'Could not load older events.')
    } finally {
      setLoadingOlder(false)
    }
  }

  const visibleEvents = alertsOnly ? events.filter((event) => event.type.startsWith('alert_')) : events
  return (
    <section className="panel timeline-panel" aria-labelledby="timeline-heading">
      <div className="panel-header">
        <h2 id="timeline-heading">Transport timeline</h2>
        <label className="timeline-filter"><input type="checkbox" checked={alertsOnly} onChange={(event) => setAlertsOnly(event.target.checked)} /> Alerts only</label>
      </div>
      {error && <p className="analytics-error" role="alert">{error}</p>}
      {loading ? <p className="analytics-empty">Loading timeline…</p> : visibleEvents.length ? (
        <ol className="timeline-list">
          {visibleEvents.map((event) => {
            const [icon, label] = EVENT_LABELS[event.type] || ['•', event.type]
            return (
              <li key={event.id} className={`timeline-event timeline-${event.type}`}>
                <span className="timeline-icon" aria-hidden="true">{icon}</span>
                <div className="timeline-copy">
                  <strong>{label}</strong>
                  <EventDetails event={event} />
                </div>
                <time dateTime={event.ts} title={relativeTime(event.ts)}>{new Date(event.ts).toLocaleString()}</time>
              </li>
            )
          })}
        </ol>
      ) : <p className="analytics-empty">{alertsOnly ? 'No alert events.' : 'No timeline events yet.'}</p>}
      {hasMore && <button className="analytics-load-more" onClick={loadOlder} disabled={loadingOlder}>{loadingOlder ? 'Loading…' : 'Load older'}</button>}
      <button className="analytics-refresh" onClick={() => setRefreshKey((key) => key + 1)} aria-label="Refresh timeline">Refresh timeline</button>
    </section>
  )
}

function SummaryCard({ label, value }) {
  return <div className="summary-card"><span>{label}</span><strong>{value}</strong></div>
}

export function TransportSummary({ transportId, status }) {
  const { session } = useAuth()
  const [summary, setSummary] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    let lastLoadAt = 0
    let refreshTimer = null
    async function load() {
      lastLoadAt = Date.now()
      try {
        const result = await api.transportSummary(transportId, session)
        if (active) { setSummary(result); setError('') }
      } catch (e) {
        if (active) setError(e.message || 'Summary unavailable.')
      }
    }
    load()
    const channel = supabase.channel(`summary-updates-${transportId}`)
      .on('postgres_changes', { event: 'INSERT', schema: 'public', table: 'sensor_readings', filter: `transport_id=eq.${transportId}` }, scheduleRefresh)
      .on('postgres_changes', { event: 'INSERT', schema: 'public', table: 'transport_events', filter: `transport_id=eq.${transportId}` }, scheduleRefresh)
      .on('postgres_changes', { event: '*', schema: 'public', table: 'alerts', filter: `transport_id=eq.${transportId}` }, scheduleRefresh)
      .subscribe()

    function scheduleRefresh() {
      if (refreshTimer) return
      const delay = Math.max(0, 10000 - (Date.now() - lastLoadAt))
      refreshTimer = window.setTimeout(() => { refreshTimer = null; load() }, delay)
    }
    return () => {
      active = false
      if (refreshTimer) window.clearTimeout(refreshTimer)
      supabase.removeChannel(channel)
    }
  }, [transportId, status, session])

  return (
    <section className="panel summary-panel" aria-labelledby="summary-heading">
      <div className="panel-header"><h2 id="summary-heading">Transport summary</h2></div>
      {error && <p className="analytics-error" role="alert">{error}</p>}
      {!summary ? <p className="analytics-empty">{error ? 'Summary unavailable.' : 'Loading summary…'}</p> : <>
        <div className="summary-cards">
          <SummaryCard label="Duration" value={formatDuration(summary.duration_s)} />
          <SummaryCard label="Readings" value={`${summary.readings.count} · ${summary.readings.coverage_pct}% coverage`} />
          <SummaryCard label="Time out of range" value={formatDuration(summary.temperature.seconds_out_of_range)} />
          <SummaryCard label="Max shock" value={summary.shock.max_g == null ? '--' : `${summary.shock.max_g} g · ${summary.shock.events} events`} />
          <SummaryCard label="Max tilt" value={summary.tilt.max_deg == null ? '--' : `${summary.tilt.max_deg}° · ${formatDuration(summary.tilt.seconds_over)} over limit`} />
          <SummaryCard label="Distance" value={summary.distance_km == null ? '--' : `${summary.distance_km} km`} />
        </div>
        <div className="summary-detail-grid">
          <div>
            <h3>Temperature excursions · {summary.temperature.mode} ({summary.temperature.band.join('–')}°C)</h3>
            {summary.temperature.excursions.length ? <div className="analytics-table-wrap"><table className="analytics-table">
              <thead><tr><th>Start</th><th>End</th><th>Peak</th><th>Duration</th></tr></thead>
              <tbody>{summary.temperature.excursions.map((item, index) => <tr key={`${item.start}-${index}`}>
                <td>{new Date(item.start).toLocaleString()}</td><td>{new Date(item.end).toLocaleString()}</td>
                <td>{item.peak}°C</td><td>{formatDuration(item.seconds)}</td>
              </tr>)}</tbody>
            </table></div> : <p className="analytics-empty">No temperature excursions.</p>}
          </div>
          <div>
            <h3>Reading gaps</h3>
            {summary.readings.gaps.length ? <ul className="analytics-gaps">{summary.readings.gaps.map((gap, index) => <li key={`${gap.from}-${index}`}>
              {new Date(gap.from).toLocaleString()} – {new Date(gap.to).toLocaleString()} ({formatDuration(gap.seconds)})
            </li>)}</ul> : <p className="analytics-empty">No gaps longer than 15 seconds.</p>}
          </div>
        </div>
      </>}
    </section>
  )
}
