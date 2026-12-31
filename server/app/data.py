"""Typed submission and asset access. Callers own the transaction."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from hashlib import sha256
from typing import Any, Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from sqlalchemy import (
    RowMapping,
    Select,
    Text,
    and_,
    case,
    cast,
    column,
    func,
    literal,
    or_,
    select,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session, aliased, undefer

from app.auth import AccessDenied, MissingRecord, Principal, StateConflict, require_role
from app.catalog_scope import latest_policy_revisions, policy_scope
from app.models import (
    MAX_ASSET_BYTES,
    MAX_ASSETS,
    Account,
    Asset,
    AuditAction,
    AuditEvent,
    Channel,
    Decision,
    Finding,
    JsonObject,
    Organization,
    Outcome,
    Policy,
    PolicyRevision,
    Product,
    ProductRevision,
    ReviewRun,
    ReviewStep,
    Role,
    RunStatus,
    Severity,
    StepStatus,
    Submission,
    SubmissionVersion,
    VersionAttachment,
)
from app.review_supervision import ADJUSTMENT_ACTIONS


class InvalidInput(ValueError):
    """An invalid submission or reviewer input with a user-facing message."""


@dataclass(frozen=True)
class Upload:
    filename: str
    media_type: str
    content: bytes = field(repr=False)


GOOGLE_DRIVE_HOSTS = frozenset({
    "drive.google.com", "docs.google.com", "sheets.google.com", "slides.google.com",
    "forms.google.com", "forms.gle", "drawings.google.com", "vids.google.com",
})
MAX_DRIVE_URL_LENGTH = 2048


@dataclass(frozen=True)
class Materials:
    files: tuple[Upload, ...] = ()
    google_drive_links: tuple[str, ...] = ()


def google_drive_link(value: str) -> str:
    url = value.strip()
    if len(url) <= MAX_DRIVE_URL_LENGTH and not re.search(r"[\s\\\x00-\x1f\x7f]", url):
        try:
            parsed = urlsplit(url)
        except ValueError:
            pass
        else:
            if (parsed.scheme == "https" and parsed.netloc.lower() in GOOGLE_DRIVE_HOSTS
                    and parsed.path.strip("/")):
                return url
    raise InvalidInput(
        "Use an HTTPS sharing link from Google Drive, Docs, Sheets, Slides, or Forms."
    )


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
    query = submission_overview_query(
        actor, submission_id, include_history=include_history, own=own,
    )
    return list(session.execute(query).mappings())


def submission_overview_query(
    actor: Principal, submission_id: UUID | None = None, *, include_history: bool = False,
    own: bool = False, approvals_only: bool = False,
) -> Select[Any]:
    """Use the same approval status for the queue and aggregate metrics."""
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
    current_policy = aliased(PolicyRevision, latest_policy_revisions().subquery())
    current_policy_ids = (
        select(func.jsonb_object_agg(Policy.code, cast(current_policy.id, Text)))
        .select_from(current_policy).join(Policy, Policy.id == current_policy.policy_id)
        .where(*policy_scope(current_policy, Product.category, version.channel, Organization.kind))
        .correlate(Product, version, Organization).scalar_subquery()
    )
    captured_policy = func.jsonb_each(attempt.policies).table_valued(
        column("key", Text), column("value", JSONB),
    )
    captured_policy_ids = (
        select(func.jsonb_object_agg(
            captured_policy.c.key, captured_policy.c.value["revision_id"].as_string(),
        )).select_from(captured_policy).correlate(attempt).scalar_subquery()
    )
    empty = text("'{}'::jsonb")
    catalog_stale = and_(
        attempt.id.is_not(None),
        or_(
            attempt.product_revision_id != current_product,
            func.coalesce(current_policy_ids, empty) != func.coalesce(captured_policy_ids, empty),
        ),
    )
    judgment_changed = select(AuditEvent.id).where(
        AuditEvent.version_id == version.id, AuditEvent.run_id == attempt.id,
        AuditEvent.action.in_(ADJUSTMENT_ACTIONS),
        AuditEvent.created_at > decision.created_at,
    ).correlate(version, attempt, decision).exists()
    requires_recheck = and_(
        version.id == latest_version, decision.outcome == Outcome.APPROVED,
        or_(
            catalog_stale,
            attempt.created_at > decision.created_at,
            judgment_changed,
        ),
    )
    version_filter = version.submission_id == Submission.id if include_history else (
        version.id == latest_version
    )
    query = (
        scope.select_from(Submission)
        .join(version, version_filter)
        .join(Organization, Organization.id == Submission.organization_id)
        .join(Product, Product.id == Submission.product_id)
        .outerjoin(attempt, attempt.id == latest_attempt)
        .outerjoin(decision, decision.id == latest_decision)
    )
    if approvals_only:
        return query.with_only_columns(
            version.id.label("version_id"),
            func.coalesce(requires_recheck, False).label("approval_needs_review"),
        ).where(decision.outcome == Outcome.APPROVED)

    needs_verification = and_(
        attempt.status == RunStatus.SUCCEEDED,
        or_(
            attempt.summary["assessment"].as_string() == "needs_human_review",
            attempt.summary["regulatory_blockers"] != text("'[]'::jsonb"),
        ),
    )
    steps = (
        select(func.count().label("completed_steps"))
        .where(ReviewStep.run_id == attempt.id, ReviewStep.status == StepStatus.SUCCEEDED)
        .correlate(attempt)
        .lateral()
    )
    finding_target = literal("finding:") + cast(Finding.id, Text)
    reviewed_severity = (
        select(AuditEvent.details["finding_severity"].as_string())
        .where(
            AuditEvent.version_id == version.id,
            AuditEvent.run_id == attempt.id,
            AuditEvent.action == AuditAction.REVIEW_ADJUSTED,
            AuditEvent.details["target"].as_string() == finding_target,
        )
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).limit(1)
        .correlate(version, attempt, Finding).scalar_subquery()
    )
    severity = func.coalesce(reviewed_severity, cast(Finding.severity, Text))
    findings = (
        select(
            func.count().label("finding_count"),
            func.max(case(
                (severity == Severity.HIGH, 3),
                (severity == Severity.MEDIUM, 2),
                (severity == Severity.LOW, 1),
            )).label("severity_rank"),
        )
        .where(Finding.run_id == attempt.id)
        .correlate(version, attempt)
        .lateral()
    )
    ordering = (version.number.desc(),) if include_history else (
        version.created_at.desc(), Submission.id,
    )
    query = (
        query.with_only_columns(
            Submission.id, Submission.product_id, ProductRevision.name.label("product_name"),
            Organization.name.label("organization_name"),
            Organization.kind.label("organization_kind"),
            Submission.reviewer_id, reviewer.display_name.label("reviewer_name"), Submission.due_on,
            version.id.label("version_id"), version.number.label("version_number"),
            version.title, version.channel, version.created_at.label("submitted_at"),
            version.asset_id.is_(None).label("google_drive_only"),
            attempt.id.label("run_id"), attempt.status.label("run_status"),
            decision.outcome, steps.c.completed_steps, findings.c.finding_count,
            func.coalesce(catalog_stale, False).label("catalog_stale"),
            func.coalesce(requires_recheck, False).label("approval_needs_review"),
            func.coalesce(needs_verification, False).label("needs_verification"),
            case(
                (findings.c.severity_rank == 3, Severity.HIGH.value),
                (findings.c.severity_rank == 2, Severity.MEDIUM.value),
                (findings.c.severity_rank == 1, Severity.LOW.value),
            ).label("severity"),
        )
        .outerjoin(reviewer, reviewer.id == Submission.reviewer_id)
        .join(ProductRevision, ProductRevision.id == func.coalesce(
            attempt.product_revision_id, current_product,
        ))
        .join(steps, true())
        .join(findings, true())
        .order_by(*ordering)
    )
    if submission_id is not None:
        query = query.add_columns(
            version.audience, version.campaign_context, version.google_drive_links,
            Asset.id.label("asset_id"), Asset.filename, Asset.media_type,
            Asset.size_bytes, Asset.sha256.label("asset_sha256"), decision.id.label("decision_id"),
            decision.run_id.label("decision_run_id"),
            decision.reason.label("decision_reason"),
            decision.created_at.label("decided_at"),
        ).outerjoin(Asset, Asset.id == version.asset_id)
    return query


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


def read_asset(
    session: Session, actor: Principal, version_id: UUID, asset_id: UUID | None = None,
) -> Asset:
    version = get_version(session, actor, version_id)
    attachment = select(VersionAttachment.asset_id).where(
        VersionAttachment.version_id == version_id,
    )
    asset = session.scalar(
        select(Asset)
        .options(undefer(Asset.content))
        .where(
            Asset.id == (asset_id if asset_id is not None else version.asset_id),
            or_(Asset.id == version.asset_id, Asset.id.in_(attachment)),
        )
    )
    if asset is None:
        raise MissingRecord("Asset not found.")
    return asset


def additional_asset_metadata(session: Session, version_ids: Sequence[UUID]) -> list[RowMapping]:
    query = (
        select(VersionAttachment.version_id, Asset.id, Asset.filename, Asset.media_type,
               Asset.size_bytes, Asset.sha256)
        .join(Asset, Asset.id == VersionAttachment.asset_id)
        .where(VersionAttachment.version_id.in_(version_ids))
        .order_by(VersionAttachment.version_id, VersionAttachment.position)
    )
    return list(session.execute(query).mappings())


def version_files(session: Session, version: SubmissionVersion) -> list[Asset]:
    if version.asset_id is None:
        return []
    primary = session.get_one(Asset, version.asset_id, options=[undefer(Asset.content)])
    extra = session.scalars(
        select(Asset).join(VersionAttachment, VersionAttachment.asset_id == Asset.id)
        .where(VersionAttachment.version_id == version.id)
        .order_by(VersionAttachment.position)
        .options(undefer(Asset.content))
    )
    return [primary, *extra]


def _validate_upload(upload: Upload) -> None:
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


def _validate_materials(campaign: Campaign, upload: Upload | Materials) -> Materials:
    materials = upload if isinstance(upload, Materials) else Materials((upload,))
    if not 1 <= len(materials.files) + len(materials.google_drive_links) <= MAX_ASSETS:
        raise InvalidInput(f"Add between 1 and {MAX_ASSETS} files or Google Drive links.")
    for file in materials.files:
        _validate_upload(file)
    links = tuple(google_drive_link(link) for link in materials.google_drive_links)
    if not campaign.title.strip() or len(campaign.title) > 200 or len(campaign.audience) > 200:
        raise InvalidInput(
            "Provide a campaign title and limit the title and audience to 200 characters."
        )
    material = campaign.context.get("supporting_material", "")
    if not isinstance(material, str) or len(material) > 3000 or "\x00" in material:
        raise InvalidInput("Supporting material must be text of at most 3,000 characters.")
    return Materials(materials.files, links)


def _append_version(
    session: Session,
    actor: Principal,
    submission: Submission,
    number: int,
    campaign: Campaign,
    materials: Materials,
) -> SubmissionVersion:
    assets = [
        Asset(
            filename=upload.filename,
            media_type=upload.media_type.lower(),
            size_bytes=len(upload.content),
            sha256=sha256(upload.content).hexdigest(),
            content=upload.content,
        )
        for upload in materials.files
    ]
    session.add_all(assets)
    session.flush()
    version_id = uuid4()
    # The deferred foreign key lets attachments be inserted before the version is sealed.
    session.add_all(
        VersionAttachment(version_id=version_id, position=position, asset_id=asset.id)
        for position, asset in enumerate(assets[1:], 2)
    )
    session.flush()
    version = SubmissionVersion(
        id=version_id,
        submission_id=submission.id,
        product_id=submission.product_id,
        number=number,
        asset_id=assets[0].id if assets else None,
        google_drive_links=list(materials.google_drive_links),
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
    upload: Upload | Materials,
    *,
    due_on: date | None = None,
) -> SubmissionVersion:
    require_role(actor, Role.SUBMITTER)
    if actor.organization_id is None:
        raise AccessDenied("Submitters must belong to an organization.")
    if session.get(Product, product_id) is None:
        raise MissingRecord("Product not found.")
    materials = _validate_materials(campaign, upload)
    submission = Submission(
        product_id=product_id,
        organization_id=actor.organization_id,
        created_by_id=actor.id,
        due_on=due_on,
    )
    session.add(submission)
    session.flush()
    return _append_version(session, actor, submission, 1, campaign, materials)


def revise_submission(
    session: Session,
    actor: Principal,
    submission_id: UUID,
    campaign: Campaign,
    upload: Upload | Materials,
    *,
    base_version_id: UUID | None = None,
) -> SubmissionVersion:
    require_role(actor, Role.SUBMITTER)
    materials = _validate_materials(campaign, upload)
    submission = _submission(session, actor, submission_id, lock=True)
    previous = _latest_version(session, submission_id)
    if base_version_id is not None and (previous is None or previous.id != base_version_id):
        raise StateConflict("A newer version is available. Open it before uploading a revision.")
    number = previous.number + 1 if previous else 1
    return _append_version(session, actor, submission, number, campaign, materials)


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
