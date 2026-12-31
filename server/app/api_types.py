"""Public data contracts for submissions and review execution."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.models import (
    ApprovedCopy,
    ApprovedTerm,
    Category,
    Disposition,
    Evidence,
    JsonObject,
    PolicySnapshot,
    RunStatus,
    Severity,
    Stage,
    StepStatus,
)


class FromRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ProductOption(BaseModel):
    id: UUID
    code: str
    category: Category
    name: str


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
    claims: dict[str, ApprovedCopy]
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
