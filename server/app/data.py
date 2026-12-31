"""Typed submission and asset access. Callers own the transaction."""

import re
from dataclasses import dataclass, field
from datetime import date
from hashlib import sha256
from typing import Literal
from uuid import UUID

from sqlalchemy import RowMapping, Select, case, func, select, true
from sqlalchemy.orm import Session, aliased, undefer

from app.auth import AccessDenied, MissingRecord, Principal, StateConflict, require_role
from app.models import (
    MAX_ASSET_BYTES,
    Account,
    Asset,
    AuditAction,
    AuditEvent,
    Channel,
    Decision,
    Finding,
    JsonObject,
    Organization,
    Product,
    ProductRevision,
    ReviewRun,
    ReviewStep,
    Role,
    Severity,
    StepStatus,
    Submission,
    SubmissionVersion,
)


class InvalidInput(ValueError):
    """An invalid submission or reviewer input with a user-facing message."""


@dataclass(frozen=True)
class Upload:
    filename: str
    media_type: str
    content: bytes = field(repr=False)


@dataclass(frozen=True)
class Campaign:
    title: str
    channel: Channel
    audience: str
    context: JsonObject = field(default_factory=dict)


def audit(
    session: Session,
    action: AuditAction,
    details: JsonObject,
    *,
    actor_id: UUID | None = None,
    version_id: UUID | None = None,
    run_id: UUID | None = None,
) -> None:
    session.add(
        AuditEvent(
            action=action,
            details=details,
            actor_id=actor_id,
            version_id=version_id,
            run_id=run_id,
        )
    )


def _submission_query(actor: Principal) -> Select[tuple[Submission]]:
    require_role(actor, Role.SUBMITTER, Role.REVIEWER)
    query = select(Submission)
    if actor.role == Role.SUBMITTER:
        query = query.where(Submission.organization_id == actor.organization_id)
    return query


def list_submissions(session: Session, actor: Principal) -> list[Submission]:
    return list(session.scalars(_submission_query(actor).order_by(Submission.created_at.desc())))


def submission_overview(
    session: Session, actor: Principal, submission_id: UUID | None = None,
    *, include_history: bool = False, own: bool = False,
) -> list[RowMapping]:
    """Read version summaries, latest attempts and decisions in one database snapshot."""
    scope = _submission_query(actor)
    if submission_id is None:
        require_role(actor, Role.SUBMITTER if own else Role.REVIEWER)
    else:
        scope = scope.where(Submission.id == submission_id)

    version = aliased(SubmissionVersion)
    attempt = aliased(ReviewRun)
    decision = aliased(Decision)
    reviewer = aliased(Account)
    latest_version = (
        select(SubmissionVersion.id)
        .where(SubmissionVersion.submission_id == Submission.id)
        .order_by(SubmissionVersion.number.desc())
        .limit(1)
        .correlate(Submission)
        .scalar_subquery()
    )
    latest_attempt = (
        select(ReviewRun.id)
        .where(ReviewRun.version_id == version.id)
        .order_by(ReviewRun.attempt.desc())
        .limit(1)
        .correlate(version)
        .scalar_subquery()
    )
    latest_decision = (
        select(Decision.id)
        .where(Decision.version_id == version.id)
        .order_by(Decision.created_at.desc(), Decision.id.desc())
        .limit(1)
        .correlate(version)
        .scalar_subquery()
    )
    current_product = (
        select(ProductRevision.id)
        .where(ProductRevision.product_id == Submission.product_id)
        .order_by(ProductRevision.revision.desc())
        .limit(1)
        .correlate(Submission)
        .scalar_subquery()
    )
    steps = (
        select(func.count().label("completed_steps"))
        .where(ReviewStep.run_id == attempt.id, ReviewStep.status == StepStatus.SUCCEEDED)
        .correlate(attempt)
        .lateral()
    )
    findings = (
        select(
            func.count().label("finding_count"),
            func.max(case(
                (Finding.severity == Severity.HIGH, 3),
                (Finding.severity == Severity.MEDIUM, 2),
                (Finding.severity == Severity.LOW, 1),
            )).label("severity_rank"),
        )
        .where(Finding.run_id == attempt.id)
        .correlate(attempt)
        .lateral()
    )
    version_filter = version.submission_id == Submission.id if include_history else (
        version.id == latest_version
    )
    ordering = (version.number.desc(),) if include_history else (
        version.created_at.desc(), Submission.id,
    )
    query = (
        scope.with_only_columns(
            Submission.id, Submission.product_id, ProductRevision.name.label("product_name"),
            Organization.name.label("organization_name"),
            Organization.kind.label("organization_kind"),
            Submission.reviewer_id, reviewer.display_name.label("reviewer_name"), Submission.due_on,
            version.id.label("version_id"), version.number.label("version_number"),
            version.title, version.channel, version.created_at.label("submitted_at"),
            attempt.id.label("run_id"), attempt.status.label("run_status"),
            decision.outcome, steps.c.completed_steps, findings.c.finding_count,
            case(
                (findings.c.severity_rank == 3, Severity.HIGH.value),
                (findings.c.severity_rank == 2, Severity.MEDIUM.value),
                (findings.c.severity_rank == 1, Severity.LOW.value),
            ).label("severity"),
        )
        .select_from(Submission)
        .join(version, version_filter)
        .join(Organization, Organization.id == Submission.organization_id)
        .outerjoin(reviewer, reviewer.id == Submission.reviewer_id)
        .outerjoin(attempt, attempt.id == latest_attempt)
        .join(ProductRevision, ProductRevision.id == func.coalesce(
            attempt.product_revision_id, current_product,
        ))
        .outerjoin(decision, decision.id == latest_decision)
        .join(steps, true())
        .join(findings, true())
        .order_by(*ordering)
    )
    if submission_id is not None:
        query = query.add_columns(
            version.audience, version.campaign_context, Asset.filename, Asset.media_type,
            Asset.size_bytes, Asset.sha256.label("asset_sha256"), decision.id.label("decision_id"),
            decision.reason.label("decision_reason"),
            decision.created_at.label("decided_at"),
        ).join(Asset, Asset.id == version.asset_id)
    return list(session.execute(query).mappings())


