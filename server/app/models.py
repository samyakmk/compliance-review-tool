"""PostgreSQL records for the catalog, submissions, and review history."""

from datetime import date, datetime
from enum import IntEnum, StrEnum
from typing import Literal, NotRequired, TypedDict
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base as Base

type JsonValue = str | int | float | bool | None | list[JsonValue] | dict[str, JsonValue]
type JsonObject = dict[str, JsonValue]

MAX_ASSET_BYTES = 5 * 1024 * 1024
MAX_ASSETS = 10


class Category(StrEnum):
    PERSONAL_LOAN = "personal_loan"
    CREDIT_CARD = "credit_card"
    MORTGAGE_PREQUALIFICATION = "mortgage_prequalification"


class PolicyKind(StrEnum):
    REGULATORY = "regulatory"
    INTERNAL = "internal"


class OrganizationKind(StrEnum):
    INTERNAL_TEAM = "internal_team"
    AFFILIATE = "affiliate"


class Role(StrEnum):
    SUBMITTER = "submitter"
    REVIEWER = "reviewer"
    POLICY_ADMIN = "policy_admin"


class Channel(StrEnum):
    EMAIL = "email"
    PAID_SOCIAL = "paid_social"
    LANDING_PAGE = "landing_page"
    PRINT = "print"
    OTHER = "other"


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class StepStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class Stage(IntEnum):
    EXTRACT_CONTENT = 1
    IDENTIFY_POLICIES = 2
    VERIFY_CLAIMS = 3
    CHECK_DISCLOSURES = 4
    CHECK_MISLEADING_CONTENT = 5
    GENERATE_FINDINGS = 6
    SUMMARIZE = 7


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Outcome(StrEnum):
    APPROVED = "approved"
    CHANGES_REQUESTED = "changes_requested"
    ESCALATED = "escalated"


class Disposition(StrEnum):
    DISMISSED = "dismissed"
    REINSTATED = "reinstated"


class AuditAction(StrEnum):
    PRODUCT_PUBLISHED = "product_published"
    POLICY_PUBLISHED = "policy_published"
    VERSION_SUBMITTED = "version_submitted"
    REVIEWER_ASSIGNED = "reviewer_assigned"
    REVIEW_QUEUED = "review_queued"
    REVIEW_STARTED = "review_started"
    REVIEW_FINISHED = "review_finished"
    DECISION_RECORDED = "decision_recorded"
    FINDING_OVERRIDDEN = "finding_overridden"
    REVIEW_ADJUSTED = "review_adjusted"


class ReviewJudgment(StrEnum):
    CLEARED = "cleared"
    ISSUE = "issue"
    UNCERTAIN = "uncertain"
    USE_AUTOMATION = "use_automation"


class ReviewMode(StrEnum):
    ASSISTED = "assisted"
    MANUAL = "manual"


class ApprovedTerm(TypedDict):
    value: str | int | bool | list[str] | list[int]
    unit: str


class ApprovedCopy(TypedDict):
    text: str
    condition: str


class MarketingClaim(ApprovedCopy):
    status: NotRequired[Literal["approved", "restricted"]]


class PolicySnapshot(TypedDict):
    revision: int
    revision_id: str
    title: str
    kind: str
    requirement: str
    source: str
    category: str | None
    channel: str | None
    organization_kind: str | None


class Evidence(TypedDict):
    quote: str
    locator: str
    page: NotRequired[int]


def choices[E: StrEnum](enum: type[E], name: str) -> Enum:
    return Enum(
        enum,
        values_callable=lambda members: [member.value for member in members],
        native_enum=False,
        create_constraint=True,
        name=name,
    )


class Record:
    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.clock_timestamp(),
    )


class Organization(Record, Base):
    __tablename__ = "organizations"

    slug: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(160))
    kind: Mapped[OrganizationKind] = mapped_column(choices(OrganizationKind, "organization_kind"))


class Account(Record, Base):
    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="normalized_email"),
        CheckConstraint(
            "(role = 'submitter') = (organization_id IS NOT NULL)",
            name="submitter_membership",
        ),
    )

    email: Mapped[str] = mapped_column(String(254), unique=True)
    display_name: Mapped[str] = mapped_column(String(160))
    role: Mapped[Role] = mapped_column(choices(Role, "role"))
    organization_id: Mapped[UUID | None] = mapped_column(ForeignKey("organizations.id"))
    active: Mapped[bool] = mapped_column(server_default=text("true"))
    token_digest: Mapped[str | None] = mapped_column(String(64), unique=True)


