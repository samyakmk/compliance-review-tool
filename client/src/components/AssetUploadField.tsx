import { FileText } from 'lucide-react'
import { useId, useRef, useState, type ReactNode } from 'react'
import { ApiError } from '../api'
import { formatSize } from './ReviewStatus'

const types = {
  pdf: 'application/pdf',
  png: 'image/png',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  txt: 'text/plain',
} as const
const maxAssets = 10

function mediaType(file: File) {
  const extension = file.name.split('.').at(-1)?.toLowerCase()
  const browserType = file.type.toLowerCase()
  if (Object.values(types).some((allowed) => allowed === browserType)) return browserType
  if (browserType && browserType !== 'application/octet-stream') return undefined
  if (extension && Object.hasOwn(types, extension)) return types[extension as keyof typeof types]
}

function validateFile(file: File) {
  if (!file.size) return 'The file is empty. Choose a file with content.'
  if (file.size > 5 * 1024 * 1024) return 'The file exceeds the 5 MiB limit.'
  if (file.name.length > 255 || /[/\\]/.test(file.name)) return 'Choose a file with a valid filename of up to 255 characters.'
  if (!mediaType(file)) return 'Choose a PDF, PNG, JPEG or UTF-8 plain text file.'
}

export function prepareAssets(form: FormData) {
  const files = form.getAll('file').filter((file): file is File => file instanceof File && !!file.name)
  const links = String(form.get('drive_links') ?? '').split(/\r?\n/).map((link) => link.trim()).filter(Boolean)
  if (files.length + links.length === 0) throw new ApiError(422, 'Add a file or a Google Drive link.')
  if (files.length + links.length > maxAssets) throw new ApiError(422, `Add up to ${maxAssets} files and links in total.`)
  form.delete('file')
  form.delete('drive_links')
  for (const file of files) {
    const error = validateFile(file)
    const uploadType = mediaType(file)
    if (error || !uploadType) throw new ApiError(422, `${file.name} · ${error ?? 'Unsupported file type.'}`)
    form.append('file', file.type === uploadType ? file : file.slice(0, file.size, uploadType), file.name)
  }
  for (const link of links) form.append('google_drive_url', link)
}

export function AssetUploadField({ children, initialLinks = [], onClearFiles }: {
  children?: ReactNode; initialLinks?: string[]; onClearFiles: () => void
}) {
  const id = useId()

  return (
    <div className="rounded-lg border border-dashed border-slate-300 bg-canvas p-4">
      <h3 className="text-sm font-extrabold">Marketing assets</h3>
      <p className="mt-1 text-xs text-muted">Add at least one file or Google Drive link, up to {maxAssets} total.</p>
      {children || <FileChooser onClear={onClearFiles} />}
      <label className="field-label mt-4">
        Google Drive links
        <textarea name="drive_links" className="field min-h-20 resize-y" defaultValue={initialLinks.join('\n')}
          rows={2} maxLength={maxAssets * 2049} placeholder="https://drive.google.com/…"
          aria-describedby={`${id}-drive-help`} />
      </label>
      <p id={`${id}-drive-help`} className="mt-2 text-xs text-muted">
        One link per line. Automated checks can read individual Drive files, Docs, Sheets, Slides or Drawings that anyone with the link can open and download. Restricted links and folders require manual review.
      </p>
    </div>
  )
}

function FileChooser({ onClear }: { onClear: () => void }) {
  const id = useId()
  const input = useRef<HTMLInputElement>(null)
  const [files, setFiles] = useState<File[]>([])
  const error = files.map(validateFile).find(Boolean)

  return (
    <div className="mt-3">
      <label className="field-label">
        Upload files
        <input ref={input} name="file" type="file" multiple
          accept=".pdf,.png,.jpg,.jpeg,.txt,application/pdf,image/png,image/jpeg,text/plain"
          aria-describedby={error ? `${id}-help ${id}-error` : `${id}-help`} aria-invalid={Boolean(error)}
          className="field file:mr-3 file:rounded-md file:border-0 file:bg-brand-50 file:px-2.5 file:py-1 file:font-bold file:text-brand-800"
          onChange={(event) => {
            const selected = Array.from(event.target.files ?? [])
            event.target.setCustomValidity(selected.map(validateFile).find(Boolean) ?? '')
            setFiles(selected)
          }} />
      </label>
      <p id={`${id}-help`} className="mt-2 text-xs text-muted">PDF, PNG, JPEG or UTF-8 text files, up to 5 MiB each.</p>
      {error && <p id={`${id}-error`} className="mt-2 text-sm font-semibold text-rose-800" role="alert">{error}</p>}
      {files.length > 0 && <div className="mt-2 flex flex-wrap items-start justify-between gap-2">
        <ul className="min-w-0 space-y-1 text-xs font-bold text-brand-800" aria-label="Selected files">
          {files.map((file, index) => <li key={index} className="flex items-center gap-2 break-all">
            <FileText size={14} className="shrink-0" aria-hidden="true" /> {file.name} · {formatSize(file.size)}
          </li>)}
        </ul>
        <button type="button" className="button button-compact" onClick={() => {
          if (!input.current) return
          input.current.value = ''
          input.current.setCustomValidity('')
          input.current.focus()
          setFiles([])
          onClear()
        }}>Clear files</button>
      </div>}
    </div>
  )
}
