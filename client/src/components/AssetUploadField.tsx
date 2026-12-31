import { FileText } from 'lucide-react'
import { useId, useState } from 'react'
import { ApiError } from '../api'
import { formatSize } from './ReviewStatus'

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

export function prepareAsset(form: FormData) {
  const file = form.get('file')
  const selected = file instanceof File && file.name ? file : undefined
  const error = validateFile(selected)
  const uploadType = selected && mediaType(selected)
  if (error || !selected || !uploadType) throw new ApiError(422, error ?? 'Choose an asset to submit.')
  if (selected.type !== uploadType) {
    form.set('file', selected.slice(0, selected.size, uploadType), selected.name)
  }
}

export function AssetUploadField() {
  const id = useId()
  const [file, setFile] = useState<File>()
  const error = file && validateFile(file)

  return (
    <div className="rounded-lg border border-dashed border-slate-300 bg-canvas p-4">
      <label className="field-label">
        Marketing asset
        <input name="file" type="file"
          accept=".pdf,.png,.jpg,.jpeg,.txt,application/pdf,image/png,image/jpeg,text/plain" required
          aria-describedby={error ? `${id}-help ${id}-error` : `${id}-help`} aria-invalid={Boolean(error)}
          className="field file:mr-3 file:rounded-md file:border-0 file:bg-brand-50 file:px-2.5 file:py-1 file:font-bold file:text-brand-800"
          onChange={(event) => {
            const selected = event.target.files?.[0]
            event.target.setCustomValidity(selected ? validateFile(selected) ?? '' : '')
            setFile(selected)
          }} />
      </label>
      <p id={`${id}-help`} className="mt-2 text-xs text-muted">One PDF, PNG, JPEG or UTF-8 text file, up to 5 MiB.</p>
      {error ? <p id={`${id}-error`} className="mt-2 text-sm font-semibold text-rose-800" role="alert">{error}</p> : file && (
        <p className="mt-3 flex items-center gap-2 break-all text-sm font-bold text-brand-800" role="status">
          <FileText size={16} className="shrink-0" aria-hidden="true" /> {file.name} · {formatSize(file.size)} · Ready to upload
        </p>
      )}
    </div>
  )
}
