import { BookOpen, ChevronDown, CircleAlert, Lightbulb, ScanLine, ShieldAlert, ShieldCheck } from 'lucide-react'
import { useState } from 'react'
import type { Execution, Finding, PolicySnapshot, ProductSnapshot, Severity } from '../../api'
import { SeverityBadge } from '../ReviewStatus'
import { FindingOverrideForm } from './FindingOverrideForm'
import { EvidenceList, type LocateEvidence } from './EvidenceList'
import { PolicyReference, ProductReference } from './ReviewRequirements'
import { fieldName, prioritizeFindings, severityOrder } from './reviewDetails'

const severityLabels = { high: 'High', medium: 'Medium', low: 'Low' }
const severityColors = { high: 'bg-rose-600', medium: 'bg-amber-500', low: 'bg-slate-400' }
const assessmentLabels = {
  issues_found: 'Issues identified',
  needs_human_review: 'Manual verification needed',
  no_issues_detected: 'No issues detected',
}

export function ReviewFindings({ execution, versionId, onLocate, onOpenStage, refresh }: {
  execution: Execution
  versionId: string
  refresh: () => void
  onLocate: LocateEvidence
  onOpenStage: (position: number) => void
}) {
  const { run, product, findings, overrides } = execution
  const [selected, setSelected] = useState<string | null>()
  const [severity, setSeverity] = useState<Severity | ''>('')
  const ordered = prioritizeFindings(findings, run.summary?.prioritized_finding_ids)
  const filtered = ordered.filter((finding) => !severity || finding.severity === severity)
  const openId = selected === undefined ? filtered[0]?.id : selected
  const latestOverrides = new Map(overrides.map((item) => [item.finding_id, item]))

  return (
    <div className="space-y-5">
      <ReviewSummary execution={execution} onOpenStage={onOpenStage} />
      {findings.length ? (
        <section aria-labelledby="findings-heading">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <h3 id="findings-heading" className="text-sm font-extrabold">Prioritized findings <span className="ml-1 text-xs text-muted">{findings.length}</span></h3>
            {findings.length > 1 && <select
              className="rounded-lg border border-line bg-white px-2.5 py-1.5 text-xs font-bold text-muted"
              aria-label="Filter findings by severity" value={severity}
              onChange={(event) => { setSeverity(event.target.value as Severity | ''); setSelected(undefined) }}
            >
              <option value="">All severities</option>
              {severityOrder.filter((level) => findings.some((finding) => finding.severity === level))
                .map((level) => <option key={level} value={level}>{severityLabels[level]} severity</option>)}
            </select>}
          </div>
          <ul className="space-y-2.5">
            {filtered.map((finding) => (
              <li key={finding.id}>
                <FindingCard finding={finding} product={product} versionId={versionId} refresh={refresh} onLocate={onLocate}
                  policy={finding.policy_code ? run.policies[finding.policy_code] : undefined}
                  override={latestOverrides.get(finding.id)} open={openId === finding.id}
                  onToggle={() => setSelected(openId === finding.id ? null : finding.id)} />
              </li>
            ))}
          </ul>
        </section>
      ) : (
        <p className="rounded-lg border border-dashed border-line px-4 py-4 text-sm text-muted">
          {run.status === 'succeeded' ? 'No findings were recorded for this attempt.'
            : run.status === 'failed' ? 'No findings were saved before the attempt failed.'
            : 'Findings will appear as the checks complete.'}
        </p>
      )}
    </div>
  )
}

function ReviewSummary({ execution, onOpenStage }: {
  execution: Execution; onOpenStage: (position: number) => void
}) {
  const { run, findings } = execution
  const summary = run.summary
  const assessment = summary?.assessment ? assessmentLabels[summary.assessment] : undefined
  const Icon = run.status === 'failed' ? ShieldAlert : summary?.assessment === 'no_issues_detected' ? ShieldCheck : ScanLine

  return (
    <section aria-labelledby="review-summary-heading" className="review-summary">
      <div className="flex items-start gap-3">
        <span className="panel-icon bg-white/75"><Icon size={18} aria-hidden="true" /></span>
        <div className="min-w-0">
          <h3 id="review-summary-heading" className="text-xs font-extrabold text-brand-800">Automated summary</h3>
          <p className="mt-1 break-words text-base font-extrabold tracking-tight">
            {assessment ?? (run.status === 'failed' ? 'Checks interrupted' : summary?.headline ?? 'Summary pending')}
          </p>
          {summary?.assessment === 'issues_found' && summary.headline && (
            <p className="mt-1 break-words text-xs leading-5 text-muted">
              {summary.headline.replace(/(\d+) finding\(s\)/g, (_, count: string) => count + (count === '1' ? ' finding' : ' findings'))}
            </p>
          )}
        </div>
      </div>
      {(summary || findings.length > 0) && (
        <dl className="mt-4 grid grid-cols-3 gap-2">
          {severityOrder.map((severity) => (
            <div key={severity} className="rounded-md border border-white/90 bg-white/65 px-2.5 py-2">
              <dt className="flex items-center gap-1.5 text-xs font-bold text-muted">
                <span className={`size-1.5 shrink-0 rounded-full ${severityColors[severity]}`} aria-hidden="true" />{severityLabels[severity]}
              </dt>
              <dd className="mt-0.5 text-lg font-extrabold tabular-nums">{findings.filter((finding) => finding.severity === severity).length}</dd>
            </div>
          ))}
        </dl>
      )}
      {run.error && <p className="mt-3 break-words rounded-md bg-rose-50 p-2.5 text-xs font-semibold text-rose-800">{run.error}</p>}
      {!!summary?.reviewer_notes?.length && (
        <ul className="mt-3 list-disc space-y-1 pl-4 text-xs leading-5 text-muted">
          {summary.reviewer_notes.map((note, index) => <li key={index}>{note}</li>)}
        </ul>
      )}
      {!!summary?.unresolved_requirements?.length && (
        <div className="mt-3 text-xs leading-5">
          <p className="break-words"><span className="font-extrabold">Unresolved requirements</span> · {summary.unresolved_requirements.join(', ')}</p>
          <button type="button" className="mt-1 text-left font-extrabold text-brand-800 hover:underline" onClick={() => onOpenStage(5)}>Inspect contextual checks</button>
        </div>
      )}
      {!!summary?.unreadable_pages?.length && (
        <p className="mt-2 text-xs"><span className="font-extrabold">Unreadable pages</span> · {summary.unreadable_pages.join(', ')}</p>
      )}
    </section>
  )
}

