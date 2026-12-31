"""Opt-in fictional campaigns and offline replay of their review histories."""

from dataclasses import asdict, dataclass, field, replace
from datetime import date, timedelta
from hashlib import sha256
from json import dumps
from pathlib import Path
from typing import Literal
from uuid import UUID

from openai.types.responses import ResponseInputContentParam
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, StateConflict
from app.catalog import current_products
from app.data import Campaign, Upload, assign_reviewer, create_submission, revise_submission
from app.engine.context import Assessment, ContextReview, Proposal, Quote
from app.engine.pipeline import review_asset
from app.engine.types import (
    ENGINE_VERSION,
    AssetSource,
    Catalog,
    ReviewModel,
    Scope,
    StepRecord,
    StructuredOutput,
)
from app.engine.worker import persist_stage
from app.models import (
    Account,
    Channel,
    Disposition,
    Finding,
    JsonObject,
    Organization,
    Outcome,
    ProductRevision,
    ReviewRequest,
    Stage,
)
from app.review_requests import request_digest
from app.reviews import (
    override_finding,
    queue_initial_review,
    record_decision,
    start_review,
    start_step,
)

ASSETS = Path(__file__).with_name("demo_assets")
MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".pdf": "application/pdf"}
SEED_ENGINE = f"{ENGINE_VERSION}-seed"



