export type Role = 'submitter' | 'reviewer' | 'policy_admin'
export type Credential = { demoProfile: string } | { bearerToken: string }
export type OrganizationKind = 'internal_team' | 'affiliate'
export type RunStatus = 'queued' | 'running' | 'succeeded' | 'failed'
export type Category = 'personal_loan' | 'credit_card' | 'mortgage_prequalification'
export type PolicyKind = 'regulatory' | 'internal'
export type Channel = 'email' | 'paid_social' | 'landing_page' | 'print' | 'other'
export type Severity = 'high' | 'medium' | 'low'
export type Disposition = 'dismissed' | 'reinstated'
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
  reviewer_id: string | null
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

export type Throughput = {
  submissions: number
  approvals: number
  revised_submissions: number
  revisions: number
  decided_versions: number
  decisions: number
  overrides: number
  assignments: number
  reruns: number
  attempts: number
  successful_attempts: number
  failed_attempts: number
  screened_versions: number
  worker_timed_attempts: number
  demo_captures: number
  median_first_decision_seconds: number | null
  median_approval_seconds: number | null
  median_automation_seconds: number | null
  median_demo_capture_seconds: number | null
}

export type ReviewMetrics = {
  recorded: Throughput
  demo: Throughput
  manual_minutes_per_version: number
}

export type SubmissionDetail = Submission & {
  audience: string
  campaign_context: Record<string, unknown>
  filename: string
  media_type: string
  size_bytes: number
  asset_sha256: string
  decision_id: string | null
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
  retry_of_run_id: string | null
  created_at: string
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

export type Evidence = { quote: string; locator: string; page?: number }

export type PolicySnapshot = {
  title: string
  revision: number
  revision_id: string
  kind: PolicyKind
  requirement: string
  source: string
}

export type ApprovedCopy = { text: string; condition: string }
export type MarketingClaim = ApprovedCopy & { status?: 'approved' | 'restricted' }
export type ApprovedTerm = { value: string | number | boolean | string[] | number[]; unit: string }
export type ProductSnapshot = {
  id: string
  name: string
  revision: number
  terms: Record<string, ApprovedTerm>
  claims: Record<string, MarketingClaim>
  disclosures: Record<string, ApprovedCopy>
}

export type CatalogRevision = { id: string; revision: number; created_at: string }
export type CatalogProduct = ProductSnapshot & CatalogRevision & { code: string; category: Category }
export type CatalogPolicy = Omit<PolicySnapshot, 'revision_id'> & CatalogRevision & {
  code: string
  category: Category | null
  channel: Channel | null
  organization_kind: OrganizationKind | null
  active: boolean
}
export type PolicyCatalog = { products: CatalogProduct[]; policies: CatalogPolicy[] }
export type CatalogHistory = { record: CatalogProduct | CatalogPolicy; history: CatalogRevision[] }

type ReviewSummary = {
  assessment?: 'issues_found' | 'needs_human_review' | 'no_issues_detected'
  headline?: string
  prioritized_finding_ids?: string[]
  reviewer_notes?: string[]
  unresolved_requirements?: string[]
  unreadable_pages?: number[]
}

export type ExecutionStep = Step & {
  id: string
  inputs: Record<string, unknown>
  result: Record<string, unknown> | null
  evidence: Evidence[]
}
export type Finding = {
  id: string
  severity: Severity
  category: string | null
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
    engine_version: string
    product_revision_id: string
    summary: ReviewSummary | null
    policies: Record<string, PolicySnapshot>
  }
  product: ProductSnapshot
  steps: ExecutionStep[]
  findings: Finding[]
  overrides: FindingOverride[]
}

export type FindingOverride = {
  id: string
  finding_id: string
  reviewer_id: string
  disposition: Disposition
  reason: string
  created_at: string
}

export type AuditEntry = {
  id: string
  version_id: string
  version_number: number
  run_id: string | null
  actor_id: string | null
  actor_name: string | null
  created_at: string
  action: string
  details: Record<string, unknown>
}

export class ApiError extends Error {
  constructor(readonly status: number, message: string) {
    super(message)
  }
}

async function request(credential: Credential | null, path: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers)
  if (credential && 'demoProfile' in credential) headers.set('X-ClearPath-Demo-Profile', credential.demoProfile)
  if (credential && 'bearerToken' in credential) headers.set('Authorization', `Bearer ${credential.bearerToken}`)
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

export async function api<T>(credential: Credential | null, path: string, init?: RequestInit): Promise<T> {
  return (await request(credential, path, init)).json()
}

export async function getAsset(credential: Credential, versionId: string, signal: AbortSignal) {
  return (await request(credential, `/api/versions/${versionId}/asset`, { signal })).blob()
}

export function errorMessage(error: unknown) {
  return error instanceof ApiError ? error.message : 'Could not reach ClearPath. Try again.'
}

export function reviewPath(submissionId: string) {
  return `/reviews/${submissionId}`
}
