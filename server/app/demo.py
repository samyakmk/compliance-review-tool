"""Opt-in fictional campaigns and offline replay of their review histories."""

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Literal
from uuid import UUID

from openai.types.responses import ResponseInputContentParam
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, StateConflict
from app.catalog import ReferenceCatalog, current_products
from app.data import (
    Campaign,
    Upload,
    assign_reviewer,
    create_submission,
    revise_submission,
    submission_overview,
)
from app.engine.advertising import CARD_ADVERTISING, LOAN_ADVERTISING, MORTGAGE_ADVERTISING
from app.engine.context import Assessment, ContextReview, DisclosureLink, Proposal, Quote
from app.engine.extract import VisualTranscript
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
from app.models import (
    Account,
    Asset,
    AuditAction,
    AuditEvent,
    Channel,
    Decision,
    Disposition,
    Finding,
    FindingOverride,
    JsonObject,
    Organization,
    Outcome,
    Policy,
    PolicyRevision,
    Product,
    ProductRevision,
    ReviewRequest,
    ReviewRun,
    RunStatus,
    Stage,
    Submission,
    SubmissionVersion,
)
from app.review_requests import request_digest
from app.reviews import (
    override_finding,
    queue_initial_review,
    queue_review,
    record_decision,
    start_review,
    start_step,
)
from app.seed import POLICIES, PRODUCTS, matches_seed_policy, matches_seed_product

logger = logging.getLogger(__name__)

