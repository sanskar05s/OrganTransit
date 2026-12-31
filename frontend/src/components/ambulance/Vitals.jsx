const TILES = [
  ['hr', 'Heart rate', 'bpm', 'pulse'], ['spo2', 'SpO₂', '%', 'spo2'],
  ['bp', 'Blood pressure', 'mmHg', 'sbp'], ['rr', 'Respiratory rate', '/min', 'rr'],
  ['temp_c', 'Temperature', '°C', 'temp'], ['consciousness', 'Consciousness', '', 'consciousness'],
  ['on_oxygen', 'Oxygen', '', 'air_or_o2'], ['rhythm', 'Rhythm', '', null],
]

function valueOf(reading, key) {
  if (!reading) return null
  if (key === 'bp') return reading.sbp == null || reading.dbp == null ? null : `${reading.sbp}/${reading.dbp}`
  if (key === 'on_oxygen') return reading.on_oxygen == null ? null : reading.on_oxygen ? 'O₂' : 'Air'
  return reading[key]
}

export function Vitals({ reading }) {
  return <section className="panel ambulance-vitals"><h2>Simulated current vitals</h2>
    <div className="vital-tile-grid">{TILES.map(([key, title, unit, scoreKey]) => {
      const value = valueOf(reading, key)
      const points = scoreKey ? reading?.parts?.[scoreKey] : null
      return <div className={`vital-tile score-${points ?? 'none'}`} key={key}
        aria-label={`${title}: ${value ?? 'no data'} ${unit}${points == null ? '' : `, NEWS2 plus ${points}`}`}>
        <span>{title}</span><strong>{value ?? '--'} <small>{value == null ? '' : unit}</small></strong>
        <small>{points == null ? 'No NEWS2 sub-score' : `NEWS2 +${points}`}</small>
      </div>
    })}</div>
    <p className={`news2-total level-${reading?.level || 'unknown'}`}>
      NEWS2 {reading?.news2 ?? '--'} · {reading?.level?.replace('_', ' ') || 'no data'}
      {reading?.news2_complete === false && ' · incomplete'}
    </p>
  </section>
}
