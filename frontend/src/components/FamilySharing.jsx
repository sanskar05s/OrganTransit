import { useEffect, useState } from 'react'
import { api } from '../api'

export function FamilyJoinPanel({ session, onJoined }) {
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  async function join(event) {
    event.preventDefault()
    if (!code.trim() || busy) return
    setBusy(true)
    setError('')
    try {
      const result = await api.joinTransport(session, code)
      setCode('')
      await onJoined(result.transport_id)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="sharing-panel panel" aria-labelledby="family-join-heading">
      <div className="panel-header"><h2 id="family-join-heading">Enter share code</h2></div>
      <form className="share-code-form" onSubmit={join}>
        <p>Sign in with one of the verified email addresses the doctor allowed for this transport.</p>
        <label>Share code
          <input value={code} onChange={(event) => setCode(event.target.value.toUpperCase())} autoComplete="off" maxLength={32} />
        </label>
        {error && <p className="action-error" role="alert">{error}</p>}
        <button className="btn-primary" type="submit" disabled={busy || !code.trim()}>
          {busy ? 'Joining…' : 'Join transport'}
        </button>
      </form>
    </section>
  )
}

export function SharePanel({ transportId, session }) {
  const [emails, setEmails] = useState(['', ''])
  const [codes, setCodes] = useState([])
  const [viewers, setViewers] = useState([])
  const [createdCode, setCreatedCode] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')

  async function reload() {
    const [codeResult, viewerResult] = await Promise.all([
      api.shareCodes(transportId, session),
      api.viewers(transportId, session),
    ])
    setCodes(codeResult.codes || [])
    setViewers(viewerResult.viewers || [])
  }

  useEffect(() => {
    let active = true
    Promise.all([api.shareCodes(transportId, session), api.viewers(transportId, session)])
      .then(([codeResult, viewerResult]) => {
        if (active) {
          setCodes(codeResult.codes || [])
          setViewers(viewerResult.viewers || [])
        }
      })
      .catch((e) => { if (active) setError(e.message) })
    return () => { active = false }
  }, [transportId, session])

  async function create(event) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    setNotice('')
    setCreatedCode('')
    try {
      const result = await api.createShareCode(transportId, session, emails)
      setCreatedCode(result.code)
      await reload()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function revoke(codeId) {
    if (!window.confirm('Revoke this share code?')) return
    setBusy(true)
    setError('')
    try {
      await api.revokeShareCode(transportId, session, codeId)
      await reload()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function remove(profileId) {
    if (!window.confirm('Remove this family viewer? Their current share codes will also be revoked.')) return
    setBusy(true)
    setError('')
    try {
      await api.removeViewer(transportId, session, profileId)
      await reload()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function copyCode() {
    try {
      await navigator.clipboard.writeText(createdCode)
      setNotice('Share code copied.')
    } catch {
      setNotice('Copy failed. Select and copy the share code.')
    }
  }

  return (
    <section className="sharing-panel panel" aria-labelledby="share-panel-heading">
      <div className="panel-header"><h2 id="share-panel-heading">Share with family</h2></div>
      <div className="sharing-content">
        <p>Enter the two verified family email addresses allowed to view this transport. Codes expire after 24 hours and allow two joins.</p>
        <form className="share-code-form" onSubmit={create}>
          {emails.map((email, index) => (
            <label key={index}>Family email {index + 1}
              <input type="email" autoComplete="off" value={email}
                onChange={(event) => setEmails((current) => current.map((value, i) => i === index ? event.target.value : value))} />
            </label>
          ))}
          <button className="btn-primary" type="submit" disabled={busy || !emails.every((email) => email.trim())}>
            {busy ? 'Working…' : 'Create share code'}
          </button>
        </form>
        {createdCode && <div className="share-code-display"><strong>{createdCode}</strong><button onClick={copyCode}>Copy</button></div>}
        {notice && <p role="status">{notice}</p>}
        {error && <p className="action-error" role="alert">{error}</p>}
        <h3>Share codes</h3>
        {codes.length ? codes.map((item) => (
          <div className="sharing-row" key={item.id || item.code}>
            <span><strong>{item.code}</strong> · {item.status} · expires {new Date(item.expires_at).toLocaleString()} · {item.use_count}/{item.max_uses} uses</span>
            <button onClick={() => revoke(item.id)} disabled={busy || item.status !== 'active'}>Revoke</button>
          </div>
        )) : <p>No share codes yet.</p>}
        <h3>Linked family accounts</h3>
        {viewers.length ? viewers.map((viewer) => (
          <div className="sharing-row" key={viewer.profile_id}>
            <span>{viewer.full_name || 'Family viewer'} · joined {new Date(viewer.joined_at).toLocaleString()}</span>
            <button onClick={() => remove(viewer.profile_id)} disabled={busy}>Remove</button>
          </div>
        )) : <p>No family accounts linked yet.</p>}
      </div>
    </section>
  )
}
