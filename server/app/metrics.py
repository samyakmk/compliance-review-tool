"""Reviewer throughput derived from version, execution, and audit records."""

from sqlalchemy import and_, extract, func, select
from sqlalchemy.orm import Session, aliased

from app.api_types import ReviewMetrics, Throughput
from app.auth import Principal, require_role
from app.data import submission_overview_query
from app.models import (
    AuditAction,
    AuditEvent,
    Decision,
    Outcome,
    ReviewMode,
    ReviewRun,
    Role,
    RunStatus,
    Submission,
    SubmissionVersion,
)

MANUAL_MINUTES_PER_VERSION = 30
SEED_PATTERN = "%-seed"


def review_metrics(session: Session, actor: Principal) -> ReviewMetrics:
    require_role(actor, Role.REVIEWER)

    seeded_version = aliased(SubmissionVersion)
    seeded = (
        select(ReviewRun.id)
        .join(seeded_version, seeded_version.id == ReviewRun.version_id)
        .where(
            seeded_version.submission_id == Submission.id,
            ReviewRun.engine_version.like(SEED_PATTERN),
        )
        .correlate(Submission)
        .exists()
    )
    versions = (
        select(
            SubmissionVersion.id,
            SubmissionVersion.submission_id,
            SubmissionVersion.number,
            SubmissionVersion.asset_id,
            SubmissionVersion.created_at,
            Submission.created_at.label("first_submitted_at"),
            func.max(SubmissionVersion.number)
            .over(partition_by=SubmissionVersion.submission_id).label("latest_number"),
            seeded.label("demo"),
        )
        .join(Submission, Submission.id == SubmissionVersion.submission_id)
        .cte("metrics_versions")
    )
    v = versions.c
    decisions = (
        select(
            Decision.version_id,
            Decision.outcome,
            Decision.created_at,
            func.min(Decision.created_at).over(partition_by=Decision.version_id).label("first_at"),
            func.count().over(partition_by=Decision.version_id).label("total"),
        )
        .distinct(Decision.version_id)
        .order_by(Decision.version_id, Decision.created_at.desc(), Decision.id.desc())
        .subquery()
    )
    d = decisions.c
    latest = v.number == v.latest_number
    approved = and_(latest, d.outcome == Outcome.APPROVED)
    approval_status = submission_overview_query(actor, approvals_only=True).subquery()
    workflow = (
        select(
            v.demo,
            func.count().filter(latest).label("submissions"),
            func.count().filter(approved).label("approvals"),
            func.count().filter(
                approval_status.c.approval_needs_review.is_(True),
            ).label("approvals_needing_review"),
            func.count().filter(and_(latest, v.number > 1)).label("revised_submissions"),
            func.count().filter(v.number > 1).label("revisions"),
            func.count(d.version_id).label("decided_versions"),
            func.coalesce(func.sum(d.total), 0).label("decisions"),
            func.percentile_cont(0.5).within_group(
                extract("epoch", d.first_at - v.created_at),
            ).filter(~v.demo).label("median_first_decision_seconds"),
            func.percentile_cont(0.5).within_group(
                extract("epoch", d.created_at - v.first_submitted_at),
            ).filter(and_(approved, ~v.demo)).label("median_approval_seconds"),
        )
        .select_from(versions)
        .outerjoin(decisions, d.version_id == v.id)
        .outerjoin(approval_status, approval_status.c.version_id == v.id)
        .group_by(v.demo)
        .subquery()
    )

    succeeded = ReviewRun.status == RunStatus.SUCCEEDED
    worker_timed = and_(
        succeeded, ~ReviewRun.engine_version.like(SEED_PATTERN),
        ReviewRun.finished_at >= ReviewRun.started_at,
    )
    capture_elapsed = ReviewRun.summary["demo_capture_seconds"].as_float()
    demo_capture = and_(succeeded, ReviewRun.engine_version.like(SEED_PATTERN), capture_elapsed > 0)
    attempts = (
        select(
            v.demo,
            func.count().label("attempts"),
            func.count().filter(succeeded).label("successful_attempts"),
            func.count().filter(ReviewRun.status == RunStatus.FAILED).label("failed_attempts"),
            func.count(func.distinct(v.id)).filter(succeeded).label("screened_versions"),
            func.count().filter(worker_timed).label("worker_timed_attempts"),
            func.percentile_cont(0.5).within_group(
                extract("epoch", ReviewRun.finished_at - ReviewRun.started_at),
            ).filter(worker_timed).label("median_automation_seconds"),
            func.count().filter(demo_capture).label("demo_captures"),
            func.percentile_cont(0.5).within_group(capture_elapsed)
            .filter(demo_capture).label("median_demo_capture_seconds"),
        )
        .select_from(versions)
        .join(ReviewRun, ReviewRun.version_id == v.id)
        .where(v.asset_id.is_not(None))
        .group_by(v.demo)
        .subquery()
    )

    actions = (
        select(
            v.demo,
            func.count().filter(AuditEvent.action.in_({
                AuditAction.FINDING_OVERRIDDEN, AuditAction.REVIEW_ADJUSTED,
            })).label("overrides"),
            func.count().filter(AuditEvent.action == AuditAction.REVIEWER_ASSIGNED)
            .label("assignments"),
            func.count().filter(and_(
                AuditEvent.action == AuditAction.REVIEW_QUEUED,
                AuditEvent.actor_id.is_not(None), ReviewRun.attempt > 1,
            )).label("reruns"),
        )
        .select_from(versions)
        .join(AuditEvent, AuditEvent.version_id == v.id)
        .outerjoin(ReviewRun, ReviewRun.id == AuditEvent.run_id)
        .group_by(v.demo)
        .subquery()
    )

    assisted = Decision.review_mode == ReviewMode.ASSISTED
    manual = Decision.review_mode == ReviewMode.MANUAL
    handling = (
        select(
            v.demo,
            func.count().filter(assisted).label("assisted_samples"),
            func.count().filter(manual).label("manual_samples"),
            func.percentile_cont(0.5).within_group(Decision.handling_seconds)
            .filter(assisted).label("median_assisted_handling_seconds"),
            func.percentile_cont(0.5).within_group(Decision.handling_seconds)
            .filter(manual).label("median_manual_handling_seconds"),
        )
        .select_from(versions).join(Decision, Decision.version_id == v.id)
        .where(Decision.handling_seconds.is_not(None)).group_by(v.demo).subquery()
    )

    query = (
        select(
            *workflow.c,
            *(func.coalesce(attempts.c[name], 0).label(name) for name in (
                "attempts", "successful_attempts", "failed_attempts", "screened_versions",
                "worker_timed_attempts", "demo_captures",
            )),
            attempts.c.median_automation_seconds, attempts.c.median_demo_capture_seconds,
            *(func.coalesce(actions.c[name], 0).label(name) for name in (
                "overrides", "assignments", "reruns",
            )),
            func.coalesce(handling.c.assisted_samples, 0).label("assisted_samples"),
            func.coalesce(handling.c.manual_samples, 0).label("manual_samples"),
            handling.c.median_assisted_handling_seconds,
            handling.c.median_manual_handling_seconds,
        )
        .select_from(workflow)
        .outerjoin(attempts, attempts.c.demo == workflow.c.demo)
        .outerjoin(actions, actions.c.demo == workflow.c.demo)
        .outerjoin(handling, handling.c.demo == workflow.c.demo)
    )
    rows = {
        row["demo"]: Throughput.model_validate(row) for row in session.execute(query).mappings()
    }
    return ReviewMetrics(
        recorded=rows.get(False, Throughput()),
        demo=rows.get(True, Throughput()),
        manual_minutes_per_version=MANUAL_MINUTES_PER_VERSION,
    )
