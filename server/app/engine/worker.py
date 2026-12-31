"""Submission entry points and execution of a committed, version-scoped run."""

import argparse
import logging
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from threading import Event
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.auth import MissingRecord, Principal, StateConflict
from app.data import (
    Campaign,
    Materials,
    Upload,
    create_submission,
    revise_submission,
    version_files,
)
from app.db import database_url, session_factory
from app.engine.pipeline import review_asset
from app.engine.provider import OpenAIReviewModel
from app.engine.types import (
    ENGINE_VERSION,
    AssetSource,
    Catalog,
    ReviewError,
    ReviewModel,
    Scope,
    StepRecord,
    json_object,
)
from app.models import (
    JsonObject,
    Organization,
    Product,
    ProductRevision,
    ReviewRun,
    RunStatus,
    Stage,
    Submission,
    SubmissionVersion,
)
from app.reviews import (
    FindingInput,
    fail_review,
    finish_review,
    finish_step,
    queue_initial_review,
    record_finding,
    start_review,
    start_step,
)

LOGGER = logging.getLogger(__name__)
ATTEMPT_TIMEOUT = timedelta(minutes=6)
RETRY_DELAY = timedelta(seconds=5)
POLL_SECONDS = 1


@dataclass(frozen=True)
class SubmittedReview:
    submission_id: UUID
    version_id: UUID
    run_id: UUID
    run_status: RunStatus


@dataclass
class DatabaseJournal:
    factory: sessionmaker[Session]
    run_id: UUID
    finding_ids: list[str] = field(default_factory=list)

    def start(self, stage: Stage, inputs: JsonObject) -> None:
        with self.factory.begin() as session:
            start_step(session, self.run_id, stage, inputs)

    def finish(self, stage: Stage, record: StepRecord) -> None:
        with self.factory.begin() as session:
            persist_stage(session, self.run_id, stage, record, self.finding_ids)


def persist_stage(
    session: Session, run_id: UUID, stage: Stage, record: StepRecord, finding_ids: list[str],
) -> None:
    """Write one stage, its findings and, for the final stage, the run summary."""
    result = record.result
    if stage == Stage.GENERATE_FINDINGS:
        finding_ids.clear()
        for issue in record.findings:
            finding = record_finding(session, run_id, stage, FindingInput(
                title=issue.title,
                severity=issue.severity,
                reasoning=issue.explanation,
                evidence=issue.evidence,
                correction=issue.correction,
                policy_code=issue.policy_code,
                category=issue.category,
                uncertainty=issue.uncertainty,
                product_refs=issue.product_refs,
            ))
            finding_ids.append(str(finding.id))
        result = json_object({**result, "finding_ids": finding_ids})
    if stage == Stage.SUMMARIZE:
        result = json_object({**result, "prioritized_finding_ids": finding_ids})
    finish_step(session, run_id, stage, result, record.evidence)
    if stage == Stage.SUMMARIZE:
        finish_review(session, run_id, result)


def execute_review(
    factory: sessionmaker[Session], run_id: UUID, *, model: ReviewModel | None = None,
) -> RunStatus:
    """Claim a queued run once and persist each stage around external calls."""
    with factory.begin() as session:
        start_review(session, run_id)
    return _execute_started_review(factory, run_id, model=model)


def _execute_started_review(
    factory: sessionmaker[Session], run_id: UUID, *, model: ReviewModel | None = None,
) -> RunStatus:
    provider = None
    try:
        with factory() as session:
            claimed = session.execute(
                select(ReviewRun, SubmissionVersion, Product, ProductRevision, Organization)
                .join(SubmissionVersion, SubmissionVersion.id == ReviewRun.version_id)
                .join(Submission, Submission.id == SubmissionVersion.submission_id)
                .join(Organization, Organization.id == Submission.organization_id)
                .join(Product, Product.id == ReviewRun.product_id)
                .join(ProductRevision, ProductRevision.id == ReviewRun.product_revision_id)
                .where(ReviewRun.id == run_id)
            ).one_or_none()
            if claimed is None:
                return RunStatus.FAILED
            run, version, product, revision, organization = claimed
            sources = tuple(AssetSource(asset.filename, asset.media_type, asset.content)
                            for asset in version_files(session, version))
            link_count = len(version.google_drive_links)
            catalog = Catalog(
                str(revision.id), product.category, revision.name, revision.terms,
                revision.claims, revision.disclosures, run.policies,
            )
            scope = Scope(version.channel, organization.kind)
            supporting_material = version.campaign_context.get("supporting_material")

        journal = DatabaseJournal(factory, run_id)
        if not sources:
            journal.start(Stage.EXTRACT_CONTENT, {"google_drive_link_count": link_count})
            raise ReviewError(
                "manual_review_required", "Open the Google Drive links to review them.",
            )
        if model is None:
            provider = OpenAIReviewModel()
            model = provider
        review_asset(
            sources[0], catalog, scope, model, journal=journal,
            supporting_material=supporting_material if isinstance(supporting_material, str) else "",
            additional_assets=sources[1:], google_drive_link_count=link_count,
        )
    except ReviewError as error:
        _record_execution_failure(factory, run_id, str(error), retryable=error.retryable)
        return RunStatus.FAILED
    except Exception as error:
        no_longer_active = not _record_execution_failure(
            factory, run_id, "internal_error: The review could not complete.",
        )
        if no_longer_active and isinstance(error, (MissingRecord, StateConflict)):
            return RunStatus.FAILED
        raise
    finally:
        if provider is not None:
            provider.client.close()
    return RunStatus.SUCCEEDED


