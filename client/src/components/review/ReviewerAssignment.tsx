import { useState, type FormEvent } from 'react'
import { api, type SubmissionDetail } from '../../api'
import { useResource } from '../../useResource'
import { RequestError } from '../RequestError'
import { useSession } from '../Session'

type Reviewer = { id: string; display_name: string }

export function ReviewerAssignment({ submission, refresh }: { submission: SubmissionDetail; refresh: () => void }) {
  const { credential } = useSession()
  const [open, setOpen] = useState(false)
  const [choice, setChoice] = useState('')
  const [expected, setExpected] = useState<string | null>(null)
  const [error, setError] = useState<unknown>()
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState('')
  const reviewers = useResource<Reviewer[]>(credential, open ? '/api/reviewers' : null)
  const stale = submission.reviewer_id !== expected

  function start() {
    setChoice(submission.reviewer_id ?? '')
    setExpected(submission.reviewer_id)
    setError(undefined)
    setNotice('')
    setOpen(true)
  }

  async function assign(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!credential || saving || stale || !choice || choice === expected) return
    setError(undefined)
    setSaving(true)
    try {
      const assigned = await api<SubmissionDetail>(credential, `/api/submissions/${submission.id}/reviewer`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ reviewer_id: choice, expected_reviewer_id: expected }),
      })
      setNotice(`Assigned to ${assigned.reviewer_name}.`)
      setOpen(false)
    } catch (error) {
      setError(error)
    } finally {
      setSaving(false)
      refresh()
    }
  }

  return (
    <section className="panel space-y-3 p-4 sm:p-5" aria-labelledby="assignment-heading">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="assignment-heading" className="panel-title">Review ownership</h2>
        {!open && <button type="button" className="button button-compact" onClick={start}>
          {submission.reviewer_id ? 'Change reviewer' : 'Assign reviewer'}
        </button>}
      </div>
      {!open && <p className="text-sm text-muted">{submission.reviewer_name ?? 'Unassigned'}</p>}
      {notice && <p role="status" className="text-sm font-bold text-brand-800">{notice}</p>}
      {open && (
        <form className="space-y-3" onSubmit={(event) => void assign(event)}>
          {reviewers.error !== undefined && <RequestError error={reviewers.error} retry={reviewers.refresh} />}
          <label className="field-label">Reviewer
            <select className="field" value={choice} disabled={saving || !reviewers.data} required
              onChange={(event) => setChoice(event.target.value)}>
              <option value="">{reviewers.data ? 'Choose an active reviewer' : 'Loading reviewers…'}</option>
              {reviewers.data?.map(({ id, display_name }) => <option key={id} value={id}>{display_name}</option>)}
            </select>
          </label>
          {error !== undefined && <RequestError error={error} />}
          {stale && <p role="status" className="text-sm text-amber-900">The assignment changed. Reopen this form to see the current reviewer.</p>}
          <div className="flex flex-wrap gap-2">
            <button className="button button-primary button-compact" disabled={saving || stale || !choice || expected === choice}>
              {saving ? 'Saving…' : 'Save assignment'}
            </button>
            <button type="button" className="button button-compact" disabled={saving} onClick={() => setOpen(false)}>Cancel</button>
          </div>
        </form>
      )}
    </section>
  )
}
