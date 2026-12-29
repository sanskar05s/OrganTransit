import { useCallback, useEffect, useRef, useState } from 'react'
import { useAuth } from '../context/AuthContext'
import { api } from '../api'

function relativeTime(value, now) {
  if (!value) return ''
  const timestamp = new Date(value).getTime()
  if (!Number.isFinite(timestamp)) return ''
  const seconds = Math.max(0, Math.floor((now - timestamp) / 1000))
  if (seconds < 10) return 'just now'
  if (seconds < 60) return `${seconds}s ago`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes}m ago`
  const hours = Math.floor(minutes / 60)
  return `${hours}h ago`
}

export function AIStatusPanel({ transportId, active = false }) {
  const { session } = useAuth()
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const [now, setNow] = useState(Date.now())
  const requestRef = useRef(null)
  const lastRequestAtRef = useRef(0)

  const refresh = useCallback(async () => {
    if (!transportId || document.visibilityState !== 'visible') return
    if (requestRef.current) return requestRef.current
    const requestStartedAt = Date.now()
    if (requestStartedAt - lastRequestAtRef.current < 5000) return
    lastRequestAtRef.current = requestStartedAt
    setLoading(true)
    setError('')
    requestRef.current = (async () => {
      try {
        setResult(await api.status(transportId, session))
      } catch {
        setResult(null)
        setError('Status unavailable')
      } finally {
        setLoading(false)
        requestRef.current = null
      }
    })()
    return requestRef.current
  }, [transportId, session])

  useEffect(() => {
    refresh()
    if (!active) return undefined
    const timer = window.setInterval(() => {
      setNow(Date.now())
      if (document.visibilityState === 'visible') refresh()
    }, 30000)
    const onVisibilityChange = () => {
      if (document.visibilityState === 'visible') refresh()
    }
    document.addEventListener('visibilitychange', onVisibilityChange)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisibilityChange)
    }
  }, [refresh, active])

  const level = ['safe', 'caution', 'critical'].includes(result?.level) ? result.level : 'caution'
  return (
    <section className="ai-status-panel panel" aria-labelledby="ai-status-heading">
      <div className="panel-header">
        <h2 id="ai-status-heading">AI transport status</h2>
        <button onClick={refresh} disabled={loading || document.visibilityState !== 'visible'}>
          {loading ? 'Checking…' : 'Refresh status'}
        </button>
      </div>
      <div className="ai-status-content" aria-live="polite">
        {loading && !result && <p>Checking status…</p>}
        {error && <p className="ai-status-error" role="status">Status unavailable</p>}
        {!error && result && <>
          <p className={`ai-status-level ai-status-${level}`}><span>{level}</span></p>
          <p>{result.summary}</p>
          {result.generated_at && <small>Generated {relativeTime(result.generated_at, now)}</small>}
        </>}
        {!error && !result && !loading && <p>Status unavailable</p>}
      </div>
    </section>
  )
}
