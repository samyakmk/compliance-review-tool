"""Version-scoped review persistence and human disposition."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, defer

from app.auth import MissingRecord, Principal, StateConflict, require_role
from app.catalog import review_catalog
from app.data import InvalidInput, audit, get_version, lock_current_version
from app.models import (
    Account,
    AuditAction,
    AuditEvent,
    Decision,
    Disposition,
    Evidence,
    Finding,
    FindingOverride,
    JsonObject,
    Organization,
    Outcome,
    Product,
    ProductRevision,
    ReviewRun,
    ReviewStep,
    Role,
    RunStatus,
    Severity,
    Stage,
    StepStatus,
    Submission,
    SubmissionVersion,
)


@dataclass(frozen=True)
class FindingInput:
    title: str
    severity: Severity
    reasoning: str
    evidence: list[Evidence]
    correction: str
    policy_code: str | None = None
    category: str | None = None
    uncertainty: str | None = None
    product_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReviewDetails:
    run: ReviewRun
    product: ProductRevision
    steps: list[ReviewStep]
    findings: list[Finding]
    overrides: list[FindingOverride]


def queue_review(
    session: Session,
    actor: Principal,
    version_id: UUID,
    *,
    engine_version: str,
) -> ReviewRun:
    require_role(actor, Role.REVIEWER)
    return _queue_review(session, actor, version_id, engine_version=engine_version)


def queue_initial_review(
    session: Session,
    actor: Principal,
    version_id: UUID,
    *,
    engine_version: str,
    reference_policy_codes: tuple[str, ...] | None = None,
) -> ReviewRun:
    """Queue the first attempt on a version created by this submitter."""
    require_role(actor, Role.SUBMITTER)
    version = get_version(session, actor, version_id)
    if version.created_by_id != actor.id:
        raise MissingRecord("Submission version not found.")
    return _queue_review(
        session, actor, version_id, engine_version=engine_version, initial_only=True,
        reference_policy_codes=reference_policy_codes,
    )


def _queue_review(
    session: Session,
    actor: Principal,
    version_id: UUID,
    *,
    engine_version: str,
    initial_only: bool = False,
    reference_policy_codes: tuple[str, ...] | None = None,
) -> ReviewRun:
    if not engine_version.strip() or len(engine_version) > 100:
        raise ValueError("Provide a review engine version of up to 100 characters.")
    version = session.scalar(
        select(SubmissionVersion)
        .where(
            SubmissionVersion.id == version_id,
        )
        .with_for_update()
    )
    if version is None:
        raise MissingRecord("Submission version not found.")
    latest = session.scalar(
        select(ReviewRun)
        .where(ReviewRun.version_id == version_id)
        .order_by(ReviewRun.attempt.desc())
        .limit(1)
    )
    if latest is not None and initial_only:
        raise StateConflict("The first review has already been queued for this version.")
    if latest is not None and latest.status in {RunStatus.QUEUED, RunStatus.RUNNING}:
        raise StateConflict("A review is already open for this version.")

    product, organization = session.execute(
        select(Product, Organization)
        .select_from(Submission)
        .join(Product, Product.id == Submission.product_id)
        .join(Organization, Organization.id == Submission.organization_id)
        .where(Submission.id == version.submission_id),
    ).one()
    approved_product, policies = review_catalog(
        session, product, version.channel, organization.kind,
        reference_policy_codes=reference_policy_codes,
    )
    return _add_run(session, ReviewRun(
        version_id=version.id,
        product_id=product.id,
        product_revision_id=approved_product.id,
        policies=policies,
        attempt=latest.attempt + 1 if latest else 1,
        requested_by_id=actor.id,
        engine_version=engine_version,
        status=RunStatus.QUEUED,
    ))


def _add_run(session: Session, run: ReviewRun) -> ReviewRun:
    session.add(run)
    session.flush()
    details: JsonObject = {"attempt": run.attempt}
    if run.retry_of_run_id is not None:
        details["retry_of_run_id"] = str(run.retry_of_run_id)
    audit(
        session,
        AuditAction.REVIEW_QUEUED,
        details,
        actor_id=run.requested_by_id if run.retry_of_run_id is None else None,
        version_id=run.version_id,
        run_id=run.id,
    )
    return run


def _runs_for_version(version_id: UUID) -> Select[tuple[ReviewRun]]:
    return (
        select(ReviewRun)
        .where(ReviewRun.version_id == version_id)
        .order_by(ReviewRun.attempt.desc())
    )


def list_reviews(session: Session, actor: Principal, version_id: UUID) -> list[ReviewRun]:
    require_role(actor, Role.REVIEWER)
    get_version(session, actor, version_id)
    return list(session.scalars(_runs_for_version(version_id)))


def list_review_progress(session: Session, actor: Principal, version_id: UUID) -> list[ReviewRun]:
    get_version(session, actor, version_id)
    query = _runs_for_version(version_id).options(
        defer(ReviewRun.policies, raiseload=True),
        defer(ReviewRun.summary, raiseload=True),
    )
    return list(session.scalars(query))


def _review_for_version(
    session: Session, version_id: UUID, run_id: UUID, *, lock: bool = False,
) -> ReviewRun:
    query = select(ReviewRun).where(
        ReviewRun.id == run_id,
        ReviewRun.version_id == version_id,
    )
    run = session.scalar(query.with_for_update(read=True) if lock else query)
    if run is None:
        raise MissingRecord("Review run not found for this version.")
    return run


def review_progress(
    session: Session, actor: Principal, version_id: UUID, run_id: UUID,
) -> tuple[ReviewRun, list[ReviewStep]]:
    get_version(session, actor, version_id)
    run = _review_for_version(session, version_id, run_id, lock=True)
    steps = session.scalars(
        select(ReviewStep)
        .where(ReviewStep.run_id == run_id)
        .options(
            defer(ReviewStep.inputs, raiseload=True),
            defer(ReviewStep.result, raiseload=True),
            defer(ReviewStep.evidence, raiseload=True),
        )
        .order_by(ReviewStep.position)
    )
    return run, list(steps)


def read_review(
    session: Session, actor: Principal, version_id: UUID, run_id: UUID
) -> ReviewDetails:
    require_role(actor, Role.REVIEWER)
    run = _review_for_version(session, version_id, run_id, lock=True)
    product = session.get_one(ProductRevision, run.product_revision_id)
    steps = list(
        session.scalars(
            select(ReviewStep).where(ReviewStep.run_id == run_id).order_by(ReviewStep.position)
        )
    )
    findings = list(
        session.scalars(
            select(Finding).where(Finding.run_id == run_id).order_by(Finding.created_at, Finding.id)
        )
    )
    overrides = list(
        session.scalars(
            select(FindingOverride)
            .where(FindingOverride.run_id == run_id)
            .order_by(FindingOverride.created_at, FindingOverride.id)
        )
    )
    return ReviewDetails(run, product, steps, findings, overrides)


def list_decisions(session: Session, actor: Principal, version_id: UUID) -> list[Decision]:
    get_version(session, actor, version_id)
    return list(
        session.scalars(
            select(Decision)
            .where(Decision.version_id == version_id)
            .order_by(Decision.created_at.desc(), Decision.id.desc())
        )
    )


def list_audit(session: Session, actor: Principal, version_id: UUID) -> list[AuditEvent]:
    require_role(actor, Role.REVIEWER)
    get_version(session, actor, version_id)
    return list(
        session.scalars(
            select(AuditEvent)
            .where(AuditEvent.version_id == version_id)
            .order_by(AuditEvent.created_at, AuditEvent.id)
        )
    )


def submission_audit(
    session: Session, actor: Principal, submission_id: UUID,
) -> list[tuple[AuditEvent, UUID, int, str | None]]:
    require_role(actor, Role.REVIEWER)
    if session.get(Submission, submission_id) is None:
        raise MissingRecord("Submission not found.")
    return [
        (event, version_id, number, name)
        for event, version_id, number, name in session.execute(
            select(AuditEvent, SubmissionVersion.id, SubmissionVersion.number, Account.display_name)
            .join(SubmissionVersion, SubmissionVersion.id == AuditEvent.version_id)
            .outerjoin(Account, Account.id == AuditEvent.actor_id)
            .where(SubmissionVersion.submission_id == submission_id)
            .order_by(AuditEvent.created_at, AuditEvent.id)
        )
    ]


def record_decision(
    session: Session,
    actor: Principal,
    version_id: UUID,
    outcome: Outcome,
    reason: str,
    *,
    run_id: UUID | None = None,
    expected_decision_id: UUID | None | Literal[False] = False,
) -> Decision:
    require_role(actor, Role.REVIEWER)
    lock_current_version(session, actor, version_id)
    if not reason.strip():
        raise InvalidInput("A decision requires a reason.")
    if run_id is not None:
        _review_for_version(session, version_id, run_id)
    if expected_decision_id is not False:
        current_id = session.scalar(
            select(Decision.id).where(Decision.version_id == version_id)
            .order_by(Decision.created_at.desc(), Decision.id.desc()).limit(1)
        )
        if current_id != expected_decision_id:
            raise StateConflict("Another decision was recorded. Review it before saving.")
    decision = Decision(
        version_id=version_id,
        reviewer_id=actor.id,
        outcome=outcome,
        reason=reason,
        run_id=run_id,
    )
    session.add(decision)
    session.flush()
    audit(
        session,
        AuditAction.DECISION_RECORDED,
        {
            "decision_id": str(decision.id),
            "outcome": outcome,
            "reason": reason,
        },
        actor_id=actor.id,
        version_id=version_id,
        run_id=run_id,
    )
    return decision


def override_finding(
    session: Session,
    actor: Principal,
    version_id: UUID,
    finding_id: UUID,
    disposition: Disposition,
    reason: str,
    *,
    expected_override_id: UUID | None | Literal[False] = False,
) -> FindingOverride:
    require_role(actor, Role.REVIEWER)
    if not reason.strip():
        raise InvalidInput("An override requires a reason.")
    finding = session.scalar(
        select(Finding)
        .join(ReviewRun, ReviewRun.id == Finding.run_id)
        .where(
            Finding.id == finding_id,
            ReviewRun.version_id == version_id,
        )
        .with_for_update(of=Finding, key_share=True)
    )
    if finding is None:
        raise MissingRecord("Finding not found for this version.")
    current = session.scalar(
        select(FindingOverride).where(FindingOverride.finding_id == finding_id)
        .order_by(FindingOverride.created_at.desc(), FindingOverride.id.desc()).limit(1)
    )
    current_id = current.id if current else None
    if expected_override_id is not False and current_id != expected_override_id:
        raise StateConflict("Another override was recorded. Review it before saving.")
    previous = current.disposition if current else Disposition.REINSTATED
    if disposition == previous:
        raise StateConflict("This finding already has that disposition.")
    override = FindingOverride(
        finding_id=finding.id,
        run_id=finding.run_id,
        version_id=version_id,
        reviewer_id=actor.id,
        disposition=disposition,
        reason=reason,
    )
    session.add(override)
    session.flush()
    audit(
        session,
        AuditAction.FINDING_OVERRIDDEN,
        {
            "override_id": str(override.id),
            "finding_id": str(finding.id),
            "finding_title": finding.title,
            "disposition": disposition,
            "reason": reason,
        },
        actor_id=actor.id,
        version_id=version_id,
        run_id=finding.run_id,
    )
    return override


# Execution writes are called by the trusted server worker. The run row serializes step writes.
def _lock_run(session: Session, run_id: UUID, *allowed: RunStatus) -> ReviewRun:
    run = session.scalar(
        select(ReviewRun)
        .where(ReviewRun.id == run_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if run is None:
        raise MissingRecord("Review run not found.")
    if run.status not in allowed:
        raise StateConflict(f"This operation cannot proceed while the review is {run.status}.")
    return run


def _active_step(session: Session, run_id: UUID, stage: Stage) -> ReviewStep:
    step = session.scalar(
        select(ReviewStep).where(
            ReviewStep.run_id == run_id,
            ReviewStep.position == stage.value,
            ReviewStep.status == StepStatus.RUNNING,
        )
    )
    if step is None:
        raise StateConflict("This review step is inactive.")
    return step


def start_review(session: Session, run_id: UUID) -> None:
    run = _lock_run(session, run_id, RunStatus.QUEUED)
    run.status = RunStatus.RUNNING
    run.started_at = datetime.now(UTC)
    audit(session, AuditAction.REVIEW_STARTED, {}, version_id=run.version_id, run_id=run.id)


def start_step(session: Session, run_id: UUID, stage: Stage, inputs: JsonObject) -> ReviewStep:
    _lock_run(session, run_id, RunStatus.RUNNING)
    latest = session.scalar(
        select(ReviewStep)
        .where(ReviewStep.run_id == run_id)
        .order_by(ReviewStep.position.desc())
        .limit(1)
    )
    if latest is not None and latest.status != StepStatus.SUCCEEDED:
        raise StateConflict("Complete the current step first.")
    if stage.value != (latest.position + 1 if latest else 1):
        raise StateConflict("Review steps must run in order.")
    step = ReviewStep(
        run_id=run_id,
        position=stage.value,
        status=StepStatus.RUNNING,
        inputs=inputs,
        evidence=[],
    )
    session.add(step)
    session.flush()
    return step


def finish_step(
    session: Session,
    run_id: UUID,
    stage: Stage,
    result: JsonObject,
    evidence: list[Evidence],
) -> None:
    _lock_run(session, run_id, RunStatus.RUNNING)
    step = _active_step(session, run_id, stage)
    step.status = StepStatus.SUCCEEDED
    step.result = result
    step.evidence = evidence
    step.finished_at = datetime.now(UTC)


def record_finding(
    session: Session,
    run_id: UUID,
    stage: Stage,
    finding: FindingInput,
) -> Finding:
    run = _lock_run(session, run_id, RunStatus.RUNNING)
    step = _active_step(session, run_id, stage)
    if finding.policy_code is not None and finding.policy_code not in run.policies:
        raise ValueError("The cited policy must be in this review's captured catalog.")
    if not finding.evidence or any(
        not e["quote"].strip() or not e["locator"].strip() for e in finding.evidence
    ):
        raise ValueError("A finding requires a source quote and locator.")
    if finding.product_refs:
        approved = session.get_one(ProductRevision, run.product_revision_id)
        refs = {
            *(f"term:{key}" for key in approved.terms),
            *(f"claim:{key}" for key in approved.claims),
            *(f"disclosure:{key}" for key in approved.disclosures),
        }
        if not set(finding.product_refs) <= refs:
            raise ValueError("Product references must be in this review's captured revision.")
    result = Finding(
        run_id=run_id,
        step_id=step.id,
        policy_code=finding.policy_code,
        severity=finding.severity,
        title=finding.title,
        reasoning=finding.reasoning,
        evidence=finding.evidence,
        correction=finding.correction,
        category=finding.category,
        uncertainty=finding.uncertainty,
        product_refs=list(finding.product_refs),
    )
    session.add(result)
    session.flush()
    return result


def finish_review(session: Session, run_id: UUID, summary: JsonObject) -> None:
    run = _lock_run(session, run_id, RunStatus.RUNNING)
    completed = session.scalar(
        select(func.count())
        .select_from(ReviewStep)
        .where(
            ReviewStep.run_id == run_id,
            ReviewStep.status == StepStatus.SUCCEEDED,
        )
    )
    if completed != len(Stage):
        raise StateConflict("Complete all review steps before recording a summary.")
    run.status = RunStatus.SUCCEEDED
    run.finished_at = datetime.now(UTC)
    run.summary = summary
    audit(
        session,
        AuditAction.REVIEW_FINISHED,
        {"status": run.status},
        version_id=run.version_id,
        run_id=run.id,
    )


def fail_review(
    session: Session,
    run_id: UUID,
    error: str,
    *,
    partial_result: JsonObject | None = None,
    evidence: list[Evidence] | None = None,
    retry_at: datetime | None = None,
) -> None:
    if not error.strip():
        raise ValueError("Provide a reviewer-safe error description.")
    run = _lock_run(session, run_id, RunStatus.QUEUED, RunStatus.RUNNING)
    step = session.scalar(
        select(ReviewStep).where(
            ReviewStep.run_id == run_id,
            ReviewStep.status == StepStatus.RUNNING,
        )
    )
    finished_at = datetime.now(UTC)
    if step is not None:
        step.status = StepStatus.FAILED
        step.error = error
        step.finished_at = finished_at
        step.result = partial_result
        step.evidence = evidence or []
    run.status = RunStatus.FAILED
    run.error = error
    run.finished_at = finished_at
    audit(
        session,
        AuditAction.REVIEW_FINISHED,
        {"status": run.status},
        version_id=run.version_id,
        run_id=run.id,
    )
    if retry_at is not None and run.retry_of_run_id is None:
        _add_run(session, ReviewRun(
            version_id=run.version_id,
            product_id=run.product_id,
            product_revision_id=run.product_revision_id,
            policies=run.policies,
            attempt=run.attempt + 1,
            requested_by_id=run.requested_by_id,
            engine_version=run.engine_version,
            status=RunStatus.QUEUED,
            retry_of_run_id=run.id,
            available_at=retry_at,
        ))
