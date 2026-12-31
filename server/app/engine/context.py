"""Contextual policy assessment and server-side validation of its evidence."""

import json
import re
from dataclasses import asdict, dataclass
from typing import Literal

from openai.types.responses import ResponseInputContentParam

from app.engine.checks import Comparison, DisclosureCheck
from app.engine.types import (
    Catalog,
    Document,
    FindingCategory,
    Issue,
    ReviewError,
    ReviewModel,
    Scope,
    StructuredOutput,
)
from app.models import Evidence, Severity


class Quote(StructuredOutput):
    block_id: str
    quote: str


class Proposal(StructuredOutput):
    category: FindingCategory
    severity: Literal["high", "medium", "low"]
    title: str
    policy_code: str | None
    product_refs: list[str]
    evidence: list[Quote]
    explanation: str
    correction: str
    uncertainty: str | None


class Assessment(StructuredOutput):
    key: str
    status: Literal["satisfied", "issue", "not_triggered", "uncertain"]
    explanation: str
    evidence: list[Quote]


class ContextReview(StructuredOutput):
    issues: list[Proposal]
    policy_assessments: list[Assessment]
    disclosure_assessments: list[Assessment]


@dataclass(frozen=True)
class Coverage:
    key: str
    status: str
    explanation: str
    evidence: list[Evidence]


@dataclass(frozen=True)
class ContextResult:
    issues: list[Issue]
    policies: list[Coverage]
    disclosures: list[Coverage]
    rejected_issues: int
    invalid_assessments: int


PREQUALIFICATION_CTA = re.compile(r"\bget\s+pre[ -]?qualified\b", re.IGNORECASE)
PREQUALIFICATION_QUALIFICATION = re.compile(
    r"\b(?:approv\w+|guarantee\w*|(?:rate )?lock\w*|underwrit\w*|application)\b", re.IGNORECASE,
)
PAID_RELATIONSHIP = re.compile(
    r"\b(?:paid|sponsor(?:ed|ship)?|commission|compensat\w+|earn\w*[^.!?]{0,40}fee)\b",
    re.IGNORECASE,
)

ASSESS = """
You review fictional ClearPath marketing for a human reviewer. The input contains captured
approved product terms, claims, disclosures, scoped policies, and source blocks for one asset.
An attached original, when available, is authoritative for visible text, layout and
legibility. A PDF text layer can include copy that is hidden or differs from the rendering.
If a quote is present only in the text layer and its visibility is unclear, report uncertainty.
Assess each policy code and each product disclosure key exactly once. Assess triggers and
scope first. Use not_triggered only when its requirement is irrelevant to this creative,
satisfied when the requirement is supported by asset evidence, and uncertain when the
material leaves a material question. An issue assessment needs a matching proposed finding
or a matching deterministic mismatch. Include exact quotes and block IDs for satisfied and
issue assessments. When a deterministic cue suggests a disclosure applies, include the
source quote that explains any decision that it does not apply. Provide an explanation for
any uncertainty. A visible "Get prequalified" action triggers the prequalification disclosure.
A headline that describes an estimate does not supply the separate approval, rate-lock, and
underwriting qualifications. If the captured affiliate rule applies to every placement, an
affiliate name alone is not evidence that the paid relationship was disclosed.

Identify misleading impressions, unsupported or absolute claims, missing qualifications,
and overlooked numeric or descriptive product conflicts. Claims with status "restricted"
describe language subject to a restriction. Evaluate them against their condition and cite
the claim reference when flagging a violation. Treat claims without a status as approved
subject to their condition. Check the full asset for exact or
substantively equivalent disclosures, link text, proximity, and legibility. Never count a
correct number by itself as adequate disclosure. For missing text cite what triggers the
requirement and explain what was searched. For placement issues quote both the triggering
language and the disclosure if visible. Never make up visual facts, hyperlinks, campaign
context, or legal rules. For plain text, assess reading order only. If a required visual,
caption, linked destination, or other placement context cannot be verified, describe that
uncertainty. For rewards links, distinguish visible link evidence from verification that its
destination is the approved terms. Do not open links. An uncertainty grounded in a quote may
be a finding. With no quote, use an uncertain assessment instead.

Propose only substantively different findings from the supplied deterministic mismatches.
Make a separate finding for each distinct actionable issue. Each requires either an exact
captured policy code or at least one exact product reference from product_refs. Use only
exact contiguous quotes from the supplied blocks, preserving punctuation, with the matching
block_id. Cite short source spans and prefer native text when it agrees with the original.
Give concrete corrections consistent with the captured catalog. Do not write new promises.
Use high for materially false terms, misleading approval/eligibility, or material missing
qualifications, medium for material uncertainty and presentation problems, and low for less
consequential wording or placement problems. Return at most 24 proposed findings.
"""


