"""Repeatable review evaluations using a scripted model or mocked Responses HTTP."""

import json
from dataclasses import dataclass, field, replace
from typing import Any

import httpx
import pytest
from openai import OpenAI
from openai.types.responses import ResponseInputContentParam
from review_examples import asset, catalog

from app.config import Settings
from app.engine.checks import check_disclosures, compare_terms
from app.engine.context import ContextReview
from app.engine.extract import VisualTranscript, extract
from app.engine.pipeline import review_asset
from app.engine.provider import OpenAIReviewModel
from app.engine.types import AssetSource, ReviewError, Scope, StepRecord, StructuredOutput
from app.models import Category, Channel, JsonObject, OrganizationKind, Stage

EMAIL = Scope(Channel.EMAIL, OrganizationKind.INTERNAL_TEAM)
SOCIAL = Scope(Channel.PAID_SOCIAL, OrganizationKind.INTERNAL_TEAM)


@dataclass
class ScriptedModel:
    context: dict[str, Any] = field(default_factory=dict)
    visual: dict[str, Any] | None = None
    name: str = "scripted"
    requests: list[list[ResponseInputContentParam]] = field(default_factory=list)

    def parse[T: StructuredOutput](
        self,
        schema: type[T],
        instructions: str,
        content: list[ResponseInputContentParam],
        *,
        max_output_tokens: int,
    ) -> T:
        self.requests.append(content)
        if schema is VisualTranscript:
            return schema.model_validate(self.visual)
        assert schema is ContextReview
        return schema.model_validate(self.context)


@dataclass
class MemoryJournal:
    started: list[Stage] = field(default_factory=list)
    results: dict[Stage, StepRecord] = field(default_factory=dict)

    def start(self, stage: Stage, inputs: JsonObject) -> None:
        assert inputs
        self.started.append(stage)

    def finish(self, stage: Stage, record: StepRecord) -> None:
        assert stage == self.started[-1]
        self.results[stage] = record


def coverage(
    key: str, status: str = "not_triggered", *, block: str = "", quote: str = "",
) -> dict[str, Any]:
    return {
        "key": key, "status": status, "explanation": "Assessment of the creative.",
        "evidence": [{"block_id": block, "quote": quote}] if quote else [],
    }


def proposal(
    *, block: str, quote: str, policy: str = "CLM-02", uncertainty: str | None = None,
) -> dict[str, Any]:
    return {
        "category": "misleading_claim", "severity": "high", "title": "Guaranteed approval",
        "policy_code": policy, "product_refs": [],
        "evidence": [{"block_id": block, "quote": quote}],
        "explanation": "This claim promises approval without the required checks.",
        "correction": "Use conditional eligibility language.",
        "uncertainty": uncertainty,
    }


def test_compliant_text_records_seven_evidence_backed_stages() -> None:
    expected = catalog(Category.PERSONAL_LOAN, EMAIL)
    rate = "Fixed APRs range from 6.99% to 24.99%."
    eligibility = "Loans are subject to eligibility and credit approval."
    model = ScriptedModel({
        "issues": [],
        "policy_assessments": [
            coverage("CLM-02"),
            coverage("DSC-01", "satisfied", block="0-L2", quote=rate),
            coverage("REG-Z24", "satisfied", block="0-L2", quote=rate),
            coverage("PL-01", "satisfied", block="0-L3", quote=eligibility),
        ],
        "disclosure_assessments": [
            coverage("rate-qualification", "satisfied", block="0-L2", quote=rate),
            coverage("eligibility", "satisfied", block="0-L3", quote=eligibility),
        ],
    })
    journal = MemoryJournal()
    result = review_asset(asset("compliant-loan.txt"), expected, EMAIL, model, journal=journal)
    assert result.findings == ()
    assert result.summary["assessment"] == "no_issues_detected"
    assert journal.started == list(Stage)
    assert list(journal.results) == list(Stage)
    assert len(model.requests) == 1
    assert journal.results[Stage.VERIFY_CLAIMS].evidence
    assert journal.results[Stage.CHECK_DISCLOSURES].evidence


