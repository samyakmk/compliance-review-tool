"""Catalog publication and point-in-time selection for reviews."""

from dataclasses import dataclass

from sqlalchemy import Select, func, or_, select, true
from sqlalchemy.orm import Session, aliased

from app.auth import MissingRecord, Principal, StateConflict, require_role
from app.data import audit
from app.models import (
    ApprovedCopy,
    ApprovedTerm,
    AuditAction,
    Category,
    Channel,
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
    claims: dict[str, ApprovedCopy]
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
) -> ProductRevision:
    require_role(actor, Role.POLICY_ADMIN)
    session.execute(select(func.pg_advisory_xact_lock(CATALOG_LOCK)))
    product = session.scalar(select(Product).where(Product.code == publication.code))
    if product is None:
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
) -> PolicyRevision:
    require_role(actor, Role.POLICY_ADMIN)
    session.execute(select(func.pg_advisory_xact_lock(CATALOG_LOCK)))
    policy = session.scalar(select(Policy).where(Policy.code == publication.code))
    if policy is None:
        policy = Policy(code=publication.code)
        session.add(policy)
        session.flush()
    previous = session.scalar(
        select(func.max(PolicyRevision.revision)).where(
            PolicyRevision.policy_id == policy.id,
        )
    )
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


def review_catalog(
    session: Session,
    product: Product,
    channel: Channel,
    organization_kind: OrganizationKind,
) -> tuple[ProductRevision, dict[str, PolicySnapshot]]:
    # Both catalog selections use one PostgreSQL statement snapshot.
    revision = aliased(PolicyRevision, _latest_policy_revisions().subquery())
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
        .subquery()
    )
    policy = aliased(PolicyRevision, applicable)
    product_revision_id = (
        select(ProductRevision.id)
        .where(
            ProductRevision.product_id == product.id,
        )
        .order_by(ProductRevision.revision.desc())
        .limit(1)
        .correlate(None)
        .scalar_subquery()
    )
    rows = session.execute(
        select(ProductRevision, policy, applicable.c.policy_code)
        .select_from(ProductRevision)
        .outerjoin(applicable, true())
        .where(ProductRevision.id == product_revision_id)
        .order_by(applicable.c.policy_code),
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
