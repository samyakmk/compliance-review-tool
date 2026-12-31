import { Download, ExternalLink, FileText, LocateFixed, X } from 'lucide-react'
import { useEffect, useId, useRef, useState, type Ref } from 'react'
import { getAsset, type Credential, type Evidence, type SubmissionDetail, type UploadedAsset } from '../../api'
import { RequestError } from '../RequestError'
import { formatSize } from '../ReviewStatus'
import { useSession } from '../Session'
import { evidenceLine, evidencePage, textLines } from './reviewDetails'

const mediaLabels: Record<string, string> = {
  'text/plain': 'Plain text',
  'application/pdf': 'PDF',
  'image/png': 'PNG',
  'image/jpeg': 'JPEG',
}

type Preview = { download: string; lines?: string[]; visual?: string; fullText?: string }

export function AssetPreview({ submission, evidence, onClear, onReturn, previewRef, transcript, heading }: {
  submission: SubmissionDetail
  evidence?: Evidence
  onClear?: () => void
  onReturn?: () => void
  previewRef?: Ref<HTMLElement>
  transcript?: Evidence[]
  heading?: string
}) {
  const [fileIndex, setFileIndex] = useState(0)
  const { files, google_drive_links: links, version_id: versionId } = submission
  const activeLink = evidence ? evidenceDriveLink(evidence) : undefined
  const selectedLink = useRef<HTMLLIElement>(null)
  const index = evidence && activeLink === undefined ? evidenceFile(evidence) : fileIndex
  const file = files[index] ?? files[0]

  useEffect(() => {
    if (activeLink === undefined) return
    selectedLink.current?.focus({ preventScroll: true })
    selectedLink.current?.scrollIntoView({ block: 'nearest' })
  }, [activeLink, evidence])

  return <section ref={previewRef} tabIndex={previewRef ? -1 : undefined} className="scroll-mt-5 space-y-3" aria-label="Submitted assets">
    {files.length > 1 && <label className="field-label panel p-3">
      Uploaded files
      <select className="field" value={index} onChange={(event) => {
        setFileIndex(Number(event.target.value))
        onClear?.()
      }}>
        {files.map((item, position) => <option key={item.id} value={position}>{position + 1}. {item.filename}</option>)}
      </select>
    </label>}
    {file && <FilePreview key={file.id} file={file} versionId={versionId} heading={heading ?? 'Original asset'}
      evidence={activeLink === undefined ? evidence : undefined} onClear={onClear} onReturn={onReturn}
      transcript={transcript?.filter((block) => evidenceDriveLink(block) === undefined
        && evidenceFile(block) === index && !block.locator.startsWith('supporting material, '))} />}
    {links.length > 0 && <section className="panel overflow-hidden" aria-label="Google Drive links">
      <header className="panel-header border-b border-line">
        <span className="panel-icon"><ExternalLink size={17} aria-hidden="true" /></span>
        <div>
          <h2 className="panel-title">{file || !heading ? 'Google Drive links' : heading}</h2>
          <p className="mt-0.5 text-xs text-muted">Links open the current content in Google.</p>
        </div>
      </header>
      <ul className="divide-y divide-line">
        {links.map((url, position) => {
          const selected = activeLink === position
          const blocks = transcript?.filter((block) => evidenceDriveLink(block) === position)
          return <li key={position} ref={selected ? selectedLink : undefined} tabIndex={selected ? -1 : undefined}>
            <a className="flex items-start gap-2 px-4 py-3 text-sm font-bold text-brand-800 hover:bg-brand-50"
              href={url} target="_blank" rel="noopener noreferrer">
              <ExternalLink size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
              <span className="min-w-0">Link {position + 1}<span className="mt-0.5 block break-all text-xs font-normal">{url}</span></span>
            </a>
            {selected && evidence && <div className="flex gap-2 border-t border-brand-100 bg-brand-50 px-4 py-3 text-xs text-brand-950">
              <LocateFixed size={16} className="shrink-0 text-brand-700" aria-hidden="true" />
              <div className="min-w-0 flex-1" role="status">
                <p className="font-extrabold">Selected evidence · {evidence.locator}</p>
                <p className="mt-1 break-words leading-relaxed">“{evidence.quote}”</p>
                {onReturn && <button type="button" onClick={onReturn} className="mt-1.5 font-extrabold text-brand-800 hover:underline">Back to evidence</button>}
              </div>
              <button type="button" onClick={onClear} aria-label="Clear selected evidence" className="self-start rounded p-0.5 text-brand-800 hover:bg-brand-100">
                <X size={15} aria-hidden="true" />
              </button>
            </div>}
            {!!blocks?.length && <ExtractedText label="Extracted Drive content" blocks={blocks} />}
          </li>
        })}
      </ul>
    </section>}
  </section>
}

