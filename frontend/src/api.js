import { supabase } from './supabaseClient'

const API_BASE = import.meta.env.VITE_API_BASE
let refreshSessionRequest = null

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

async function refreshAccessToken() {
  if (!refreshSessionRequest) {
    refreshSessionRequest = supabase.auth.refreshSession()
      .then(({ data, error }) => {
        if (error || !data.session?.access_token) throw new Error('session refresh failed')
        return data.session.access_token
      })
      .finally(() => { refreshSessionRequest = null })
  }
  return refreshSessionRequest
}

async function currentAccessToken(session) {
  if (session?.expires_at && session.expires_at <= Math.floor(Date.now() / 1000) + 60) {
    return refreshAccessToken()
  }
  return session?.access_token || await refreshAccessToken()
}

async function authorizedFetch(path, session, options = {}) {
  const send = (token) => fetch(`${API_BASE}${path}`, {
    ...options,
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${token}`,
      ...(options.headers || {}),
    },
  })
  let res = await send(await currentAccessToken(session))
  if (res.status === 401) {
    try {
      res = await send(await refreshAccessToken())
    } catch {
      throw new Error('Your session expired. Please log in again.')
    }
  }
  return res
}

async function authedFetch(path, session, options = {}) {
  const res = await authorizedFetch(path, session, options)
  if (!res.ok) throw new Error(await errorMessage(res))
  return res.json()
}

async function authedBlobFetch(path, session) {
  const res = await authorizedFetch(path, session, { headers: {} })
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
  homeSummary: (session) => authedFetch('/home/summary', session),
  ambulanceUnits: (session) => authedFetch('/ambulance/units', session),
  ambulancePresets: (session) => authedFetch('/ambulance/presets', session),
  ambulanceTrips: (session) => authedFetch('/ambulance/trips?status=open', session),
  ambulanceHistory: (session) => authedFetch('/ambulance/trips?status=all', session),
  ambulanceFamilyTrips: (session) => authedFetch('/ambulance/family/trips', session),
  ambulanceFamilyTrip: (id, session) => authedFetch(`/ambulance/family/trips/${id}`, session),
  ambulanceFamilyJoin: (session, code) => authedFetch('/ambulance/family/join', session, {
    method: 'POST', body: JSON.stringify({ code }),
  }),
  ambulanceCreateShareCode: (id, session, allowed_emails) => authedFetch(`/ambulance/trips/${id}/share-codes`, session, {
    method: 'POST', body: JSON.stringify({ allowed_emails }),
  }),
  ambulanceShareCodes: (id, session) => authedFetch(`/ambulance/trips/${id}/share-codes`, session),
  ambulanceViewers: (id, session) => authedFetch(`/ambulance/trips/${id}/viewers`, session),
  ambulanceRevokeCode: (id, codeId, session) => authedFetch(`/ambulance/trips/${id}/share-codes/${codeId}`, session, { method: 'DELETE' }),
  ambulanceRemoveViewer: (id, profileId, session) => authedFetch(`/ambulance/trips/${id}/viewers/${profileId}`, session, { method: 'DELETE' }),
  ambulanceTrip: (id, session) => authedFetch(`/ambulance/trips/${id}`, session),
  ambulanceRoute: (id, session) => authedFetch(`/ambulance/trips/${id}/route`, session),
  ambulanceEta: (id, session) => authedFetch(`/ambulance/trips/${id}/eta`, session),
  ambulanceReadings: (id, session) => authedFetch(`/ambulance/trips/${id}/readings`, session),
  ambulanceAlerts: (id, session) => authedFetch(`/ambulance/trips/${id}/alerts`, session),
  ambulanceInterventions: (id, session) => authedFetch(`/ambulance/trips/${id}/interventions`, session),
  ambulanceEvents: (id, session, before) =>
    authedFetch(`/ambulance/trips/${id}/events?limit=50${before ? `&before=${before}` : ''}`, session),
  ambulanceSummary: (id, session) => authedFetch(`/ambulance/trips/${id}/summary`, session),
  ambulanceExport: (id, session) => authedBlobFetch(`/ambulance/trips/${id}/export.csv`, session),
  createAmbulanceUnit: (session, callSign) =>
    authedFetch('/ambulance/units', session, { method: 'POST', body: JSON.stringify({ call_sign: callSign }) }),
  dispatchAmbulance: (session, fields) =>
    authedFetch('/ambulance/trips', session, { method: 'POST', body: JSON.stringify(fields) }),
  ambulanceAction: (id, action, session) =>
    authedFetch(`/ambulance/trips/${id}/${action}`, session, { method: 'POST' }),
  ambulanceSimulation: (id, session, fields) =>
    authedFetch(`/ambulance/trips/${id}/sim`, session, { method: 'PATCH', body: JSON.stringify(fields) }),
  ambulanceLink: (id, session, up) =>
    authedFetch(`/ambulance/trips/${id}/link`, session, { method: 'PUT', body: JSON.stringify({ up }) }),
  ambulanceDepartment: (id, session, department) =>
    authedFetch(`/ambulance/trips/${id}/department`, session, {
      method: 'PUT', body: JSON.stringify({ department }),
    }),
  ambulanceIntervention: (id, session, type, detail) =>
    authedFetch(`/ambulance/trips/${id}/interventions`, session, {
      method: 'POST', body: JSON.stringify({ type, detail }),
    }),
  demoEvaluate: async (vitals) => {
    const response = await fetch(`${API_BASE}/ambulance/demo/evaluate`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(vitals),
    })
    if (!response.ok) throw new Error(await errorMessage(response))
    return response.json()
  },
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

  setRoute: (transportId, session, route) =>
    authedFetch(`/transports/${transportId}/route`, session, {
      method: 'PUT', body: JSON.stringify(route),
    }),

  getRoute: (transportId, session) =>
    authedFetch(`/transports/${transportId}/route`, session),

  getEta: (transportId, session) =>
    authedFetch(`/transports/${transportId}/eta`, session),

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
