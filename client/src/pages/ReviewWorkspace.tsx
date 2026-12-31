import { ArrowLeft, Download, FileCheck2, FileText, RefreshCw, ScanLine } from 'lucide-react'
import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import {
  api, ApiError, getAsset, type Execution, type Finding, type Outcome, type Progress,
  type ReviewAccepted, type Run, type SubmissionDetail,
} from '../api'
import { RequestError } from '../components/RequestError'
import { ProgressMeter, StepList } from '../components/ReviewProgress'
import { channelNames, formatDate, formatSize, outcomeNames, ReviewStatus, SeverityBadge } from '../components/ReviewStatus'
import { useSession } from '../components/Session'
import { useResource } from '../useResource'

export function ReviewWorkspace() {
  const { submissionId } = useParams()
  const location = useLocation()
  const { account } = useSession()
  const reviewer = account?.role === 'reviewer'
  const returnTo = location.state?.returnTo
  const queuePath = typeof returnTo === 'string' && returnTo.startsWith('/queue?') ? returnTo : '/queue'
  const back = reviewer ? queuePath : '/submit'

  return (
    <>
      <div className="border-b border-line bg-white">
        <nav aria-label="Breadcrumb" className="mx-auto max-w-[1480px] px-4 py-3 sm:px-8 lg:px-9">
          <Link to={back} className="inline-flex items-center gap-2 text-sm font-bold text-muted hover:text-brand-700">
            <ArrowLeft size={16} aria-hidden="true" /> {reviewer ? 'Back to review queue' : 'Back to submission portal'}
          </Link>
        </nav>
      </div>
      <div className="page">
        <Workspace key={submissionId} submissionId={submissionId} />
      </div>
    </>
  )
}

function Workspace({ submissionId }: { submissionId: string | undefined }) {
  const validId = submissionId && /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(submissionId)
  const { profileId, account } = useSession()
  const { data, error, refresh } = useResource<SubmissionDetail>(
    profileId, validId ? `/api/submissions/${submissionId}` : null, 3500,
  )
  const reviewer = account?.role === 'reviewer'
  const route = data?.run_id ? `/api/versions/${data.version_id}/reviews/${data.run_id}` : null
  const inProgress = data?.run_status === 'queued' || data?.run_status === 'running'
  const latestExecution = useResource<Execution>(profileId, reviewer ? route : null, inProgress ? 2000 : 0)
  if (!validId || (error instanceof ApiError && error.status === 404)) {
    return <><h1 className="page-title">{reviewer ? 'Review unavailable' : 'Submission unavailable'}</h1><p className="mt-3 text-sm text-muted">This submission could not be found for your account.</p></>
  }
  if (!data) {
    return (
      <>
        <h1 className="page-title mb-5">{reviewer ? 'Review workspace' : 'Submission status'}</h1>
        {error !== undefined ? <RequestError error={error} retry={refresh} /> : <p role="status" className="text-sm text-muted">Loading submission…</p>}
      </>
    )
  }
  const purpose = data.campaign_context.purpose
  const blocks = data.media_type === 'application/pdf' ? latestExecution.data?.steps[0]?.result?.blocks : undefined
  const extractedText = Array.isArray(blocks)
    ? blocks.flatMap((block: { text?: unknown }) => typeof block?.text === 'string' ? [block.text] : []).join('\n')
    : undefined

  return (
    <>
      <header className="mb-6">
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <ReviewStatus submission={data} />
          <span className="pill border border-line bg-white text-muted">Version {data.version_number}</span>
        </div>
        <h1 className="page-title break-words">{data.title}</h1>
        <dl className="mt-5 grid grid-cols-2 gap-x-5 gap-y-3 sm:flex sm:flex-wrap sm:gap-x-8">
          <Metadata label="Product" value={data.product_name} />
          <Metadata label="Channel" value={channelNames[data.channel]} />
          <Metadata label={data.organization_kind === 'affiliate' ? 'Affiliate' : 'Submitting team'} value={data.organization_name} />
          <Metadata label="Reviewer" value={data.reviewer_name ?? 'Unassigned'} />
          <Metadata label="Deadline" value={data.due_on ? formatDate(data.due_on) : 'No deadline'} />
        </dl>
      </header>
      {error !== undefined && <div className="mb-4"><RequestError error={error} retry={refresh} /></div>}
      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.07fr)]">
        <div className="min-w-0 space-y-5">
          <AssetPreview key={data.version_id} submission={data} extractedText={extractedText} />
          {(data.audience || typeof purpose === 'string') && (
            <section className="panel p-5">
              <h2 className="panel-title">Campaign context</h2>
              <dl className="mt-3 space-y-3">
                {data.audience && <Metadata label="Target audience" value={data.audience} />}
                {typeof purpose === 'string' && <Metadata label="Campaign purpose" value={purpose} />}
              </dl>
            </section>
          )}
          {(reviewer || data.outcome) && <DecisionPanel key={data.version_id} submission={data} reviewer={reviewer} refresh={refresh} />}
        </div>
        <AutomatedReview key={data.version_id} submission={data} reviewer={reviewer} refresh={refresh} latestExecution={latestExecution} />
      </div>
    </>
  )
}

