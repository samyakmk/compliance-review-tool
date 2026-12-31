import { Check, ChevronDown, CircleAlert, Clock3, LoaderCircle } from 'lucide-react'
import type { Execution, ExecutionStep, Run } from '../../api'
import { runLabels, stageNames } from '../ReviewProgress'
import { EvidenceList, type LocateEvidence } from './EvidenceList'
import { fieldName, formatTimestamp } from './reviewDetails'

export function ReviewExecution({ execution, attempts, stage, setStage, onLocate, onInspect }: {
  execution: Execution
  attempts?: Run[]
  stage: number | null
  setStage: (position: number | null) => void
  onLocate: LocateEvidence
  onInspect: (target: string) => void
}) {
  const { run, steps, product } = execution
  const byPosition = new Map(steps.map((step) => [step.position, step]))
  const parent = attempts?.find(({ id }) => id === run.retry_of_run_id)

  return (
    <div className="space-y-4">
      <section aria-label="Attempt details" className="rounded-lg border border-line bg-slate-50/70 p-3.5">
        <div className="flex flex-wrap items-center gap-2 text-sm font-extrabold">
          Attempt {run.attempt}
          <span className={`pill ${run.status === 'failed' ? 'bg-rose-100 text-rose-800' : run.status === 'succeeded' ? 'bg-brand-100 text-brand-800' : 'bg-slate-200 text-ink'}`}>
            {runLabels[run.status]}
          </span>
          {run.retry_of_run_id && <span className="pill border border-line bg-white text-muted">
            {parent ? `Retry of attempt ${parent.attempt}` : 'Automatic retry'}
          </span>}
        </div>
        <dl className="mt-3 grid grid-cols-2 gap-2.5 break-words text-xs">
          <RunField label="Queued" value={formatTimestamp(run.created_at)} />
          <RunField label="Engine" value={run.engine_version} />
          <RunField label="Started" value={run.started_at ? formatTimestamp(run.started_at) : 'Pending'} />
          <RunField label="Finished" value={run.finished_at ? formatTimestamp(run.finished_at) : 'Pending'} />
          <RunField label="Product revision" value={`${product.name} · Rev. ${product.revision}`} />
          <RunField label="Policy snapshot" value={`${Object.keys(run.policies).length} captured policies`} />
        </dl>
      </section>
      {run.error && <p className="rounded-lg border border-rose-100 bg-rose-50 p-3 text-sm text-rose-800">{run.error}</p>}
      <section aria-labelledby="stage-list-heading">
        <h3 id="stage-list-heading" className="mb-2.5 text-sm font-extrabold">Execution stages</h3>
        <ol className="space-y-2">
          {stageNames.map((title, index) => {
            const position = index + 1
            const step = byPosition.get(position)
            const open = stage === position
            const status = step?.status === 'succeeded' ? 'Complete' : step?.status === 'running' ? 'Running'
              : step?.status === 'failed' ? 'Failed' : run.finished_at ? 'Not run' : 'Pending'
            const Icon = step?.status === 'succeeded' ? Check : step?.status === 'running' ? LoaderCircle
              : step?.status === 'failed' ? CircleAlert : Clock3
            return (
              <li key={position} className={`finding-card ${open ? 'finding-card-open' : ''}`}>
                <h4>
                  <button type="button" className="review-row-button" aria-expanded={open} aria-controls={`stage-${position}`} onClick={() => setStage(open ? null : position)}>
                    <span className="grid size-7 shrink-0 place-items-center rounded-md bg-slate-100 text-xs font-extrabold tabular-nums text-muted">{position}</span>
                    <span className="min-w-0 flex-1 text-sm font-extrabold">{title}</span>
                    <span className={`inline-flex shrink-0 items-center gap-1 text-xs font-bold ${status === 'Complete' ? 'text-brand-800' : status === 'Failed' ? 'text-rose-800' : 'text-muted'}`}>
                      <Icon size={14} aria-hidden="true" /> <span className="sr-only min-[380px]:not-sr-only">{status}</span>
                    </span>
                    <ChevronDown size={15} className={`shrink-0 text-muted ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
                  </button>
                </h4>
                <div id={`stage-${position}`} hidden={!open} className="border-t border-line px-4 py-4">
                  {open && (step ? <StageDetails step={step} onLocate={onLocate} onInspect={() => onInspect(`stage:${position}`)} /> : (
                    <p className="text-sm text-muted">This stage has no recorded inputs or results.</p>
                  ))}
                </div>
              </li>
            )
          })}
        </ol>
      </section>
    </div>
  )
}

function RunField({ label, value }: { label: string; value: string }) {
  return <div className="min-w-0"><dt className="font-semibold text-muted">{label}</dt><dd className="mt-0.5 font-extrabold">{value}</dd></div>
}

function StageDetails({ step, onLocate, onInspect }: {
  step: ExecutionStep; onLocate: LocateEvidence; onInspect: () => void
}) {
  const payloads = [{ title: 'Stage inputs', data: step.inputs }, { title: 'Stage output', data: step.result }]
  return (
    <div className="space-y-4">
      <dl className="grid grid-cols-2 gap-3 text-xs">
        <RunField label="Started" value={formatTimestamp(step.started_at)} />
        <RunField label="Finished" value={step.finished_at ? formatTimestamp(step.finished_at) : 'Pending'} />
      </dl>
      {step.error && <div className="rounded-md bg-rose-50 p-3 text-sm text-rose-800">
        <h5 className="text-xs font-extrabold">Stage error</h5>
        <p className="mt-1 break-words">{step.error}</p>
      </div>}
      {payloads.map(({ title, data }) => (
        <div key={title}>
          <h5 className="mb-2 text-xs font-extrabold">{title}</h5>
          {data && Object.keys(data).length ? <StageData data={data} /> : <p className="text-xs text-muted">No data recorded.</p>}
        </div>
      ))}
      <div>
        <h5 className="mb-2 text-xs font-extrabold">Stage evidence <span className="ml-1 text-muted">{step.evidence.length}</span></h5>
        {step.evidence.length > 0 ? <EvidenceList evidence={step.evidence} onLocate={onLocate} />
          : <p className="text-xs text-muted">No asset evidence recorded.</p>}
      </div>
      <button type="button" className="button button-compact" onClick={onInspect}>Assess this stage</button>
    </div>
  )
}

function StageData({ data }: { data: Record<string, unknown> }) {
  return (
    <dl className="divide-y divide-line rounded-md border border-line bg-slate-50/70 text-xs">
      {Object.entries(data).map(([key, value]) => (
        <div key={key} className="grid min-w-0 grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-x-3 px-3 py-2">
          <dt className="break-words font-bold text-muted" title={key}>{fieldName(key)}</dt>
          <dd className="min-w-0 whitespace-pre-wrap break-words">
            {value !== null && typeof value === 'object'
              ? <details>
                <summary className="cursor-pointer font-bold text-brand-800">
                  {Array.isArray(value) ? `${value.length} ${value.length === 1 ? 'item' : 'items'}` : 'View fields'}
                </summary>
                <pre tabIndex={0} className="mt-2 max-h-60 overflow-auto whitespace-pre-wrap break-words rounded-md bg-white p-2 font-mono">{JSON.stringify(value, null, 2)}</pre>
              </details>
              : value === null ? <span className="text-muted">None</span> : String(value)}
          </dd>
        </div>
      ))}
    </dl>
  )
}