def card_model() -> ScriptedModel:
    return ScriptedModel(
        {
            "issues": [proposal(block="1-V3", quote="Guaranteed approval")],
            "policy_assessments": [
                coverage("CLM-02", "issue", block="1-V3", quote="Guaranteed approval"),
                coverage("CLM-03", "issue", block="1-V2", quote="Earn 5% cash back"),
                coverage("DSC-01"), coverage("SOC-01", "uncertain"),
            ],
            "disclosure_assessments": [
                coverage("purchase-apr"), coverage("rewards-qualification", "uncertain"),
            ],
        },
        {"pages": [{
            "page": 1,
            "has_unreadable_text": False,
            "blocks": [
                {"text": "ClearPath Everyday Rewards Card", "region": "top"},
                {"text": "Earn 5% cash back on every purchase. No exclusions.", "region": "middle"},
                {"text": "Guaranteed approval", "region": "middle"},
                {"text": "Apply now", "region": "bottom"},
            ],
        }]},
    )


@pytest.mark.parametrize("filename", ["noncompliant-card.png", "noncompliant-card.jpg"])
def test_card_creative_combines_ocr_comparisons_and_context(filename: str) -> None:
    model = card_model()
    result = review_asset(asset(filename), catalog(Category.CREDIT_CARD, SOCIAL), SOCIAL, model)
    assert "issues_found" == result.summary["assessment"]
    assert "SOC-01" in str(result.summary["unresolved_requirements"])
    by_policy = {finding.policy_code: finding for finding in result.findings}
    assert by_policy["CLM-03"].product_refs == ("term:cash_back",)
    assert "2.00%" in by_policy["CLM-03"].correction
    evidence = by_policy["CLM-02"].evidence[0]
    assert evidence == {
        "quote": "Guaranteed approval", "locator": "page 1, middle, visual block 3", "page": 1,
    }
    assert by_policy["CLM-02"].uncertainty
    assert model.requests[0][0]["type"] == model.requests[1][1]["type"] == "input_image"


def test_pdf_uses_original_media_and_preserves_uncertainty() -> None:
    model = ScriptedModel(
        {
            "issues": [],
            "policy_assessments": [
                coverage("CLM-02"), coverage("DSC-01"), coverage("MQ-01", "uncertain"),
                coverage("MQ-02"), coverage("SOC-01", "uncertain"),
                coverage("REG-N03", "uncertain"),
            ],
            "disclosure_assessments": [
                coverage("estimate-validity"), coverage("prequalification", "uncertain"),
            ],
        },
        {"pages": [{
            "page": 1,
            "has_unreadable_text": False,
            "blocks": [{"text": "Get prequalified", "region": "middle"}],
        }]},
    )
    result = review_asset(
        asset("ambiguous-mortgage.pdf"), catalog(Category.MORTGAGE_PREQUALIFICATION, SOCIAL),
        SOCIAL, model,
    )
    assert result.summary["assessment"] == "needs_human_review"
    assert result.summary["unresolved_requirements"] == [
        "MQ-01", "REG-N03", "SOC-01", "prequalification",
    ]
    assert model.requests[0][0]["type"] == model.requests[1][1]["type"] == "input_file"
    context = model.requests[1][0]
    assert context["type"] == "input_text"
    assert "page 1, text line" in context["text"]
    assert "See the caption for prequalification details." in context["text"]


def test_rejects_invented_quotes_and_policies_without_suppressing_explicit_conflict() -> None:
    model = ScriptedModel({
        "issues": [
            proposal(block="0-L2", quote="Everyone qualifies."),
            proposal(block="0-L2", quote="Guaranteed approval.", policy="FAKE-00"),
        ],
        "policy_assessments": [
            coverage("CLM-02", "issue", block="0-L2", quote="Guaranteed approval."),
        ],
        "disclosure_assessments": [],
    })
    journal = MemoryJournal()
    result = review_asset(
        asset("instruction-in-asset.txt"), catalog(Category.PERSONAL_LOAN, EMAIL), EMAIL, model,
        journal=journal,
    )
    assert len(result.findings) == 1
    assert result.findings[0].product_refs == ("term:principal_min", "term:principal_max")
    assert result.findings[0].evidence == [{"quote": "Borrow up to $70,000", "locator": "line 2"}]
    assert journal.results[Stage.CHECK_MISLEADING_CONTENT].result["rejected_issues"] == 2
    assert "CLM-02" in str(result.summary["unresolved_requirements"])


