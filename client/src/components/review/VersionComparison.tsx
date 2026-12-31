import { useState, type ReactNode } from 'react'
import type { Evidence, Execution, Finding, Run, SubmissionDetail } from '../../api'
import { useResource } from '../../useResource'
import { RequestError } from '../RequestError'
import { SeverityBadge, channelNames } from '../ReviewStatus'
import { useSession } from '../Session'
import { AssetPreview } from './AssetPreview'
import { compareCopy, compareFindings } from './compareVersions'
import { FindingGuidance } from './FindingGuidance'
import { FindingRequirements } from './ReviewRequirements'
import { findingSuggestion } from './reviewDetails'

function useComparisonExecution(version: SubmissionDetail, revision: number) {
  const { credential } = useSession()
  const path = `/api/versions/${version.version_id}/reviews`
  const history = useResource<Run[]>(credential, path, 3500)
  const latest = history.data?.[0]
  const run = history.data?.find(({ status }) => status === 'succeeded') ?? latest
  const running = run?.status === 'queued' || run?.status === 'running'
  const execution = useResource<Execution>(credential, run ? `${path}/${run.id}` : null, running ? 1750 : 0, revision)
  return {
    ...execution,
    latest,
    loading: (!history.data && !history.error) || Boolean(run && !execution.data && !execution.error),
    error: history.error ?? execution.error,
    refresh: history.error ? history.refresh : execution.refresh,
  }
}

export function VersionComparison({ versions, latest, revision }: {
  versions: SubmissionDetail[]
  latest: SubmissionDetail
  revision: number
}) {
  const [from, setFrom] = useState(versions[1]?.version_id ?? '')
  const [to, setTo] = useState(latest.version_id)
  const before = versions.find(({ version_id }) => version_id === from)
  const after = versions.find(({ version_id }) => version_id === to)

  return (
    <section className="panel mb-5" aria-labelledby="comparison-heading">
      <header className="panel-header border-b border-line">
        <h2 id="comparison-heading" className="panel-title">Compare versions</h2>
      </header>
      <div className="space-y-5 p-4 sm:p-5">
        <div className="grid gap-3 sm:grid-cols-2">
          <label className="field-label">Earlier version
            <select className="field" value={from} onChange={(event) => setFrom(event.target.value)}>
              {versions.map((version) => <option key={version.version_id} value={version.version_id} disabled={version.version_number >= (after?.version_number ?? Infinity)}>Version {version.version_number}</option>)}
            </select>
          </label>
          <label className="field-label">Later version
            <select className="field" value={to} onChange={(event) => setTo(event.target.value)}>
              {versions.map((version) => <option key={version.version_id} value={version.version_id} disabled={version.version_number <= (before?.version_number ?? 0)}>Version {version.version_number}</option>)}
            </select>
          </label>
        </div>
        {before && after && <Comparison key={`${before.version_id}/${after.version_id}`} before={before} after={after} revision={revision} />}
      </div>
    </section>
  )
}