class Product(Record, Base):
    __tablename__ = "products"

    code: Mapped[str] = mapped_column(String(80), unique=True)
    category: Mapped[Category] = mapped_column(choices(Category, "category"))


class ProductRevision(Record, Base):
    __tablename__ = "product_revisions"
    __table_args__ = (
        UniqueConstraint("product_id", "revision"),
        UniqueConstraint("id", "product_id"),
        CheckConstraint("revision > 0", name="positive_revision"),
    )

    product_id: Mapped[UUID] = mapped_column(ForeignKey("products.id"))
    revision: Mapped[int]
    name: Mapped[str] = mapped_column(String(160))
    terms: Mapped[dict[str, ApprovedTerm]] = mapped_column(JSONB)
    claims: Mapped[dict[str, MarketingClaim]] = mapped_column(JSONB)
    disclosures: Mapped[dict[str, ApprovedCopy]] = mapped_column(JSONB)
    published_by_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))


class Policy(Record, Base):
    __tablename__ = "policies"

    code: Mapped[str] = mapped_column(String(80), unique=True)


class PolicyRevision(Record, Base):
    __tablename__ = "policy_revisions"
    __table_args__ = (
        UniqueConstraint("policy_id", "revision"),
        CheckConstraint("revision > 0", name="positive_revision"),
    )

    policy_id: Mapped[UUID] = mapped_column(ForeignKey("policies.id"))
    revision: Mapped[int]
    title: Mapped[str] = mapped_column(String(160))
    kind: Mapped[PolicyKind] = mapped_column(choices(PolicyKind, "policy_kind"))
    requirement: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(255))
    category: Mapped[Category | None] = mapped_column(choices(Category, "category"))
    channel: Mapped[Channel | None] = mapped_column(choices(Channel, "channel"))
    organization_kind: Mapped[OrganizationKind | None] = mapped_column(
        choices(OrganizationKind, "organization_kind"),
    )
    active: Mapped[bool]
    published_by_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))


class Submission(Record, Base):
    __tablename__ = "submissions"
    __table_args__ = (UniqueConstraint("id", "product_id"),)

    product_id: Mapped[UUID] = mapped_column(ForeignKey("products.id"))
    organization_id: Mapped[UUID] = mapped_column(ForeignKey("organizations.id"), index=True)
    created_by_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    reviewer_id: Mapped[UUID | None] = mapped_column(ForeignKey("accounts.id"), index=True)
    due_on: Mapped[date | None]


class Asset(Record, Base):
    __tablename__ = "assets"
    __table_args__ = (
        CheckConstraint(f"size_bytes BETWEEN 1 AND {MAX_ASSET_BYTES}", name="size_limit"),
        CheckConstraint("size_bytes = octet_length(content)", name="content_length"),
        CheckConstraint("sha256 = encode(sha256(content), 'hex')", name="content_digest"),
    )

    filename: Mapped[str] = mapped_column(String(255))
    media_type: Mapped[str] = mapped_column(String(127))
    size_bytes: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True, deferred_raiseload=True)


class SubmissionVersion(Record, Base):
    __tablename__ = "submission_versions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["submission_id", "product_id"],
            ["submissions.id", "submissions.product_id"],
        ),
        UniqueConstraint("submission_id", "number"),
        UniqueConstraint("id", "product_id"),
        CheckConstraint("number > 0", name="positive_number"),
        CheckConstraint(
            "jsonb_typeof(google_drive_links) = 'array' AND "
            f"jsonb_array_length(google_drive_links) BETWEEN 0 AND {MAX_ASSETS} AND "
            "(asset_id IS NOT NULL OR jsonb_array_length(google_drive_links) > 0)",
            name="marketing_assets",
        ),
    )

    submission_id: Mapped[UUID]
    product_id: Mapped[UUID]
    number: Mapped[int]
    asset_id: Mapped[UUID | None] = mapped_column(ForeignKey("assets.id"), unique=True)
    google_drive_links: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    created_by_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    title: Mapped[str] = mapped_column(String(200))
    channel: Mapped[Channel] = mapped_column(choices(Channel, "channel"))
    audience: Mapped[str] = mapped_column(String(200))
    campaign_context: Mapped[JsonObject] = mapped_column(JSONB)


