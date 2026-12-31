"""Integration tests against an isolated PostgreSQL schema per test."""

import asyncio
import json
import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from time import monotonic
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient, Client
from openai.types.responses import ResponseInputContentParam
from pydantic import Secret, SecretStr
from review_examples import asset as review_asset_fixture
from sqlalchemy import delete, func, inspect, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from test_review_engine import ScriptedModel, coverage, proposal

from app import demo_drafts, demo_reset
from app.auth import (
    AccessDenied,
    MissingRecord,
    Principal,
    StateConflict,
    authenticate,
    rotate_token,
)
from app.catalog import (
    CATALOG_LOCK,
    PolicyPublication,
    current_policies,
    current_products,
    publish_policy,
    publish_product,
)
from app.data import (
    Campaign,
    Upload,
    assign_reviewer,
    create_submission,
    list_submissions,
    list_versions,
    read_asset,
    revise_submission,
)
from app.db import create_database_engine, parse_postgres_url
from app.demo import EXAMPLES, DemoVersion, demo_inputs, finish_demo_run, seed_demo_submissions
from app.engine import pipeline, worker
from app.engine.provider import OpenAIReviewModel
from app.engine.types import (
    ENGINE_VERSION,
    AssetSource,
    Journal,
    ReviewError,
    Scope,
    StructuredOutput,
)
from app.engine.worker import (
    execute_review,
    process_next_review,
    queue_revision,
    queue_submission,
    revise_for_review,
    submit_for_review,
)
from app.main import create_app
from app.models import (
    MAX_ASSET_BYTES,
    Account,
    Asset,
    AuditAction,
    AuditEvent,
    Category,
    Channel,
    Decision,
    Disposition,
    Evidence,
    Finding,
    JsonObject,
    MarketingClaim,
    OrganizationKind,
    Outcome,
    PolicyKind,
    ReviewMode,
    ReviewRequest,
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
from app.review_requests import request_digest
from app.reviews import (
    FindingInput,
    fail_review,
    finish_review,
    finish_step,
    list_audit,
    list_decisions,
    list_reviews,
    override_finding,
    queue_initial_review,
    queue_review,
    read_review,
    record_decision,
    record_finding,
    start_review,
    start_step,
)
from app.seed import LEGACY_POLICIES, POLICIES, PRODUCTS, SeedResult, seed_reference_data

GROWTH = "growth@clearpath.example"
AFFILIATE = "affiliate@clearpath.example"
REVIEWER = "reviewer@clearpath.example"
ADMIN = "policy@clearpath.example"
CAMPAIGN = Campaign("Spring personal loan campaign", Channel.EMAIL, "U.S. adults")
UPLOAD = Upload("spring-loan.txt", "text/plain", b"Guaranteed approval. Fixed APRs from 6.99%.")
EVIDENCE: Evidence = {"quote": "Guaranteed approval.", "locator": "line 1"}


@pytest.fixture
def postgres(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[sessionmaker[Session], Config]]:
    if not os.environ.get("CLEARPATH_TEST_DATABASE_URL"):
        pytest.skip("Set CLEARPATH_TEST_DATABASE_URL to run the PostgreSQL integration tests.")
    url = Secret(parse_postgres_url(SecretStr(os.environ["CLEARPATH_TEST_DATABASE_URL"])))
    schema = f"clearpath_test_{uuid4().hex}"
    admin_engine = create_database_engine(url.get_secret_value())
    scoped_url = Secret(
        url.get_secret_value().update_query_dict({"options": f"-csearch_path={schema}"}),
    )
    engine = create_database_engine(scoped_url.get_secret_value())
    monkeypatch.setenv(
        "DATABASE_URL", scoped_url.get_secret_value().render_as_string(hide_password=False),
    )
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    try:
        with admin_engine.begin() as conn:
            conn.execute(text(f"CREATE SCHEMA {schema}"))
        try:
            command.upgrade(config, "0001_baseline")
            command.upgrade(config, "head")
            yield sessionmaker(engine, expire_on_commit=False), config
        finally:
            engine.dispose()
            with admin_engine.begin() as conn:
                conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
    finally:
        admin_engine.dispose()


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def _login(session: Session, email: str) -> tuple[Principal, str]:
    token = rotate_token(session, email)
    actor = authenticate(session, token)
    assert actor is not None
    return actor, token


def test_migrations_and_seed(postgres: tuple[sessionmaker[Session], Config]) -> None:
    factory, config = postgres
    command.check(config)
    with factory.begin() as session:
        assert seed_reference_data(session) == SeedResult(3, 11)
        assert seed_reference_data(session) == SeedResult(0, 0)
        products = {product.category: revision for product, revision in current_products(session)}
        assert set(products) == set(Category)
        assert all(
            r.revision == 1 and r.terms and r.claims and r.disclosures for r in products.values()
        )
        assert products[Category.PERSONAL_LOAN].terms["fixed_apr_min"]["value"] == 699
        assert products[Category.CREDIT_CARD].terms["cash_back"]["value"] == 200
        assert products[Category.MORTGAGE_PREQUALIFICATION].terms["rate_lock"]["value"] is False
        assert len(current_policies(session)) == 11
        assert session.scalar(select(func.count()).select_from(Account)) == 5

    command.downgrade(config, "0001_baseline")
    with factory() as session:
        assert inspect(session.connection()).get_table_names() == ["alembic_version"]
    command.upgrade(config, "head")
    command.check(config)
    with factory.begin() as session:
        assert seed_reference_data(session) == SeedResult(3, 11)


def test_legacy_demo_refresh_appends_while_preserving_history(
    postgres: tuple[sessionmaker[Session], Config],
) -> None:
    factory, _ = postgres
    with factory.begin() as session:
        seed_reference_data(session)
        # Use the same catalog shapes and receipts as demos from earlier releases.
        growth, _ = _login(session, GROWTH)
        reviewer, _ = _login(session, REVIEWER)
        admin, _ = _login(session, ADMIN)
        for policy in LEGACY_POLICIES:
            if policy.code in {"DSC-01", "CLM-02", "MQ-01"}:
                publish_policy(session, admin, policy)
        custom = publish_policy(session, admin, replace(POLICIES[6], requirement="Custom rule."))
        pending_card = PRODUCTS[1]
        old_claims: dict[str, MarketingClaim] = {
            **pending_card.claims,
            "no-annual-fee": {
                "text": "$0 annual fee.", "condition": "Describe the annual fee only.",
            },
        }
        legacy_product = publish_product(session, admin, replace(pending_card, claims=old_claims))
        card = next(p for p, _ in current_products(session) if p.category == Category.CREDIT_CARD)
        example = next(x for x in EXAMPLES if x.key == "daily-essentials")
        scope = Scope(Channel.PAID_SOCIAL, OrganizationKind.INTERNAL_TEAM)
        campaign = replace(CAMPAIGN, channel=scope.channel, title=example.title)
        upload, model = demo_inputs(example, example.versions[0])
        first = create_submission(session, growth, card.id, campaign, upload)
        old_run = queue_initial_review(
            session, growth, first.id, engine_version="clearpath-review-v1-seed",
        )
        key = "clearpath-demo-v1-daily-essentials"
        session.add(ReviewRequest(
            actor_id=growth.id, key=key, run_id=old_run.id,
            request_digest=request_digest({"example": key}, upload),
        ))
        finish_demo_run(
            session, reviewer, old_run, scope, upload, model, example.versions[0],
            record_outcome=True,
        )
        prior_creative = DemoVersion("daily-essentials-v2.png")
        prior_upload, prior_model = demo_inputs(example, prior_creative)
        prior = revise_submission(
            session, growth, first.submission_id, campaign, prior_upload, base_version_id=first.id,
        )
        prior_run = queue_initial_review(
            session, growth, prior.id, engine_version="clearpath-review-v1-seed",
        )
        finish_demo_run(
            session, reviewer, prior_run, scope, prior_upload, prior_model, prior_creative,
            record_outcome=False,
        )
        # Simulate a historical approval from before the regulatory gate.
        old_approval = Decision(
            version_id=prior.id, reviewer_id=reviewer.id, outcome=Outcome.APPROVED,
            reason="Original example approval.", run_id=prior_run.id,
        )
        session.add(old_approval)
        assert old_run.product_revision_id == legacy_product.id

        assert seed_reference_data(session) == SeedResult(1, 3)
        assert seed_demo_submissions(session) == 9
        assert seed_demo_submissions(session) == 0
        assert seed_reference_data(session) == SeedResult(0, 0)
        corrected, reviewed_prior, reviewed_first = list_versions(
            session, reviewer, first.submission_id,
        )
        assert [item.number for item in (corrected, reviewed_prior, reviewed_first)] == [3, 2, 1]
        approved_asset = read_asset(session, reviewer, corrected.id)
        assert approved_asset.filename == "daily-essentials-approved.png"
        assert [d.outcome for d in list_decisions(session, reviewer, corrected.id)] == [
            Outcome.APPROVED,
        ]
        prior_decisions = list_decisions(session, reviewer, reviewed_prior.id)
        assert {d.outcome for d in prior_decisions} == {Outcome.APPROVED, Outcome.CHANGES_REQUESTED}
        assert old_approval.id in {d.id for d in prior_decisions}
        assert read_asset(session, reviewer, prior.id).content == prior_upload.content
        original = read_review(session, reviewer, prior.id, prior_run.id)
        assert original.product.id == legacy_product.id
        current_published = {policy.code: r.id for policy, r in current_policies(session)}
        assert current_published[POLICIES[6].code] == custom.id


def test_versioned_review_lifecycle(postgres: tuple[sessionmaker[Session], Config]) -> None:
    factory, _ = postgres
    with factory.begin() as session:
        seed_reference_data(session)
        submitter, _ = _login(session, GROWTH)
        reviewer, _ = _login(session, REVIEWER)
        admin, _ = _login(session, ADMIN)
        loan = next(p for p, _ in current_products(session) if p.category == Category.PERSONAL_LOAN)
        first = create_submission(
            session,
            submitter,
            loan.id,
            CAMPAIGN,
            UPLOAD,
            due_on=date(2027, 1, 10),
        )
        assign_reviewer(session, reviewer, first.submission_id, reviewer.id)
        run = queue_review(session, reviewer, first.id, engine_version="test-v1")
        assert set(run.policies) == {"CLM-02", "DSC-01", "PL-01", "REG-Z24"}
        with pytest.raises(StateConflict):
            queue_review(session, reviewer, first.id, engine_version="test-v1")

    # Later transactions act like a worker with an independently acquired connection.
    with factory.begin() as session:
        start_review(session, run.id)
        with pytest.raises(StateConflict):
            start_step(session, run.id, Stage.VERIFY_CLAIMS, {})
        for stage in Stage:
            start_step(session, run.id, stage, {"stage": stage.name})
            if stage == Stage.GENERATE_FINDINGS:
                suggestion = FindingInput(
                    "Unsupported guarantee",
                    Severity.HIGH,
                    "Approval requires a credit check.",
                    [EVIDENCE],
                    "Loans are subject to eligibility and credit approval.",
                    "CLM-02",
                )
                with pytest.raises(ValueError, match="captured catalog"):
                    record_finding(session, run.id, stage, replace(suggestion, policy_code="MQ-01"))
                finding = record_finding(session, run.id, stage, suggestion)
            output: JsonObject = {"done": True}
            if stage == Stage.EXTRACT_CONTENT:
                output["unreadable_pages"] = []
            elif stage == Stage.CHECK_MISLEADING_CONTENT:
                output["policies"] = [{"key": "REG-Z24", "status": "satisfied"}]
            finish_step(session, run.id, stage, output, [EVIDENCE])
        # Older saved attempts recorded regulatory dispositions only in the stage result.
        finish_review(session, run.id, {"finding_count": 1})

    with factory.begin() as session:
        decision = record_decision(
            session,
            reviewer,
            first.id,
            Outcome.APPROVED,
            "Reviewed the approved creative and supporting context.",
            run_id=run.id,
        )
        override = override_finding(
            session,
            reviewer,
            first.id,
            finding.id,
            Disposition.DISMISSED,
            "The quoted line was marked as internal production copy.",
        )
        second = revise_submission(
            session,
            submitter,
            first.submission_id,
            CAMPAIGN,
            replace(
                UPLOAD,
                content=b"Loans are subject to eligibility and credit approval.",
            ),
        )
        assert [v.number for v in list_versions(session, submitter, first.submission_id)] == [2, 1]
        assert read_asset(session, submitter, first.id).content == UPLOAD.content
        assert list_decisions(session, submitter, second.id) == []
        with pytest.raises(MissingRecord):
            record_decision(
                session,
                reviewer,
                second.id,
                Outcome.APPROVED,
                "Wrong run.",
                run_id=run.id,
            )
        with pytest.raises(MissingRecord):
            override_finding(
                session,
                reviewer,
                second.id,
                finding.id,
                Disposition.DISMISSED,
                "Wrong version.",
            )

        loan_product = PRODUCTS[0]
        updated_product = publish_product(
            session,
            admin,
            replace(
                loan_product,
                terms={**loan_product.terms, "principal_min": {"value": 3_000, "unit": "USD"}},
            ),
        )
        rule = publish_policy(
            session,
            admin,
            replace(
                POLICIES[0],
                requirement="Revised eligibility guidance.",
            ),
        )
        publish_policy(session, admin, replace(POLICIES[1], active=False))
        rerun = queue_review(session, reviewer, first.id, engine_version="test-v2")
        assert rerun.attempt == 2
        start_review(session, rerun.id)
        start_step(session, rerun.id, Stage.EXTRACT_CONTENT, {"source": "uploaded bytes"})
        fail_review(session, rerun.id, "Extraction timed out.", partial_result={"page": 1})

    with factory.begin() as session:
        original = read_review(session, reviewer, first.id, run.id)
        newer = read_review(session, reviewer, first.id, rerun.id)
        assert original.run.status == RunStatus.SUCCEEDED
        assert original.product.terms["principal_min"]["value"] == 2_000
        assert original.run.policies["CLM-02"]["revision"] == 1
        assert newer.product.id == updated_product.id
        assert newer.run.policies["CLM-02"]["revision_id"] == str(rule.id)
        assert "DSC-01" in original.run.policies and "DSC-01" not in newer.run.policies
        assert [step.position for step in original.steps] == list(Stage)
        assert original.findings[0].evidence == [EVIDENCE]
        assert original.overrides[0].id == override.id
        assert newer.run.status == RunStatus.FAILED
        assert newer.steps[0].status == StepStatus.FAILED
        assert newer.steps[0].result == {"page": 1}
        assert [d.id for d in list_decisions(session, submitter, first.id)] == [decision.id]
        assert list_reviews(session, reviewer, second.id) == []
        assert [e.action for e in list_audit(session, reviewer, first.id)] == [
            AuditAction.VERSION_SUBMITTED,
            AuditAction.REVIEWER_ASSIGNED,
            AuditAction.REVIEW_QUEUED,
            AuditAction.REVIEW_STARTED,
            AuditAction.REVIEW_FINISHED,
            AuditAction.DECISION_RECORDED,
            AuditAction.FINDING_OVERRIDDEN,
            AuditAction.REVIEW_QUEUED,
            AuditAction.REVIEW_STARTED,
            AuditAction.REVIEW_FINISHED,
        ]

        for invalid_write in (
            update(SubmissionVersion).where(SubmissionVersion.id == first.id).values(title="Edit"),
            update(Asset).where(Asset.id == first.asset_id).values(filename="replacement.txt"),
            update(ReviewRun).where(ReviewRun.id == run.id).values(policies={}),
            delete(Decision).where(Decision.id == decision.id),
        ):
            with pytest.raises(IntegrityError, match="append-only|history cannot change"):
                with session.begin_nested():
                    session.execute(invalid_write)

        with pytest.raises(IntegrityError, match="foreign key constraint"):
            with session.begin_nested():
                session.add(
                    Decision(
                        version_id=second.id,
                        run_id=run.id,
                        reviewer_id=reviewer.id,
                        outcome=Outcome.APPROVED,
                        reason="Cross-version database insert.",
                    )
                )
                session.flush()


@pytest.mark.anyio
async def test_authentication_roles_and_asset_scope(
    postgres: tuple[sessionmaker[Session], Config],
) -> None:
    factory, _ = postgres
    with factory.begin() as session:
        seed_reference_data(session)
        growth, growth_token = _login(session, GROWTH)
        affiliate, affiliate_token = _login(session, AFFILIATE)
        reviewer, reviewer_token = _login(session, REVIEWER)
        admin, admin_token = _login(session, ADMIN)
        card = next(p for p, _ in current_products(session) if p.category == Category.CREDIT_CARD)
        owned = create_submission(session, growth, card.id, CAMPAIGN, UPLOAD)
        affiliate_version = create_submission(
            session,
            affiliate,
            card.id,
            replace(CAMPAIGN, channel=Channel.PAID_SOCIAL),
            UPLOAD,
        )
        review = queue_review(session, reviewer, affiliate_version.id, engine_version="test")
        assert set(review.policies) == {"CLM-02", "DSC-01", "CLM-03", "SOC-01", "AFF-01", "REG-Z16"}
        assert [s.id for s in list_submissions(session, growth)] == [owned.submission_id]
        assert len(list_submissions(session, reviewer)) == 2
        with pytest.raises(MissingRecord):
            revise_submission(session, affiliate, owned.submission_id, CAMPAIGN, UPLOAD)
        for actor in (growth, affiliate, admin):
            with pytest.raises(AccessDenied):
                record_decision(session, actor, owned.id, Outcome.APPROVED, "Unauthorized.")
        for actor in (growth, affiliate, reviewer):
            with pytest.raises(AccessDenied):
                publish_policy(session, actor, POLICIES[0])
        with pytest.raises(AccessDenied):
            create_submission(session, reviewer, card.id, CAMPAIGN, UPLOAD)

    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        version_asset = f"/api/versions/{owned.id}/asset"
        assert (await client.get(version_asset)).status_code == 401
        invalid = await client.get("/api/auth/me", headers={"Authorization": "Bearer invalid"})
        assert invalid.status_code == 401 and invalid.headers["WWW-Authenticate"] == "Bearer"
        for token, status in [
            (growth_token, 200),
            (reviewer_token, 200),
            (affiliate_token, 404),
            (admin_token, 403),
        ]:
            response = await client.get(version_asset, headers={"Authorization": f"Bearer {token}"})
            assert response.status_code == status
            if status == 200:
                assert response.content == UPLOAD.content
                assert response.headers["cache-control"] == "private, no-store"
                assert response.headers["content-disposition"].startswith("attachment")
        whoami = await client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {admin_token}"}
        )
        assert whoami.status_code == 200
        assert whoami.json() == {
            "id": str(admin.id),
            "email": ADMIN,
            "display_name": admin.display_name,
            "role": Role.POLICY_ADMIN,
            "organization_id": None,
            "organization_name": None,
            "organization_kind": None,
        }

        with factory.begin() as session:
            _, new_token = _login(session, GROWTH)
            assert authenticate(session, growth_token) is None
            session.get_one(Account, affiliate.id).active = False
        assert (
            await client.get(version_asset, headers={"Authorization": f"Bearer {growth_token}"})
        ).status_code == 401
        assert (
            await client.get(version_asset, headers={"Authorization": f"Bearer {new_token}"})
        ).status_code == 200
        disabled = await client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {affiliate_token}"}
        )
        assert disabled.status_code == 401


