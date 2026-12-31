import { ArrowLeft, ArrowRight, BookOpen, ClipboardList, FileCheck2, FileText, GitCompare, History, ListChecks, RefreshCw, ScanLine } from 'lucide-react'
import { useEffect, useReducer, useRef, useState, type Ref } from 'react'
import { Link, Navigate, useLocation, useParams, useSearchParams } from 'react-router-dom'
import {
  api, ApiError, reviewPath, type Evidence, type Execution, type Run, type SubmissionDetail,
} from '../api'
import { PageHeading } from '../components/PageHeading'
import { RequestError } from '../components/RequestError'
import { ProgressMeter, runLabels, SubmissionProgress } from '../components/ReviewProgress'
import { channelNames, formatDate, ReviewStatus, submissionStatus } from '../components/ReviewStatus'
import { useSession } from '../components/Session'
import { AssetPreview } from '../components/review/AssetPreview'
import { ReviewExecution } from '../components/review/ReviewExecution'
import { ReviewFindings } from '../components/review/ReviewFindings'
import { ReviewInspector } from '../components/review/ReviewInspector'
import { ReviewRequirements } from '../components/review/ReviewRequirements'
import { ReviewerAssignment } from '../components/review/ReviewerAssignment'
import { DecisionRecord, ReviewerDecision } from '../components/review/ReviewerDecision'
import { RevisionUpload } from '../components/review/RevisionUpload'
import { SubmissionAudit } from '../components/review/SubmissionAudit'
import { VersionComparison } from '../components/review/VersionComparison'
import { fieldName, formatTimestamp, textLines } from '../components/review/reviewDetails'
import { reviewWorkspacePath } from '../profileNavigation'
import { useResource } from '../useResource'

const submissionIdPattern = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i
const lastReviewKey = (accountId: string) => `clearpath.last-opened-review.${accountId}`

export function ReviewWorkspaceHome() {
  const { account } = useSession()
  const { state } = useLocation()
  const [lastOpened] = useState(() => {
    if (account?.role !== 'reviewer') return null
    try {
      const stored = localStorage.getItem(lastReviewKey(account.id))
      return stored && submissionIdPattern.test(stored) ? stored : null
    } catch {
      return null
    }
  })

  if (lastOpened && lastOpened !== state?.unavailableReviewId) {
    return <Navigate to={reviewPath(lastOpened)} replace state={{ resumeReview: true }} />
  }

  return (
    <div className="page">
      <PageHeading title="Review workspace" description="Choose a campaign from the review queue to open its workspace."
        action={<Link className="button button-primary" to="/queue">Open review queue</Link>} />
    </div>
  )
}

