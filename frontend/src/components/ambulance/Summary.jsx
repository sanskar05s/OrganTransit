import { useEffect, useState } from 'react'
import { api } from '../../api'
import { useAuth } from '../../context/AuthContext'

const FIELDS = [['hr', 'HR'], ['spo2', 'SpO₂'], ['sbp', 'SBP'], ['dbp', 'DBP'],
  ['rr', 'RR'], ['temp_c', 'Temperature']]
const display = (value) => value == null ? '--' : value
const time = (seconds) => seconds == null ? '--' : `${Math.round(seconds)} s`

export function Summary({ trip }) {
  const { session } = useAuth()
  const [summary, setSummary] = useState(null)
  const [busy, setBusy] = useState(false)
  const [csvBusy, setCsvBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  async function load() {
    setBusy(true)
    setError('')
    try { setSummary(await api.ambulanceSummary(trip.id, session)) }
    catch (issue) { setError(issue.message) }
    finally { setBusy(false) }
  }
  useEffect(() => {
    let active = true
    api.ambulanceSummary(trip.id, session).then((result) => { if (active) setSummary(result) })
      .catch((issue) => { if (active) setError(issue.message) })
    return () => { active = false }
  }, [trip.id, trip.status, session])
  async function exportCsv() {
    setCsvBusy(true)
    setError('')
    setNotice('')
    try {
      const result = await api.ambulanceExport(trip.id, session)
      const url = URL.createObjectURL(result.blob)
      const link = document.createElement('a')
      link.href = url
      link.download = result.filename
      document.body.appendChild(link)
      link.click()
      link.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 10000)
      if (!result.hasData) setNotice('No readings yet. The file contains the header row only.')
    } catch (issue) { setError(issue.message) }
    finally { setCsvBusy(false) }
  }
  return <section className="panel ambulance-summary">
    <div className="fleet-heading"><h2>Simulated trip summary</h2><div className="ambulance-action-row">
      <button disabled={busy} onClick={load}>{busy ? 'Refreshing…' : 'Refresh summary'}</button>
      <button disabled={csvBusy} onClick={exportCsv}>{csvBusy ? 'Preparing…' : 'Export CSV'}</button>
    </div></div>
    {error && <p className="device-warning" role="alert">{error}</p>}
    {notice && <p role="status">{notice}</p>}
    {!summary ? <p>No summary loaded yet.</p> : <>
      <p>Duration {time(summary.duration_s)} · Simulation {time(summary.sim_duration_s)} · {summary.status}</p>
      <h3>Initial versus latest · simulated</h3>
      <p>Latest summary reading: {summary.latest?.ts ? new Date(summary.latest.ts).toLocaleString() : 'none'} · Refresh summary to compare with the current vital tiles.</p>
      <div className="summary-table-wrap"><table><thead><tr><th>Vital</th><th>Initial</th><th>Latest</th><th>Change</th></tr></thead>
        <tbody>{FIELDS.map(([key, label]) => {
          const first = summary.initial?.[key], last = summary.latest?.[key]
          return <tr key={key}><th>{label}</th><td>{display(first)}</td><td>{display(last)}</td>
            <td>{first == null || last == null ? '--' : (last - first).toFixed(1)}</td></tr>
        })}</tbody></table></div>
      <h3>Ranges</h3>
      <div className="summary-facts">{Object.entries(summary.ranges).map(([key, range]) =>
        <span key={key}>{key}: {display(range.min)}–{display(range.max)}</span>)}</div>
      <h3>NEWS2</h3>
      <p>Maximum {display(summary.news2.max)} · time by level: {Object.entries(summary.news2.seconds_by_level)
        .map(([level, seconds]) => `${level.replace('_', ' ')} ${time(seconds)}`).join(' · ')}</p>
      <h3>Alerts and interventions</h3>
      <p>{summary.alerts.total} alerts · {Object.entries(summary.alerts.by_severity)
        .map(([severity, count]) => `${severity} ${count}`).join(' · ')}</p>
      <p>{summary.interventions.length} interventions recorded on behalf of crew.</p>
      {summary.interventions.map((item, index) => <p key={`${item.ts}-${index}`}>
        {new Date(item.ts).toLocaleString()} · {item.type.replaceAll('_', ' ')} · {item.recorded_by_name || 'Doctor'}
        {item.detail ? ` · ${item.detail}` : ''}</p>)}
      <h3>Connection and route</h3>
      <p>Online coverage {summary.connection.online_pct == null ? '--' : `${summary.connection.online_pct}%`}
        {' · '}{summary.connection.gaps.length} reading gaps over 10 s.</p>
      {summary.connection.gaps.map((gap, index) => <p key={`${gap.from}-${index}`}>
        Gap {new Date(gap.from).toLocaleString()} – {new Date(gap.to).toLocaleString()} · {time(gap.seconds)}</p>)}
      <p>Route {summary.route.source || 'not configured'} · {summary.route.distance_km == null
        ? '--' : `${summary.route.distance_km} km`} · planned {time(summary.route.planned_duration_s)}</p>
    </>}
  </section>
}
