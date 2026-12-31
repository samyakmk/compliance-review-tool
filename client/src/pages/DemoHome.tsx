import { ArrowRight } from 'lucide-react'
import { useLocation, useNavigate } from 'react-router-dom'
import { ApiError, type DemoProfile } from '../api'
import { RequestError } from '../components/RequestError'
import { useSession } from '../components/Session'
import { profileDestination, profileNavigation } from '../profileNavigation'
import { useResource } from '../useResource'

export function DemoHome() {
  const { setProfile, error: profileError } = useSession()
  const { data, error, refresh } = useResource<DemoProfile[]>(null, '/api/auth/demo-profiles')
  const navigate = useNavigate()
  const { state } = useLocation()

  function openProfile(profile: DemoProfile) {
    setProfile(profile.id)
    navigate(profileDestination(profile.role, state?.returnTo))
  }

  return (
    <main className="grid min-h-svh place-items-center px-5 py-12 sm:px-8">
      <section className="w-full max-w-5xl" aria-labelledby="profile-heading">
        <h1 id="profile-heading" className="mx-auto mb-8 text-center text-[clamp(2rem,5.5vw,3.5rem)] font-extrabold leading-tight tracking-[-0.055em] sm:mb-10">
          Choose a demo profile
        </h1>
        {profileError !== undefined && <p className="mb-4 text-center text-sm text-rose-800" role="status">Could not open the selected profile. Choose a profile to try again.</p>}
        {error instanceof ApiError && error.status === 404
          ? <p className="panel p-5 text-center text-sm text-muted">Demo profiles are available on a ClearPath instance configured for local demos.</p>
          : error !== undefined ? <RequestError error={error} retry={refresh} />
          : !data ? <p className="text-center text-sm text-muted" role="status">Loading demo profiles…</p>
          : data.length === 0 ? <p className="panel p-5 text-center text-sm text-muted">No demo profiles are available. Load the example accounts to get started.</p>
          : (
            <div className="mx-auto grid max-w-sm auto-rows-fr gap-4 md:max-w-none md:grid-cols-3 md:gap-5">
              {data.map((profile) => {
                const { name, label, description, icon: Icon } = profileNavigation[profile.role]
                const detailsId = `profile-details-${profile.id}`
                return (
                  <button key={profile.id} type="button" onClick={() => openProfile(profile)}
                    className="panel group flex min-w-0 flex-col items-center rounded-2xl p-5 text-center transition-colors hover:border-brand-700 sm:p-7"
                    aria-label={`Use ${name} profile`} aria-describedby={detailsId}>
                    <span className="mb-4 grid size-14 shrink-0 place-items-center rounded-2xl bg-brand-50 text-brand-800 transition-colors group-hover:bg-brand-100">
                      <Icon size={25} strokeWidth={1.8} aria-hidden="true" />
                    </span>
                    <span className="text-xl font-extrabold leading-tight tracking-tight">{name}</span>
                    <span id={detailsId}>
                      <span className="mt-2 block text-xs font-bold text-muted">
                        {profile.display_name}{profile.organization_name && ` · ${profile.organization_name}`}
                      </span>
                      <span className="mt-3 block text-sm leading-6 text-muted">{description}</span>
                    </span>
                    <span className="mt-auto inline-flex items-center gap-2 pt-5 text-sm font-extrabold text-brand-800">
                      {label}<ArrowRight size={15} className="shrink-0" aria-hidden="true" />
                    </span>
                  </button>
                )
              })}
            </div>
          )}
      </section>
    </main>
  )
}