def _submission(
    session: Session,
    actor: Principal,
    submission_id: UUID,
    *,
    lock: bool = False,
) -> Submission:
    query = _submission_query(actor).where(Submission.id == submission_id)
    submission = session.scalar(query.with_for_update() if lock else query)
    if submission is None:
        raise MissingRecord("Submission not found.")
    return submission


def get_version(session: Session, actor: Principal, version_id: UUID) -> SubmissionVersion:
    scope = _submission_query(actor).with_only_columns(Submission.id)
    version = session.scalar(
        select(SubmissionVersion).where(
            SubmissionVersion.id == version_id,
            SubmissionVersion.submission_id.in_(scope),
        )
    )
    if version is None:
        raise MissingRecord("Submission version not found.")
    return version


def _latest_version(session: Session, submission_id: UUID) -> SubmissionVersion | None:
    return session.scalar(
        select(SubmissionVersion)
        .where(SubmissionVersion.submission_id == submission_id)
        .order_by(SubmissionVersion.number.desc())
        .limit(1)
    )


def lock_current_version(session: Session, actor: Principal, version_id: UUID) -> None:
    version = get_version(session, actor, version_id)
    _submission(session, actor, version.submission_id, lock=True)
    # Read after acquiring the submission lock so a concurrent revision is visible.
    current = _latest_version(session, version.submission_id)
    if current is None or current.id != version.id:
        raise StateConflict("A newer version is available. Open it before recording a decision.")


def list_versions(
    session: Session,
    actor: Principal,
    submission_id: UUID,
) -> list[SubmissionVersion]:
    scope = _submission_query(actor).where(Submission.id == submission_id)
    return list(
        session.scalars(
            select(SubmissionVersion)
            .where(
                SubmissionVersion.submission_id.in_(scope.with_only_columns(Submission.id)),
            )
            .order_by(SubmissionVersion.number.desc())
        )
    )


def read_asset(session: Session, actor: Principal, version_id: UUID) -> Asset:
    version = get_version(session, actor, version_id)
    asset = session.scalar(
        select(Asset)
        .options(undefer(Asset.content))
        .where(
            Asset.id == version.asset_id,
        )
    )
    if asset is None:
        raise MissingRecord("Asset not found.")
    return asset


