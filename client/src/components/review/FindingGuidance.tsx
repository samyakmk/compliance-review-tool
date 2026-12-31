import { Lightbulb } from 'lucide-react'
import type { Evidence } from '../../api'
import { EvidenceList, type LocateEvidence } from './EvidenceList'

export function FindingGuidance({ evidence, correction, approvedWording = [], verificationNote, onLocate,
  heading: Heading = 'h5', correctionLabel = 'Suggested correction' }: {
  evidence: Evidence[]
  correction: string
  approvedWording?: string[]
  verificationNote?: string
  onLocate?: LocateEvidence
  heading?: 'h4' | 'h5'
  correctionLabel?: string
}) {
  return (
    <>
      {evidence.length > 0 && <div>
        <Heading className="mb-2 text-xs font-extrabold">Asset evidence</Heading>
        <EvidenceList evidence={evidence} onLocate={onLocate} />
      </div>}
      {(correction || approvedWording.length > 0) && (
        <div className="rounded-md border border-brand-100 border-l-[3px] border-l-brand-700 bg-brand-50 px-3 py-3 text-brand-950">
          <Heading className="flex items-center gap-2 text-sm font-extrabold">
            <Lightbulb size={16} className="shrink-0 text-brand-700" aria-hidden="true" />
            {correctionLabel}
          </Heading>
          {correction && <p className="mt-1.5 whitespace-pre-wrap break-words text-sm leading-relaxed">{correction}</p>}
          {approvedWording.length > 0 && <div className={correction
            ? 'mt-2.5 space-y-1.5 border-t border-brand-100 pt-2.5' : 'mt-2 space-y-1.5'}>
            <p className="text-xs font-extrabold text-brand-800">Approved disclosure wording</p>
            {approvedWording.map((wording) => <blockquote key={wording}
              className="whitespace-pre-wrap break-words text-sm font-semibold leading-relaxed">“{wording}”</blockquote>)}
          </div>}
        </div>
      )}
      {verificationNote && <p className="text-xs leading-5 text-muted">{verificationNote}</p>}
    </>
  )
}