export function ReviewWorkspace() {
  const { submissionId } = useParams()
  const location = useLocation()
  const [params, setParams] = useSearchParams()
  const { credential, account } = useSession()
  const reviewerId = account?.role === 'reviewer' ? account.id : undefined
  const reviewer = reviewerId !== undefined
  const returnTo = location.state?.returnTo
  const queuePath = typeof returnTo === 'string' && returnTo.startsWith('/queue?') ? returnTo : '/queue'
  const validId = submissionId && submissionIdPattern.test(submissionId)
  const { data: versions, error, refresh } = useResource<SubmissionDetail[]>(
    credential, validId ? `/api/submissions/${submissionId}/versions` : null, 3500,
  )
  const [data, ...earlier] = versions ?? []
  const [comparisonOpen, setComparisonOpen] = useState(false)
  const [auditOpen, setAuditOpen] = useState(false)
  const [auditRevision, refreshAudit] = useReducer((revision: number) => revision + 1, 0)
  const [uploadedTo, setUploadedTo] = useState<string>()

  const unavailable = !validId || (error instanceof ApiError && error.status === 404)
  const unavailableForReviewer = unavailable || (error instanceof ApiError && error.status === 403)
  const openedId = data?.id
  useEffect(() => {
    if (!reviewerId) return
    const key = lastReviewKey(reviewerId)
    try {
      if (openedId) localStorage.setItem(key, openedId)
      else if (unavailableForReviewer && submissionId && localStorage.getItem(key) === submissionId) {
        localStorage.removeItem(key)
      }
    } catch {
      // Opening a campaign works even when browser storage is unavailable.
    }
  }, [reviewerId, openedId, submissionId, unavailableForReviewer])

  const requestedVersion = params.get('version')
  const selected = requestedVersion ? versions?.find(({ version_id }) => version_id === requestedVersion) : data
  const isLatest = !!selected && selected.version_id === data?.version_id

  function refreshAll() {
    refresh()
    refreshAudit()
  }

  const title = reviewer ? 'Review workspace' : 'Submission status'

  if (reviewer && unavailableForReviewer && location.state?.resumeReview === true) {
    return <Navigate to={reviewWorkspacePath} replace state={{ unavailableReviewId: submissionId }} />
  }

  return (
    <div className={`page review-page ${reviewer ? '' : 'submitter-review-page'}`}>
      <nav aria-label="Breadcrumb" className="mb-5 flex flex-wrap items-center gap-2 text-xs font-bold text-muted">
        <Link to={reviewer ? queuePath : '/submit'} className="inline-flex items-center gap-1.5 hover:text-brand-700">
          <ArrowLeft size={14} aria-hidden="true" /> {reviewer ? 'Back to review queue' : 'Back to submission portal'}
        </Link>
        <span className="text-slate-400" aria-hidden="true">/</span>
        <span aria-current="page" className="text-ink">{title}</span>
      </nav>
      {unavailable ? (
        <div className="panel p-5 sm:p-7">
          <h1 className="page-title">{reviewer ? 'Review unavailable' : 'Submission unavailable'}</h1>
          <p className="mt-3 text-sm text-muted">This submission could not be found for your account.</p>
        </div>
      ) : data && !selected ? (
        <div className="panel p-5 sm:p-7">
          <h1 className="page-title">Version unavailable</h1>
          <p className="mt-3 text-sm text-muted">The linked version could not be found for this submission.</p>
          <Link className="button mt-4" to={location.pathname} replace state={location.state}>Open latest version</Link>
        </div>
      ) : !data || !selected ? (
        <div className="panel p-5 sm:p-7">
          <h1 className="page-title mb-4">{title}</h1>
          {error !== undefined ? <RequestError error={error} retry={refresh} /> : <p role="status" className="text-sm text-muted">Loading submission…</p>}
        </div>
      ) : (
        <>
          <SubmissionHeader submission={selected} reviewer={reviewer} latest={isLatest} />
          {error !== undefined && <div className="mb-4"><RequestError error={error} retry={refresh} /></div>}
          {(reviewer || earlier.length > 0) && <section className="panel mb-5 flex flex-wrap items-end gap-3 p-4 sm:px-5" aria-label="Version history">
            <label className="field-label max-w-full sm:min-w-64">
              Submission version
              <select className="field" value={isLatest ? '' : selected.version_id}
                onChange={(event) => {
                  const next = new URLSearchParams(params)
                  if (event.target.value) next.set('version', event.target.value)
                  else next.delete('version')
                  next.delete('attempt')
                  setParams(next, { replace: true, state: location.state })
                }}>
                <option value="">Version {data.version_number} · Latest · {submissionStatus(data)}</option>
                {earlier.map((item) => <option key={item.version_id} value={item.version_id}>
                  Version {item.version_number} · {submissionStatus(item)}
                </option>)}
              </select>
            </label>
            {reviewer && earlier.length > 0 && <button type="button" className="button" aria-expanded={comparisonOpen}
              aria-controls="version-comparison-panel" onClick={() => setComparisonOpen(!comparisonOpen)}>
              <GitCompare size={16} aria-hidden="true" /> Compare versions
            </button>}
            {reviewer && <button type="button" className="button" aria-expanded={auditOpen} aria-controls="submission-audit-panel"
              onClick={() => setAuditOpen(!auditOpen)}><History size={16} aria-hidden="true" /> Audit trail</button>}
          </section>}
          {reviewer && <div id="version-comparison-panel" hidden={!comparisonOpen}>
            {comparisonOpen && earlier.length > 0 && <VersionComparison key={data.id} versions={[data, ...earlier]} latest={data} revision={auditRevision} />}
          </div>}
          {reviewer && <div id="submission-audit-panel" hidden={!auditOpen}>
            {auditOpen && <SubmissionAudit submissionId={data.id} revision={auditRevision} />}
          </div>}
          {!reviewer && uploadedTo === data.id && isLatest &&
            <p className="mb-5 rounded-lg bg-brand-50 p-3 text-sm font-extrabold text-brand-800" role="status">Revision received.</p>}
          {reviewer ? <ReviewerWorkspace key={selected.version_id} submission={selected} refresh={refreshAll} latestVersion={isLatest} />
            : <SubmitterStatus key={selected.version_id} submission={selected} latest={isLatest} refresh={refreshAll}
              onUploaded={() => { setUploadedTo(data.id); refreshAll() }} />}
        </>
      )}
    </div>
  )
}