def test_upload_and_audit_rollback_together(postgres: tuple[sessionmaker[Session], Config]) -> None:
    factory, _ = postgres
    with factory.begin() as session:
        seed_reference_data(session)
        submitter, _ = _login(session, GROWTH)
        product, _ = current_products(session)[0]

    with factory() as session:
        with pytest.raises(ValueError, match="path separators"):
            create_submission(
                session,
                submitter,
                product.id,
                CAMPAIGN,
                replace(
                    UPLOAD,
                    filename="../example.txt",
                ),
            )
        version = create_submission(session, submitter, product.id, CAMPAIGN, UPLOAD)
        session.rollback()

    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Asset)) == 0
        assert not list_submissions(session, submitter)
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.version_id == version.id),
            )
            == 0
        )
        with pytest.raises(MissingRecord):
            read_asset(session, submitter, version.id)


def test_concurrent_revisions_and_review_queue(
    postgres: tuple[sessionmaker[Session], Config],
) -> None:
    factory, _ = postgres
    with factory.begin() as session:
        seed_reference_data(session)
        submitter, _ = _login(session, GROWTH)
        reviewer, _ = _login(session, REVIEWER)
        product, _ = current_products(session)[0]
        first = create_submission(session, submitter, product.id, CAMPAIGN, UPLOAD)

    def revise(_: int) -> int:
        with factory.begin() as session:
            return revise_submission(
                session, submitter, first.submission_id, CAMPAIGN, UPLOAD
            ).number

    def queue(_: int) -> int | None:
        try:
            with factory.begin() as session:
                return queue_review(session, reviewer, first.id, engine_version="test").attempt
        except StateConflict:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(revise, range(2))) == [2, 3]
        assert set(pool.map(queue, range(2))) == {1, None}


def test_engine_runs_on_submission_and_revision_preserving_attempt_history(
    postgres: tuple[sessionmaker[Session], Config],
) -> None:
    factory, _ = postgres
    model = ScriptedModel({
        "issues": [proposal(block="0-L2", quote="Guaranteed approval.")],
        "policy_assessments": [
            coverage("CLM-02", "issue", block="0-L2", quote="Guaranteed approval."),
            coverage("PL-01", "issue", block="0-L2", quote="Borrow up to $70,000"),
            coverage("DSC-01"),
        ],
        "disclosure_assessments": [coverage("eligibility", "uncertain"), coverage(
            "rate-qualification",
        )],
    })
    with factory.begin() as session:
        seed_reference_data(session)
        submitter, _ = _login(session, GROWTH)
        reviewer, _ = _login(session, REVIEWER)
        loan, _ = next(
            pair for pair in current_products(session) if pair[0].category == Category.PERSONAL_LOAN
        )

    fixture = review_asset_fixture("instruction-in-asset.txt")
    uploaded = Upload(fixture.filename, fixture.media_type, fixture.content)
    submitted = submit_for_review(factory, submitter, loan.id, CAMPAIGN, uploaded, model=model)
    assert submitted.run_status is RunStatus.SUCCEEDED

    with factory.begin() as session:
        details = read_review(session, reviewer, submitted.version_id, submitted.run_id)
        assert details.run.engine_version == ENGINE_VERSION
        assert details.run.requested_by_id == submitter.id
        assert all(step.status is StepStatus.SUCCEEDED for step in details.steps)
        assert [step.position for step in details.steps] == list(Stage)
        assert len(details.findings) == 2
        assert all(finding.category and finding.evidence for finding in details.findings)
        assert any("term:principal_max" in issue.product_refs for issue in details.findings)
        assert details.run.summary
        assert details.run.summary["prioritized_finding_ids"] == [
            str(finding.id) for finding in details.findings
        ]
        assert list_decisions(session, reviewer, submitted.version_id) == []
        with pytest.raises(StateConflict, match="first review has already been queued"):
            queue_initial_review(session, submitter, submitted.version_id, engine_version="test")

    with pytest.raises(StateConflict, match="while the review is succeeded"):
        execute_review(factory, submitted.run_id, model=model)

    invalid = revise_for_review(
        factory, submitter, submitted.submission_id, CAMPAIGN,
        Upload("broken.pdf", "application/pdf", b"not a PDF"), model=model,
    )
    assert invalid.run_status is RunStatus.FAILED
    with factory.begin() as session:
        failed = read_review(session, reviewer, invalid.version_id, invalid.run_id)
        assert len(failed.steps) == 1
        assert failed.steps[0].status is StepStatus.FAILED
        assert failed.run.error and "extraction_failed" in failed.run.error
        assert failed.run.summary is None
        assert not failed.findings
        assert read_review(session, reviewer, submitted.version_id, submitted.run_id).findings
        retry = queue_review(session, reviewer, invalid.version_id, engine_version=ENGINE_VERSION)
        assert retry.attempt == 2


