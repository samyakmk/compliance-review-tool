import { errorMessage } from '../api'

export function RequestError({ error, retry }: { error: unknown; retry?: () => void }) {
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-lg border border-rose-100 bg-rose-50 p-3 text-sm text-rose-800" role="alert">
      <span>{errorMessage(error)}</span>
      {retry && <button type="button" className="button button-compact" onClick={retry}>Try again</button>}
    </div>
  )
}
