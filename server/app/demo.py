"""Synthetic, opt-in review data. The model fixtures are only used for these assets."""

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from openai.types.responses import ResponseInputContentParam
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, StateConflict
from app.catalog import current_products
from app.data import Campaign, Upload, assign_reviewer, create_submission
from app.engine.context import Assessment, ContextReview, Proposal, Quote
from app.engine.pipeline import review_asset
from app.engine.types import (
    ENGINE_VERSION,
    AssetSource,
    Catalog,
    Scope,
    StepRecord,
    StructuredOutput,
)
from app.engine.worker import persist_stage
from app.models import Account, Channel, JsonObject, Organization, Outcome, ReviewRequest, Stage
from app.review_requests import request_digest
from app.reviews import queue_initial_review, record_decision, start_review, start_step


@dataclass(frozen=True)
class Example:
    key: str
    email: str
    product: str
    title: str
    channel: Channel
    audience: str
    purpose: str
    days_until_due: int
    lines: tuple[str, ...]
    result: ContextReview
    assigned: bool = False
    approved: bool = False


def assessment(
    key: str,
    status: Literal["satisfied", "issue", "not_triggered", "uncertain"] = "not_triggered",
    evidence: Quote | None = None,
    explanation: str = "Assessed the submitted creative against the captured requirements.",
) -> Assessment:
    return Assessment(
        key=key, status=status, explanation=explanation, evidence=[evidence] if evidence else [],
    )


approval_claim = Quote(block_id="0-L2", quote="You're guaranteed approval in minutes.")
rate_claim = Quote(block_id="0-L3", quote="Fixed APRs from 6.99%.")
prequal_claim = Quote(block_id="0-L2", quote="See what you may qualify for before you apply.")
rewards_claim = Quote(block_id="0-L2", quote="Earn 2% cash back on eligible purchases.")
rewards_disclosure = Quote(
    block_id="0-L3",
    quote="Balance transfers, cash advances, fees and returned purchases are excluded.",
)
affiliate_disclosure = Quote(block_id="0-L1", quote="Paid partnership with ClearPath.")

EXAMPLES = (
    Example(
        "spring-loan", "growth", "flex-personal-loan",
        "Spring personal loan campaign", Channel.EMAIL, "Existing ClearPath customers",
        "Drive visits to the rate-check page from the spring newsletter.", 2,
        ("Make room for what's next.", approval_claim.quote,
         rate_claim.quote, "Check my rate"),
        ContextReview(
            issues=[
                Proposal(
                    category="misleading_claim", severity="high",
                    title="Unsupported approval guarantee",
                    policy_code="CLM-02", product_refs=["disclosure:eligibility"],
                    evidence=[approval_claim],
                    explanation="The email promises approval even though eligibility and credit "
                    "approval are required.",
                    correction="Remove the guarantee and add “Loans are subject to eligibility "
                    "and credit approval.”",
                    uncertainty=None,
                ),
                Proposal(
                    category="disclosure", severity="high", title="APR qualification missing",
                    policy_code="DSC-01", product_refs=["disclosure:rate-qualification"],
                    evidence=[rate_claim],
                    explanation="The creative names a starting APR with no full range or criteria.",
                    correction="Show the approved 6.99% to 24.99% fixed APR range and qualifying "
                    "factors next to the offer.",
                    uncertainty=None,
                ),
            ],
            policy_assessments=[
                assessment("CLM-02", "issue", approval_claim),
                assessment("DSC-01", "issue", rate_claim),
                assessment("PL-01"),
            ],
            disclosure_assessments=[
                assessment("eligibility", "issue", approval_claim),
                assessment("rate-qualification", "issue", rate_claim),
            ],
        ),
        assigned=True,
    ),
    Example(
        "first-home", "lifecycle", "homebuyer-prequalification",
        "First-home prequalification landing page", Channel.LANDING_PAGE, "First-time homebuyers",
        "Use this hero copy in a landing page that introduces prequalification.", 5,
        ("Take the first step home.", prequal_claim.quote,
         "Get prequalified", "See important details below."),
        ContextReview(
            issues=[
                Proposal(
                    category="presentation", severity="medium",
                    title="Prequalification disclosure unverified",
                    policy_code="MQ-01", product_refs=["disclosure:prequalification"],
                    evidence=[prequal_claim],
                    explanation="The hero invites customers to prequalify. It refers to details "
                    "below the hero, but the rest of the page was not included.",
                    correction="Place the approved disclosure beside the invitation and attach "
                    "the full rendered page for verification.",
                    uncertainty="Placement and copy below the hero could not be checked.",
                ),
            ],
            policy_assessments=[
                assessment("CLM-02"), assessment("DSC-01"), assessment("MQ-02"),
                assessment("MQ-01", "uncertain", prequal_claim, "The rest of the page is missing."),
            ],
            disclosure_assessments=[
                assessment("estimate-validity"),
                assessment(
                    "prequalification", "uncertain", prequal_claim, "Only the hero is supplied.",
                ),
            ],
        ),
    ),
    Example(
        "rewards-newsletter", "affiliate", "everyday-rewards-card",
        "Everyday Rewards partner newsletter", Channel.EMAIL, "Northline Media subscribers",
        "Introduce the rewards card in a paid partner newsletter placement.", 9,
        (affiliate_disclosure.quote, rewards_claim.quote,
         "Rewards apply to eligible purchases. " + rewards_disclosure.quote,
         "See the rewards terms: https://clearpath.example/rewards-terms",
         "Explore the Everyday Rewards Card"),
        ContextReview(
            issues=[],
            policy_assessments=[
                assessment("CLM-02"), assessment("DSC-01"),
                assessment("CLM-03", "satisfied", rewards_disclosure),
                assessment("AFF-01", "satisfied", affiliate_disclosure),
            ],
            disclosure_assessments=[
                assessment("purchase-apr"),
                assessment("rewards-qualification", "satisfied", rewards_disclosure),
            ],
        ),
        assigned=True, approved=True,
    ),
)


