import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { ModuleHeader } from '../components/ModuleHeader'
import { useAuth } from '../context/AuthContext'

const initial = { hr: 78, spo2: 98, sbp: 120, dbp: 75, rr: 16,
  temp_c: 37, consciousness: 'A', on_oxygen: false }
const fields = [
  ['hr', 'Heart rate', 30, 220], ['spo2', 'SpO₂', 50, 100],
  ['sbp', 'Systolic BP', 40, 260], ['dbp', 'Diastolic BP', 20, 180],
  ['rr', 'Respiratory rate', 4, 60], ['temp_c', 'Temperature °C', 30, 43],
]

export default function AmbulanceDemo() {
  const { session } = useAuth()
  const [vitals, setVitals] = useState(initial)
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function evaluate(event) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try { setResult(await api.demoEvaluate(vitals)) }
    catch (issue) { setError(issue.message) }
    finally { setBusy(false) }
  }
  return <div className="dashboard-screen">
    {session ? <ModuleHeader title="Interactive Ambulance Demo" />
      : <header className="dashboard-header"><h1>Interactive Ambulance Demo</h1><Link to="/login">Sign in</Link></header>}
    <main className="module-page">
      <p className="demo-disclaimer">Synthetic, illustrative values only. This is not a medical device or a diagnostic ECG.</p>
      <form className="panel demo-form" onSubmit={evaluate}>
        <h2>Adjust synthetic vitals</h2>
        <div className="dispatch-grid">
          {fields.map(([key, label, min, max]) => <label key={key}>{label}
            <input type="number" min={min} max={max} step={key === 'temp_c' ? 0.1 : 1}
              value={vitals[key]} onChange={(event) => setVitals((old) => ({ ...old, [key]: Number(event.target.value) }))} required />
          </label>)}
          <label>Consciousness
            <select value={vitals.consciousness} onChange={(event) => setVitals((old) => ({ ...old, consciousness: event.target.value }))}>
              {['A', 'C', 'V', 'P', 'U'].map((value) => <option key={value} value={value}>{value}</option>)}
            </select>
          </label>
          <label><input type="checkbox" checked={vitals.on_oxygen}
            onChange={(event) => setVitals((old) => ({ ...old, on_oxygen: event.target.checked }))} /> Supplemental oxygen</label>
        </div>
        <button className="btn-primary" disabled={busy}>{busy ? 'Calculating…' : 'Calculate demo NEWS2'}</button>
      </form>
      {error && <p className="device-warning" role="alert">{error}</p>}
      {result && <section className="panel" aria-live="polite">
        <h2>NEWS2 {result.news2.total} · {result.news2.level.replace('_', ' ')}</h2>
        <p>{result.news2.complete ? 'All NEWS2 inputs present' : 'Incomplete score'}</p>
        <ul>{result.alerts.map((item) => <li key={item.alert_key}>{item.severity}: {item.message}</li>)}</ul>
        {!result.alerts.length && <p>No demo alert at these values.</p>}
      </section>}
    </main>
  </div>
}
