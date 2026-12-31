import { ArrowRight, RotateCcw } from 'lucide-react'
import { useRef, useState, type FormEvent } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { api, ApiError, type Account, type DemoProfile } from '../api'
import { RequestError } from '../components/RequestError'
import { useSession } from '../components/Session'
import { profileDestination, profileNavigation } from '../profileNavigation'
import { useResource } from '../useResource'

export function DemoHome() {
  const { setCredential, error: profileError } = useSession()
  const { data, error, refresh } = useResource<DemoProfile[]>(null, '/api/auth/demo-profiles')
  const navigate = useNavigate()
  const { state } = useLocation()
  const [signInError, setSignInError] = useState<unknown>()
  const [signingIn, setSigningIn] = useState(false)
  const demoUnavailable = error instanceof ApiError && error.status === 404

  function openProfile(profile: DemoProfile) {
    setCredential({ demoProfile: profile.id })
    navigate(profileDestination(profile.role, state?.returnTo))
  }

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (signingIn || !window.isSecureContext) return
    const form = event.currentTarget
    const bearerToken = String(new FormData(form).get('token') ?? '').trim()
    const credential = { bearerToken }
    setSigningIn(true)
    setSignInError(undefined)
    try {
      const account = await api<Account>(credential, '/api/auth/me')
      form.reset()
      setCredential(credential)
      navigate(profileDestination(account.role, state?.returnTo), { replace: true })
    } catch (error) {
      setSignInError(error)
    } finally {
      setSigningIn(false)
    }
  }

  return (
    <main className="grid min-h-svh place-items-center px-5 py-6 sm:px-8 sm:py-10">
      <section className="w-full max-w-5xl" aria-labelledby="profile-heading">
        <h1 id="profile-heading" className="mx-auto mb-5 text-center text-[clamp(2rem,5.5vw,3.5rem)] font-extrabold leading-tight tracking-[-0.055em] sm:mb-8">
          {demoUnavailable ? 'Sign in to ClearPath' : 'Choose a demo profile'}
        </h1>
        {profileError !== undefined && !demoUnavailable && <p className="mb-4 text-center text-sm text-rose-800" role="status">Could not open the selected profile. Choose a profile to try again.</p>}
        {demoUnavailable ? (
          <form className="panel mx-auto max-w-md space-y-4 p-5 sm:p-7" onSubmit={(event) => void signIn(event)}>
            <p className="text-sm text-muted">Use the account token issued by your ClearPath administrator.</p>
            {!window.isSecureContext && <p className="text-sm text-rose-800" role="status">Open ClearPath over HTTPS to sign in.</p>}
            <label className="field-label">Account token
              <input className="field" name="token" type="password" autoComplete="off"
                autoCapitalize="none" spellCheck={false} required disabled={signingIn || !window.isSecureContext} />
            </label>
            {signInError !== undefined && <RequestError error={signInError} />}
            <button type="submit" className="button button-primary" disabled={signingIn || !window.isSecureContext}>
              {signingIn ? 'Signing in…' : 'Sign in'}
            </button>
          </form>
        )
          : error !== undefined ? <RequestError error={error} retry={refresh} />
          : !data ? <p className="text-center text-sm text-muted" role="status">Loading demo profiles…</p>
          : data.length === 0 ? <p className="panel p-5 text-center text-sm text-muted">No demo profiles are available. Load the example accounts to get started.</p>
          : (
            <div className="mx-auto grid max-w-sm auto-rows-fr gap-3 md:max-w-none md:grid-cols-3 md:gap-5">
              {data.map((profile) => {
                const { name, label, description, icon: Icon } = profileNavigation[profile.role]
                const detailsId = `profile-details-${profile.id}`
                return (
                  <button key={profile.id} type="button" onClick={() => openProfile(profile)}
                    className="panel group grid min-w-0 grid-cols-[2.625rem_minmax(0,1fr)] items-start gap-x-3 gap-y-1.5 rounded-2xl p-3.5 text-left transition-colors hover:border-brand-700 md:flex md:flex-col md:items-center md:gap-0 md:p-7 md:text-center"
                    aria-label={`Use ${name} profile`} aria-describedby={detailsId}>
                    <span className="row-span-3 grid size-[2.625rem] shrink-0 place-items-center rounded-xl bg-brand-50 text-brand-800 transition-colors group-hover:bg-brand-100 md:mb-4 md:size-14 md:rounded-2xl">
                      <Icon size={25} strokeWidth={1.8} aria-hidden="true" />
                    </span>
                    <span className="text-xl font-extrabold leading-tight tracking-tight">{name}</span>
                    <span id={detailsId}>
                      <span className="block text-xs font-bold text-muted md:mt-2">
                        {profile.display_name}{profile.organization_name && ` · ${profile.organization_name}`}
                      </span>
                      <span className="mt-2 block text-sm leading-5 text-muted md:mt-3 md:leading-6">{description}</span>
                    </span>
                    <span className="mt-auto inline-flex items-center gap-2 pt-1 text-sm font-extrabold text-brand-800 md:pt-5">
                      {label}<ArrowRight size={15} className="shrink-0" aria-hidden="true" />
                    </span>
                  </button>
                )
              })}
            </div>
          )}
        {!demoUnavailable && error === undefined && data && (
          <RestoreDemoData onRestored={() => {
            setCredential(null)
            navigate('/', { replace: true, state: null })
            refresh()
          }} />
        )}
      </section>
    </main>
  )
}

