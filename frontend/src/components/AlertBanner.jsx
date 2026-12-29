import { useState } from 'react'
import { api } from '../api'
import { useAuth } from '../context/AuthContext'

export function AlertBanner({ alerts, transportId }) {
  const { session } = useAuth()
  const [explanations, setExplanations] = useState({})
  const [explanationErrors, setExplanationErrors] = useState({})
  const [loadingId, setLoadingId] = useState(null)
  if (!alerts || alerts.length === 0) return null
  async function explain(alertId) {
    if (Object.prototype.hasOwnProperty.call(explanations, alertId)) return
    setLoadingId(alertId)
    setExplanationErrors((current) => ({ ...current, [alertId]: '' }))
    try {
      const result = await api.explainAlert(transportId, session, alertId)
      setExplanations((current) => ({ ...current, [alertId]: result.reply }))
    } catch (error) {
      setExplanationErrors((current) => ({ ...current, [alertId]: error.message }))
    } finally {
      setLoadingId(null)
    }
  }
  return <div className="alert-banner">{alerts.map((alert) => (
    <div key={alert.id} className="alert-item">
      <span>{alert.message}</span>
      {transportId && <button onClick={() => explain(alert.id)} disabled={loadingId === alert.id || Object.prototype.hasOwnProperty.call(explanations, alert.id)}>
        {loadingId === alert.id ? 'Explaining…' : explanations[alert.id] ? 'Explained' : 'Explain'}
      </button>}
      {explanations[alert.id] && <p>{explanations[alert.id]}</p>}
      {explanationErrors[alert.id] && <p className="ai-status-error" role="alert">{explanationErrors[alert.id]}</p>}
    </div>
  ))}</div>
}
