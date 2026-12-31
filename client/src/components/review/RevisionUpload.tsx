import { Send, UploadCloud } from 'lucide-react'
import { useRef, useState, type FormEvent } from 'react'
import { api, type ReviewAccepted, type SubmissionDetail } from '../../api'
import { DemoAssetFields } from '../../demo/DemoAssetFields'
import { attachDemoAsset } from '../../demo/demoAssetFile'
import { DemoDraftButton } from '../../demo/DemoDraftButton'
import { useDemoDraft } from '../../demo/demoDrafts'
import { AssetUploadField, prepareAssets } from '../AssetUploadField'
import { RequestError } from '../RequestError'
import { useSession } from '../Session'
import { SupportingMaterialField } from './SupportingMaterial'

export function RevisionUpload({ submission, onUploaded, refresh }: {
  submission: SubmissionDetail
  onUploaded: () => void
  refresh: () => void
}) {
  const { credential } = useSession()
  const [expandedPreference, setExpanded] = useState<boolean>()
  const expanded = expandedPreference ?? submission.outcome === 'changes_requested'
  const generation = useDemoDraft(credential)
  const [copy, setCopy] = useState<string>()
  const [uploading, setUploading] = useState(false)
  const [accepted, setAccepted] = useState(false)
  const [error, setError] = useState<unknown>()
  const inFlight = useRef(false)
  const key = useRef<string | undefined>(undefined)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!credential || inFlight.current || accepted || generation.busy) return
    const form = new FormData(event.currentTarget)
    form.set('title', submission.title)
    form.set('channel', submission.channel)
    form.set('audience', submission.audience)
    const context = { ...submission.campaign_context }
    const material = String(form.get('supporting_material') ?? '').trim()
    if (material) context.supporting_material = material
    else delete context.supporting_material
    form.set('context', JSON.stringify(context))
    form.delete('supporting_material')
    form.set('base_version_id', submission.version_id)
    inFlight.current = true
    setUploading(true)
    setError(undefined)
    try {
      await attachDemoAsset(form, 'demo-revision')
      prepareAssets(form)
      key.current ??= crypto.randomUUID()
      await api<ReviewAccepted>(credential, `/api/submissions/${submission.id}/versions`, {
        method: 'POST',
        headers: { 'Idempotency-Key': key.current },
        body: form,
      })
      setAccepted(true)
      onUploaded()
    } catch (error) {
      setError(error)
      refresh()
    } finally {
      inFlight.current = false
      setUploading(false)
    }
  }

  return (
    <section className="panel" aria-labelledby="revision-heading">
      <header className="panel-header flex-wrap">
        <span className="panel-icon"><UploadCloud size={18} aria-hidden="true" /></span>
        <div className="flex-1">
          <h2 id="revision-heading" className="panel-title">Submit a revision</h2>
          <p className="mt-0.5 text-xs text-muted">Include every file and link you want reviewed in the new version.</p>
        </div>
        <button type="button" className="button button-compact" aria-expanded={expanded} aria-controls="revision-form"
          disabled={uploading || accepted || generation.busy} onClick={() => setExpanded(!expanded)}>
          {expanded ? 'Hide form' : 'Revise submission'}
        </button>
      </header>
      <form hidden={!expanded} id="revision-form" onSubmit={(event) => void submit(event)}
        onChange={() => { key.current = undefined }} className="border-t border-line p-4 sm:p-5">
        <fieldset disabled={uploading || accepted || generation.busy} className="min-w-0 space-y-3">
          {submission.media_type && <DemoDraftButton busy={generation.busy} onClick={() => {
            void generation.generate<{ creative: string }>(`revisions/${submission.id}/${submission.version_id}`, {}, (draft) => {
              key.current = undefined
              setError(undefined)
              setCopy(draft.creative)
            })
          }}>Generate revised asset</DemoDraftButton>}
          {generation.error !== undefined && <RequestError error={generation.error} />}
          <AssetUploadField initialLinks={submission.google_drive_links} onClearFiles={() => { key.current = undefined }}>
            {copy !== undefined && <DemoAssetFields copy={copy} onChange={setCopy}
              image={submission.media_type?.startsWith('image/')}
              onUseFile={() => { key.current = undefined; setCopy(undefined) }} />}
          </AssetUploadField>
          <SupportingMaterialField initial={typeof submission.campaign_context.supporting_material === 'string'
            ? submission.campaign_context.supporting_material : undefined} />
          {error !== undefined && <RequestError error={error} />}
          <button type="submit" className="button button-primary">
            <Send size={16} aria-hidden="true" /> {uploading ? 'Submitting…' : 'Submit revision'}
          </button>
        </fieldset>
      </form>
    </section>
  )
}