function Metadata({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs font-semibold text-muted">{label}</dt>
      <dd className="mt-1 whitespace-pre-wrap break-words text-sm font-extrabold">{value}</dd>
    </div>
  )
}

function AssetPreview({ submission, extractedText }: { submission: SubmissionDetail; extractedText?: string }) {
  const { profileId } = useSession()
  const { version_id: versionId, media_type: mediaType, filename } = submission
  const [generation, setGeneration] = useState(0)
  const [asset, setAsset] = useState<{ url: string; text?: string; image?: string }>()
  const [error, setError] = useState<unknown>()
  const [imageFailed, setImageFailed] = useState(false)
  useEffect(() => {
    if (!profileId) return
    const controller = new AbortController()
    const urls: string[] = []
    function blobUrl(blob: Blob) {
      const url = URL.createObjectURL(blob)
      urls.push(url)
      return url
    }
    async function load(profileId: string) {
      try {
        const blob = await getAsset(profileId, versionId, controller.signal)
        const text = mediaType === 'text/plain' ? await blob.text() : undefined
        if (controller.signal.aborted) return
        const image = mediaType === 'image/png' || mediaType === 'image/jpeg'
          ? blobUrl(blob.slice(0, blob.size, mediaType)) : undefined
        setAsset({ url: blobUrl(blob), image, text })
        setError(undefined)
      } catch (error) {
        if (!controller.signal.aborted) setError(error)
      }
    }
    void load(profileId)
    return () => {
      controller.abort()
      urls.forEach((url) => URL.revokeObjectURL(url))
    }
  }, [profileId, versionId, mediaType, generation])

  return (
    <section className="panel overflow-hidden" aria-labelledby="preview-heading">
      <header className="panel-header border-b border-line">
        <span className="panel-icon"><FileText size={19} aria-hidden="true" /></span>
        <div className="min-w-0">
          <h2 id="preview-heading" className="panel-title">Original asset</h2>
          <p className="mt-0.5 break-words text-xs text-muted">{filename} · {formatSize(submission.size_bytes)}</p>
        </div>
        {asset && (
          <a className="button button-compact ml-auto shrink-0" href={asset.url} download={filename}>
            <Download size={14} aria-hidden="true" /> Download
          </a>
        )}
      </header>
      <div className="bg-canvas p-4 sm:p-5">
        {error !== undefined ? <RequestError error={error} retry={() => setGeneration((count) => count + 1)} />
          : !asset ? <p className="text-sm text-muted" role="status">Loading the original asset…</p>
          : asset.text !== undefined ? (
            <pre className="max-h-[460px] overflow-auto whitespace-pre-wrap break-words rounded-lg border border-line bg-white p-4 font-sans text-sm leading-7 sm:p-6" tabIndex={0}>
              {asset.text}
            </pre>
          ) : asset.image && !imageFailed ? (
            <img className="mx-auto max-h-[480px] rounded-lg border border-line bg-white object-contain" src={asset.image} alt={`Original marketing asset ${filename}`} onError={() => setImageFailed(true)} />
          ) : (
            <div className="space-y-3">
              <p className="text-sm leading-6 text-muted">Download the original file to inspect its content and layout.</p>
              {extractedText && (
                <details>
                  <summary className="cursor-pointer text-sm font-bold text-brand-800">Extracted PDF text</summary>
                  <pre className="mt-3 max-h-[400px] overflow-auto whitespace-pre-wrap break-words rounded-lg border border-line bg-white p-4 font-sans text-sm leading-7" tabIndex={0}>{extractedText}</pre>
                </details>
              )}
            </div>
          )}
      </div>
    </section>
  )
}

