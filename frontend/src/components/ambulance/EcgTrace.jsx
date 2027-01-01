import { useEffect, useRef } from 'react'
import { ecgSample } from './ecg'

export function EcgTrace({ rhythm, hr, signal, status }) {
  const ref = useRef(null)
  useEffect(() => {
    const canvas = ref.current
    const ctx = canvas.getContext('2d')
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)')
    let frame = null
    function draw() {
      const width = canvas.width, height = canvas.height
      ctx.clearRect(0, 0, width, height)
      ctx.strokeStyle = '#00e676'
      ctx.lineWidth = 2
      ctx.beginPath()
      const offset = reduced.matches ? 0 : performance.now() / 1000
      for (let x = 0; x < width; x++) {
        const sample = signal ? ecgSample(rhythm, hr, offset + x / 115) : 0
        const y = height / 2 - sample * height * 0.32
        if (x === 0) ctx.moveTo(x, y)
        else ctx.lineTo(x, y)
      }
      ctx.stroke()
      if (signal && !reduced.matches && !document.hidden) frame = requestAnimationFrame(draw)
    }
    function update() {
      if (frame) cancelAnimationFrame(frame)
      frame = null
      draw()
    }
    document.addEventListener('visibilitychange', update)
    reduced.addEventListener('change', update)
    update()
    return () => {
      if (frame) cancelAnimationFrame(frame)
      document.removeEventListener('visibilitychange', update)
      reduced.removeEventListener('change', update)
    }
  }, [rhythm, hr, signal])
  return <section className="panel ecg-panel"><h2>Simulated ECG · non-diagnostic</h2>
    <canvas ref={ref} width={720} height={150} role="img" aria-label={signal ? `Synthetic ECG pattern: ${rhythm || 'unknown'}` : status === 'completed' || status === 'aborted' ? 'Live monitoring ended' : status === 'paused' ? 'Monitoring paused' : 'No signal'} />
    {!signal && <p>{status === 'completed' || status === 'aborted' ? 'Monitoring ended. Last recorded rhythm is shown in the vital tiles.' : status === 'paused' ? 'Monitoring paused.' : 'No signal'}</p>}
  </section>
}
