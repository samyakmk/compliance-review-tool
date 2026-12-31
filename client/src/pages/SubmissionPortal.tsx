import { CheckCircle2, ChevronRight, FileText, Send, UploadCloud } from 'lucide-react'
import { useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router-dom'
import { api, reviewPath, type Product, type Progress, type ReviewAccepted, type Run } from '../api'
import { PageHeading } from '../components/PageHeading'
import { RequestError } from '../components/RequestError'
import { ProgressMeter, StepList } from '../components/ReviewProgress'
import { channelNames, formatSize } from '../components/ReviewStatus'
import { useSession } from '../components/Session'
import { useResource } from '../useResource'

const types = {
  pdf: 'application/pdf',
  png: 'image/png',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  txt: 'text/plain',
} as const

function mediaType(file: File) {
  const extension = file.name.split('.').at(-1)?.toLowerCase()
  const browserType = file.type.toLowerCase()
  if (Object.values(types).some((allowed) => allowed === browserType)) return browserType
  if (browserType && browserType !== 'application/octet-stream') return undefined
  if (extension && Object.hasOwn(types, extension)) return types[extension as keyof typeof types]
}

function validateFile(file: File | undefined) {
  if (!file) return 'Choose an asset to submit.'
  if (!file.size) return 'The file is empty. Choose a file with content.'
  if (file.size > 5 * 1024 * 1024) return 'The file exceeds the 5 MiB limit.'
  if (file.name.length > 255 || /[/\\]/.test(file.name)) return 'Choose a file with a valid filename of up to 255 characters.'
  if (!mediaType(file)) return 'Choose a PDF, PNG, JPEG or UTF-8 plain text file.'
}

export function SubmissionPortal() {
  return (
    <div className="page">
      <PageHeading title="Submission portal" description="Send a marketing asset and its campaign details to compliance." />
      <SubmissionForm />
    </div>
  )
}

function SubmissionForm() {
  const { profileId, account } = useSession()
  const products = useResource<Product[]>(profileId, '/api/products')
  const [file, setFile] = useState<File>()
  const [fileError, setFileError] = useState<string>()
  const [uploadError, setUploadError] = useState<unknown>()
  const [uploading, setUploading] = useState(false)
  const [receipt, setReceipt] = useState<{ accepted: ReviewAccepted; title: string }>()
  const pendingKey = useRef<string | undefined>(undefined)
  const inFlight = useRef(false)

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!profileId || inFlight.current) return
    const form = new FormData(event.currentTarget)
    const title = String(form.get('title') ?? '').trim()
    const purpose = String(form.get('purpose') ?? '').trim()
    const uploadType = file && mediaType(file)
    const validation = validateFile(file)
    setFileError(validation)
    if (validation || !file || !uploadType || !title || !purpose) return

    form.set('title', title)
    form.set('audience', String(form.get('audience') ?? '').trim())
    form.set('context', JSON.stringify({ purpose }))
    form.delete('purpose')
    if (!form.get('due_on')) form.delete('due_on')
    if (file.type !== uploadType) form.set('file', file.slice(0, file.size, uploadType), file.name)

    pendingKey.current ??= crypto.randomUUID()
    inFlight.current = true
    setUploading(true)
    setUploadError(undefined)
    try {
      const accepted = await api<ReviewAccepted>(profileId, '/api/submissions', {
        method: 'POST',
        body: form,
        headers: { 'Idempotency-Key': pendingKey.current },
      })
      setReceipt({ accepted, title })
      pendingKey.current = undefined
      setFile(undefined)
    } catch (error) {
      setUploadError(error)
    } finally {
      inFlight.current = false
      setUploading(false)
    }
  }

  if (receipt) {
    return <SubmissionReceipt accepted={receipt.accepted} title={receipt.title} reset={() => setReceipt(undefined)} />
  }

  return (
    <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_280px]">
      <form className="panel" onSubmit={(event) => void submit(event)} onChange={() => { pendingKey.current = undefined }}>
        <header className="panel-header border-b border-line">
          <span className="panel-icon"><UploadCloud size={19} aria-hidden="true" /></span>
          <div>
            <h2 className="panel-title">New submission</h2>
            <p className="mt-0.5 text-xs text-muted">Submitting for {account?.organization_name}</p>
          </div>
        </header>
        <fieldset disabled={uploading} className="grid min-w-0 gap-5 p-4 sm:grid-cols-2 sm:p-6">
          <label className="field-label sm:col-span-2">
            Campaign name
            <input name="title" className="field" placeholder="Spring personal loan campaign" maxLength={200} required pattern=".*\S.*" />
          </label>
          <div>
            <label className="field-label">
              Product
              <select name="product_id" className="field" defaultValue="" required disabled={!products.data?.length}>
                <option value="" disabled>{products.data ? 'Select a product' : 'Loading products…'}</option>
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
          <div className="rounded-lg border border-dashed border-slate-300 bg-canvas p-4 sm:col-span-2">
            <label className="field-label">
              Marketing asset
              <input name="file" type="file" accept=".pdf,.png,.jpg,.jpeg,.txt,application/pdf,image/png,image/jpeg,text/plain" required
                aria-describedby="upload-help" aria-invalid={Boolean(fileError)}
                className="field file:mr-3 file:rounded-md file:border-0 file:bg-brand-50 file:px-2.5 file:py-1 file:font-bold file:text-brand-800"
                onChange={(event) => {
                  const selected = event.target.files?.[0]
                  setFile(selected)
                  setFileError(selected ? validateFile(selected) : undefined)
                }} />
            </label>
            <p id="upload-help" className="mt-2 text-xs text-muted">One PDF, PNG, JPEG or UTF-8 text file, up to 5 MiB.</p>
            {fileError ? <p className="mt-2 text-sm font-semibold text-rose-800" role="alert">{fileError}</p> : file && (
              <p className="mt-3 flex items-center gap-2 break-all text-sm font-bold text-brand-800" role="status">
                <FileText size={16} className="shrink-0" aria-hidden="true" /> {file.name} · {formatSize(file.size)} · Ready to upload
              </p>
            )}
          </div>
        </fieldset>
        <footer className="space-y-3 border-t border-line px-4 py-4 sm:px-6">
          {uploadError !== undefined && <RequestError error={uploadError} />}
          <div className="flex flex-wrap items-center gap-3">
            <button type="submit" className="button button-primary" disabled={uploading || !products.data?.length || Boolean(fileError)}>
              <Send size={16} aria-hidden="true" /> {uploading ? 'Uploading…' : 'Submit for review'}
            </button>
            {uploading && <p className="text-sm text-muted" role="status">Saving the asset and starting automated checks.</p>}
          </div>
        </footer>
      </form>
      <aside className="panel p-5">
        <h2 className="panel-title">After you submit</h2>
        <ol className="mt-3 list-decimal space-y-2 pl-5 text-sm leading-6 text-muted">
          <li>ClearPath checks claims, product terms and disclosures.</li>
          <li>A compliance reviewer inspects the evidence and records a decision.</li>
          <li>Open the submission link to check progress and see the decision.</li>
        </ol>
      </aside>
    </div>
  )
}

