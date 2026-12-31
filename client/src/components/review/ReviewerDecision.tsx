import { ArrowUpRight, Check, FileCheck2, PencilLine } from 'lucide-react'
import { useRef, useState, type FormEvent } from 'react'
import { api, type Execution, type Outcome, type ReviewMode, type SubmissionDetail } from '../../api'
import { useResource } from '../../useResource'
import { RequestError } from '../RequestError'
import { outcomeNames } from '../ReviewStatus'
import { useSession } from '../Session'
import { draftChangeRequest, formatTimestamp } from './reviewDetails'

const options = [
  { outcome: 'approved', label: 'Approve', icon: Check },
  { outcome: 'changes_requested', label: 'Request changes', icon: PencilLine },
  { outcome: 'escalated', label: 'Escalate', icon: ArrowUpRight },
] as const

export function DecisionRecord({ submission, onInspect }: {
  submission: SubmissionDetail
  onInspect?: () => void
}) {
  if (!submission.outcome) return <p className="text-sm leading-relaxed text-muted">A reviewer decision is pending.</p>
  return (
    <div className="rounded-lg border border-line bg-canvas p-3.5">
      <p className="flex flex-wrap items-baseline gap-x-2 text-sm font-extrabold">
        {submission.approval_needs_review && submission.outcome === 'approved'
          ? 'Previous approval · recheck required' : outcomeNames[submission.outcome]}
        {submission.decided_at && <time dateTime={submission.decided_at} className="text-xs font-semibold text-muted">{formatTimestamp(submission.decided_at)}</time>}
      </p>
      <p className="mt-1 whitespace-pre-wrap break-words text-sm leading-relaxed text-muted">{submission.decision_reason}</p>
      {onInspect && <button type="button" className="mt-2 text-left text-sm font-bold text-brand-800 underline underline-offset-2"
        onClick={onInspect}>Inspect the cited attempt</button>}
    </div>
  )
}