@dataclass
class ExampleModel:
    result: ContextReview
    name: str = "seeded-example"

    def parse[T: StructuredOutput](
        self, schema: type[T], instructions: str,
        content: list[ResponseInputContentParam], *, max_output_tokens: int,
    ) -> T:
        return schema.model_validate(self.result.model_dump())


@dataclass
class SeedJournal:
    session: Session
    run_id: UUID
    finding_ids: list[str] = field(default_factory=list)

    def start(self, stage: Stage, inputs: JsonObject) -> None:
        start_step(self.session, self.run_id, stage, inputs)

    def finish(self, stage: Stage, record: StepRecord) -> None:
        persist_stage(self.session, self.run_id, stage, record, self.finding_ids)


def seed_demo_submissions(session: Session) -> int:
    """Called after reference seeding while its transaction lock is held."""
    products = {
        product.code: (product, revision) for product, revision in current_products(session)
    }

    def account(name: str) -> Principal:
        row = session.scalars(
            select(Account).where(Account.email == f"{name}@clearpath.example")
        ).one()
        if not row.active:
            raise StateConflict(f"The seed account {row.email} is disabled.")
        return Principal(row.id, row.email, row.display_name, row.role, row.organization_id)

    reviewer = account("reviewer")
    created = 0
    for example in EXAMPLES:
        actor = account(example.email)
        key = f"clearpath-demo-v1-{example.key}"
        if session.get(ReviewRequest, (actor.id, key)) is not None:
            continue
        product, revision = products[example.product]
        if actor.organization_id is None:
            raise StateConflict("The example submitter must belong to an organization.")
        organization = session.get_one(Organization, actor.organization_id)
        campaign = Campaign(
            example.title, example.channel, example.audience, {"purpose": example.purpose},
        )
        upload = Upload(
            f"{example.key}.txt", "text/plain", ("\n".join(example.lines) + "\n").encode(),
        )

        version = create_submission(
            session, actor, product.id, campaign, upload,
            due_on=date.today() + timedelta(days=example.days_until_due),
        )
        if example.assigned:
            assign_reviewer(session, reviewer, version.submission_id, reviewer.id)
        run = queue_initial_review(
            session, actor, version.id, engine_version=f"{ENGINE_VERSION}-seed",
        )
        session.add(ReviewRequest(
            actor_id=actor.id, key=key, run_id=run.id,
            request_digest=request_digest({"example": key}, upload),
        ))
        start_review(session, run.id)
        review_asset(
            AssetSource(upload.filename, upload.media_type, upload.content),
            Catalog(
                str(revision.id), product.category, revision.name, revision.terms, revision.claims,
                revision.disclosures, run.policies,
            ),
            Scope(example.channel, organization.kind),
            ExampleModel(example.result),
            journal=SeedJournal(session, run.id),
        )
        if example.approved:
            record_decision(
                session, reviewer, run.version_id, Outcome.APPROVED,
                "Reviewed the newsletter placement, rewards qualifications, "
                "and affiliate disclosure.",
                run_id=run.id,
            )
        created += 1
    return created