function AutomatedReview({ submission, reviewer, refresh, latestExecution }: {
  submission: SubmissionDetail; reviewer: boolean; refresh: () => void
  latestExecution: ReturnType<typeof useResource<Execution>>
}) {
  const { profileId } = useSession()
  const [view, setView] = useState<'findings' | 'history'>(reviewer ? 'findings' : 'history')
  const [olderAttempt, setOlderAttempt] = useState('')
  const [rerunError, setRerunError] = useState<unknown>()
  const [rerunning, setRerunning] = useState(false)
  const rerunKey = useRef<string | undefined>(undefined)
  const route = `/api/versions/${submission.version_id}/reviews`
  const history = useResource<Run[]>(profileId, view === 'history' && reviewer ? route : null, 3500)
  const runId = view === 'history' && reviewer && olderAttempt ? olderAttempt : submission.run_id
  const latest = runId === submission.run_id
  const active = submission.run_status === 'queued' || submission.run_status === 'running'
  const pastExecution = useResource<Execution>(profileId, reviewer && runId && !latest ? `${route}/${runId}` : null)
  const execution = latest ? latestExecution : pastExecution
  const progress = useResource<Progress>(profileId, !reviewer && runId ? `${route}/${runId}/progress` : null, active ? 2000 : 0)
  const details = reviewer ? execution : progress
  const automation = details.data
  const analysis = execution.data

  async function rerun() {
    if (!profileId || rerunning || active) return
    rerunKey.current ??= crypto.randomUUID()
    setRerunError(undefined)
    setRerunning(true)
    try {
      await api<ReviewAccepted>(profileId, route, { method: 'POST', headers: { 'Idempotency-Key': rerunKey.current } })
      rerunKey.current = undefined
      setOlderAttempt('')
      refresh()
      history.refresh()
    } catch (error) {
      setRerunError(error)
      refresh()
    } finally {
      setRerunning(false)
    }
  }

  return (
    <section className="panel min-w-0 overflow-hidden" aria-labelledby="automation-heading">
      <header className="panel-header border-b border-line">
        <span className="panel-icon"><ScanLine size={19} aria-hidden="true" /></span>
        <div>
          <h2 id="automation-heading" className="panel-title">{reviewer ? 'Automated review' : 'Automated checks'}</h2>
          <p className="mt-0.5 text-xs text-muted">Version {submission.version_number}</p>
        </div>
        {reviewer && (
          <button type="button" className="button button-compact ml-auto" disabled={active || rerunning} onClick={() => void rerun()}>
            <RefreshCw size={14} aria-hidden="true" /> {rerunning ? 'Queuing…' : 'Rerun checks'}
          </button>
        )}
      </header>
      <div className="space-y-3 border-b border-line px-4 py-4 sm:px-5">
        <ProgressMeter status={submission.run_status} completed={submission.completed_steps} total={submission.total_steps} />
        {rerunError !== undefined && <RequestError error={rerunError} />}
      </div>
      {reviewer && (
        <div aria-label="Automated review view" role="group" className="flex flex-wrap gap-x-5 border-b border-line px-4 sm:px-5">
          <button type="button" className="view-tab" aria-pressed={view === 'findings'} onClick={() => setView('findings')}>
            Findings <span className="pill bg-slate-100 text-muted">{submission.finding_count}</span>
          </button>
          <button type="button" className="view-tab" aria-pressed={view === 'history'} onClick={() => setView('history')}>Execution history</button>
        </div>
      )}
      <div className="space-y-3 p-4 sm:p-5">
        {view === 'history' && reviewer && (
          <>
            {history.error !== undefined && <RequestError error={history.error} retry={history.refresh} />}
            {history.data && history.data.length > 1 && (
              <label className="field-label">
                Review attempt
                <select className="field" value={olderAttempt} onChange={(event) => setOlderAttempt(event.target.value)}>
                  <option value="">Latest attempt</option>
                  {history.data.filter((run) => run.id !== submission.run_id).map((run) => (
                    <option key={run.id} value={run.id}>Attempt {run.attempt} · {run.status}</option>
                  ))}
                </select>
              </label>
            )}
          </>
        )}
        {details.error !== undefined && <RequestError error={details.error} retry={details.refresh} />}
        {!runId ? <p className="text-sm text-muted">No automated review has been queued for this version.</p>
          : !automation ? details.error === undefined && <p className="text-sm text-muted" role="status">Loading check results…</p>
          : view === 'history' ? <><p className="text-xs font-bold text-muted">Attempt {automation.run.attempt}</p><StepList progress={automation} /></>
          : analysis && <Findings execution={analysis} />}
      </div>
    </section>
  )
}

