import type { Channel, Outcome, Severity, Submission } from '../api'

export const channelNames: Record<Channel, string> = {
  email: 'Email',
  paid_social: 'Paid social',
  landing_page: 'Landing page',
  print: 'Print',
  other: 'Other',
}

export const outcomeNames = {
  approved: 'Approved',
  changes_requested: 'Changes requested',
  escalated: 'Escalated',
} as const satisfies Record<Outcome, string>

export function submissionStatus(submission: Submission) {
  if (submission.approval_needs_review || (submission.catalog_stale && !submission.outcome)) {
    return 'Recheck required'
  }
  if (submission.outcome) return outcomeNames[submission.outcome]
  if (submission.google_drive_only) return 'Needs manual review'
  switch (submission.run_status) {
    case 'queued': return 'Queued'
    case 'running': return 'Processing'
    case 'failed': return 'Automation failed'
    case 'succeeded': return submission.needs_verification ? 'Needs verification' : 'Needs review'
    default: return 'Submitted'
  }
}

export const submissionStatusStyles = {
  'Needs review': 'bg-indigo-50 text-indigo-800',
  'Needs manual review': 'bg-teal-200 text-teal-950',
  'Needs verification': 'bg-purple-200 text-purple-950',
  'Recheck required': 'bg-orange-200 text-orange-950',
  Escalated: 'bg-fuchsia-200 text-fuchsia-950',
  'Automation failed': 'bg-red-100 text-red-900',
  Processing: 'bg-cyan-200 text-cyan-950',
  Queued: 'bg-slate-200 text-slate-800',
  Submitted: 'bg-blue-100 text-blue-900',
  'Changes requested': 'bg-amber-50 text-amber-900',
  Approved: 'bg-brand-50 text-brand-800',
} satisfies Record<ReturnType<typeof submissionStatus>, string>

const severities = {
  high: ['High', 'bg-rose-50 text-rose-800'],
  medium: ['Medium', 'bg-amber-50 text-amber-900'],
  low: ['Low', 'bg-slate-100 text-slate-700'],
}

export function ReviewStatus({ submission }: { submission: Submission }) {
  const status = submissionStatus(submission)
  return (
    <span className={`pill whitespace-nowrap ${submissionStatusStyles[status]}`}>
      <span className="size-1.5 rounded-full bg-current" aria-hidden="true" />{status}
    </span>
  )
}

export function SeverityBadge({ severity }: { severity: Severity }) {
  const [label, style] = severities[severity]
  return <span className={`pill ${style}`}>{label}</span>
}

export function formatDate(date: string) {
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeZone: 'UTC' }).format(new Date(date))
}

export function formatSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}
