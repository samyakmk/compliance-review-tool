import { ArrowRight, BookOpen } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link, useLocation } from 'react-router-dom'
import type { Evidence, Execution, Finding, PolicySnapshot, ProductSnapshot } from '../../api'
import { catalogPath, claimStatus, formatTerm } from '../policies/catalog'
import { PolicySource } from '../policies/PolicySource'
import { submissionStatusStyles } from '../ReviewStatus'
import { EvidenceList, type LocateEvidence } from './EvidenceList'
import { fieldName } from './reviewDetails'

const coverageLabels = {
  satisfied: 'Satisfied',
  issue: 'Issue found',
  not_triggered: 'Not triggered',
  uncertain: 'Needs verification',
  unverified: 'Unverified',
}

const coverageStyles: Record<keyof typeof coverageLabels, string> = {
  satisfied: 'bg-brand-50 text-brand-800',
  issue: 'bg-rose-50 text-rose-800',
  not_triggered: 'bg-slate-100 text-muted',
  uncertain: submissionStatusStyles['Needs verification'],
  unverified: 'bg-amber-50 text-amber-900',
}

type Coverage = { status: keyof typeof coverageLabels; explanation: string; evidence: Evidence[] }

function isEvidence(value: unknown): value is Evidence {
  return !!value && typeof value === 'object'
    && 'quote' in value && typeof value.quote === 'string'
    && 'locator' in value && typeof value.locator === 'string'
}

function readCoverage(value: unknown): Map<string, Coverage> {
  if (!Array.isArray(value)) return new Map()
  const entries = new Map<string, Coverage>()
  for (const item of value) {
    if (!item || typeof item.key !== 'string' || typeof item.status !== 'string'
      || !Object.hasOwn(coverageLabels, item.status)
      || typeof item.explanation !== 'string' || !Array.isArray(item.evidence)) continue
    entries.set(item.key, {
      status: item.status as Coverage['status'], explanation: item.explanation,
      evidence: item.evidence.filter(isEvidence),
    })
  }
  return entries
}

export function ReviewRequirements({ execution, onLocate, onInspect }: {
  execution: Execution; onLocate: LocateEvidence; onInspect: (target: string) => void
}) {
  const { product, run } = execution
  const context = execution.steps.find(({ position }) => position === 5)?.result
  const policyCoverage = readCoverage(context?.policies)
  const disclosureCoverage = readCoverage(context?.disclosures)
  const policies = Object.entries(run.policies).sort(([a], [b]) => a.localeCompare(b))
  const productGroups = [
    { type: 'term', title: 'Approved terms', keys: Object.keys(product.terms) },
    { type: 'claim', title: 'Marketing claims', keys: Object.keys(product.claims) },
    { type: 'disclosure', title: 'Required disclosures', keys: Object.keys(product.disclosures) },
  ]
  return (
    <div className="space-y-5">
      <div className="rounded-lg border border-line bg-slate-50/70 px-3.5 py-3">
        <h3 className="text-sm font-extrabold">Captured requirements</h3>
        <p className="mt-1 break-words text-xs text-muted">Attempt {run.attempt} · {product.name} · Product revision {product.revision}</p>
      </div>
      <section aria-labelledby="captured-policies" className="space-y-2">
        <h4 id="captured-policies" className="text-sm font-extrabold">Applicable policies <span className="ml-1 text-xs text-muted">{policies.length}</span></h4>
        {policies.map(([code, policy]) => <PolicyReference key={code} code={code} policy={policy}
          coverage={policyCoverage.get(code)} onLocate={onLocate} onInspect={() => onInspect(`policy:${code}`)} />)}
        {!policies.length && <p className="text-sm text-muted">No policies were captured for this attempt.</p>}
      </section>
      {productGroups.filter(({ keys }) => keys.length).map(({ type, title, keys }) => (
        <section key={type} aria-labelledby={`approved-${type}`} className="space-y-2">
          <h4 id={`approved-${type}`} className="text-sm font-extrabold">{title}</h4>
          {keys.sort().map((key) => <ProductReference key={key} reference={`${type}:${key}`} product={product}
            coverage={type === 'disclosure' ? disclosureCoverage.get(key) : undefined} onLocate={onLocate}
            onInspect={type === 'disclosure' ? () => onInspect(`disclosure:${key}`) : undefined} />)}
        </section>
      ))}
    </div>
  )
}

export function FindingRequirements({ finding, execution, onInspect }: {
  finding: Finding; execution: Pick<Execution, 'run' | 'product'>; onInspect?: (target: string) => void
}) {
  const { policy_code: code, product_refs: refs } = finding
  if (!code && refs.length === 0) return null
  return (
    <div>
      <h5 className="mb-2 flex items-center gap-1.5 text-xs font-extrabold"><BookOpen size={14} aria-hidden="true" /> Cited requirements</h5>
      <div className="space-y-2">
        {code && <PolicyReference code={code} policy={execution.run.policies[code]}
          onInspect={onInspect ? () => onInspect(`policy:${code}`) : undefined} />}
        {refs.map((reference) => <ProductReference key={reference} reference={reference} product={execution.product} />)}
      </div>
    </div>
  )
}