function RestoreDemoData({ onRestored }: { onRestored: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const inFlight = useRef(false)
  const [restoring, setRestoring] = useState(false)
  const [restored, setRestored] = useState(false)
  const [error, setError] = useState<unknown>()

  async function restore(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (inFlight.current) return
    inFlight.current = true
    setRestoring(true)
    setError(undefined)
    try {
      await api<{ submissions: number }>(null, '/api/demo/reset', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ confirmed: true }),
      })
      dialog.current?.close()
      setRestored(true)
      onRestored()
    } catch (error) {
      setError(error)
    } finally {
      inFlight.current = false
      setRestoring(false)
    }
  }

  return (
    <div className="mt-4 text-center sm:mt-7">
      <button type="button" className="button border-rose-200 text-rose-800 hover:bg-rose-50"
        onClick={() => {
          setError(undefined)
          setRestored(false)
          dialog.current?.showModal()
        }}>
        <RotateCcw size={16} aria-hidden="true" /> Restore all data to default
      </button>
      <p className="mt-2 text-sm font-bold text-brand-800" role="status">
        {restored && 'Demo data restored.'}
      </p>
      <dialog ref={dialog} aria-labelledby="restore-heading" aria-describedby="restore-description"
        className="m-auto max-h-[calc(100%_-_2rem)] w-[calc(100%_-_2.5rem)] max-w-md overflow-y-auto rounded-2xl border border-line bg-white p-5 text-left text-ink shadow-xl backdrop:bg-rail/60 sm:p-6"
        onCancel={(event) => { if (inFlight.current) event.preventDefault() }}>
        <form className="space-y-4" onSubmit={(event) => void restore(event)}>
          <div>
            <h2 id="restore-heading" className="text-xl font-extrabold">Restore all demo data?</h2>
            <p id="restore-description" className="mt-2 text-sm leading-relaxed text-muted">
              This permanently clears the current demo data, including uploads, policy changes, and
              review history. It then reloads the original examples and profiles.
            </p>
          </div>
          {error !== undefined && <RequestError error={error} />}
          <div className="flex flex-wrap justify-end gap-2">
            <button type="button" className="button" autoFocus disabled={restoring}
              onClick={() => dialog.current?.close()}>Cancel</button>
            <button type="submit" className="button border-rose-800 bg-rose-800 text-white hover:bg-rose-900"
              disabled={restoring}>{restoring ? 'Restoring…' : 'Restore data'}</button>
          </div>
        </form>
      </dialog>
    </div>
  )
}