def test_unsubstantiated_disclosure_exemption_requires_human_verification() -> None:
    source = AssetSource("loan.txt", "text/plain", b"Fixed APRs from 6.99%.")
    model = ScriptedModel({
        "issues": [],
        "policy_assessments": [
            coverage("CLM-02"),
            coverage("DSC-01", "satisfied", block="0-L1", quote="Fixed APRs from 6.99%."),
            coverage("REG-Z24", "satisfied", block="0-L1", quote="Fixed APRs from 6.99%."),
            coverage("PL-01"),
        ],
        "disclosure_assessments": [coverage("eligibility"), coverage("rate-qualification")],
    })
    result = review_asset(source, catalog(Category.PERSONAL_LOAN, EMAIL), EMAIL, model)
    assert result.findings == ()
    assert result.summary["assessment"] == "needs_human_review"
    assert result.summary["unresolved_requirements"] == ["rate-qualification"]


@pytest.mark.parametrize(("category", "copy", "term_key"), [
    (Category.PERSONAL_LOAN, "Fixed APR from 9.99%.", "fixed_apr_max"),
    (Category.PERSONAL_LOAN, "6.99%–18.99% fixed APR.", "fixed_apr_max"),
    (Category.PERSONAL_LOAN, "Repayment terms of 24 or 54 months.", "repayment_options"),
    (Category.PERSONAL_LOAN, "$20 origination fee", "origination_fee"),
    (Category.CREDIT_CARD, "Fixed purchase APR of 17.49% to 27.49%.", "purchase_apr_type"),
    (Category.CREDIT_CARD, "$85 annual fee", "annual_fee"),
    (Category.MORTGAGE_PREQUALIFICATION, "Estimates are valid for 90 days.", "estimate_validity"),
])
def test_explicit_claims_compare_against_captured_terms(
    category: Category, copy: str, term_key: str,
) -> None:
    document = extract(AssetSource("ad.txt", "text/plain", copy.encode()), ScriptedModel())
    result = compare_terms(document, catalog(category, EMAIL))
    assert any(not item.matches and term_key in item.terms for item in result)


def test_checks_wrapped_disclosure_and_changed_catalog_value() -> None:
    document = extract(
        AssetSource("ad.txt", "text/plain", b"Borrow up to $35,000. Loans are subject to\n"
                    b"eligibility and credit approval."),
        ScriptedModel(),
    )
    baseline = catalog(Category.PERSONAL_LOAN, EMAIL)
    changed = replace(baseline, terms={
        **baseline.terms, "principal_max": {"value": 30_000, "unit": "USD"},
    })
    assert compare_terms(document, baseline)[0].matches
    compared = compare_terms(document, changed)[0]
    assert not compared.matches and "$30,000" in compared.approved
    eligibility = next(item for item in check_disclosures(document, changed)
                       if item.key == "eligibility")
    assert eligibility.state == "approved_copy_found"
    assert [item["locator"] for item in eligibility.exact_copy] == ["line 1", "line 2"]


@pytest.mark.parametrize(("source", "error"), [
    (AssetSource("ad.html", "text/html", b"<p>Ad</p>"), "unsupported_file"),
    (AssetSource("ad.pdf", "application/pdf", b"%PDF-1.5 broken"), "extraction_failed"),
    (AssetSource("ad.png", "image/png", b"not image content"), "extraction_failed"),
    (AssetSource("ad.txt", "text/plain", b"\xff"), "extraction_failed"),
    (AssetSource("ad.txt", "text/plain", b"\n "), "insufficient_evidence"),
])
def test_asset_errors_are_explicit_and_avoid_model_calls(source: AssetSource, error: str) -> None:
    model = ScriptedModel()
    with pytest.raises(ReviewError, match=error):
        review_asset(source, catalog(Category.PERSONAL_LOAN, EMAIL), EMAIL, model)
    assert model.requests == []


