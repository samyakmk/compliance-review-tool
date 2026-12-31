"""Opt-in evaluation of the real OpenAI boundary with fictional assets only."""

import os

import pytest
from review_examples import asset, catalog

from app.engine.pipeline import review_asset
from app.engine.provider import OpenAIReviewModel
from app.engine.types import Scope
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