def _record_execution_failure(
    factory: sessionmaker[Session], run_id: UUID, error: str, *, retryable: bool = False,
) -> bool:
    with factory.begin() as session:
        try:
            fail_review(
                session, run_id, error,
                retry_at=datetime.now(UTC) + RETRY_DELAY if retryable else None,
            )
        except (MissingRecord, StateConflict):
            # A reset can remove the run, or recovery can close it while the worker returns.
            return False
    return True


def process_next_review(
    factory: sessionmaker[Session], *, model: ReviewModel | None = None,
) -> bool:
    """Recover one expired attempt and execute one available job, if present."""
    now = datetime.now(UTC)
    with factory.begin() as session:
        expired_id = session.scalar(
            select(ReviewRun.id)
            .where(
                ReviewRun.status == RunStatus.RUNNING,
                ReviewRun.started_at <= now - ATTEMPT_TIMEOUT,
            )
            .order_by(ReviewRun.started_at, ReviewRun.id)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if expired_id is not None:
            fail_review(
                session, expired_id,
                "attempt_expired: The worker stopped or exceeded its execution window.",
                retry_at=now + RETRY_DELAY,
            )
        run_id = session.scalar(
            select(ReviewRun.id)
            .where(ReviewRun.status == RunStatus.QUEUED, ReviewRun.available_at <= func.now())
            .order_by(ReviewRun.available_at, ReviewRun.id)
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if run_id is not None:
            start_review(session, run_id)
    if run_id is not None:
        _execute_started_review(factory, run_id, model=model)
    return run_id is not None or expired_id is not None


def run_worker(factory: sessionmaker[Session], stop: Event) -> None:
    while not stop.is_set():
        try:
            if process_next_review(factory):
                continue
        except Exception:
            # Driver and provider exceptions may include request details.
            LOGGER.error("Review worker iteration failed.")
        stop.wait(POLL_SECONDS)


def queue_submission(
    session: Session, actor: Principal, product_id: UUID, campaign: Campaign,
    upload: Upload | Materials,
    *, due_on: date | None = None,
) -> tuple[SubmissionVersion, ReviewRun]:
    version = create_submission(session, actor, product_id, campaign, upload, due_on=due_on)
    return version, queue_initial_review(session, actor, version.id, engine_version=ENGINE_VERSION)


def queue_revision(
    session: Session, actor: Principal, submission_id: UUID, campaign: Campaign,
    upload: Upload | Materials,
    *, base_version_id: UUID | None = None,
) -> tuple[SubmissionVersion, ReviewRun]:
    version = revise_submission(
        session, actor, submission_id, campaign, upload, base_version_id=base_version_id,
    )
    return version, queue_initial_review(session, actor, version.id, engine_version=ENGINE_VERSION)


def submit_for_review(
    factory: sessionmaker[Session],
    actor: Principal,
    product_id: UUID,
    campaign: Campaign,
    upload: Upload,
    *,
    due_on: date | None = None,
    model: ReviewModel | None = None,
) -> SubmittedReview:
    """Create a submission, claim its first run, and execute it after commit."""
    with factory.begin() as session:
        version, run = queue_submission(session, actor, product_id, campaign, upload, due_on=due_on)
        submission_id, version_id, run_id = version.submission_id, version.id, run.id
        start_review(session, run_id)
    status = _execute_started_review(factory, run_id, model=model)
    return SubmittedReview(submission_id, version_id, run_id, status)


def revise_for_review(
    factory: sessionmaker[Session],
    actor: Principal,
    submission_id: UUID,
    campaign: Campaign,
    upload: Upload,
    *,
    model: ReviewModel | None = None,
) -> SubmittedReview:
    """Add an immutable revision and execute its own first review."""
    with factory.begin() as session:
        version, run = queue_revision(session, actor, submission_id, campaign, upload)
        version_id, run_id = version.id, run.id
        start_review(session, run_id)
    status = _execute_started_review(factory, run_id, model=model)
    return SubmittedReview(submission_id, version_id, run_id, status)


def main() -> None:
    parser = argparse.ArgumentParser(description="Execute a committed ClearPath review run.")
    parser.add_argument("run_id", type=UUID)
    args = parser.parse_args()
    try:
        status = execute_review(session_factory(database_url()), args.run_id)
    except (MissingRecord, StateConflict) as error:
        parser.exit(1, f"{error}\n")
    print(f"Review {args.run_id} {status.value}.")
    if status == RunStatus.FAILED:
        parser.exit(1)


if __name__ == "__main__":
    main()
