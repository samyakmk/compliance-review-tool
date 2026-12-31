import { ArrowUpRight, Plus } from 'lucide-react'
import { Link } from 'react-router-dom'
import { PageHeading } from '../components/PageHeading'
import { ReviewStatus } from '../components/ReviewStatus'
import { reviewPath, submissions } from '../demo'

export function ReviewQueue() {
  return (
    <div className="page">
      <PageHeading
        title="Review queue"
        description="Track sample submissions, deadlines, and reviewer assignments."
        action={
          <Link to="/submit" className="button button-primary">
            <Plus size={16} aria-hidden="true" /> New submission
          </Link>
        }
      />
      <div className="panel overflow-x-auto">
        <table className="data-table min-w-[700px]">
          <thead>
            <tr>
              <th scope="col">Submission</th>
              <th scope="col">Status</th>
              <th scope="col">Findings</th>
              <th scope="col">Owner</th>
              <th scope="col">Due</th>
            </tr>
          </thead>
          <tbody>
            {submissions.map((submission) => (
              <tr key={submission.id}>
                <td>
                  <Link to={reviewPath(submission.id)} className="inline-flex items-center gap-1.5 font-extrabold text-brand-800 hover:underline">
                    {submission.name} <ArrowUpRight size={14} aria-hidden="true" />
                  </Link>
                  <div className="mt-1 text-xs text-muted">{submission.id} · {submission.product}</div>
                </td>
                <td><ReviewStatus status={submission.status} /></td>
                <td>{submission.findings.length}</td>
                <td>{submission.owner}</td>
                <td>{submission.due}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