function SubmissionHeader({ submission, reviewer, latest }: {
  submission: SubmissionDetail; reviewer: boolean; latest: boolean
}) {
  return (
    <header className="workspace-header">
      <div className="flex flex-wrap items-end justify-between gap-x-5 gap-y-4">
        <div className="min-w-0 flex-1 basis-72">
          <div className="mb-2.5 flex flex-wrap items-center gap-2">
            <ReviewStatus submission={submission} />
            <span className="pill border border-line bg-white text-muted">Version {submission.version_number}</span>
          </div>
          <h1 className="page-title break-words">{submission.title}</h1>
        </div>
        {reviewer && <a href="#review-decision" className="button button-primary">
          <FileCheck2 size={16} aria-hidden="true" /> {submission.outcome || !latest ? 'View decision' : 'Make a decision'}
          <ArrowRight size={15} aria-hidden="true" />
        </a>}
      </div>
      <dl className="workspace-metadata">
        <Metadata label="Product" value={submission.product_name} />
        <Metadata label="Channel" value={channelNames[submission.channel]} />
        <Metadata label={submission.organization_kind === 'affiliate' ? 'Affiliate' : 'Submitting team'} value={submission.organization_name} />
        {reviewer && <Metadata label="Assigned reviewer" value={submission.reviewer_name ?? 'Unassigned'} />}
        <Metadata label="Review deadline" value={submission.due_on ? formatDate(submission.due_on) : 'No deadline'} />
      </dl>
    </header>
  )
}

function Metadata({ label, value }: { label: string; value: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs font-bold text-muted">{label}</dt>
      <dd className="mt-1 whitespace-pre-wrap break-words text-sm font-extrabold leading-snug">{value}</dd>
    </div>
  )
}

