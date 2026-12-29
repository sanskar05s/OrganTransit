import { sensorCardHealth } from './SensorHealth'
import { SHOCK_LIMIT_G, TEMP_GAUGE_RANGE, TEMP_MODES, TILT_LIMIT_DEG } from '../constants/temperatureModes'

const ARC_START = 180
const ARC_SWEEP = 180
const CENTER = { x: 60, y: 64 }
const RADIUS = 48

export function formatGaugeValue(value, digits = 1) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return '--'
  return Number(value).toFixed(digits)
}

export function gaugeAngle(value, min, max) {
  const fraction = Math.max(0, Math.min(1, (value - min) / (max - min)))
  return ARC_START + fraction * ARC_SWEEP
}

function pointAt(angle, radius = RADIUS) {
  const radians = angle * Math.PI / 180
  return { x: CENTER.x + radius * Math.cos(radians), y: CENTER.y + radius * Math.sin(radians) }
}

function arcPath(start, end, radius = RADIUS) {
  if (end <= start) return ''
  const first = pointAt(start, radius)
  const last = pointAt(end, radius)
  const largeArc = end - start > 180 ? 1 : 0
  return `M ${first.x} ${first.y} A ${radius} ${radius} 0 ${largeArc} 1 ${last.x} ${last.y}`
}

function safeArc(safeBand, min, max) {
  if (!safeBand) return null
  const [safeMin, safeMax] = safeBand
  return [gaugeAngle(safeMin, min, max), gaugeAngle(safeMax, min, max)]
}

function ArcGauge({ label, value, unit, min, max, safeBand, threshold, decimals = 1, alert = false }) {
  const valid = value !== null && value !== undefined && Number.isFinite(Number(value))
  const inSafeBand = valid && safeBand && value >= safeBand[0] && value <= safeBand[1]
  const valueColor = alert || (safeBand && !inSafeBand) ? 'var(--red)' : 'var(--teal)'
  const formatted = formatGaugeValue(value, decimals)
  const needle = valid ? pointAt(gaugeAngle(value, min, max), 37) : null
  const thresholdPoint = threshold === undefined ? null : pointAt(gaugeAngle(threshold, min, max))
  const safe = safeArc(safeBand, min, max)
  return (
    <div className={`gauge-card${alert ? ' gauge-alert' : ''}`}>
      <svg className="arc-gauge" viewBox="0 0 120 92" role="img" aria-label={`${label}: ${formatted} ${unit}`}>
        <path className="gauge-track" d={arcPath(ARC_START, ARC_START + ARC_SWEEP)} />
        {safe && <path className="gauge-safe-band" d={arcPath(safe[0], safe[1])} />}
        {valid && <path className="gauge-progress" style={{ stroke: valueColor }} d={arcPath(ARC_START, gaugeAngle(value, min, max))} />}
        {thresholdPoint && <line className="gauge-threshold" x1={thresholdPoint.x * 0.91 + CENTER.x * 0.09} y1={thresholdPoint.y * 0.91 + CENTER.y * 0.09} x2={thresholdPoint.x * 1.08 - CENTER.x * 0.08} y2={thresholdPoint.y * 1.08 - CENTER.y * 0.08} />}
        {needle && <line className="gauge-needle" x1={CENTER.x} y1={CENTER.y} x2={needle.x} y2={needle.y} />}
        {needle && <circle className="gauge-hub" cx={CENTER.x} cy={CENTER.y} r="3.5" />}
        <text className="gauge-reading" x="60" y="84" textAnchor="middle">{formatted} {unit}</text>
      </svg>
      <div className="gauge-label">{label}</div>
      {threshold !== undefined && <small className="gauge-threshold-label">Limit {threshold} {unit}</small>}
      {alert && <small className="gauge-alert-tag">Alert active</small>}
    </div>
  )
}

export function SensorGauges({ reading, sensorHealth, tempMode, alerts = [] }) {
  const mode = TEMP_MODES.find((item) => item.value === tempMode) || TEMP_MODES[0]
  const temp = sensorCardHealth(sensorHealth, 'temp') ? null : reading?.temp ?? null
  const hum = sensorCardHealth(sensorHealth, 'hum') ? null : reading?.hum ?? null
  const tilt = sensorCardHealth(sensorHealth, 'tilt') ? null : reading?.tilt ?? null
  const acceleration = ['ax', 'ay', 'az'].every((key) => reading?.[key] !== null && reading?.[key] !== undefined)
    ? Math.hypot(reading.ax, reading.ay, reading.az)
    : null
  return (
    <section className="panel sensor-gauges-panel" aria-label="Live sensor gauges">
      <h2>Live gauges</h2>
      <div className="sensor-gauges-grid">
        <ArcGauge label="Temperature" value={temp} unit="°C" min={TEMP_GAUGE_RANGE[0]} max={TEMP_GAUGE_RANGE[1]} safeBand={mode.bounds} alert={alerts.some((item) => item.type === 'temperature')} />
        <ArcGauge label="Humidity" value={hum} unit="%" min={0} max={100} decimals={0} />
        <ArcGauge label="Tilt" value={tilt} unit="°" min={0} max={90} safeBand={[0, TILT_LIMIT_DEG]} threshold={TILT_LIMIT_DEG} alert={alerts.some((item) => item.type === 'tiltAngle')} />
        <ArcGauge label="Shock" value={acceleration} unit="g" min={0} max={3} threshold={SHOCK_LIMIT_G} decimals={2} alert={alerts.some((item) => item.type === 'acceleration')} />
      </div>
    </section>
  )
}
