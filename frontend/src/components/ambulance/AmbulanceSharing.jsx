import { useCallback, useEffect, useState } from 'react'
import { api } from '../../api'
import { useAuth } from '../../context/AuthContext'

export function AmbulanceSharing({ trip }) {
  const { session } = useAuth()
  const [emails, setEmails] = useState(['', ''])
  const [codes, setCodes] = useState([])
  const [viewers, setViewers] = useState([])
  const [newCode, setNewCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const refresh = useCallback(async () => {
    const [codeResult, viewerResult] = await Promise.all([
      api.ambulanceShareCodes(trip.id, session), api.ambulanceViewers(trip.id, session),
    ])
    setCodes(codeResult.codes || [])
    setViewers(viewerResult.viewers || [])
  }, [trip.id, session])
  useEffect(() => { refresh().catch((issue) => setError(issue.message)) }, [refresh])
  async function run(task) {
    if (busy) return
    setBusy(true)
    setError('')
    try { await task(); await refresh() }
    catch (issue) { setError(issue.message) }
    finally { setBusy(false) }
  }
  function create(event) {
    event.preventDefault()
    run(async () => {
      const result = await api.ambulanceCreateShareCode(trip.id, session, emails)
      setNewCode(result.code)
    })
  }
  return <section className="panel sharing-panel">
    <h2>Share ambulance trip with family</h2>
    <p>Enter two verified family email addresses. The code expires after 24 hours and allows two joins. Family access ends four hours after completion or when removed.</p>
    {error && <p className="device-warning" role="alert">{error}</p>}
    {!['completed', 'aborted'].includes(trip.status) && <form className="share-code-form" onSubmit={create}>
      {emails.map((email, index) => <label key={index}>Family email {index + 1}
        <input type="email" required value={email} onChange={(event) => setEmails((old) => old.map((item, i) => i === index ? event.target.value : item))} />
      </label>)}
      <button className="btn-primary" disabled={busy}>Create share code</button>
    </form>}
    {newCode && <p role="status">New share code: <strong>{newCode}</strong></p>}
    <h3>Share codes</h3>
    {codes.length ? codes.map((code) => <p key={code.id}>
      {code.code} · {code.revoked_at ? 'revoked' : new Date(code.expires_at) <= new Date() ? 'expired' : `${code.use_count}/${code.max_uses} uses`}
      {!code.revoked_at && <button disabled={busy} onClick={() => {
        if (window.confirm('Revoke this code?')) run(() => api.ambulanceRevokeCode(trip.id, code.id, session))
      }}>Revoke</button>}
    </p>) : <p>No share codes yet.</p>}
    <h3>Linked family accounts</h3>
    {viewers.length ? viewers.map((viewer) => <p key={viewer.profile_id}>
      Linked {new Date(viewer.joined_at).toLocaleString()}
      <button disabled={busy} onClick={() => {
        if (window.confirm('Remove this family account from the trip?')) run(() => api.ambulanceRemoveViewer(trip.id, viewer.profile_id, session))
      }}>Remove</button>
    </p>) : <p>No linked family accounts yet.</p>}
  </section>
}
