"""Check the published demo evidence and catalog together without an OpenAI key."""

import pytest
from review_examples import catalog
from test_review_engine import MemoryJournal, ScriptedModel, coverage, proposal

from app.demo import EXAMPLES, DemoVersion, demo_inputs
from app.engine.advertising import CARD_ADVERTISING, LOAN_ADVERTISING, MORTGAGE_ADVERTISING
from app.engine.pipeline import review_asset
from app.engine.types import AssetSource, Scope
from app.models import Category, Channel, OrganizationKind, Stage
from app.seed import PRODUCTS

EXPECTED_COUNTS = {
    "spring-loan.txt": 2,
    "first-home.txt": 1,
    "rewards-newsletter.txt": 0,
    "make-room-v1.png": 3,
    "make-room-v2.png": 0,
    "daily-essentials-v1.png": 4,
    "daily-essentials-approved.png": 0,
    "plan-a-project.pdf": 0,
    "first-home-checklist.pdf": 2,
    "seller-ready.jpg": 2,
    "before-you-tour.pdf": 0,
}


def test_all_audited_demo_assets_and_evidence() -> None:
    audited = {}
    for example in EXAMPLES:
        product = next(item for item in PRODUCTS if item.code == example.product)
        org = OrganizationKind.AFFILIATE if example.email == "affiliate" else (
            OrganizationKind.INTERNAL_TEAM
        )
        scope = Scope(example.channel, org)
        for creative in example.versions or (DemoVersion(f"{example.key}.txt"),):
            upload, model = demo_inputs(example, creative)
            journal = MemoryJournal()
            result = review_asset(
                AssetSource(upload.filename, upload.media_type, upload.content),
                catalog(product.category, scope), scope, model, journal=journal,
            )
            audited[creative.filename] = len(result.findings)
            assert list(journal.results) == list(Stage)
            context = journal.results[Stage.CHECK_MISLEADING_CONTENT].result
            assert context["rejected_issues"] == 0, creative.filename
            assert context["invalid_assessments"] == 0, creative.filename
            if not result.findings:
                assert result.summary["assessment"] == "no_issues_detected", creative.filename
            if creative.filename == "seller-ready.jpg":
                finding = next(i for i in result.findings if i.policy_code == MORTGAGE_ADVERTISING)
                assert any("as proof" in evidence["quote"] for evidence in finding.evidence)
                unresolved = result.summary["unresolved_requirements"]
                assert isinstance(unresolved, list)
                assert "estimate-validity" not in unresolved

    assert audited == EXPECTED_COUNTS


@pytest.mark.parametrize(("category", "code", "copy", "expect_cue"), [
    (Category.PERSONAL_LOAN, LOAN_ADVERTISING, "Repay over 36 months.", True),
    (Category.PERSONAL_LOAN, LOAN_ADVERTISING, "36 monthly payments.", True),
    (Category.PERSONAL_LOAN, LOAN_ADVERTISING, "Interest rate of 6.99%.", True),
    (Category.PERSONAL_LOAN, LOAN_ADVERTISING, "Borrow up to $35,000.", False),
    (Category.CREDIT_CARD, CARD_ADVERTISING, "$0 annual fee.", True),
    (Category.CREDIT_CARD, CARD_ADVERTISING, "Earn 2% cash back.", False),
])
def test_federal_cues_and_unsupported_exemptions(
    category: Category, code: str, copy: str, expect_cue: bool,
) -> None:
    scope = Scope(Channel.EMAIL, OrganizationKind.INTERNAL_TEAM)
    approved = catalog(category, scope)
    assert approved.policies[code]["kind"] == "regulatory"
    assert approved.policies["DSC-01"]["kind"] == "internal"
    model = ScriptedModel({
        "issues": [],
        "policy_assessments": [coverage(key) for key in approved.policies],
        "disclosure_assessments": [coverage(key) for key in approved.disclosures],
    })
    journal = MemoryJournal()
    result = review_asset(
        AssetSource("ad.txt", "text/plain", copy.encode()), approved, scope, model, journal=journal,
    )
    stage = journal.results[Stage.IDENTIFY_POLICIES]
    assert bool(stage.evidence) == (expect_cue or "Borrow up to" in copy or "cash back" in copy)
    unresolved = result.summary["unresolved_requirements"]
    assert isinstance(unresolved, list)
    cited = any(finding.policy_code == code for finding in result.findings)
    assert (code in unresolved or cited) == expect_cue
    if expect_cue:
        model.context["policy_assessments"] = [
            coverage(key, "satisfied", block="0-L1", quote=copy) if key == code else coverage(key)
            for key in approved.policies
        ]
        result = review_asset(
            AssetSource("ad.txt", "text/plain", copy.encode()), approved, scope, model,
        )
        unresolved = result.summary["unresolved_requirements"]
        blockers = result.summary["regulatory_blockers"]
        assert isinstance(unresolved, list)
        assert isinstance(blockers, list)
        assert code in unresolved or code in blockers


@pytest.mark.parametrize(("category", "code", "copy"), [
    (Category.PERSONAL_LOAN, LOAN_ADVERTISING, "Repay over 36 months."),
    (Category.CREDIT_CARD, CARD_ADVERTISING, "$0 annual fee."),
])
def test_triggered_federal_disclosure_finding_keeps_source_evidence(
    category: Category, code: str, copy: str,
) -> None:
    scope = Scope(Channel.EMAIL, OrganizationKind.INTERNAL_TEAM)
    approved = catalog(category, scope)
    finding = proposal(block="0-L1", quote=copy, policy=code)
    model = ScriptedModel({
        "issues": [finding],
        "policy_assessments": [
            coverage(key, "issue", block="0-L1", quote=copy) if key == code else coverage(key)
            for key in approved.policies
        ],
        "disclosure_assessments": [coverage(key) for key in approved.disclosures],
    })
    result = review_asset(
        AssetSource("ad.txt", "text/plain", copy.encode()), approved, scope, model,
    )
    assert len(result.findings) == 1
    assert result.findings[0].policy_code == code
    assert result.findings[0].evidence == [{"quote": copy, "locator": "line 1"}]
