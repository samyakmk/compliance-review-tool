import { Check, ChevronRight, ClipboardList, ListFilter, Search, Timer, TriangleAlert } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { reviewPath, type Submission } from '../api'
import { PageHeading } from '../components/PageHeading'
import { RequestError } from '../components/RequestError'
import { ReviewMetrics } from '../components/ReviewMetrics'
import { ProgressMeter } from '../components/ReviewProgress'
import { channelNames, formatDate, ReviewStatus, SeverityBadge, submissionStatus, submissionStatusStyles } from '../components/ReviewStatus'
import { useSession } from '../components/Session'
import { useResource } from '../useResource'

const statuses = Object.keys(submissionStatusStyles)
const severityRanks = { high: 3, medium: 2, low: 1 }
const waiting = (row: Submission) => !row.google_drive_only && (row.run_status === 'queued' || row.run_status === 'running')
const actionNeeded = (row: Submission) =>
  ((!row.outcome || row.approval_needs_review) && !waiting(row)) || row.outcome === 'escalated'
const urgency = (row: Submission) => actionNeeded(row) ? 0 : waiting(row) ? 1 : 2

const shortcuts = [
  { label: 'Needs attention', field: 'status', value: 'attention', matches: actionNeeded, icon: ClipboardList },
  { label: 'High severity', field: 'severity', value: 'high', matches: (row: Submission) => row.severity === 'high', icon: TriangleAlert },
  { label: 'In automation', field: 'status', value: 'automation', matches: waiting, icon: Timer },
] as const
const statusShortcuts = shortcuts.filter(({ field }) => field === 'status')

const columns = [
  { label: 'Campaign' },
  { label: 'Submitting organization', width: 'w-[17%]' },
  { label: 'Severity', width: 'w-[5.5rem]' },
  { label: 'Status', width: 'w-[10.5rem]' },
  { label: 'Review progress', width: 'w-40' },
  { label: 'Reviewer', width: 'w-28' },
  { label: 'Deadline', width: 'w-[8.5rem]' },
]

function deadlineOrder(a: Submission, b: Submission) {
  return (a.due_on ?? '9999-12-31').localeCompare(b.due_on ?? '9999-12-31')
}

function newest(a: Submission, b: Submission) {
  return Date.parse(b.submitted_at) - Date.parse(a.submitted_at)
}

function priority(a: Submission, b: Submission) {
  return urgency(a) - urgency(b)
    || Number(Boolean(b.approval_needs_review || b.catalog_stale)) - Number(Boolean(a.approval_needs_review || a.catalog_stale))
    || Number(Boolean(b.needs_verification)) - Number(Boolean(a.needs_verification))
    || (b.severity ? severityRanks[b.severity] : 0) - (a.severity ? severityRanks[a.severity] : 0)
    || deadlineOrder(a, b)
    || newest(a, b)
}

export function ReviewQueue() {
  return (
    <div className="page max-[359px]:px-2">
      <PageHeading title="Review queue" description="Prioritize incoming work and open a submission to review its evidence." />
      <ReviewMetrics />
      <Queue />
    </div>
  )
}

