import type { Channel, Outcome, Severity, Submission } from '../api'

export const channelNames: Record<Channel, string> = {
  email: 'Email',
  paid_social: 'Paid social',
  landing_page: 'Landing page',
  print: 'Print',
  other: 'Other',
}

export const outcomeNames: Record<Outcome, string> = {
  approved: 'Approved',
  changes_requested: 'Changes requested',
  escalated: 'Escalated',
}

export function submissionStatus(submission: Submission) {
  if (submission.outcome) return outcomeNames[submission.outcome]
  switch (submission.run_status) {
    case 'queued': return 'Queued'
    case 'running': return 'Processing'
    case 'failed': return 'Automation failed'
    case 'succeeded': return 'Needs review'
    default: return 'Submitted'
  }
}

const statusStyles: Record<string, string> = {
  Approved: 'bg-brand-50 text-brand-800',
  Escalated: 'bg-rose-50 text-rose-800',
  'Automation failed': 'bg-rose-50 text-rose-800',
  'Needs review': 'bg-amber-50 text-amber-900',
  'Changes requested': 'bg-amber-50 text-amber-900',
}

const severities = {
  high: ['High', 'bg-rose-50 text-rose-800'],
  medium: ['Medium', 'bg-amber-50 text-amber-900'],
  low: ['Low', 'bg-slate-100 text-slate-700'],
}

export function ReviewStatus({ submission }: { submission: Submission }) {
  const status = submissionStatus(submission)
  return (
    <span className={`pill whitespace-nowrap ${statusStyles[status] ?? 'bg-sky-50 text-sky-800'}`}>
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
