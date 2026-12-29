import { sensorCardHealth } from './SensorHealth'

const CARDS = [
  { key: 'temp', label: 'Temperature', unit: '°C' },
  { key: 'hum', label: 'Humidity', unit: '%' },
  { key: 'ax', label: 'Accel X', unit: 'g' },
  { key: 'ay', label: 'Accel Y', unit: 'g' },
  { key: 'az', label: 'Accel Z', unit: 'g' },
  { key: 'tilt', label: 'Tilt Angle', unit: '°' },
  { key: 'ldr', label: 'LDR', unit: 'ADC' },
  { key: 'lat', label: 'Latitude', unit: '°' },
  { key: 'lng', label: 'Longitude', unit: '°' },
]

const ALERT_SENSOR_KEYS = {
  temperature: ['temp'],
  acceleration: ['ax', 'ay', 'az'],
  tiltAngle: ['tilt'],
  boxStatus: ['ldr'],
}

export function SensorCards({ reading, sensorHealth, alerts = [] }) {
  return (
    <section className="sensor-panel">
      {CARDS.map((c) => {
        const health = sensorCardHealth(sensorHealth, c.key)
        const hasAlert = alerts.some((alert) => (ALERT_SENSOR_KEYS[alert.type] || []).includes(c.key))
        return (
          <div className={`sensor-card${hasAlert ? ' sensor-card-alert' : ''}`} key={c.key}>
            <span className="sensor-label">{c.label}</span>
            <span className="sensor-value">{health?.value ?? (reading ? reading[c.key] ?? '--' : '--')}</span>
            <span className="sensor-unit">{c.unit}</span>
            {health?.label && <small className="sensor-card-health">{health.label}</small>}
            {hasAlert && <small className="sensor-card-alert-tag">Alert active</small>}
          </div>
        )
      })}
    </section>
  )
}
