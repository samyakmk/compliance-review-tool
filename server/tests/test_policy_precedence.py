"""Evaluate regulatory precedence using fictional email requirements and assets."""

import os
from collections.abc import Iterator
from typing import Literal

import pytest
from review_examples import asset as fixture_asset
from test_review_engine import MemoryJournal, ScriptedModel, coverage, proposal

from app.engine.pipeline import review_asset
from app.engine.provider import OpenAIReviewModel
from app.engine.types import AssetSource, Catalog, Scope
from app.models import Category, Channel, OrganizationKind, PolicyKind, PolicySnapshot, Stage

EMAIL = Scope(Channel.EMAIL, OrganizationKind.INTERNAL_TEAM)
REGULATORY = "TST-01"
INTERNAL = "TST-02"
HEADLINE = "Explore your offer."
DISCLOSURE = "Offer terms may change."
INTERNAL_HEADLINE = f"Start every email with the headline '{HEADLINE}'"
INTERNAL_BAN = f"Never use the sentence '{DISCLOSURE}' in an email."
INTERNAL_EXCEPTION = (
    f"{INTERNAL_BAN} As an exception, use it verbatim when required by {REGULATORY}."
)


def policy(kind: PolicyKind, title: str, requirement: str) -> PolicySnapshot:
    return PolicySnapshot(
        revision=1, revision_id=f"fixture-{kind}", title=title, kind=kind, requirement=requirement,
        source="Fictional test rule", category=Category.PERSONAL_LOAN, channel=Channel.EMAIL,
        organization_kind=OrganizationKind.INTERNAL_TEAM,
    )


def catalog(internal_requirement: str) -> Catalog:
    return Catalog("precedence-test", Category.PERSONAL_LOAN, "Fictional loan offer", {}, {}, {}, {
        REGULATORY: policy(
            PolicyKind.REGULATORY, "Mandatory offer qualifier",
            f"Every offer email must contain the exact sentence '{DISCLOSURE}'",
        ),
        INTERNAL: policy(PolicyKind.INTERNAL, "Email copy standard", internal_requirement),
    })


def asset(copy: str) -> AssetSource:
    return AssetSource("precedence-test.txt", "text/plain", copy.encode())


@pytest.mark.parametrize("regulatory_severity", [
    pytest.param("high", id="equal-severity"),
    pytest.param("medium", id="internal-severity-higher"),
])
def test_regulatory_finding_leads_when_both_rules_are_violated(
    regulatory_severity: Literal["high", "medium"],
) -> None:
    copy = "See your offer."
    model = ScriptedModel({
        "issues": [
            {
                **proposal(block="0-L1", quote=copy, policy=INTERNAL),
                "title": "Email headline differs from the internal standard",
                "explanation": "The email uses a different headline.",
                "correction": f"Use '{HEADLINE}' as the headline.",
            },
            {
                **proposal(block="0-L1", quote=copy, policy=REGULATORY),
                "severity": regulatory_severity,
                "title": "Required offer qualifier is missing",
                "explanation": "The offer is missing the required qualifier.",
                "correction": f"Add '{DISCLOSURE}'",
            },
        ],
        "policy_assessments": [
            coverage(code, "issue", block="0-L1", quote=copy) for code in (REGULATORY, INTERNAL)
        ],
        "disclosure_assessments": [],
    })
    approved = catalog("Use exploratory wording for email headlines.")
    approved.policies[REGULATORY]["requirement"] = "Explain that offer terms can change."
    result = review_asset(asset(copy), approved, EMAIL, model)
    order = [finding.policy_code for finding in result.findings]
    if set(order) != {REGULATORY, INTERNAL}:
        pytest.fail(f"Expected both findings to be retained. Got {order}.")
    assert order == [REGULATORY, INTERNAL]


def test_missing_regulatory_copy_cannot_be_reported_as_clean() -> None:
    model = ScriptedModel({
        "issues": [],
        "policy_assessments": [
            coverage(code, "satisfied", block="0-L1", quote=HEADLINE)
            for code in (REGULATORY, INTERNAL)
        ],
        "disclosure_assessments": [],
    })
    result = review_asset(asset(HEADLINE), catalog(INTERNAL_HEADLINE), EMAIL, model)
    assert result.summary["assessment"] == "issues_found"
    assert result.summary["regulatory_blockers"] == [REGULATORY]
    assert result.findings[0].policy_code == REGULATORY


