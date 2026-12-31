"""Fictional evaluation inputs built from the same catalog as the application."""

from copy import deepcopy
from pathlib import Path

from app.engine.types import AssetSource, Catalog, Scope
from app.models import Category
from app.seed import POLICIES, PRODUCTS

FIXTURES = Path(__file__).parent / "fixtures" / "review"
MEDIA_TYPES = {
    ".txt": "text/plain",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
}


def asset(filename: str) -> AssetSource:
    path = FIXTURES / filename
    return AssetSource(path.name, MEDIA_TYPES[path.suffix], path.read_bytes())


def catalog(category: Category, scope: Scope) -> Catalog:
    product = next(item for item in PRODUCTS if item.category == category)
    return Catalog(
        f"fixture-{product.code}", product.category, product.name,
        deepcopy(product.terms), deepcopy(product.claims), deepcopy(product.disclosures),
        {
            policy.code: {
                "revision": 1,
                "revision_id": f"fixture-{policy.code}",
                "title": policy.title,
                "kind": policy.kind,
                "requirement": policy.requirement,
                "source": policy.source,
                "category": policy.category,
                "channel": policy.channel,
                "organization_kind": policy.organization_kind,
            }
            for policy in POLICIES if (
                policy.category in (None, category)
                and policy.channel in (None, scope.channel)
                and policy.organization_kind in (None, scope.organization_kind)
            )
        },
    )
