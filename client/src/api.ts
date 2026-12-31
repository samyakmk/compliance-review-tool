export type Role = 'submitter' | 'reviewer' | 'policy_admin'
export type OrganizationKind = 'internal_team' | 'affiliate'
export type RunStatus = 'queued' | 'running' | 'succeeded' | 'failed'
export type Channel = 'email' | 'paid_social' | 'landing_page' | 'print' | 'other'
export type Severity = 'high' | 'medium' | 'low'
export type Outcome = 'approved' | 'changes_requested' | 'escalated'

export type Account = {
  id: string
  display_name: string
  role: Role
  organization_name: string | null
  organization_kind: OrganizationKind | null
}

export type DemoProfile = {
  id: string
  display_name: string
  role: Role
  organization_name: string | null
}

export type Product = {
  id: string
  name: string
}

export type Submission = {
  id: string
  product_id: string
  product_name: string
  organization_name: string
  organization_kind: OrganizationKind
  reviewer_name: string | null
  due_on: string | null
  version_id: string
  version_number: number
  title: string
  channel: Channel
  submitted_at: string
  run_id: string | null
  run_status: RunStatus | null
  outcome: Outcome | null
  completed_steps: number
  total_steps: number
  finding_count: number
  severity: Severity | null
}

export type SubmissionDetail = Submission & {
  audience: string
  campaign_context: Record<string, unknown>
  filename: string
  media_type: string
  size_bytes: number
  decision_reason: string | null
  decided_at: string | null
}

export type ReviewAccepted = {
  submission_id: string
  version_id: string
  run_id: string
  run_status: RunStatus
  progress_url: string
}

export type Run = {
  id: string
  attempt: number
  status: RunStatus
  started_at: string | null
  finished_at: string | null
  error: string | null
}

export type Step = {
  position: number
  status: 'running' | 'succeeded' | 'failed'
  started_at: string
  finished_at: string | null
  error: string | null
}

export type Progress = {
  run: Run
  total_steps: number
  steps: Step[]
}

type Evidence = { quote: string; locator: string }
export type Finding = {
  id: string
  severity: Severity
  title: string
  reasoning: string
  evidence: Evidence[]
  correction: string
  policy_code: string | null
  product_refs: string[]
  uncertainty: string | null
}

export type Execution = {
  run: Run & {
    summary: { headline?: string; reviewer_notes?: string[] } | null
    policies: Record<string, { title: string; revision: number }>
  }
  steps: (Step & { result: Record<string, unknown> | null })[]
  findings: Finding[]
  overrides: { finding_id: string; disposition: 'dismissed' | 'reinstated'; reason: string }[]
}

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message)
  }
}

async function request(profileId: string | null, path: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers)
  if (profileId) headers.set('X-ClearPath-Demo-Profile', profileId)
  const response = await fetch(path, { ...init, headers })
  if (!response.ok) {
    const body: { detail?: string | { loc?: string[]; msg: string }[] } | undefined =
      await response.json().catch(() => undefined)
    let message = 'ClearPath could not complete the request. Try again.'
    if (typeof body?.detail === 'string' && response.status < 500) {
      message = body.detail
    } else if (Array.isArray(body?.detail)) {
      message = body.detail.map(({ loc, msg }) => `${loc?.at(-1) ?? 'Field'} — ${msg}`).join(' ')
    }
    throw new ApiError(response.status, message)
  }
  return response
}

export async function api<T>(profileId: string | null, path: string, init?: RequestInit): Promise<T> {
  return (await request(profileId, path, init)).json()
}

export async function getAsset(profileId: string, versionId: string, signal: AbortSignal) {
  return (await request(profileId, `/api/versions/${versionId}/asset`, { signal })).blob()
}

export function errorMessage(error: unknown) {
  return error instanceof ApiError ? error.message : 'Could not reach ClearPath. Try again.'
}

export function reviewPath(submissionId: string) {
  return `/reviews/${submissionId}`
}
