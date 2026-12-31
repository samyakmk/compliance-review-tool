import { useRef, useState, type FormEvent } from 'react'
import { api, type FindingOverride } from '../../api'
import { RequestError } from '../RequestError'
import { useSession } from '../Session'

export function FindingOverrideForm({ versionId, findingId, override, refresh }: {
  versionId: string
  findingId: string
  override?: FindingOverride
  refresh: () => void
}) {
  const { credential } = useSession()
  const [reason, setReason] = useState('')
  const [draft, setDraft] = useState<{ expectedId: string | null; disposition: FindingOverride['disposition'] }>()
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<unknown>()
  const inFlight = useRef(false)
  const key = useRef<string | undefined>(undefined)
  const disposition = override?.disposition === 'dismissed' ? 'reinstated' : 'dismissed'
  const label = disposition === 'dismissed' ? 'Dismiss finding' : 'Reinstate finding'
  const [saved, setSaved] = useState<{ previousId: string | null }>()
  const overrideId = override?.id ?? null
  const pendingRefresh = saved?.previousId === overrideId
  const stale = draft !== undefined && draft.expectedId !== overrideId

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!credential || inFlight.current || !reason.trim() || !draft || pendingRefresh || stale) return
    inFlight.current = true
    key.current ??= crypto.randomUUID()
    setSaving(true)
    setError(undefined)
    try {
      await api<FindingOverride>(credential, `/api/versions/${versionId}/findings/${findingId}/overrides`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Idempotency-Key': key.current },
        body: JSON.stringify({ disposition: draft.disposition, reason: reason.trim(), expected_override_id: draft.expectedId }),
      })
      setSaved({ previousId: draft.expectedId })
      setReason('')
      setDraft(undefined)
      key.current = undefined
    } catch (error) {
      setError(error)
    } finally {
      refresh()
      inFlight.current = false
      setSaving(false)
    }
  }

  return (
    <div className="space-y-3">
      {saved && <p role="status" className="text-sm font-bold text-brand-800">Override recorded.</p>}
      {!draft ? (
        <button type="button" className="button button-compact" disabled={pendingRefresh}
          onClick={() => {
            setError(undefined)
            setSaved(undefined)
            key.current = undefined
            setDraft({ expectedId: overrideId, disposition })
          }}>{label}</button>
      ) : (
        <form className="space-y-3" onSubmit={(event) => void save(event)}>
          <label className="field-label">
            Override rationale
            <textarea className="field min-h-[80px] resize-y" value={reason} required maxLength={4000} disabled={saving}
              onChange={(event) => { setReason(event.target.value); key.current = undefined }} />
          </label>
          {stale && <p role="status" className="text-sm text-muted">This finding has a newer override. Close this form and review the current rationale.</p>}
          {error !== undefined && <RequestError error={error} />}
          <div className="flex flex-wrap gap-2">
            <button className="button button-primary button-compact" disabled={saving || stale || !reason.trim()}>
              {saving ? 'Saving…' : draft.disposition === 'dismissed' ? 'Dismiss finding' : 'Reinstate finding'}
            </button>
            <button type="button" className="button button-compact" disabled={saving}
              onClick={() => setDraft(undefined)}>Cancel</button>
          </div>
        </form>
      )}
    </div>
  )
}