function Comparison({ before, after, revision }: {
  before: SubmissionDetail; after: SubmissionDetail; revision: number
}) {
  const [showOriginals, setShowOriginals] = useState(false)
  const old = useComparisonExecution(before, revision)
  const next = useComparisonExecution(after, revision)
  const beforeExtraction = old.data?.steps.find((step) => step.position === 1 && step.status === 'succeeded')
  const afterExtraction = next.data?.steps.find((step) => step.position === 1 && step.status === 'succeeded')
  const sameFiles = JSON.stringify(before.files.map(({ sha256 }) => sha256)) === JSON.stringify(after.files.map(({ sha256 }) => sha256))
  const copy = !sameFiles && beforeExtraction && afterExtraction
    ? compareCopy(beforeExtraction.evidence, afterExtraction.evidence) : undefined
  const methodsDiffer = old.data && next.data && (
    old.data.run.engine_version !== next.data.run.engine_version
    || old.data.run.product_revision_id !== next.data.run.product_revision_id
    || policyRevisions(old.data) !== policyRevisions(next.data)
  )
  const unreadable = [beforeExtraction, afterExtraction].some((step) => {
    const pages = step?.result?.unreadable_pages
    return Array.isArray(pages) && pages.length > 0
  })
  const changes = [
    { label: 'Campaign name', before: before.title, after: after.title },
    { label: 'Channel', before: channelNames[before.channel], after: channelNames[after.channel] },
    { label: 'Audience', before: before.audience, after: after.audience },
    { label: 'Campaign context', before: contextText(before), after: contextText(after) },
    { label: 'Uploaded files', before: before.files.map(({ filename }) => filename).join('\n'), after: after.files.map(({ filename }) => filename).join('\n') },
    { label: 'File types', before: before.files.map(({ media_type }) => media_type).join('\n'), after: after.files.map(({ media_type }) => media_type).join('\n') },
    { label: 'Google Drive links', before: before.google_drive_links.join('\n'), after: after.google_drive_links.join('\n') },
  ].filter((change) => change.before !== change.after)
  const loading = old.loading || next.loading
  const errors = [old, next].filter((source) => source.error !== undefined)
  const completedBefore = old.data?.run.status === 'succeeded' ? old.data : undefined
  const completedAfter = next.data?.run.status === 'succeeded' ? next.data : undefined

  return (
    <div className="space-y-6">
      <p className="text-sm font-bold">Version {before.version_number} → Version {after.version_number}</p>
      <section className="space-y-3" aria-labelledby="copy-changes">
        <h3 id="copy-changes" className="text-sm font-extrabold">Marketing content changes</h3>
        {(before.files.length > 0 || after.files.length > 0) && <p className="text-sm text-muted">{sameFiles
          ? 'The uploaded files have identical contents.' : 'The uploaded files changed.'}</p>}
        {(before.google_drive_links.length > 0 || after.google_drive_links.length > 0) &&
          <p className="text-sm text-muted">Google Drive links open the current content in Google.</p>}
        {changes.length > 0 && (
          <dl className="space-y-2">
            {changes.map((change) => <div key={change.label} className="rounded-lg bg-canvas p-3">
              <dt className="text-xs font-extrabold">{change.label}</dt>
              <dd className="mt-1 grid gap-2 whitespace-pre-wrap break-words text-sm sm:grid-cols-2">
                <span><span className="sr-only">Earlier version: </span>{change.before || '—'}</span>
                <span><span className="sr-only">Later version: </span>{change.after || '—'}</span>
              </dd>
            </div>)}
          </dl>
        )}
        {copy && copy.removed.length + copy.added.length > 0 && (
          <div className="grid items-start gap-3 md:grid-cols-2">
            <CopyList heading="Removed copy" entries={copy.removed} className="bg-rose-50 text-rose-950" />
            <CopyList heading="Added copy" entries={copy.added} className="bg-brand-50 text-brand-950" />
          </div>
        )}
        {copy && copy.removed.length + copy.added.length === 0 &&
          <p className="text-sm text-muted">No changes in the extracted marketing copy.</p>}
        {!sameFiles && !copy && !loading && !errors.length &&
          <p className="text-sm text-muted">Extracted copy is required from both versions to show text changes.</p>}
        {unreadable && <p className="text-xs font-semibold text-amber-900">Extraction flagged unreadable pages. Inspect both original assets for missing copy.</p>}
        <button className="button button-compact" type="button" aria-controls="comparison-originals"
          aria-expanded={showOriginals} onClick={() => setShowOriginals(!showOriginals)}>
          {showOriginals ? 'Hide original assets' : 'Compare original assets'}
        </button>
        <div id="comparison-originals" hidden={!showOriginals}>
          {showOriginals && <div className="grid items-start gap-3 lg:grid-cols-2">
            <AssetPreview submission={before} heading={`Version ${before.version_number} original`} transcript={beforeExtraction?.evidence} />
            <AssetPreview submission={after} heading={`Version ${after.version_number} original`} transcript={afterExtraction?.evidence} />
          </div>}
        </div>
      </section>
      <section className="space-y-3 border-t border-line pt-5" aria-labelledby="finding-changes">
        <h3 id="finding-changes" className="text-sm font-extrabold">Automated finding changes</h3>
        {errors.map((source, index) => <RequestError key={index} error={source.error} retry={source.refresh} />)}
        {loading && <p role="status" className="text-sm text-muted">Loading comparison runs…</p>}
        {!loading && !errors.length && (
          completedBefore && completedAfter ? <FindingChanges before={completedBefore} after={completedAfter} /> :
            <p className="text-sm text-muted">Each version needs a successful review before findings can be compared.</p>
        )}
        {completedBefore && completedAfter && (old.latest?.id !== completedBefore.run.id || next.latest?.id !== completedAfter.run.id) && (
          <p className="text-xs font-semibold text-amber-900">A newer attempt is incomplete or failed. Comparison uses the most recent successful attempt on each version.</p>
        )}
        {completedBefore && completedAfter && methodsDiffer && <p className="text-xs font-semibold text-amber-900">The review engine or captured requirements differ between versions and may affect findings.</p>}
      </section>
    </div>
  )
}

