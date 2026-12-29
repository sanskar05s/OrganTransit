// Mirrors backend/rules.py MODE_THRESHOLDS. Keep both mode selectors and
// the temperature gauge band on this single frontend source of truth.
export const TEMP_MODES = [
  { value: 'cold', label: 'Cold Storage', range: '2°C – 8°C', bounds: [2, 8] },
  { value: 'perfusion', label: 'Perfusion', range: '20°C – 37°C', bounds: [20, 37] },
  { value: 'demo', label: 'Demo', range: '25°C – 30°C', bounds: [25, 30] },
]

export const TEMP_GAUGE_RANGE = [-10, 45]
export const SHOCK_LIMIT_G = 1.5
export const TILT_LIMIT_DEG = 45