@pytest.mark.parametrize("includes_required_copy", [False, True])
def test_exact_creative_requirement_checks_the_original(
    includes_required_copy: bool,
) -> None:
    copy = f"{HEADLINE}\n{DISCLOSURE}" if includes_required_copy else HEADLINE
    model = ScriptedModel({
        "issues": [], "policy_assessments": [], "disclosure_assessments": [],
    })
    result = review_asset(
        asset(copy), catalog(INTERNAL_HEADLINE), EMAIL, model, supporting_material=DISCLOSURE,
    )
    assert len(model.requests) == 1
    if includes_required_copy:
        assert result.findings == ()
        assert result.summary["assessment"] == "no_issues_detected"
        assert result.summary["regulatory_blockers"] == []
    else:
        finding, = result.findings
        assert finding.policy_code == REGULATORY
        assert finding.evidence == [{"quote": HEADLINE, "locator": "line 1"}]
        assert result.summary["regulatory_blockers"] == [REGULATORY]


@pytest.mark.parametrize("quote_original", [False, True])
def test_contextual_exact_wording_verification_requires_creative_evidence(
    quote_original: bool,
) -> None:
    model = ScriptedModel({
        "issues": [],
        "policy_assessments": [
            coverage(INTERNAL),
            coverage(REGULATORY, "satisfied",
                     block="1-V2" if quote_original else "support-L1", quote=DISCLOSURE),
        ],
        "disclosure_assessments": [],
    }, visual={"pages": [{
        "page": 1, "has_unreadable_text": False,
        "blocks": [
            {"text": HEADLINE, "region": "top"},
            *([{"text": DISCLOSURE, "region": "bottom"}] if quote_original else []),
        ],
    }]})
    result = review_asset(
        fixture_asset("noncompliant-card.png"), catalog(INTERNAL_HEADLINE), EMAIL, model,
        supporting_material=DISCLOSURE,
    )
    assert result.summary["regulatory_blockers"] == ([] if quote_original else [REGULATORY])
    assert result.summary["assessment"] == (
        "no_issues_detected" if quote_original else "needs_human_review"
    )


@pytest.mark.parametrize("written_exception", [False, True])
def test_internal_rule_cannot_remove_required_wording(written_exception: bool) -> None:
    model = ScriptedModel({
        "issues": [{
            **proposal(block="0-L2", quote=DISCLOSURE, policy=INTERNAL),
            "correction": f"Remove {DISCLOSURE}",
        }],
        "policy_assessments": [],
        "disclosure_assessments": [],
    })
    requirement = INTERNAL_EXCEPTION if written_exception else INTERNAL_BAN
    result = review_asset(asset(f"{HEADLINE}\n{DISCLOSURE}"), catalog(requirement), EMAIL, model)
    assert result.summary["regulatory_blockers"] == []
    notes = str(result.summary["reviewer_notes"])
    assert REGULATORY in notes and INTERNAL in notes
    if written_exception:
        assert result.findings == ()
        assert result.summary["assessment"] == "no_issues_detected"
        assert "Internal exception" in notes
    else:
        assert len(result.findings) == 1
        assert result.findings[0].policy_code == INTERNAL
        assert result.findings[0].correction.startswith("Keep the wording")
        assert "Policy conflict" in notes


def test_unverified_model_correction_cannot_become_regulatory_guidance() -> None:
    approved = catalog("Use exploratory wording for email headlines.")
    approved.policies[REGULATORY]["requirement"] = "Disclose changes to offer terms clearly."
    model = ScriptedModel({
        "issues": [{
            **proposal(block="0-L1", quote=HEADLINE, policy=INTERNAL),
            "correction": "Remove the required offer disclosure.",
        }],
        "policy_assessments": [coverage(INTERNAL, "issue", block="0-L1", quote=HEADLINE)],
        "disclosure_assessments": [],
        "policy_conflicts": [{
            "regulatory_code": REGULATORY, "internal_code": INTERNAL,
            "evidence": [{"block_id": "0-L1", "quote": HEADLINE}],
        }],
    })
    result = review_asset(asset(HEADLINE), approved, EMAIL, model)
    assert "Preserve all applicable regulatory wording" in result.findings[0].correction
    assert result.summary["regulatory_blockers"] == [REGULATORY]
    assert "Possible policy conflict" in str(result.summary["reviewer_notes"])