function SubmissionReceipt({ accepted, title, reset }: {
  accepted: ReviewAccepted; title: string; reset: () => void
}) {
  const { profileId } = useSession()
  const attempts = useResource<Run[]>(profileId, `/api/versions/${accepted.version_id}/reviews`, 3500)
  const runId = attempts.data?.[0]?.id
  const path = runId && runId !== accepted.run_id
    ? `/api/versions/${accepted.version_id}/reviews/${runId}/progress`
    : accepted.progress_url
  const activeStatus = attempts.data?.[0]?.status ?? accepted.run_status
  const progress = useResource<Progress>(profileId, path, activeStatus === 'queued' || activeStatus === 'running' ? 1750 : 0)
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
        <ProgressMeter status={status} completed={progress.data?.steps.filter(({ status }) => status === 'succeeded').length ?? 0} total={progress.data?.total_steps ?? 7} />
        {progress.data && <StepList progress={progress.data} />}
        {status === 'succeeded' && <p className="text-sm text-muted" role="status">Automated checks are complete. Your asset is ready for compliance review.</p>}
        {status === 'failed' && <p className="text-sm text-muted">Your submission is saved and remains available to compliance.</p>}
      </div>
      <footer className="flex flex-wrap gap-3 border-t border-line p-5 sm:px-6">
        <Link className="button button-primary" to={reviewPath(accepted.submission_id)}>Track this submission <ChevronRight size={16} aria-hidden="true" /></Link>
        <button className="button" type="button" onClick={reset}>Submit another asset</button>
      </footer>
    </section>
  )
}