function policyRevisions({ run }: Execution) {
  return JSON.stringify(Object.entries(run.policies).map(([code, policy]) => [code, policy.revision]).sort())
}

function contextText(version: SubmissionDetail) {
  return JSON.stringify(version.campaign_context, null, 2)
}

function CopyList({ heading, entries, className }: { heading: string; entries: Evidence[]; className: string }) {
  return (
    <div className={`min-w-0 rounded-lg p-3 ${className}`}>
      <h4 className="text-xs font-extrabold">{heading} · {entries.length}</h4>
      <ul className="mt-2 max-h-72 space-y-2 overflow-y-auto">
        {entries.map(({ locator, quote }, index) => (
          <li key={index} className="rounded bg-white/70 p-2">
            <p className="text-xs font-semibold">{locator}</p>
            <p className="mt-1 whitespace-pre-wrap break-words text-sm">{quote}</p>
          </li>
        ))}
      </ul>
    </div>
  )
}

function FindingChanges({ before, after }: { before: Execution; after: Execution }) {
  const { resolved, persistent, added } = compareFindings(before.findings, after.findings)

  return (
    <>
      <p className="text-xs text-muted">
        Compared attempt {before.run.attempt} on the earlier version with attempt {after.run.attempt} on the later version.
        Matches use issue wording, cited requirements and evidence. Resolved findings were absent from the later check.
      </p>
      <div className="grid items-start gap-3 lg:grid-cols-3">
        <FindingGroup title="Resolved findings">
          {resolved.map((finding) => <FindingRow key={finding.id} finding={finding} execution={before} resolved />)}
        </FindingGroup>
        <FindingGroup title="Persistent findings">
          {persistent.map((match) => <FindingRow key={match.after.id} finding={match.after} execution={after}
            previous={match.before} previousExecution={before} />)}
        </FindingGroup>
        <FindingGroup title="New findings">
          {added.map((finding) => <FindingRow key={finding.id} finding={finding} execution={after} />)}
        </FindingGroup>
      </div>
    </>
  )
}

function FindingGroup({ title, children }: { title: string; children: ReactNode[] }) {
  return (
    <div className="min-w-0 rounded-lg border border-line bg-canvas p-3">
      <h4 className="text-xs font-extrabold">{title} · {children.length}</h4>
      {children.length ? <ul className="mt-2 space-y-2">{children}</ul> : <p className="mt-1 text-xs text-muted">None</p>}
    </div>
  )
}

function FindingRow({ finding, execution, previous, previousExecution, resolved }: {
  finding: Finding; execution: Execution; previous?: Finding; previousExecution?: Execution; resolved?: boolean
}) {
  const disposition = (run: Execution, findingId: string) =>
    run.overrides.filter((item) => item.finding_id === findingId).at(-1)?.disposition
  const current = disposition(execution, finding.id)
  const prior = previous && previousExecution ? disposition(previousExecution, previous.id) : undefined
  return (
    <li className="space-y-1.5 rounded bg-white p-2.5">
      <div className="flex flex-wrap items-center gap-2">
        <SeverityBadge severity={finding.severity} />
        {current === 'dismissed' && <span className="text-xs font-semibold text-muted">Dismissed</span>}
      </div>
      <p className="break-words text-sm font-bold">{finding.title}</p>
      {previous && (previous.title !== finding.title || previous.severity !== finding.severity || prior === 'dismissed') &&
        <p className="break-words text-xs text-muted">Earlier: {previous.title} · {previous.severity}{prior === 'dismissed' ? ' · Dismissed' : ''}</p>}
      <details className="review-disclosure rounded-md border border-line">
        <summary>View finding details</summary>
        <div className="space-y-3 border-t border-line p-3">
          <FindingGuidance evidence={finding.evidence} {...findingSuggestion(finding, execution)}
            correctionLabel={resolved ? 'Earlier suggested correction' : undefined} />
          {finding.reasoning && <div>
            <h5 className="text-xs font-extrabold">Why it was flagged</h5>
            <p className="mt-1 whitespace-pre-wrap break-words text-sm leading-relaxed text-muted">{finding.reasoning}</p>
          </div>}
          <FindingRequirements finding={finding} execution={execution} />
        </div>
      </details>
    </li>
  )
}
