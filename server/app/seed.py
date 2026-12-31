"""Idempotent fictional ClearPath reference data and local credential issuance."""

import argparse
from dataclasses import dataclass, replace

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import MissingRecord, Principal, StateConflict, rotate_token
from app.catalog import (
    CATALOG_LOCK,
    PolicyPublication,
    ProductPublication,
    current_policies,
    current_products,
    publish_policy,
    publish_product,
)
from app.db import database_url, session_factory
from app.engine.advertising import (
    AFFILIATE_REQUIREMENT,
    APPROVAL_REQUIREMENT,
    APR_RANGE_REQUIREMENT,
    CARD_ADVERTISING,
    CARD_REQUIREMENT,
    CARD_REWARDS_REQUIREMENT,
    CREDIT_INQUIRY_REQUIREMENT,
    DISCLOSURE_CONDITIONS,
    LEGACY_APR_RANGE_REQUIREMENT,
    LEGACY_PREQUALIFICATION_REQUIREMENT,
    LOAN_ADVERTISING,
    LOAN_REQUIREMENT,
    LOAN_TERMS_REQUIREMENT,
    MORTGAGE_ADVERTISING,
    MORTGAGE_REQUIREMENT,
    PREQUALIFICATION_REQUIREMENT,
)
from app.models import (
    Account,
    Category,
    Channel,
    Organization,
    OrganizationKind,
    PolicyKind,
    PolicyRevision,
    ProductRevision,
    Role,
)

PRODUCTS = (
    ProductPublication(
        code="flex-personal-loan",
        category=Category.PERSONAL_LOAN,
        name="ClearPath Flex Personal Loan",
        terms={
            "principal_min": {"value": 2_000, "unit": "USD"},
            "principal_max": {"value": 35_000, "unit": "USD"},
            "fixed_apr_min": {"value": 699, "unit": "basis_points"},
            "fixed_apr_max": {"value": 2_499, "unit": "basis_points"},
            "repayment_options": {"value": [24, 36, 48, 60], "unit": "months"},
            "origination_fee": {"value": 0, "unit": "USD"},
            "prepayment_penalty": {"value": 0, "unit": "USD"},
        },
        claims={
            "guaranteed-approval": {
                "text": "Guaranteed approval.",
                "condition": "Do not use. Loans depend on eligibility and credit review.",
                "status": "restricted",
            },
            "borrow-up-to": {
                "text": "Borrow up to $35,000.",
                "condition": "Pair with the loan eligibility disclosure.",
            },
            "fixed-apr-from": {
                "text": "Fixed APRs from 6.99%.",
                "condition": ("Pair with the full fixed APR range and rate qualification."),
            },
            "no-origination-fee": {
                "text": "No origination fee.",
                "condition": "Describe the named fee only.",
            },
        },
        disclosures={
            "rate-qualification": {
                "text": "Fixed APRs range from 6.99% to 24.99%. Your APR depends on "
                "creditworthiness, loan amount and repayment term.",
                "condition": DISCLOSURE_CONDITIONS["rate-qualification"],
            },
            "eligibility": {
                "text": "Loans are subject to eligibility and credit approval.",
                "condition": DISCLOSURE_CONDITIONS["eligibility"],
            },
        },
    ),
    ProductPublication(
        code="everyday-rewards-card",
        category=Category.CREDIT_CARD,
        name="ClearPath Everyday Rewards Card",
        terms={
            "purchase_apr_min": {"value": 1_749, "unit": "basis_points"},
            "purchase_apr_max": {"value": 2_749, "unit": "basis_points"},
            "purchase_apr_type": {"value": "variable", "unit": "rate_type"},
            "cash_back": {"value": 200, "unit": "basis_points"},
            "annual_fee": {"value": 0, "unit": "USD"},
            "rewards_exclusions": {
                "value": ["balance transfers", "cash advances", "fees", "returned purchases"],
                "unit": "transactions",
            },
        },
        claims={
            "universal-rewards": {
                "text": "Earn cash back on every purchase, with no exceptions.",
                "condition": "Do not use. Rewards apply only to eligible purchases.",
                "status": "restricted",
            },
            "cash-back": {
                "text": "Earn 2% cash back on eligible purchases.",
                "condition": "Include the rewards qualification and a link to the approved terms.",
            },
            "no-annual-fee": {
                "text": "$0 annual fee.",
                "condition": "Describe the annual fee only. Include the applicable credit "
                "disclosures triggered by the claim under REG-Z16.",
            },
        },
        disclosures={
            "purchase-apr": {
                "text": "Variable purchase APR of 17.49% to 27.49%, based on creditworthiness. "
                "The APR may change with the prime rate.",
                "condition": DISCLOSURE_CONDITIONS["purchase-apr"],
            },
            "rewards-qualification": {
                "text": "Rewards apply to eligible purchases. Balance transfers, cash advances, "
                "fees and returned purchases are excluded. See the rewards terms.",
                "condition": DISCLOSURE_CONDITIONS["rewards-qualification"],
            },
        },
    ),
    ProductPublication(
        code="homebuyer-prequalification",
        category=Category.MORTGAGE_PREQUALIFICATION,
        name="ClearPath Homebuyer Prequalification",
        terms={
            "estimate_validity": {"value": 60, "unit": "days"},
            "credit_inquiry": {"value": "soft_with_permission", "unit": "inquiry_type"},
            "rate_lock": {"value": False, "unit": "included"},
            "eligible_purpose": {"value": "purchase of a primary residence", "unit": "purpose"},
        },
        claims={
            "guaranteed-rate-lock": {
                "text": "Prequalifying locks in your mortgage rate.",
                "condition": "Do not use. Prequalification does not lock a rate.",
                "status": "restricted",
            },
            "estimate": {
                "text": "Get an estimate of how much you may qualify to borrow.",
                "condition": "Include the prequalification disclosure near the primary action.",
            },
            "soft-inquiry": {
                "text": "Prequalifying uses a soft credit check with your permission.",
                "condition": "Apply the claim to prequalification only. A later application "
                "may require a hard credit inquiry.",
            },
        },
        disclosures={
            "prequalification": {
                "text": "Prequalification is an estimate and does not guarantee loan approval "
                "or lock a rate. Final terms depend on a full application and underwriting.",
                "condition": DISCLOSURE_CONDITIONS["prequalification"],
            },
            "estimate-validity": {
                "text": "Estimates are valid for up to 60 days if your information stays current.",
                "condition": DISCLOSURE_CONDITIONS["estimate-validity"],
            },
        },
    ),
)