def _submission_form(factory: sessionmaker[Session]) -> tuple[dict[str, str], dict[str, str]]:
    with factory.begin() as session:
        seed_reference_data(session)
        product, _ = next(
            pair for pair in current_products(session) if pair[0].category == Category.PERSONAL_LOAN
        )
        tokens = {
            email: _login(session, email)[1] for email in (GROWTH, AFFILIATE, REVIEWER, ADMIN)
        }
    return {
        "product_id": str(product.id),
        "title": CAMPAIGN.title,
        "channel": CAMPAIGN.channel.value,
        "audience": CAMPAIGN.audience,
        "context": '{"placement":"newsletter","locale":{"country":"US"}}',
        "due_on": "2027-01-15",
    }, tokens


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.anyio
async def test_regulatory_approval_and_override_gate(
    postgres: tuple[sessionmaker[Session], Config],
) -> None:
    factory, _ = postgres
    form, tokens = _submission_form(factory)
    qualifier = "Offer terms may change."
    regulation = PolicyPublication(
        code="QA-REG", kind=PolicyKind.REGULATORY, title="Offer wording", source="Test rule",
        requirement=f"Every offer email must contain the exact sentence '{qualifier}'",
        category=Category.PERSONAL_LOAN, channel=Channel.EMAIL,
        organization_kind=OrganizationKind.INTERNAL_TEAM,
    )
    with factory.begin() as session:
        admin = authenticate(session, tokens[ADMIN])
        assert admin is not None
        publish_policy(session, admin, regulation)
        publish_policy(session, admin, replace(
            regulation, code="QA-INT", kind=PolicyKind.INTERNAL, title="Brand copy",
            requirement=f"Never use the sentence '{qualifier}' in an email.",
        ))
    model = ScriptedModel({
        "issues": [],
        "policy_assessments": [
            coverage(code) for code in ("CLM-02", "DSC-01", "PL-01", "REG-Z24")
        ],
        "disclosure_assessments": [coverage(key) for key in ("eligibility", "rate-qualification")],
    })
    reviewer = _bearer(tokens[REVIEWER])
    submitter = _bearer(tokens[GROWTH])
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as c:
        response = await c.post(
            "/api/submissions", data=form, headers={**submitter, "Idempotency-Key": "original"},
            files={"file": ("offer.txt", b"Explore your offer.", "text/plain")},
        )
        assert response.status_code == 202, response.text
        first = response.json()
        assert process_next_review(factory, model=model)
        base = f"/api/versions/{first['version_id']}"
        execution = (await c.get(f"{base}/reviews/{first['run_id']}", headers=reviewer)).json()
        assert execution["run"]["summary"]["regulatory_blockers"] == ["QA-REG"]
        finding = next(item for item in execution["findings"] if item["policy_code"] == "QA-REG")
        approval = {"outcome": "approved", "reason": "Reviewed the captured requirements."}
        dismissal = {"disposition": "dismissed", "reason": "Brand copy review.",
                     "expected_override_id": None}
        denied = await c.post(f"{base}/decisions", headers=reviewer, json=approval)
        assert denied.status_code == 409
        execution_url = f"{base}/reviews/{first['run_id']}"
        assessments_url = f"{execution_url}/assessments"
        assessment = {
            "target": "policy:QA-REG", "judgment": "issue",
            "reason": "The required sentence is missing from the original email.",
            "expected_assessment_id": None,
        }
        issue = await c.post(
            assessments_url, json=assessment, headers={**reviewer, "Idempotency-Key": "confirm"},
        )
        assert issue.status_code == 201, issue.text
        manual = {**assessment, "target": "summary", "judgment": "cleared",
                  "reason": "Reviewed the original email."}
        missing_evidence = await c.post(
            assessments_url, json=manual, headers={**reviewer, "Idempotency-Key": "no-evidence"},
        )
        assert missing_evidence.status_code == 422
        overall = await c.post(
            assessments_url, json={**manual, "evidence": "Original email, line 1."},
            headers={**reviewer, "Idempotency-Key": "manual-review"},
        )
        assert overall.status_code == 201, overall.text
        still_held = await c.post(f"{base}/decisions", headers=reviewer, json=approval)
        assert still_held.status_code == 409
        execution = (await c.get(execution_url, headers=reviewer)).json()
        assert {item["target"] for item in execution["approval_issues"]} == {
            "policy:QA-REG", f"finding:{finding['id']}",
        }
        changed_severity = await c.post(
            f"{base}/reviews/{first['run_id']}/assessments",
            headers={**reviewer, "Idempotency-Key": "reg-severity"},
            json={
                "target": f"finding:{finding['id']}", "judgment": "use_automation",
                "reason": "The placement is limited to this fictional test campaign.",
                "finding_severity": "low", "expected_assessment_id": None,
            },
        )
        assert changed_severity.status_code == 201, changed_severity.text
        detail = await c.get(f"/api/submissions/{first['submission_id']}", headers=reviewer)
        assert detail.json()["severity"] == "low"
        dismissed = await c.post(
            f"{base}/findings/{finding['id']}/overrides", json=dismissal,
            headers={**reviewer, "Idempotency-Key": "reg-dismissal"},
        )
        assert dismissed.status_code == 201
        # Dismissing the finding does not resolve a separate policy assessment.
        execution = (await c.get(f"{base}/reviews/{first['run_id']}", headers=reviewer)).json()
        assert execution["dismissed_finding_ids"] == [finding["id"]]
        assert [item["target"] for item in execution["approval_issues"]] == ["policy:QA-REG"]

        with factory.begin() as session:
            growth = authenticate(session, tokens[GROWTH])
            assert growth is not None
            version, run = queue_revision(
                session, growth, UUID(first["submission_id"]), CAMPAIGN,
                Upload("offer.txt", "text/plain", f"Explore your offer.\n{qualifier}".encode()),
            )
        assert process_next_review(factory, model=model)
        base = f"/api/versions/{version.id}"
        execution = (await c.get(f"{base}/reviews/{run.id}", headers=reviewer)).json()
        assert execution["run"]["summary"]["regulatory_blockers"] == []
        assert execution["run"]["summary"]["internal_conflicts"] == ["QA-INT"]
        finding = next(item for item in execution["findings"] if item["policy_code"] == "QA-INT")
        held = await c.post(f"{base}/decisions", headers=reviewer, json=approval)
        assert held.status_code == 409 and "deviating" in held.text
        recorded = await c.post(
            f"{base}/findings/{finding['id']}/overrides",
            json={**dismissal, "reason": "Keep the sentence required by QA-REG."},
            headers={**reviewer, "Idempotency-Key": "internal-exception"},
        )
        assert recorded.status_code == 201, recorded.text
        approved = await c.post(f"{base}/decisions", headers=reviewer, json=approval)
        assert approved.status_code == 201, approved.text
        with factory() as session:
            decision = session.get_one(Decision, UUID(approved.json()["id"]))
            assert decision.run_id == run.id

        with factory.begin() as session:
            admin = authenticate(session, tokens[ADMIN])
            assert admin is not None
            publish_policy(session, admin, replace(regulation, title="Revised offer wording"))
        stale = await c.post(
            f"{base}/decisions", headers={**reviewer, "Idempotency-Key": "stale-catalog"},
            json={**approval, "run_id": str(run.id)},
        )
        assert stale.status_code == 409 and "catalog changed" in stale.text
        rerun = await c.post(
            f"{base}/reviews", headers={**reviewer, "Idempotency-Key": "new-attempt"},
        )
        assert rerun.status_code == 202
        held = await c.post(
            f"{base}/decisions", headers={**reviewer, "Idempotency-Key": "queued-review"},
            json=approval,
        )
        assert held.status_code == 409
        assert process_next_review(factory, model=model)
        old = await c.post(
            f"{base}/decisions", headers={**reviewer, "Idempotency-Key": "old-attempt"},
            json={**approval, "run_id": str(run.id)},
        )
        assert old.status_code == 409 and "latest review attempt" in old.text


@pytest.mark.anyio
async def test_supervisor_resolves_checks_and_rechecks_stale_catalog(
    postgres: tuple[sessionmaker[Session], Config],
) -> None:
    factory, _ = postgres
    form, tokens = _submission_form(factory)
    supplementary = "This offer is subject to credit approval."
    form["context"] = json.dumps({"supporting_material": supplementary})
    model = ScriptedModel({
        "issues": [],
        "policy_assessments": [
            *(coverage(code) for code in ("CLM-02", "DSC-01", "PL-01")),
            coverage("REG-Z24", "uncertain", block="0-L1", quote="No origination fee"),
        ],
        "disclosure_assessments": [coverage(key) for key in ("eligibility", "rate-qualification")],
        "claims": [
            {
                "evidence": {"block_id": "support-L1", "quote": supplementary},
                "status": "satisfied", "explanation": "The companion copy states the condition.",
                "policy_codes": ["CLM-02"], "product_refs": [],
            },
            {
                "evidence": {"block_id": "0-L1", "quote": "Everyone qualifies"},
                "status": "satisfied", "explanation": "Invented model quote.",
                "policy_codes": ["CLM-02"], "product_refs": [],
            },
        ],
    })
    reviewer = _bearer(tokens[REVIEWER])
    submitter = _bearer(tokens[GROWTH])
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as c:
        original = await c.post(
            "/api/submissions", data=form, headers={**submitter, "Idempotency-Key": "supervision"},
            files={"file": ("offer.txt", b"No origination fee.", "text/plain")},
        )
        assert original.status_code == 202, original.text
        accepted = original.json()
        base = f"/api/versions/{accepted['version_id']}"
        detail = f"/api/submissions/{accepted['submission_id']}"
        run = f"{base}/reviews/{accepted['run_id']}"
        assert process_next_review(factory, model=model)
        before = (await c.get(run, headers=reviewer)).json()
        checks = {item["target"]: item for item in before["items"]}
        assert checks["source:support-L1"]["explanation"] == supplementary
        assert checks["claim:0"]["evidence"] == [
            {"locator": "supporting material, line 1", "quote": supplementary},
        ]
        assert "claim:1" not in checks
        assert checks["policy:REG-Z24"]["status"] == "uncertain"
        assert (await c.get(detail, headers=reviewer)).json()["needs_verification"]

        approval = {"outcome": "approved", "reason": "Verified the original and applicable terms."}
        held = await c.post(f"{base}/decisions", json=approval, headers=reviewer)
        assert held.status_code == 409
        correction = {
            "target": "policy:REG-Z24", "judgment": "cleared", "expected_assessment_id": None,
            "reason": "I confirmed that the submitted copy carries no rate or payment teaser.",
            "evidence": "Original asset line 1: No origination fee.",
        }
        key = {"Idempotency-Key": "manual-verification"}
        forbidden = await c.post(
            f"{run}/assessments", json=correction, headers={**submitter, **key},
        )
        assert forbidden.status_code == 403
        saved = await c.post(f"{run}/assessments", json=correction, headers={**reviewer, **key})
        assert saved.status_code == 201, saved.text
        assert (await c.post(
            f"{run}/assessments", json=correction, headers={**reviewer, **key},
        )).json() == saved.json()
        conflict = await c.post(
            f"{run}/assessments", json=correction,
            headers={**reviewer, "Idempotency-Key": "stale-assessment"},
        )
        assert conflict.status_code == 409
        after = (await c.get(run, headers=reviewer)).json()
        assert before["steps"] == after["steps"] and before["findings"] == after["findings"]
        assert after["approval_issues"] == []
        assert after["review_state_id"] == saved.json()["id"]
        stale_decision = await c.post(
            f"{base}/decisions", headers=reviewer,
            json={**approval, "expected_review_state_id": None},
        )
        assert stale_decision.status_code == 409 and "reviewer changed" in stale_decision.text
        approved = await c.post(
            f"{base}/decisions", headers={**reviewer, "Idempotency-Key": "approve-current"},
            json={**approval, "expected_review_state_id": after["review_state_id"]},
        )
        assert approved.status_code == 201, approved.text
        assert not (await c.get(detail, headers=reviewer)).json()["approval_needs_review"]

        with factory.begin() as session:
            admin = authenticate(session, tokens[ADMIN])
            assert admin is not None
            publish_product(session, admin, replace(PRODUCTS[0], terms={
                **PRODUCTS[0].terms, "principal_max": {"value": 25_000, "unit": "USD"},
            }))
        reopened = (await c.get(detail, headers=reviewer)).json()
        assert reopened["catalog_stale"] and reopened["approval_needs_review"]
        assert reopened["outcome"] == "approved"
        metrics = (await c.get("/api/reviews/metrics", headers=reviewer)).json()["recorded"]
        assert metrics["approvals"] == metrics["approvals_needing_review"] == 1
        stale_catalog = await c.post(
            f"{base}/decisions", json=approval,
            headers={**reviewer, "Idempotency-Key": "stale-product"},
        )
        assert stale_catalog.status_code == 409 and "catalog changed" in stale_catalog.text
        queued = await c.post(
            f"{base}/reviews", headers={**reviewer, "Idempotency-Key": "fresh-attempt"},
        )
        assert queued.status_code == 202, queued.text
        rerun_id = queued.json()["run_id"]
        with factory.begin() as session:
            fail_review(session, UUID(rerun_id), "Fictional provider failure.")
        failed = (await c.get(detail, headers=reviewer)).json()
        assert failed["run_status"] == "failed" and failed["approval_needs_review"]
        assert not failed["catalog_stale"]
        assessment = await c.post(
            f"{base}/reviews/{rerun_id}/assessments",
            headers={**reviewer, "Idempotency-Key": "manual-after-failure"},
            json={**correction, "target": "summary"},
        )
        assert assessment.status_code == 201, assessment.text
        confirmed = await c.post(
            f"{base}/decisions", headers={**reviewer, "Idempotency-Key": "approve-after-verifying"},
            json={
                **approval, "run_id": rerun_id, "expected_review_state_id": assessment.json()["id"],
            },
        )
        assert confirmed.status_code == 201, confirmed.text
        assert not (await c.get(detail, headers=reviewer)).json()["approval_needs_review"]

        with factory.begin() as session:
            specialist = Account(
                email="specialist@clearpath.example", display_name="Specialist",
                role=Role.REVIEWER,
            )
            session.add(specialist)
            session.flush()
        escalated = await c.post(
            f"{base}/decisions", headers={**reviewer, "Idempotency-Key": "specialist-handoff"},
            json={
                "outcome": "escalated", "reason": "Confirm the current product wording.",
                "handoff_reviewer_id": str(specialist.id), "expected_reviewer_id": None,
            },
        )
        assert escalated.status_code == 201, escalated.text
        row = (await c.get(detail, headers=reviewer)).json()
        assert row["outcome"] == "escalated" and row["reviewer_name"] == "Specialist"
        audit_events = (await c.get(f"{detail}/audit", headers=reviewer)).json()
        assert any(item["action"] == "reviewer_assigned" for item in audit_events)


