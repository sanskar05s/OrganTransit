import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../../api'
import { useAuth } from '../../context/AuthContext'

const ACTIONS = {
  pending: ['start', 'abort', 'reset'], active: ['pause', 'arrive', 'abort', 'reset'],
  paused: ['resume', 'abort', 'reset'], arrived: ['complete'],
}
const SCENARIOS = ['stable', 'gradual_deterioration', 'sudden_emergency', 'recovery_after_intervention']
const INTERVENTIONS = ['oxygen', 'medication', 'iv_fluids', 'procedure', 'observation']

export function Controls({ trip, refresh }) {
  const { session } = useAuth()
  const navigate = useNavigate()
  const [scenario, setScenario] = useState(trip.scenario)
  const [scale, setScale] = useState(trip.time_scale)
  const [department, setDepartment] = useState(trip.department || '')
  const [detail, setDetail] = useState('')
  const [busy, setBusy] = useState(false)
  const requestActive = useRef(false)
  const [error, setError] = useState('')
  useEffect(() => {
    setScenario(trip.scenario)
    setScale(trip.time_scale)
    setDepartment(trip.department || '')
  }, [trip.scenario, trip.time_scale, trip.department])

  async function run(task, shouldRefresh = true) {
    if (requestActive.current) return
    requestActive.current = true
    setBusy(true)
    setError('')
    try { await task(); if (shouldRefresh) await refresh() }
    catch (issue) {
      setError(issue.message || 'Request failed')
      await refresh().catch(() => {})
    }
    finally { requestActive.current = false; setBusy(false) }
  }
  function action(name) {
    if (name === 'abort' && !window.confirm('Abort this trip?')) return
    if (name === 'reset' && !window.confirm('Reset closes this trip and creates a new pending trip with the same simulation. Continue?')) return
    run(async () => {
      const result = await api.ambulanceAction(trip.id, name, session)
      if (name === 'reset') navigate(`/ambulance/${result.trip.id}`)
    }, name !== 'reset')
  }
  function record(type) {
    if (!window.confirm(`Record ${type.replaceAll('_', ' ')} on behalf of the crew?`)) return
    run(async () => {
      await api.ambulanceIntervention(trip.id, session, type, detail.trim() || null)
      setDetail('')
    })
  }
  const editableSim = ['pending', 'paused'].includes(trip.status)
  const editableDept = !['completed', 'aborted'].includes(trip.status)
  const crew = ['active', 'paused', 'arrived'].includes(trip.status)
  return <section className="panel ambulance-controls">
    <h2>Trip controls</h2>
    {error && <p className="device-warning" role="alert">{error}</p>}
    <div className="ambulance-action-row">
      {(ACTIONS[trip.status] || []).map((name) => <button key={name} disabled={busy}
        onClick={() => action(name)}>{name[0].toUpperCase() + name.slice(1)}</button>)}
    </div>
    <div className="dispatch-grid">
      <label>Scenario <select disabled={!editableSim || busy} value={scenario} onChange={(event) => setScenario(event.target.value)}>
        {SCENARIOS.map((value) => <option key={value} value={value}>{value.replaceAll('_', ' ')}</option>)}
      </select></label>
      <label>Simulation speed <select disabled={!editableSim || busy} value={scale} onChange={(event) => setScale(Number(event.target.value))}>
        {[1, 2, 5, 10].map((value) => <option key={value} value={value}>{value}×</option>)}
      </select></label>
      <button disabled={!editableSim || busy || (scenario === trip.scenario && scale === trip.time_scale)}
        onClick={() => run(() => api.ambulanceSimulation(trip.id, session, { scenario, time_scale: scale }))}>Save simulation</button>
    </div>
    {!editableSim && <p>Pause the trip before changing scenario or simulation speed.</p>}
    <div className="ambulance-action-row">
      <button disabled={trip.status !== 'active' || busy}
        onClick={() => run(() => api.ambulanceLink(trip.id, session, !trip.link_up))}>
        {trip.link_up ? 'Simulate signal loss' : 'Restore signal'}
      </button>
      <span>{trip.link_up ? 'Link active' : 'Signal loss simulated'} · readings pause while signal is lost.</span>
    </div>
    <div className="ambulance-action-row">
      <label>Prepare receiving department <select disabled={!editableDept || busy} value={department}
        onChange={(event) => setDepartment(event.target.value)}>
        <option value="">Not decided</option><option value="emergency">Emergency</option>
        <option value="icu">ICU</option><option value="ot">OT</option>
      </select></label>
      <button disabled={!editableDept || busy || department === (trip.department || '')}
        onClick={() => run(() => api.ambulanceDepartment(trip.id, session, department || null))}>Save department</button>
    </div>
    <section className="crew-console">
      <h3>Crew console (demo)</h3>
      <p>Doctor records actions on behalf of crew. Entries are append-only and cannot be edited or deleted.</p>
      <label>Optional detail <input maxLength={200} value={detail} disabled={!crew || busy}
        onChange={(event) => setDetail(event.target.value)} /></label>
      <small>No patient names or ID numbers.</small>
      <div className="ambulance-action-row">{INTERVENTIONS.map((type) => <button key={type} disabled={!crew || busy}
        onClick={() => record(type)}>{type.replaceAll('_', ' ')}</button>)}</div>
    </section>
  </section>
}
