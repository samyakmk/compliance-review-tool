import { useRef, useState, type FormEvent } from 'react'
import { api, type Assessment, type Execution, type ReviewItem, type ReviewJudgment } from '../../api'
import { RequestError } from '../RequestError'
import { useSession } from '../Session'
import type { LocateEvidence } from './EvidenceList'
import { FindingGuidance } from './FindingGuidance'
import { fieldName, findingSuggestion, formatTimestamp } from './reviewDetails'

const groups = {
  summary: 'Overall assessment',
  finding: 'Findings',
  policy: 'Policies',
  disclosure: 'Disclosures',
  claim: 'Claims in the creative',
  term: 'Product term checks',
  source: 'Extracted source copy',
  stage: 'Execution stages',
  manual: 'Reviewer-added checks',
}

const judgments: Record<ReviewJudgment, string> = {
  cleared: 'Verified or not applicable',
  issue: 'Issue confirmed',
  uncertain: 'Evidence still needed',
  use_automation: 'Use the automated conclusion',
}

function groupOf(target: string) {
  return target.split(':', 1)[0] as keyof typeof groups
}

export function ReviewInspector({ execution, target, onSelect, onOpenStage, onLocate, refresh }: {
  execution: Execution
  target: string
  onSelect: (target: string) => void
  onOpenStage: (stage: number) => void
  onLocate: LocateEvidence
  refresh: () => void
}) {
  const { run, items, assessments, approval_issues: holds } = execution
  const selected = items.find((item) => item.target === target) ?? items[0]
  const group = groupOf(selected?.target ?? 'summary')
  const choices = items.filter((item) => groupOf(item.target) === group)
  const history = assessments.filter((item) => item.target === selected?.target)
  const current = history.at(-1)
  const [manualTarget, setManualTarget] = useState<string>()
  const closed = run.status === 'succeeded' || run.status === 'failed'

  function select(next: string) {
    setManualTarget(undefined)
    onSelect(next)
  }

  if (!selected) return null
  const finding = group === 'finding' ? execution.findings.find(({ id }) => `finding:${id}` === selected.target) : undefined
  const suggestion = finding ? findingSuggestion(finding, execution) : { correction: selected.correction }
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-2">
        <label className="field-label min-w-0 flex-1">
          Review detail
          <select className="field" value={group} onChange={(event) => {
            const first = items.find((item) => groupOf(item.target) === event.target.value)
            if (first) select(first.target)
          }}>
            {Object.entries(groups).filter(([kind]) => items.some((item) => groupOf(item.target) === kind))
              .map(([kind, label]) => <option key={kind} value={kind}>{label}</option>)}
          </select>
        </label>
        {closed && <button type="button" className="button button-compact mb-1"
          onClick={() => setManualTarget(`manual:${crypto.randomUUID()}`)}>Add a check</button>}
      </div>
      {choices.length > 1 && <label className="field-label">
        {groups[group]}
        <select className="field" value={selected.target} onChange={(event) => select(event.target.value)}>
          {choices.map((item) => <option key={item.target} value={item.target}>
            {item.title.length > 150 ? `${item.title.slice(0, 147)}…` : item.title}
          </option>)}
        </select>
      </label>}
      {manualTarget ? <AssessmentEditor key={manualTarget} run={run} target={manualTarget}
        onCancel={() => setManualTarget(undefined)} onSaved={(created) => { select(created.target); refresh() }} /> : <>
        <section className="space-y-3 rounded-lg border border-line p-4" aria-label="Selected review detail">
          <div className="flex flex-wrap items-center gap-2">
            <h3 className="min-w-0 flex-1 break-words text-sm font-extrabold">{selected.title}</h3>
            <span className="pill bg-canvas text-muted">{fieldName(selected.status)}</span>
          </div>
          <FindingGuidance evidence={selected.evidence} {...suggestion} heading="h4" onLocate={onLocate} />
          {selected.explanation && <div>
            {finding && <h4 className="mb-1 text-xs font-extrabold">Why it was flagged</h4>}
            <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-muted">{selected.explanation}</p>
          </div>}
          <RelatedChecks item={selected} items={items} onSelect={select} />
          {selected.stage !== null && execution.steps.some((step) => step.position === selected.stage) &&
            <button type="button" className="text-left text-sm font-bold text-brand-800 underline underline-offset-2"
              onClick={() => onOpenStage(selected.stage!)}>Inspect stage inputs and results</button>}
        </section>
        {selected.target === 'summary' && holds.length > 0 && <section aria-label="Open approval checks"
          className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">
          <h4 className="font-extrabold">Checks to resolve</h4>
          <ul className="mt-1 space-y-1">
            {holds.map((hold) => <li key={hold.target}>
              {hold.target === selected.target ? hold.title :
                <button type="button" className="text-left underline underline-offset-2"
                  onClick={() => select(hold.target)}>{hold.title}</button>}
            </li>)}
          </ul>
        </section>}
        {current && <div className="space-y-2 rounded-lg bg-brand-50 p-3 text-sm">
          <AssessmentRecord assessment={current} />
          {history.length > 1 && <details>
            <summary className="cursor-pointer text-xs font-bold">Prior reviewer assessments</summary>
            <ul className="mt-2 space-y-3">{history.slice(0, -1).reverse().map((item) => <li key={item.id}>
              <AssessmentRecord assessment={item} />
            </li>)}</ul>
          </details>}
        </div>}
        {closed && <AssessmentEditor key={selected.target} run={run} target={selected.target} current={current}
          onSaved={refresh} />}
      </>}
    </div>
  )
}

