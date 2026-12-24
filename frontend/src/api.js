const API_BASE = import.meta.env.VITE_API_BASE

async function authedFetch(path, session, options = {}) {
  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${session.access_token}`,
      ...(options.headers || {}),
    },
  })
  if (!res.ok) {
    const body = await res.json().catch(() => ({}))
    const detail = body.detail
    const message = typeof detail === 'string'
      ? detail
      : Array.isArray(detail)
        ? detail.map((item) => (typeof item === 'string' ? item : item?.msg || item?.message)).filter(Boolean).join('; ')
        : detail && typeof detail === 'object'
          ? detail.message || detail.msg || `request failed: ${res.status}`
          : `request failed: ${res.status}`
    throw new Error(message)
  }
  return res.json()
}

export const api = {
  createTransport: (session, source = 'blynk') =>
    authedFetch('/transports', session, { method: 'POST', body: JSON.stringify({ source }) }),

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