@pytest.mark.anyio
async def test_policy_library_publication_changes_future_review_inputs_and_findings(
    postgres: tuple[sessionmaker[Session], Config],
) -> None:
    factory, _ = postgres
    form, tokens = _submission_form(factory)
    reviewer, admin, submitter = (_bearer(tokens[email]) for email in (REVIEWER, ADMIN, GROWTH))
    library = "/api/policy-library"
    model = ScriptedModel({"issues": [], "policy_assessments": [], "disclosure_assessments": []})
    upload = {"file": ("offer.txt", b"Borrow up to $35,000.", "text/plain")}

    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        listing = await client.get(library, headers=reviewer)
        assert listing.status_code == 200
        assert listing.headers["cache-control"] == "private, no-store"
        assert (await client.get(library, headers=admin)).json() == listing.json()
        assert (await client.get(library, headers=submitter)).status_code == 403
        assert (await client.get(library)).status_code == 401
        loan = next(
            item for item in listing.json()["products"] if item["product_id"] == form["product_id"]
        )
        assert loan["claims"]["guaranteed-approval"]["status"] == "restricted"
        assert "status" not in loan["claims"]["borrow-up-to"]
        policy = next(item for item in listing.json()["policies"] if item["code"] == "PL-01")
        policy_url = f"{library}/policies/{policy['id']}"
        product_url = f"{library}/products/{loan['id']}"
        for path in (policy_url, product_url):
            assert (await client.get(path, headers=submitter)).status_code == 403
        missing = await client.get(f"{library}/policies/{uuid4()}", headers=reviewer)
        assert missing.status_code == 404

        product_update = {
            key: loan[key] for key in ("code", "name", "category", "terms", "claims", "disclosures")
        }
        product_update["expected_revision"] = 1
        product_update["terms"]["principal_max"]["value"] = 30_000
        product_update["claims"]["borrow-up-to"]["text"] = "Borrow up to $30,000."
        disclosure_text = "Eligibility and credit review apply."
        product_update["disclosures"]["eligibility"]["text"] = disclosure_text
        new_requirement = "Advertise up to $30,000. Use the current eligibility disclosure."
        policy_update = {
            "expected_revision": 1, "code": policy["code"], "kind": policy["kind"],
            "title": policy["title"], "source": policy["source"], "category": policy["category"],
            "requirement": new_requirement,
        }
        retirement = {"expected_revision": 1}
        for headers in (reviewer, submitter):
            for path, payload in (
                ("products", product_update),
                ("policies", policy_update),
                ("policies/PL-01/retire", retirement),
            ):
                denied = await client.post(f"{library}/{path}", headers=headers, json=payload)
                assert denied.status_code == 403
        assert (await client.post(f"{library}/products", headers=admin, json={
            **product_update, "terms": {"principal_max": {"value": 30_000.5, "unit": "USD"}},
        })).status_code == 422

        old = await client.post(
            "/api/submissions", headers={**submitter, "Idempotency-Key": "catalog-original"},
            data=form, files=upload,
        )
        assert old.status_code == 202
        detail_path = f"/api/versions/{old.json()['version_id']}/reviews"

        product_result = await client.post(
            f"{library}/products", headers=admin, json=product_update,
        )
        assert product_result.status_code == 201, product_result.text
        publications = await asyncio.gather(*(
            client.post(f"{library}/policies", headers=admin, json=policy_update) for _ in range(2)
        ))
        assert sorted(result.status_code for result in publications) == [201, 409]
        product_id = product_result.json()["id"]
        policy_id = next(
            result.json()["id"] for result in publications if result.status_code == 201
        )

        assert process_next_review(factory, model=model)
        original_url = f"{detail_path}/{old.json()['run_id']}"
        original = (await client.get(original_url, headers=reviewer)).json()
        assert original["run"]["status"] == "succeeded" and original["findings"] == []
        assert original["product"]["terms"]["principal_max"]["value"] == 35_000
        assert original["run"]["policies"]["PL-01"]["revision_id"] == policy["id"]

        rerun = await client.post(
            detail_path, headers={**reviewer, "Idempotency-Key": "new-catalog"},
        )
        assert rerun.status_code == 202
        assert process_next_review(factory, model=model)
        rerun_url = f"{detail_path}/{rerun.json()['run_id']}"
        reviewed = (await client.get(rerun_url, headers=reviewer)).json()
        assert reviewed["run"]["status"] == "succeeded"
        assert reviewed["product"]["id"] == product_id
        assert reviewed["run"]["policies"]["PL-01"]["revision_id"] == policy_id
        assert any("term:principal_max" in item["product_refs"] for item in reviewed["findings"])
        context = model.requests[-1][0]
        assert context["type"] == "input_text"
        captured = json.loads(context["text"])["captured_catalog"]
        assert captured["policies"]["PL-01"]["requirement"] == new_requirement
        assert captured["claims"]["borrow-up-to"]["text"] == "Borrow up to $30,000."
        assert captured["disclosures"]["eligibility"]["text"] == disclosure_text

        assert (await client.post(
            f"{library}/policies/PL-01/retire", headers=admin, json=retirement,
        )).status_code == 409
        retired = await client.post(
            f"{library}/policies/PL-01/retire", headers=admin, json={"expected_revision": 2},
        )
        assert retired.status_code == 201
        retired_id = retired.json()["id"]
        history = (await client.get(policy_url, headers=reviewer)).json()
        assert history["record"]["active"] is True
        assert history["record"]["requirement"] == policy["requirement"]
        assert [item["id"] for item in history["history"]] == [retired_id, policy_id, policy["id"]]
        product_history = (await client.get(product_url, headers=reviewer)).json()
        assert product_history["record"]["terms"]["principal_max"]["value"] == 35_000
        assert [item["id"] for item in product_history["history"]] == [product_id, loan["id"]]
        retired_snapshot = (await client.get(
            f"{library}/policies/{retired_id}", headers=reviewer,
        )).json()
        assert retired_snapshot["record"]["active"] is False
        assert retired_snapshot["record"]["requirement"] == new_requirement

        after_retirement = await client.post(
            detail_path, headers={**reviewer, "Idempotency-Key": "retired-catalog"},
        )
        assert after_retirement.status_code == 202
        assert process_next_review(factory, model=model)
        third_url = f"{detail_path}/{after_retirement.json()['run_id']}"
        third = (await client.get(third_url, headers=reviewer)).json()
        assert "PL-01" not in third["run"]["policies"]
        assert (await client.get(original_url, headers=reviewer)).json() == original


@pytest.mark.anyio
async def test_http_upload_is_atomic_idempotent_and_exposes_scoped_progress(
    postgres: tuple[sessionmaker[Session], Config],
) -> None:
    factory, _ = postgres
    form, tokens = _submission_form(factory)
    growth = _bearer(tokens[GROWTH])
    reviewer = _bearer(tokens[REVIEWER])
    affiliate = _bearer(tokens[AFFILIATE])
    upload = {"file": ("review.txt", b"Borrow up to $70,000. Guaranteed approval.", "text/plain")}
    model = ScriptedModel({"issues": [], "policy_assessments": [], "disclosure_assessments": []})
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        product_response = await client.get("/api/products", headers=growth)
        assert product_response.status_code == 200
        assert form["product_id"] in {item["id"] for item in product_response.json()}
        assert (await client.post(
            "/api/submissions", headers=growth, data=form, files=upload,
        )).status_code == 422
        headers = {**growth, "Idempotency-Key": "initial"}
        first, replay = await asyncio.gather(*(
            client.post("/api/submissions", headers=headers, data=form, files=upload)
            for _ in range(2)
        ))
        assert first.status_code == replay.status_code == 202
        assert first.json() == replay.json()
        receipt = first.json()
        progress_url = first.headers["Location"]
        assert progress_url == receipt["progress_url"]
        assert receipt["run_status"] == "queued"
        progress = await client.get(progress_url, headers=growth)
        assert progress.json()["steps"] == [] and progress.json()["total_steps"] == 7
        assert (await client.get(progress_url, headers=affiliate)).status_code == 404
        assert (await client.get(progress_url, headers=_bearer(tokens[ADMIN]))).status_code == 403
        assert (await client.get(progress_url)).status_code == 401
        assert (await client.post(
            "/api/submissions", headers=headers, data={**form, "title": "Different"}, files=upload,
        )).status_code == 409
        assert (await client.post(
            "/api/submissions", headers=headers, data=form,
            files={"file": ("review.txt", b"Different bytes.", "text/plain")},
        )).status_code == 409
        assert (await client.post(
            "/api/submissions", headers=headers, data={**form, "context": '{"nul":"\\u0000"}'},
            files=upload,
        )).status_code == 422
        assert (await client.post(
            "/api/submissions", headers=headers, data=form,
            files={"file": ("large.txt", b" " * (MAX_ASSET_BYTES + 1), "text/plain")},
        )).status_code == 413
        assert (await client.post(
            "/api/submissions", headers=headers, data=form,
            files={"file": ("unsupported.zip", b"test", "application/zip")},
        )).status_code == 415
        assert (await client.post(
            "/api/submissions", headers={**reviewer, "Idempotency-Key": "denied"},
            data=form, files=upload,
        )).status_code == 403

        with ThreadPoolExecutor(max_workers=2) as pool:
            claimed = list(pool.map(lambda _: process_next_review(factory, model=model), range(2)))
        assert sorted(claimed) == [False, True]
        assert len(model.requests) == 1
        with factory() as session:
            assert session.scalar(select(func.count()).select_from(Asset)) == 1
            assert session.scalar(select(func.count()).select_from(Submission)) == 1
            assert session.scalar(select(func.count()).select_from(ReviewRun)) == 1
        detail_url = progress_url.removesuffix("/progress")
        assert (await client.get(detail_url, headers=growth)).status_code == 403
        detail = (await client.get(detail_url, headers=reviewer)).json()
        assert detail["run"]["status"] == "succeeded"
        assert [step["position"] for step in detail["steps"]] == list(Stage)
        assert "term:principal_max" in detail["findings"][0]["product_refs"]
        current = (await client.get(progress_url, headers=growth)).json()
        assert all(
            step["status"] == "succeeded" and "result" not in step for step in current["steps"]
        )
        assert (await client.get(
            f"/api/versions/{receipt['version_id']}/asset", headers=growth,
        )).content == upload["file"][1]
        assert (await client.post(
            "/api/submissions", headers=headers, data=form, files=upload,
        )).json()["run_status"] == "succeeded"

        revision_form = {key: form[key] for key in ("title", "channel", "audience", "context")}
        revisions = f"/api/submissions/{receipt['submission_id']}/versions"
        revised = await client.post(
            revisions, headers={**growth, "Idempotency-Key": "second"},
            data=revision_form, files=upload,
        )
        assert revised.status_code == 202
        assert revised.json()["version_id"] != receipt["version_id"]
        wrong_version = f"/api/versions/{revised.json()['version_id']}/reviews/{receipt['run_id']}"
        assert (await client.get(wrong_version, headers=reviewer)).status_code == 404

        history_url = detail_url.rsplit("/", 1)[0]
        rerun_headers = {**reviewer, "Idempotency-Key": "rerun"}
        rerun = await client.post(history_url, headers=rerun_headers)
        assert rerun.status_code == 202
        assert (await client.post(history_url, headers=rerun_headers)).json() == rerun.json()
        assert (await client.post(
            history_url, headers={**reviewer, "Idempotency-Key": "different"},
        )).status_code == 409
        assert (await client.post(
            history_url, headers={**growth, "Idempotency-Key": "rerun"},
        )).status_code == 403
        history = (await client.get(history_url, headers=growth)).json()
        assert [run["status"] for run in history] == ["queued", "succeeded"]
        assert all("policies" not in run for run in history)

        rerun_id = UUID(rerun.json()["run_id"])
        diagnostic = "The model did not return a complete visual transcript."
        with factory.begin() as session:
            start_review(session, rerun_id)
            start_step(session, rerun_id, Stage.EXTRACT_CONTENT, {"filename": "review.txt"})
            fail_review(session, rerun_id, diagnostic)

        failed_url = rerun.json()["progress_url"]
        submitter_progress = (await client.get(failed_url, headers=growth)).json()
        assert submitter_progress["run"]["status"] == "failed"
        assert submitter_progress["run"]["error"] is None
        assert submitter_progress["steps"][0]["status"] == "failed"
        assert submitter_progress["steps"][0]["error"] is None
        reviewer_progress = (await client.get(failed_url, headers=reviewer)).json()
        assert reviewer_progress["run"]["error"] == diagnostic
        assert reviewer_progress["steps"][0]["error"] == diagnostic
        assert (await client.get(history_url, headers=growth)).json()[0]["error"] is None
        assert (await client.get(history_url, headers=reviewer)).json()[0]["error"] == diagnostic