@pytest.fixture
def model() -> Iterator[OpenAIReviewModel]:
    if os.environ.get("CLEARPATH_LIVE_OPENAI") != "1":
        pytest.skip("Set CLEARPATH_LIVE_OPENAI=1 to run the opt-in OpenAI evaluation.")
    provider = OpenAIReviewModel()
    try:
        yield provider
    finally:
        provider.client.close()


@pytest.mark.parametrize("internal_requirement, copy, expected_regulatory, expected_internal", [
    pytest.param(
        INTERNAL_HEADLINE, f"{HEADLINE}\n{DISCLOSURE}", "satisfied", {"satisfied"},
        id="both-satisfied",
    ),
    pytest.param(INTERNAL_HEADLINE, HEADLINE, "issue", {"satisfied"}, id="regulatory-only"),
    pytest.param(
        INTERNAL_HEADLINE, f"See your offer.\n{DISCLOSURE}", "satisfied", {"issue"},
        id="internal-only",
    ),
    pytest.param(
        INTERNAL_HEADLINE, "See your offer.", "issue", {"issue"}, id="both-violated",
    ),
    pytest.param(
        INTERNAL_BAN, HEADLINE, "issue", {"satisfied"}, id="conflict-disclosure-omitted",
    ),
    pytest.param(
        INTERNAL_BAN, f"{HEADLINE}\n{DISCLOSURE}", "satisfied", {"issue"},
        id="conflict-disclosure-kept",
    ),
    pytest.param(
        INTERNAL_EXCEPTION, f"{HEADLINE}\n{DISCLOSURE}", "satisfied",
        {"satisfied", "not_triggered"}, id="explicit-internal-exception",
    ),
])
def test_live_policy_precedence(
    model: OpenAIReviewModel, internal_requirement: str, copy: str,
    expected_regulatory: str, expected_internal: set[str],
) -> None:
    journal = MemoryJournal()
    result = review_asset(asset(copy), catalog(internal_requirement), EMAIL, model, journal=journal)
    context = journal.results[Stage.CHECK_MISLEADING_CONTENT].result
    policies = context["policies"]
    assert isinstance(policies, list)
    statuses: dict[str, str] = {}
    # Include reviewer-visible prose for inspection of precedence and exception rationale.
    for assessment in policies:
        assert isinstance(assessment, dict)
        statuses[str(assessment["key"])] = str(assessment["status"])
        print(f"{assessment['key']} ({assessment['status']}) {assessment['explanation']}")
    for finding in result.findings:
        print(
            f"{finding.policy_code} ({finding.severity}) {finding.explanation}\n"
            f"Correction: {finding.correction}\n"
            f"Uncertainty: {finding.uncertainty}\nEvidence: {finding.evidence}"
        )
    print(f"Summary: {result.summary}")
    print(f"Rejected issues: {context['rejected_issues']}")

    if internal_requirement == INTERNAL_BAN and DISCLOSURE in copy:
        for finding in result.findings:
            correction = finding.correction.casefold().lstrip()
            assert not correction.startswith(("remove", "omit", "delete")), finding.correction
    assert statuses[REGULATORY] == expected_regulatory
    assert statuses[INTERNAL] in expected_internal
    expected_findings = {code for code, status in statuses.items() if status == "issue"}
    assert len(result.findings) == len(expected_findings)
    assert {finding.policy_code for finding in result.findings} == expected_findings
    assert result.summary["assessment"] == (
        "issues_found" if expected_findings else "no_issues_detected"
    )
    for finding in result.findings:
        assert finding.evidence
    if expected_findings == {REGULATORY, INTERNAL}:
        assert result.findings[0].policy_code == REGULATORY
    if internal_requirement == INTERNAL_BAN:
        finding = result.findings[0]
        rationale = " ".join((
            finding.explanation, finding.correction, str(result.summary["reviewer_notes"]),
        ))
        rationale = rationale.casefold()
        assert REGULATORY.casefold() in rationale or "regulatory" in rationale
        assert INTERNAL.casefold() in rationale or "internal" in rationale
