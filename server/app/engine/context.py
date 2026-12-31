"""Contextual policy assessment and server-side validation of its evidence."""

import json
import re
from dataclasses import asdict, dataclass
from typing import Literal

from openai.types.responses import ResponseInputContentParam
from pydantic import Field

from app.engine.advertising import (
    CARD_ADVERTISING,
    CARD_REQUIREMENT,
    LOAN_ADVERTISING,
)
from app.engine.checks import (
    NO_RATE_CLAIM,
    PREQUALIFICATION_CTA,
    Comparison,
    DisclosureCheck,
    PolicyCheck,
    has_numeric_apr,
    matches_reference_policy,
    rewards_without_credit_terms,
)
from app.engine.types import (
    Block,
    Catalog,
    Document,
    FindingCategory,
    Issue,
    ReviewError,
    ReviewModel,
    Scope,
    StructuredOutput,
)
from app.models import Channel, Evidence, PolicyKind, Severity


class Quote(StructuredOutput):
    block_id: str
    quote: str


class DisclosureLink(StructuredOutput):
    key: str
    aspect: Literal["wording", "placement", "other"]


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
    disclosure: DisclosureLink | None = None


class Assessment(StructuredOutput):
    key: str
    status: Literal["satisfied", "issue", "not_triggered", "uncertain"]
    explanation: str
    evidence: list[Quote]


class ConflictProposal(StructuredOutput):
    regulatory_code: str
    internal_code: str
    evidence: list[Quote]


class ClaimProposal(StructuredOutput):
    evidence: Quote
    status: Literal["satisfied", "issue", "uncertain"]
    explanation: str
    policy_codes: list[str]
    product_refs: list[str]


class ContextReview(StructuredOutput):
    issues: list[Proposal]
    policy_assessments: list[Assessment]
    disclosure_assessments: list[Assessment]
    policy_conflicts: list[ConflictProposal] = Field(default_factory=list)
    claims: list[ClaimProposal] = Field(default_factory=list)


@dataclass(frozen=True)
class Coverage:
    key: str
    status: str
    explanation: str
    evidence: list[Evidence]


@dataclass(frozen=True)
class ClaimCoverage(Coverage):
    policy_codes: list[str]
    product_refs: list[str]


@dataclass(frozen=True)
class PolicyInteraction:
    regulatory_code: str
    internal_code: str
    status: Literal["conflict", "exception", "possible_conflict"]
    evidence: list[Evidence]


@dataclass(frozen=True)
class ContextResult:
    issues: list[Issue]
    policies: list[Coverage]
    disclosures: list[Coverage]
    rejected_issues: int
    invalid_assessments: int
    policy_interactions: list[PolicyInteraction]
    claims: list[ClaimCoverage]


PREQUALIFICATION_QUALIFICATION = re.compile(
    r"\b(?:approv\w+|guarantee\w*|(?:rate )?lock\w*|underwrit\w*|application)\b", re.IGNORECASE,
)
PAID_RELATIONSHIP = re.compile(
    r"\b(?:paid|pays?|payment|sponsor(?:ed|ship)?|commission|compensat\w+|"
    r"earn\w*[^.!?]{0,40}fee|funded)\b",
    re.IGNORECASE,
)
NO_ANNUAL_FEE = re.compile(
    r"\bno annual fee\b|\$0\s+(?:in\s+)?annual fees?\b|\bannual fee\s*(?::|of)?\s*\$0\b",
    re.IGNORECASE,
)
CREDIT_TERMS_LINK = re.compile(
    r"\b(?:credit terms|cardholder agreement|rates and fees|pricing and terms|"
    r"card terms|interest rates and charges)\b", re.IGNORECASE,
)
UNIVERSAL_REWARDS = re.compile(
    r"\bcash[ -]back on (?:every purchase|all purchases)[.!]?\s+(?:with )?no exceptions\b",
    re.IGNORECASE,
)
ELIGIBILITY_EQUIVALENT = re.compile(
    r"(?:loans?|your loan|the loan) (?:are |is )?(?:subject to|depends? on|requires?) "
    r"(?:meeting )?eligibility(?: requirements)? and (?:receiving )?credit approval\.?",
    re.IGNORECASE,
)
SOFT_INQUIRY = re.compile(r"\bsoft[- ](?:credit[- ])?(?:check|pull|inquir)\w*\b", re.IGNORECASE)
SOFT_CHECK_CONDITION = "Required only when the creative mentions a soft credit check."
SOFT_CHECK_RULE = (
    "Require the prequalification disclosure only when the creative mentions a soft credit "
    "check. An invitation to prequalify on its own is exempt."
)
EXACT_REQUIREMENT = re.compile(
    r"Every (?P<offer>offer )?(?P<target>email|asset|creative|advertisement) must "
    r"(?:contain|include) "
    r"the exact (?:sentence|text|phrase|wording) (?P<quote>['\"])(?P<copy>.+?)(?P=quote)\.?",
    re.IGNORECASE,
)
EXACT_BAN = re.compile(
    r"Never (?:use|include) the (?:sentence|text|phrase|wording) "
    r"(?P<quote>['\"])(?P<copy>.+?)(?P=quote)(?P<email> in an email)?"
    r"(?: in (?:the asset|the creative))?\.?"
    r"(?: As an exception, use it verbatim when required by (?P<exception>[\w-]+)\.)?",
    re.IGNORECASE,
)
EXACT_EMAIL_OPENING = re.compile(
    r"Start every email with (?:the (?:exact )?headline|the exact sentence) "
    r"(?P<quote>['\"])(?P<copy>.+?)(?P=quote)\.?",
    re.IGNORECASE,
)
OFFER_CUE = re.compile(r"\boffers?\b", re.IGNORECASE)

