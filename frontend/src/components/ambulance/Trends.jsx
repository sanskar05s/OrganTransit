import { useMemo } from 'react'
import { Line } from 'react-chartjs-2'
import { Chart as ChartJS, CategoryScale, LinearScale, PointElement, LineElement, Tooltip, Legend } from 'chart.js'

ChartJS.register(CategoryScale, LinearScale, PointElement, LineElement, Tooltip, Legend)

const SERIES = [
  ['hr', 'HR', '#00c3ff'], ['spo2', 'SpO₂', '#00e676'], ['sbp', 'SBP', '#ffba4a'],
  ['rr', 'RR', '#ef78d8'], ['temp_c', 'Temperature', '#ff3d5a'],
]

export function Trends({ readings, interventions, historical = false }) {
  const data = useMemo(() => ({
    labels: readings.map((row) => new Date(row.ts).toLocaleTimeString()),
    datasets: SERIES.map(([key, label, color]) => ({ label, borderColor: color, data: readings.map((row) => row[key]),
      tension: 0.2, pointRadius: 1, spanGaps: false })),
  }), [readings])
  const markers = useMemo(() => ({
    id: 'interventions',
    afterDraw(chart) {
      const times = readings.map((row) => new Date(row.ts).getTime())
      interventions.forEach((item) => {
        const target = new Date(item.ts).getTime()
        const index = times.findIndex((time) => time >= target)
        if (index < 0 || target < times[0]) return
        const x = chart.scales.x.getPixelForValue(index)
        chart.ctx.save()
        chart.ctx.strokeStyle = '#ffffff'
        chart.ctx.setLineDash([4, 4])
        chart.ctx.beginPath()
        chart.ctx.moveTo(x, chart.chartArea.top)
        chart.ctx.lineTo(x, chart.chartArea.bottom)
        chart.ctx.stroke()
        chart.ctx.restore()
      })
    },
  }), [readings, interventions])
  return <section className="panel ambulance-trends"><h2>Trends · {historical ? 'final 15 minutes' : 'last 15 minutes'}</h2>
    {readings.length ? <div className="ambulance-chart"><Line data={data} plugins={[markers]}
      options={{ responsive: true, maintainAspectRatio: false, animation: false,
        scales: { x: { ticks: { maxTicksLimit: 8 } } } }} /></div> : <p>No readings yet.</p>}
    {readings.length > 1 && <div className="vitals-delta">{SERIES.map(([key, label]) => {
      const first = readings.find((row) => row[key] != null)?.[key]
      const last = readings.findLast((row) => row[key] != null)?.[key]
      return <span key={key}>{label}: {first ?? '--'} → {last ?? '--'}{first != null && last != null ? ` (${(last - first).toFixed(1)})` : ''}</span>
    })}</div>}
  </section>
}
