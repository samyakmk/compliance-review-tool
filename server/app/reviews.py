"""Version-scoped review persistence and human disposition."""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, defer

from app.auth import MissingRecord, Principal, StateConflict, require_role
from app.catalog import CATALOG_LOCK, ReferenceCatalog, review_catalog
from app.data import InvalidInput, assign_reviewer, audit, get_version, lock_current_version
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
    ReviewJudgment,
    ReviewMode,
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
from app.review_supervision import (
    MANUAL,
    ApprovalIssue,
    Assessment,
    ReviewItem,
    approval_issues,
    finding_dismissed,
    review_items,
    review_state,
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
    assessments: list[Assessment]
    review_state_id: UUID | None
    items: list[ReviewItem]
    approval_issues: list[ApprovalIssue]
    dismissed_finding_ids: list[UUID]


def queue_review(
    session: Session,
    actor: Principal,
    version_id: UUID,
    *,
    engine_version: str,
    reference: ReferenceCatalog | None = None,
) -> ReviewRun:
    require_role(actor, Role.REVIEWER)
    return _queue_review(
        session, actor, version_id, engine_version=engine_version,
        reference=reference,
    )

def queue_initial_review(
    session: Session,
    actor: Principal,
    version_id: UUID,
    *,
    engine_version: str,
    reference: ReferenceCatalog | None = None,
) -> ReviewRun:
    """Queue the first attempt on a version created by this submitter."""
    require_role(actor, Role.SUBMITTER)
    version = get_version(session, actor, version_id)
    if version.created_by_id != actor.id:
        raise MissingRecord("Submission version not found.")
    return _queue_review(
        session, actor, version_id, engine_version=engine_version, initial_only=True,
        reference=reference,
    )


def _queue_review(
    session: Session,
    actor: Principal,
    version_id: UUID,
    *,
    engine_version: str,
    initial_only: bool = False,
    reference: ReferenceCatalog | None = None,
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
        reference=reference,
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
    state = review_state(session, run)
    dispositions = {item.finding_id: item for item in overrides}
    assessments = state.latest
    return ReviewDetails(
        run, product, steps, findings, overrides, state.assessments, state.revision,
        review_items(run, product, steps, findings, state),
        approval_issues(run, steps, findings, overrides, state),
        [item.id for item in findings if finding_dismissed(item, dispositions, assessments)],
    )


def record_assessment(
    session: Session, actor: Principal, version_id: UUID, run_id: UUID, target: str,
    judgment: ReviewJudgment, reason: str, correction: str, evidence: str,
    expected_assessment_id: UUID | None,
    finding_severity: Severity | None = None,
) -> AuditEvent:
    require_role(actor, Role.REVIEWER)
    if session.get(SubmissionVersion, version_id, with_for_update=True) is None:
        raise MissingRecord("Submission version not found.")
    review = read_review(session, actor, version_id, run_id)
    if review.run.status in {RunStatus.QUEUED, RunStatus.RUNNING}:
        raise StateConflict("Wait for the attempt to finish before recording an assessment.")
    item = next((item for item in review.items if item.target == target), None)
    if item is None:
        try:
            if not target.startswith("manual:") or str(UUID(target[7:])) != target[7:]:
                raise ValueError
        except ValueError:
            raise MissingRecord("Review item not found for this attempt.") from None
        if judgment == ReviewJudgment.USE_AUTOMATION or not correction.strip():
            raise InvalidInput("Describe the reviewer-added check and record its assessment.")
    current_id = next(
        (entry.id for entry in reversed(review.assessments) if entry.target == target), None,
    )
    if current_id != expected_assessment_id:
        raise StateConflict("A newer assessment was recorded. Review it before saving.")
    if not reason.strip():
        raise InvalidInput("An assessment requires a rationale.")
    if target == MANUAL and judgment == ReviewJudgment.CLEARED and not evidence.strip():
        raise InvalidInput("An overall manual review requires verified evidence or a location.")
    if finding_severity is not None and not target.startswith("finding:"):
        raise InvalidInput("Severity can be revised on a finding.")
    event = AuditEvent(
        action=AuditAction.REVIEW_ADJUSTED, actor_id=actor.id, version_id=version_id, run_id=run_id,
        details={
            "target": target, "title": item.title if item else correction,
            "judgment": judgment, "reason": reason, "correction": correction,
            "evidence": evidence, "attempt": review.run.attempt,
            "finding_severity": finding_severity,
        },
    )
    session.add(event)
    session.flush()
    return event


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
    expected_review_state_id: UUID | None | Literal[False] = False,
    handoff_reviewer_id: UUID | None = None,
    expected_reviewer_id: UUID | None | Literal[False] = False,
    review_mode: ReviewMode | None = None,
    handling_seconds: int | None = None,
) -> Decision:
    require_role(actor, Role.REVIEWER)
    if outcome == Outcome.APPROVED:
        session.execute(select(func.pg_advisory_xact_lock_shared(CATALOG_LOCK)))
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
    applied_state_id = None
    if outcome == Outcome.APPROVED:
        version = session.get_one(SubmissionVersion, version_id, with_for_update=True)
        review = _approval_run(session, actor, version, run_id, expected_review_state_id)
        run_id = review.run.id
        applied_state_id = review.review_state_id
    if handoff_reviewer_id is not None:
        if outcome != Outcome.ESCALATED:
            raise InvalidInput("A handoff reviewer is only available for escalation.")
        version = session.get_one(SubmissionVersion, version_id)
        assign_reviewer(
            session, actor, version.submission_id, handoff_reviewer_id,
            expected_reviewer_id=expected_reviewer_id,
        )
    if (review_mode is None) != (handling_seconds is None) or (
        handling_seconds is not None and not 1 <= handling_seconds <= 14400
    ):
        raise InvalidInput("A handling sample requires a review mode and 1 to 14400 seconds.")
    decision = Decision(
        version_id=version_id,
        reviewer_id=actor.id,
        outcome=outcome,
        reason=reason,
        run_id=run_id,
        review_mode=review_mode,
        handling_seconds=handling_seconds,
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
            "review_state_id": str(applied_state_id) if applied_state_id else None,
            "review_mode": review_mode,
            "handling_seconds": handling_seconds,
        },
        actor_id=actor.id,
        version_id=version_id,
        run_id=run_id,
    )
    return decision