LEGACY_POLICIES = (
    PolicyPublication(
        "CLM-02",
        "Approval and eligibility claims",
        PolicyKind.REGULATORY,
        APPROVAL_REQUIREMENT,
        "Fictional U.S. consumer-finance advertising rule, ClearPath simulation §1",
    ),
    PolicyPublication(
        "DSC-01",
        "Numerical APR claims",
        PolicyKind.REGULATORY,
        LEGACY_APR_RANGE_REQUIREMENT,
        "Fictional U.S. consumer-credit disclosure rule, ClearPath simulation §2",
    ),
    PolicyPublication(
        "PL-01",
        "Personal loan amounts and terms",
        PolicyKind.INTERNAL,
        LOAN_TERMS_REQUIREMENT,
        "Fictional ClearPath Personal Lending Copy Standard §1",
        category=Category.PERSONAL_LOAN,
    ),
    PolicyPublication(
        "CLM-03",
        "Credit card rewards",
        PolicyKind.INTERNAL,
        CARD_REWARDS_REQUIREMENT,
        "Fictional ClearPath Card Rewards Standard §1",
        category=Category.CREDIT_CARD,
    ),
    PolicyPublication(
        "MQ-01",
        "Mortgage prequalification",
        PolicyKind.REGULATORY,
        LEGACY_PREQUALIFICATION_REQUIREMENT,
        "Fictional U.S. mortgage advertising rule, ClearPath simulation §3",
        category=Category.MORTGAGE_PREQUALIFICATION,
    ),
    PolicyPublication(
        "MQ-02",
        "Credit inquiry claims",
        PolicyKind.INTERNAL,
        CREDIT_INQUIRY_REQUIREMENT,
        "Fictional ClearPath Homebuyer Copy Standard §2",
        category=Category.MORTGAGE_PREQUALIFICATION,
    ),
    PolicyPublication(
        "AFF-01",
        "Affiliate relationship disclosure",
        PolicyKind.INTERNAL,
        AFFILIATE_REQUIREMENT,
        "Fictional ClearPath Affiliate Agreement §4",
        organization_kind=OrganizationKind.AFFILIATE,
    ),
    PolicyPublication(
        "SOC-01",
        "Paid social disclosure placement",
        PolicyKind.INTERNAL,
        "Place required qualifications in the visible creative or caption before truncation.",
        "Fictional ClearPath Social Copy Standard §2",
        channel=Channel.PAID_SOCIAL,
    ),
)