class VersionAttachment(Base):
    __tablename__ = "version_attachments"
    __table_args__ = (
        CheckConstraint(f"position BETWEEN 2 AND {MAX_ASSETS}", name="additional_position"),
    )

    version_id: Mapped[UUID] = mapped_column(
        ForeignKey("submission_versions.id", deferrable=True, initially="DEFERRED"),
        primary_key=True,
    )
    position: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[UUID] = mapped_column(ForeignKey("assets.id"), unique=True)


class ReviewRun(Record, Base):
    __tablename__ = "review_runs"
    __table_args__ = (
        ForeignKeyConstraint(
            ["version_id", "product_id"],
            ["submission_versions.id", "submission_versions.product_id"],
        ),
        ForeignKeyConstraint(
            ["product_revision_id", "product_id"],
            ["product_revisions.id", "product_revisions.product_id"],
        ),
        ForeignKeyConstraint(
            ["retry_of_run_id", "version_id"], ["review_runs.id", "review_runs.version_id"],
        ),
        UniqueConstraint("id", "version_id"),
        UniqueConstraint("version_id", "attempt"),
        CheckConstraint("attempt > 0", name="positive_attempt"),
        CheckConstraint("jsonb_typeof(policies) = 'object'", name="policy_snapshot_object"),
        CheckConstraint(
            "(status = 'queued' AND started_at IS NULL AND finished_at IS NULL "
            "AND error IS NULL AND summary IS NULL) OR "
            "(status = 'running' AND started_at IS NOT NULL AND finished_at IS NULL "
            "AND error IS NULL AND summary IS NULL) OR "
            "(status = 'succeeded' AND started_at IS NOT NULL AND finished_at IS NOT NULL "
            "AND error IS NULL AND summary IS NOT NULL) OR "
            "(status = 'failed' AND finished_at IS NOT NULL AND error IS NOT NULL "
            "AND summary IS NULL)",
            name="status_fields",
        ),
        Index(
            "uq_review_runs_open_version",
            "version_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
        Index(
            "ix_review_runs_available",
            "available_at", "id",
            postgresql_where=text("status = 'queued'"),
        ),
        Index(
            "ix_review_runs_started",
            "started_at", "id",
            postgresql_where=text("status = 'running'"),
        ),
    )

    version_id: Mapped[UUID]
    product_id: Mapped[UUID]
    product_revision_id: Mapped[UUID]
    policies: Mapped[dict[str, PolicySnapshot]] = mapped_column(JSONB)
    attempt: Mapped[int]
    requested_by_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    engine_version: Mapped[str] = mapped_column(String(100))
    status: Mapped[RunStatus] = mapped_column(choices(RunStatus, "run_status"))
    retry_of_run_id: Mapped[UUID | None] = mapped_column(unique=True)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp(),
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    summary: Mapped[JsonObject | None] = mapped_column(JSONB(none_as_null=True))
    error: Mapped[str | None] = mapped_column(Text)


class ReviewRequest(Base):
    """A committed API mutation receipt, scoped to the authenticated account."""

    __tablename__ = "review_requests"
    __table_args__ = (
        CheckConstraint(
            "num_nonnulls(run_id, decision_id, override_id, assessment_id) = 1", name="one_result",
        ),
    )

    actor_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    request_digest: Mapped[str] = mapped_column(String(64))
    run_id: Mapped[UUID | None] = mapped_column(ForeignKey("review_runs.id"), unique=True)
    decision_id: Mapped[UUID | None] = mapped_column(ForeignKey("decisions.id"), unique=True)
    override_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("finding_overrides.id"), unique=True,
    )
    assessment_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("audit_events.id"), unique=True,
    )