function CampaignContext({ submission, assetExpanded, toggleAsset, supportRef, supportLine, onReturn }: {
  submission: SubmissionDetail; assetExpanded?: boolean; toggleAsset?: () => void
  supportRef?: Ref<HTMLDivElement>; supportLine?: number; onReturn?: () => void
}) {
  const { audience, campaign_context: context } = submission
  const fields = Object.entries(context).filter(([key]) => key !== 'supporting_material')
    .sort(([a], [b]) => Number(b === 'purpose') - Number(a === 'purpose'))
  const supporting = typeof context.supporting_material === 'string' ? context.supporting_material : ''
  const fileCount = submission.files.length
  const linkCount = submission.google_drive_links.length
  return (
    <section className="panel" aria-labelledby="context-heading">
      <header className="panel-header border-b border-line">
        <span className="panel-icon"><ClipboardList size={18} aria-hidden="true" /></span>
        <h2 id="context-heading" className="panel-title">{toggleAsset ? 'Submission details' : 'Campaign context'}</h2>
      </header>
      <dl className="space-y-3.5 px-4 py-4 sm:px-5">
        <Metadata label="Submitted" value={formatTimestamp(submission.submitted_at)} />
        {toggleAsset && <Metadata label="Marketing assets" value={[
          fileCount ? `${fileCount} uploaded ${fileCount === 1 ? 'file' : 'files'}` : '',
          linkCount ? `${linkCount} Google Drive ${linkCount === 1 ? 'link' : 'links'}` : '',
        ].filter(Boolean).join(' · ')} />}
        {audience && <Metadata label="Target audience" value={audience} />}
        {fields.map(([key, value]) => (
          <Metadata key={key} label={key === 'purpose' ? 'Campaign purpose' : fieldName(key)}
            value={typeof value === 'string' ? value : JSON.stringify(value, null, 2)} />
        ))}
        {supporting && <div ref={supportRef} tabIndex={supportRef ? -1 : undefined}>
          <dt className="text-xs font-bold text-muted">Supporting material</dt>
          <dd className="mt-1 space-y-1 whitespace-pre-wrap break-words text-sm">
            {textLines(supporting).map((line, index) => <div key={index}
              className={index + 1 === supportLine ? 'rounded bg-amber-100 px-1' : undefined}>{line || ' '}</div>)}
          </dd>
          {supportLine && onReturn && <button type="button" onClick={onReturn}
            className="mt-2 text-xs font-extrabold text-brand-800 underline">Back to evidence</button>}
        </div>}
      </dl>
      {toggleAsset && <div className="border-t border-line px-4 py-3 sm:px-5">
        <button type="button" className="button button-compact" aria-controls="submitted-asset" aria-expanded={assetExpanded} onClick={toggleAsset}>
          <FileText size={14} aria-hidden="true" /> {assetExpanded ? 'Hide submitted assets' : 'View submitted assets'}
        </button>
      </div>}
    </section>
  )
}

function SubmitterStatus({ submission, latest, onUploaded, refresh }: {
  submission: SubmissionDetail; latest: boolean; onUploaded: () => void; refresh: () => void
}) {
  const [assetExpanded, setAssetExpanded] = useState(false)
  return (
    <div className="grid items-start gap-5 md:grid-cols-[minmax(0,1fr)_minmax(0,0.85fr)]">
      <div className="min-w-0 space-y-5">
        <section className="panel" aria-labelledby="progress-heading">
          <header className="panel-header border-b border-line">
            <span className="panel-icon"><ListChecks size={18} aria-hidden="true" /></span>
            <h2 id="progress-heading" className="panel-title">Review progress</h2>
          </header>
          <div className="p-4 sm:p-5">
            <SubmissionProgress status={submission.run_status} completed={submission.completed_steps}
              total={submission.total_steps} decided={Boolean(submission.outcome)} />
          </div>
        </section>
        <section className="panel" aria-labelledby="decision-heading">
          <header className="panel-header border-b border-line">
            <span className="panel-icon"><FileCheck2 size={18} aria-hidden="true" /></span>
            <h2 id="decision-heading" className="panel-title">Reviewer decision</h2>
          </header>
          <div className="p-4 sm:p-5"><DecisionRecord submission={submission} /></div>
        </section>
        {latest && <RevisionUpload submission={submission} onUploaded={onUploaded} refresh={refresh} />}
      </div>
      <div className="min-w-0 space-y-5">
        <CampaignContext submission={submission} assetExpanded={assetExpanded} toggleAsset={() => setAssetExpanded(!assetExpanded)} />
        <div id="submitted-asset" hidden={!assetExpanded}>
          {assetExpanded && <AssetPreview submission={submission} />}
        </div>
      </div>
    </div>
  )
}

