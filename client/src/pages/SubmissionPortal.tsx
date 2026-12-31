import { ArrowUpRight, UploadCloud } from 'lucide-react'
import { Link } from 'react-router-dom'
import { PageHeading } from '../components/PageHeading'
import { featuredSubmission, reviewPath } from '../demo'

export function SubmissionPortal() {
  return (
    <div className="page max-w-[960px]">
      <PageHeading title="Submission portal" description="Prepare a marketing asset and campaign context for compliance review." />
      <section className="panel" aria-labelledby="asset-details">
        <header className="panel-header border-b border-line">
          <span className="panel-icon"><UploadCloud size={19} aria-hidden="true" /></span>
          <div>
            <h2 id="asset-details" className="panel-title">Asset details</h2>
            <p className="mt-0.5 text-xs text-muted">Files and campaign inputs stay on this page in preview mode.</p>
          </div>
        </header>
        <div className="grid gap-5 p-4 sm:grid-cols-2 sm:p-6">
          <label className="field-label sm:col-span-2">
            Campaign name
            <input className="field" placeholder="Spring personal loan campaign" />
          </label>
          <label className="field-label">
            Product
            <select className="field" defaultValue="">
              <option value="" disabled>Select a product</option>
              <option>Personal loans</option>
              <option>Credit cards</option>
              <option>Mortgage prequalification</option>
            </select>
          </label>
          <label className="field-label">
            Channel
            <select className="field" defaultValue="">
              <option value="" disabled>Select a channel</option>
              <option>Email</option>
              <option>Paid social</option>
              <option>Landing page</option>
            </select>
          </label>
          <label className="field-label sm:col-span-2">
            Marketing asset
            <input type="file" className="field file:mr-3 file:rounded-md file:border-0 file:bg-brand-50 file:px-2.5 file:py-1 file:font-bold file:text-brand-800" />
          </label>
        </div>
        <footer className="border-t border-line px-4 py-4 sm:px-6">
          <Link to={reviewPath(featuredSubmission.id)} className="button">
            Open sample review <ArrowUpRight size={15} aria-hidden="true" />
          </Link>
        </footer>
      </section>
    </div>
  )
}