def _approval_run(
    session: Session, actor: Principal, version: SubmissionVersion, cited_run_id: UUID | None,
    expected_review_state_id: UUID | None | Literal[False],
) -> ReviewDetails:
    latest = session.scalar(_runs_for_version(version.id).limit(1))
    if latest is None:
        raise StateConflict("Queue checks to capture the current catalog before approving.")
    if cited_run_id is not None and cited_run_id != latest.id:
        raise StateConflict("Use the latest review attempt to approve this version.")
    product, organization = session.execute(
        select(Product, Organization)
        .select_from(Submission)
        .join(Product, Product.id == Submission.product_id)
        .join(Organization, Organization.id == Submission.organization_id)
        .where(Submission.id == version.submission_id),
    ).one()
    approved_product, policies = review_catalog(
        session, product, version.channel, organization.kind,
    )
    if latest.product_revision_id != approved_product.id or {
        code: item.get("revision_id") for code, item in latest.policies.items()
    } != {code: item["revision_id"] for code, item in policies.items()}:
        raise StateConflict("The product or policy catalog changed. Rerun checks before approving.")
    review = read_review(session, actor, version.id, latest.id)
    if review.run.status in {RunStatus.QUEUED, RunStatus.RUNNING}:
        raise StateConflict("Wait for the latest attempt to finish before approving.")
    if expected_review_state_id is not False and review.review_state_id != expected_review_state_id:
        raise StateConflict("A reviewer changed this assessment. Review the updates before saving.")
    if review.approval_issues:
        raise StateConflict(f"{review.approval_issues[0].title} before approving.")
    return review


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
    if session.get(SubmissionVersion, version_id, with_for_update=True) is None:
        raise MissingRecord("Finding not found for this version.")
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
