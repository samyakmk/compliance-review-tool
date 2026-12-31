"""Submission entry points and execution of a committed, version-scoped run."""

import argparse
from dataclasses import dataclass, field
from datetime import date
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker, undefer

from app.auth import MissingRecord, Principal, StateConflict
from app.data import Campaign, Upload, create_submission, revise_submission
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
    Asset,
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
            result = record.result
            if stage == Stage.GENERATE_FINDINGS:
                self.finding_ids = []
                for issue in record.findings:
                    finding = record_finding(session, self.run_id, stage, FindingInput(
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
                    self.finding_ids.append(str(finding.id))
                result = json_object({**result, "finding_ids": self.finding_ids})
            if stage == Stage.SUMMARIZE:
                result = json_object({**result, "prioritized_finding_ids": self.finding_ids})
            finish_step(session, self.run_id, stage, result, record.evidence)
            if stage == Stage.SUMMARIZE:
                finish_review(session, self.run_id, result)


def execute_review(
    factory: sessionmaker[Session], run_id: UUID, *, model: ReviewModel | None = None,
) -> RunStatus:
    """Claim a queued run once and persist each stage around external calls."""
    with factory.begin() as session:
        start_review(session, run_id)

    provider = None
    try:
        with factory() as session:
            run, version, asset, product, revision, organization = session.execute(
                select(ReviewRun, SubmissionVersion, Asset, Product, ProductRevision, Organization)
                .join(SubmissionVersion, SubmissionVersion.id == ReviewRun.version_id)
                .join(Asset, Asset.id == SubmissionVersion.asset_id)
                .join(Submission, Submission.id == SubmissionVersion.submission_id)
                .join(Organization, Organization.id == Submission.organization_id)
                .join(Product, Product.id == ReviewRun.product_id)
                .join(ProductRevision, ProductRevision.id == ReviewRun.product_revision_id)
                .where(ReviewRun.id == run_id)
                .options(undefer(Asset.content))
            ).one()
            source = AssetSource(asset.filename, asset.media_type, asset.content)
            catalog = Catalog(
                str(revision.id), product.category, revision.name, revision.terms,
                revision.claims, revision.disclosures, run.policies,
            )
            scope = Scope(version.channel, organization.kind)

        if model is None:
            provider = OpenAIReviewModel()
            model = provider
        review_asset(source, catalog, scope, model, journal=DatabaseJournal(factory, run_id))
    except ReviewError as error:
        with factory.begin() as session:
            fail_review(session, run_id, str(error))
        return RunStatus.FAILED
    except Exception:
        # Keep the attempt recoverable even if internal code or the database rejects a step.
        # Re-raise so trusted callers can distinguish unexpected failures from review errors.
        with factory.begin() as session:
            fail_review(session, run_id, "internal_error: The review could not complete.")
        raise
    finally:
        if provider is not None:
            provider.client.close()
    return RunStatus.SUCCEEDED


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
    """Create a submission, queue its first run atomically, and execute it after commit."""
    with factory.begin() as session:
        version = create_submission(session, actor, product_id, campaign, upload, due_on=due_on)
        run = queue_initial_review(session, actor, version.id, engine_version=ENGINE_VERSION)
        submission_id, version_id, run_id = version.submission_id, version.id, run.id
    status = execute_review(factory, run_id, model=model)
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
        version = revise_submission(session, actor, submission_id, campaign, upload)
        run = queue_initial_review(session, actor, version.id, engine_version=ENGINE_VERSION)
        version_id, run_id = version.id, run.id
    status = execute_review(factory, run_id, model=model)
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