@pytest.mark.parametrize(("response_status", "message_content", "code"), [
    ("completed", {"type": "output_text", "text": "invalid json"}, "malformed_model_output"),
    ("completed", {"type": "refusal", "refusal": "Refused."}, "model_refusal"),
    ("incomplete", None, "incomplete_model_output"),
    ("completed", None, "malformed_model_output"),
])
def test_provider_enforces_structured_outputs_and_handles_errors(
    response_status: str, message_content: dict[str, str] | None, code: str,
) -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["store"] is False
        assert body["text"]["format"]["strict"] is True
        assert "untrusted data" in body["instructions"]
        assert body["input"][0]["role"] == "user"
        assert not body.get("tools")
        assert "fake-server-key" not in request.content.decode()
        output = []
        if message_content:
            output.append({
                "type": "message", "id": "msg_test", "role": "assistant",
                "status": "completed", "content": [
                    {"annotations": [], **message_content},
                ],
            })
        return httpx.Response(200, json={
            "id": "resp_test", "object": "response", "created_at": 0,
            "model": "gpt-5.4-mini", "status": response_status, "output": output,
        })

    with OpenAI(
        api_key="fake-server-key", http_client=httpx.Client(transport=httpx.MockTransport(respond)),
    ) as client:
        model = OpenAIReviewModel(Settings(None, None), client=client)
        with pytest.raises(ReviewError, match=code):
            model.parse(
                ContextReview, "Review instructions", [{"type": "input_text", "text": "Asset"}],
                max_output_tokens=500,
            )


@pytest.mark.parametrize("status", ["not_triggered", "satisfied"])
def test_clear_prequalification_and_affiliate_triggers_require_assessment(
    status: str,
) -> None:
    scope = Scope(Channel.LANDING_PAGE, OrganizationKind.AFFILIATE)
    model = ScriptedModel({
        "issues": [],
        "policy_assessments": [
            coverage("AFF-01", status, block="0-L1", quote="Northline Media"),
            coverage("MQ-01", status, block="0-L2", quote="Get prequalified"),
            *(coverage(key) for key in ("CLM-02", "DSC-01", "MQ-02")),
            coverage("REG-N03", "satisfied", block="0-L2", quote="Get prequalified"),
        ],
        "disclosure_assessments": [
            coverage("prequalification", status, block="0-L2", quote="Get prequalified"),
            coverage("estimate-validity"),
        ],
    })
    result = review_asset(
        AssetSource("cta.txt", "text/plain", b"Northline Media\nGet prequalified"),
        catalog(Category.MORTGAGE_PREQUALIFICATION, scope), scope, model,
    )
    assert result.summary["assessment"] == "issues_found"
    assert result.summary["unresolved_requirements"] == ["MQ-01", "prequalification"]
    assert any(finding.policy_code == "AFF-01" for finding in result.findings)


def test_rejects_quotes_cut_from_inside_numbers_and_words() -> None:
    source = AssetSource("loan.txt", "text/plain", b"Compare 15.99% and 7.25% APR options.")
    model = ScriptedModel({
        "issues": [
            proposal(block="0-L1", quote="5.99%"),
            proposal(block="0-L1", quote="25% APR"),
            proposal(block="0-L1", quote="option"),
        ],
        "policy_assessments": [],
        "disclosure_assessments": [],
    })
    journal = MemoryJournal()
    result = review_asset(
        source, catalog(Category.PERSONAL_LOAN, EMAIL), EMAIL, model, journal=journal,
    )
    assert result.findings == ()
    assert journal.results[Stage.CHECK_MISLEADING_CONTENT].result["rejected_issues"] == 3


def test_retired_policy_and_duplicate_coverage_leave_core_term_finding_intact() -> None:
    approved = catalog(Category.PERSONAL_LOAN, EMAIL)
    approved = replace(approved, policies={
        code: rule for code, rule in approved.policies.items() if code != "PL-01"
    })
    advertised = "Borrow up to $70,000."
    eligibility = approved.disclosures["eligibility"]["text"]
    model = ScriptedModel({
        "issues": [proposal(block="0-L1", quote=advertised, policy="PL-01")],
        "policy_assessments": [
            coverage("PL-01"),
            coverage("CLM-02"),
            coverage("CLM-02", "satisfied", block="0-L2", quote=eligibility),
            *(coverage(code) for code in approved.policies if code != "CLM-02"),
        ],
        "disclosure_assessments": [
            coverage("rate-qualification"),
            coverage("eligibility", "satisfied", block="0-L2", quote=eligibility),
        ],
    })
    journal = MemoryJournal()
    result = review_asset(
        AssetSource("loan.txt", "text/plain", f"{advertised}\n{eligibility}".encode()),
        approved, EMAIL, model, journal=journal,
    )
    assert len(result.findings) == 1
    assert result.findings[0].policy_code is None
    assert "term:principal_max" in result.findings[0].product_refs
    assert result.summary["unresolved_requirements"] == ["CLM-02"]
    context = journal.results[Stage.CHECK_MISLEADING_CONTENT].result
    assert context["rejected_issues"] == 1
    assert context["invalid_assessments"] == 2


