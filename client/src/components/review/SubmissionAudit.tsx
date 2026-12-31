import type { AuditEntry, Outcome } from '../../api'
import { useResource } from '../../useResource'
import { RequestError } from '../RequestError'
import { outcomeNames } from '../ReviewStatus'
import { useSession } from '../Session'
import { fieldName } from './reviewDetails'

const timestamp = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'medium' })

function actionLabel({ action, details }: AuditEntry) {
  switch (action) {
    case 'version_submitted': return 'Version submitted'
    case 'reviewer_assigned': return 'Reviewer assigned'
    case 'review_queued': return details.retry_of_run_id ? 'Automatic retry queued'
      : typeof details.attempt === 'number' && details.attempt > 1 ? 'Rerun queued' : 'Automated review queued'
    case 'review_started': return 'Automated review started'
    case 'review_finished': return details.status === 'failed' ? 'Automated review failed' : 'Automated review completed'
    case 'decision_recorded': return outcomeNames[details.outcome as Outcome] ?? 'Decision recorded'
    case 'finding_overridden': return details.disposition === 'dismissed' ? 'Finding dismissed' : 'Finding reinstated'
    case 'review_adjusted': return 'Reviewer assessment recorded'
    default: return fieldName(action)
  }
}

export function SubmissionAudit({ submissionId, revision }: { submissionId: string; revision: number }) {
  const { credential } = useSession()
  const path = `/api/submissions/${submissionId}/audit`
  const { data, error, refresh } = useResource<AuditEntry[]>(credential, path, 3500, revision)

  return (
    <section className="panel mb-5" aria-labelledby="audit-heading">
      <header className="panel-header border-b border-line">
        <h2 id="audit-heading" className="panel-title">Audit trail</h2>
      </header>
      {error !== undefined && <div className="p-4"><RequestError error={error} retry={refresh} /></div>}
      {!data && error === undefined && <p role="status" className="p-4 text-sm text-muted">Loading audit events…</p>}
      {data?.length === 0 && <p className="p-4 text-sm text-muted">No audit events for this submission.</p>}
      {!!data?.length && (
        <ol className="max-h-[30rem] divide-y divide-line overflow-y-auto" aria-label="Audit events, oldest first">
          {data.map((entry) => (
            <li key={entry.id} className="grid gap-1 px-4 py-3 sm:grid-cols-[11rem_minmax(0,1fr)] sm:gap-3 sm:px-5">
              <time dateTime={entry.created_at} className="text-xs font-semibold text-muted">{timestamp.format(new Date(entry.created_at))}</time>
              <div className="min-w-0">
                <p className="text-sm font-extrabold">{actionLabel(entry)}</p>
                <p className="mt-0.5 break-words text-xs font-semibold text-muted">
                  {entry.actor_name ?? (entry.actor_id ? 'Account unavailable' : 'Automated review worker')} · Version {entry.version_number}
                  {typeof entry.details.attempt === 'number' && ` · Attempt ${entry.details.attempt}`}
                </p>
                {typeof entry.details.finding_title === 'string' &&
                  <p className="mt-1 break-words text-xs font-bold text-muted">{entry.details.finding_title}</p>}
                {entry.action === 'review_adjusted' && typeof entry.details.title === 'string' &&
                  <p className="mt-1 break-words text-xs font-bold text-muted">{entry.details.title}</p>}
                {entry.action === 'reviewer_assigned' && typeof entry.details.reviewer_name === 'string' &&
                  <p className="mt-1 break-words text-sm">Assigned to {entry.details.reviewer_name}</p>}
                {typeof entry.details.reason === 'string' && (
                  <p className="mt-1 whitespace-pre-wrap break-words text-sm">{entry.details.reason}</p>
                )}
              </div>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
