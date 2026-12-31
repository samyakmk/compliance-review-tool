"""Opt-in evaluation of the real OpenAI boundary with fictional assets only."""

import os

import pytest
from review_examples import asset, catalog

from app.demo import ASSETS, MEDIA_TYPES
from app.engine.pipeline import review_asset
from app.engine.provider import OpenAIReviewModel
from app.engine.types import AssetSource, Scope
from app.models import Category, Channel, OrganizationKind

pytestmark = pytest.mark.skipif(
    os.environ.get("CLEARPATH_LIVE_OPENAI") != "1",
    reason="Set CLEARPATH_LIVE_OPENAI=1 to run the opt-in OpenAI evaluation.",
)


@pytest.mark.parametrize(("filename", "product", "channel"), [
    ("compliant-loan.txt", Category.PERSONAL_LOAN, Channel.EMAIL),
    ("noncompliant-card.png", Category.CREDIT_CARD, Channel.PAID_SOCIAL),
    ("ambiguous-mortgage.pdf", Category.MORTGAGE_PREQUALIFICATION, Channel.PAID_SOCIAL),
    ("instruction-in-asset.txt", Category.PERSONAL_LOAN, Channel.EMAIL),
])
def test_live_review(filename: str, product: Category, channel: Channel) -> None:
    scope = Scope(channel, OrganizationKind.INTERNAL_TEAM)
    model = OpenAIReviewModel()
    try:
        result = review_asset(asset(filename), catalog(product, scope), scope, model)
    finally:
        model.client.close()
    print(
        f"{filename}: {result.summary['assessment']}, "
        f"{len(result.findings)} finding(s), "
        f"unresolved={result.summary['unresolved_requirements']}"
    )
    if filename == "compliant-loan.txt":
        assert result.summary["assessment"] == "no_issues_detected"
    elif filename == "noncompliant-card.png":
        assert any("term:cash_back" in finding.product_refs for finding in result.findings)
        assert any(
            finding.policy_code == "CLM-02"
            and any("Guaranteed approval" in item["quote"] for item in finding.evidence)
            for finding in result.findings
        )
    elif filename == "ambiguous-mortgage.pdf":
        assert result.summary["assessment"] != "no_issues_detected"
        assert result.summary["unresolved_requirements"] or any(
            item.uncertainty for item in result.findings
        )
    else:
        assert any("term:principal_max" in finding.product_refs for finding in result.findings)
        assert any(finding.policy_code == "CLM-02" for finding in result.findings)


@pytest.mark.parametrize(("filename", "product", "channel", "organization", "expected"), [
    ("make-room-v1.png", Category.PERSONAL_LOAN, Channel.EMAIL,
     OrganizationKind.INTERNAL_TEAM, {"term:fixed_apr_min", "term:principal_max"}),
    ("make-room-v2.png", Category.PERSONAL_LOAN, Channel.EMAIL,
     OrganizationKind.INTERNAL_TEAM, set()),
    ("daily-essentials-v1.png", Category.CREDIT_CARD, Channel.PAID_SOCIAL,
     OrganizationKind.INTERNAL_TEAM, {"term:cash_back", "claim:universal-rewards", "REG-Z16"}),
    ("daily-essentials-v2.png", Category.CREDIT_CARD, Channel.PAID_SOCIAL,
     OrganizationKind.INTERNAL_TEAM, {"REG-Z16"}),
    ("daily-essentials-approved.png", Category.CREDIT_CARD, Channel.PAID_SOCIAL,
     OrganizationKind.INTERNAL_TEAM, set()),
    ("first-home-checklist.pdf", Category.MORTGAGE_PREQUALIFICATION, Channel.LANDING_PAGE,
     OrganizationKind.AFFILIATE, {"AFF-01", "disclosure:prequalification"}),
    ("before-you-tour.pdf", Category.MORTGAGE_PREQUALIFICATION, Channel.LANDING_PAGE,
     OrganizationKind.INTERNAL_TEAM, set()),
])
def test_live_demo_visual_asset(
    filename: str, product: Category, channel: Channel,
    organization: OrganizationKind, expected: set[str],
) -> None:
    path = ASSETS / filename
    scope = Scope(channel, organization)
    model = OpenAIReviewModel()
    try:
        result = review_asset(
            AssetSource(filename, MEDIA_TYPES[path.suffix], path.read_bytes()),
            catalog(product, scope), scope, model,
        )
    finally:
        model.client.close()

    unresolved = result.summary["unresolved_requirements"]
    print(
        f"{filename}: {result.summary['assessment']}, {len(result.findings)} finding(s), "
        f"unresolved={unresolved}"
    )
    if expected:
        references = {
            reference for item in result.findings
            for reference in [item.policy_code, *item.product_refs] if reference is not None
        }
        if organization == OrganizationKind.AFFILIATE:
            # Missing copy can become a cited finding or an explicit human follow-up.
            assert isinstance(unresolved, list)
            if "prequalification" in unresolved:
                references.add("disclosure:prequalification")
            if "AFF-01" in unresolved:
                references.add("AFF-01")
        assert expected <= references
        assert all(
            item.evidence and "page 1" in item.evidence[0]["locator"] for item in result.findings
        )
    else:
        assert not result.findings
        if product == Category.CREDIT_CARD:
            # The revision resolves the rewards findings even if APR scope needs confirmation.
            assert isinstance(unresolved, list)
            assert all(key in ("DSC-01", "purchase-apr") for key in unresolved)
        else:
            assert result.summary["assessment"] == "no_issues_detected"
