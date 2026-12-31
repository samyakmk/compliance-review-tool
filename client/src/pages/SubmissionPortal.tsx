import { CheckCircle2, ChevronRight, ClipboardList, Send, UploadCloud } from 'lucide-react'
import { useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { api, reviewPath, type Product, type Progress, type ReviewAccepted, type Run, type Submission } from '../api'
import { AssetUploadField, prepareAssets } from '../components/AssetUploadField'
import { PageHeading } from '../components/PageHeading'
import { RequestError } from '../components/RequestError'
import { SubmissionProgress } from '../components/ReviewProgress'
import { channelNames, formatDate, ReviewStatus } from '../components/ReviewStatus'
import { useSession } from '../components/Session'
import { SupportingMaterialField } from '../components/review/SupportingMaterial'
import { DemoAssetFields } from '../demo/DemoAssetFields'
import { attachDemoAsset } from '../demo/demoAssetFile'
import { DemoDraftButton } from '../demo/DemoDraftButton'
import { useDemoDraft, type CampaignDraft } from '../demo/demoDrafts'
import { useResource } from '../useResource'

export function SubmissionPortal() {
  return (
    <div className="page">
      <PageHeading title="Submission portal" description="Send marketing assets and campaign details to compliance."
        action={<a className="button" href="#my-submissions">My submissions</a>} />
      <SubmissionForm />
      <MySubmissions />
    </div>
  )
}

function MySubmissions() {
  const { credential, account } = useSession()
  const { data, error, refresh } = useResource<Submission[]>(credential, '/api/my/submissions', 5000)

  return (
    <section id="my-submissions" className="panel mt-5 scroll-mt-5">
      <header className="panel-header border-b border-line">
        <span className="panel-icon"><ClipboardList size={18} aria-hidden="true" /></span>
        <div>
          <h2 className="panel-title">My submissions</h2>
          <p className="mt-0.5 text-xs text-muted">{account?.organization_name}</p>
        </div>
      </header>
      {error !== undefined && <div className="p-4"><RequestError error={error} retry={refresh} /></div>}
      {!data && error === undefined && <p className="p-4 text-sm text-muted" role="status">Loading submissions…</p>}
      {data?.length === 0 && <p className="p-4 text-sm text-muted">Your organization’s submissions will appear here.</p>}
      {data && data.length > 0 && <ul className="divide-y divide-line">
        {data.map((row) => (
          <li key={row.id}>
            <Link className="flex items-center gap-3 px-4 py-3.5 transition-colors hover:bg-brand-50/60 focus-visible:-outline-offset-2 sm:px-5"
              to={reviewPath(row.id)} aria-labelledby={`submission-${row.id}`}>
              <div className="flex min-w-0 flex-1 flex-wrap items-center justify-between gap-2">
                <div className="min-w-0">
                  <p id={`submission-${row.id}`} className="break-words text-sm font-extrabold">{row.title}</p>
                  <p className="mt-1 text-xs text-muted">
                    {channelNames[row.channel]} · Version {row.version_number} · {formatDate(row.submitted_at)}
                  </p>
                </div>
                <ReviewStatus submission={row} />
              </div>
              <ChevronRight size={16} className="shrink-0 text-brand-800" aria-hidden="true" />
            </Link>
          </li>
        ))}
      </ul>}
    </section>
  )
}

function SubmissionForm() {
  const { credential, account } = useSession()
  const products = useResource<Product[]>(credential, '/api/products')
  const demo = credential && 'demoProfile' in credential
  const generation = useDemoDraft(credential)
  const [generatedCopy, setGeneratedCopy] = useState<string>()
  const [uploadError, setUploadError] = useState<unknown>()
  const [uploading, setUploading] = useState(false)
  const [receipt, setReceipt] = useState<{ accepted: ReviewAccepted; title: string; linksOnly: boolean }>()
  const pendingKey = useRef<string | undefined>(undefined)
  const inFlight = useRef(false)

  const formRef = useRef<HTMLFormElement>(null)

  function generate() {
    const form = formRef.current
    if (!form || inFlight.current) return
    const data = new FormData(form)
    void generation.generate<CampaignDraft>('campaign', {
      product_id: data.get('product_id') || null,
    }, (draft) => {
      const fields = { title: draft.title, product_id: draft.product_id, channel: draft.channel, audience: draft.audience,
        due_on: draft.due_on, purpose: draft.purpose }
      for (const [name, value] of Object.entries(fields)) {
        const field = form.elements.namedItem(name) as HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement
        field.value = value
        field.setCustomValidity('')
      }
      setGeneratedCopy(draft.creative)
      pendingKey.current = undefined
      setUploadError(undefined)
    })
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!credential || inFlight.current || generation.busy) return
    const form = new FormData(event.currentTarget)
    const title = String(form.get('title') ?? '').trim()
    const purpose = String(form.get('purpose') ?? '').trim()
    if (!title || !purpose) return

    form.set('title', title)
    form.set('audience', String(form.get('audience') ?? '').trim())
    const material = String(form.get('supporting_material') ?? '').trim()
    form.set('context', JSON.stringify({ purpose, ...(material ? { supporting_material: material } : {}) }))
    form.delete('purpose')
    form.delete('supporting_material')
    if (!form.get('due_on')) form.delete('due_on')

    pendingKey.current ??= crypto.randomUUID()
    inFlight.current = true
    setUploading(true)
    setUploadError(undefined)
    try {
      await attachDemoAsset(form, 'demo-campaign')
      const { linksOnly } = prepareAssets(form)
      const accepted = await api<ReviewAccepted>(credential, '/api/submissions', {
        method: 'POST',
        body: form,
        headers: { 'Idempotency-Key': pendingKey.current },
      })
      setReceipt({ accepted, title, linksOnly })
      pendingKey.current = undefined
    } catch (error) {
      setUploadError(error)
    } finally {
      inFlight.current = false
      setUploading(false)
    }
  }

  if (receipt) {
    return <SubmissionReceipt {...receipt} reset={() => { setGeneratedCopy(undefined); setReceipt(undefined) }} />
  }

  return (
    <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_280px]">
      <form ref={formRef} className="panel" onSubmit={(event) => void submit(event)} onChange={() => { pendingKey.current = undefined }}>
        <header className="panel-header flex-wrap border-b border-line">
          <span className="panel-icon"><UploadCloud size={19} aria-hidden="true" /></span>
          <div className="flex-1">
            <h2 className="panel-title">New submission</h2>
            <p className="mt-0.5 text-xs text-muted">Submitting for {account?.organization_name}</p>
          </div>
          <DemoDraftButton onClick={generate} busy={generation.busy} disabled={uploading || !products.data?.length}>
            Generate campaign
          </DemoDraftButton>
        </header>
        {demo && <span className="sr-only" role="status">{generatedCopy !== undefined && 'Campaign draft ready to edit.'}</span>}
        {generation.error !== undefined && (
          <div className="px-4 pt-4 sm:px-6">
            <RequestError error={generation.error} />
          </div>
        )}
        <fieldset disabled={uploading || generation.busy} className="grid min-w-0 gap-5 p-4 sm:grid-cols-2 sm:p-6">
          <label className="field-label sm:col-span-2">
            Campaign name
            <input name="title" className="field" placeholder="Spring personal loan campaign" maxLength={200} required pattern=".*\S.*" />
          </label>
          <div>
            <label className="field-label">
              Product
              <select name="product_id" className="field" defaultValue="" required disabled={!products.data?.length}>
                <option value="" disabled={!demo}>{products.data ? 'Select a product' : 'Loading products…'}</option>
                {products.data?.map((product) => <option key={product.id} value={product.id}>{product.name}</option>)}
              </select>
            </label>
            {products.error !== undefined && <div className="mt-2"><RequestError error={products.error} retry={products.refresh} /></div>}
            {products.data?.length === 0 && <p className="mt-2 text-xs text-muted">No products are available. Ask your ClearPath administrator to publish a product.</p>}
          </div>
          <label className="field-label">
            Channel
            <select name="channel" className="field" defaultValue="" required>
              <option value="" disabled>Select a channel</option>
              {Object.entries(channelNames).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          <label className="field-label">
            Target audience <span className="font-medium text-muted">(optional)</span>
            <input name="audience" className="field" placeholder="Existing customers" maxLength={200} />
          </label>
          <label className="field-label">
            Review deadline <span className="font-medium text-muted">(optional)</span>
            <input name="due_on" type="date" className="field min-h-[42px]" />
          </label>
          <label className="field-label sm:col-span-2">
            Campaign purpose
            <textarea name="purpose" className="field min-h-[90px] resize-y" placeholder="Where will the asset appear, and what action should customers take?" required maxLength={2000}
              onChange={(event) => event.target.setCustomValidity(event.target.value.trim() ? '' : 'Enter the campaign purpose.')} />
          </label>
          <div className="space-y-3 sm:col-span-2">
            <AssetUploadField onClearFiles={() => { pendingKey.current = undefined }}>
              {generatedCopy !== undefined && <DemoAssetFields copy={generatedCopy} onChange={setGeneratedCopy}
                onUseFile={() => { pendingKey.current = undefined; setGeneratedCopy(undefined) }} />}
            </AssetUploadField>
            <SupportingMaterialField />
          </div>
        </fieldset>
        <footer className="space-y-3 border-t border-line px-4 py-4 sm:px-6">
          {uploadError !== undefined && <RequestError error={uploadError} />}
          <div className="flex flex-wrap items-center gap-3">
            <button type="submit" className="button button-primary" disabled={uploading || generation.busy || !products.data?.length}>
              <Send size={16} aria-hidden="true" /> {uploading ? 'Uploading…' : 'Submit for review'}
            </button>
            {uploading && <p className="text-sm text-muted" role="status">Saving your submission.</p>}
          </div>
        </footer>
      </form>
      <aside className="panel p-5">
        <h2 className="panel-title">After you submit</h2>
        <ol className="mt-3 list-decimal space-y-2 pl-5 text-sm leading-6 text-muted">
          <li>ClearPath checks claims, product terms and disclosures in uploaded files.</li>
          <li>A reviewer opens any Google Drive links, inspects the evidence and records a decision.</li>
          <li>Open the submission link to check progress and see the decision.</li>
        </ol>
      </aside>
    </div>
  )
}

