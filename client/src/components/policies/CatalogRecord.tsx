import { ArrowLeft, Archive, FilePenLine, History } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { api, type CatalogHistory, type CatalogPolicy, type CatalogProduct, type CatalogRevision, type Credential } from '../../api'
import { RequestError } from '../RequestError'
import { channelNames } from '../ReviewStatus'
import { formatTimestamp } from '../review/reviewDetails'
import {
  catalogEndpoint, type CatalogKind, catalogPath, organizationLabels, policyKinds, productCategories, productReferences,
} from './catalog'
import { PolicyEditor, ProductEditor } from './CatalogEditor'
import { PolicySource } from './PolicySource'

export function CatalogRecord({ detail, kind, reference, cited, edit, publisher, onPublished }: {
  detail: CatalogHistory
  kind: CatalogKind
  reference?: string
  cited: boolean
  edit: boolean
  publisher?: Credential
  onPublished: (revision: CatalogRevision, retired?: boolean) => void
}) {
  const { record, history } = detail
  const navigate = useNavigate()
  const { state } = useLocation()
  const policy = 'requirement' in record ? record : undefined
  const product = 'terms' in record ? record : undefined
  const latest = history[0]?.id === record.id
  const editable = latest ? publisher : undefined
  const path = catalogPath(kind, record.id, reference, cited)

  if (edit && editable) {
    const props = { credential: editable, onPublished, cancelPath: path }
    return policy ? <PolicyEditor {...props} record={policy} /> : <ProductEditor {...props} record={product} />
  }

  return (
    <article className="panel">
      <header className="space-y-4 border-b border-line p-4 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 space-y-2.5">
            <div className="flex flex-wrap items-center gap-2">
              <span className="pill bg-brand-50 text-brand-950">{policy ? policyKinds[policy.kind] : 'Financial product'}</span>
              {latest && policy?.active !== false && <span className="pill bg-slate-100 text-ink">Current</span>}
              {!latest && <span className="pill bg-slate-100 text-ink">Historical revision</span>}
              {policy?.active === false && <span className="pill bg-amber-50 text-amber-900">Retired</span>}
            </div>
            <h2 className="break-words text-2xl font-extrabold tracking-tight">{policy?.title ?? product?.name}</h2>
            <p className="break-words text-sm font-bold text-muted">{record.code} · Revision {record.revision}</p>
            <p className="text-xs text-muted">Published {formatTimestamp(record.created_at)}</p>
          </div>
          {editable && <div className="flex flex-wrap gap-2">
            <Link to={path + '&edit=1'} className="button button-primary">
              <FilePenLine size={16} aria-hidden="true" />
              {product ? 'Update product' : policy?.active ? 'New policy revision' : 'Publish active revision'}
            </Link>
            {policy?.active && <RetirePolicy credential={editable} policy={policy} onRetired={(revision) => onPublished(revision, true)} />}
          </div>}
        </div>
        <div className="flex flex-wrap items-end justify-between gap-3 rounded-lg bg-canvas px-3 py-2.5">
          <label className="field-label w-full sm:w-auto">
            <span className="inline-flex items-center gap-2"><History size={15} aria-hidden="true" /> Revision history</span>
            <select className="field" value={record.id} onChange={(event) => navigate(catalogPath(kind, event.target.value), { state })}>
              {history.map(({ id, revision }, index) => (
                <option value={id} key={id}>Revision {revision}{index === 0 ? ' · Latest' : ''}</option>
              ))}
            </select>
          </label>
          {cited && <p className="pb-1 text-sm font-bold text-brand-800">This is the revision cited in the review.</p>}
        </div>
      </header>
      <div className="p-4 sm:p-6">
        {policy && <PolicyContent policy={policy} />}
        {product && <ProductContent product={product} reference={reference} />}
      </div>
    </article>
  )
}

export function CatalogBreadcrumb() {
  const { state } = useLocation()
  const returnTo: unknown = state?.returnToReview
  return (
    <nav aria-label="Catalog navigation" className="mb-4 flex flex-wrap items-center gap-4 text-sm font-extrabold text-brand-800">
      {typeof returnTo === 'string' && /^\/reviews\/[0-9a-f-]{36}(?:\?|$)/i.test(returnTo) && (
        <Link to={returnTo} state={state.reviewState} className="inline-flex items-center gap-1.5 hover:underline">
          <ArrowLeft size={16} aria-hidden="true" /> Back to review
        </Link>
      )}
      <Link to="/policies" className="inline-flex items-center gap-1.5 hover:underline">
        <ArrowLeft size={16} aria-hidden="true" /> Back to library
      </Link>
    </nav>
  )
}

