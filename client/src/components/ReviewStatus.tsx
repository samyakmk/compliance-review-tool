import type { Submission } from '../demo'

export function ReviewStatus({ status }: { status: Submission['status'] }) {
  const approved = status === 'Approved'

  return (
    <span className={`pill ${approved ? 'bg-brand-50 text-brand-800' : 'bg-amber-50 text-amber-900'}`}>
      <span className="size-1.5 rounded-full bg-current" aria-hidden="true" />
      {status}
    </span>
  )
}
