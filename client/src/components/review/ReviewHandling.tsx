import { useEffect, useState } from 'react'
import type { ReviewMode } from '../../api'

export function ReviewHandling({ mode, seconds, onMode, onMeasure }: {
  mode: ReviewMode
  seconds: number | null
  onMode: (mode: ReviewMode) => void
  onMeasure: (seconds: number | null) => void
}) {
  const [started, setStarted] = useState<number>()
  const [elapsed, setElapsed] = useState(0)
  useEffect(() => {
    if (started === undefined) return
    const update = () => setElapsed((performance.now() - started) / 1000)
    const pauseWhenHidden = () => {
      if (document.hidden) {
        onMeasure(Math.min(14400, Math.max(1, Math.round((seconds ?? 0) + (performance.now() - started) / 1000))))
        setStarted(undefined)
        setElapsed(0)
      }
    }
    const interval = window.setInterval(update, 250)
    document.addEventListener('visibilitychange', pauseWhenHidden)
    return () => {
      window.clearInterval(interval)
      document.removeEventListener('visibilitychange', pauseWhenHidden)
    }
  }, [onMeasure, seconds, started])

  const running = started !== undefined
  const displayed = Math.floor((seconds ?? 0) + elapsed)
  return <details className="panel px-4 py-3">
    <summary className="cursor-pointer text-sm font-extrabold">Time a screening session (optional)</summary>
    <div className="mt-3 space-y-3">
      <label className="field-label">Screening mode
        <select className="field" value={mode} disabled={running || seconds !== null}
          onChange={(event) => onMode(event.target.value as ReviewMode)}>
          <option value="assisted">Assisted screening</option>
          <option value="manual">Manual screening</option>
        </select>
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-extrabold tabular-nums">{Math.floor(displayed / 60)}:{String(displayed % 60).padStart(2, '0')}</span>
        <button type="button" className="button button-compact" onClick={() => {
          if (started !== undefined) {
            onMeasure(Math.min(14400, Math.max(1, Math.round((seconds ?? 0) + (performance.now() - started) / 1000))))
            setStarted(undefined)
            setElapsed(0)
          } else {
            setStarted(performance.now())
          }
        }}>{running ? 'Pause and keep time' : seconds === null ? 'Start timer' : 'Resume timer'}</button>
        {(running || seconds !== null) && <button type="button" className="button button-compact" onClick={() => {
          setStarted(undefined)
          setElapsed(0)
          onMeasure(null)
        }}>Reset</button>}
      </div>
      <p className="text-xs text-muted">Pause when you finish screening. Paused time is saved with your decision.</p>
    </div>
  </details>
}