type AssessmentProps = { coverage?: Coverage; onLocate?: LocateEvidence; onInspect?: () => void }

function RequirementLabel({ label, coverage }: { label: ReactNode; coverage?: Coverage }) {
  return (
    <span className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-1.5">
      <span className="min-w-0 break-words">{label}</span>
      {coverage && <span className={`pill ${coverageStyles[coverage.status]}`}>{coverageLabels[coverage.status]}</span>}
    </span>
  )
}

function RequirementAssessment({ coverage, onLocate }: AssessmentProps) {
  if (!coverage || !onLocate) return null
  return (
    <div className="mt-3 space-y-2 border-t border-line pt-3">
      <h5 className="text-xs font-extrabold">Automated assessment</h5>
      <p className="text-sm text-muted">{coverage.explanation}</p>
      {coverage.evidence.length > 0 && <EvidenceList evidence={coverage.evidence} onLocate={onLocate} />}
    </div>
  )
}

export function PolicyReference({ code, policy, coverage, onLocate, onInspect }: { code: string; policy?: PolicySnapshot } & AssessmentProps) {
  return (
    <details className="review-disclosure rounded-md border border-line">
      <summary><RequirementLabel coverage={coverage} label={<><span className="text-brand-800">{code}</span>{policy && ` · ${policy.title} · Revision ${policy.revision}`}</>} /></summary>
      <div className="break-words border-t border-line px-3 py-3 text-sm leading-relaxed">
        {policy ? <>
          <p className="text-xs font-bold text-muted">{fieldName(policy.kind)} policy · Revision {policy.revision}</p>
          <p className="mt-1">{policy.requirement}</p>
          <p className="mt-2 text-xs text-muted"><PolicySource source={policy.source} /></p>
          {policy.revision_id && <LibraryRevisionLink path={catalogPath('policies', policy.revision_id, undefined, true)} revision={policy.revision} />}
        </> : <p className="text-muted">Policy details are unavailable for this attempt.</p>}
        <RequirementAssessment coverage={coverage} onLocate={onLocate} />
        {onInspect && <button type="button" className="mt-3 text-left font-bold text-brand-800 underline underline-offset-2"
          onClick={onInspect}>Inspect or correct this assessment</button>}
      </div>
    </details>
  )
}

export function ProductReference({ reference, product, coverage, onLocate, onInspect }: { reference: string; product: ProductSnapshot } & AssessmentProps) {
  const [type, key] = reference.split(':', 2)
  const term = type === 'term' && key ? product.terms[key] : undefined
  const copies = type === 'claim' ? product.claims : type === 'disclosure' ? product.disclosures : undefined
  const copy = key ? copies?.[key] : undefined
  const label = type === 'claim' && key && product.claims[key]
    ? claimStatus[product.claims[key].status ?? 'approved']
    : type === 'disclosure' ? 'Required disclosure' : type === 'term' ? 'Approved term' : 'Product reference'
  return (
    <details className="review-disclosure rounded-md border border-line">
      <summary><RequirementLabel coverage={coverage} label={<><span className="text-brand-800">{label}</span> · {fieldName(key ?? reference)} · Revision {product.revision}</>} /></summary>
      <div className="break-words border-t border-line px-3 py-3 text-sm leading-relaxed">
        <p className="text-xs font-bold text-muted">{product.name} · Revision {product.revision}</p>
        {term ? <p className="mt-1">{formatTerm(term)}</p> : copy ? (
          <>
            <p className="mt-1">“{copy.text}”</p>
            {copy.condition && <p className="mt-2 text-xs text-muted">{copy.condition}</p>}
          </>
        ) : <p className="mt-1 text-muted">This reference is unavailable in the captured revision.</p>}
        {product.id && <LibraryRevisionLink path={catalogPath('products', product.id, reference, true)} revision={product.revision} />}
        <RequirementAssessment coverage={coverage} onLocate={onLocate} />
        {onInspect && <button type="button" className="mt-3 text-left font-bold text-brand-800 underline underline-offset-2"
          onClick={onInspect}>Inspect or correct this assessment</button>}
      </div>
    </details>
  )
}

function LibraryRevisionLink({ path, revision }: { path: string; revision: number }) {
  const { pathname, search, state } = useLocation()
  return (
    <Link to={path} state={{ returnToReview: pathname + search, reviewState: state }}
      className="mt-2 inline-flex items-center gap-1.5 text-xs font-extrabold text-brand-800 underline-offset-2 hover:underline">
      Open revision {revision} in policy library
      <ArrowRight size={13} aria-hidden="true" />
    </Link>
  )
}
