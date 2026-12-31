import { lazy, Suspense } from 'react'

const RouteMap = lazy(() => import('../RouteMap'))

export function AmbulanceMap({ route, latest, trip, now }) {
  const arrived = trip.status === 'arrived'
  const start = trip.started_at ? new Date(trip.started_at).getTime() : null
  const end = trip.ended_at ? new Date(trip.ended_at).getTime() : now
  const minutes = start == null ? null : Math.max(0, Math.floor((end - start) / 60000))
  return <section className="ambulance-map">
    <div className="panel ambulance-route-status">
      <h2>Simulated position and ETA</h2>
      {!route ? <p>No route configured.</p> : !latest?.lat && latest?.lat !== 0 ? <p>No GPS position yet.</p>
        : arrived ? <p>Arrived at destination.</p>
          : <p>{latest.remaining_m == null ? '--' : (latest.remaining_m / 1000).toFixed(2)} km remaining ·
            ETA {latest.eta_s == null ? '--' : new Date(now + latest.eta_s * 1000).toLocaleTimeString()} · Estimate</p>}
      <p>Speed: {latest?.speed_kmh ?? '--'} km/h · Journey: {minutes == null ? '--' : `${minutes} min`}</p>
      {route?.source === 'demo' && <p className="status-badge">Demo route · not road navigation</p>}
    </div>
    {route && <Suspense fallback={<p>Loading map…</p>}>
      <RouteMap route={route} reading={latest} editable={false} />
    </Suspense>}
  </section>
}