function ReviewerWorkspace({ submission, refresh, latestVersion }: {
  submission: SubmissionDetail; refresh: () => void; latestVersion: boolean
}) {
  const { credential } = useSession()
  const { state } = useLocation()
  const [params, setParams] = useSearchParams()
  const [view, setView] = useState<'findings' | 'history' | 'requirements' | 'inspect'>('findings')
  const [target, setTarget] = useState('summary')
  const [stage, setStage] = useState<number | null>(null)
  const [evidence, setEvidence] = useState<Evidence>()
  const [rerunError, setRerunError] = useState<unknown>()
  const [rerunning, setRerunning] = useState(false)
  const [queued, setQueued] = useState(false)
  const rerunKey = useRef<string | undefined>(undefined)
  const rerunInFlight = useRef(false)
  const previewRef = useRef<HTMLElement>(null)
  const historyTab = useRef<HTMLButtonElement>(null)
  const inspectTab = useRef<HTMLButtonElement>(null)
  const supportRef = useRef<HTMLDivElement>(null)
  const analysisRef = useRef<HTMLElement>(null)
  const evidenceTrigger = useRef<HTMLButtonElement>(null)

  const base = `/api/versions/${submission.version_id}/reviews`
  const runId = submission.run_id
  const status = submission.run_status
  const active = status === 'queued' || status === 'running'
  const latest = useResource<Execution>(credential, runId ? `${base}/${runId}` : null, active ? 1750 : 5000)
  const history = useResource<Run[]>(credential, runId ? base : null, 3500)
  const previous = history.data?.filter((run) => run.id !== runId) ?? []
  const requestedAttempt = params.get('attempt')
  const olderAttempt = requestedAttempt && requestedAttempt !== runId ? requestedAttempt : ''
  const historical = Boolean(olderAttempt)
  const selectedRunId = historical ? olderAttempt : runId
  const older = useResource<Execution>(credential, historical ? `${base}/${olderAttempt}` : null)
  const selection = historical ? older : latest
  const analysis = selection.data
  const transcript = analysis?.steps.find(({ position }) => position === 1)?.evidence
  const firstHold = latest.data?.approval_issues[0]
  const supportingLine = Number(/^supporting material, line (\d+)$/.exec(evidence?.locator ?? '')?.[1]) || undefined
  let approvalBlock: string | undefined
  if (historical) approvalBlock = 'Open the latest attempt to approve this version.'
  else if (submission.catalog_stale) approvalBlock = 'The product or policy catalog changed. Rerun checks before approving.'
  else if (!runId) approvalBlock = 'Queue checks to capture the current catalog before approving.'
  else if (!latest.data) approvalBlock = 'Load the latest attempt to check approval eligibility.'
  else if (active) approvalBlock = 'Wait for the latest attempt to finish before approving.'
  else if (firstHold) approvalBlock = 'Resolve the open assessment before approving.'

  function selectAttempt(id: string) {
    const next = new URLSearchParams(params)
    if (id) next.set('attempt', id)
    else next.delete('attempt')
    setParams(next, { replace: true, state })
    setStage(null)
    setEvidence(undefined)
    setTarget('summary')
  }

  function locate(item: Evidence, trigger: HTMLButtonElement) {
    evidenceTrigger.current = trigger
    setEvidence({ ...item })
    const destination = item.locator.startsWith('supporting material, line ') ? supportRef.current : previewRef.current
    destination?.focus({ preventScroll: true })
    destination?.scrollIntoView({ block: 'nearest' })
  }

  function returnToEvidence() {
    const trigger = evidenceTrigger.current
    const destination = trigger?.isConnected && trigger.getClientRects().length ? trigger : analysisRef.current
    destination?.focus({ preventScroll: true })
    destination?.scrollIntoView({ block: 'nearest' })
  }

  function openStage(position: number) {
    setStage(position)
    setView('history')
    historyTab.current?.focus()
  }

  function inspect(next: string) {
    setTarget(next)
    setView('inspect')
    requestAnimationFrame(() => inspectTab.current?.focus())
  }

  function refreshAssessment() {
    selection.refresh()
    refresh()
  }

  async function rerun() {
    if (!credential || rerunInFlight.current || active) return
    rerunInFlight.current = true
    if (olderAttempt) selectAttempt('')
    rerunKey.current ??= crypto.randomUUID()
    setRerunError(undefined)
    setRerunning(true)
    setQueued(false)
    try {
      await api(credential, base, {
        method: 'POST', headers: { 'Idempotency-Key': rerunKey.current },
      })
      rerunKey.current = undefined
      setQueued(true)
      setStage(null)
      history.refresh()
    } catch (error) {
      if (error instanceof ApiError && error.status === 409) rerunKey.current = undefined
      setRerunError(error)
    } finally {
      refresh()
      setRerunning(false)
      rerunInFlight.current = false
    }
  }

  return (
    <div className="workspace-grid">
      <div className="workspace-source min-w-0 space-y-5">
        <AssetPreview submission={submission} evidence={supportingLine ? undefined : evidence} onClear={() => setEvidence(undefined)}
          previewRef={previewRef} transcript={transcript} onReturn={returnToEvidence} />
        <CampaignContext submission={submission} supportRef={supportRef} supportLine={supportingLine}
          onReturn={returnToEvidence} />
        {latestVersion && <ReviewerAssignment submission={submission} refresh={refresh} />}
      </div>
      <div className="min-w-0 space-y-5">
        {latestVersion && (submission.catalog_stale || submission.approval_needs_review) &&
          <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950" role="status">
            {submission.catalog_stale ? 'Captured terms or policies have changed. Rerun checks to review the current catalog.'
              : 'The previous approval is on record. Review the latest attempt or reviewer changes before approving again.'}
          </p>}
        <section ref={analysisRef} tabIndex={-1}
          className="panel overflow-hidden" aria-labelledby="automation-heading">
          <header className="panel-header flex-wrap border-b border-line">
            <span className="panel-icon"><ScanLine size={19} aria-hidden="true" /></span>
            <div className="min-w-0 flex-1">
              <h2 id="automation-heading" className="panel-title">Automated review</h2>
              <p className="mt-0.5 text-xs text-muted">{analysis ? `Attempt ${analysis.run.attempt} · Version ${submission.version_number}` : `Version ${submission.version_number}`}</p>
            </div>
            <button type="button" className="button button-compact shrink-0" disabled={active || rerunning} onClick={() => void rerun()}>
              <RefreshCw size={14} aria-hidden="true" /> {rerunning ? 'Queuing…' : 'Rerun checks'}
            </button>
          </header>
          <div className="space-y-3 border-b border-line px-4 py-3 sm:px-5">
            <ProgressMeter status={historical ? analysis?.run.status ?? null : status}
              completed={historical ? analysis?.steps.filter((step) => step.status === 'succeeded').length ?? 0 : submission.completed_steps}
              total={submission.total_steps} />
            {queued && <p className="text-xs font-bold text-brand-800" role="status">Rerun queued.</p>}
            {rerunError !== undefined && <RequestError error={rerunError} />}
            {history.error !== undefined && <RequestError error={history.error} retry={history.refresh} />}
            {(previous.length > 0 || historical) && (
              <label className="flex flex-wrap items-center justify-between gap-2 text-xs font-extrabold">
                Review attempt
                <select className="min-w-0 rounded-lg border border-line bg-white px-2.5 py-1.5 text-xs font-bold text-muted"
                  value={olderAttempt} onChange={(event) => selectAttempt(event.target.value)}>
                  <option value="">Latest attempt</option>
                  {historical && !previous.some(({ id }) => id === olderAttempt) &&
                    <option value={olderAttempt}>Linked attempt</option>}
                  {previous.map((run) => <option key={run.id} value={run.id}>Attempt {run.attempt} · {runLabels[run.status]}</option>)}
                </select>
              </label>
            )}
          </div>
          <div aria-label="Automated review view" role="group" className="flex flex-wrap gap-x-5 border-b border-line bg-slate-50/60 px-4 sm:px-5">
            <button type="button" className="view-tab" aria-pressed={view === 'findings'} aria-controls="findings-view" onClick={() => setView('findings')}>
              <ListChecks size={16} aria-hidden="true" /> Findings
              <span className="pill border border-line bg-white text-muted">{analysis?.findings.length ?? (historical ? '–' : submission.finding_count)}</span>
            </button>
            <button type="button" ref={historyTab} className="view-tab" aria-pressed={view === 'history'} aria-controls="history-view" onClick={() => setView('history')}>
              <History size={16} aria-hidden="true" /> Execution history
            </button>
            <button type="button" className="view-tab" aria-pressed={view === 'requirements'} aria-controls="requirements-view" onClick={() => setView('requirements')}>
              <BookOpen size={16} aria-hidden="true" /> Requirements
            </button>
            <button type="button" ref={inspectTab} className="view-tab" aria-pressed={view === 'inspect'}
              aria-controls="inspect-view" onClick={() => setView('inspect')}>Review details</button>
          </div>
          {selection.error !== undefined && <div className="px-4 pt-4 sm:px-5"><RequestError error={selection.error} retry={selection.refresh} /></div>}
          <div id="findings-view" hidden={view !== 'findings'} className="p-4 sm:p-5">
            {analysis ? <ReviewFindings key={analysis.run.id} execution={analysis} versionId={submission.version_id}
              onLocate={locate} onOpenStage={openStage} onInspect={inspect} refresh={refreshAssessment} />
              : <ExecutionPlaceholder runId={selectedRunId} error={selection.error} />}
          </div>
          <div id="requirements-view" hidden={view !== 'requirements'} className="p-4 sm:p-5">
            {view === 'requirements' && (analysis ? <ReviewRequirements execution={analysis} onLocate={locate} onInspect={inspect} />
              : <ExecutionPlaceholder runId={selectedRunId} error={selection.error} />)}
          </div>
          <div id="history-view" hidden={view !== 'history'} className="p-4 sm:p-5">
            {view === 'history' && (analysis ? <ReviewExecution execution={analysis}
              attempts={history.data} stage={stage} setStage={setStage} onLocate={locate} onInspect={inspect} />
              : <ExecutionPlaceholder runId={selectedRunId} error={selection.error} />)}
          </div>
          <div id="inspect-view" hidden={view !== 'inspect'} className="p-4 sm:p-5">
            {view === 'inspect' && (analysis ? <ReviewInspector key={analysis.run.id} execution={analysis}
              target={target} onSelect={setTarget} onOpenStage={openStage} onLocate={locate} refresh={refreshAssessment} />
              : <ExecutionPlaceholder runId={selectedRunId} error={selection.error} />)}
          </div>
        </section>
        <ReviewerDecision submission={submission} runId={analysis?.run.id ?? null}
          attempt={analysis?.run.attempt} refresh={refresh} canDecide={latestVersion}
          waitingForAttempt={historical && !analysis} approvalBlock={approvalBlock}
          onInspectApproval={!historical && !submission.catalog_stale && !active && firstHold
            ? () => inspect(firstHold.target) : undefined}
          onInspectDecision={submission.decision_run_id ? () => {
            selectAttempt(submission.decision_run_id === runId ? '' : submission.decision_run_id!)
            inspect('summary')
          } : undefined}
          execution={analysis}
          reviewStateId={latest.data?.review_state_id} />
      </div>
    </div>
  )
}

function ExecutionPlaceholder({ runId, error }: { runId: string | null; error: unknown }) {
  if (error !== undefined) return null
  return (
    <p className="flex items-center gap-2 rounded-lg border border-dashed border-line p-4 text-sm text-muted" role="status">
      <FileText size={16} className="shrink-0" aria-hidden="true" />
      {runId ? 'Loading recorded checks…' : 'No automated review has been queued for this version.'}
    </p>
  )
}
