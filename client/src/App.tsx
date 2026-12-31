import { LogOut, ShieldCheck } from 'lucide-react'
import { Link, Navigate, NavLink, Outlet, Route, Routes, useLocation, useMatch, useNavigate } from 'react-router-dom'
import { SessionProvider, useSession } from './components/Session'
import { DemoHome } from './pages/DemoHome'
import { PolicyLibrary } from './pages/PolicyLibrary'
import { ReviewQueue } from './pages/ReviewQueue'
import { ReviewWorkspace, ReviewWorkspaceHome } from './pages/ReviewWorkspace'
import { SubmissionPortal } from './pages/SubmissionPortal'
import { profileDestination, profileNavigation, profileTools, reviewWorkspacePath } from './profileNavigation'

export function App() {
  return (
    <SessionProvider>
      <Routes>
        <Route index element={<DemoHome />} />
        <Route element={<ToolLayout />}>
          <Route path="/submit" element={<SubmissionPortal />} />
          <Route path="/queue" element={<ReviewQueue />} />
          <Route path={reviewWorkspacePath} element={<ReviewWorkspaceHome />} />
          <Route path={`${reviewWorkspacePath}/:submissionId`} element={<ReviewWorkspace />} />
          <Route path="/policies" element={<PolicyLibrary />} />
          <Route path="*" element={null} />
        </Route>
      </Routes>
    </SessionProvider>
  )
}

function ToolLayout() {
  const { account, error, credential, setCredential } = useSession()
  const { pathname, search, hash, state } = useLocation()
  const review = useMatch(`${reviewWorkspacePath}/:submissionId`)
  const navigate = useNavigate()

  if (!account) {
    if (credential && !error) {
      return <main className="grid min-h-svh place-items-center p-6"><p className="text-sm text-muted" role="status">Opening your workspace…</p></main>
    }
    return <Navigate to="/" replace state={{ returnTo: pathname + search + hash }} />
  }
  const destination = profileDestination(account.role, pathname)
  if (destination !== pathname) return <Navigate to={destination} replace />

  const tool = profileNavigation[account.role]
  const navigation = profileTools(account.role)

  function logout() {
    setCredential(null)
    navigate('/', { replace: true })
  }

  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[228px_minmax(0,1fr)]">
      <a className="skip-link" href="#main-content">Skip to content</a>
      <aside className="navigation-rail flex flex-col bg-rail text-white lg:sticky lg:top-0 lg:h-screen">
        <Link to={tool.path} className="flex w-fit items-center gap-3 px-5 py-5 lg:px-6 lg:py-7">
          <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-brand-300 text-brand-950">
            <ShieldCheck size={21} strokeWidth={2.1} aria-hidden="true" />
          </span>
          <span>
            <span className="block text-[19px] font-extrabold leading-tight tracking-tight">ClearPath</span>
            <span className="mt-0.5 block text-[11px] font-semibold text-slate-300">Marketing compliance</span>
          </span>
        </Link>
        <nav aria-label="Main navigation" className="flex flex-wrap gap-1 px-3 pb-3 lg:mt-5 lg:flex-col lg:gap-1.5">
          {navigation.map(({ path, label, icon: Icon }) => {
            const workspace = path === reviewWorkspacePath
            const currentReview = workspace && review
            return (
              <NavLink key={path} to={currentReview ? pathname + search + hash : path}
                state={currentReview ? state : undefined} end={!workspace} className="nav-link">
                <Icon size={17} strokeWidth={1.8} aria-hidden="true" />
                <span>{label}</span>
              </NavLink>
            )
          })}
        </nav>
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-white/10 px-4 py-3 lg:mt-auto lg:block lg:px-6 lg:py-5">
          <div className="min-w-0">
            <p className="truncate text-sm font-extrabold">{account.display_name}</p>
            <p className="mt-0.5 text-xs font-semibold text-slate-300">{tool.name}</p>
          </div>
          <button type="button" onClick={logout} className="inline-flex items-center gap-1.5 rounded text-xs font-bold text-brand-300 underline-offset-4 hover:underline lg:mt-4">
            <LogOut size={14} aria-hidden="true" />
            Log out
          </button>
        </div>
      </aside>
      <main id="main-content" tabIndex={-1} className="min-w-0">
        <Outlet />
      </main>
    </div>
  )
}
