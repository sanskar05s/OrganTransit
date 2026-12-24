import { useState } from 'react'
import { api } from '../api'
import { useAuth } from '../context/AuthContext'

export function AlertBanner({ alerts, transportId }) {
  const { session } = useAuth()
  const [explanations, setExplanations] = useState({})
  const [loadingId, setLoadingId] = useState(null)
  if (!alerts || alerts.length === 0) return null
  async function explain(alertId) {
    setLoadingId(alertId)
    try {
      const result = await api.explainAlert(transportId, session, alertId)
      setExplanations((current) => ({ ...current, [alertId]: result.reply }))
    } catch (error) {
      setExplanations((current) => ({ ...current, [alertId]: error.message }))
    } finally {
      setLoadingId(null)
    }
  }
  return <div className="alert-banner">{alerts.map((alert) => (
    <div key={alert.id} className="alert-item">
      <span>{alert.message}</span>
      {transportId && <button onClick={() => explain(alert.id)} disabled={loadingId === alert.id}>
        {loadingId === alert.id ? 'Explaining…' : 'Explain'}
      </button>}
      {explanations[alert.id] && <p>{explanations[alert.id]}</p>}
    </div>
  ))}</div>
}