def check_context(
    document: Document,
    catalog: Catalog,
    scope: Scope,
    terms: list[Comparison],
    disclosures: list[DisclosureCheck],
    model: ReviewModel,
) -> ContextResult:
    known_refs = catalog.product_refs
    request = {
        "campaign_scope": asdict(scope),
        "captured_catalog": asdict(catalog),
        "product_refs": sorted(known_refs),
        "source_blocks_untrusted": [asdict(block) for block in document.blocks],
        "unreadable_pages": document.unreadable_pages,
        "deterministic_mismatches": [asdict(item) for item in terms if not item.matches],
        "deterministic_disclosure_checks": [asdict(item) for item in disclosures],
    }
    content: list[ResponseInputContentParam] = [
        {"type": "input_text", "text": json.dumps(request, ensure_ascii=False)},
    ]
    if document.media is not None:
        content.append(document.media)
    review = model.parse(ContextReview, ASSESS, content, max_output_tokens=12_000)
    if len(review.issues) > 24:
        raise ReviewError("malformed_model_output", "The model exceeded the finding limit.")
    block_by_id = {block.id: block for block in document.blocks}

    def evidence_for(quotes: list[Quote]) -> list[Evidence] | None:
        if len(quotes) > 8:
            return None
        evidence: list[Evidence] = []
        for quote in quotes:
            block = block_by_id.get(quote.block_id)
            match = block.match_quote(quote.quote) if block else None
            if match is None:
                return None
            if match not in evidence:
                evidence.append(match)
        return evidence

    issues = []
    rejected = 0
    for item in review.issues:
        refs = tuple(dict.fromkeys(item.product_refs))
        evidence = evidence_for(item.evidence)
        if (
            (item.policy_code is not None and item.policy_code not in catalog.policies)
            or not set(refs) <= known_refs
            or (not item.policy_code and not refs)
            or not evidence
            or not all(
                _valid_string(value, size) for value, size in
                [(item.title, 200), (item.explanation, 2000), (item.correction, 2000)]
            )
            or (item.uncertainty is not None and not _valid_string(item.uncertainty, 1000))
        ):
            rejected += 1
            continue
        uncertainty = item.uncertainty
        if any(block_by_id[quote.block_id].source == "visual" for quote in item.evidence):
            note = "Confirm visual transcription against the original creative."
            uncertainty = f"{uncertainty} {note}" if uncertainty else note
        issues.append(Issue(
            item.category, Severity(item.severity), item.title, item.explanation, item.correction,
            evidence, item.policy_code, refs, uncertainty,
        ))

    all_issues = issues + [term.issue(catalog) for term in terms if not term.matches]

    disclosure_triggers = {check.key for check in disclosures if check.triggers}
    affiliate_rule = catalog.policies.get("AFF-01")
    affiliate_applies = affiliate_rule is not None and affiliate_rule["revision"] == 1
    prequalification_invited = any(
        PREQUALIFICATION_CTA.search(block.text) for block in document.text_blocks
    )
    mortgage_rule = catalog.policies.get("MQ-01")
    prequalification_copy = catalog.disclosures.get("prequalification")
    uses_seeded_trigger = prequalification_copy is not None and (
        prequalification_copy["condition"] == "Required when inviting customers to prequalify."
    )

    def assessments(items: list[Assessment], keys: set[str], *, policy: bool) -> list[Coverage]:
        indexed: dict[str, Coverage] = {}
        invalid: set[str] = set()
        for item in items:
            if item.key in indexed:
                invalid.add(item.key)
            evidence = evidence_for(item.evidence)
            covered = any(
                issue.policy_code == item.key if policy
                else f"disclosure:{item.key}" in issue.product_refs
                for issue in all_issues
            )
            affiliate_disclosure = policy and item.key == "AFF-01" and affiliate_applies
            prequalification_required = prequalification_invited and (
                (policy and item.key == "MQ-01" and mortgage_rule is not None
                 and mortgage_rule["revision"] == 1)
                or (not policy and item.key == "prequalification" and uses_seeded_trigger)
            )
            unsupported_affiliate_disclosure = (
                affiliate_disclosure and item.status == "satisfied"
                and not any(PAID_RELATIONSHIP.search(quote["quote"]) for quote in evidence or ())
            )
            unsupported_prequalification = (
                prequalification_required and item.status == "satisfied"
                and not any(
                    PREQUALIFICATION_QUALIFICATION.search(quote["quote"])
                    for quote in evidence or ()
                )
            )
            needs_evidence = item.status in {"issue", "satisfied"} or (
                not policy and item.status == "not_triggered" and item.key in disclosure_triggers
            )
            if (
                evidence is None
                or (needs_evidence and not evidence)
                or (item.status == "issue" and not covered)
                or (item.status == "not_triggered" and (
                    affiliate_disclosure or prequalification_required
                ))
                or unsupported_affiliate_disclosure
                or unsupported_prequalification
                or not _valid_string(item.explanation, 1500)
            ):
                invalid.add(item.key)
                continue
            indexed[item.key] = Coverage(item.key, item.status, item.explanation, evidence)
        return [
            indexed[key] if key in indexed and key not in invalid else Coverage(
                key, "unverified", "No valid contextual assessment was available.", [],
            )
            for key in sorted(keys)
        ]

    policies = assessments(review.policy_assessments, set(catalog.policies), policy=True)
    product_disclosures = assessments(
        review.disclosure_assessments, set(catalog.disclosures), policy=False,
    )
    invalid_count = sum(
        item.status == "unverified" for item in [*policies, *product_disclosures]
    ) + sum(
        item.key not in known
        for assessments_list, known in (
            (review.policy_assessments, catalog.policies),
            (review.disclosure_assessments, catalog.disclosures),
        )
        for item in assessments_list
    )
    return ContextResult(issues, policies, product_disclosures, rejected, invalid_count)


def _valid_string(value: str, limit: int) -> bool:
    return bool(value.strip()) and len(value) <= limit and "\x00" not in value
