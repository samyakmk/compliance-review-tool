import type { RunStatus } from '../api'

export const stageNames = [
  'Extract asset content',
  'Identify applicable policies',
  'Verify claims and product terms',
  'Check required disclosures',
  'Identify potentially misleading content',
  'Generate evidence-backed findings',
  'Prioritize findings and summarize',
]

export const runLabels: Record<RunStatus, string> = {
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

export function SubmissionProgress({ completed, total, status, decided = false, linksOnly = false }: {
  completed: number; total: number; status: RunStatus | null; decided?: boolean; linksOnly?: boolean
}) {
  if (linksOnly) return <p className="text-sm text-muted" role="status">
    {decided ? 'The reviewer’s decision is recorded below.' : 'Your Google Drive links are ready for manual review.'}
  </p>
  const message = {
    queued: 'Automated checks are queued.',
    running: 'ClearPath is checking the uploaded files.',
    succeeded: decided ? 'Automated checks are complete.' : 'Automated checks are complete. Your submission is ready for compliance review.',
    failed: 'Your submission is saved and remains available to compliance.',
  }
  return (
    <div className="space-y-3">
      <ProgressMeter completed={completed} total={total} status={status} />
      <p className="text-sm leading-relaxed text-muted" role="status">{status ? message[status] : 'Your submission has been received.'}</p>
    </div>
  )
}
