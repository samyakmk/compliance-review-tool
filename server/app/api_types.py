"""Public data contracts for submissions and review execution."""

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models import (
    ApprovedCopy,
    ApprovedTerm,
    AuditAction,
    Category,
    Channel,
    Disposition,
    Evidence,
    JsonObject,
    MarketingClaim,
    OrganizationKind,
    Outcome,
    PolicySnapshot,
    ReviewJudgment,
    ReviewMode,
    RunStatus,
    Severity,
    Stage,
    StepStatus,
)
from app.review_supervision import ApprovalIssue, Assessment, ReviewItem


class FromRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ProductOption(BaseModel):
    id: UUID
    code: str
    category: Category
    name: str


class SubmissionSummary(BaseModel):
    id: UUID
    product_id: UUID
    product_name: str
    organization_name: str
    organization_kind: OrganizationKind
    reviewer_id: UUID | None = None
    reviewer_name: str | None
    due_on: date | None
    version_id: UUID
    version_number: int
    title: str
    channel: Channel
    submitted_at: datetime
    run_id: UUID | None
    run_status: RunStatus | None
    outcome: Outcome | None
    completed_steps: int
    total_steps: int = len(Stage)
    finding_count: int
    severity: Severity | None
    catalog_stale: bool = False
    approval_needs_review: bool = False
    needs_verification: bool = False
    google_drive_only: bool = False


class Throughput(BaseModel):
    submissions: int = 0
    approvals: int = 0
    approvals_needing_review: int = 0
    revised_submissions: int = 0
    revisions: int = 0
    decided_versions: int = 0
    decisions: int = 0
    overrides: int = 0
    assignments: int = 0
    reruns: int = 0
    attempts: int = 0
    successful_attempts: int = 0
    failed_attempts: int = 0
    screened_versions: int = 0
    worker_timed_attempts: int = 0
    demo_captures: int = 0
    median_first_decision_seconds: float | None = None
    median_approval_seconds: float | None = None
    median_automation_seconds: float | None = None
    median_demo_capture_seconds: float | None = None
    assisted_samples: int = 0
    manual_samples: int = 0
    median_assisted_handling_seconds: float | None = None
    median_manual_handling_seconds: float | None = None


class ReviewMetrics(BaseModel):
    recorded: Throughput
    demo: Throughput
    manual_minutes_per_version: int


class UploadedAsset(BaseModel):
    id: UUID
    filename: str
    media_type: str
    size_bytes: int
    sha256: str


class SubmissionDetail(SubmissionSummary):
    audience: str
    campaign_context: JsonObject
    files: list[UploadedAsset] = Field(default_factory=list)
    google_drive_links: list[str]
    filename: str | None
    media_type: str | None
    size_bytes: int | None
    asset_sha256: str | None
    decision_id: UUID | None
    decision_run_id: UUID | None = None
    decision_reason: str | None
    decided_at: datetime | None


class DecisionInput(BaseModel):
    outcome: Outcome
    reason: str = Field(min_length=1, max_length=4000, pattern=r"^[^\x00]*$")
    run_id: UUID | None = None
    expected_decision_id: UUID | None = None
    expected_review_state_id: UUID | None = None
    handoff_reviewer_id: UUID | None = None
    expected_reviewer_id: UUID | None = None
    review_mode: ReviewMode | None = None
    handling_seconds: int | None = Field(default=None, ge=1, le=14400, strict=True)


class AssessmentInput(BaseModel):
    target: str = Field(min_length=1, max_length=160, pattern=r"^[^\x00]*$")
    judgment: ReviewJudgment
    reason: str = Field(min_length=1, max_length=4000, pattern=r"^[^\x00]*$")
    correction: str = Field(default="", max_length=2000, pattern=r"^[^\x00]*$")
    evidence: str = Field(default="", max_length=2000, pattern=r"^[^\x00]*$")
    finding_severity: Severity | None = None
    expected_assessment_id: UUID | None


class ReviewerAssignmentInput(BaseModel):
    reviewer_id: UUID
    expected_reviewer_id: UUID | None


class OverrideInput(BaseModel):
    disposition: Disposition
    reason: str = Field(min_length=1, max_length=4000, pattern=r"^[^\x00]*$")
    expected_override_id: UUID | None


class AuditEntry(FromRecord):
    id: UUID
    actor_id: UUID | None
    actor_name: str | None
    created_at: datetime
    action: AuditAction
    version_id: UUID
    version_number: int
    run_id: UUID | None
    details: JsonObject


class DecisionState(FromRecord):
    id: UUID
    outcome: Outcome
    reason: str
    created_at: datetime
    version_id: UUID


class ReviewAccepted(BaseModel):
    submission_id: UUID
    version_id: UUID
    run_id: UUID
    run_status: RunStatus
    progress_url: str


class RunState(FromRecord):
    id: UUID
    version_id: UUID
    attempt: int
    retry_of_run_id: UUID | None
    status: RunStatus
    created_at: datetime
    available_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None


class StepState(FromRecord):
    position: Stage
    status: StepStatus
    started_at: datetime
    finished_at: datetime | None
    error: str | None


class Progress(BaseModel):
    run: RunState
    total_steps: int = len(Stage)
    steps: list[StepState]


class RunDetail(RunState):
    engine_version: str
    product_revision_id: UUID
    policies: dict[str, PolicySnapshot]
    requested_by_id: UUID
    summary: JsonObject | None


class StepDetail(StepState):
    id: UUID
    inputs: JsonObject
    result: JsonObject | None
    evidence: list[Evidence]


class ProductSnapshot(FromRecord):
    id: UUID
    product_id: UUID
    revision: int
    name: str
    terms: dict[str, ApprovedTerm]
    claims: dict[str, MarketingClaim]
    disclosures: dict[str, ApprovedCopy]


class FindingDetail(FromRecord):
    id: UUID
    step_id: UUID
    policy_code: str | None
    product_refs: list[str]
    category: str | None
    severity: Severity
    title: str
    reasoning: str
    correction: str
    uncertainty: str | None
    evidence: list[Evidence]


class OverrideDetail(FromRecord):
    id: UUID
    finding_id: UUID
    reviewer_id: UUID
    disposition: Disposition
    reason: str
    created_at: datetime


class ExecutionDetail(BaseModel):
    run: RunDetail
    product: ProductSnapshot
    steps: list[StepDetail]
    findings: list[FindingDetail]
    overrides: list[OverrideDetail]
    assessments: list[Assessment]
    review_state_id: UUID | None
    items: list[ReviewItem]
    approval_issues: list[ApprovalIssue]
    dismissed_finding_ids: list[UUID]
