import {
  BookOpen,
  ClipboardList,
  FileSearch,
  FlaskConical,
  Send,
  ShieldCheck,
} from 'lucide-react'
import { Link, NavLink, Navigate, Route, Routes, useMatch } from 'react-router-dom'
import { featuredSubmission, reviewPath } from './demo'
import { PolicyLibrary } from './pages/PolicyLibrary'
import { ReviewQueue } from './pages/ReviewQueue'
import { ReviewWorkspace } from './pages/ReviewWorkspace'
import { SubmissionPortal } from './pages/SubmissionPortal'

const navigation = [
  { to: '/submit', label: 'Submission portal', icon: Send },
  { to: '/queue', label: 'Review queue', icon: ClipboardList },
  { to: reviewPath(featuredSubmission.id), label: 'Review workspace', icon: FileSearch },
  { to: '/policies', label: 'Policy library', icon: BookOpen },
]

export function App() {
  const workspaceMatch = useMatch('/reviews/:submissionId')

  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[228px_minmax(0,1fr)]">
      <a className="skip-link" href="#main-content">Skip to content</a>
      <aside className="relative flex flex-col bg-rail text-white lg:sticky lg:top-0 lg:h-screen">
        <Link to="/queue" className="flex w-fit items-center gap-3 px-5 py-5 lg:px-6 lg:py-7">
          <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-brand-300 text-brand-950">
            <ShieldCheck size={21} strokeWidth={2.1} aria-hidden="true" />
          </span>
          <span>
            <span className="block text-[19px] font-extrabold leading-tight tracking-tight">ClearPath</span>
            <span className="mt-0.5 block text-[11px] font-semibold text-slate-300">Marketing compliance</span>
          </span>
        </Link>

        <nav aria-label="Main navigation" className="grid grid-cols-2 gap-1 px-3 pb-3 sm:grid-cols-4 lg:mt-5 lg:grid-cols-1 lg:gap-1.5">
          {navigation.map(({ to, label, icon: Icon }) => {
            // Keep the workspace destination on the review the user has open.
            const destination = workspaceMatch && label === 'Review workspace'
              ? workspaceMatch.pathname
              : to
            return (
              <NavLink key={to} to={destination} end className="nav-link">
                <Icon size={17} strokeWidth={1.8} aria-hidden="true" />
                <span>{label}</span>
              </NavLink>
            )
          })}
        </nav>

        <div className="absolute right-4 top-7 flex items-center gap-2 text-xs font-semibold text-slate-300 lg:static lg:mt-auto lg:border-t lg:border-white/10 lg:px-6 lg:py-5">
          <FlaskConical size={15} className="text-brand-300" aria-hidden="true" />
          Demo data
        </div>
      </aside>

      <main id="main-content" tabIndex={-1} className="min-w-0">
        <Routes>
          <Route index element={<Navigate to={reviewPath(featuredSubmission.id)} replace />} />
          <Route path="/submit" element={<SubmissionPortal />} />
          <Route path="/queue" element={<ReviewQueue />} />
          <Route path="/reviews/:submissionId" element={<ReviewWorkspace />} />
          <Route path="/policies" element={<PolicyLibrary />} />
          <Route path="*" element={<UnavailablePage />} />
        </Routes>
      </main>
    </div>
  )
}

function UnavailablePage() {
  return (
    <div className="page">
      <h1 className="page-title">Page unavailable</h1>
      <Link to="/queue" className="button mt-5">Go to review queue</Link>
    </div>
  )
}
