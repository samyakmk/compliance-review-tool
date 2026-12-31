import { useId } from 'react'

export function SupportingMaterialField({ initial }: { initial?: string }) {
  const id = useId()
  return <details className="rounded-lg border border-line p-3">
    <summary className="cursor-pointer text-sm font-bold">Add supporting material (optional)</summary>
    <label className="field-label mt-3" htmlFor={id}>Caption, companion copy, or terms excerpt</label>
    <textarea id={id} name="supporting_material" className="field mt-1 min-h-20 resize-y"
      maxLength={3000} defaultValue={initial} />
    <p className="mt-1 text-xs text-muted">Paste the text as it appears in the campaign.</p>
  </details>
}