function Findings({ execution }: { execution: Execution }) {
  const { findings, run, overrides } = execution
  const latestOverrides = new Map(overrides.map((item) => [item.finding_id, item]))
  return (
    <>
      {run.summary?.headline && <p className="text-sm font-bold">{run.summary.headline}</p>}
      {run.summary?.reviewer_notes?.map((note) => <p className="text-sm text-muted" key={note}>{note}</p>)}
      {run.error && <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-800">{run.error}</p>}
      {findings.length === 0 && (
        <p className="text-sm text-muted">
          {run.status === 'succeeded' ? 'No findings were recorded for this attempt.'
            : run.status === 'failed' ? 'No findings were saved before the attempt failed.'
            : 'Findings will appear here once the checks generate them.'}
        </p>
      )}
      {findings.map((finding) => (
        <FindingCard key={finding.id} finding={finding}
          policy={finding.policy_code ? run.policies[finding.policy_code] : undefined}
          override={latestOverrides.get(finding.id)} />
      ))}
    </>
  )
}

function FindingCard({ finding, policy, override }: {
  finding: Finding
  policy: Execution['run']['policies'][string] | undefined
  override: Execution['overrides'][number] | undefined
}) {
  return (
    <article className="min-w-0 rounded-lg border border-line p-4">
      <div className="flex flex-wrap items-center gap-2">
        <SeverityBadge severity={finding.severity} />
        {finding.policy_code && (
          <span className="text-xs font-bold text-muted">
            {finding.policy_code}{policy && ` · ${policy.title} · Rev. ${policy.revision}`}
          </span>
        )}
        {override?.disposition === 'dismissed' && <span className="pill bg-slate-100 text-muted">Dismissed</span>}
      </div>
      <h3 className="mt-2 break-words text-sm font-extrabold">{finding.title}</h3>
      <p className="mt-1 break-words text-sm leading-6 text-muted">{finding.reasoning}</p>
      {finding.evidence.map(({ quote, locator }, index) => (
        <blockquote className="mt-2 break-words rounded-r-md border-l-2 border-brand-300 bg-canvas p-2.5 text-sm" key={index}>
          <p>“{quote}”</p>
          <p className="mt-1 text-xs font-semibold text-muted">{locator}</p>
        </blockquote>
      ))}
      <p className="mt-3 break-words text-sm leading-6">
        <span className="block text-xs font-extrabold">Suggested correction</span>{finding.correction}
      </p>
      {finding.uncertainty && <p className="mt-2 break-words text-sm leading-6 text-muted">{finding.uncertainty}</p>}
      {finding.product_refs.length > 0 && <p className="mt-2 break-words text-xs text-muted">{finding.product_refs.join(' · ')}</p>}
      {override && <p className="mt-2 break-words text-sm text-muted">Reviewer note · {override.reason}</p>}
    </article>
  )
}

function DecisionPanel({ submission, reviewer, refresh }: {
  submission: SubmissionDetail; reviewer: boolean; refresh: () => void
}) {
  const { profileId } = useSession()
  const [outcome, setOutcome] = useState<Outcome | ''>('')
  const [reason, setReason] = useState('')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState<unknown>()

  async function decide(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!profileId || saving || !outcome || !reason.trim()) return
    setSaving(true)
    setSaved(false)
    setError(undefined)
    try {
      await api(profileId, `/api/versions/${submission.version_id}/decisions`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ outcome, reason: reason.trim(), run_id: submission.run_id }),
      })
      setOutcome('')
      setReason('')
      setSaved(true)
    } catch (error) {
      setError(error)
    } finally {
      refresh()
      setSaving(false)
    }
  }

  return (
    <section className="panel" aria-labelledby="decision-heading">
      <header className="panel-header border-b border-line">
        <span className="panel-icon"><FileCheck2 size={18} aria-hidden="true" /></span>
        <div>
          <h2 id="decision-heading" className="panel-title">Reviewer decision</h2>
          <p className="mt-0.5 text-xs text-muted">Applies to version {submission.version_number}</p>
        </div>
      </header>
      <div className="space-y-4 p-5">
        {submission.outcome && (
          <div className="rounded-lg border border-line bg-canvas p-3">
            <p className="text-sm font-extrabold">{outcomeNames[submission.outcome]} {submission.decided_at && <span className="ml-1 text-xs font-semibold text-muted">· {formatDate(submission.decided_at)}</span>}</p>
            <p className="mt-1 whitespace-pre-wrap break-words text-sm text-muted">{submission.decision_reason}</p>
          </div>
        )}
        {reviewer && (
          <form onSubmit={(event) => void decide(event)}>
            <fieldset disabled={saving} className="min-w-0 space-y-3">
              <label className="field-label">
                Decision
                <select className="field" value={outcome} onChange={(event) => { setSaved(false); setOutcome(event.target.value as Outcome | '') }} required>
                  <option value="" disabled>Select a decision</option>
                  <option value="approved">Approve</option>
                  <option value="changes_requested">Request changes</option>
                  <option value="escalated">Escalate</option>
                </select>
              </label>
              <label className="field-label">
                Rationale
                <textarea className="field min-h-[88px] resize-y" value={reason} maxLength={4000} required
                  onChange={(event) => { setSaved(false); setReason(event.target.value) }} placeholder="Explain the decision for this version." aria-describedby="rationale-help" />
              </label>
              <p id="rationale-help" className="text-xs text-muted">The submitting organization can read this rationale.</p>
              {error !== undefined && <RequestError error={error} />}
              <button type="submit" className="button button-primary" disabled={saving || !outcome || !reason.trim()}>{saving ? 'Saving…' : 'Record decision'}</button>
              {saved && <p className="text-sm font-bold text-brand-800" role="status">Decision recorded.</p>}
            </fieldset>
          </form>
        )}
      </div>
    </section>
  )
}