export function ReviewerDecision({ submission, runId, attempt, refresh, canDecide, waitingForAttempt,
  approvalBlock, onInspectApproval, onInspectDecision, execution, reviewStateId, mode,
  handlingSeconds, onMeasuredDecision }: {
  submission: SubmissionDetail; runId: string | null; attempt?: number; refresh: () => void
  canDecide: boolean; waitingForAttempt: boolean; approvalBlock?: string
  onInspectApproval?: () => void
  onInspectDecision?: () => void
  execution?: Execution
  reviewStateId?: string | null
  mode: ReviewMode
  handlingSeconds: number | null
  onMeasuredDecision: () => void
}) {
  const { credential } = useSession()
  const [outcome, setOutcome] = useState<Outcome | ''>('')
  const [reason, setReason] = useState('')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<unknown>()
  const inFlight = useRef(false)
  const request = useRef<{ body: string; key: string } | undefined>(undefined)
  const [expectedDecision, setExpectedDecision] = useState<string | null>()
  const [expectedReview, setExpectedReview] = useState<{ runId: string | null; stateId?: string | null }>()
  const [handoff, setHandoff] = useState<{ id: string; previous: string | null }>()
  const reviewers = useResource<{ id: string; display_name: string }[]>(credential,
    outcome === 'escalated' ? '/api/reviewers' : null)
  const currentAssignee = submission.reviewer_id
  const stale = expectedDecision !== undefined && expectedDecision !== submission.decision_id
  const staleReview = outcome === 'approved' && expectedReview !== undefined &&
    (expectedReview.runId !== runId || expectedReview.stateId !== reviewStateId)
  const staleAssignment = outcome === 'escalated' && !!handoff && handoff.previous !== currentAssignee
  const blockedApproval = outcome === 'approved' && !!approvalBlock
  const feedback = outcome === 'changes_requested' && execution && !submission.catalog_stale
    ? draftChangeRequest(execution) : ''

  function editDraft() {
    if (expectedDecision === undefined) setExpectedDecision(submission.decision_id)
    if (expectedReview === undefined && runId) setExpectedReview({ runId, stateId: reviewStateId })
    setSaved(false)
  }

  async function decide(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!credential || inFlight.current || !canDecide || waitingForAttempt || stale || staleReview ||
      staleAssignment || blockedApproval || !outcome || !reason.trim()) return
    const body = JSON.stringify({
      outcome, reason: reason.trim(), run_id: runId,
      expected_decision_id: expectedDecision ?? submission.decision_id,
      ...(outcome === 'approved' && reviewStateId !== undefined ? {
        expected_review_state_id: expectedReview?.stateId ?? reviewStateId,
      } : {}),
      ...(outcome === 'escalated' && handoff ? {
        handoff_reviewer_id: handoff.id, expected_reviewer_id: handoff.previous,
      } : {}),
      ...(handlingSeconds !== null ? { review_mode: mode, handling_seconds: handlingSeconds } : {}),
    })
    if (request.current?.body !== body) request.current = { body, key: crypto.randomUUID() }
    inFlight.current = true
    setSaving(true)
    setSaved(false)
    setError(undefined)
    try {
      await api(credential, `/api/versions/${submission.version_id}/decisions`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': request.current.key },
        body,
      })
      setOutcome('')
      setReason('')
      setExpectedDecision(undefined)
      setExpectedReview(undefined)
      setHandoff(undefined)
      if (handlingSeconds !== null) onMeasuredDecision()
      request.current = undefined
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
        {(submission.outcome || !canDecide) && <DecisionRecord submission={submission} onInspect={onInspectDecision} />}
        {!canDecide && <p className="text-sm text-muted">Open the latest version to record a decision.</p>}
        {canDecide && <form className="space-y-4" onSubmit={(event) => void decide(event)}>
          <fieldset disabled={saving} className="min-w-0">
            <legend className="mb-2 text-sm font-extrabold">Decision</legend>
            <div className="grid gap-2 sm:grid-cols-3">
              {options.map(({ outcome: value, label, icon: Icon }) => (
                <label key={value} className="decision-option">
                  <input className="peer sr-only" type="radio" name="outcome" value={value} checked={outcome === value} required
                    disabled={value === 'approved' && !!approvalBlock}
                    onChange={() => { setOutcome(value); editDraft() }} />
                  <span>
                    <Icon size={15} className="shrink-0" aria-hidden="true" /> {label}
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
          {approvalBlock && <div className="space-y-1">
            <p role="status" className="text-sm font-semibold text-rose-800">{approvalBlock}</p>
            {onInspectApproval && <button type="button" className="text-sm font-bold text-brand-800 underline underline-offset-2"
              onClick={onInspectApproval}>Inspect approval checks</button>}
          </div>}
          {outcome === 'escalated' && <div className="space-y-2">
            <label className="field-label">Hand off to a reviewer (optional)
              <select className="field" value={handoff?.id ?? ''} disabled={saving || !reviewers.data}
                onChange={(event) => setHandoff(event.target.value
                  ? { id: event.target.value, previous: currentAssignee } : undefined)}>
                <option value="">Keep current assignment</option>
                {reviewers.data?.filter(({ id }) => id !== currentAssignee).map(({ id, display_name }) =>
                  <option key={id} value={id}>{display_name}</option>)}
              </select>
            </label>
            {reviewers.error !== undefined && <RequestError error={reviewers.error} retry={reviewers.refresh} />}
            {staleAssignment && <p role="status" className="text-sm text-muted">The assignee changed. Choose a reviewer again before saving.</p>}
          </div>}
          <label className="field-label">
            Rationale
            <textarea className="field min-h-[90px] resize-y" value={reason} maxLength={4000} required disabled={saving}
              onChange={(event) => { setReason(event.target.value); editDraft() }} placeholder={outcome === 'changes_requested' ? 'Name the claim or section, the issue, and the change needed.' : 'Explain the decision for this version.'} aria-describedby="rationale-help" />
          </label>
          <p id="rationale-help" className="text-xs text-muted">
            {outcome === 'changes_requested' && 'Tell the submitter what to change and where. '}
            The submitting organization can read this rationale.
          </p>
          {feedback && !reason.includes(feedback) && reason.length + feedback.length + 2 <= 4000 &&
            <button type="button" className="button button-compact" disabled={saving} onClick={() => {
              setReason(reason.trim() ? `${reason.trim()}\n\n${feedback}` : feedback)
              editDraft()
            }}>Draft feedback from findings</button>}
          {stale && <div className="space-y-2 rounded-md bg-amber-50 p-3 text-sm text-amber-950">
            <p role="status">A newer decision was recorded while you were editing. Review it before saving.</p>
            <button type="button" className="button button-compact" disabled={saving} onClick={() => {
              setExpectedDecision(submission.decision_id)
              setError(undefined)
            }}>Use latest decision</button>
          </div>}
          {staleReview && <div className="space-y-2 rounded-md bg-amber-50 p-3 text-sm text-amber-950">
            <p role="status">The attempt or its reviewer assessments changed. Inspect the updates before saving.</p>
            <button type="button" className="button button-compact" disabled={saving}
              onClick={() => setExpectedReview({ runId, stateId: reviewStateId })}>Use latest assessment</button>
          </div>}
          {error !== undefined && <RequestError error={error} />}
          {waitingForAttempt && <p role="status" className="text-sm text-muted">Load the linked attempt or select another attempt to record a decision.</p>}
          <div className="flex flex-wrap items-center gap-3">
            <button type="submit" className="button button-primary" disabled={saving || waitingForAttempt || stale ||
              staleReview || staleAssignment || blockedApproval || !outcome || !reason.trim()}>
              {saving ? 'Saving…' : 'Record decision'}
            </button>
            {saved && <p className="text-sm font-bold text-brand-800" role="status">Decision recorded.</p>}
          </div>
        </form>}
      </div>
    </section>
  )
}
