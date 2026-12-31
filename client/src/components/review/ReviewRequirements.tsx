import { ArrowRight } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'
import type { Execution, PolicySnapshot, ProductSnapshot } from '../../api'
import { catalogPath, claimStatus, formatTerm } from '../policies/catalog'
import { fieldName } from './reviewDetails'

export function ReviewRequirements({ execution }: { execution: Execution }) {
  const { product, run } = execution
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
        {policies.map(([code, policy]) => <PolicyReference key={code} code={code} policy={policy} />)}
        {!policies.length && <p className="text-sm text-muted">No policies were captured for this attempt.</p>}
      </section>
      {productGroups.filter(({ keys }) => keys.length).map(({ type, title, keys }) => (
        <section key={type} aria-labelledby={`approved-${type}`} className="space-y-2">
          <h4 id={`approved-${type}`} className="text-sm font-extrabold">{title}</h4>
          {keys.sort().map((key) => <ProductReference key={key} reference={`${type}:${key}`} product={product} />)}
        </section>
      ))}
    </div>
  )
}

export function PolicyReference({ code, policy }: { code: string; policy?: PolicySnapshot }) {
  return (
    <details className="review-disclosure rounded-md border border-line">
      <summary><span className="min-w-0 break-words"><span className="text-brand-800">{code}</span>{policy && ` · ${policy.title} · Revision ${policy.revision}`}</span></summary>
      <div className="break-words border-t border-line px-3 py-3 text-sm leading-relaxed">
        {policy ? <>
          <p className="text-xs font-bold text-muted">{fieldName(policy.kind)} policy · Revision {policy.revision}</p>
          <p className="mt-1">{policy.requirement}</p>
          <p className="mt-2 text-xs text-muted">{policy.source}</p>
          {policy.revision_id && <LibraryRevisionLink path={catalogPath('policies', policy.revision_id, undefined, true)} revision={policy.revision} />}
        </> : <p className="text-muted">Policy details are unavailable for this attempt.</p>}
      </div>
    </details>
  )
}

export function ProductReference({ reference, product }: { reference: string; product: ProductSnapshot }) {
  const [type, key] = reference.split(':', 2)
  const term = type === 'term' && key ? product.terms[key] : undefined
  const copies = type === 'claim' ? product.claims : type === 'disclosure' ? product.disclosures : undefined
  const copy = key ? copies?.[key] : undefined
  const label = type === 'claim' && key && product.claims[key]
    ? claimStatus[product.claims[key].status ?? 'approved']
    : type === 'disclosure' ? 'Required disclosure' : type === 'term' ? 'Approved term' : 'Product reference'
  return (
    <details className="review-disclosure rounded-md border border-line">
      <summary><span className="min-w-0 break-words"><span className="text-brand-800">{label}</span> · {fieldName(key ?? reference)} · Revision {product.revision}</span></summary>
      <div className="break-words border-t border-line px-3 py-3 text-sm leading-relaxed">
        <p className="text-xs font-bold text-muted">{product.name} · Revision {product.revision}</p>
        {term ? <p className="mt-1">{formatTerm(term)}</p> : copy ? (
          <>
            <p className="mt-1">“{copy.text}”</p>
            {copy.condition && <p className="mt-2 text-xs text-muted">{copy.condition}</p>}
          </>
        ) : <p className="mt-1 text-muted">This reference is unavailable in the captured revision.</p>}
        {product.id && <LibraryRevisionLink path={catalogPath('products', product.id, reference, true)} revision={product.revision} />}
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