function FindingCard({ finding, product, policy, override, open, onToggle, onLocate, versionId, refresh }: {
  finding: Finding
  versionId: string
  refresh: () => void
  product: ProductSnapshot
  policy?: PolicySnapshot
  override?: Execution['overrides'][number]
  open: boolean
  onToggle: () => void
  onLocate: LocateEvidence
}) {
  const { id, severity, title, category, reasoning, evidence, correction, policy_code: code, product_refs: refs, uncertainty } = finding
  return (
    <article className={`finding-card ${open ? 'finding-card-open' : ''}`}>
      <h4>
        <button type="button" className="review-row-button" aria-expanded={open} aria-controls={`finding-${id}`} onClick={onToggle}>
          <span className="min-w-0 space-y-1.5">
            <span className="flex flex-wrap items-center gap-2">
              <SeverityBadge severity={severity} />
              {category && <span className="text-xs font-semibold text-muted">{fieldName(category)}</span>}
              {override?.disposition === 'dismissed' && <span className="pill bg-slate-100 text-muted">Dismissed</span>}
            </span>
            <span className="block break-words text-sm font-extrabold">{title}</span>
          </span>
          <ChevronDown size={17} aria-hidden="true" className={`ml-auto shrink-0 text-muted ${open ? 'rotate-180' : ''}`} />
        </button>
      </h4>
      <div id={`finding-${id}`} hidden={!open}>
        {open && (
          <div className="space-y-4 border-t border-line px-4 py-4">
            <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-muted">{reasoning}</p>
            {evidence.length > 0 && <div>
              <h5 className="mb-2 text-xs font-extrabold">Asset evidence</h5>
              <EvidenceList evidence={evidence} onLocate={onLocate} />
            </div>}
            <div className="flex items-start gap-2.5 rounded-md bg-brand-50/70 px-3 py-2.5">
              <Lightbulb size={16} className="mt-0.5 shrink-0 text-brand-700" aria-hidden="true" />
              <div className="min-w-0">
                <h5 className="text-xs font-extrabold text-brand-950">Suggested correction</h5>
                <p className="mt-1 whitespace-pre-wrap break-words text-sm leading-relaxed text-brand-950">{correction}</p>
              </div>
            </div>
            {uncertainty && <div className="flex items-start gap-2.5 rounded-md bg-amber-50 px-3 py-2.5 text-amber-950">
              <CircleAlert size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
              <div className="min-w-0">
                <h5 className="text-xs font-extrabold">What needs verification</h5>
                <p className="mt-1 whitespace-pre-wrap break-words text-sm leading-relaxed">{uncertainty}</p>
              </div>
            </div>}
            {(code || refs.length > 0) && (
              <div>
                <h5 className="mb-2 flex items-center gap-1.5 text-xs font-extrabold"><BookOpen size={14} aria-hidden="true" /> Cited requirements</h5>
                <div className="space-y-2">
                  {code && <PolicyReference code={code} policy={policy} />}
                  {refs.map((reference) => <ProductReference key={reference} reference={reference} product={product} />)}
                </div>
              </div>
            )}
            {override && (
              <div className="rounded-md bg-slate-50 p-3 text-sm">
                <h5 className="text-xs font-extrabold">Reviewer override · {fieldName(override.disposition)}</h5>
                <p className="mt-1 whitespace-pre-wrap break-words text-muted">{override.reason}</p>
              </div>
            )}
            <FindingOverrideForm versionId={versionId} findingId={id} override={override} refresh={refresh} />
          </div>
        )}
      </div>
    </article>
  )
}
