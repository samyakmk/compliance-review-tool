import { Sparkles } from 'lucide-react'
import { useSession } from '../components/Session'

export function DemoDraftButton({ children, onClick, disabled, busy }: {
  children: string
  onClick: () => void
  disabled?: boolean
  busy?: boolean
}) {
  const { credential } = useSession()
  if (!credential || !('demoProfile' in credential)) return null
  return (
    <button type="button" className="button button-compact" onClick={onClick} disabled={disabled || busy} aria-busy={busy}>
      <Sparkles size={15} aria-hidden="true" /> {busy ? 'Generating…' : children}
    </button>
  )
}
