import { ArrowUpRight, Check, FileCheck2, PencilLine } from 'lucide-react'
import { useRef, useState, type FormEvent } from 'react'
import { api, type Outcome, type SubmissionDetail } from '../../api'
import { RequestError } from '../RequestError'
import { outcomeNames } from '../ReviewStatus'
import { useSession } from '../Session'
import { formatTimestamp } from './reviewDetails'

const options = [
  { outcome: 'approved', label: 'Approve', icon: Check },
  { outcome: 'changes_requested', label: 'Request changes', icon: PencilLine },
  { outcome: 'escalated', label: 'Escalate', icon: ArrowUpRight },
] as const

export function DecisionRecord({ submission }: { submission: SubmissionDetail }) {
  if (!submission.outcome) return <p className="text-sm leading-relaxed text-muted">A reviewer decision is pending.</p>
  return (
    <div className="rounded-lg border border-line bg-canvas p-3.5">
      <p className="flex flex-wrap items-baseline gap-x-2 text-sm font-extrabold">
        {outcomeNames[submission.outcome]}
        {submission.decided_at && <time dateTime={submission.decided_at} className="text-xs font-semibold text-muted">{formatTimestamp(submission.decided_at)}</time>}
      </p>
      <p className="mt-1 whitespace-pre-wrap break-words text-sm leading-relaxed text-muted">{submission.decision_reason}</p>
    </div>
  )
}

export function ReviewerDecision({ submission, runId, attempt, refresh }: {
  submission: SubmissionDetail; runId: string | null; attempt?: number; refresh: () => void
}) {
  const { profileId } = useSession()
  const [outcome, setOutcome] = useState<Outcome | ''>('')
  const [reason, setReason] = useState('')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<unknown>()
  const inFlight = useRef(false)

  async function decide(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!profileId || inFlight.current || !outcome || !reason.trim()) return
    inFlight.current = true
    setSaving(true)
    setSaved(false)
    setError(undefined)
    try {
      await api(profileId, `/api/versions/${submission.version_id}/decisions`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ outcome, reason: reason.trim(), run_id: runId }),
      })
      setOutcome('')
      setReason('')
      setSaved(true)
    } catch (error) {
      setError(error)
    } finally {
      refresh()
      setSaving(false)
      inFlight.current = false
    }
  }

  return (
    <section id="review-decision" tabIndex={-1} className="panel scroll-mt-5" aria-labelledby="decision-heading">
      <header className="panel-header border-b border-line">
        <span className="panel-icon"><FileCheck2 size={18} aria-hidden="true" /></span>
        <div>
          <h2 id="decision-heading" className="panel-title">Reviewer decision</h2>
          <p className="mt-0.5 text-xs text-muted">Applies to version {submission.version_number}{attempt ? ` · Cites attempt ${attempt}` : ''}</p>
        </div>
      </header>
      <div className="space-y-4 p-4 sm:p-5">
        {submission.outcome && <DecisionRecord submission={submission} />}
        <form className="space-y-4" onSubmit={(event) => void decide(event)}>
          <fieldset disabled={saving} className="min-w-0">
            <legend className="mb-2 text-sm font-extrabold">Decision</legend>
            <div className="grid gap-2 sm:grid-cols-3">
              {options.map(({ outcome: value, label, icon: Icon }) => (
                <label key={value} className="decision-option">
                  <input className="peer sr-only" type="radio" name="outcome" value={value} checked={outcome === value} required
                    onChange={() => { setOutcome(value); setSaved(false) }} />
                  <span>
                    <Icon size={15} className="shrink-0" aria-hidden="true" /> {label}
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
          <label className="field-label">
            Rationale
            <textarea className="field min-h-[90px] resize-y" value={reason} maxLength={4000} required disabled={saving}
              onChange={(event) => { setReason(event.target.value); setSaved(false) }} placeholder="Explain the decision for this version." aria-describedby="rationale-help" />
          </label>
          <p id="rationale-help" className="text-xs text-muted">The submitting organization can read this rationale.</p>
          {error !== undefined && <RequestError error={error} />}
          <div className="flex flex-wrap items-center gap-3">
            <button type="submit" className="button button-primary" disabled={saving || !outcome || !reason.trim()}>
              {saving ? 'Saving…' : 'Record decision'}
            </button>
            {saved && <p className="text-sm font-bold text-brand-800" role="status">Decision recorded.</p>}
          </div>
        </form>
      </div>
    </section>
  )
}
