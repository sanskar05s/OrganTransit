const API_BASE = import.meta.env.VITE_API_BASE

async function errorMessage(res) {
  const body = await res.json().catch(() => ({}))
  const detail = body.detail
  return typeof detail === 'string'
    ? detail
    : Array.isArray(detail)
      ? detail.map((item) => (typeof item === 'string' ? item : item?.msg || item?.message)).filter(Boolean).join('; ')
      : detail && typeof detail === 'object'
        ? detail.message || detail.msg || `request failed: ${res.status}`
        : `request failed: ${res.status}`
}

async function authedFetch(path, session, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${session.access_token}`,
      ...(options.headers || {}),
    },
  })
  if (!res.ok) throw new Error(await errorMessage(res))
  return res.json()
}

async function authedBlobFetch(path, session) {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { Authorization: `Bearer ${session.access_token}` },
  })
  if (!res.ok) throw new Error(await errorMessage(res))
  const disposition = res.headers.get('Content-Disposition') || ''
  const filename = disposition.match(/filename="([A-Za-z0-9_-]+\.csv)"/)?.[1] || 'organ_data.csv'
  return {
    blob: await res.blob(),
    filename,
    hasData: res.headers.get('X-CSV-Has-Data') === 'true',
  }
}

export const api = {
  createTransport: (session, source, details) =>
    authedFetch('/transports', session, { method: 'POST', body: JSON.stringify({ source, ...details }) }),

  updateTransportDetails: (transportId, session, details) =>
    authedFetch(`/transports/${transportId}/details`, session, {
      method: 'PATCH', body: JSON.stringify(details),
    }),

  transportEvents: (transportId, session, limit = 50, before) => {
    const query = new URLSearchParams({ limit: String(limit) })
    if (before) query.set('before', String(before))
    return authedFetch(`/transports/${transportId}/events?${query}`, session)
  },

  transportSummary: (transportId, session) =>
    authedFetch(`/transports/${transportId}/summary`, session),

  startTransport: (transportId, session) =>
    authedFetch(`/transports/${transportId}/start`, session, { method: 'POST' }),

  completeTransport: (transportId, session) =>
    authedFetch(`/transports/${transportId}/complete`, session, { method: 'POST' }),

  abortTransport: (transportId, session) =>
    authedFetch(`/transports/${transportId}/abort`, session, { method: 'POST' }),

  secretsStatus: (transportId, session) =>
    authedFetch(`/transports/${transportId}/secrets/status`, session),

  chat: (transportId, session, message) =>
    authedFetch(`/transports/${transportId}/ai/chat`, session, {
      method: 'POST',
      body: JSON.stringify({ message }),
    }),

  status: (transportId, session) =>
    authedFetch(`/transports/${transportId}/ai/status`, session),

  exportCsv: (transportId, session) =>
    authedBlobFetch(`/transports/${transportId}/export.csv`, session),

  myTransports: (session) => authedFetch('/transports/mine', session),

  joinTransport: (session, code) =>
    authedFetch('/transports/join', session, { method: 'POST', body: JSON.stringify({ code }) }),

  createShareCode: (transportId, session, allowedEmails) =>
    authedFetch(`/transports/${transportId}/share-codes`, session, {
      method: 'POST', body: JSON.stringify({ allowed_emails: allowedEmails }),
    }),

  shareCodes: (transportId, session) =>
    authedFetch(`/transports/${transportId}/share-codes`, session),

  revokeShareCode: (transportId, session, shareCodeId) =>
    authedFetch(`/transports/${transportId}/share-codes/${shareCodeId}`, session, { method: 'DELETE' }),

  viewers: (transportId, session) =>
    authedFetch(`/transports/${transportId}/viewers`, session),

  removeViewer: (transportId, session, profileId) =>
    authedFetch(`/transports/${transportId}/viewers/${profileId}`, session, { method: 'DELETE' }),

  clearChat: (transportId, session) =>
    authedFetch(`/transports/${transportId}/ai/chat`, session, { method: 'DELETE' }),

  explainAlert: (transportId, session, alertId) =>
    authedFetch(`/transports/${transportId}/ai/explain-alert`, session, {
      method: 'POST',
      body: JSON.stringify({ alert_id: alertId }),
    }),

  setMode: (transportId, session, mode) =>
    authedFetch(`/transports/${transportId}/mode`, session, {
      method: 'POST',
      body: JSON.stringify({ mode }),
    }),

  setSystem: (transportId, session, active) =>
    authedFetch(`/transports/${transportId}/system`, session, {
      method: 'POST',
      body: JSON.stringify({ active }),
    }),

  setSecrets: (transportId, session, secrets) =>
    authedFetch(`/transports/${transportId}/secrets`, session, {
      method: 'POST',
      body: JSON.stringify(secrets),
    }),
}