function Queue() {
  const { credential } = useSession()
  const { data, error, refresh } = useResource<Submission[]>(credential, '/api/submissions', 5000)
  const [params, setParams] = useSearchParams()
  const query = params.get('q') ?? ''
  const status = params.get('status') ?? ''
  const product = params.get('product') ?? ''
  const severity = params.get('severity') ?? ''
  const sort = params.get('sort') ?? ''
  const filtered = Boolean(query || status || product || severity)

  function change(key: string, value: string) {
    const next = new URLSearchParams(params)
    if (value) next.set(key, value)
    else next.delete(key)
    setParams(next, { replace: true })
  }

  function clearFilters() {
    const next = new URLSearchParams(params)
    for (const field of ['q', 'status', 'product', 'severity']) next.delete(field)
    setParams(next, { replace: true })
  }

  if (!data) {
    return error !== undefined
      ? <RequestError error={error} retry={refresh} />
      : <p className="panel p-6 text-sm text-muted" role="status">Loading submissions…</p>
  }

  const needle = query.trim().toLowerCase()
  const statusShortcut = statusShortcuts.find(({ value }) => value === status)
  const matchesStatus = (row: Submission) => !status || (statusShortcut ? statusShortcut.matches(row) : submissionStatus(row) === status)
  const matchesSeverity = (row: Submission) => !severity || row.severity === severity
    || (severity === 'none' && row.run_status === 'succeeded' && !row.severity)
  const matching = data.filter((row) =>
    (!needle || [row.title, row.product_name, row.organization_name, row.reviewer_name ?? '', channelNames[row.channel], row.id]
      .some((value) => value.toLowerCase().includes(needle)))
    && (!product || row.product_id === product),
  )
  const rows = matching.filter((row) => matchesStatus(row) && matchesSeverity(row))
    .sort(sort === 'deadline' ? (a, b) => deadlineOrder(a, b) || newest(a, b) : sort === 'newest' ? newest : priority)
  const products = [...new Map(data.map((row) => [row.product_id, row.product_name]))]
    .sort(([, a], [, b]) => a.localeCompare(b))

  return (
    <>
      <div className="mb-5 grid grid-cols-1 gap-3 sm:grid-cols-3" role="group" aria-label="Quick filters">
        {shortcuts.map(({ label, field, value, matches, icon: Icon }) => {
          const active = (field === 'status' ? status : severity) === value
          const otherFilter = field === 'status' ? matchesSeverity : matchesStatus
          const count = matching.filter((row) => matches(row) && otherFilter(row)).length
          return (
            <button key={value} type="button" className="panel filter-card flex items-center gap-3 px-4 py-3.5 text-left"
              aria-pressed={active} aria-controls="queue-results" onClick={() => change(field, active ? '' : value)}>
              <span className="panel-icon"><Icon size={18} aria-hidden="true" /></span>
              <span className="min-w-0 flex-1">
                <span className="block text-xs font-bold text-muted">{label}</span>
                <span className="block text-xl font-extrabold tabular-nums">{count}</span>
              </span>
              {active ? <Check size={16} className="shrink-0 text-brand-800" aria-hidden="true" />
                : <ListFilter size={16} className="shrink-0 text-muted" aria-hidden="true" />}
            </button>
          )
        })}
      </div>
      {error !== undefined && <div className="mb-4"><RequestError error={error} retry={refresh} /></div>}
      <section className="panel queue-panel overflow-hidden" aria-labelledby="submissions-heading">
        <header className="panel-header border-b border-line">
          <span className="panel-icon"><ListFilter size={18} aria-hidden="true" /></span>
          <h2 id="submissions-heading" className="panel-title">Submissions</h2>
          <div className="ml-auto flex shrink-0 flex-col items-end gap-x-3 gap-y-1 text-xs font-bold min-[400px]:flex-row min-[400px]:items-center">
            <span className="whitespace-nowrap tabular-nums text-muted" role="status">{rows.length} of {data.length}</span>
            <button type="button" className="text-brand-800 enabled:hover:underline disabled:opacity-50"
              disabled={!filtered} onClick={clearFilters}>Clear filters</button>
          </div>
        </header>
        <div className="queue-filters">
          <label className="field-label queue-search-filter">
            Search
            <span className="relative block">
              <Search size={15} aria-hidden="true" className="pointer-events-none absolute left-3 top-3.5 text-muted" />
              <input type="search" className="field pl-9" value={query} onChange={(event) => change('q', event.target.value)} placeholder="Title, team, reviewer" />
            </span>
          </label>
          <label className="field-label queue-product-filter">
            Product
            <select className="field" value={product} onChange={(event) => change('product', event.target.value)}
              title={products.find(([id]) => id === product)?.[1]}>
              <option value="">All products</option>
              {products.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
            </select>
          </label>
          <label className="field-label">
            Status
            <select className="field" value={status} onChange={(event) => change('status', event.target.value)}>
              <option value="">All statuses</option>
              {statusShortcuts.map(({ label, value }) => <option key={value} value={value}>{label}</option>)}
              {statuses.map((label) => <option key={label}>{label}</option>)}
            </select>
          </label>
          <label className="field-label">
            Severity
            <select className="field" value={severity} onChange={(event) => change('severity', event.target.value)}>
              <option value="">All severities</option>
              <option value="high">High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
              <option value="none">No findings</option>
            </select>
          </label>
          <label className="field-label">
            Sort by
            <select className="field" value={sort} onChange={(event) => change('sort', event.target.value)}>
              <option value="">Priority</option>
              <option value="deadline">Earliest deadline</option>
              <option value="newest">Newest submission</option>
            </select>
          </label>
        </div>
        <div id="queue-results">
          <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Submission results">
            <table className="data-table queue-table">
              <colgroup>
                {columns.map(({ label, width }) => <col key={label} className={width} />)}
              </colgroup>
              <thead>
                <tr>
                  {columns.map(({ label }) => (
                    <th key={label} scope="col">{label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => <QueueRow key={row.id} row={row} returnTo={`/queue${params.size ? `?${params}` : ''}`} />)}
              </tbody>
            </table>
          </div>
          {rows.length === 0 && (
            <div className="border-t border-line px-5 py-10 text-center">
              <h3 className="font-extrabold">{filtered ? 'No submissions match your filters' : 'No submissions yet'}</h3>
              <p className="mt-1 text-sm text-muted">{filtered ? 'Try a different search or clear your filters.' : 'New marketing submissions will appear here as soon as they are received.'}</p>
            </div>
          )}
        </div>
      </section>
    </>
  )
}

function QueueRow({ row, returnTo }: { row: Submission; returnTo: string }) {
  const overdue = row.due_on && actionNeeded(row) && new Date(`${row.due_on}T23:59:59.999`) < new Date()
  return (
    <tr className="queue-row">
      <td className="break-words">
        <Link to={reviewPath(row.id)} state={{ returnTo }} className="queue-row-link font-extrabold">{row.title}</Link>
        <div className="mt-1 text-xs leading-5 text-muted">{row.product_name} · {channelNames[row.channel]}</div>
      </td>
      <td>
        <p className="break-words font-semibold">{row.organization_name}</p>
        <p className="mt-1 text-xs text-muted">{row.organization_kind === 'affiliate' ? 'Affiliate partner' : 'Internal team'}</p>
      </td>
      <td>
        {row.severity ? <><SeverityBadge severity={row.severity} /><div className="mt-1 whitespace-nowrap text-xs text-muted">{row.finding_count} {row.finding_count === 1 ? 'finding' : 'findings'}</div></>
          : <span className="whitespace-nowrap text-xs text-muted">{row.run_status === 'succeeded' ? 'No findings' : '—'}</span>}
      </td>
      <td><ReviewStatus submission={row} /></td>
      <td>{row.google_drive_only ? <span className="text-xs text-muted">{row.outcome ? 'Decision recorded' : 'Google Drive links'}</span>
        : <ProgressMeter status={row.run_status} completed={row.completed_steps} total={row.total_steps} />}</td>
      <td className="break-words text-xs font-semibold">{row.reviewer_name ?? <span className="text-muted">Unassigned</span>}</td>
      <td className="whitespace-nowrap text-xs font-semibold">
        <div className="flex items-center justify-between gap-3">
          <div>
            {row.due_on ? <time dateTime={row.due_on}>{formatDate(row.due_on)}</time> : <span className="text-muted">No deadline</span>}
            {overdue && <p className="mt-1 text-rose-800">Overdue</p>}
          </div>
          <ChevronRight size={16} className="shrink-0 text-brand-800" aria-hidden="true" />
        </div>
      </td>
    </tr>
  )
}
