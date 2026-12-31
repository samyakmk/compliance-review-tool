"""Integration tests against an isolated PostgreSQL schema per test."""

import os
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
from review_examples import asset as review_asset_fixture
from sqlalchemy import create_engine, delete, func, inspect, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from test_review_engine import ScriptedModel, coverage, proposal

from app.auth import (
    AccessDenied,
    MissingRecord,
    Principal,
    StateConflict,
    authenticate,
    rotate_token,
)
from app.catalog import current_policies, current_products, publish_policy, publish_product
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
from app.engine.types import ENGINE_VERSION
from app.engine.worker import execute_review, revise_for_review, submit_for_review
from app.main import create_app
from app.models import (
    Account,
    Asset,
    AuditAction,
    AuditEvent,
    Category,
    Channel,
    Decision,
    Disposition,
    Evidence,
    Outcome,
    ReviewRun,
    Role,
    RunStatus,
    Severity,
    Stage,
    StepStatus,
    SubmissionVersion,
)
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
from app.seed import POLICIES, PRODUCTS, SeedResult, seed_reference_data

GROWTH = "growth@clearpath.example"
AFFILIATE = "affiliate@clearpath.example"
REVIEWER = "reviewer@clearpath.example"
ADMIN = "policy@clearpath.example"
CAMPAIGN = Campaign("Spring personal loan campaign", Channel.EMAIL, "U.S. adults")
UPLOAD = Upload("spring-loan.txt", "text/plain", b"Guaranteed approval. Fixed APRs from 6.99%.")
EVIDENCE: Evidence = {"quote": "Guaranteed approval.", "locator": "line 1"}


@pytest.fixture
def postgres(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[sessionmaker[Session], Config]]:
    configured_url = os.environ.get("CLEARPATH_TEST_DATABASE_URL")
    if not configured_url:
        pytest.skip("Set CLEARPATH_TEST_DATABASE_URL to run the PostgreSQL integration tests.")
    url = make_url(configured_url).set(drivername="postgresql+psycopg")
    schema = f"clearpath_test_{uuid4().hex}"
    admin_engine = create_engine(url, hide_parameters=True)
    scoped_url = url.update_query_dict({"options": f"-csearch_path={schema}"})
    engine = create_engine(scoped_url, hide_parameters=True)
    monkeypatch.setenv("DATABASE_URL", scoped_url.render_as_string(hide_password=False))
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    try:
        with admin_engine.begin() as conn:
            conn.execute(text(f"CREATE SCHEMA {schema}"))
        command.upgrade(config, "0001_baseline")
        command.upgrade(config, "head")
        yield sessionmaker(engine, expire_on_commit=False), config
    finally:
        engine.dispose()
        with admin_engine.begin() as conn:
            conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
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
        assert seed_reference_data(session) == SeedResult(3, 8)
        assert seed_reference_data(session) == SeedResult(0, 0)
        products = {product.category: revision for product, revision in current_products(session)}
        assert set(products) == set(Category)
        assert all(
            r.revision == 1 and r.terms and r.claims and r.disclosures for r in products.values()
        )
        assert products[Category.PERSONAL_LOAN].terms["fixed_apr_min"]["value"] == 699
        assert products[Category.CREDIT_CARD].terms["cash_back"]["value"] == 200
        assert products[Category.MORTGAGE_PREQUALIFICATION].terms["rate_lock"]["value"] is False
        assert len(current_policies(session)) == 8
        assert session.scalar(select(func.count()).select_from(Account)) == 5

    command.downgrade(config, "0001_baseline")
    with factory() as session:
        assert inspect(session.connection()).get_table_names() == ["alembic_version"]
    command.upgrade(config, "head")
    command.check(config)
    with factory.begin() as session:
        assert seed_reference_data(session) == SeedResult(3, 8)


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
        assert set(run.policies) == {"CLM-02", "DSC-01", "PL-01"}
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
            finish_step(session, run.id, stage, {"done": True}, [EVIDENCE])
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
        assert set(review.policies) == {"CLM-02", "DSC-01", "CLM-03", "SOC-01", "AFF-01"}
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
