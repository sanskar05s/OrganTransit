const GROUPS = [
  { key: 'temp_hum', label: 'Temperature / humidity', warning: 'Temperature/humidity sensor' },
  { key: 'motion', label: 'Motion', warning: 'Motion sensor' },
  { key: 'gps', label: 'GPS', warning: 'GPS sensor' },
  { key: 'lid', label: 'Lid sensor', warning: 'Lid sensor' },
]

const STATE_LABELS = { ok: 'OK', stale: 'No data', fault: 'Fault', unknown: 'Unknown' }

function localTime(value) {
  if (!value) return ''
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleString()
}

export function SensorHealthPanel({ sensorHealth, ended = false }) {
  return (
    <section className="panel sensor-health-panel" aria-label="Sensor status">
      <div className="panel-header">
        <h2>Sensor status</h2>
        {ended && <span className="sensor-health-last-known">Last known state</span>}
      </div>
      <div className="sensor-health-list">
        {GROUPS.map((group) => {
          const health = sensorHealth?.[group.key] || { state: 'unknown' }
          const state = STATE_LABELS[health.state] ? health.state : 'unknown'
          const since = localTime(health.since)
          return (
            <div className="sensor-health-row" key={group.key}>
              <span>{group.label}</span>
              <span className={`sensor-health-chip sensor-health-${state}`}>{STATE_LABELS[state]}</span>
              {(state === 'stale' || state === 'fault') && since && (
                <span className="sensor-health-since">since {since}</span>
              )}
            </div>
          )
        })}
      </div>
      {GROUPS.map((group) => {
        const health = sensorHealth?.[group.key]
        if (!health || !['stale', 'fault'].includes(health.state)) return null
        const since = localTime(health.since)
        const message = health.state === 'stale' ? 'not reporting' : 'reported a fault'
        return (
          <div className="device-warning sensor-health-warning" role="status" key={group.key}>
            {group.warning} {message}{since ? ` since ${since}` : ''}.
          </div>
        )
      })}
    </section>
  )
}

export function sensorCardHealth(sensorHealth, field) {
  const group = ({ temp: 'temp_hum', hum: 'temp_hum', ax: 'motion', ay: 'motion', az: 'motion', tilt: 'motion', lat: 'gps', lng: 'gps', ldr: 'lid' })[field]
  const state = sensorHealth?.[group]?.state
  if (state === 'stale') return { value: '--', label: 'no data' }
  if (state === 'fault') return { value: '--', label: 'fault' }
  return null
}
