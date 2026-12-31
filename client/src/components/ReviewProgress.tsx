import { Check, Circle, CircleAlert, LoaderCircle } from 'lucide-react'
import type { Progress, RunStatus } from '../api'

const steps = [
  'Extract asset content',
  'Identify applicable policies',
  'Verify claims and product terms',
  'Check required disclosures',
  'Identify potentially misleading content',
  'Generate evidence-backed findings',
  'Prioritize findings and summarize',
]

const runLabels: Record<RunStatus, string> = {
  queued: 'Queued',
  running: 'Processing',
  succeeded: 'Checks complete',
  failed: 'Review failed',
}

export function ProgressMeter({ completed, total, status }: {
  completed: number; total: number; status: RunStatus | null
}) {
  const ratio = total > 0 ? Math.min(completed / total, 1) : 0
  const label = status ? runLabels[status] : 'No run'
  return (
    <div className="min-w-[104px] space-y-1.5">
      <div className="flex justify-between gap-2 text-xs font-semibold text-muted">
        <span>{label}</span>
        <span className="tabular-nums">{completed}/{total}</span>
      </div>
      <div role="progressbar" aria-label="Completed review checks" aria-valuenow={completed} aria-valuemin={0} aria-valuemax={total} className="h-1.5 overflow-hidden rounded-full bg-slate-100">
        <div className={`h-full rounded-full ${status === 'failed' ? 'bg-rose-600' : 'bg-brand-700'}`} style={{ width: `${ratio * 100}%` }} />
      </div>
    </div>
  )
}

export function StepList({ progress }: { progress: Pick<Progress, 'steps' | 'run'> }) {
  const byPosition = new Map(progress.steps.map((step) => [step.position, step]))
  return (
    <>
      {progress.run.error && <p className="mb-3 rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-800" role="status">{progress.run.error}</p>}
      <ol className="divide-y divide-line">
        {steps.map((title, index) => {
          const step = byPosition.get(index + 1)
          const status = step?.status
          const Icon = status === 'succeeded' ? Check : status === 'failed' ? CircleAlert : status === 'running' ? LoaderCircle : Circle
          return (
            <li key={title} className="flex items-start gap-2 py-2.5 text-sm">
              <Icon className={`mt-0.5 shrink-0 ${status === 'failed' ? 'text-rose-700' : status ? 'text-brand-700' : 'text-slate-400'}`} size={16} aria-hidden="true" />
              <span className="font-semibold">{title}</span>
              <span className="ml-auto shrink-0 text-xs text-muted">
                {status === 'succeeded' ? 'Complete' : status === 'failed' ? 'Failed' : status === 'running' ? 'Running' : 'Pending'}
              </span>
            </li>
          )
        })}
      </ol>
    </>
  )
}