ASSETS = Path(__file__).with_name("demo_assets")
MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".pdf": "application/pdf"}
SEED_ENGINE = f"{ENGINE_VERSION}-seed"
LEGACY_SEED_ENGINES = frozenset(f"clearpath-review-v{edition}-seed" for edition in (1, 2, 3))
LEGACY_SELLER_DISMISSAL = (
    "The copy never states how long the estimate lasts. "
    "The estimate-validity disclosure applies when duration is discussed."
)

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
                    disclosure=DisclosureLink(key="eligibility", aspect="wording"),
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
                    disclosure=DisclosureLink(key="rate-qualification", aspect="wording"),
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
                assessment(
                    LOAN_ADVERTISING, "satisfied", rate_claim,
                    "The advertised starting rate is available and identified as an APR. "
                    "No additional closed-end trigger term appears.",
                ),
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
                assessment(
                    MORTGAGE_ADVERTISING, "satisfied", prequal_claim,
                    "The supplied hero describes a possibility and makes no promise of approval.",
                ),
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
                assessment("CLM-02"), assessment("DSC-01"), assessment(CARD_ADVERTISING),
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
                "then add the exclusions and terms URL in visible copy. Remove the $0 annual "
                "fee claim or include the additional credit terms required by Regulation Z.",
            ),
            DemoVersion(
                "daily-essentials-approved.png", Outcome.APPROVED,
                "Confirmed the 2% rate, eligible-purchase wording, all four exclusions, and "
                "visible fictional rewards terms URL. The final mockup omits the annual fee claim. "
                "Verify the clickable destination in the rendered placement before publication.",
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


class AuditedAsset(BaseModel):
    sha256: str
    transcript: VisualTranscript
    review: ContextReview


@dataclass
class ExampleModel:
    result: ContextReview
    transcript: VisualTranscript | None = None
    name: str = "Audited fictional demo"

    def parse[T: StructuredOutput](
        self, schema: type[T], instructions: str,
        content: list[ResponseInputContentParam], *, max_output_tokens: int,
    ) -> T:
        if schema is VisualTranscript and self.transcript is not None:
            return schema.model_validate(self.transcript.model_dump())
        if schema is ContextReview:
            return schema.model_validate(self.result.model_dump())
        raise ValueError(f"No audited demo data for {schema.__name__}.")


def audited_policy_revisions(session: Session) -> dict[str, int]:
    expected = {policy.code: policy for policy in POLICIES}
    revisions: dict[str, int] = {}
    rows = session.execute(
        select(Policy.code, PolicyRevision).join(PolicyRevision)
        .where(Policy.code.in_(expected))
        .order_by(PolicyRevision.revision.desc())
    )
    for code, revision in rows:
        if code not in revisions and matches_seed_policy(revision, expected[code]):
            revisions[code] = revision.revision
    return revisions


@dataclass
class SeedJournal:
    session: Session
    run_id: UUID
    finding_ids: list[str] = field(default_factory=list)

    def start(self, stage: Stage, inputs: JsonObject) -> None:
        start_step(self.session, self.run_id, stage, inputs)

    def finish(self, stage: Stage, record: StepRecord) -> None:
        persist_stage(self.session, self.run_id, stage, record, self.finding_ids)


def demo_inputs(example: Example, creative: DemoVersion) -> tuple[Upload, ExampleModel]:
    if example.result is not None:
        return Upload(
            creative.filename, "text/plain", ("\n".join(example.lines) + "\n").encode(),
        ), ExampleModel(example.result)
    path = ASSETS / creative.filename
    content = path.read_bytes()
    audited = AuditedAsset.model_validate_json(path.with_suffix(path.suffix + ".json").read_bytes())
    if audited.sha256 != sha256(content).hexdigest():
        raise StateConflict(f"The audited demo transcript does not match {path.name}.")
    return Upload(path.name, MEDIA_TYPES[path.suffix], content), ExampleModel(
        audited.review, audited.transcript,
    )


def finish_demo_run(
    session: Session, reviewer: Principal, run: ReviewRun, scope: Scope,
    upload: Upload, model: ExampleModel, creative: DemoVersion,
    *, record_outcome: bool,
) -> None:
    revision = session.get_one(ProductRevision, run.product_revision_id)
    product = session.get_one(Product, run.product_id)
    catalog = Catalog(
        str(revision.id), product.category, revision.name, revision.terms, revision.claims,
        revision.disclosures, run.policies,
    )
    start_review(session, run.id)
    result = review_asset(
        AssetSource(upload.filename, upload.media_type, upload.content),
        catalog, scope, model, journal=SeedJournal(session, run.id),
    )
    for policy_code, reason in creative.dismissals:
        finding_id = session.scalars(select(Finding.id).where(
            Finding.run_id == run.id, Finding.policy_code == policy_code,
        )).one()
        override_finding(
            session, reviewer, run.version_id, finding_id, Disposition.DISMISSED, reason,
        )
    if record_outcome and creative.outcome is not None:
        if creative.outcome == Outcome.APPROVED and (
            result.findings or result.summary["assessment"] != "no_issues_detected"
        ):
            raise StateConflict(f"The audited example {creative.filename} no longer clears review.")
        if creative.outcome == Outcome.APPROVED:
            version = session.get_one(SubmissionVersion, run.version_id)
            row = submission_overview(session, reviewer, version.submission_id)[0]
            if row["catalog_stale"]:
                logger.info("Leaving audited example %s pending under the current catalog.",
                            creative.filename)
                return
        record_decision(
            session, reviewer, run.version_id, creative.outcome, creative.reason, run_id=run.id,
        )


def legacy_demo_versions(
    session: Session,
    receipt: ReviewRequest,
    reviewer: Principal,
    creatives: tuple[DemoVersion, ...],
) -> tuple[SubmissionVersion, ...]:
    """Only refresh unmodified seed rows. Keep the original versions and attempts as history."""
    first_run = session.get_one(ReviewRun, receipt.run_id)
    if first_run.engine_version not in LEGACY_SEED_ENGINES:
        return ()
    first_version = session.get_one(SubmissionVersion, first_run.version_id)
    submission = session.get_one(Submission, first_version.submission_id, with_for_update=True)
    versions = tuple(session.scalars(
        select(SubmissionVersion)
        .where(SubmissionVersion.submission_id == submission.id)
        .order_by(SubmissionVersion.number)
        .with_for_update()
    ))
    if len(versions) != len(creatives):
        return ()
    for version, creative in zip(versions, creatives, strict=True):
        asset = session.get_one(Asset, version.asset_id)
        if asset.filename != creative.filename:
            return ()
        runs = list(session.scalars(select(ReviewRun).where(ReviewRun.version_id == version.id)))
        if len(runs) != 1 or runs[0].engine_version != first_run.engine_version:
            return ()
        if runs[0].status != RunStatus.SUCCEEDED:
            return ()
        if session.scalar(select(AuditEvent.id).where(
            AuditEvent.version_id == version.id, AuditEvent.action == AuditAction.REVIEW_ADJUSTED,
        ).limit(1)) is not None:
            return ()
        decisions = list(session.scalars(
            select(Decision).where(Decision.version_id == version.id)
        ))
        expected = Outcome.APPROVED if creative.filename == "daily-essentials-v2.png" else (
            creative.outcome
        )
        if [(item.outcome, item.reviewer_id, item.run_id) for item in decisions] != (
            [(expected, reviewer.id, runs[0].id)] if expected is not None else []
        ):
            return ()
        overrides = list(session.scalars(
            select(FindingOverride).where(FindingOverride.version_id == version.id)
        ))
        seeded_reasons = {reason for _, reason in creative.dismissals}
        if creative.filename == "seller-ready.jpg":
            seeded_reasons.add(LEGACY_SELLER_DISMISSAL)
        if len(overrides) != len(creative.dismissals) or any(
            item.reviewer_id != reviewer.id or item.run_id != runs[0].id
            or item.reason not in seeded_reasons for item in overrides
        ):
            return ()
    return versions


def seed_demo_submissions(session: Session) -> int:
    """Seed fresh demos and refresh untouched legacy samples under the catalog lock."""
    products = {product.code: product for product, _ in current_products(session)}
    product_definitions = {product.code: product for product in PRODUCTS}

    def account(name: str) -> Principal:
        row = session.scalars(
            select(Account).where(Account.email == f"{name}@clearpath.example")
        ).one()
        if not row.active:
            raise StateConflict(f"The seed account {row.email} is disabled.")
        return Principal(row.id, row.email, row.display_name, row.role, row.organization_id)

    reviewer = account("reviewer")
    policy_revisions = audited_policy_revisions(session)
    processed = 0
    for example in EXAMPLES:
        actor = account(example.email)
        key = f"clearpath-demo-audited-{example.key}"
        if session.get(ReviewRequest, (actor.id, key)) is not None:
            continue
        product = products[example.product]
        candidates = session.scalars(
            select(ProductRevision).where(ProductRevision.product_id == product.id)
            .order_by(ProductRevision.revision.desc())
        )
        audited_product = next((
            revision for revision in candidates
            if matches_seed_product(revision, product_definitions[example.product])
        ), None)
        if actor.organization_id is None:
            raise StateConflict("The example submitter must belong to an organization.")
        organization = session.get_one(Organization, actor.organization_id)
        scope = Scope(example.channel, organization.kind)
        required_policies = {
            policy.code for policy in POLICIES
            if policy.category in (None, product.category)
            and policy.channel in (None, scope.channel)
            and policy.organization_kind in (None, scope.organization_kind)
        }
        if audited_product is None or not required_policies <= policy_revisions.keys():
            logger.warning(
                "Skipping demo %s because an audited catalog edition is missing.", example.key,
            )
            continue
        reference = ReferenceCatalog(audited_product.revision, policy_revisions)
        campaign = Campaign(
            example.title, example.channel, example.audience, {"purpose": example.purpose},
        )
        creatives = example.versions or (DemoVersion(
            f"{example.key}.txt",
            Outcome.APPROVED if example.approved else None,
            "Approved the submitted newsletter copy, rewards qualifications, and affiliate "
            "disclosure. Verify the final email layout and clickable terms link before sending.",
        ),)
        receipt = session.get(ReviewRequest, (actor.id, f"clearpath-demo-v1-{example.key}"))
        current = None
        versions: tuple[SubmissionVersion, ...] = ()
        batches: list[tuple[SubmissionVersion | None, DemoVersion]]
        if receipt is not None:
            existing_creatives = creatives
            if example.key == "daily-essentials":
                existing_creatives = (creatives[0], DemoVersion(
                    "daily-essentials-v2.png", Outcome.CHANGES_REQUESTED,
                    "The rewards wording is corrected. Remove the $0 annual fee claim "
                    "or add the applicable Regulation Z disclosures.",
                ))
            versions = legacy_demo_versions(session, receipt, reviewer, existing_creatives)
            if not versions:
                continue
            batches = [
                (version, creative)
                for version, creative in zip(versions, existing_creatives, strict=True)
            ]
            if example.key == "daily-essentials":
                batches.append((None, creatives[-1]))
        else:
            batches = [(None, creative) for creative in creatives]
        inputs = [demo_inputs(example, creative) for _, creative in batches]
        if any(
            existing is not None
            and session.get_one(Asset, existing.asset_id).sha256
            != sha256(upload.content).hexdigest()
            for (existing, _), (upload, _) in zip(batches, inputs, strict=True)
        ):
            logger.warning("Skipping demo %s because an older asset differs.", example.key)
            continue
        for index, ((existing, creative), (upload, model)) in enumerate(
            zip(batches, inputs, strict=True)
        ):
            if existing is not None:
                current = existing
                run = queue_review(
                    session, reviewer, current.id, engine_version=SEED_ENGINE,
                    reference=reference,
                )
            else:
                if current is None:
                    current = create_submission(
                        session, actor, product.id, campaign, upload,
                        due_on=date.today() + timedelta(days=example.days_until_due),
                    )
                    if example.assigned:
                        assign_reviewer(session, reviewer, current.submission_id, reviewer.id)
                else:
                    current = revise_submission(
                        session, actor, current.submission_id, campaign, upload,
                        base_version_id=current.id,
                    )
                run = queue_initial_review(
                    session, actor, current.id, engine_version=SEED_ENGINE,
                    reference=reference,
                )
            if index == 0:
                session.add(ReviewRequest(
                    actor_id=actor.id, key=key, run_id=run.id,
                    request_digest=request_digest({"example": key}, upload),
                ))
            record_outcome = existing is None or existing.id == versions[-1].id
            finish_demo_run(
                session, reviewer, run, scope, upload, model, creative,
                record_outcome=record_outcome,
            )
        processed += 1
    return processed