function SubmissionReceipt({ accepted, title, linksOnly, reset }: {
  accepted: ReviewAccepted; title: string; linksOnly: boolean; reset: () => void
}) {
  const { credential } = useSession()
  const attempts = useResource<Run[]>(credential, linksOnly ? null : `/api/versions/${accepted.version_id}/reviews`, 3500)
  const runId = attempts.data?.[0]?.id
  const path = runId && runId !== accepted.run_id
    ? `/api/versions/${accepted.version_id}/reviews/${runId}/progress`
    : accepted.progress_url
  const activeStatus = attempts.data?.[0]?.status ?? accepted.run_status
  const progress = useResource<Progress>(credential, linksOnly ? null : path, activeStatus === 'queued' || activeStatus === 'running' ? 1750 : 0)
  const status = progress.data?.run.status ?? activeStatus

  return (
    <section className="panel max-w-3xl">
      <header className="panel-header border-b border-line" aria-live="polite">
        <span className="panel-icon"><CheckCircle2 size={19} aria-hidden="true" /></span>
        <div>
          <h2 className="panel-title">Submission received</h2>
          <p className="mt-0.5 break-words text-sm text-muted">{title}</p>
        </div>
      </header>
      <div className="space-y-4 p-5 sm:p-6">
        {attempts.error !== undefined && <RequestError error={attempts.error} retry={attempts.refresh} />}
        {progress.error !== undefined && <RequestError error={progress.error} retry={progress.refresh} />}
        <SubmissionProgress status={status} linksOnly={linksOnly}
          completed={progress.data?.steps.filter(({ status }) => status === 'succeeded').length ?? 0}
          total={progress.data?.total_steps ?? 7} />
      </div>
      <footer className="flex flex-wrap gap-3 border-t border-line p-5 sm:px-6">
        <Link className="button button-primary" to={reviewPath(accepted.submission_id)}>Track this submission <ChevronRight size={16} aria-hidden="true" /></Link>
        <button className="button" type="button" onClick={reset}>Start another submission</button>
      </footer>
    </section>
  )
}