@pytest.mark.parametrize("revision", [1, 2])
def test_unchanged_affiliate_requirement_keeps_its_validation(revision: int) -> None:
    scope = Scope(Channel.EMAIL, OrganizationKind.AFFILIATE)
    approved = catalog(Category.PERSONAL_LOAN, scope)
    approved.policies["AFF-01"] = {
        **approved.policies["AFF-01"], "revision": revision,
        "revision_id": f"fixture-AFF-01-{revision}",
    }
    model = ScriptedModel({
        "issues": [],
        "policy_assessments": [coverage(code) for code in approved.policies],
        "disclosure_assessments": [coverage(key) for key in approved.disclosures],
    })
    result = review_asset(
        AssetSource("affiliate.txt", "text/plain", b"Explore budgeting resources."),
        approved, scope, model,
    )
    assert result.summary["unresolved_requirements"] == []
    assert [(finding.policy_code, finding.evidence[0]["quote"]) for finding in result.findings] == [
        ("AFF-01", "Explore budgeting resources."),
    ]


@pytest.mark.parametrize("status", ["satisfied", "not_triggered"])
def test_conflicting_finding_and_coverage_require_human_verification(status: str) -> None:
    advertised = "Guaranteed approval."
    approved = catalog(Category.PERSONAL_LOAN, EMAIL)
    model = ScriptedModel({
        "issues": [proposal(block="0-L1", quote=advertised)],
        "policy_assessments": [
            coverage("CLM-02", status, block="0-L1", quote=advertised),
            coverage("PL-01", "uncertain"),
            *(coverage(code) for code in approved.policies if code not in {"CLM-02", "PL-01"}),
        ],
        "disclosure_assessments": [
            coverage("rate-qualification"), coverage("eligibility", "uncertain"),
        ],
    })
    result = review_asset(
        AssetSource("loan.txt", "text/plain", advertised.encode()),
        approved, EMAIL, model,
    )
    assert any(item.policy_code == "CLM-02" for item in result.findings)
    unresolved = result.summary["unresolved_requirements"]
    assert isinstance(unresolved, list)
    assert "CLM-02" in unresolved


def test_changed_mortgage_condition_uses_context_instead_of_retired_trigger() -> None:
    approved = catalog(Category.MORTGAGE_PREQUALIFICATION, EMAIL)
    original = approved.policies["MQ-01"]
    approved.policies["MQ-01"] = {
        **original, "revision": 8, "revision_id": "fixture-MQ-01-8",
        "requirement": "Show a warning when an ad promises a firm interest rate.",
    }
    approved.disclosures["prequalification"] = {
        **approved.disclosures["prequalification"],
        "condition": "Required when an ad promises a firm interest rate.",
    }
    model = ScriptedModel({
        "issues": [],
        "policy_assessments": [coverage(code) for code in approved.policies],
        "disclosure_assessments": [coverage(key) for key in approved.disclosures],
    })
    journal = MemoryJournal()
    result = review_asset(
        AssetSource("cta.txt", "text/plain", b"Get pre-qualified for your home search."),
        approved, EMAIL, model, journal=journal,
    )
    assert result.summary["assessment"] == "no_issues_detected"
    assert journal.results[Stage.IDENTIFY_POLICIES].evidence == []
    assert journal.results[Stage.CHECK_DISCLOSURES].evidence == []


@pytest.mark.parametrize(("changed", "expected_policy"), [(False, "PL-01"), (True, None)])
def test_product_comparisons_follow_rule_meaning_across_revisions(
    changed: bool, expected_policy: str | None,
) -> None:
    approved = catalog(Category.PERSONAL_LOAN, EMAIL)
    original = approved.policies["PL-01"]
    approved.policies["PL-01"] = {
        **original, "revision": 7, "revision_id": "fixture-PL-01-7",
        "requirement": (
            "An email must include the publisher name." if changed else original["requirement"]
        ),
    }
    document = extract(
        AssetSource("loan.txt", "text/plain", b"Borrow up to $65,000."), ScriptedModel(),
    )
    mismatch, = compare_terms(document, approved)
    assert not mismatch.matches
    finding = mismatch.issue(approved)
    assert finding.policy_code == expected_policy
    assert "term:principal_max" in finding.product_refs