_POLICY_CORRECTIONS = {
    "CLM-02": (
        "Approval and eligibility claims", PolicyKind.INTERNAL,
        APPROVAL_REQUIREMENT,
        "Fictional ClearPath Eligibility and Approval Claims Standard",
    ),
    "DSC-01": (
        "Advertised APR range and qualification", PolicyKind.INTERNAL, APR_RANGE_REQUIREMENT,
        "Fictional ClearPath Rate Advertising Standard",
    ),
    "MQ-01": (
        "Prequalification estimate disclosure", PolicyKind.INTERNAL, PREQUALIFICATION_REQUIREMENT,
        "Fictional ClearPath Homebuyer Copy Standard §1",
    ),
}

_LEGACY_CARD = replace(PRODUCTS[1], claims={
    **PRODUCTS[1].claims,
    "no-annual-fee": {"text": "$0 annual fee.", "condition": "Describe the annual fee only."},
})

POLICIES = (
    *(
        PolicyPublication(
            policy.code, *_POLICY_CORRECTIONS[policy.code],
            category=policy.category, channel=policy.channel,
            organization_kind=policy.organization_kind,
        ) if policy.code in _POLICY_CORRECTIONS else policy
        for policy in LEGACY_POLICIES
    ),
    PolicyPublication(
        LOAN_ADVERTISING, "Closed-end loan advertising · 12 CFR 1026.24(a)–(e)",
        PolicyKind.REGULATORY, LOAN_REQUIREMENT,
        "https://www.govinfo.gov/content/pkg/CFR-2026-title12-vol9/xhtml/"
        "CFR-2026-title12-vol9-sec1026-24.html",
        category=Category.PERSONAL_LOAN,
    ),
    PolicyPublication(
        CARD_ADVERTISING, "Credit card advertising · 12 CFR 1026.16(a)–(c), (g)",
        PolicyKind.REGULATORY, CARD_REQUIREMENT,
        "https://www.govinfo.gov/content/pkg/CFR-2026-title12-vol9/xhtml/"
        "CFR-2026-title12-vol9-sec1026-16.html",
        category=Category.CREDIT_CARD,
    ),
    PolicyPublication(
        MORTGAGE_ADVERTISING, "Mortgage advertising representations · 12 CFR 1014.3",
        PolicyKind.REGULATORY, MORTGAGE_REQUIREMENT,
        "https://www.govinfo.gov/content/pkg/CFR-2026-title12-vol8/xhtml/"
        "CFR-2026-title12-vol8-sec1014-3.html",
        category=Category.MORTGAGE_PREQUALIFICATION,
    ),
)

ORGANIZATIONS = (
    ("growth-marketing", "Growth Marketing", OrganizationKind.INTERNAL_TEAM),
    ("lifecycle-marketing", "Lifecycle Marketing", OrganizationKind.INTERNAL_TEAM),
    ("northline-affiliate", "Northline Media", OrganizationKind.AFFILIATE),
)
ACCOUNTS = (
    ("growth@clearpath.example", "Jamie Chen", Role.SUBMITTER, "growth-marketing"),
    ("lifecycle@clearpath.example", "Taylor Brooks", Role.SUBMITTER, "lifecycle-marketing"),
    ("affiliate@clearpath.example", "Devin Park", Role.SUBMITTER, "northline-affiliate"),
    ("reviewer@clearpath.example", "Morgan Ellis", Role.REVIEWER, None),
    ("policy@clearpath.example", "Alex Rivera", Role.POLICY_ADMIN, None),
)


