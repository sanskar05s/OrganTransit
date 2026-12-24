import { useState } from 'react'
import { useAuth } from '../context/AuthContext'
import { api } from '../api'

export function AIStatusPanel({ transportId }) {
  const { session } = useAuth()
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  async function refresh() {
    if (loading) return
    setLoading(true)
    setError('')
    try {
      setResult(await api.status(transportId, session))
    } catch (e) {
      setError(e.message)
    } finally {
      setLoading(false)
    }
  }

  return (
    <section className="ai-status-panel panel" aria-labelledby="ai-status-heading">
      <div className="panel-header">
        <h2 id="ai-status-heading">AI transport status</h2>
        <button onClick={refresh} disabled={loading}>
          {loading ? 'Checking…' : result ? 'Refresh status' : 'Check status'}
        </button>
      </div>
      <div className="ai-status-content" aria-live="polite">
        {error && <p className="ai-status-error" role="alert">{error}</p>}
        {result ? (
          <>
            <p className={`ai-status-level ai-status-${result.level}`}>{result.level}</p>
            <p>{result.summary}</p>
            {result.generated_at && <small>Updated {new Date(result.generated_at).toLocaleString()}</small>}
          </>
        ) : !error && <p>Check the latest transport readings and alerts.</p>}
      </div>
    </section>
  )
}
