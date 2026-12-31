import {
  ArrowLeft,
  Check,
  CircleCheck,
  FileText,
  Plus,
  ScanLine,
} from 'lucide-react'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { ReviewStatus } from '../components/ReviewStatus'
import { reviewSteps, submissions, type Finding, type Submission } from '../demo'

export function ReviewWorkspace() {
  const { submissionId } = useParams()
  const submission = submissions.find(({ id }) => id === submissionId)

  if (!submission) {
    return (
      <div className="page">
        <h1 className="page-title">Review unavailable</h1>
        <Link className="button mt-5" to="/queue">Back to review queue</Link>
      </div>
    )
  }

  return (
    <>
      <div className="border-b border-line bg-white">
        <div className="mx-auto flex max-w-[1480px] items-center justify-between gap-3 px-4 py-3 sm:px-8 lg:px-9">
          <nav aria-label="Breadcrumb" className="flex items-center gap-2.5 text-xs font-bold sm:text-sm">
            <Link to="/queue" className="inline-flex items-center gap-2 text-muted hover:text-brand-700">
              <ArrowLeft size={15} aria-hidden="true" />
              Review queue
            </Link>
            <span className="text-slate-400" aria-hidden="true">/</span>
            <span aria-current="page">{submission.id}</span>
          </nav>
          <Link to="/submit" className="button button-compact">
            <Plus size={16} aria-hidden="true" />
            <span>New submission</span>
          </Link>
        </div>
      </div>

      <div className="page">
        <header className="mb-6">
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <ReviewStatus status={submission.status} />
            <span className="pill border border-line bg-white text-muted">Version {submission.version}</span>
          </div>
          <h1 className="page-title">{submission.name}</h1>
          <dl className="mt-5 grid grid-cols-2 gap-x-5 gap-y-3 sm:flex sm:flex-wrap sm:gap-x-9">
            <Metadata label="Product" value={submission.product} />
            <Metadata label="Channel" value={submission.channel} />
            <Metadata label="Submitted by" value={submission.submitter} />
            <Metadata label="Due" value={submission.due} />
          </dl>
        </header>

        <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1.07fr)_minmax(0,1fr)]">
          <AssetPreview submission={submission} />
          <AutomatedReview key={submission.id} findings={submission.findings} />
        </div>
      </div>
    </>
  )
}

function Metadata({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-xs font-semibold text-muted">{label}</dt>
      <dd className="mt-1 text-sm font-extrabold">{value}</dd>
    </div>
  )
}

function AssetPreview({ submission }: { submission: Submission }) {
  return (
    <section className="panel min-w-0 overflow-hidden" aria-labelledby="preview-heading">
      <header className="panel-header">
        <span className="panel-icon"><FileText size={19} aria-hidden="true" /></span>
        <div className="min-w-0">
          <h2 id="preview-heading" className="panel-title">Asset preview</h2>
          <p className="mt-0.5 break-words text-xs text-muted">{submission.filename}</p>
        </div>
      </header>
      <div className="border-t border-line bg-[#edf1f4] p-3 sm:p-5">
        <article className="overflow-hidden rounded-lg border border-[#cbd9d7] bg-white shadow-panel">
          <div className="flex items-center gap-2 px-4 py-3.5 text-sm font-extrabold tracking-tight text-brand-950 sm:px-6">
            <span className="asset-mark" aria-hidden="true" />
            ClearPath
          </div>
          <div className="asset-art relative isolate overflow-hidden px-4 py-9 sm:px-7 sm:py-10">
            <div className="asset-orbit" aria-hidden="true" />
            <p className="relative text-[11px] font-extrabold uppercase tracking-[0.13em] text-brand-800">{submission.product}</p>
            <h3 className="relative mt-2 max-w-[12ch] text-[clamp(1.95rem,4.5vw,3.35rem)] font-extrabold leading-[1.02] tracking-[-0.075em] text-brand-950">
              {submission.headline}
            </h3>
          </div>
          <div className="px-4 py-5 sm:px-6 sm:py-6">
            <p className="max-w-[39ch] text-sm font-semibold leading-6 text-ink">{submission.copy}</p>
            <span className="mt-4 inline-flex rounded-md bg-brand-800 px-4 py-2 text-xs font-bold text-white">
              {submission.action}
            </span>
          </div>
        </article>
      </div>
    </section>
  )
}

function AutomatedReview({ findings }: { findings: Finding[] }) {
  const [view, setView] = useState<'findings' | 'history'>('findings')
  const highCount = findings.filter(({ severity }) => severity === 'High').length
  const mediumCount = findings.length - highCount

  return (
    <section className="panel min-w-0 overflow-hidden" aria-labelledby="automation-heading">
      <header className="panel-header">
        <span className="panel-icon"><ScanLine size={19} aria-hidden="true" /></span>
        <div className="min-w-0">
          <h2 id="automation-heading" className="panel-title">Automated review</h2>
          <p className="mt-0.5 text-xs text-muted">{reviewSteps.length} of {reviewSteps.length} checks completed</p>
        </div>
        <CircleCheck size={19} className="ml-auto shrink-0 text-brand-700" aria-hidden="true" />
      </header>
      <div aria-label="Automated review view" role="group" className="flex flex-wrap gap-x-5 border-b border-line px-4 sm:px-5">
        <button type="button" className="view-tab" aria-pressed={view === 'findings'} onClick={() => setView('findings')}>
          Findings <span className="pill bg-slate-100 text-muted">{findings.length}</span>
        </button>
        <button type="button" className="view-tab" aria-pressed={view === 'history'} onClick={() => setView('history')}>
          Execution history
        </button>
      </div>

      {view === 'findings' ? (
        <div className="space-y-3 p-4 sm:p-5">
          {findings.length > 0 ? (
            <>
              <p className="text-xs font-bold text-muted">
                {highCount} high priority <span className="mx-1 text-slate-400" aria-hidden="true">·</span> {mediumCount} medium priority
              </p>
              {findings.map((finding) => <FindingCard key={finding.id} finding={finding} />)}
            </>
          ) : (
            <p className="flex items-center gap-2 text-sm font-bold text-brand-800">
              <CircleCheck size={17} aria-hidden="true" /> No findings recorded
            </p>
          )}
        </div>
      ) : (
        <ol className="divide-y divide-line px-4 sm:px-5">
          {reviewSteps.map((step) => (
            <li key={step} className="flex items-center gap-3 py-3.5 text-sm">
              <Check size={17} className="shrink-0 text-brand-700" aria-hidden="true" />
              <span className="font-bold">{step}</span>
              <span className="ml-auto text-xs text-muted">Complete</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

function FindingCard({ finding }: { finding: Finding }) {
  const severityStyle = finding.severity === 'High'
    ? 'bg-rose-50 text-rose-800'
    : 'bg-amber-50 text-amber-900'

  return (
    <article className="rounded-lg border border-line p-3.5">
      <div className="flex flex-wrap items-center gap-2">
        <span className={`pill ${severityStyle}`}>{finding.severity}</span>
        <span className="text-[11px] font-bold text-muted">{finding.policy}</span>
      </div>
      <h3 className="mt-2 text-sm font-extrabold">{finding.title}</h3>
      <blockquote className="mt-2 border-l-2 border-slate-300 pl-2.5 text-xs font-semibold leading-5 text-muted">
        {finding.evidence}
      </blockquote>
      <p className="mt-2 text-xs leading-5">
        <span className="font-extrabold">Suggested correction</span>
        <span className="block">{finding.correction}</span>
      </p>
    </article>
  )
}