function evidenceFile(evidence: Evidence) {
  return Number(/^File (\d+) · /.exec(evidence.locator)?.[1] ?? 1) - 1
}

function evidenceDriveLink(evidence: Evidence) {
  const match = /^Google Drive link (\d+) · /.exec(evidence.locator)
  return match ? Number(match[1]) - 1 : undefined
}

function ExtractedText({ label, blocks }: { label: string; blocks: Evidence[] }) {
  return <details className="review-disclosure border-t border-line">
    <summary>{label}</summary>
    <div className="max-h-52 space-y-3 overflow-auto border-t border-line px-4 py-3" tabIndex={0}>
      {blocks.map((block, index) => (
        <div key={index}>
          <p className="text-xs font-bold text-muted">{block.locator}</p>
          <p className="mt-1 whitespace-pre-wrap break-words text-sm">{block.quote}</p>
        </div>
      ))}
    </div>
  </details>
}

function FilePreview({ file, versionId, evidence, onClear, onReturn, transcript, heading }: {
  file: UploadedAsset
  versionId: string
  evidence?: Evidence
  onClear?: () => void
  onReturn?: () => void
  transcript?: Evidence[]
  heading: string
}) {
  const { credential } = useSession()
  const headingId = useId()
  const { id: assetId, media_type: mediaType, filename, size_bytes: size } = file
  const [generation, setGeneration] = useState(0)
  const [asset, setAsset] = useState<Preview>()
  const [error, setError] = useState<unknown>()
  const [imageFailed, setImageFailed] = useState(false)
  const textViewport = useRef<HTMLDivElement>(null)
  const highlighted = useRef<HTMLDivElement>(null)
  const pdf = mediaType === 'application/pdf'
  const image = mediaType === 'image/png' || mediaType === 'image/jpeg'
  const canEmbedPdf = typeof navigator === 'undefined' || navigator.pdfViewerEnabled !== false

  useEffect(() => {
    if (!credential) return
    const controller = new AbortController()
    const urls: string[] = []
    function objectUrl(blob: Blob) {
      const url = URL.createObjectURL(blob)
      urls.push(url)
      return url
    }
    async function load(credential: Credential) {
      try {
        const blob = await getAsset(credential, versionId, controller.signal, assetId)
        const plain = mediaType === 'text/plain'
        const lines = plain && blob.size <= 150_000 ? textLines(await blob.text()) : undefined
        const showLines = lines && lines.length <= 1500
        const isPdf = pdf && await blob.slice(0, 5).text() === '%PDF-'
        if (controller.signal.aborted) return
        setAsset({
          download: objectUrl(blob),
          lines: showLines ? lines : undefined,
          fullText: plain && !showLines ? objectUrl(blob.slice(0, blob.size, 'text/plain;charset=utf-8')) : undefined,
          visual: isPdf || image ? objectUrl(blob.slice(0, blob.size, mediaType)) : undefined,
        })
        setError(undefined)
        setImageFailed(false)
      } catch (error) {
        if (!controller.signal.aborted) setError(error)
      }
    }
    void load(credential)
    return () => {
      controller.abort()
      urls.forEach((url) => URL.revokeObjectURL(url))
    }
  }, [credential, versionId, assetId, mediaType, image, pdf, generation])

  const line = asset?.lines && evidence ? evidenceLine(asset.lines, evidence) : undefined
  const page = pdf && evidence ? evidencePage(evidence) : undefined
  const pdfUrl = pdf && asset?.visual ? asset.visual + (page ? '#page=' + page : '') : undefined

  useEffect(() => {
    const viewport = textViewport.current
    const row = highlighted.current
    if (viewport && row) {
      const offset = row.getBoundingClientRect().top - viewport.getBoundingClientRect().top
      viewport.scrollTop += offset - viewport.clientHeight / 3
    }
  }, [evidence, line])

  return (
    <section className="panel overflow-hidden" aria-labelledby={headingId}>
      <header className="panel-header flex-wrap border-b border-line">
        <span className="panel-icon"><FileText size={19} aria-hidden="true" /></span>
        <div className="min-w-0 flex-1">
          <h2 id={headingId} className="panel-title">{heading}</h2>
          <p className="mt-0.5 break-words text-xs text-muted">{filename}</p>
        </div>
        {asset && <a className="button button-compact shrink-0" href={asset.download} download={filename}>
          <Download size={14} aria-hidden="true" /> Download
        </a>}
      </header>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-slate-50/70 px-4 py-2.5 text-xs font-bold text-muted">
        <span>{mediaLabels[mediaType] ?? 'File'} · {formatSize(size)}</span>
        {(pdfUrl || asset?.fullText) && <a href={pdfUrl ?? asset?.fullText} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1.5 text-brand-800 hover:underline">
          {pdf ? 'Open PDF in new tab' : 'Open text in new tab'} <ExternalLink size={13} aria-hidden="true" />
        </a>}
      </div>
      {evidence && (
        <div className="flex items-start gap-2 border-b border-brand-100 bg-brand-50 px-4 py-3 text-xs text-brand-950">
          <LocateFixed size={16} className="shrink-0 text-brand-700" aria-hidden="true" />
          <div className="min-w-0 flex-1" role="status">
            <p className="font-extrabold">Selected evidence · {evidence.locator || 'Original asset'}</p>
            {line === undefined && <p className="mt-1 break-words leading-relaxed">“{evidence.quote}”</p>}
            {onReturn && <button type="button" onClick={onReturn} className="mt-1.5 rounded font-extrabold text-brand-800 underline-offset-2 hover:underline">Back to evidence</button>}
          </div>
          <button type="button" onClick={onClear} aria-label="Clear selected evidence" className="rounded p-0.5 text-brand-800 hover:bg-brand-100">
            <X size={15} aria-hidden="true" />
          </button>
        </div>
      )}
      <div className="asset-surface">
        {error !== undefined ? <RequestError error={error} retry={() => setGeneration((count) => count + 1)} />
          : !asset ? <p className="p-4 text-sm text-muted" role="status">Loading the original asset…</p>
          : asset.lines ? (
            <div ref={textViewport} className="asset-paper asset-text" tabIndex={0} aria-label="Original text with line numbers">
              {asset.lines.map((text, index) => (
                <div className="asset-line" key={index} ref={index === line ? highlighted : undefined}>
                  <span className="asset-line-number" aria-hidden="true">{index + 1}</span>
                  {index === line
                    ? <mark aria-label={`Selected evidence on line ${index + 1}`} className="asset-line-content asset-line-highlight">{text || ' '}</mark>
                    : <span className="asset-line-content">{text || ' '}</span>}
                </div>
              ))}
            </div>
          ) : pdfUrl && canEmbedPdf ? (
            <iframe key={pdfUrl} className="asset-frame" src={pdfUrl} title={`Original PDF · ${filename}`} />
          ) : asset.fullText ? (
            <iframe className="asset-frame" src={asset.fullText} title={`Original text · ${filename}`} />
          ) : image && asset.visual && !imageFailed ? (
            <img className="asset-image" src={asset.visual} alt={`Original marketing asset ${filename}`} onError={() => setImageFailed(true)} />
          ) : <p className="p-4 text-sm leading-6 text-muted">Preview unavailable. Download the original file to inspect its content.</p>}
      </div>
      {pdf && !!transcript?.length && <ExtractedText label="Extracted PDF text" blocks={transcript} />}
    </section>
  )
}
