"""Catalog publication and point-in-time selection for reviews."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Select, func, or_, select, true
from sqlalchemy.orm import Session, aliased, load_only

from app.auth import MissingRecord, Principal, StateConflict, require_role
from app.data import audit
from app.models import (
    ApprovedCopy,
    ApprovedTerm,
    AuditAction,
    Category,
    Channel,
    MarketingClaim,
    OrganizationKind,
    Policy,
    PolicyKind,
    PolicyRevision,
    PolicySnapshot,
    Product,
    ProductRevision,
    Role,
)

# Serialize publications, including creation of a new catalog code and idempotent seeding.
CATALOG_LOCK = 293414088188


@dataclass(frozen=True)
class ProductPublication:
    code: str
    category: Category
    name: str
    terms: dict[str, ApprovedTerm]
    claims: dict[str, MarketingClaim]
    disclosures: dict[str, ApprovedCopy]


@dataclass(frozen=True)
class PolicyPublication:
    code: str
    title: str
    kind: PolicyKind
    requirement: str
    source: str
    category: Category | None = None
    channel: Channel | None = None
    organization_kind: OrganizationKind | None = None
    active: bool = True


def _latest_product_revisions() -> Select[tuple[ProductRevision]]:
    return (
        select(ProductRevision)
        .distinct(ProductRevision.product_id)
        .order_by(
            ProductRevision.product_id,
            ProductRevision.revision.desc(),
        )
    )


def _latest_policy_revisions() -> Select[tuple[PolicyRevision]]:
    return (
        select(PolicyRevision)
        .distinct(PolicyRevision.policy_id)
        .order_by(
            PolicyRevision.policy_id,
            PolicyRevision.revision.desc(),
        )
    )


def current_products(session: Session) -> list[tuple[Product, ProductRevision]]:
    revision = aliased(ProductRevision, _latest_product_revisions().subquery())
    return [
        (product, approved)
        for product, approved in session.execute(
            select(Product, revision)
            .join(revision, Product.id == revision.product_id)
            .order_by(Product.code),
        )
    ]


def current_policies(session: Session) -> list[tuple[Policy, PolicyRevision]]:
    revision = aliased(PolicyRevision, _latest_policy_revisions().subquery())
    return [
        (policy, approved)
        for policy, approved in session.execute(
            select(Policy, revision)
            .join(revision, Policy.id == revision.policy_id)
            .order_by(Policy.code),
        )
    ]


def publish_product(
    session: Session,
    actor: Principal,
    publication: ProductPublication,
    *,
    expected_revision: int | None = None,
) -> ProductRevision:
    require_role(actor, Role.POLICY_ADMIN)
    session.execute(select(func.pg_advisory_xact_lock(CATALOG_LOCK)))
    product = session.scalar(select(Product).where(Product.code == publication.code))
    if product is None:
        _check_revision(None, expected_revision)
        product = Product(code=publication.code, category=publication.category)
        session.add(product)
        session.flush()
    if product.category != publication.category:
        raise StateConflict("A product's category is fixed by its catalog code.")

    previous = session.scalar(
        select(func.max(ProductRevision.revision)).where(
            ProductRevision.product_id == product.id,
        )
    )
    _check_revision(previous, expected_revision)
    revision = ProductRevision(
        product_id=product.id,
        revision=(previous or 0) + 1,
        name=publication.name,
        terms=publication.terms,
        claims=publication.claims,
        disclosures=publication.disclosures,
        published_by_id=actor.id,
    )
    session.add(revision)
    session.flush()
    audit(
        session,
        AuditAction.PRODUCT_PUBLISHED,
        {
            "code": product.code,
            "revision": revision.revision,
            "revision_id": str(revision.id),
        },
        actor_id=actor.id,
    )
    return revision


def publish_policy(
    session: Session,
    actor: Principal,
    publication: PolicyPublication,
    *,
    expected_revision: int | None = None,
) -> PolicyRevision:
    require_role(actor, Role.POLICY_ADMIN)
    session.execute(select(func.pg_advisory_xact_lock(CATALOG_LOCK)))
    policy = session.scalar(select(Policy).where(Policy.code == publication.code))
    if policy is None:
        _check_revision(None, expected_revision)
        policy = Policy(code=publication.code)
        session.add(policy)
        session.flush()
    previous = session.scalar(
        select(func.max(PolicyRevision.revision)).where(
            PolicyRevision.policy_id == policy.id,
        )
    )
    _check_revision(previous, expected_revision)
    revision = PolicyRevision(
        policy_id=policy.id,
        revision=(previous or 0) + 1,
        title=publication.title,
        kind=publication.kind,
        requirement=publication.requirement,
        source=publication.source,
        category=publication.category,
        channel=publication.channel,
        organization_kind=publication.organization_kind,
        active=publication.active,
        published_by_id=actor.id,
    )
    session.add(revision)
    session.flush()
    audit(
        session,
        AuditAction.POLICY_PUBLISHED,
        {
            "code": policy.code,
            "revision": revision.revision,
            "revision_id": str(revision.id),
        },
        actor_id=actor.id,
    )
    return revision


def _check_revision(previous: int | None, expected: int | None) -> None:
    if expected is not None and expected != (previous or 0):
        raise StateConflict("The catalog entry changed. Open its latest revision to continue.")


def product_history(
    session: Session, revision_id: UUID,
) -> tuple[Product, ProductRevision, list[ProductRevision]]:
    row = session.execute(
        select(Product, ProductRevision)
        .join(ProductRevision)
        .where(ProductRevision.id == revision_id),
    ).one_or_none()
    if row is None:
        raise MissingRecord("Product revision not found.")
    product, revision = row
    history = session.scalars(
        select(ProductRevision)
        .options(load_only(
            ProductRevision.id, ProductRevision.revision, ProductRevision.created_at,
        ))
        .where(ProductRevision.product_id == product.id)
        .order_by(ProductRevision.revision.desc()),
    ).all()
    return product, revision, list(history)


def policy_history(
    session: Session, revision_id: UUID,
) -> tuple[Policy, PolicyRevision, list[PolicyRevision]]:
    row = session.execute(
        select(Policy, PolicyRevision)
        .join(PolicyRevision)
        .where(PolicyRevision.id == revision_id),
    ).one_or_none()
    if row is None:
        raise MissingRecord("Policy revision not found.")
    policy, revision = row
    history = session.scalars(
        select(PolicyRevision)
        .options(load_only(PolicyRevision.id, PolicyRevision.revision, PolicyRevision.created_at))
        .where(PolicyRevision.policy_id == policy.id)
        .order_by(PolicyRevision.revision.desc()),
    ).all()
    return policy, revision, list(history)


def retire_policy(
    session: Session, actor: Principal, code: str, *, expected_revision: int,
) -> PolicyRevision:
    require_role(actor, Role.POLICY_ADMIN)
    session.execute(select(func.pg_advisory_xact_lock(CATALOG_LOCK)))
    previous = session.scalar(
        select(PolicyRevision)
        .join(Policy)
        .where(Policy.code == code)
        .order_by(PolicyRevision.revision.desc())
        .limit(1),
    )
    if previous is None:
        raise MissingRecord("Policy not found.")
    _check_revision(previous.revision, expected_revision)
    if not previous.active:
        raise StateConflict("This policy is already retired.")
    return publish_policy(session, actor, PolicyPublication(
        code=code,
        title=previous.title,
        kind=previous.kind,
        requirement=previous.requirement,
        source=previous.source,
        category=previous.category,
        channel=previous.channel,
        organization_kind=previous.organization_kind,
        active=False,
    ), expected_revision=expected_revision)


def review_catalog(
    session: Session,
    product: Product,
    channel: Channel,
    organization_kind: OrganizationKind,
    *,
    reference_policy_codes: tuple[str, ...] | None = None,
) -> tuple[ProductRevision, dict[str, PolicySnapshot]]:
    # Both catalog selections use one PostgreSQL statement snapshot. Demo replay can
    # select the original published product and the policy codes used by its evaluation.
    policy_revisions = _latest_policy_revisions()
    if reference_policy_codes is not None:
        policy_revisions = select(PolicyRevision).where(PolicyRevision.revision == 1)
    revision = aliased(PolicyRevision, policy_revisions.subquery())
    approved_product = select(ProductRevision.id).where(ProductRevision.product_id == product.id)
    if reference_policy_codes is not None:
        approved_product = approved_product.where(ProductRevision.revision == 1)
    applicable = (
        select(revision, Policy.code.label("policy_code"))
        .join(
            Policy,
            Policy.id == revision.policy_id,
        )
        .where(
            revision.active.is_(True),
            or_(revision.category.is_(None), revision.category == product.category),
            or_(revision.channel.is_(None), revision.channel == channel),
            or_(
                revision.organization_kind.is_(None),
                revision.organization_kind == organization_kind,
            ),
        )
    )
    if reference_policy_codes is not None:
        applicable = applicable.where(Policy.code.in_(reference_policy_codes))
    applicable_rows = applicable.subquery()
    policy = aliased(PolicyRevision, applicable_rows)
    product_revision_id = (
        approved_product
        .order_by(ProductRevision.revision.desc())
        .limit(1)
        .correlate(None)
        .scalar_subquery()
    )
    rows = session.execute(
        select(ProductRevision, policy, applicable_rows.c.policy_code)
        .select_from(ProductRevision)
        .outerjoin(applicable_rows, true())
        .where(ProductRevision.id == product_revision_id)
        .order_by(applicable_rows.c.policy_code),
    ).all()
    if not rows:
        raise MissingRecord("No approved product revision exists.")
    return rows[0][0], {
        code: PolicySnapshot(
            revision=rule.revision,
            revision_id=str(rule.id),
            title=rule.title,
            kind=rule.kind,
            requirement=rule.requirement,
            source=rule.source,
            category=rule.category,
            channel=rule.channel,
            organization_kind=rule.organization_kind,
        )
        for _, rule, code in rows
        if rule is not None
    }