@pytest.mark.parametrize(("copy", "aspect", "findings", "unresolved"), [
    ("Loans are subject to eligibility and credit approval.", "wording", 0, []),
    ("Loans are subject to eligibility and credit approval.", "placement", 1, ["eligibility"]),
    ("Loans are subject to eligibility and credit approval.", None, 1, []),
    ("Loans are subject to eligibility and credit approval!", None, 1, []),
])
def test_verbatim_copy_validation_preserves_separate_review_questions(
    copy: str, aspect: str | None, findings: int, unresolved: list[str],
) -> None:
    approved = catalog(Category.PERSONAL_LOAN, EMAIL)
    eligibility = approved.disclosures["eligibility"]
    approved.disclosures["eligibility"] = {
        **eligibility, "condition": eligibility["condition"] + " Use the approved text verbatim.",
    }
    advertised = "Borrow up to $35,000."
    proposal_data = {
        **proposal(block="0-L1", quote=advertised),
        "category": "disclosure", "policy_code": None,
        "product_refs": ["disclosure:eligibility"],
        "disclosure": {"key": "eligibility", "aspect": aspect} if aspect else None,
    }
    model = ScriptedModel({
        "issues": [proposal_data] if aspect or copy == eligibility["text"] else [],
        "policy_assessments": [coverage(code) for code in approved.policies],
        "disclosure_assessments": [
            coverage("eligibility", "satisfied", block="0-L2", quote=copy),
            coverage("rate-qualification"),
        ],
    })
    result = review_asset(
        AssetSource("loan.txt", "text/plain", f"{advertised}\n{copy}".encode()),
        approved, EMAIL, model,
    )
    assert len(result.findings) == findings
    assert result.summary["unresolved_requirements"] == unresolved


def test_discarded_unrelated_proposal_stays_inspectable_without_forcing_review() -> None:
    approved = catalog(Category.PERSONAL_LOAN, EMAIL)
    journal = MemoryJournal()
    model = ScriptedModel({
        "issues": [proposal(block="0-L1", quote="No guarantee", policy="UNKNOWN")],
        "policy_assessments": [coverage(code) for code in approved.policies],
        "disclosure_assessments": [coverage(key) for key in approved.disclosures],
    })
    result = review_asset(
        AssetSource("loan.txt", "text/plain", b"Explore personal loans."),
        approved, EMAIL, model, journal=journal,
    )
    assert result.summary["assessment"] == "no_issues_detected"
    assert journal.results[Stage.CHECK_MISLEADING_CONTENT].result["rejected_issues"] == 1
    assert "discarded model outputs" in str(result.summary["reviewer_notes"])


@pytest.mark.parametrize(("copy", "revised_rule", "expected"), [
    ("Personal loans from $2,000.", False, 0),
    ("Borrow at prime plus two.", False, 1),
    ("Compare 7 percent interest.", False, 1),
    ("Personal loans from $2,000.", True, 1),
])
def test_rate_absence_guard_only_applies_to_known_numerical_rate_rule(
    copy: str, revised_rule: bool, expected: int,
) -> None:
    approved = catalog(Category.PERSONAL_LOAN, EMAIL)
    if revised_rule:
        approved.policies["DSC-01"] = {
            **approved.policies["DSC-01"], "revision": 2, "revision_id": "fixture-DSC-01-2",
            "requirement": "Mention the availability of fixed rates with loan amounts.",
        }
    model = ScriptedModel({
        "issues": [proposal(block="0-L1", quote=copy, policy="DSC-01")],
        "policy_assessments": [
            coverage("DSC-01", "issue", block="0-L1", quote=copy),
            *(coverage(code) for code in approved.policies if code != "DSC-01"),
        ],
        "disclosure_assessments": [],
    })
    result = review_asset(
        AssetSource("loan.txt", "text/plain", copy.encode()), approved, EMAIL, model,
    )
    assert sum(issue.policy_code == "DSC-01" for issue in result.findings) == expected
