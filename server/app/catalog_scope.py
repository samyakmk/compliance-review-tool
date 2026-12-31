"""Shared selection rules for policy publication and review freshness."""

from sqlalchemy import Select, or_, select
from sqlalchemy.orm import InstrumentedAttribute
from sqlalchemy.sql.elements import ColumnElement

from app.models import Category, Channel, OrganizationKind, PolicyRevision


def latest_policy_revisions() -> Select[tuple[PolicyRevision]]:
    return (
        select(PolicyRevision)
        .distinct(PolicyRevision.policy_id)
        .order_by(PolicyRevision.policy_id, PolicyRevision.revision.desc())
    )


def policy_scope(
    revision: type[PolicyRevision],
    category: InstrumentedAttribute[Category] | Category,
    channel: InstrumentedAttribute[Channel] | Channel,
    organization_kind: InstrumentedAttribute[OrganizationKind] | OrganizationKind,
) -> tuple[ColumnElement[bool], ...]:
    return (
        revision.active.is_(True),
        or_(revision.category.is_(None), revision.category == category),
        or_(revision.channel.is_(None), revision.channel == channel),
        or_(revision.organization_kind.is_(None), revision.organization_kind == organization_kind),
    )
