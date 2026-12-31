import { ArrowRight, Plus, Search } from 'lucide-react'
import { useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'
import type { CatalogHistory, CatalogRevision, Category, PolicyCatalog } from '../api'
import { PageHeading } from '../components/PageHeading'
import { RequestError } from '../components/RequestError'
import { useSession } from '../components/Session'
import {
  catalogEndpoint, type CatalogKind, catalogPath, libraryCategories, type LibraryCategory, matchingEntries, productCategories,
} from '../components/policies/catalog'
import { PolicyEditor, ProductEditor } from '../components/policies/CatalogEditor'
import { CatalogBreadcrumb, CatalogRecord } from '../components/policies/CatalogRecord'
import { useResource } from '../useResource'

function catalogKind(value: string | null): CatalogKind | undefined {
  if (value === 'products' || value === 'policies') return value
}

export function PolicyLibrary() {
  const { account, credential } = useSession()
  const navigate = useNavigate()
  const location = useLocation()
  const [params] = useSearchParams()
  const publisher = account?.role === 'policy_admin' ? credential ?? undefined : undefined
  const kind = catalogKind(params.get('record'))
  const revision = kind ? params.get('revision') : null
  const newKind = publisher ? catalogKind(params.get('new')) : undefined
  const editorKind = newKind && !revision ? newKind : undefined
  const showDirectory = !revision && !editorKind
  const listing = useResource<PolicyCatalog>(credential, showDirectory ? catalogEndpoint : null)
  const detail = useResource<CatalogHistory>(credential, revision ? `${catalogEndpoint}/${kind}/${encodeURIComponent(revision)}` : null)
  const [group, setGroup] = useState<LibraryCategory>('all')
  const [query, setQuery] = useState('')
  const [category, setCategory] = useState<Category | ''>('')
  const [claimStatus, setClaimStatus] = useState<'approved' | 'restricted' | ''>('')
  const result = listing.data ? matchingEntries(listing.data, group, category, group === 'claims' ? claimStatus : '', query) : []
  const notice: unknown = location.state?.notice

  function published(kind: CatalogKind, revision: CatalogRevision, retired?: boolean) {
    listing.refresh()
    navigate(catalogPath(kind, revision.id), {
      replace: true,
      state: { notice: retired ? `Policy retired in revision ${revision.revision}.` : `Revision ${revision.revision} published.` },
    })
  }

  return (
    <div className="page">
      <PageHeading title="Policy library" description="Find approved product guidance, required disclosures, and the rules used in automated reviews."
        action={showDirectory && publisher && (
          <div className="flex flex-wrap gap-2">
            <Link className="button" to="/policies?new=products"><Plus size={16} aria-hidden="true" /> New product</Link>
            <Link className="button button-primary" to="/policies?new=policies"><Plus size={16} aria-hidden="true" /> New policy</Link>
          </div>
        )} />
      {!showDirectory && <CatalogBreadcrumb />}
      {typeof notice === 'string' && <p role="status" className="mb-4 rounded-lg border border-brand-100 bg-brand-50 p-3 text-sm font-bold text-brand-950">{notice}</p>}
      {editorKind && publisher && (editorKind === 'products' ? (
        <ProductEditor credential={publisher} cancelPath="/policies" onPublished={(revision) => published(editorKind, revision)} />
      ) : (
        <PolicyEditor credential={publisher} cancelPath="/policies" onPublished={(revision) => published(editorKind, revision)} />
      ))}
      {revision && kind && (
        detail.error !== undefined ? <RequestError error={detail.error} retry={detail.refresh} />
          : detail.data ? <CatalogRecord key={revision} detail={detail.data} kind={kind}
            reference={params.get('ref') ?? undefined} cited={params.get('cited') === '1'}
            publisher={publisher} edit={params.get('edit') === '1'}
            onPublished={(result, retired) => published(kind, result, retired)} />
            : <p role="status" className="text-sm text-muted">Loading revision…</p>
      )}
      {showDirectory && (
        <section className="panel" aria-label="Browse policy library">
          <div className="grid gap-3 p-4 sm:p-5 md:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <label className="field-label">Search the library
              <span className="relative block">
                <Search size={17} aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
                <input type="search" className="field pl-9" placeholder="Search names, codes, or guidance"
                  value={query} onChange={(event) => setQuery(event.target.value)} />
              </span>
            </label>
            <label className="field-label">Product category
              <select className="field" value={category} onChange={(event) => setCategory(event.target.value as Category | '')}>
                <option value="">All products</option>
                {Object.entries(productCategories).map(([key, name]) => <option value={key} key={key}>{name}</option>)}
              </select>
            </label>
          </div>
          <div role="group" aria-label="Library category" className="flex flex-wrap gap-x-5 border-y border-line bg-canvas px-4 sm:px-5">
            {(Object.keys(libraryCategories) as LibraryCategory[]).map((key) => (
              <button className="view-tab" type="button" key={key} aria-pressed={group === key} onClick={() => setGroup(key)}>
                {libraryCategories[key]}
              </button>
            ))}
          </div>
          {listing.error !== undefined && <div className="px-4 pt-4 sm:px-5"><RequestError error={listing.error} retry={listing.refresh} /></div>}
          {listing.data ? (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 sm:px-5">
                <p role="status" className="text-xs font-bold text-muted">{result.length} {result.length === 1 ? 'entry' : 'entries'}</p>
                {group === 'claims' && <label className="flex items-center gap-2 text-xs font-extrabold">Claim status
                  <select className="rounded-lg border border-line bg-white px-2 py-1.5 text-xs font-bold text-muted" value={claimStatus}
                    onChange={(event) => setClaimStatus(event.target.value as typeof claimStatus)}>
                    <option value="">All claims</option>
                    <option value="approved">Approved</option>
                    <option value="restricted">Restricted</option>
                  </select>
                </label>}
              </div>
              {result.length ? <ul className="divide-y divide-line border-t border-line">
                {result.map(({ record, title, code, label, description, path, retired, restricted }) => (
                  <li key={path}>
                    <Link className="grid gap-x-4 gap-y-2 p-4 hover:bg-brand-50/50 sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] sm:items-center sm:px-5" to={path}>
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <h2 className="break-words text-sm font-extrabold">{title}</h2>
                          {retired && <span className="pill bg-amber-50 text-amber-900">Retired</span>}
                        </div>
                        <p className="mt-1 break-words text-xs text-muted">{code} · Revision {record.revision}{code !== record.code && 'name' in record && ` · ${record.name}`}</p>
                      </div>
                      <div className="min-w-0">
                        <span className={`pill ${restricted ? 'bg-amber-50 text-amber-900' : 'bg-slate-100 text-ink'}`}>{label}</span>
                        <p className="mt-1 line-clamp-2 break-words text-xs leading-5 text-muted">{description}</p>
                      </div>
                      <ArrowRight size={16} aria-hidden="true" className="hidden text-brand-800 sm:block" />
                    </Link>
                  </li>
                ))}
              </ul> : <p className="border-t border-line p-5 text-sm text-muted">No entries match these filters.</p>}
            </>
          ) : listing.error === undefined && <p className="p-5 text-sm text-muted" role="status">Loading policy library…</p>}
        </section>
      )}
    </div>
  )
}
