import { ArrowUpRight, LocateFixed } from 'lucide-react'
import type { Evidence } from '../../api'

export type LocateEvidence = (evidence: Evidence, trigger: HTMLButtonElement) => void

export function EvidenceList({ evidence, onLocate }: {
  evidence: Evidence[]; onLocate?: LocateEvidence
}) {
  return (
    <ul className="space-y-2">
      {evidence.map((item, index) => {
        const quote = <span className="min-w-0 flex-1">
          <span className="block break-words text-xs font-extrabold text-brand-800">{item.locator || 'Original asset'}</span>
          <span className="mt-1 block whitespace-pre-wrap break-words text-sm leading-relaxed text-ink">“{item.quote}”</span>
        </span>
        return <li key={index}>
          {onLocate ? <button type="button" onClick={(event) => onLocate(item, event.currentTarget)} className="evidence-link group">
            <LocateFixed size={15} className="mt-0.5 shrink-0 text-brand-700" aria-hidden="true" />
            {quote}
            <ArrowUpRight size={15} className="shrink-0 text-brand-700 group-hover:text-brand-950" aria-hidden="true" />
          </button> : <blockquote className="rounded-md border border-line bg-slate-50/70 px-3 py-2.5">{quote}</blockquote>}
        </li>
      })}
    </ul>
  )
}
