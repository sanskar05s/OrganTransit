// Synthetic illustration only; these waves are not diagnostic signals.
const gaussian = (x, center, width) => Math.exp(-(((x - center) / width) ** 2))
const fract = (value) => value - Math.floor(value)

export function ecgSample(rhythm, hr, seconds, seed = 1) {
  if (!Number.isFinite(hr) || hr <= 0) return 0
  const period = 60 / hr
  if (rhythm === 'vtach') return 0.8 * Math.sin(seconds * Math.PI * 2 / period)
  const beat = Math.floor(seconds / period)
  const wobble = rhythm === 'afib' ? (fract(Math.sin(beat * 12.989 + seed) * 43758.5) - 0.5) * 0.35 : 0
  const phase = fract(seconds / period + wobble)
  const p = rhythm === 'afib' ? 0 : 0.12 * gaussian(phase, 0.18, 0.06)
  return p - 0.16 * gaussian(phase, 0.36, 0.014)
    + 1.0 * gaussian(phase, 0.40, 0.012)
    - 0.24 * gaussian(phase, 0.44, 0.016)
    + 0.28 * gaussian(phase, 0.68, 0.11)
}