def _validate_upload(campaign: Campaign, upload: Upload) -> None:
    if not 0 < len(upload.content) <= MAX_ASSET_BYTES:
        raise InvalidInput(f"An asset must contain 1 to {MAX_ASSET_BYTES} bytes.")
    if (
        not 0 < len(upload.filename) <= 255
        or upload.filename in {".", ".."}
        or re.search(r"[/\\\x00-\x1f\x7f]", upload.filename)
    ):
        raise InvalidInput("Provide a valid filename without path separators.")
    if len(upload.media_type) > 127 or not re.fullmatch(
        r"[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+",
        upload.media_type,
    ):
        raise InvalidInput("Provide an asset media type without parameters.")
    if not campaign.title.strip() or len(campaign.title) > 200 or len(campaign.audience) > 200:
        raise InvalidInput(
            "Provide a campaign title and limit the title and audience to 200 characters."
        )


def _append_version(
    session: Session,
    actor: Principal,
    submission: Submission,
    number: int,
    campaign: Campaign,
    upload: Upload,
) -> SubmissionVersion:
    asset = Asset(
        filename=upload.filename,
        media_type=upload.media_type.lower(),
        size_bytes=len(upload.content),
        sha256=sha256(upload.content).hexdigest(),
        content=upload.content,
    )
    session.add(asset)
    session.flush()
    version = SubmissionVersion(
        submission_id=submission.id,
        product_id=submission.product_id,
        number=number,
        asset_id=asset.id,
        created_by_id=actor.id,
        title=campaign.title,
        channel=campaign.channel,
        audience=campaign.audience,
        campaign_context=campaign.context,
    )
    session.add(version)
    session.flush()
    audit(
        session,
        AuditAction.VERSION_SUBMITTED,
        {"number": number},
        actor_id=actor.id,
        version_id=version.id,
    )
    return version


def create_submission(
    session: Session,
    actor: Principal,
    product_id: UUID,
    campaign: Campaign,
    upload: Upload,
    *,
    due_on: date | None = None,
) -> SubmissionVersion:
    require_role(actor, Role.SUBMITTER)
    if actor.organization_id is None:
        raise AccessDenied("Submitters must belong to an organization.")
    if session.get(Product, product_id) is None:
        raise MissingRecord("Product not found.")
    _validate_upload(campaign, upload)
    submission = Submission(
        product_id=product_id,
        organization_id=actor.organization_id,
        created_by_id=actor.id,
        due_on=due_on,
    )
    session.add(submission)
    session.flush()
    return _append_version(session, actor, submission, 1, campaign, upload)


def revise_submission(
    session: Session,
    actor: Principal,
    submission_id: UUID,
    campaign: Campaign,
    upload: Upload,
    *,
    base_version_id: UUID | None = None,
) -> SubmissionVersion:
    require_role(actor, Role.SUBMITTER)
    _validate_upload(campaign, upload)
    submission = _submission(session, actor, submission_id, lock=True)
    previous = _latest_version(session, submission_id)
    if base_version_id is not None and (previous is None or previous.id != base_version_id):
        raise StateConflict("A newer version is available. Open it before uploading a revision.")
    number = previous.number + 1 if previous else 1
    return _append_version(session, actor, submission, number, campaign, upload)


def assign_reviewer(
    session: Session,
    actor: Principal,
    submission_id: UUID,
    reviewer_id: UUID,
    *,
    expected_reviewer_id: UUID | None | Literal[False] = False,
) -> None:
    require_role(actor, Role.REVIEWER)
    submission = _submission(session, actor, submission_id, lock=True)
    reviewer = session.get(Account, reviewer_id)
    if reviewer is None or reviewer.role != Role.REVIEWER or not reviewer.active:
        raise MissingRecord("Active reviewer not found.")
    if submission.reviewer_id == reviewer_id:
        return
    if expected_reviewer_id is not False and submission.reviewer_id != expected_reviewer_id:
        raise StateConflict("The reviewer assignment changed. Refresh before assigning a reviewer.")
    version = _latest_version(session, submission.id)
    previous_reviewer_id = submission.reviewer_id
    submission.reviewer_id = reviewer.id
    audit(
        session,
        AuditAction.REVIEWER_ASSIGNED,
        {
            "submission_id": str(submission_id),
            "reviewer_id": str(reviewer_id),
            "reviewer_name": reviewer.display_name,
            "previous_reviewer_id": str(previous_reviewer_id) if previous_reviewer_id else None,
        },
        actor_id=actor.id,
        version_id=version.id if version is not None else None,
    )
