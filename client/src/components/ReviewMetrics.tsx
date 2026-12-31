import { BarChart3, ChevronDown } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import type { ReviewMetrics as Metrics, Throughput } from '../api'
import { useResource } from '../useResource'
import { RequestError } from './RequestError'
import { useSession } from './Session'

function duration(seconds: number | null) {
  if (seconds === null) return '—'
  if (seconds < 1) return '<1 s'
  if (seconds < 60) return `${seconds.toFixed(1)} s`
  if (seconds < 3600) return `${Math.round(seconds / 60)} min`
  return `${(seconds / 3600).toFixed(1)} h`
}

function count(value: number, noun: string) {
  return `${value} ${noun}${value === 1 ? '' : 's'}`
}

function Metric({ label, value, detail }: { label: string; value: ReactNode; detail: string }) {
  return (
    <div className="min-w-0 rounded-lg bg-canvas px-4 py-3">
      <dt className="text-xs font-bold text-muted">{label}</dt>
      <dd className="mt-1 text-xl font-extrabold tabular-nums">{value}</dd>
      <dd className="mt-1 text-xs leading-5 text-muted">{detail}</dd>
    </div>
  )
}

function Cohort({ title, data, demo = false }: { title: string; data: Throughput; demo?: boolean }) {
  const actions = data.decisions + data.overrides + data.assignments + data.reruns
  const actionSummary = [
    count(data.decisions, 'decision'), count(data.overrides, 'override'),
    count(data.assignments, 'assignment'), count(data.reruns, 'rerun'),
  ].join(' · ')
  return (
    <section className="space-y-2.5">
      <h3 className="text-sm font-extrabold">{title}</h3>
      <dl className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
        <Metric label="Recorded approvals" value={`${data.approvals} of ${data.submissions}`}
          detail={`${count(data.decided_versions, 'version')} with a decision`} />
        <Metric label="Revisions" value={data.revisions}
          detail={`Across ${count(data.revised_submissions, 'submission')}`} />
        <Metric label="Reviewer actions" value={actions}
          detail={actionSummary} />
        <Metric label="Successful attempts" value={`${data.successful_attempts} of ${data.attempts}`}
          detail={`${count(data.screened_versions, 'version')} screened · ${count(data.failed_attempts, 'failed attempt')}`} />
        {demo && data.demo_captures > 0 && <Metric label="Median captured OpenAI review"
          value={duration(data.median_demo_capture_seconds)}
          detail={`${count(data.demo_captures, 'live evaluation')} of the fictional assets before seeding`} />}
        {(!demo || data.worker_timed_attempts > 0) && <Metric label="Median worker runtime"
          value={duration(data.median_automation_seconds)}
          detail={count(data.worker_timed_attempts, 'successful, timed attempt')} />}
        {!demo && <>
          <Metric label="Median to first decision" value={duration(data.median_first_decision_seconds)}
            detail="Elapsed from each decided version's upload" />
          <Metric label="Median to approval" value={duration(data.median_approval_seconds)}
            detail="Elapsed from initial submission to current approval" />
        </>}
        {data.assisted_samples > 0 && <Metric label="Median active time · Assisted"
          value={duration(data.median_assisted_handling_seconds)} detail={count(data.assisted_samples, 'timed decision')} />}
        {data.manual_samples > 0 && <Metric label="Median active time · Manual"
          value={duration(data.median_manual_handling_seconds)} detail={count(data.manual_samples, 'timed decision')} />}
      </dl>
    </section>
  )
}

export function ReviewMetrics() {
  const [open, setOpen] = useState(false)
  const { credential } = useSession()
  const { data, error, refresh } = useResource<Metrics>(
    credential, open ? '/api/reviews/metrics' : null, 15000,
  )
  const screened = data ? data.recorded.screened_versions + data.demo.screened_versions : 0
  const estimatedMinutes = data ? data.manual_minutes_per_version * screened : 0

  return (
    <details className="panel group mb-5" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary className="panel-header cursor-pointer list-none [&::-webkit-details-marker]:hidden">
        <span className="panel-icon"><BarChart3 size={18} aria-hidden="true" /></span>
        <h2 className="panel-title flex-1">Operational metrics</h2>
        <ChevronDown size={17} aria-hidden="true" className="text-muted group-open:rotate-180" />
      </summary>
      {open && <div className="space-y-5 border-t border-line p-4 sm:p-5">
        {error !== undefined && <RequestError error={error} retry={refresh} />}
        {!data && error === undefined && <p className="text-sm text-muted" role="status">Loading metrics…</p>}
        {data && <>
          <p className="text-xs leading-5 text-muted">
            All submissions and versions in the database. Approval counts use each submission’s latest version.
          </p>
          {data.recorded.submissions > 0
            ? <Cohort title="Recorded workflow" data={data.recorded} />
            : <p className="text-sm text-muted">New submissions will populate recorded workflow metrics.</p>}
          {data.demo.submissions > 0 && <Cohort title="Fictional demonstration history" data={data.demo} demo />}
          <aside className="rounded-lg border border-line px-4 py-3 text-xs leading-5 text-muted">
            <h3 className="mb-1 font-extrabold text-ink">Illustrative manual-review baseline</h3>
            <p>
              At an assumed {data.manual_minutes_per_version} minutes of manual screening per version,
              screening {count(screened, 'version')} would take{' '}
              {estimatedMinutes === 0 ? '0 min' : duration(estimatedMinutes * 60)}.
              Timed decisions reflect the active time reviewers recorded in the workspace.
            </p>
          </aside>
        </>}
      </div>}
    </details>
  )
}
