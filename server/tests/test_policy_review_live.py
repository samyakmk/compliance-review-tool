"""Opt-in comparisons of real reviews before and after fictional catalog edits."""

import os
from collections.abc import Iterator
from dataclasses import replace

import pytest
from review_examples import catalog
from test_review_engine import MemoryJournal

from app.engine.pipeline import ReviewResult, review_asset
from app.engine.provider import OpenAIReviewModel
from app.engine.types import AssetSource, Catalog, Scope
from app.models import Category, Channel, OrganizationKind, Stage

pytestmark = pytest.mark.skipif(
    os.environ.get("CLEARPATH_LIVE_OPENAI") != "1",
    reason="Set CLEARPATH_LIVE_OPENAI=1 to run the opt-in OpenAI evaluation.",
)


@pytest.fixture
def model() -> Iterator[OpenAIReviewModel]:
    provider = OpenAIReviewModel()
    try:
        yield provider
    finally:
        provider.client.close()


def revise_policy(original: Catalog, code: str, requirement: str) -> Catalog:
    return replace(original, policies={
        **original.policies,
        code: {
            **original.policies[code], "revision": 2, "revision_id": f"fixture-{code}-2",
            "requirement": requirement,
        },
    })


def review_copy(
    model: OpenAIReviewModel, scope: Scope, approved: Catalog, copy: str,
) -> tuple[ReviewResult, dict[str, str]]:
    journal = MemoryJournal()
    result = review_asset(
        AssetSource("offer.txt", "text/plain", copy.encode()), approved, scope, model,
        journal=journal,
    )
    context = journal.results[Stage.CHECK_MISLEADING_CONTENT].result
    statuses: dict[str, str] = {}
    for group in ("policies", "disclosures"):
        assessments = context[group]
        assert isinstance(assessments, list)
        for item in assessments:
            assert isinstance(item, dict)
            statuses[f"{group}/{item['key']}"] = str(item["status"])
    print(
        f"{result.summary['assessment']}; coverage={statuses}; findings="
        f"{[(item.policy_code, item.product_refs, item.evidence) for item in result.findings]}"
    )
    return result, statuses


@pytest.mark.parametrize(("revision", "expected"), [(1, "issue"), (2, "not_triggered")])
def test_narrowed_affiliate_policy(
    model: OpenAIReviewModel, revision: int, expected: str,
) -> None:
    scope = Scope(Channel.EMAIL, OrganizationKind.AFFILIATE)
    approved = catalog(Category.PERSONAL_LOAN, scope)
    if revision == 2:
        approved = revise_policy(
            approved, "AFF-01",
            "Disclose the paid relationship with ClearPath only on placements using "
            "the exact call to action 'Shop with Northline'. Other calls to action "
            "are exempt from this affiliate disclosure.",
        )
    result, statuses = review_copy(model, scope, approved, "Explore budgeting resources.")
    findings = [item for item in result.findings if item.policy_code == "AFF-01"]
    assert statuses["policies/AFF-01"] == expected
    if revision == 1:
        assert any("Explore budgeting resources" in quote["quote"]
                   for item in findings for quote in item.evidence)
        assert len(findings) == len(result.findings)
    else:
        assert not findings
        assert result.summary["assessment"] == "no_issues_detected"


@pytest.mark.parametrize(("revision", "expected"), [(1, "issue"), (2, "not_triggered")])
def test_mortgage_disclosure_trigger_revised(
    model: OpenAIReviewModel, revision: int, expected: str,
) -> None:
    scope = Scope(Channel.LANDING_PAGE, OrganizationKind.INTERNAL_TEAM)
    approved = catalog(Category.MORTGAGE_PREQUALIFICATION, scope)
    if revision == 2:
        approved = revise_policy(
            approved, "MQ-01",
            "Require the prequalification disclosure only when the creative mentions a soft "
            "credit check. An invitation to prequalify on its own is exempt.",
        )
        approved = replace(approved, revision_id=f"{approved.revision_id}-2", disclosures={
            **approved.disclosures,
            "prequalification": {
                **approved.disclosures["prequalification"],
                "condition": "Required only when the creative mentions a soft credit check.",
            },
        })
    result, statuses = review_copy(model, scope, approved, "Get prequalified.")
    findings = [item for item in result.findings if (
        item.policy_code == "MQ-01" or "disclosure:prequalification" in item.product_refs
    )]
    assert statuses["policies/MQ-01"] == statuses["disclosures/prequalification"] == expected
    if revision == 1:
        assert any("Get prequalified" in quote["quote"]
                   for item in findings for quote in item.evidence)
    else:
        assert not findings
        assert result.summary["assessment"] == "no_issues_detected"


def test_revised_condition_still_catches_a_different_applicable_claim(
    model: OpenAIReviewModel,
) -> None:
    scope = Scope(Channel.LANDING_PAGE, OrganizationKind.INTERNAL_TEAM)
    approved = revise_policy(
        catalog(Category.MORTGAGE_PREQUALIFICATION, scope), "MQ-01",
        "Include the prequalification disclosure whenever the creative describes a credit "
        "inquiry. An estimate alone is exempt.",
    )
    approved = replace(approved, revision_id=f"{approved.revision_id}-2", disclosures={
        **approved.disclosures,
        "prequalification": {
            **approved.disclosures["prequalification"],
            "condition": "Required whenever the creative describes a credit inquiry.",
        },
    })
    result, statuses = review_copy(
        model, scope, approved, "Prequalification uses a soft inquiry with your permission.",
    )
    assert statuses["policies/MQ-01"] == statuses["disclosures/prequalification"] == "issue"
    assert any(
        "disclosure:prequalification" in item.product_refs
        and any("soft inquiry" in quote["quote"] for quote in item.evidence)
        for item in result.findings
    )


@pytest.mark.parametrize(("strict", "verbatim", "expected"), [
    pytest.param(False, False, "satisfied", id="equivalent-copy-allowed"),
    pytest.param(True, False, "issue", id="equivalent-copy-no-longer-enough"),
    pytest.param(True, True, "satisfied", id="verbatim-copy-remains-clean"),
])
def test_required_disclosure_becomes_verbatim(
    model: OpenAIReviewModel, strict: bool, verbatim: bool, expected: str,
) -> None:
    scope = Scope(Channel.EMAIL, OrganizationKind.INTERNAL_TEAM)
    approved = catalog(Category.PERSONAL_LOAN, scope)
    eligibility = approved.disclosures["eligibility"]
    if strict:
        approved = replace(approved, revision_id=f"{approved.revision_id}-2", disclosures={
            **approved.disclosures, "eligibility": {
                **eligibility,
                "condition": eligibility["condition"] + " Use the approved text verbatim.",
            },
        })
    disclosure = (
        eligibility["text"] if verbatim
        else "Your loan depends on meeting eligibility requirements and receiving credit approval."
    )
    result, statuses = review_copy(
        model, scope, approved, f"Borrow up to $35,000.\n{disclosure}",
    )
    findings = [item for item in result.findings if "disclosure:eligibility" in item.product_refs]
    assert statuses["disclosures/eligibility"] == expected
    if expected == "issue":
        assert any("Borrow up to $35,000" in quote["quote"] or quote["locator"] == "line 2"
                   for item in findings for quote in item.evidence)
    else:
        assert not findings
        assert result.summary["assessment"] == "no_issues_detected"