@dataclass(frozen=True)
class DemoVersion:
    filename: str
    outcome: Outcome | None = None
    reason: str = ""
    dismissals: tuple[tuple[str, str], ...] = ()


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
    lines: tuple[str, ...] = ()
    result: ContextReview | None = None
    assigned: bool = False
    approved: bool = False
    versions: tuple[DemoVersion, ...] = ()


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
    Example(
        "make-room", "growth", "flex-personal-loan", "Make room for what's next",
        Channel.EMAIL, "Existing customers eligible to check their rate",
        "Spring customer email linking to the ClearPath rate-check page.", 2,
        assigned=True,
        versions=(
            DemoVersion(
                "make-room-v1.png", Outcome.CHANGES_REQUESTED,
                "Use the $35,000 maximum and 6.99% starting fixed APR. Place the full "
                "APR range and qualifying factors directly beneath the rate.",
            ),
            DemoVersion("make-room-v2.png"),
        ),
    ),
    Example(
        "daily-essentials", "growth", "everyday-rewards-card", "Daily essentials",
        Channel.PAID_SOCIAL, "U.S. adults shopping for a rewards card",
        "Square paid-social creative promoting the Everyday Rewards Card.", 4,
        assigned=True,
        versions=(
            DemoVersion(
                "daily-essentials-v1.png", Outcome.CHANGES_REQUESTED,
                "Change 3% to 2% on eligible purchases. Remove the universal claim, "
                "then add the exclusions and the rewards terms URL in visible copy.",
            ),
            DemoVersion(
                "daily-essentials-v2.png", Outcome.APPROVED,
                "Verified the 2% rate, eligible-purchase wording, all four exclusions, "
                "terms URL, and the accurate $0 annual fee claim.",
            ),
        ),
    ),
    Example(
        "plan-a-project", "growth", "flex-personal-loan", "Plan a project",
        Channel.PRINT, "Customers planning home improvements",
        "Single-page branch flyer introducing the Flex Personal Loan.", 6,
        assigned=True,
        versions=(DemoVersion("plan-a-project.pdf"),),
    ),
    Example(
        "first-home-checklist", "affiliate", "homebuyer-prequalification",
        "Northline First-home checklist", Channel.LANDING_PAGE, "First-time homebuyers",
        "Sponsored article with an embedded ClearPath prequalification invitation.", 3,
        assigned=True,
        versions=(DemoVersion(
            "first-home-checklist.pdf", Outcome.CHANGES_REQUESTED,
            "Identify Northline's paid relationship before or beside the first CTA. Put the "
            "estimate, no guarantee, no rate lock, and underwriting copy beside that CTA.",
        ),),
    ),
    Example(
        "seller-ready", "affiliate", "homebuyer-prequalification",
        "Northline Seller-ready guide", Channel.LANDING_PAGE, "Buyers preparing an offer",
        "Sponsored landing-page mockup for Northline's homebuyer guide.", 1,
        assigned=True,
        versions=(DemoVersion(
            "seller-ready.jpg", Outcome.ESCALATED,
            "Ask mortgage compliance whether “proof you’re ready to buy” suggests verified "
            "financing to sellers despite the estimate disclaimer. Obtain the mobile rendering "
            "before clearing the placement.",
            dismissals=(
                (
                    "AFF-01", "The paid partnership label is readable before the first CTA in "
                    "the submitted mockup. Mobile rendering is addressed in the escalation.",
                ),
                (
                    "MQ-01", "The copy never states how long the estimate lasts. "
                    "The estimate-validity disclosure applies when duration is discussed.",
                ),
            ),
        ),),
    ),
    Example(
        "before-you-tour", "lifecycle", "homebuyer-prequalification", "Before you tour",
        Channel.LANDING_PAGE, "Customers preparing for their first home tour",
        "Full-page export explaining prequalification and credit inquiry scope.", 8,
        assigned=True,
        versions=(DemoVersion(
            "before-you-tour.pdf", Outcome.APPROVED,
            "Confirmed the conditional 60-day estimate, consent for the prequalification "
            "soft inquiry, possible hard inquiry at application, and no rate lock promise.",
        ),),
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


def catalog_fingerprint(catalog: Catalog) -> str:
    # Database IDs and identical republications can differ between installations.
    snapshot = asdict(catalog)
    del snapshot["revision_id"]
    for policy in snapshot["policies"].values():
        del policy["revision_id"]
        del policy["revision"]
    return sha256(dumps(snapshot, sort_keys=True).encode()).hexdigest()


class ReviewRecording(BaseModel):
    catalog_sha256: str
    model: str
    elapsed_seconds: float = Field(gt=0, allow_inf_nan=False)
    responses: dict[str, JsonObject]


class AssetRecordings(BaseModel):
    sha256: str
    policy_codes: tuple[str, ...]
    captures: list[ReviewRecording]


@dataclass
class RecordedModel:
    name: str
    responses: dict[str, JsonObject]

    def parse[T: StructuredOutput](
        self, schema: type[T], instructions: str,
        content: list[ResponseInputContentParam], *, max_output_tokens: int,
    ) -> T:
        return schema.model_validate(self.responses[schema.__name__])


@dataclass
class SeedJournal:
    session: Session
    run_id: UUID
    capture_seconds: float | None = None
    finding_ids: list[str] = field(default_factory=list)

    def start(self, stage: Stage, inputs: JsonObject) -> None:
        start_step(self.session, self.run_id, stage, inputs)

    def finish(self, stage: Stage, record: StepRecord) -> None:
        if stage == Stage.SUMMARIZE and self.capture_seconds is not None:
            record = replace(
                record, result={**record.result, "demo_capture_seconds": self.capture_seconds},
            )
        persist_stage(self.session, self.run_id, stage, record, self.finding_ids)


def seed_demo_submissions(session: Session) -> int:
    """Called after reference seeding while its transaction lock is held."""
    products = {product.code: product for product, _ in current_products(session)}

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
        product = products[example.product]
        if actor.organization_id is None:
            raise StateConflict("The example submitter must belong to an organization.")
        organization = session.get_one(Organization, actor.organization_id)
        campaign = Campaign(
            example.title, example.channel, example.audience, {"purpose": example.purpose},
        )
        version = None
        versions = example.versions or (DemoVersion(
            f"{example.key}.txt",
            Outcome.APPROVED if example.approved else None,
            "Reviewed the newsletter placement, rewards qualifications, and affiliate disclosure.",
        ),)
        for creative in versions:
            recordings = None
            if example.result is not None:
                upload = Upload(
                    creative.filename, "text/plain", ("\n".join(example.lines) + "\n").encode(),
                )
            else:
                path = ASSETS / creative.filename
                upload = Upload(path.name, MEDIA_TYPES[path.suffix], path.read_bytes())
                recordings = AssetRecordings.model_validate_json(
                    path.with_suffix(path.suffix + ".json").read_bytes()
                )

            first_version = version is None
            if version is None:
                version = create_submission(
                    session, actor, product.id, campaign, upload,
                    due_on=date.today() + timedelta(days=example.days_until_due),
                )
                if example.assigned:
                    assign_reviewer(session, reviewer, version.submission_id, reviewer.id)
            else:
                version = revise_submission(
                    session, actor, version.submission_id, campaign, upload,
                    base_version_id=version.id,
                )
            run = queue_initial_review(
                session, actor, version.id, engine_version=SEED_ENGINE,
                reference_policy_codes=recordings.policy_codes if recordings else None,
            )
            if first_version:
                session.add(ReviewRequest(
                    actor_id=actor.id, key=key, run_id=run.id,
                    request_digest=request_digest({"example": key}, upload),
                ))
            revision = session.get_one(ProductRevision, run.product_revision_id)
            catalog = Catalog(
                str(revision.id), product.category, revision.name, revision.terms, revision.claims,
                revision.disclosures, run.policies,
            )
            capture_seconds = None
            model: ReviewModel
            if recordings is None:
                assert example.result is not None
                model = ExampleModel(example.result)
            else:
                fingerprint = catalog_fingerprint(catalog)
                capture = next(
                    (item for item in recordings.captures if item.catalog_sha256 == fingerprint),
                    None,
                )
                if capture is None or recordings.sha256 != sha256(upload.content).hexdigest():
                    raise StateConflict(
                        f"The demo recording for {creative.filename} does not match the asset "
                        "or the original published fictional catalog."
                    )
                model = RecordedModel(
                    f"OpenAI {capture.model} (recorded demo response)", capture.responses,
                )
                capture_seconds = capture.elapsed_seconds
            start_review(session, run.id)
            review_asset(
                AssetSource(upload.filename, upload.media_type, upload.content),
                catalog, Scope(example.channel, organization.kind), model,
                journal=SeedJournal(session, run.id, capture_seconds),
            )
            for policy_code, reason in creative.dismissals:
                finding_id = session.scalars(select(Finding.id).where(
                    Finding.run_id == run.id, Finding.policy_code == policy_code,
                )).one_or_none()
                if finding_id is not None:
                    override_finding(
                        session, reviewer, version.id, finding_id, Disposition.DISMISSED, reason,
                    )
                    break
            if creative.outcome is not None:
                record_decision(
                    session, reviewer, version.id, creative.outcome, creative.reason, run_id=run.id,
                )
        created += 1
    return created