function RelatedChecks({ item, items, onSelect }: {
  item: ReviewItem
  items: ReviewItem[]
  onSelect: (target: string) => void
}) {
  const related = items.filter(({ target }) => item.related.includes(target))
  if (!related.length) return null
  return (
    <div>
      <h4 className="mb-1 text-xs font-extrabold">Related checks</h4>
      <ul className="space-y-1" aria-label="Related checks">
        {related.map((check) => <li key={check.target}>
          <button type="button" className="text-left text-sm font-bold text-brand-800 underline underline-offset-2"
            onClick={() => onSelect(check.target)}>{check.title}</button>
        </li>)}
      </ul>
    </div>
  )
}

function AssessmentRecord({ assessment }: { assessment: Assessment }) {
  return (
    <div className="space-y-1">
      <p className="font-extrabold">Reviewer assessment · {judgments[assessment.judgment]}</p>
      <p className="text-xs text-muted">{formatTimestamp(assessment.created_at)}</p>
      <p className="whitespace-pre-wrap break-words">{assessment.reason}</p>
      {assessment.correction && <p className="whitespace-pre-wrap break-words"><strong>Correction</strong> {assessment.correction}</p>}
      {assessment.evidence && <p className="whitespace-pre-wrap break-words"><strong>Verified evidence</strong> {assessment.evidence}</p>}
      {assessment.finding_severity && <p><strong>Reviewer severity</strong> {fieldName(assessment.finding_severity)}</p>}
    </div>
  )
}