def test_worker_recovers_interrupted_steps_and_caps_automatic_retries(
    postgres: tuple[sessionmaker[Session], Config], monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory, _ = postgres
    form, tokens = _submission_form(factory)
    with factory.begin() as session:
        actor = authenticate(session, tokens[GROWTH])
        admin = authenticate(session, tokens[ADMIN])
        assert actor and admin
        version, run = queue_submission(session, actor, UUID(form["product_id"]), CAMPAIGN, UPLOAD)
        start_review(session, run.id)
        start_step(session, run.id, Stage.EXTRACT_CONTENT, {"filename": UPLOAD.filename})
        finish_step(session, run.id, Stage.EXTRACT_CONTENT, {"blocks": []}, [EVIDENCE])
        start_step(session, run.id, Stage.IDENTIFY_POLICIES, {"content_stage": 1})
        # Automatic retries continue using the original policy snapshot after catalog publication.
        publish_policy(session, admin, replace(POLICIES[0], requirement="New wording."))

    monkeypatch.setattr(worker, "ATTEMPT_TIMEOUT", timedelta(0))
    assert process_next_review(factory)
    with factory() as session:
        old = session.get_one(ReviewRun, run.id)
        steps = session.scalars(
            select(ReviewStep).where(ReviewStep.run_id == run.id).order_by(ReviewStep.position)
        ).all()
        assert old.status is RunStatus.FAILED and old.error and "attempt_expired" in old.error
        assert steps[0].result == {"blocks": []} and steps[0].evidence == [EVIDENCE]
        assert steps[1].status is StepStatus.FAILED and steps[1].error == old.error
        assert steps[1].finished_at is not None
        with pytest.raises(StateConflict):
            finish_step(session, run.id, Stage.IDENTIFY_POLICIES, {}, [])
        retry = session.scalars(
            select(ReviewRun).where(ReviewRun.retry_of_run_id == run.id)
        ).one()
        assert retry.status is RunStatus.QUEUED and retry.attempt == 2
        assert retry.policies == old.policies
        assert retry.product_revision_id == old.product_revision_id
        assert old.finished_at is not None and retry.available_at > old.finished_at
    assert not process_next_review(factory)  # The retry is in its backoff window.
    with factory.begin() as session:
        start_review(session, retry.id)  # Simulate a second worker crash after it claims the retry.
    assert process_next_review(factory)
    with factory() as session:
        assert session.get_one(ReviewRun, retry.id).status is RunStatus.FAILED
        assert session.scalar(select(func.count()).select_from(ReviewRun)) == 2
        assert session.get_one(SubmissionVersion, retry.version_id).id == version.id


def test_worker_retries_a_transient_failure_after_persisting_partial_results(
    postgres: tuple[sessionmaker[Session], Config], monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory, _ = postgres
    form, tokens = _submission_form(factory)
    with factory.begin() as session:
        actor = authenticate(session, tokens[GROWTH])
        assert actor
        _, run = queue_submission(session, actor, UUID(form["product_id"]), CAMPAIGN, UPLOAD)
    model = ScriptedModel({"issues": [], "policy_assessments": [], "disclosure_assessments": []})

    with monkeypatch.context() as patch:
        def time_out(*args: object, **kwargs: object) -> None:
            raise ReviewError("model_timeout", "Test timeout.", retryable=True)

        patch.setattr(model, "parse", time_out)
        patch.setattr(worker, "RETRY_DELAY", timedelta(0))
        assert process_next_review(factory, model=model)
    assert process_next_review(factory, model=model)
    with factory() as session:
        first = session.get_one(ReviewRun, run.id)
        retry = session.scalars(select(ReviewRun).where(ReviewRun.retry_of_run_id == run.id)).one()
        steps = session.scalars(
            select(ReviewStep).where(ReviewStep.run_id == run.id).order_by(ReviewStep.position)
        ).all()
        assert first.status is RunStatus.FAILED
        assert [step.status for step in steps] == [StepStatus.SUCCEEDED] * 4 + [StepStatus.FAILED]
        assert steps[-1].error == first.error and steps[-1].inputs["model"] == model.name
        assert retry.status is RunStatus.SUCCEEDED and retry.summary


@pytest.mark.anyio
async def test_submission_and_revision_with_multiple_files_and_drive_links(
    postgres: tuple[sessionmaker[Session], Config], monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory, _ = postgres
    form, tokens = _submission_form(factory)
    growth = _bearer(tokens[GROWTH])
    reviewer = _bearer(tokens[REVIEWER])
    affiliate = _bearer(tokens[AFFILIATE])
    drive = "https://drive.google.com/drive/folders/example?resourcekey=example"
    doc = "https://drive.google.com/file/d/example/view?usp=sharing"

    def download(_client: Client, url: str, number: int, _deadline: float) -> AssetSource:
        if url == drive:
            raise ReviewError("drive_link_type", "Use an individual Drive file.")
        assert url == doc
        return AssetSource("linked.txt", "text/plain", b"Borrow up to $80,000.", number)

    monkeypatch.setattr(pipeline, "download_asset", download)
    files = [
        ("file", ("intro.txt", b"Explore your offer.", "text/plain")),
        ("file", ("terms.txt", b"Borrow up to $70,000.", "text/plain")),
    ]
    links = [("google_drive_url", (None, drive)), ("google_drive_url", (None, doc))]
    model = ScriptedModel({"issues": [], "policy_assessments": [], "disclosure_assessments": []})
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        headers = {**growth, "Idempotency-Key": "mixed-assets"}
        invalid = await client.post("/api/submissions", headers=headers, data=form, files=[
            ("google_drive_url", (None, "https://drive.google.com.example.com/file/d/example")),
        ])
        assert invalid.status_code == 422
        empty = await client.post("/api/submissions", headers=headers,
                                  files=[(key, (None, value)) for key, value in form.items()])
        assert empty.status_code == 422
        too_many = await client.post(
            "/api/submissions", headers=headers, data=form, files=[links[0]] * 11,
        )
        assert too_many.status_code == 422
        materials_form = {**form, "google_drive_url": [drive, doc]}
        mixed = await client.post("/api/submissions", headers=headers, data=materials_form,
                                  files=files)
        assert mixed.status_code == 202, mixed.text
        receipt = mixed.json()
        replay = await client.post("/api/submissions", headers=headers, data=materials_form,
                                   files=files)
        assert replay.json() == receipt
        changed = await client.post(
            "/api/submissions", headers=headers, data=form, files=[*files, links[1]],
        )
        assert changed.status_code == 409

        submission_url = f"/api/submissions/{receipt['submission_id']}"
        detail = (await client.get(submission_url, headers=reviewer)).json()
        assert detail["google_drive_links"] == [drive, doc]
        assert [item["filename"] for item in detail["files"]] == ["intro.txt", "terms.txt"]
        assert not detail["google_drive_only"]
        filepath = f"/api/versions/{receipt['version_id']}/assets/{detail['files'][1]['id']}"
        assert (await client.get(filepath, headers=growth)).content == b"Borrow up to $70,000."
        assert (await client.get(filepath, headers=affiliate)).status_code == 404
        assert (await client.get(submission_url, headers=affiliate)).status_code == 404

        assert process_next_review(factory, model=model)
        execution_url = receipt["progress_url"].removesuffix("/progress")
        review = (await client.get(execution_url, headers=reviewer)).json()
        assert review["run"]["status"] == "succeeded"
        assert any(item["target"] == "summary" for item in review["approval_issues"])
        assert any(
            anchor["locator"] == "File 2 · line 1"
            for finding in review["findings"] for anchor in finding["evidence"]
        )
        assert "Google Drive link 1 needs manual review" in str(review["run"]["summary"])
        assert any(
            anchor["locator"] == "Google Drive link 2 · line 1"
            for anchor in review["steps"][0]["evidence"]
        )

        revision_form = {key: form[key] for key in ("title", "channel", "audience", "context")}
        revision = await client.post(
            f"{submission_url}/versions", headers={**growth, "Idempotency-Key": "link-only"},
            data={**revision_form, "base_version_id": receipt["version_id"]}, files=[links[1]],
        )
        assert revision.status_code == 202, revision.text
        new = revision.json()
        assert process_next_review(factory, model=model)
        execution_url = new["progress_url"].removesuffix("/progress")
        review = (await client.get(execution_url, headers=reviewer)).json()
        assert review["run"]["status"] == "succeeded"
        assert len(model.requests) == 2
        assert any(
            anchor["locator"] == "Google Drive link 1 · line 1"
            for finding in review["findings"] for anchor in finding["evidence"]
        )
        history = (await client.get(f"{submission_url}/versions", headers=growth)).json()
        assert history[0]["google_drive_only"] and not history[0]["files"]
        assert history[0]["google_drive_links"] == [doc]
        assert history[1]["files"] == detail["files"]
        assert history[1]["google_drive_links"] == [drive, doc]
        wrong_version_path = filepath.replace(receipt["version_id"], new["version_id"])
        assert (await client.get(wrong_version_path, headers=growth)).status_code == 404


@pytest.mark.skipif(
    os.environ.get("CLEARPATH_LIVE_OPENAI") != "1",
    reason="Set CLEARPATH_LIVE_OPENAI=1 to test the real OpenAI-backed FastAPI workflow.",
)
@pytest.mark.anyio
async def test_live_api_submission(postgres: tuple[sessionmaker[Session], Config]) -> None:
    factory, _ = postgres
    form, tokens = _submission_form(factory)
    author = _bearer(tokens[GROWTH])
    reviewer = _bearer(tokens[REVIEWER])
    asset = b"ClearPath Personal Loan\nBorrow up to $70,000. Guaranteed approval."
    app = create_app()
    transport = ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        AsyncClient(transport=transport, base_url="http://test") as client,
    ):
        submitted = await client.post(
            "/api/submissions", headers={**author, "Idempotency-Key": "live-fictional-loan"},
            data=form, files={"file": ("live-loan.txt", asset, "text/plain")},
        )
        assert submitted.status_code == 202, submitted.text
        version_id = submitted.json()["version_id"]
        history_url = f"/api/versions/{version_id}/reviews"
        deadline = monotonic() + 180
        while True:
            history = (await client.get(history_url, headers=author)).json()
            run = history[0]
            if run["status"] in {"succeeded", "failed"} or monotonic() >= deadline:
                break
            await asyncio.sleep(0.25)
        run_id = run["id"]
        execution = (await client.get(f"{history_url}/{run_id}", headers=reviewer)).json()
        assert run["status"] == "succeeded", (run["status"], run["error"])
        download = await client.get(f"/api/versions/{version_id}/asset", headers=author)
        assert download.status_code == 200 and download.content == asset
        assert execution["findings"]
        assert any("term:principal_max" in item["product_refs"] for item in execution["findings"])

    expected = {
        Stage.EXTRACT_CONTENT: "blocks",
        Stage.IDENTIFY_POLICIES: "policy_candidates",
        Stage.VERIFY_CLAIMS: "comparisons",
        Stage.CHECK_DISCLOSURES: "checks",
        Stage.CHECK_MISLEADING_CONTENT: "issues",
        Stage.GENERATE_FINDINGS: "finding_ids",
        Stage.SUMMARIZE: "assessment",
    }
    with factory() as session:
        persisted = session.get_one(ReviewRun, UUID(run_id))
        assert str(persisted.version_id) == version_id
        assert persisted.policies
        assert str(persisted.product_revision_id) == execution["product"]["id"]
        assert persisted.summary and persisted.summary == execution["run"]["summary"]
        steps = session.scalars(
            select(ReviewStep)
            .where(ReviewStep.run_id == persisted.id)
            .order_by(ReviewStep.position)
        ).all()
        assert [step.position for step in steps] == list(Stage)
        for step, output in zip(steps, execution["steps"], strict=True):
            assert step.status is StepStatus.SUCCEEDED
            assert step.inputs and step.inputs == output["inputs"]
            assert step.error is None and step.finished_at and step.finished_at >= step.started_at
            assert step.result is not None and step.result == output["result"]
            assert expected[Stage(step.position)] in step.result
            assert step.evidence == output["evidence"]
        findings = session.scalars(select(Finding).where(Finding.run_id == persisted.id)).all()
        assert {str(finding.id) for finding in findings} == {
            item["id"] for item in execution["findings"]
        }
    print(f"Live FastAPI review persisted {len(steps)} stages and {len(findings)} findings.")


@pytest.mark.anyio
@pytest.mark.skipif(
    os.environ.get("CLEARPATH_LIVE_OPENAI") != "1",
    reason="Set CLEARPATH_LIVE_OPENAI=1 to run the opt-in OpenAI evaluation.",
)
async def test_live_policy_revision_changes_review_of_the_same_asset(
    postgres: tuple[sessionmaker[Session], Config],
) -> None:
    factory, _ = postgres
    form, tokens = _submission_form(factory)
    reviewer, admin, submitter = (_bearer(tokens[email]) for email in (REVIEWER, ADMIN, GROWTH))
    library = "/api/policy-library/policies"
    code = "PL-EMAIL-CAP"
    advertised = b"Borrow up to $35,000.\nLoans are subject to eligibility and credit approval."
    policy = {
        "code": code, "title": "Personal loan cap for internal email", "kind": "internal",
        "source": "Fictional ClearPath email standard", "category": "personal_loan",
        "channel": "email", "organization_kind": "internal_team",
    }
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        async def publish(expected_revision: int, cap: str) -> str:
            response = await client.post(library, headers=admin, json={
                **policy, "expected_revision": expected_revision,
                "requirement": f"The advertised personal loan amount may not exceed {cap}.",
            })
            assert response.status_code == 201, response.text
            return str(response.json()["id"])

        original_id = await publish(0, "$35,000")
        queued = await client.post(
            "/api/submissions", headers={**submitter, "Idempotency-Key": "original-cap"},
            data=form, files={"file": ("loan.txt", advertised, "text/plain")},
        )
        assert queued.status_code == 202, queued.text
        version_id = queued.json()["version_id"]
        reviews = f"/api/versions/{version_id}/reviews"

        async def execute_and_read(run_id: str) -> dict[str, object]:
            assert await asyncio.to_thread(process_next_review, factory)
            response = await client.get(f"{reviews}/{run_id}", headers=reviewer)
            assert response.status_code == 200
            detail = response.json()
            run = detail["run"]
            assert run["status"] == "succeeded", run["error"]
            coverage = detail["steps"][Stage.CHECK_MISLEADING_CONTENT - 1]["result"]["policies"]
            assessment = run["summary"]["assessment"]
            print(
                f"cap attempt {run['attempt']}: {assessment}; "
                f"{[(item['key'], item['status']) for item in coverage]}; "
                f"findings={[item['policy_code'] for item in detail['findings']]}"
            )
            return {
                "snapshot": run["policies"].get(code),
                "coverage": {item["key"]: item["status"] for item in coverage}.get(code),
                "assessment": assessment,
                "product_revision": detail["product"]["id"],
                "quotes": [
                    evidence["quote"] for item in detail["findings"] if item["policy_code"] == code
                    for evidence in item["evidence"]
                ],
                "detail": detail,
            }

        async def request_rerun(key: str) -> str:
            response = await client.post(reviews, headers={**reviewer, "Idempotency-Key": key})
            assert response.status_code == 202, response.text
            return str(response.json()["run_id"])

        # Publish while the original is pending to exercise the worker's queue-time snapshot.
        stricter_id = await publish(1, "$25,000")
        original = await execute_and_read(queued.json()["run_id"])
        stricter = await execute_and_read(await request_rerun("stricter-cap"))
        retired = await client.post(
            f"{library}/{code}/retire", headers=admin, json={"expected_revision": 2},
        )
        assert retired.status_code == 201, retired.text
        after_retirement = await execute_and_read(await request_rerun("retired-cap"))

        assert isinstance(original["snapshot"], dict)
        assert original["snapshot"]["revision_id"] == original_id
        assert isinstance(stricter["snapshot"], dict)
        assert stricter["snapshot"]["revision_id"] == stricter_id
        assert after_retirement["snapshot"] is None
        assert original["product_revision"] == stricter["product_revision"]
        assert stricter["product_revision"] == after_retirement["product_revision"]
        assert original["coverage"] == "satisfied"
        assert stricter["coverage"] == "issue"
        assert isinstance(stricter["quotes"], list)
        assert any("$35,000" in quote for quote in stricter["quotes"])
        assert after_retirement["coverage"] is None
        old = await client.get(f"{reviews}/{queued.json()['run_id']}", headers=reviewer)
        assert old.status_code == 200 and old.json() == original["detail"]
        download = await client.get(f"/api/versions/{version_id}/asset", headers=submitter)
        assert download.status_code == 200 and download.content == advertised
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(Decision)) == 0
    assert (original["assessment"], after_retirement["assessment"]) == (
        "no_issues_detected", "no_issues_detected",
    )


@pytest.mark.anyio
async def test_queue_projects_latest_version_attempt_and_decision(
    postgres: tuple[sessionmaker[Session], Config],
) -> None:
    factory, _ = postgres
    with factory.begin() as session:
        seed_reference_data(session)
        assert seed_demo_submissions(session) == 9
        assert seed_demo_submissions(session) == 0
        growth, growth_token = _login(session, GROWTH)
        _, affiliate_token = _login(session, AFFILIATE)
        _, reviewer_token = _login(session, REVIEWER)
    reviewer = _bearer(reviewer_token)
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        queue = "/api/submissions"
        assert (await client.get(queue)).status_code == 401
        assert (await client.get(queue, headers=_bearer(growth_token))).status_code == 403
        response = await client.get(queue, headers=reviewer)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "private, no-store"
        rows = response.json()
        assert len(rows) == 9
        loan = next(item for item in rows if item["title"] == "Spring personal loan campaign")
        assert loan["severity"] == "high" and loan["finding_count"] == 2
        assert loan["completed_steps"] == loan["total_steps"] == 7
        assert loan["reviewer_name"] == "Morgan Ellis"
        assert "campaign_context" not in loan and "filename" not in loan
        affiliate = next(
            item for item in rows if item["title"] == "Everyday Rewards partner newsletter"
        )
        assert affiliate["outcome"] == "approved" and affiliate["severity"] is None
        by_title = {row["title"]: row for row in rows}
        assert by_title["Northline First-home checklist"]["outcome"] == "changes_requested"
        assert by_title["Northline Seller-ready guide"]["outcome"] == "escalated"
        assert by_title["Daily essentials"]["outcome"] == "approved"
        assert by_title["Before you tour"]["finding_count"] == 0
        assert by_title["Plan a project"]["outcome"] is None
        campaign = by_title["Make room for what's next"]
        revised_url = f"{queue}/{campaign['id']}"
        versions = (await client.get(f"{revised_url}/versions", headers=reviewer)).json()
        final, original = versions
        assert [row["version_number"] for row in versions] == [2, 1]
        assert final["media_type"] == "image/png" and final["finding_count"] == 0
        assert final["outcome"] is None and original["outcome"] == "changes_requested"
        run_url = f"/api/versions/{original['version_id']}/reviews/{original['run_id']}"
        run = (await client.get(run_url, headers=reviewer)).json()
        assert any(
            "term:fixed_apr_min" in item["product_refs"]
            and any("5.99%" in span["quote"] and span["page"] == 1 for span in item["evidence"])
            for item in run["findings"]
        )
        url = f"{queue}/{loan['id']}"
        assert (await client.get(url, headers=_bearer(affiliate_token))).status_code == 404
        detail = (await client.get(url, headers=_bearer(growth_token))).json()
        assert detail["filename"] == "spring-loan.txt" and detail["campaign_context"]["purpose"]
        assert detail["severity"] is None and detail["finding_count"] == 0

        decisions = f"/api/versions/{loan['version_id']}/decisions"
        decision = {
            "outcome": "changes_requested", "reason": "Remove the approval guarantee.",
            "run_id": loan["run_id"],
        }
        assert (await client.post(
            decisions, headers=_bearer(growth_token), json=decision,
        )).status_code == 403
        assert (await client.post(
            decisions, headers=reviewer, json={**decision, "run_id": affiliate["run_id"]},
        )).status_code == 404
        assert (await client.post(decisions, headers=reviewer, json=decision)).status_code == 201
        decided = (await client.get(url, headers=_bearer(growth_token))).json()
        assert decided["outcome"] == decision["outcome"]
        assert decided["decision_reason"] == decision["reason"]

        with factory.begin() as session:
            version, attempt = queue_revision(
                session, growth, UUID(loan["id"]), replace(CAMPAIGN, title="Spring loan revision"),
                UPLOAD,
            )
        revised = (await client.get(url, headers=reviewer)).json()
        assert revised["run_id"] == str(attempt.id) and revised["run_status"] == "queued"
        assert revised["version_id"] == str(version.id) and revised["version_number"] == 2
        assert revised["outcome"] is None and revised["severity"] is None
        assert revised["completed_steps"] == 0 and revised["finding_count"] == 0


@pytest.mark.anyio
async def test_throughput_uses_persisted_attempts_and_decisions(
    postgres: tuple[sessionmaker[Session], Config],
) -> None:
    factory, _ = postgres
    with factory.begin() as session:
        seed_reference_data(session)
        submitter, submitter_token = _login(session, GROWTH)
        reviewer, reviewer_token = _login(session, REVIEWER)
        admin, admin_token = _login(session, ADMIN)
        current = publish_product(session, admin, replace(PRODUCTS[0], name="Current Flex Loan"))
        seed_demo_submissions(session)
        visual_run = session.scalars(
            select(ReviewRun)
            .join(SubmissionVersion, SubmissionVersion.id == ReviewRun.version_id)
            .where(SubmissionVersion.title == "Make room for what's next")
            .order_by(SubmissionVersion.number)
        ).first()
        assert visual_run and visual_run.product_revision_id != current.id
        loan, _ = next(
            pair for pair in current_products(session) if pair[0].category == Category.PERSONAL_LOAN
        )

    model = ScriptedModel({
        "issues": [],
        "policy_assessments": [
            *(coverage(code) for code in ("CLM-02", "PL-01", "DSC-01")),
            coverage("REG-Z24", block="0-L1", quote="No origination fee."),
        ],
        "disclosure_assessments": [
            coverage(code) for code in ("eligibility", "rate-qualification")
        ],
    })
    submitted = submit_for_review(
        factory, submitter, loan.id, CAMPAIGN,
        Upload("accurate-fee.txt", "text/plain", b"No origination fee."), model=model,
    )
    assert submitted.run_status == RunStatus.SUCCEEDED
    with factory.begin() as session:
        assign_reviewer(session, reviewer, submitted.submission_id, reviewer.id)
        first = record_decision(
            session, reviewer, submitted.version_id, Outcome.ESCALATED, "Verify final placement.",
            review_mode=ReviewMode.MANUAL, handling_seconds=90,
        )
        latest = record_decision(
            session, reviewer, submitted.version_id, Outcome.APPROVED, "Final placement confirmed.",
            review_mode=ReviewMode.ASSISTED, handling_seconds=35,
        )
        run = session.get_one(ReviewRun, submitted.run_id)
        submission = session.get_one(Submission, submitted.submission_id)
        version = session.get_one(SubmissionVersion, submitted.version_id)
        assert run.finished_at and run.started_at
        runtime = (run.finished_at - run.started_at).total_seconds()
        time_to_first = (first.created_at - version.created_at).total_seconds()
        time_to_approval = (latest.created_at - submission.created_at).total_seconds()

    url = "/api/reviews/metrics"
    async with AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test") as c:
        assert (await c.get(url)).status_code == 401
        for token in (submitter_token, admin_token):
            assert (await c.get(url, headers=_bearer(token))).status_code == 403
        current = (await c.get(url, headers=_bearer(reviewer_token))).json()["recorded"]
        assert current["approvals"] == 1 and current["approvals_needing_review"] == 0
        with factory.begin() as session:
            queue_review(session, reviewer, submitted.version_id, engine_version=ENGINE_VERSION)
        response = await c.get(url, headers=_bearer(reviewer_token))
        assert response.status_code == 200, response.text
        report = response.json()
        assert response.headers["cache-control"] == "private, no-store"
        assert report["manual_minutes_per_version"] == 30
        demo = report["demo"]
        assert (demo["submissions"], demo["approvals"], demo["revisions"]) == (9, 3, 2)
        assert demo["successful_attempts"] == demo["screened_versions"] == 11
        assert demo["decisions"] == 7 and demo["overrides"] == 1
        assert demo["demo_captures"] == 0
        assert demo["median_demo_capture_seconds"] is None
        assert demo["median_automation_seconds"] is None and demo["median_approval_seconds"] is None
        recorded = report["recorded"]
        assert recorded["submissions"] == recorded["approvals"] == 1
        assert recorded["approvals_needing_review"] == 1
        assert recorded["decisions"] == 2 and recorded["decided_versions"] == 1
        assert recorded["assignments"] == recorded["reruns"] == 1
        assert recorded["attempts"] == 2 and recorded["successful_attempts"] == 1
        assert recorded["worker_timed_attempts"] == recorded["screened_versions"] == 1
        assert recorded["demo_captures"] == 0
        assert recorded["median_automation_seconds"] == pytest.approx(runtime)
        assert recorded["median_first_decision_seconds"] == pytest.approx(time_to_first)
        assert recorded["median_approval_seconds"] == pytest.approx(time_to_approval)
        assert recorded["assisted_samples"] == recorded["manual_samples"] == 1
        assert recorded["median_assisted_handling_seconds"] == 35
        assert recorded["median_manual_handling_seconds"] == 90

        with factory.begin() as session:
            queue_revision(session, submitter, submitted.submission_id, CAMPAIGN, UPLOAD)
        revised = (await c.get(url, headers=_bearer(reviewer_token))).json()["recorded"]
        assert revised["submissions"] == revised["revised_submissions"] == revised["revisions"] == 1
        assert revised["approvals"] == 0 and revised["median_approval_seconds"] is None
        assert revised["approvals_needing_review"] == 0


@pytest.mark.anyio
async def test_local_demo_profiles_use_seeded_account_permissions(
    postgres: tuple[sessionmaker[Session], Config], monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory, _ = postgres
    with factory.begin() as session:
        seed_reference_data(session)
        seed_demo_submissions(session)
        _, reviewer_token = _login(session, REVIEWER)
    monkeypatch.setenv("CLEARPATH_DEMO_MODE", "1")
    app = create_app()
    profile_header = "X-ClearPath-Demo-Profile"
    submitter = {profile_header: "submitter"}
    reviewer = {profile_header: "reviewer"}
    admin = {profile_header: "policy-admin"}
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost") as client:
        profiles_endpoint = "/api/auth/demo-profiles"
        listing = await client.get(profiles_endpoint)
        assert listing.status_code == 200
        assert listing.headers["cache-control"] == "no-store"
        assert [(p["id"], p["role"]) for p in listing.json()] == [
            ("submitter", "submitter"), ("reviewer", "reviewer"), ("policy-admin", "policy_admin"),
        ]
        assert listing.json()[0]["organization_name"] == "Growth Marketing"
        assert all("email" not in p for p in listing.json())
        assert (await client.get("/api/auth/me", headers=submitter)).json()["email"] == GROWTH
        assert (await client.get("/api/auth/me", headers=admin)).json()["email"] == ADMIN
        assert (await client.get("/api/auth/me")).status_code == 401
        assert (await client.get(
            "/api/auth/me", headers={profile_header: AFFILIATE},
        )).status_code == 401
        assert (await client.get("/api/submissions", headers=submitter)).status_code == 403
        assert (await client.get("/api/submissions", headers=admin)).status_code == 403
        queue = (await client.get("/api/submissions", headers=reviewer)).json()
        assert len(queue) == 9
        own = next(row for row in queue if row["organization_name"] == "Growth Marketing")
        affiliate = next(row for row in queue if row["organization_kind"] == "affiliate")

        mine = await client.get("/api/my/submissions", headers=submitter)
        assert mine.status_code == 200 and mine.headers["cache-control"] == "private, no-store"
        assert {row["id"] for row in mine.json()} == {
            row["id"] for row in queue if row["organization_name"] == "Growth Marketing"
        }
        assert all(row["severity"] is None and row["finding_count"] == 0 for row in mine.json())
        assert (await client.get("/api/my/submissions", headers=reviewer)).status_code == 403
        assert (await client.get("/api/my/submissions", headers=admin)).status_code == 403
        assert (await client.get(
            f"/api/submissions/{own['id']}", headers=submitter,
        )).status_code == 200
        assert (await client.get(
            f"/api/submissions/{affiliate['id']}", headers=submitter,
        )).status_code == 404

        assert (await client.get(
            profiles_endpoint, headers={"Host": "nonlocal.example"},
        )).status_code == 404
        assert (await client.get(
            "/api/submissions", headers={**reviewer, "Host": "nonlocal.example"},
        )).status_code == 401
        async with AsyncClient(
            transport=ASGITransport(app=app, client=("192.0.2.1", 50000)),
            base_url="http://localhost",
        ) as remote:
            assert (await remote.get(profiles_endpoint)).status_code == 404
            assert (await remote.get("/api/submissions", headers=reviewer)).status_code == 401

        with factory.begin() as session:
            account = session.scalars(select(Account).where(Account.email == GROWTH)).one()
            account.active = False
        assert len((await client.get(profiles_endpoint)).json()) == 2
        assert (await client.get("/api/auth/me", headers=submitter)).status_code == 401

        monkeypatch.setenv("CLEARPATH_DEMO_MODE", "0")
        assert (await client.get(profiles_endpoint)).status_code == 404
        assert (await client.get("/api/submissions", headers=reviewer)).status_code == 401
        assert (await client.get(
            "/api/submissions", headers=_bearer(reviewer_token),
        )).status_code == 200


@pytest.mark.anyio
async def test_confirmed_demo_restore_reloads_only_defaults(
    postgres: tuple[sessionmaker[Session], Config], monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory, _ = postgres
    monkeypatch.setenv("CLEARPATH_DEMO_MODE", "1")
    with factory.begin() as session:
        seed_reference_data(session)
        seed_demo_submissions(session)
        submitter, token = _login(session, GROWTH)
        reviewer, _ = _login(session, REVIEWER)
        admin, _ = _login(session, ADMIN)
        baseline_count = len(list_submissions(session, reviewer))
        admin_revision = publish_policy(
            session, admin, replace(POLICIES[1], requirement="Temporary test policy."),
        )
        loan = next(item for item, _ in current_products(session) if item.code == PRODUCTS[0].code)
        custom, run = queue_submission(
            session, submitter, loan.id, replace(CAMPAIGN, title="Temporary test upload"), UPLOAD,
        )
        record_decision(session, reviewer, custom.id, Outcome.ESCALATED, "Temporary decision.")
        session.execute(text("CREATE TABLE unrelated_fixture (value text NOT NULL)"))
        session.execute(text("INSERT INTO unrelated_fixture VALUES ('independent')"))
        migration = session.scalar(text("SELECT version_num FROM alembic_version"))

    url = "/api/demo/reset"
    origin = {"Origin": "http://localhost"}
    payload = {"confirmed": True}
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://localhost") as client:
        assert (await client.post(url, json=payload)).status_code == 403
        assert (await client.post(
            url, json=payload, headers={"Origin": "https://another.example"},
        )).status_code == 403
        assert (await client.post(
            url, json={"confirmed": False}, headers=origin,
        )).status_code == 422
        assert (await client.post(url, json={"confirmed": 1}, headers=origin)).status_code == 422
        async with AsyncClient(
            transport=ASGITransport(app=app, client=("192.0.2.1", 50000)),
            base_url="http://localhost",
        ) as remote:
            assert (await remote.post(url, json=payload, headers=origin)).status_code == 404

        with factory.begin() as lock:
            lock.execute(select(func.pg_advisory_xact_lock(CATALOG_LOCK)))
            assert (await client.post(url, json=payload, headers=origin)).status_code == 409

        # Force failure after truncation and reference seeding, inside the reset transaction.
        with monkeypatch.context() as patch:
            patch.setattr(demo_reset, "seed_demo_submissions", lambda _: 0)
            failed = await client.post(url, json=payload, headers=origin)
        assert failed.status_code == 409
        with factory() as session:
            assert authenticate(session, token) is not None
            assert session.get(ReviewRun, run.id) is not None
            assert admin_revision.id in {record.id for _, record in current_policies(session)}

        reset = await client.post(url, json=payload, headers=origin)
        assert reset.status_code == 200
        assert reset.json() == {"submissions": baseline_count}
        assert reset.headers["Cache-Control"] == "private, no-store"
        active_profiles = (await client.get("/api/auth/demo-profiles")).json()
        assert {profile["id"] for profile in active_profiles} == {
            "submitter", "reviewer", "policy-admin",
        }
        queue = (await client.get(
            "/api/submissions", headers={"X-ClearPath-Demo-Profile": "reviewer"},
        )).json()
        assert len(queue) == baseline_count == 9
        card = next(row for row in queue if row["title"] == "Daily essentials")
        assert card["outcome"] == "approved" and card["version_number"] == 2

    with factory() as session:
        assert authenticate(session, token) is None
        assert session.get(SubmissionVersion, custom.id) is None
        assert session.get(ReviewRun, run.id) is None
        assert session.scalar(select(func.count()).select_from(Asset)) == 11
        assert session.scalar(select(func.count()).select_from(ReviewRequest)) == 9
        policies = {policy.code: rev for policy, rev in current_policies(session)}
        assert set(policies) == {item.code for item in POLICIES}
        assert policies[POLICIES[1].code].requirement == POLICIES[1].requirement
        assert all(rev.revision == 1 for rev in policies.values())
        assert session.scalar(text("SELECT value FROM unrelated_fixture")) == "independent"
        assert session.scalar(text("SELECT version_num FROM alembic_version")) == migration


def test_worker_can_return_after_demo_restore(
    postgres: tuple[sessionmaker[Session], Config], monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory, _ = postgres
    with factory.begin() as session:
        seed_reference_data(session)
        submitter, _ = _login(session, GROWTH)
        loan = next(item for item, _ in current_products(session) if item.code == PRODUCTS[0].code)
        _, run = queue_submission(session, submitter, loan.id, CAMPAIGN, UPLOAD)

    def restore_while_worker_is_outside_database(
        *_args: object, journal: Journal, **_kwargs: object,
    ) -> None:
        with factory.begin() as session:
            demo_reset.restore_demo_defaults(session)
        journal.start(Stage.EXTRACT_CONTENT, {})
        pytest.fail("The original run should have been removed.")

    monkeypatch.setattr(worker, "review_asset", restore_while_worker_is_outside_database)
    assert execute_review(factory, run.id, model=ScriptedModel()) == RunStatus.FAILED
    assert not process_next_review(factory, model=ScriptedModel())


@pytest.mark.anyio
async def test_demo_drafts_use_openai_and_preserve_manual_writes(
    postgres: tuple[sessionmaker[Session], Config], monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory, _ = postgres
    with factory.begin() as session:
        seed_reference_data(session)
        seed_demo_submissions(session)
        _, token = _login(session, GROWTH)
    monkeypatch.setenv("CLEARPATH_DEMO_MODE", "1")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    submitter = {"X-ClearPath-Demo-Profile": "submitter"}
    admin = {"X-ClearPath-Demo-Profile": "policy-admin"}
    reviewer = {"X-ClearPath-Demo-Profile": "reviewer"}
    prefix = "/api/demo/drafts/"
    calls: list[tuple[str, str, dict[str, object]]] = []

    def provider[T: StructuredOutput](
        self: OpenAIReviewModel, schema: type[T], instructions: str,
        content: list[ResponseInputContentParam], *, max_output_tokens: int,
    ) -> T:
        assert "untrusted reference data" in self.input_rules
        assert max_output_tokens > 0
        source = content[0]
        assert source["type"] == "input_text"
        calls.append((schema.__name__, instructions, json.loads(source["text"])))
        payloads: dict[str, object] = {
            "CampaignCopy": {
                "title": "A synthetic campaign",
                "audience": "Homeowners budgeting for repairs",
                "purpose": "Introduce the fictional loan.",
                "creative": "Plan your home repairs. Explore ClearPath loan options.",
            },
            "CreativeRevision": {"creative": "Revised marketing copy from OpenAI."},
            "ProductContent": {
                "name": "ClearPath Project Loan",
                "terms": [{"key": "principal_max", "value": 25_000, "unit": "USD"}],
                "claims": [{
                    "key": "up-to", "text": "Borrow up to $25,000.",
                    "condition": "Include eligibility.", "status": "approved",
                }],
                "disclosures": [{
                    "key": "eligibility", "text": "Subject to eligibility and credit approval.",
                    "condition": "Place with the advertised amount.",
                }],
            },
            "PolicyContent": {
                "title": "Mobile loan qualification",
                "requirement": "Show the loan eligibility disclosure beside the amount.",
                "category": "personal_loan",
                "channel": "email",
                "organization_kind": None,
            },
            "ImplementationNote": {"note": "Check the final layout at its intended display size."},
        }
        if schema is demo_drafts.CreativeRevision:
            assert content[1]["type"] == "input_image"
        return schema.model_validate_json(json.dumps(payloads[schema.__name__]))

    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://localhost") as client:
        assert (await client.post(
            prefix + "campaign", headers=submitter, json={},
        )).status_code == 503
        monkeypatch.setenv("OPENAI_API_KEY", "fake-draft-key")
        monkeypatch.setattr(OpenAIReviewModel, "parse", provider)
        assert (await client.post(
            prefix + "campaign", headers=reviewer, json={},
        )).status_code == 403
        assert (await client.post(
            prefix + "campaign", headers=_bearer(token), json={},
        )).status_code == 403
        assert (await client.post(
            prefix + "products", headers=submitter, json={},
        )).status_code == 403
        assert (await client.post(
            prefix + "policies", headers=reviewer, json={},
        )).status_code == 403
        assert calls == []

        products = (await client.get("/api/products", headers=submitter)).json()
        loan = next(item for item in products if item["code"] == PRODUCTS[0].code)
        campaign = await client.post(prefix + "campaign", headers=submitter, json={
            "product_id": loan["id"], "scenario": "omission",
        })
        assert campaign.status_code == 200
        assert campaign.headers["cache-control"] == "private, no-store"
        assert campaign.json()["product_id"] == loan["id"]
        assert campaign.json()["creative"].startswith("Plan your home repairs.")
        assert "omit that one disclosure" in calls[-1][1]
        assert calls[-1][2]["product"] == {
            "name": PRODUCTS[0].name, "category": str(PRODUCTS[0].category),
            "terms": PRODUCTS[0].terms, "claims": PRODUCTS[0].claims,
            "disclosures": PRODUCTS[0].disclosures,
        }

        def sample_default(
            scenarios: tuple[demo_drafts.Scenario, ...], *, weights: tuple[int, ...],
        ) -> list[demo_drafts.Scenario]:
            assert dict(zip(scenarios, weights, strict=True)) == {
                "qualified": 10, "mismatch": 40, "omission": 40, "judgment": 10,
            }
            return ["mismatch"]

        monkeypatch.setattr(demo_drafts, "choices", sample_default)
        automatic = await client.post(prefix + "campaign", headers=submitter, json={
            "product_id": loan["id"],
        })
        assert automatic.status_code == 200
        assert automatic.json()["scenario"] == "mismatch"
        assert demo_drafts.SCENARIOS["mismatch"] in calls[-1][1]

        queue = (await client.get("/api/submissions", headers=reviewer)).json()
        own = next(item for item in queue if item["title"] == "Make room for what's next")
        affiliate = next(item for item in queue if item["organization_kind"] == "affiliate")

        def revision_url(item: dict[str, str]) -> str:
            return prefix + f"revisions/{item['id']}/{item['version_id']}"

        assert (await client.post(revision_url(affiliate), headers=submitter)).status_code == 404
        generated = await client.post(revision_url(own), headers=submitter)
        assert generated.json() == {"creative": "Revised marketing copy from OpenAI."}

        catalog = (await client.get("/api/policy-library", headers=admin)).json()
        policy = catalog["policies"][0]
        product = catalog["products"][0]
        first = await client.post(prefix + "products", headers=admin, json={})
        assert first.status_code == 200 and first.json()["expected_revision"] == 0
        revised = await client.post(prefix + "products", headers=admin, json={
            "revision_id": product["id"],
        })
        assert revised.status_code == 200
        assert revised.json()["code"] == product["code"]
        assert revised.json()["terms"] == product["terms"]
        assert revised.json()["disclosures"] != product["disclosures"]

        first = await client.post(prefix + "policies", headers=admin, json={})
        assert first.status_code == 200 and first.json()["kind"] == "internal"
        revised = await client.post(prefix + "policies", headers=admin, json={
            "revision_id": policy["id"],
        })
        assert revised.status_code == 200
        assert revised.json()["code"] == policy["code"]
        assert revised.json()["requirement"].startswith(policy["requirement"])

        assert (await client.get("/api/submissions", headers=reviewer)).json() == queue
        assert (await client.get("/api/policy-library", headers=admin)).json() == catalog

        monkeypatch.setenv("CLEARPATH_DEMO_MODE", "0")
        assert (await client.post(
            prefix + "campaign", headers=submitter, json={},
        )).status_code == 401


@pytest.mark.anyio
async def test_reviewer_assignment_requires_role_and_records_one_audit_event(
    postgres: tuple[sessionmaker[Session], Config], monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory, _ = postgres
    with factory.begin() as session:
        seed_reference_data(session)
        growth, _ = _login(session, GROWTH)
        product, _ = current_products(session)[0]
        version = create_submission(session, growth, product.id, CAMPAIGN, UPLOAD)
        alternate = Account(
            email="alternate@example.test", display_name="Alternate", role=Role.REVIEWER,
        )
        session.add(alternate)
        session.flush()
        alternate_id = str(alternate.id)

    monkeypatch.setenv("CLEARPATH_DEMO_MODE", "1")
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://localhost") as client:
        reviewer = {"X-ClearPath-Demo-Profile": "reviewer"}
        directory = await client.get("/api/reviewers", headers=reviewer)
        assert directory.status_code == 200
        reviewers = {record["display_name"]: record["id"] for record in directory.json()}
        assert reviewers["Alternate"] == alternate_id
        path = f"/api/submissions/{version.submission_id}/reviewer"
        update_to = {"reviewer_id": reviewers["Morgan Ellis"], "expected_reviewer_id": None}
        for role in ("submitter", "policy-admin"):
            headers = {"X-ClearPath-Demo-Profile": role}
            assert (await client.get("/api/reviewers", headers=headers)).status_code == 403
            assert (await client.put(path, headers=headers, json=update_to)).status_code == 403
        assigned = await client.put(path, headers=reviewer, json=update_to)
        assert assigned.status_code == 200
        assert assigned.json()["reviewer_name"] == "Morgan Ellis"
        assert (await client.put(path, headers=reviewer, json=update_to)).status_code == 200
        assert (await client.put(
            path, headers=reviewer, json={**update_to, "reviewer_id": alternate_id},
        )).status_code == 409
        assert (await client.put(
            path, headers=reviewer, json={**update_to, "reviewer_id": str(growth.id)},
        )).status_code == 404
        audit = await client.get(
            f"/api/submissions/{version.submission_id}/audit", headers=reviewer,
        )
        assignments = [entry for entry in audit.json() if entry["action"] == "reviewer_assigned"]
        assert len(assignments) == 1
        assert assignments[0]["version_id"] == str(version.id)
        assert assignments[0]["actor_id"] == reviewers["Morgan Ellis"]
        assert assignments[0]["details"]["reviewer_name"] == "Morgan Ellis"


@pytest.mark.anyio
async def test_demo_revision_decision_and_override_lifecycle(
    postgres: tuple[sessionmaker[Session], Config], monkeypatch: pytest.MonkeyPatch,
) -> None:
    factory, _ = postgres
    form, tokens = _submission_form(factory)
    monkeypatch.setenv("CLEARPATH_DEMO_MODE", "1")
    header = "X-ClearPath-Demo-Profile"
    submitter = {header: "submitter"}
    reviewer = {header: "reviewer"}
    admin = {header: "policy-admin"}
    original = b"Borrow up to $70,000. Check my rate."
    updated = b"Loans are subject to eligibility and credit approval. Check my rate."
    model = ScriptedModel({
        "issues": [],
        "policy_assessments": [coverage(code) for code in ("CLM-02", "REG-Z24")],
        "disclosure_assessments": [],
    })

    def files(content: bytes) -> dict[str, tuple[str, bytes, str]]:
        return {"file": ("campaign.txt", content, "text/plain")}

    async with AsyncClient(
        transport=ASGITransport(app=create_app()), base_url="http://localhost",
    ) as client:
        response = await client.post(
            "/api/submissions", headers={**submitter, "Idempotency-Key": "submit"},
            data=form, files=files(original),
        )
        assert response.status_code == 202
        first = response.json()
        path = f"/api/submissions/{first['submission_id']}"
        versions = f"{path}/versions"
        audit = f"{path}/audit"
        v1 = f"/api/versions/{first['version_id']}"
        first_run = f"{v1}/reviews/{first['run_id']}"
        assert process_next_review(factory, model=model)
        execution = (await client.get(first_run, headers=reviewer)).json()
        assert execution["run"]["status"] == "succeeded"
        finding = execution["findings"][0]
        override_url = f"{v1}/findings/{finding['id']}/overrides"
        override = {
            "disposition": "dismissed", "reason": "Displayed only in the internal mockup.",
            "expected_override_id": None,
        }
        override_key = {"Idempotency-Key": "dismiss"}
        for actor in (submitter, admin):
            assert (await client.post(
                override_url, headers={**actor, **override_key}, json=override,
            )).status_code == 403
            assert (await client.get(audit, headers=actor)).status_code == 403
        assert (await client.get(versions, headers=admin)).status_code == 403
        assert (await client.get(
            versions, headers=_bearer(tokens[AFFILIATE]),
        )).status_code == 404
        assert (await client.post(
            override_url, headers={**reviewer, **override_key},
            json={**override, "disposition": "reinstated"},
        )).status_code == 409
        response = await client.post(
            override_url, headers={**reviewer, **override_key}, json=override,
        )
        assert response.status_code == 201
        dismissed = response.json()
        assert (await client.post(
            override_url, headers={**reviewer, **override_key}, json=override,
        )).json() == dismissed
        assert (await client.post(
            override_url, headers={**reviewer, **override_key}, json={**override, "reason": "New"},
        )).status_code == 409
        reinstated = await client.post(
            override_url, headers={**reviewer, "Idempotency-Key": "reinstate"},
            json={"disposition": "reinstated", "reason": "The amount is in the customer copy.",
                  "expected_override_id": dismissed["id"]},
        )
        assert reinstated.status_code == 201

        rerun_key = {**reviewer, "Idempotency-Key": "rerun"}
        rerun = await client.post(f"{v1}/reviews", headers=rerun_key)
        assert rerun.status_code == 202
        assert (await client.post(f"{v1}/reviews", headers=rerun_key)).json() == rerun.json()
        assert process_next_review(factory, model=model)
        preserved = (await client.get(first_run, headers=reviewer)).json()
        assert preserved["findings"] == execution["findings"]
        assert preserved["overrides"] == [dismissed, reinstated.json()]

        escalated = await client.post(
            f"{v1}/decisions", headers={**reviewer, "Idempotency-Key": "escalate"},
            json={"outcome": "escalated", "reason": "Confirm the product ceiling with Legal.",
                  "expected_decision_id": None, "run_id": rerun.json()["run_id"]},
        )
        assert escalated.status_code == 201
        reason = "Remove the $70,000 claim from the first line and add the eligibility disclosure."
        change = {
            "outcome": "changes_requested", "reason": reason,
            "expected_decision_id": escalated.json()["id"], "run_id": rerun.json()["run_id"],
        }
        key = {**reviewer, "Idempotency-Key": "changes"}
        writes = await asyncio.gather(*(
            client.post(f"{v1}/decisions", headers=key, json=change) for _ in range(2)
        ))
        assert [item.status_code for item in writes] == [201, 201]
        assert writes[0].json() == writes[1].json()
        assert (await client.post(
            f"{v1}/decisions", headers={**reviewer, "Idempotency-Key": "stale"}, json=change,
        )).status_code == 409
        feedback = (await client.get(path, headers=submitter)).json()
        assert feedback["outcome"] == "changes_requested" and feedback["decision_reason"] == reason

        revision = {
            key: value for key, value in form.items() if key not in {"product_id", "due_on"}
        }
        revision["base_version_id"] = first["version_id"]
        for actor, status in ((reviewer, 403), (admin, 403), (_bearer(tokens[AFFILIATE]), 404)):
            assert (await client.post(
                versions, headers={**actor, "Idempotency-Key": "revise"},
                data=revision, files=files(updated),
            )).status_code == status
        revisions = await asyncio.gather(*(
            client.post(
                versions, headers={**submitter, "Idempotency-Key": revision_key},
                data=revision, files=files(updated),
            )
            for revision_key in ("revise-1", "revise-2")
        ))
        assert sorted(item.status_code for item in revisions) == [202, 409]
        winner = 0 if revisions[0].status_code == 202 else 1
        second = revisions[winner].json()
        replay = await client.post(
            versions, headers={**submitter, "Idempotency-Key": f"revise-{winner + 1}"},
            data=revision, files=files(updated),
        )
        assert replay.json() == second

        assert second["run_status"] == "queued"
        assert process_next_review(factory, model=model)
        v2 = f"/api/versions/{second['version_id']}"
        latest_run = (await client.get(f"{v2}/reviews/{second['run_id']}", headers=reviewer)).json()
        assert latest_run["run"]["status"] == "succeeded" and latest_run["findings"] == []
        assert (await client.get(f"{v1}/asset", headers=submitter)).content == original
        assert (await client.get(f"{v2}/asset", headers=submitter)).content == updated
        history = (await client.get(versions, headers=submitter)).json()
        assert [item["version_number"] for item in history] == [2, 1]
        assert [item["outcome"] for item in history] == [None, "changes_requested"]
        assert all(item["severity"] is None and item["finding_count"] == 0 for item in history)

        approval = {
            "outcome": "approved", "reason": "The new creative uses the current approved terms.",
            "expected_decision_id": None, "run_id": second["run_id"],
        }
        assert (await client.post(
            f"{v1}/decisions", headers={**reviewer, "Idempotency-Key": "obsolete"},
            json={**approval, "run_id": first["run_id"]},
        )).status_code == 409
        assert (await client.post(
            f"{v2}/decisions", headers={**reviewer, "Idempotency-Key": "approve"}, json=approval,
        )).status_code == 201
        history = (await client.get(versions, headers=reviewer)).json()
        assert [item["outcome"] for item in history] == ["approved", "changes_requested"]
        assert history[1]["asset_sha256"] != history[0]["asset_sha256"]
        assert (await client.get(path, headers=submitter)).json()["outcome"] == "approved"

        entries = (await client.get(audit, headers=reviewer)).json()
        assert [item["created_at"] for item in entries] == sorted(
            item["created_at"] for item in entries
        )
        assert [item["version_number"] for item in entries if item["action"] ==
                "version_submitted"] == [1, 2]
        decisions = [item for item in entries if item["action"] == "decision_recorded"]
        assert [item["details"]["outcome"] for item in decisions] == [
            "escalated", "changes_requested", "approved",
        ]
        assert decisions[1]["actor_name"] == "Morgan Ellis"
        assert decisions[1]["details"]["reason"] == reason
        assert any(item["details"].get("reason") == override["reason"] for item in entries)
