"""Role-scoped access to the versioned compliance catalog."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StringConstraints

from app.api import Actor, DatabaseSession, review_errors
from app.api_types import FromRecord, ProductSnapshot
from app.auth import Principal, require_role
from app.catalog import (
    PolicyPublication,
    ProductPublication,
    current_policies,
    current_products,
    policy_history,
    product_history,
    publish_policy,
    publish_product,
    retire_policy,
)
from app.models import (
    ApprovedCopy,
    ApprovedTerm,
    Category,
    Channel,
    MarketingClaim,
    OrganizationKind,
    Policy,
    PolicyKind,
    PolicyRevision,
    Product,
    ProductRevision,
    Role,
)


def private_response(response: Response) -> None:
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(
    prefix="/api/policy-library",
    tags=["policy library"],
    dependencies=[Depends(private_response)],
)


def catalog_reader(actor: Actor) -> Principal:
    with review_errors():
        require_role(actor, Role.REVIEWER, Role.POLICY_ADMIN)
    return actor


def catalog_publisher(actor: Actor) -> Principal:
    with review_errors():
        require_role(actor, Role.POLICY_ADMIN)
    return actor


Reader = Annotated[Principal, Depends(catalog_reader)]
Publisher = Annotated[Principal, Depends(catalog_publisher)]
Code = Annotated[str, StringConstraints(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")]
Name = Annotated[str, StringConstraints(
    strip_whitespace=True, min_length=1, max_length=160, pattern=r"^[^\x00]*$",
)]
Guidance = Annotated[str, StringConstraints(
    strip_whitespace=True, min_length=1, max_length=4000, pattern=r"^[^\x00]*$",
)]
TermText = Annotated[str, StringConstraints(
    strict=True, strip_whitespace=True, min_length=1, max_length=400, pattern=r"^[^\x00]*$",
)]
TermInteger = Annotated[StrictInt, Field(ge=-(2**53 - 1), le=2**53 - 1)]


class PublicationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TermInput(PublicationInput):
    value: (
        TermText | TermInteger | StrictBool
        | Annotated[list[TermText] | list[TermInteger], Field(min_length=1, max_length=50)]
    )
    unit: Name

    def as_term(self) -> ApprovedTerm:
        return {"value": self.value, "unit": self.unit}


class CopyInput(PublicationInput):
    text: Guidance
    condition: Guidance

    def as_copy(self) -> ApprovedCopy:
        return {"text": self.text, "condition": self.condition}


class ClaimInput(CopyInput):
    status: Literal["approved", "restricted"] = "approved"

    def as_claim(self) -> MarketingClaim:
        claim: MarketingClaim = {"text": self.text, "condition": self.condition}
        if self.status == "restricted":
            claim["status"] = self.status
        return claim


class ProductInput(PublicationInput):
    expected_revision: Annotated[StrictInt, Field(ge=0)]
    code: Code
    category: Category
    name: Name
    terms: Annotated[dict[Code, TermInput], Field(max_length=50)]
    claims: Annotated[dict[Code, ClaimInput], Field(max_length=50)]
    disclosures: Annotated[dict[Code, CopyInput], Field(max_length=50)]


class PolicyInput(PublicationInput):
    expected_revision: Annotated[StrictInt, Field(ge=0)]
    code: Code
    title: Name
    kind: PolicyKind
    requirement: Guidance
    source: Annotated[str, StringConstraints(
        strip_whitespace=True, min_length=1, max_length=255, pattern=r"^[^\x00]*$",
    )]
    category: Category | None = None
    channel: Channel | None = None
    organization_kind: OrganizationKind | None = None


class RetirementInput(PublicationInput):
    expected_revision: Annotated[StrictInt, Field(ge=1)]


class RevisionSummary(FromRecord):
    id: UUID
    revision: int
    created_at: datetime


class LibraryProduct(ProductSnapshot):
    code: str
    category: Category
    created_at: datetime


class LibraryPolicy(RevisionSummary):
    code: str
    title: str
    kind: PolicyKind
    requirement: str
    source: str
    category: Category | None
    channel: Channel | None
    organization_kind: OrganizationKind | None
    active: bool


class CatalogListing(BaseModel):
    products: list[LibraryProduct]
    policies: list[LibraryPolicy]


class ProductHistory(BaseModel):
    record: LibraryProduct
    history: list[RevisionSummary]


class PolicyHistory(BaseModel):
    record: LibraryPolicy
    history: list[RevisionSummary]


def product_entry(product: Product, revision: ProductRevision) -> LibraryProduct:
    return LibraryProduct(
        id=revision.id, revision=revision.revision, created_at=revision.created_at,
        code=product.code, product_id=product.id, category=product.category, name=revision.name,
        terms=revision.terms, claims=revision.claims, disclosures=revision.disclosures,
    )


def policy_entry(policy: Policy, revision: PolicyRevision) -> LibraryPolicy:
    return LibraryPolicy(
        id=revision.id, revision=revision.revision, created_at=revision.created_at,
        code=policy.code, title=revision.title, kind=revision.kind,
        requirement=revision.requirement, source=revision.source, category=revision.category,
        channel=revision.channel, organization_kind=revision.organization_kind,
        active=revision.active,
    )


@router.get("")
def listing(_: Reader, session: DatabaseSession) -> CatalogListing:
    return CatalogListing(
        products=[
            product_entry(product, revision) for product, revision in current_products(session)
        ],
        policies=[policy_entry(policy, revision) for policy, revision in current_policies(session)],
    )


@router.get("/products/{revision_id}")
def get_product(revision_id: UUID, _: Reader, session: DatabaseSession) -> ProductHistory:
    with review_errors():
        product, revision, history = product_history(session, revision_id)
        return ProductHistory(
            record=product_entry(product, revision),
            history=[RevisionSummary.model_validate(item) for item in history],
        )


@router.get("/policies/{revision_id}")
def get_policy(revision_id: UUID, _: Reader, session: DatabaseSession) -> PolicyHistory:
    with review_errors():
        policy, revision, history = policy_history(session, revision_id)
        return PolicyHistory(
            record=policy_entry(policy, revision),
            history=[RevisionSummary.model_validate(item) for item in history],
        )


@router.post("/products", status_code=201)
def save_product(data: ProductInput, actor: Publisher, session: DatabaseSession) -> RevisionSummary:
    with review_errors():
        revision = publish_product(session, actor, ProductPublication(
            code=data.code, category=data.category, name=data.name,
            terms={key: item.as_term() for key, item in data.terms.items()},
            claims={key: item.as_claim() for key, item in data.claims.items()},
            disclosures={key: item.as_copy() for key, item in data.disclosures.items()},
        ), expected_revision=data.expected_revision)
        session.commit()
        return RevisionSummary.model_validate(revision)


@router.post("/policies", status_code=201)
def save_policy(data: PolicyInput, actor: Publisher, session: DatabaseSession) -> RevisionSummary:
    with review_errors():
        revision = publish_policy(session, actor, PolicyPublication(
            code=data.code, title=data.title, kind=data.kind, requirement=data.requirement,
            source=data.source, category=data.category, channel=data.channel,
            organization_kind=data.organization_kind,
        ), expected_revision=data.expected_revision)
        session.commit()
        return RevisionSummary.model_validate(revision)


@router.post("/policies/{code}/retire", status_code=201)
def retire(
    code: Code, data: RetirementInput, actor: Publisher, session: DatabaseSession,
) -> RevisionSummary:
    with review_errors():
        revision = retire_policy(session, actor, code, expected_revision=data.expected_revision)
        session.commit()
        return RevisionSummary.model_validate(revision)