@dataclass(frozen=True)
class SeedResult:
    product_revisions: int
    policy_revisions: int


def seed_reference_data(session: Session) -> SeedResult:
    session.execute(select(func.pg_advisory_xact_lock(CATALOG_LOCK)))
    organizations: dict[str, Organization] = {}
    for slug, name, kind in ORGANIZATIONS:
        organization = session.scalar(select(Organization).where(Organization.slug == slug))
        if organization is None:
            organization = Organization(slug=slug, name=name, kind=kind)
            session.add(organization)
            session.flush()
        if organization.kind != kind:
            raise StateConflict(f"Seed organization {slug} has a different type.")
        organizations[slug] = organization

    for email, name, role, membership in ACCOUNTS:
        organization_id = organizations[membership].id if membership is not None else None
        account = session.scalar(select(Account).where(Account.email == email))
        if account is None:
            account = Account(
                email=email,
                display_name=name,
                role=role,
                organization_id=organization_id,
            )
            session.add(account)
        elif account.role != role or account.organization_id != organization_id:
            raise StateConflict(f"Seed account {email} has a different role or organization.")

    admin = session.scalars(
        select(Account).where(Account.email == "policy@clearpath.example")
    ).one()
    if not admin.active:
        raise StateConflict("The seed policy administrator is disabled.")
    actor = Principal(admin.id, admin.email, admin.display_name, admin.role, admin.organization_id)
    published_products = {product.code: revision for product, revision in current_products(session)}
    published_policies = {policy.code: revision for policy, revision in current_policies(session)}
    legacy = {
        policy.code: policy for policy in LEGACY_POLICIES if policy.code in _POLICY_CORRECTIONS
    }
    products_created = 0
    policies_created = 0
    for product in PRODUCTS:
        published_product = published_products.get(product.code)
        if published_product is None or matches_legacy_product(published_product, product):
            publish_product(session, actor, product)
            products_created += 1
    for policy in POLICIES:
        published = published_policies.get(policy.code)
        previous = legacy.get(policy.code)
        if published is None or (previous is not None and matches_seed_policy(published, previous)):
            publish_policy(session, actor, policy)
            policies_created += 1
    return SeedResult(products_created, policies_created)


def matches_legacy_product(revision: ProductRevision, product: ProductPublication) -> bool:
    prior_edition = _LEGACY_CARD if product.code == _LEGACY_CARD.code else product
    first_edition = replace(prior_edition, claims={
        key: claim for key, claim in prior_edition.claims.items()
        if claim.get("status") != "restricted"
    })
    return matches_seed_product(revision, first_edition) or (
        prior_edition is _LEGACY_CARD and matches_seed_product(revision, prior_edition)
    )


def matches_seed_product(revision: ProductRevision, product: ProductPublication) -> bool:
    return (revision.name, revision.terms, revision.claims, revision.disclosures) == (
        product.name, product.terms, product.claims, product.disclosures,
    )


def matches_seed_policy(revision: PolicyRevision, policy: PolicyPublication) -> bool:
    return (
        revision.title, revision.kind, revision.requirement, revision.source,
        revision.category, revision.channel, revision.organization_kind, revision.active,
    ) == (
        policy.title, policy.kind, policy.requirement, policy.source, policy.category,
        policy.channel, policy.organization_kind, policy.active,
    )


def main() -> None:
    from app.demo import seed_demo_submissions

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    seed_command = commands.add_parser("seed", help="Insert fictional catalog and accounts.")
    seed_command.add_argument("--demo", action="store_true", help="Also seed example reviews.")
    token_command = commands.add_parser("token", help="Rotate an active account's bearer token.")
    token_command.add_argument("email")
    args = parser.parse_args()

    try:
        factory = session_factory(database_url())
        if args.command == "seed":
            with factory.begin() as session:
                result = seed_reference_data(session)
                demos = seed_demo_submissions(session) if args.demo else 0
            print(
                f"Published {result.product_revisions} product and "
                f"{result.policy_revisions} policy revisions."
            )
            if args.demo:
                print(f"Seeded or refreshed {demos} example submissions.")
        else:
            with factory.begin() as session:
                token = rotate_token(session, args.email)
            print(token)
    except (MissingRecord, StateConflict) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