function AssessmentEditor({ run, target, current, onSaved, onCancel }: {
  run: Execution['run']
  target: string
  current?: Assessment
  onSaved: (assessment: Assessment) => void
  onCancel?: () => void
}) {
  const { credential } = useSession()
  const [draft, setDraft] = useState<{ expected: string | null }>()
  const [saved, setSaved] = useState(false)
  const [judgment, setJudgment] = useState<ReviewJudgment | ''>('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<unknown>()
  const pending = useRef<{ body: string; key: string } | undefined>(undefined)
  const inFlight = useRef(false)
  const isNew = Boolean(onCancel)
  const stale = draft !== undefined && draft.expected !== (current?.id ?? null)
  const verifiesOverall = target === 'summary' && judgment === 'cleared'

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!credential || inFlight.current || stale || !judgment || (!draft && !isNew)) return
    const form = new FormData(event.currentTarget)
    const body = JSON.stringify({
      target, judgment, reason: String(form.get('reason') ?? '').trim(),
      correction: String(form.get('correction') ?? '').trim(),
      evidence: String(form.get('evidence') ?? '').trim(),
      finding_severity: form.get('finding_severity') || null,
      expected_assessment_id: draft?.expected ?? null,
    })
    if (pending.current?.body !== body) pending.current = { body, key: crypto.randomUUID() }
    setSaving(true)
    setError(undefined)
    inFlight.current = true
    try {
      const result = await api<Assessment>(credential,
        `/api/versions/${run.version_id}/reviews/${run.id}/assessments`, {
          method: 'POST', body,
          headers: { 'Content-Type': 'application/json', 'Idempotency-Key': pending.current.key },
        })
      pending.current = undefined
      setDraft(undefined)
      setJudgment('')
      setSaved(true)
      onSaved(result)
    } catch (reason) {
      setError(reason)
    } finally {
      inFlight.current = false
      setSaving(false)
    }
  }

  return !draft && !isNew ? <div className="flex flex-wrap items-center gap-3">
    <button type="button" className="button button-compact" onClick={() => {
      setSaved(false)
      setError(undefined)
      setDraft({ expected: current?.id ?? null })
    }}>{target === 'summary' ? 'Record overall assessment' : 'Add reviewer assessment'}</button>
    {saved && <p className="text-sm font-bold text-brand-800" role="status">Assessment recorded.</p>}
  </div> : (
    <form className="space-y-3 rounded-lg border border-line p-3" aria-label="Reviewer assessment"
      onSubmit={(event) => void save(event)}>
      <fieldset disabled={saving} className="space-y-3">
        <label className="field-label">Reviewer conclusion
          <select className="field" value={judgment} required onChange={(event) =>
            setJudgment(event.target.value as ReviewJudgment | '')}>
            <option value="">Select an assessment</option>
            {Object.entries(judgments).filter(([key]) => !target.startsWith('manual:') || key !== 'use_automation')
              .map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </label>
        {verifiesOverall && <p className="text-xs text-muted">
          Record what you verified in the original. Resolve open reviewer assessments and blocking findings on their own items.
        </p>}
        <label className="field-label">Rationale
          <textarea name="reason" className="field min-h-20" required maxLength={4000}
            placeholder="Explain what you verified and why it changes the assessment." />
        </label>
        <label className="field-label">{isNew ? 'Describe the check' : 'Corrected details (optional)'}
          <textarea name="correction" className="field" required={isNew} maxLength={2000}
            defaultValue={current?.correction} />
        </label>
        {target.startsWith('finding:') && <label className="field-label">Reviewer severity (optional)
          <select name="finding_severity" className="field" defaultValue={current?.finding_severity ?? ''}>
            <option value="">Use automated severity</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
        </label>}
        <label className="field-label">
          Verified evidence or location{verifiesOverall ? '' : ' (optional)'}
          <textarea name="evidence" className="field" maxLength={2000} defaultValue={current?.evidence}
            required={verifiesOverall}
            placeholder="Quote the original or identify where you verified it." />
        </label>
      </fieldset>
      {stale && <p role="status" className="text-sm text-muted">Another reviewer saved an assessment. Close this form and inspect it before continuing.</p>}
      {error !== undefined && <RequestError error={error} />}
      <div className="flex flex-wrap gap-2">
        <button className="button button-primary button-compact" disabled={saving || stale}>Save assessment</button>
        <button type="button" className="button button-compact" disabled={saving} onClick={() => {
          setDraft(undefined)
          setJudgment('')
          onCancel?.()
        }}>Cancel</button>
      </div>
    </form>
  )
}