function PolicyContent({ policy }: { policy: CatalogPolicy }) {
  return (
    <div className="space-y-5 break-words">
      <section>
        <h3 className="text-base font-extrabold">Requirement</h3>
        <p className="mt-2 whitespace-pre-wrap text-sm leading-6">{policy.requirement}</p>
      </section>
      <section>
        <h3 className="text-base font-extrabold">Source</h3>
        <p className="mt-2 text-sm leading-6"><PolicySource source={policy.source} /></p>
      </section>
      <dl className="grid gap-3 rounded-lg border border-line bg-slate-50/60 p-3 text-sm sm:grid-cols-3 sm:p-4">
        <div><dt className="font-extrabold">Products</dt><dd className="mt-1 text-muted">{policy.category ? productCategories[policy.category] : 'All products'}</dd></div>
        <div><dt className="font-extrabold">Channel</dt><dd className="mt-1 text-muted">{policy.channel ? channelNames[policy.channel] : 'All channels'}</dd></div>
        <div><dt className="font-extrabold">Organization</dt><dd className="mt-1 text-muted">{policy.organization_kind ? organizationLabels[policy.organization_kind] : 'All organizations'}</dd></div>
      </dl>
    </div>
  )
}

const groups = [
  { key: 'products', title: 'Approved product terms' },
  { key: 'claims', title: 'Marketing claims' },
  { key: 'disclosures', title: 'Required disclosures' },
] as const

function ProductContent({ product, reference }: { product: CatalogProduct; reference?: string }) {
  const items = productReferences(product)
  const selected = items.find((item) => item.reference === reference)
  const sections = selected
    ? [...groups].sort((a, b) => Number(b.key === selected.group) - Number(a.key === selected.group)) : groups
  return (
    <div className="space-y-5">
      <p className="text-sm font-bold text-muted">Product category · {productCategories[product.category]}</p>
      {sections.map(({ key, title }) => {
        const entries = items.filter((item) => item.group === key)
          .sort((a, b) => Number(b === selected) - Number(a === selected) || a.title.localeCompare(b.title))
        return (
          <section key={key} className="space-y-2" aria-labelledby={key + '-entries'}>
            <h3 id={key + '-entries'} className="text-base font-extrabold">{title}</h3>
            {!entries.length && <p className="text-sm text-muted">No entries in this revision.</p>}
            <ul className="space-y-2">
              {entries.map((item) => {
                const restricted = 'status' in item && item.status === 'restricted'
                return (
                  <li key={item.reference} className={`rounded-lg border px-3.5 py-3 ${item === selected ? 'border-brand-300 bg-brand-50/60' : 'border-line'}`}>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h4 className="break-words text-sm font-extrabold">{item.title}</h4>
                      {key === 'claims' && <span className={`pill ${restricted ? 'bg-amber-50 text-amber-900' : 'bg-brand-50 text-brand-950'}`}>{item.label}</span>}
                    </div>
                    <p className="mt-1 whitespace-pre-wrap break-words text-sm leading-6">{item.text}</p>
                    {item.condition && <p className="mt-1 whitespace-pre-wrap break-words text-sm text-muted">{item.condition}</p>}
                  </li>
                )
              })}
            </ul>
          </section>
        )
      })}
    </div>
  )
}

function RetirePolicy({ credential, policy, onRetired }: {
  credential: Credential; policy: CatalogPolicy; onRetired: (revision: CatalogRevision) => void
}) {
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<unknown>()
  const inFlight = useRef(false)

  async function retire() {
    if (inFlight.current) return
    inFlight.current = true
    setBusy(true)
    setError(undefined)
    try {
      const revision = await api<CatalogRevision>(credential, `${catalogEndpoint}/policies/${encodeURIComponent(policy.code)}/retire`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ expected_revision: policy.revision }),
      })
      onRetired(revision)
    } catch (error) {
      setError(error)
    } finally {
      inFlight.current = false
      setBusy(false)
    }
  }

  if (!confirm) return <button type="button" className="button" onClick={() => setConfirm(true)}><Archive size={16} aria-hidden="true" /> Retire policy</button>

  return (
    <div className="w-full space-y-2 rounded-lg border border-line bg-canvas p-3 text-sm">
      <p className="font-bold">Retire {policy.code}?</p>
      <p className="text-muted">Future reviews will omit this policy. Previous revisions stay in the library.</p>
      {error !== undefined && <RequestError error={error} />}
      <div className="flex flex-wrap gap-2">
        <button type="button" className="button button-compact" disabled={busy} onClick={() => void retire()}>
          {busy ? 'Retiring…' : 'Confirm retirement'}
        </button>
        <button type="button" className="button button-compact" disabled={busy} onClick={() => { setConfirm(false); setError(undefined) }}>Cancel</button>
      </div>
    </div>
  )
}