class ReviewStep(Record, Base):
    __tablename__ = "review_steps"
    __table_args__ = (
        UniqueConstraint("run_id", "position"),
        UniqueConstraint("id", "run_id"),
        CheckConstraint(f"position BETWEEN 1 AND {len(Stage)}", name="stage_position"),
        CheckConstraint(
            "(status = 'running' AND finished_at IS NULL AND error IS NULL AND result IS NULL) OR "
            "(status = 'succeeded' AND finished_at IS NOT NULL AND error IS NULL "
            "AND result IS NOT NULL) OR "
            "(status = 'failed' AND finished_at IS NOT NULL AND error IS NOT NULL)",
            name="status_fields",
        ),
    )

    run_id: Mapped[UUID] = mapped_column(ForeignKey("review_runs.id"))
    position: Mapped[int]
    status: Mapped[StepStatus] = mapped_column(choices(StepStatus, "step_status"))
    inputs: Mapped[JsonObject] = mapped_column(JSONB)
    result: Mapped[JsonObject | None] = mapped_column(JSONB(none_as_null=True))
    evidence: Mapped[list[Evidence]] = mapped_column(JSONB)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(Text)

    @property
    def started_at(self) -> datetime:
        return self.created_at


class Finding(Record, Base):
    __tablename__ = "findings"
    __table_args__ = (
        ForeignKeyConstraint(["step_id", "run_id"], ["review_steps.id", "review_steps.run_id"]),
        UniqueConstraint("id", "run_id"),
        CheckConstraint("jsonb_array_length(evidence) > 0", name="has_evidence"),
        Index("ix_findings_run_id", "run_id"),
    )

    step_id: Mapped[UUID]
    run_id: Mapped[UUID]
    policy_code: Mapped[str | None] = mapped_column(String(80))
    severity: Mapped[Severity] = mapped_column(choices(Severity, "severity"))
    title: Mapped[str] = mapped_column(String(200))
    reasoning: Mapped[str] = mapped_column(Text)
    evidence: Mapped[list[Evidence]] = mapped_column(JSONB)
    correction: Mapped[str] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(String(40))
    uncertainty: Mapped[str | None] = mapped_column(Text)
    product_refs: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))


class Decision(Record, Base):
    __tablename__ = "decisions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "version_id"], ["review_runs.id", "review_runs.version_id"]
        ),
        CheckConstraint("length(btrim(reason)) > 0", name="reason_required"),
        CheckConstraint(
            "(review_mode IS NULL AND handling_seconds IS NULL) OR "
            "(review_mode IS NOT NULL AND review_mode IN ('assisted', 'manual') "
            "AND handling_seconds IS NOT NULL "
            "AND handling_seconds BETWEEN 1 AND 14400)",
            name="valid_handling_sample",
        ),
    )

    version_id: Mapped[UUID] = mapped_column(ForeignKey("submission_versions.id"), index=True)
    run_id: Mapped[UUID | None]
    reviewer_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    outcome: Mapped[Outcome] = mapped_column(choices(Outcome, "outcome"))
    reason: Mapped[str] = mapped_column(Text)
    review_mode: Mapped[str | None] = mapped_column(String(8))
    handling_seconds: Mapped[int | None]


class FindingOverride(Record, Base):
    __tablename__ = "finding_overrides"
    __table_args__ = (
        ForeignKeyConstraint(["finding_id", "run_id"], ["findings.id", "findings.run_id"]),
        ForeignKeyConstraint(
            ["run_id", "version_id"], ["review_runs.id", "review_runs.version_id"]
        ),
        CheckConstraint("length(btrim(reason)) > 0", name="reason_required"),
    )

    finding_id: Mapped[UUID] = mapped_column(index=True)
    run_id: Mapped[UUID]
    version_id: Mapped[UUID] = mapped_column(index=True)
    reviewer_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    disposition: Mapped[Disposition] = mapped_column(choices(Disposition, "disposition"))
    reason: Mapped[str] = mapped_column(Text)


class AuditEvent(Record, Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        ForeignKeyConstraint(
            ["run_id", "version_id"], ["review_runs.id", "review_runs.version_id"]
        ),
        CheckConstraint("run_id IS NULL OR version_id IS NOT NULL", name="run_requires_version"),
    )

    version_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("submission_versions.id"), index=True
    )
    run_id: Mapped[UUID | None]
    actor_id: Mapped[UUID | None] = mapped_column(ForeignKey("accounts.id"))
    action: Mapped[AuditAction] = mapped_column(choices(AuditAction, "audit_action"))
    details: Mapped[JsonObject] = mapped_column(JSONB)