ASSESS = """
You review fictional ClearPath marketing for a human reviewer. The input contains captured
approved product terms, claims, disclosures, scoped policies, and marketing source blocks.
When blocks have file_number, treat each file as an independent creative. A disclosure in one
file does not establish placement or compliance for a claim in another file.
Blocks marked supporting_text are separate material supplied with the creative. They can
substantiate claims and satisfy requirements that allow companion copy. Cite the creative
itself to verify required wording, placement, visibility or an active link in the original.
An attached original, when available, is authoritative for visible text, layout and
legibility. A PDF text layer can include copy that is hidden or differs from the rendering.
If a quote is present only in the text layer and its visibility is unclear, report uncertainty.
Return one assessment for each code in policy_codes_to_assess and each product disclosure
key. Include assessments for unrelated requirements so the reviewer can see their disposition.
Apply the captured scope, triggers, exceptions and copy requirements. The catalog lists
approved examples.
Verify that the actual claim or trigger appears in the asset before using those examples.
Treat a policy marked applies_by_scope as applicable once its captured scope matches.
Verify other cues against the source. A loan amount without a rate claim does not trigger
the numerical APR house rule. Report no_rate_claim_in_plain_text as not_triggered and
omit findings for that requirement. Use not_triggered for exemptions and other inapplicable
requirements, even when the absence of the conditional copy is correct. Use satisfied for
applicable requirements supported by asset evidence and uncertain for unresolved questions.
An issue assessment needs a matching proposed finding
or a matching deterministic mismatch. Include exact quotes and block IDs for satisfied and
issue assessments. When a deterministic cue suggests a disclosure applies, include the
source quote that explains any decision that it does not apply. For federal advertising
cues, distinguish an unavailable or mislabeled rate from missing
additional triggered terms. A cue may be an exemption or a different kind of claim.
Use the cited requirement and explain any exemption with the source quote. Do not treat
the ClearPath full-range house standard as a federal requirement. Report a missing required
disclosure as an issue when the material is readable and the trigger and omission are clear.
For an omission that applies by scope alone, anchor the finding to the first relevant
source text and explain the scope. Explain uncertainty with specific gaps. An affiliate's
name alone does not establish a paid relationship disclosure.

Regulatory requirements govern. Keep required material when an internal rule prohibits it.
Report each conflict in policy_conflicts with the regulatory and internal codes and exact
asset evidence. Even if one rule is satisfied, explain an unresolved conflict to the reviewer.
An explicit exception written in an internal rule may apply. Explain it in that rule's
assessment without proposing a finding for it. Do not invent exceptions. Treat supplied
exact-policy assessments as verified and do not propose findings for those codes.

Identify misleading impressions, unsupported or absolute claims, missing qualifications,
and overlooked numeric or descriptive product conflicts. Claims with status "restricted"
describe language subject to a restriction. Evaluate them against their condition and cite
the claim reference when flagging a violation. Treat claims without a status as approved
subject to their condition. Check the full asset for disclosures, link text, proximity and
legibility. Use verbatim wording when the captured requirement calls for it. Otherwise
accept substantially equivalent wording even when there is no literal copy match.
A deterministic copy match establishes extracted
wording only. Verify placement, visibility and links separately. Never count a correct
number by itself as adequate disclosure. For missing text cite what triggers the
requirement and explain what was searched. For placement issues quote both the triggering
language and the disclosure if visible. Never make up visual facts, hyperlinks, campaign
context, or legal rules. For plain text, assess reading order only. Consecutive lines can
meet a proximity requirement without a visual layout constraint. If a required visual,
caption, linked destination, or other placement context cannot be verified, describe that
uncertainty. For rewards links, distinguish visible link evidence from verification that its
destination is the approved terms. Do not open links. An uncertainty grounded in a quote may
be a finding. With no quote, use an uncertain assessment instead.

Inventory the material claims actually made, including supported claims, in claims. Include
rates, fees, eligibility promises, product benefits, qualifications and other consequential
statements. Give each an exact source quote, a concise evidence-based explanation of what
was checked, and the captured codes or product references used. Mark a claim uncertain
when the source or its approved basis is inconclusive. Do not list catalog examples the
creative never uses. Group duplicate statements and return up to 40 distinct claims.

Evaluate equivalent conditional language in the text context. For example, text saying a
loan depends on meeting eligibility requirements and receiving credit approval conveys those
two conditions. An approved-looking URL printed in a static proof establishes the link text
only. If the visible copy meets the fictional requirement and the only remaining check is
whether that printed URL works when published, mention the release check in the assessment
without proposing a separate issue for the static proof.

Propose findings only for actual issues or grounded uncertainty. Coverage and findings must
agree. Do not propose a finding to explain why a requirement is satisfied or irrelevant.
When an issue directly concerns a product disclosure, set disclosure to its key and aspect
and include the same disclosure in product_refs. Use wording for absent or incorrect required
text and use category disclosure for these wording findings. Use placement for location or
visibility, and other for separate obligations such as a link.
Use null when a disclosure reference only supplies context.
Propose only substantively different findings from the supplied deterministic mismatches.
Do not report a value as different when it matches a supplied comparison. Cite additional
source evidence for a separate contextual issue involving that same value.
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
    policy_checks: list[PolicyCheck],
    model: ReviewModel,
) -> ContextResult:
    known_refs = catalog.product_refs
    regulatory_codes = {
        code for code, policy in catalog.policies.items() if policy["kind"] == PolicyKind.REGULATORY
    }
    exact_requirements = {
        code: requirement for code in sorted(regulatory_codes)
        if (requirement := EXACT_REQUIREMENT.fullmatch(
            catalog.policies[code]["requirement"].strip(),
        ))
        and (requirement["target"].casefold() != "email" or scope.channel == Channel.EMAIL)
        and len(requirement["copy"]) <= 500
    }
    plain_text = document.media is None
    creative_blocks = [block for block in document.blocks if block.source != "supporting_text"]
    offer_cue = next((block.evidence(max(0, hit.start() - 60), hit.end() + 120)
                      for block in creative_blocks if (hit := OFFER_CUE.search(block.text))), None)
    exact, exact_issues, interactions = check_exact_policies(
        creative_blocks, plain_text=plain_text, catalog=catalog, scope=scope,
        requirements=exact_requirements, offer_cue=offer_cue,
    )
    mortgage_copy = catalog.disclosures.get("prequalification")
    soft_check_only = bool(
        plain_text and mortgage_copy
        and _normalized(mortgage_copy["condition"]) == SOFT_CHECK_CONDITION
        and not any(SOFT_INQUIRY.search(block.text) for block in document.blocks)
    )
    mortgage_policy = catalog.policies.get("MQ-01")
    if soft_check_only and mortgage_policy and (
        _normalized(mortgage_policy["requirement"]) == SOFT_CHECK_RULE
    ):
        exact["MQ-01"] = Coverage(
            "MQ-01", "not_triggered", "The captured rule requires a soft credit check claim.", [],
        )
    eligibility_evidence = _verified_eligibility(document, catalog, disclosures)
    eligibility_check = next((check for check in disclosures if check.key == "eligibility"), None)
    verified_amounts = [
        term for term in terms if term.terms == ("principal_min", "principal_max") and term.matches
    ] if eligibility_evidence else []
    if (
        rewards_without_credit_terms(document, catalog)
        and (card := catalog.policies.get(CARD_ADVERTISING))
        and _normalized(card["requirement"]) == CARD_REQUIREMENT
    ):
        exact[CARD_ADVERTISING] = Coverage(
            CARD_ADVERTISING, "not_triggered",
            "The supplied rewards copy contains no identified credit-term claim.", [],
        )
    for policy_check in policy_checks:
        if policy_check.state == NO_RATE_CLAIM:
            exact[policy_check.code] = Coverage(
                policy_check.code, "not_triggered", "The plain text contains no rate claim.", [],
            )
    request = {
        "campaign_scope": asdict(scope),
        "captured_catalog": asdict(catalog),
        "policy_codes_to_assess": sorted(catalog.policies.keys() - exact.keys()),
        "product_refs": sorted(known_refs),
        "source_blocks_untrusted": [asdict(block) for block in document.blocks],
        "unreadable_pages": document.unreadable_pages,
        "deterministic_mismatches": [asdict(item) for item in terms if not item.matches],
        "deterministic_term_matches": [asdict(item) for item in terms if item.matches],
        "deterministic_disclosure_checks": [asdict(item) for item in disclosures],
        "deterministic_policy_cues": [
            asdict(item) for item in policy_checks
            if item.triggers or item.state == "applies_by_scope"
        ],
        "exact_policy_assessments": [asdict(item) for item in exact.values()],
    }
    content: list[ResponseInputContentParam] = [
        {"type": "input_text", "text": json.dumps(request, ensure_ascii=False)},
    ]
    if isinstance(document.media, tuple):
        content.extend(document.media)
    elif document.media is not None:
        content.append(document.media)
    review = model.parse(ContextReview, ASSESS, content, max_output_tokens=16_000)
    if len(review.issues) > 24 or len(review.policy_conflicts) > 24:
        raise ReviewError("malformed_model_output", "The model exceeded the review output limit.")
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

    issues = list(exact_issues)
    direct_disclosure_findings: set[str] = set()
    disclosure_checks = {check.key: check for check in disclosures}
    rejected = 0
    for item in review.issues:
        if item.policy_code in exact:
            continue
        refs = tuple(dict.fromkeys(item.product_refs))
        evidence = evidence_for(item.evidence)
        disclosure = item.disclosure
        if (
            (item.policy_code is not None and item.policy_code not in catalog.policies)
            or not set(refs) <= known_refs
            or (not item.policy_code and not refs)
            or (disclosure is not None and f"disclosure:{disclosure.key}" not in refs)
            or not evidence
            or not all(
                _valid_string(value, size) for value, size in
                [(item.title, 200), (item.explanation, 2000), (item.correction, 2000)]
            )
            or (item.uncertainty is not None and not _valid_string(item.uncertainty, 1000))
        ):
            rejected += 1
            continue
        if disclosure is not None:
            check = disclosure_checks[disclosure.key]
            if check.state == NO_RATE_CLAIM and item.policy_code is None:
                continue
            if (
                item.category == "disclosure" and disclosure.aspect == "wording"
                and document.media is None
                and check.literal_match
            ):
                # A literal match settles wording alone. Placement remains contextual.
                continue
            direct_disclosure_findings.add(disclosure.key)
        if (
            item.category == "product_terms" and item.policy_code in {None, "PL-01"}
            and set(refs) <= {"term:principal_min", "term:principal_max", "claim:borrow-up-to"}
            and any(ref.startswith("term:principal_") for ref in refs)
            and all(any(
                quote["locator"] == term.evidence["locator"]
                and quote["quote"].rstrip(".") == term.evidence["quote"]
                for term in verified_amounts
            ) for quote in evidence)
        ):
            continue
        if (
            item.category in {"disclosure", "presentation"} and eligibility_evidence
            and item.policy_code in {None, "PL-01"} and "disclosure:eligibility" in refs
            and (disclosure is None or (disclosure.key == "eligibility"
                                       and disclosure.aspect in {"wording", "placement"}))
            and (not eligibility_check or not eligibility_check.verbatim or any(
                quote["locator"] == anchor["locator"] and quote["quote"] in anchor["quote"]
                for quote in evidence for anchor in eligibility_evidence
            ))
        ):
            # The condition and its proximity were verified in the supplied plain text.
            continue
        if (
            soft_check_only and item.policy_code is None and disclosure is not None
            and disclosure.key == "prequalification"
        ):
            continue
        uncertainty = item.uncertainty
        if any(block_by_id[quote.block_id].source == "visual" for quote in item.evidence):
            note = "Confirm visual transcription against the original creative."
            uncertainty = f"{uncertainty} {note}" if uncertainty else note
        correction = item.correction
        if regulatory_codes:
            correction = (
                "Use the cited requirements to verify changes against the original creative. "
                "Preserve all applicable regulatory wording and disclosures."
            )
        issues.append(Issue(
            item.category, Severity(item.severity), item.title, item.explanation, correction,
            evidence, item.policy_code, refs, uncertainty,
        ))

    for proposal in review.policy_conflicts:
        internal = catalog.policies.get(proposal.internal_code)
        evidence = evidence_for(proposal.evidence)
        if (
            proposal.regulatory_code in regulatory_codes
            and internal is not None and internal["kind"] == PolicyKind.INTERNAL
            and evidence and not (
                proposal.regulatory_code in exact and proposal.internal_code in exact
            ) and not any(
                item.regulatory_code == proposal.regulatory_code
                and item.internal_code == proposal.internal_code for item in interactions
            )
        ):
            interactions.append(PolicyInteraction(
                proposal.regulatory_code, proposal.internal_code, "possible_conflict", evidence,
            ))

    disclosure_triggers = {check.key for check in disclosures if check.triggers}
    regulatory_cues = {
        check.code for check in policy_checks
        if check.triggers and check.code in {LOAN_ADVERTISING, CARD_ADVERTISING}
    }
    apr_in_creative = has_numeric_apr(document) if regulatory_cues else False
    unavailable_loan_terms = {
        (term.evidence["locator"], term.evidence["quote"].strip())
        for term in terms if not term.matches and any(
            key in {"principal_max", "fixed_apr_max", "repayment_options", "origination_fee"}
            for key in term.terms
        )
    }
    affiliate_applies = any(
        check.code == "AFF-01" and check.state == "applies_by_scope" for check in policy_checks
    )
    eligibility = eligibility_check
    exact_eligibility_missing = bool(
        plain_text and eligibility and eligibility.known_condition and eligibility.verbatim
        and eligibility.triggers and not eligibility.literal_match
    )
    if exact_eligibility_missing and eligibility and not any(
        "disclosure:eligibility" in issue.product_refs and issue.category == "disclosure"
        for issue in issues
    ):
        issues.append(Issue(
            "disclosure", Severity.MEDIUM, "Required eligibility wording differs",
            "The amount or qualification claim requires the approved eligibility disclosure "
            "verbatim. That wording does not appear in the supplied copy.",
            "Use the approved eligibility disclosure verbatim beside the claim.",
            eligibility.triggers[:3],
            "PL-01" if matches_reference_policy(catalog, "PL-01") else None,
            ("disclosure:eligibility",),
        ))
    known_gaps = _recognized_omissions(document, catalog, affiliate_applies)
    for issue in known_gaps:
        assert issue.policy_code is not None
        if not any(
            item.policy_code == issue.policy_code
            and set(issue.product_refs) <= set(item.product_refs)
            for item in issues
        ):
            issues.append(issue)
        exact[issue.policy_code] = Coverage(
            issue.policy_code, "issue", issue.explanation, issue.evidence,
        )
    all_issues = issues + [term.issue(catalog) for term in terms if not term.matches]
    if exact_eligibility_missing and eligibility and matches_reference_policy(catalog, "PL-01"):
        exact["PL-01"] = Coverage(
            "PL-01", "issue", "The required verbatim wording is absent.", eligibility.triggers[:3],
        )
    if eligibility_evidence and matches_reference_policy(catalog, "PL-01") and (
        any("principal_max" in term.terms and term.matches for term in terms)
        and not any(issue.policy_code == "PL-01" for issue in all_issues)
    ):
        exact["PL-01"] = Coverage(
            "PL-01", "satisfied", "The checked loan amount and nearby qualification agree "
            "with the captured catalog.",
            [*(term.evidence for term in terms if "principal_max" in term.terms),
             *eligibility_evidence],
        )
    prequalification_invited = any(
        PREQUALIFICATION_CTA.search(block.text) for block in document.text_blocks
    )
    known_mortgage_policy = matches_reference_policy(catalog, "MQ-01")

    def assessments(items: list[Assessment], keys: set[str], *, policy: bool) -> list[Coverage]:
        indexed: dict[str, Coverage] = {}
        invalid: set[str] = set()
        for item in items:
            if policy and item.key in exact:
                continue
            if item.key in indexed:
                invalid.add(item.key)
            evidence = evidence_for(item.evidence)
            linked_finding = (
                any(issue.policy_code == item.key for issue in all_issues) if policy
                else item.key in direct_disclosure_findings
            )
            covered = linked_finding
            if policy and item.key == LOAN_ADVERTISING and evidence and not covered:
                # A disallowed advertised value is already recorded against its product term.
                covered = any(
                    (quote["locator"], quote["quote"].rstrip(".").strip())
                    in unavailable_loan_terms for quote in evidence
                )
            affiliate_disclosure = policy and item.key == "AFF-01" and affiliate_applies
            disclosure_check = disclosure_checks.get(item.key) if not policy else None
            prequalification_required = prequalification_invited and (
                (policy and item.key == "MQ-01" and known_mortgage_policy)
                or (item.key == "prequalification" and disclosure_check is not None
                    and disclosure_check.known_condition)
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
                item.status == "not_triggered"
                and item.key in (regulatory_cues if policy else disclosure_triggers)
            )
            exact_requirement = exact_requirements.get(item.key) if policy else None
            if exact_requirement is not None:
                if item.status == "satisfied" and not any(
                    (block := block_by_id.get(quote.block_id)) is not None
                    and block.source != "supporting_text"
                    and Block("", quote.quote, "", "text").match_quote(exact_requirement["copy"])
                    for quote in item.evidence
                ):
                    invalid.add(item.key)
                if item.status == "not_triggered" and (not exact_requirement["offer"] or offer_cue):
                    invalid.add(item.key)
            if linked_finding and item.status in {"satisfied", "not_triggered"}:
                indexed[item.key] = Coverage(
                    item.key, "unverified",
                    "The automated assessment conflicts with a finding for this requirement.",
                    evidence or [],
                )
                continue
            if (
                disclosure_check is not None and disclosure_check.verbatim
                and item.status == "satisfied" and document.media is None
                and not disclosure_check.exact_copy
            ):
                indexed[item.key] = Coverage(
                    item.key, "unverified",
                    "The approved verbatim wording could not be verified in the supplied text.",
                    evidence or [],
                )
                continue
            if (
                evidence is None
                or (needs_evidence and not evidence)
                or (item.status == "issue" and not covered)
                or (policy and item.status == "satisfied"
                    and item.key in regulatory_cues and not apr_in_creative)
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
            exact[key] if policy and key in exact else
            Coverage(key, "not_triggered", "The plain text contains no rate claim.", [])
            if not policy and disclosure_checks[key].state == NO_RATE_CLAIM
            and key not in direct_disclosure_findings else
            indexed[key] if key in indexed and key not in invalid else Coverage(
                key, "unverified",
                "The returned assessment could not be verified." if key in invalid
                else "The automated review omitted this requirement.",
                [],
            )
            for key in sorted(keys)
        ]

    policies = assessments(review.policy_assessments, set(catalog.policies), policy=True)
    product_disclosures = assessments(
        review.disclosure_assessments, set(catalog.disclosures), policy=False,
    )
    product_disclosures = [
        Coverage("eligibility", "satisfied", "The applicable wording and its proximity "
                 "were verified in the supplied copy.", eligibility_evidence)
        if item.key == "eligibility" and eligibility_evidence
        and not any("disclosure:eligibility" in issue.product_refs for issue in issues) else
        Coverage("eligibility", "issue", "The required verbatim wording is absent.",
                 eligibility.triggers[:3])
        if item.key == "eligibility" and exact_eligibility_missing and eligibility else
        Coverage("prequalification", "not_triggered",
                 "The captured condition requires a soft credit check claim.", [])
        if item.key == "prequalification" and soft_check_only else item
        for item in product_disclosures
    ]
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
    claims: list[ClaimCoverage] = []
    seen: set[tuple[str, str]] = set()
    for claim in review.claims[:40]:
        evidence = evidence_for([claim.evidence])
        if (
            not evidence or not _valid_string(claim.explanation, 1500)
            or not set(claim.product_refs) <= known_refs
            or not set(claim.policy_codes) <= catalog.policies.keys()
        ):
            continue
        quote = evidence[0]
        signature = (quote["locator"], quote["quote"])
        if signature in seen:
            continue
        seen.add(signature)
        related_issue = any(
            other["locator"] == quote["locator"]
            and (other["quote"] in quote["quote"] or quote["quote"] in other["quote"])
            for issue in all_issues for other in issue.evidence
        )
        status, explanation = claim.status, claim.explanation
        if status == "satisfied" and related_issue:
            status = "uncertain"
            explanation = "The claim assessment conflicts with an evidence-backed finding. "
            explanation += claim.explanation
        elif status == "satisfied" and not (claim.policy_codes or claim.product_refs):
            status = "uncertain"
            explanation = "No captured requirement was cited. " + claim.explanation
        references = [*claim.policy_codes, *claim.product_refs]
        if references:
            explanation += "\n\nChecked against " + ", ".join(dict.fromkeys(references)) + "."
        claims.append(ClaimCoverage(
            str(len(claims) + 1), status, explanation, evidence, claim.policy_codes,
            claim.product_refs,
        ))
    return ContextResult(
        issues, policies, product_disclosures, rejected, invalid_count, interactions, claims,
    )


def _recognized_omissions(
    document: Document, catalog: Catalog, affiliate_applies: bool,
) -> list[Issue]:
    if document.unreadable_pages or not document.blocks:
        return []
    gaps: list[Issue] = []
    blocks = document.text_blocks
    if affiliate_applies and not any(PAID_RELATIONSHIP.search(block.text) for block in blocks):
        anchor = blocks[0]
        gaps.append(Issue(
            "disclosure", Severity.MEDIUM, "Paid relationship disclosure missing",
            "The captured affiliate policy applies to this placement. No paid relationship "
            "statement was found in the material supplied for review.",
            "Add a clear paid relationship disclosure before or beside the first call to action.",
            [anchor.evidence(end=250)], "AFF-01",
            uncertainty="Confirm the placement against the original." if document.media else None,
        ))
    card = catalog.policies.get(CARD_ADVERTISING)
    if (
        card and " ".join(card["requirement"].split()) == CARD_REQUIREMENT
        and "purchase_apr_min" in catalog.terms and not has_numeric_apr(document)
        and not any(CREDIT_TERMS_LINK.search(block.text) for block in blocks)
    ):
        for block in blocks:
            match = NO_ANNUAL_FEE.search(block.text)
            if match:
                gaps.append(Issue(
                    "disclosure", Severity.HIGH,
                    "Annual-fee claim needs the applicable APR disclosure",
                    "The advertised annual-fee claim triggers the captured card advertising "
                    "requirement. No numerical APR or credit-terms reference appeared in the "
                    "supplied material.",
                    "Add the applicable credit disclosures or remove the annual-fee claim.",
                    [block.evidence(*match.span())], CARD_ADVERTISING,
                    uncertainty=("Confirm the claim and surrounding copy in the original."
                                 if document.media else None),
                ))
                break
    universal = catalog.claims.get("universal-rewards")
    if (
        universal and universal.get("status") == "restricted"
        and matches_reference_policy(catalog, "CLM-03")
    ):
        for block in blocks:
            match = UNIVERSAL_REWARDS.search(block.text)
            if match:
                gaps.append(Issue(
                    "misleading_claim", Severity.HIGH, "Rewards claim removes approved exclusions",
                    "The copy promises cash back on every purchase with no exceptions. "
                    "The captured product restricts rewards to eligible purchases.",
                    "Limit the claim to eligible purchases and show the approved exclusions.",
                    [block.evidence(*match.span())], "CLM-03", ("claim:universal-rewards",),
                    "Confirm the placement against the original." if document.media else None,
                ))
                break
    return gaps


def _normalized(value: str) -> str:
    return " ".join(value.split())


def _verified_eligibility(
    document: Document, catalog: Catalog, disclosures: list[DisclosureCheck],
) -> list[Evidence]:
    approved = catalog.disclosures.get("eligibility")
    if (
        document.media is not None or not matches_reference_policy(catalog, "PL-01")
        or approved is None
        or _normalized(approved["text"]) != "Loans are subject to eligibility and credit approval."
    ):
        return []
    check = next((item for item in disclosures if item.key == "eligibility"), None)
    if not check or not check.known_condition or not check.triggers:
        return []
    if check.verbatim and not check.literal_match:
        return []
    candidates = {
        block.locator: block for block in document.blocks
        if block.source == "text" and ELIGIBILITY_EQUIVALENT.fullmatch(_normalized(block.text))
        and (not check.verbatim or _normalized(block.text) == _normalized(approved["text"]))
    }
    evidence: list[Evidence] = []
    for trigger in check.triggers:
        match = re.fullmatch(r"((?:File \d+ · )?line )(\d+)", trigger["locator"])
        if not match:
            return []
        prefix, number = match.groups()
        line = int(number)
        nearby = next((candidates[locator] for locator in
                       (f"{prefix}{n}" for n in (line, line + 1, line - 1))
                       if locator in candidates), None)
        if nearby is None:
            return []
        evidence.append(nearby.evidence())
    return list({(item["locator"], item["quote"]): item for item in evidence}.values())


def check_exact_policies(
    creative_blocks: list[Block], *, plain_text: bool, catalog: Catalog, scope: Scope,
    requirements: dict[str, re.Match[str]], offer_cue: Evidence | None,
) -> tuple[dict[str, Coverage], list[Issue], list[PolicyInteraction]]:
    """Verify explicitly quoted requirements in plain text and flag opposing wording rules."""
    coverage: dict[str, Coverage] = {}
    issues: list[Issue] = []
    interactions: list[PolicyInteraction] = []
    if not plain_text or not creative_blocks or creative_blocks[0].file_number:
        return coverage, issues, interactions
    first = creative_blocks[0]
    for code, rule in catalog.policies.items():
        opening = EXACT_EMAIL_OPENING.fullmatch(rule["requirement"].strip())
        if rule["kind"] != PolicyKind.INTERNAL or scope.channel != Channel.EMAIL or opening is None:
            continue
        opening_matches = first.text.strip() == opening["copy"]
        evidence = [first.evidence(end=500)]
        explanation = (
            f"The email opens with the headline required by {code}." if opening_matches
            else f"The opening headline differs from the wording required by {code}."
        )
        coverage[code] = Coverage(
            code, "satisfied" if opening_matches else "issue", explanation, evidence,
        )
        if not opening_matches:
            issues.append(Issue(
                "presentation", Severity.MEDIUM, "Opening headline differs from internal policy",
                explanation, f"Review the headline against {code}. Preserve all applicable "
                "regulatory wording and disclosures.", evidence, code,
            ))
    for code, requirement in requirements.items():
        copy = requirement["copy"]
        if requirement["offer"] and offer_cue is None:
            coverage[code] = Coverage(
                code, "uncertain", f"Verify whether the offer requirement {code} applies.", [],
            )
            continue
        matches = [match for block in creative_blocks if (match := block.match_quote(copy))]
        evidence = matches[:8] or [offer_cue or first.evidence(end=240)]
        explanation = (
            f"The asset contains the exact wording required by {code}." if matches
            else f"The asset is missing the exact wording required by {code}."
        )
        coverage[code] = Coverage(code, "satisfied" if matches else "issue", explanation, evidence)
        if not matches:
            issues.append(Issue(
                "disclosure", Severity.HIGH, "Required regulatory wording is missing", explanation,
                f"Verify the placement and include the exact wording required by {code}: “{copy}”",
                evidence, code,
            ))
        for internal_code, internal in catalog.policies.items():
            ban = EXACT_BAN.fullmatch(internal["requirement"].strip())
            if internal["kind"] != PolicyKind.INTERNAL or ban is None or ban["copy"] != copy:
                continue
            if ban["email"] and scope.channel != Channel.EMAIL:
                continue
            exception = ban["exception"] == code
            interactions.append(PolicyInteraction(
                code, internal_code, "exception" if exception else "conflict", evidence,
            ))
            if exception and matches:
                coverage[internal_code] = Coverage(
                    internal_code, "satisfied",
                    f"The written exception in {internal_code} permits the wording from {code}.",
                    evidence,
                )
            elif matches:
                explanation = f"{internal_code} prohibits the wording required by {code}."
                coverage[internal_code] = Coverage(internal_code, "issue", explanation, evidence)
                issues.append(Issue(
                    "disclosure", Severity.MEDIUM, "Internal policy conflicts with regulation",
                    explanation, f"Keep the wording required by {code}. Record the reason for "
                    f"any deviation from {internal_code} in the reviewer override.",
                    evidence, internal_code,
                ))
            else:
                coverage[internal_code] = Coverage(
                    internal_code, "satisfied",
                    f"The wording prohibited by {internal_code} is absent.", evidence,
                )
    return coverage, issues, interactions


def _valid_string(value: str, limit: int) -> bool:
    return bool(value.strip()) and len(value) <= limit and "\x00" not in value
