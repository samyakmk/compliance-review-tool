import { ArrowUpRight, ClipboardList, ListFilter, Search, Timer, TriangleAlert } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { reviewPath, type Submission } from '../api'
import { PageHeading } from '../components/PageHeading'
import { RequestError } from '../components/RequestError'
import { ReviewMetrics } from '../components/ReviewMetrics'
import { ProgressMeter } from '../components/ReviewProgress'
import { channelNames, formatDate, ReviewStatus, SeverityBadge, submissionStatus } from '../components/ReviewStatus'
import { useSession } from '../components/Session'
import { useResource } from '../useResource'

const statuses = ['Needs review', 'Escalated', 'Automation failed', 'Processing', 'Queued', 'Submitted', 'Changes requested', 'Approved']
const severityRanks = { high: 3, medium: 2, low: 1 }
const waiting = (row: Submission) => row.run_status === 'queued' || row.run_status === 'running'
const actionNeeded = (row: Submission) => (!row.outcome && !waiting(row)) || row.outcome === 'escalated'
const urgency = (row: Submission) => row.outcome && row.outcome !== 'escalated' ? 2 : waiting(row) ? 1 : 0

function deadlineOrder(a: Submission, b: Submission) {
  return (a.due_on ?? '9999-12-31').localeCompare(b.due_on ?? '9999-12-31')
}

function newest(a: Submission, b: Submission) {
  return Date.parse(b.submitted_at) - Date.parse(a.submitted_at)
}

function priority(a: Submission, b: Submission) {
  return urgency(a) - urgency(b)
    || (b.severity ? severityRanks[b.severity] : 0) - (a.severity ? severityRanks[a.severity] : 0)
    || deadlineOrder(a, b)
    || newest(a, b)
}

export function ReviewQueue() {
  return (
    <div className="page">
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

  if (!data) {
    return error !== undefined
      ? <RequestError error={error} retry={refresh} />
      : <p className="panel p-6 text-sm text-muted" role="status">Loading submissions…</p>
  }

  const needle = query.trim().toLowerCase()
  const rows = data.filter((row) =>
    (!needle || [row.title, row.product_name, row.organization_name, row.reviewer_name ?? '', channelNames[row.channel], row.id]
      .some((value) => value.toLowerCase().includes(needle)))
    && (!status || submissionStatus(row) === status)
    && (!product || row.product_id === product)
    && (!severity || row.severity === severity || (severity === 'none' && row.run_status === 'succeeded' && !row.severity)),
  ).sort(sort === 'deadline' ? (a, b) => deadlineOrder(a, b) || newest(a, b) : sort === 'newest' ? newest : priority)
  const products = [...new Map(data.map((row) => [row.product_id, row.product_name]))]
    .sort(([, a], [, b]) => a.localeCompare(b))
  const counts = [
    { label: 'Needs attention', count: data.filter(actionNeeded).length, icon: ClipboardList },
    { label: 'High severity', count: data.filter((row) => row.severity === 'high').length, icon: TriangleAlert },
    { label: 'In automation', count: data.filter(waiting).length, icon: Timer },
  ]

  return (
    <>
      <div className="mb-5 grid grid-cols-1 gap-3 sm:grid-cols-3">
        {counts.map(({ label, count, icon: Icon }) => (
          <div key={label} className="panel flex items-center gap-3 px-4 py-3.5">
            <span className="panel-icon"><Icon size={18} aria-hidden="true" /></span>
            <dl>
              <dt className="text-xs font-bold text-muted">{label}</dt>
              <dd className="text-xl font-extrabold tabular-nums">{count}</dd>
            </dl>
          </div>
        ))}
      </div>
      {error !== undefined && <div className="mb-4"><RequestError error={error} retry={refresh} /></div>}
      <section className="panel overflow-hidden" aria-labelledby="submissions-heading">
        <header className="panel-header border-b border-line">
          <span className="panel-icon"><ListFilter size={18} aria-hidden="true" /></span>
          <h2 id="submissions-heading" className="panel-title">Submissions</h2>
          <span className="ml-auto text-xs font-bold tabular-nums text-muted" role="status">{rows.length} of {data.length}</span>
        </header>
        <div className="grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-[minmax(220px,1.5fr)_repeat(4,minmax(0,1fr))]">
          <label className="field-label">
            Search
            <span className="relative block">
              <Search size={15} aria-hidden="true" className="pointer-events-none absolute left-3 top-3.5 text-muted" />
              <input type="search" className="field pl-9" value={query} onChange={(event) => change('q', event.target.value)} placeholder="Campaign, team or reviewer" />
            </span>
          </label>
          <label className="field-label">
            Status
            <select className="field" value={status} onChange={(event) => change('status', event.target.value)}>
              <option value="">All statuses</option>
              {statuses.map((label) => <option key={label}>{label}</option>)}
            </select>
          </label>
          <label className="field-label">
            Product
            <select className="field" value={product} onChange={(event) => change('product', event.target.value)}>
              <option value="">All products</option>
              {products.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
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
        {rows.length ? (
          <div className="overflow-x-auto" tabIndex={0} role="region" aria-label="Submission results">
            <table className="data-table queue-table min-w-[890px]">
              <thead>
                <tr>
                  {['Campaign', 'Submitting organization', 'Severity', 'Status', 'Review progress', 'Reviewer', 'Deadline'].map((label) => (
                    <th key={label} scope="col">{label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => <QueueRow key={row.id} row={row} returnTo={`/queue${params.size ? `?${params}` : ''}`} />)}
              </tbody>
            </table>
          </div>
        ) : (
          <div className="border-t border-line px-5 py-10 text-center">
            <h3 className="font-extrabold">{filtered ? 'No submissions match your filters' : 'No submissions yet'}</h3>
            <p className="mt-1 text-sm text-muted">{filtered ? 'Try a different search or clear your filters.' : 'New marketing submissions will appear here as soon as they are received.'}</p>
            {filtered && <button className="button mt-4" type="button" onClick={() => setParams({})}>Clear filters</button>}
          </div>
        )}
      </section>
    </>
  )
}

function QueueRow({ row, returnTo }: { row: Submission; returnTo: string }) {
  const overdue = row.due_on && !row.outcome && new Date(`${row.due_on}T23:59:59.999`) < new Date()
  return (
    <tr className="hover:bg-canvas/60">
      <td className="min-w-40 break-words">
        <Link to={reviewPath(row.id)} state={{ returnTo }} className="inline-flex items-center gap-1.5 font-extrabold text-brand-800 hover:underline">
          {row.title} <ArrowUpRight size={14} className="shrink-0" aria-hidden="true" />
        </Link>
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
      <td><ProgressMeter status={row.run_status} completed={row.completed_steps} total={row.total_steps} /></td>
      <td className="text-xs font-semibold">{row.reviewer_name ?? <span className="text-muted">Unassigned</span>}</td>
      <td className="whitespace-nowrap text-xs font-semibold">
        {row.due_on ? <time dateTime={row.due_on}>{formatDate(row.due_on)}</time> : <span className="text-muted">No deadline</span>}
        {overdue && <p className="mt-1 text-rose-800">Overdue</p>}
      </td>
    </tr>
  )
}
