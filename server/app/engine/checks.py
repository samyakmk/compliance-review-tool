"""Deterministic comparisons for explicit terms and exact disclosure wording."""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal

from app.engine.advertising import (
    AFFILIATE_REQUIREMENT,
    APPROVAL_REQUIREMENT,
    APR_RANGE_REQUIREMENT,
    CARD_ADVERTISING,
    CARD_REQUIREMENT,
    CARD_REWARDS_REQUIREMENT,
    CREDIT_INQUIRY_REQUIREMENT,
    DISCLOSURE_CONDITIONS,
    LEGACY_APR_RANGE_REQUIREMENT,
    LEGACY_PREQUALIFICATION_REQUIREMENT,
    LOAN_ADVERTISING,
    LOAN_REQUIREMENT,
    LOAN_TERMS_REQUIREMENT,
    PREQUALIFICATION_REQUIREMENT,
)
from app.engine.types import Block, Catalog, Document, Issue
from app.models import Category, Evidence, OrganizationKind, Severity

NUMBER = r"\d{1,4}(?:\.\d{1,5})?"
PERCENT = rf"{NUMBER}\s*%"
DOLLARS = (
    r"\$\s*(?:\d{1,3}(?:,\d{3})+|\d{1,9})(?:\.\d{1,2})?"
    r"(?!\d|[.,]\d)(?:\s*[kK]\b)?"
)
LIMIT = r"as low as|as high as|starting at|up to|from"
APR_LABEL = r"(?:annual percentage rates?|APRs?)"
APR = re.compile(
    rf"\b(?:(?P<type>fixed|variable)\s+)?"
    rf"(?:(?P<before>(?:purchase\s+)?{APR_LABEL})\b\s*(?:of\s+|is\s+|ranges?\s+|:\s*)?)?"
    rf"(?:(?P<limit>{LIMIT})\s+)?"
    rf"(?<![\d.])(?P<first>{PERCENT})"
    rf"(?:\s*(?:[-–—]|to)\s*(?P<last>{PERCENT}))?"
    rf"(?:\s*(?P<after>(?:fixed\s+|variable\s+)?(?:purchase\s+)?{APR_LABEL})\b)?",
    re.IGNORECASE,
)
LOAN_AMOUNT = re.compile(
    rf"\b(?:borrow|(?:personal )?loan(?:\s+amounts?)?(?:\s+range)?(?:\s+of)?)"
    rf"\s*(?:(?P<limit>{LIMIT})\s+)?(?P<first>{DOLLARS})"
    rf"(?:\s*(?:[-–—]|to)\s*(?P<last>{DOLLARS}))?",
    re.IGNORECASE,
)
REWARDS = re.compile(rf"(?P<value>{PERCENT})\s+cash[ -]back\b", re.IGNORECASE)
REPAYMENT = re.compile(
    r"\b(?:repayment(?:\s+(?:options?|terms?))?|repay(?:\s+over)?)"
    r"\s*(?:of |in |: *)?(?P<values>\d{1,4}(?:(?:\s*[,/]\s*|,?\s+(?:or|and)\s+)\d{1,4})*)"
    r"[- ]months?\b",
    re.IGNORECASE,
)
VALIDITY = re.compile(
    r"\b(?:estimates?|pre[ -]?qualification)\b[^.!?\n]{0,60}?"
    r"\bvalid\s+for\s+(?:up to\s+)?(?P<value>\d{1,4})\s+days\b",
    re.IGNORECASE,
)
ELIGIBILITY = re.compile(
    r"\b(?:apply(?: now| today| for (?:a|your) loan)|check (?:your )?eligibility|"
    r"see if you qualify|you (?:pre[ -]?)?qualify|guaranteed approval)\b",
    re.IGNORECASE,
)
REWARDS_TRIGGER = re.compile(r"\b(?:cash[ -]back|earn rewards)\b", re.IGNORECASE)
MORTGAGE_TRIGGER = re.compile(r"\bpre[ -]?qualif(?:y|ication|ying|ied)\b", re.IGNORECASE)
PREQUALIFICATION_CTA = re.compile(r"\bget\s+pre[ -]?qualified\b", re.IGNORECASE)

BORROWING_RATE = re.compile(
    rf"(?:\b(?:interest|finance[- ]charge)\s+rate\s*(?:of\s+|:\s*)?{PERCENT}"
    rf"|{PERCENT}\s+(?:annual\s+)?interest(?:\s+rate)?\b)",
    re.IGNORECASE,
)
RATE_LANGUAGE = re.compile(
    r"[%％‰]|\b(?:aprs?|a\.p\.r\.?|rates?|interest|percent\w*|cent|points?|"
    r"fixed|variable|floating|basis|yield\w*|per|prime|spread|benchmark|margin|"
    r"annual\w*|monthly|compound\w*)\b|\d\s*[:/]\s*\d|\d+\.\d+",
    re.IGNORECASE,
)
NO_RATE_CLAIM = "no_rate_claim_in_plain_text"
LOAN_AD_TRIGGER = re.compile(
    rf"(?:\b\d+(?:[- ](?:monthly|weekly|biweekly))?[- ]payments?\b"
    rf"|\b\d+[- ](?:months?|years?)\b"
    rf"|{DOLLARS}\s*(?:a|per|/)\s*month\b"
    rf"|{DOLLARS}\s+(?:monthly payment|finance charge|origination fee|down payment)\b"
    rf"|(?:monthly payment|finance charge|origination fee|down payment)\s+(?:of\s+)?{DOLLARS})",
    re.IGNORECASE,
)
CARD_AD_TRIGGER = re.compile(
    r"\b(?:annual|membership|participation)\s+fees?\b"
    r"|\b(?:balance transfer|cash advance|foreign transaction)\s+fees?\b"
    r"|\b(?:introductory|promotional|penalty)\s+APRs?\b",
    re.IGNORECASE,
)
REGULATORY_TRIGGERS = {
    LOAN_ADVERTISING: (LOAN_REQUIREMENT, LOAN_AD_TRIGGER),
    CARD_ADVERTISING: (CARD_REQUIREMENT, CARD_AD_TRIGGER),
}

POLICY_TRIGGERS = {
    "CLM-02": ELIGIBILITY,
    "DSC-01": APR,
    "PL-01": re.compile(
        f"{LOAN_AMOUNT.pattern}|{REPAYMENT.pattern}|{ELIGIBILITY.pattern}", re.IGNORECASE,
    ),
    "CLM-03": REWARDS_TRIGGER,
    "MQ-01": MORTGAGE_TRIGGER,
    "MQ-02": re.compile(r"\b(?:soft|hard) (?:credit )?(?:inquiry|check|pull)\b", re.IGNORECASE),
}
REFERENCE_REQUIREMENTS = {
    "CLM-02": (APPROVAL_REQUIREMENT,),
    "DSC-01": (APR_RANGE_REQUIREMENT, LEGACY_APR_RANGE_REQUIREMENT),
    "PL-01": (LOAN_TERMS_REQUIREMENT,),
    "CLM-03": (CARD_REWARDS_REQUIREMENT,),
    "MQ-01": (PREQUALIFICATION_REQUIREMENT, LEGACY_PREQUALIFICATION_REQUIREMENT),
    "MQ-02": (CREDIT_INQUIRY_REQUIREMENT,),
    "AFF-01": (AFFILIATE_REQUIREMENT,),
}
REFERENCE_CATEGORIES = {
    "PL-01": Category.PERSONAL_LOAN,
    "CLM-03": Category.CREDIT_CARD,
    "MQ-01": Category.MORTGAGE_PREQUALIFICATION,
    "MQ-02": Category.MORTGAGE_PREQUALIFICATION,
}

DISCLOSURES = {
    Category.PERSONAL_LOAN: {
        "rate-qualification": APR,
        "eligibility": re.compile(f"{LOAN_AMOUNT.pattern}|{ELIGIBILITY.pattern}", re.IGNORECASE),
    },
    Category.CREDIT_CARD: {
        "purchase-apr": APR,
        "rewards-qualification": REWARDS_TRIGGER,
    },
    Category.MORTGAGE_PREQUALIFICATION: {
        "prequalification": MORTGAGE_TRIGGER,
        "estimate-validity": VALIDITY,
    },
}
# Product comparisons stand alone. Attribute them to a policy only when its wording matches.
RULE_FOR_TERM = {
    "principal_max": "PL-01",
    "repayment_options": "PL-01",
    "fixed_apr_max": "DSC-01",
    "purchase_apr_max": "DSC-01",
    "purchase_apr_type": "DSC-01",
    "cash_back": "CLM-03",
}


def matches_reference_policy(catalog: Catalog, code: str) -> bool:
    rule = catalog.policies.get(code)
    return (
        rule is not None
        and catalog.category == REFERENCE_CATEGORIES.get(code, catalog.category)
        and (code != "AFF-01" or rule["organization_kind"] == OrganizationKind.AFFILIATE)
        and " ".join(rule["requirement"].split()) in REFERENCE_REQUIREMENTS.get(code, ())
    )


@dataclass(frozen=True)
class Comparison:
    terms: tuple[str, ...]
    advertised: str
    approved: str
    matches: bool
    evidence: Evidence
    display_unverified: bool

    def issue(self, catalog: Catalog) -> Issue:
        code = RULE_FOR_TERM.get(self.terms[-1])
        return Issue(
            category="product_terms",
            severity=Severity.HIGH,
            title=f"Advertised {self.advertised[:145]} differs from approved terms",
            explanation=(
                f"The asset states {self.advertised}. The captured product revision "
                f"specifies {self.approved}."
            ),
            correction=f"Use the approved {self.approved} and its applicable qualifications.",
            evidence=[self.evidence],
            policy_code=code if code and matches_reference_policy(catalog, code) else None,
            product_refs=tuple(f"term:{term}" for term in self.terms),
            uncertainty=(
                "Confirm that the quoted text appears as stated in the original creative."
                if self.display_unverified else None
            ),
        )


@dataclass(frozen=True)
class DisclosureCheck:
    key: str
    state: str
    triggers: list[Evidence]
    exact_copy: list[Evidence]
    known_condition: bool
    verbatim: bool
    literal_match: bool


def _decimal(value: str) -> Decimal:
    cleaned = re.sub(r"[$,%\s]", "", value).lower()
    return Decimal(cleaned.rstrip("k")) * (1000 if cleaned.endswith("k") else 1)


def _money(value: int) -> str:
    return f"${value:,}"


def _percent(value: int) -> str:
    return f"{Decimal(value) / 100:.2f}%"


def _int_term(catalog: Catalog, key: str, unit: str) -> int | None:
    term = catalog.terms.get(key)
    if term and term["unit"] == unit and type(term["value"]) is int:
        return term["value"]
    return None


def _apr_matches(text: str) -> Iterator[re.Match[str]]:
    for match in APR.finditer(text):
        if match["before"] or match["after"]:
            yield match


def has_numeric_apr(document: Document) -> bool:
    return any(next(_apr_matches(block.text), None) for block in document.text_blocks)


def _range(
    block: Block,
    match: re.Match[str],
    catalog: Catalog,
    prefix: str,
    unit: str,
    label: str,
) -> Comparison | None:
    keys = (f"{prefix}_min", f"{prefix}_max")
    low, high = (_int_term(catalog, key, unit) for key in keys)
    if low is None or high is None:
        return None
    format_number = _money if unit == "USD" else _percent
    factor = 1 if unit == "USD" else 100
    first = _decimal(match["first"]) * factor
    end = match["last"]
    qualifier = (match["limit"] or "").lower()
    if end:
        matches = first == low and _decimal(end) * factor == high
    elif qualifier in {"up to", "as high as"}:
        matches = first == high
    elif qualifier in {"from", "as low as", "starting at"}:
        matches = first == low
    else:
        matches = low <= first <= high
    return Comparison(
        keys, f"{label} ({match[0].strip()})",
        f"{label} range of {format_number(low)} to {format_number(high)}", matches,
        block.evidence(*match.span()), block.source != "text",
    )


def _exact(
    block: Block,
    match: re.Match[str],
    key: str,
    actual: str,
    expected: str,
    matches: bool,
) -> Comparison:
    return Comparison(
        (key,), actual, expected, matches, block.evidence(*match.span()), block.source != "text",
    )


def _apr_comparisons(block: Block, catalog: Catalog) -> Iterator[Comparison]:
    loan = catalog.category == Category.PERSONAL_LOAN
    prefix = "fixed_apr" if loan else "purchase_apr"
    label = "personal loan APR" if loan else "purchase APR"
    for match in _apr_matches(block.text):
        # Introductory, penalty and other APR types need contextual evaluation.
        if re.search(
            r"\b(?:intro(?:ductory)?|penalty|cash advance|balance transfer)\b",
            block.text[max(0, match.start() - 22):match.end() + 25],
            re.IGNORECASE,
        ):
            continue
        rate = _range(block, match, catalog, prefix, "basis_points", label)
        if rate:
            yield rate
        type_match = re.search(r"\b(?:fixed|variable)\b", match[0], re.IGNORECASE)
        term = catalog.terms.get("purchase_apr_type")
        if type_match and term and term["unit"] == "rate_type" and isinstance(term["value"], str):
            yield _exact(
                block, match, "purchase_apr_type", f"{type_match[0]} APR",
                f"{term['value']} purchase APR", type_match[0].lower() == term["value"],
            )
        elif type_match and loan and rate:
            yield Comparison(
                rate.terms, f"{type_match[0]} APR", "fixed personal loan APR",
                type_match[0].lower() == "fixed", rate.evidence, rate.display_unverified,
            )


def _fees(block: Block, catalog: Catalog, key: str, label: str) -> Iterator[Comparison]:
    approved = _int_term(catalog, key, "USD")
    if approved is None:
        return
    for match in re.finditer(
        rf"\bno\s+{label}\b|(?P<value>{DOLLARS})\s+{label}\b",
        block.text, re.IGNORECASE,
    ):
        value = _decimal(match["value"]) if match["value"] else Decimal(0)
        yield _exact(
            block, match, key, match[0], f"{label} of {_money(approved)}", value == approved,
        )


def compare_terms(document: Document, catalog: Catalog) -> list[Comparison]:
    results: list[Comparison] = []
    for block in document.text_blocks:
        if catalog.category == Category.PERSONAL_LOAN:
            results.extend(_apr_comparisons(block, catalog))
            for match in LOAN_AMOUNT.finditer(block.text):
                amount = _range(block, match, catalog, "principal", "USD", "loan amount")
                if amount:
                    results.append(amount)
            options = catalog.terms.get("repayment_options")
            if options and options["unit"] == "months" and isinstance(options["value"], list):
                for match in REPAYMENT.finditer(block.text):
                    values = [int(value) for value in re.findall(r"\d+", match["values"])]
                    approved = ", ".join(str(value) for value in options["value"])
                    results.append(_exact(
                        block, match, "repayment_options", match[0],
                        f"repayment options of {approved} months",
                        all(value in options["value"] for value in values),
                    ))
            results.extend(_fees(block, catalog, "origination_fee", "origination fee"))
            results.extend(_fees(block, catalog, "prepayment_penalty", "prepayment penalty"))
        elif catalog.category == Category.CREDIT_CARD:
            results.extend(_apr_comparisons(block, catalog))
            rewards = _int_term(catalog, "cash_back", "basis_points")
            if rewards is not None:
                for match in REWARDS.finditer(block.text):
                    results.append(_exact(
                        block, match, "cash_back", match[0], f"{_percent(rewards)} cash back",
                        _decimal(match["value"]) * 100 == rewards,
                    ))
            results.extend(_fees(block, catalog, "annual_fee", "annual fee"))
        elif catalog.category == Category.MORTGAGE_PREQUALIFICATION:
            days = _int_term(catalog, "estimate_validity", "days")
            if days is not None:
                for match in VALIDITY.finditer(block.text):
                    results.append(_exact(
                        block, match, "estimate_validity", match[0],
                        f"estimate validity of up to {days} days", int(match["value"]) == days,
                    ))
    return results


COPY_TOKEN = re.compile(r"\d+(?:[.,]\d+)*%?|\w+|%")
VERBATIM_TOKEN = re.compile(r"\S+")
VERBATIM_DIRECTIVE = " Use the approved text verbatim."


def _find_copy(blocks: list[Block], approved: str, *, verbatim: bool) -> list[Evidence]:
    tokenizer = VERBATIM_TOKEN if verbatim else COPY_TOKEN
    target = tokenizer.findall(approved if verbatim else approved.casefold())
    if not target:
        return []
    pages: dict[tuple[int | None, int | None, str], list[tuple[Block, re.Match[str]]]] = {}
    for block in blocks:
        tokens = pages.setdefault((block.file_number, block.page, block.source), [])
        tokens.extend((block, match) for match in tokenizer.finditer(block.text))
    size = len(target)
    for tokens in pages.values():
        words = [match[0] if verbatim else match[0].casefold() for _, match in tokens]
        for index, token in enumerate(words):
            if token != target[0] or words[index:index + size] != target:
                continue
            spans: dict[Block, tuple[int, int]] = {}
            for block, match in tokens[index:index + size]:
                start = spans.get(block, match.span())[0]
                spans[block] = start, match.end()
            return [block.evidence(start, end) for block, (start, end) in spans.items()]
    return []


def _trigger_quotes(document: Document, pattern: re.Pattern[str] | None) -> list[Evidence]:
    if pattern is None:
        return []
    matches: list[Evidence] = []
    for block in document.text_blocks:
        match = (
            next(_apr_matches(block.text), None) if pattern is APR else pattern.search(block.text)
        )
        if match:
            matches.append(block.evidence(*match.span()))
    return matches


@dataclass(frozen=True)
class PolicyCheck:
    code: str
    state: str
    triggers: list[Evidence]


def identify_policy_triggers(document: Document, catalog: Catalog) -> list[PolicyCheck]:
    checks: list[PolicyCheck] = []
    for code, rule in sorted(catalog.policies.items()):
        known_requirement = matches_reference_policy(catalog, code)
        pattern = POLICY_TRIGGERS.get(code) if known_requirement else None
        triggers = _trigger_quotes(document, pattern)
        regulatory = REGULATORY_TRIGGERS.get(code)
        if regulatory is not None and " ".join(rule["requirement"].split()) == regulatory[0]:
            triggers = [
                *_trigger_quotes(document, regulatory[1]),
                *_trigger_quotes(document, BORROWING_RATE), *_trigger_quotes(document, APR),
            ]
            triggers = list({
                (quote["locator"], quote["quote"]): quote for quote in triggers
            }.values())
        state = "candidate_trigger_found" if triggers else "in_scope_needs_context"
        if code == "AFF-01" and known_requirement:
            state = "applies_by_scope"
        if code == "DSC-01" and known_requirement and (
            _no_rate_claim(document) or rewards_without_credit_terms(document, catalog)
        ):
            state = NO_RATE_CLAIM
        checks.append(PolicyCheck(code, state, triggers))
    return checks


def check_disclosures(document: Document, catalog: Catalog) -> list[DisclosureCheck]:
    results: list[DisclosureCheck] = []
    blocks = document.text_blocks
    triggers = DISCLOSURES[catalog.category]
    for key, approved in catalog.disclosures.items():
        condition = " ".join(approved["condition"].split())
        base_condition = condition.removesuffix(VERBATIM_DIRECTIVE)
        known_condition = base_condition == DISCLOSURE_CONDITIONS.get(key) and key in triggers
        verbatim = condition != base_condition
        matches = _trigger_quotes(document, triggers.get(key)) if known_condition else []
        literal = _find_copy(blocks, approved["text"], verbatim=True)
        exact = literal if literal or verbatim else _find_copy(
            blocks, approved["text"], verbatim=False,
        )
        if exact:
            state = "approved_copy_found"
        elif known_condition and triggers[key] is APR and (
            _no_rate_claim(document) or rewards_without_credit_terms(document, catalog)
        ):
            state = NO_RATE_CLAIM
        elif matches:
            state = "trigger_found_copy_needs_review"
        else:
            state = "applicability_needs_review"
        results.append(DisclosureCheck(
            key, state, matches, exact, known_condition, verbatim, bool(literal),
        ))
    return results


def _no_rate_claim(document: Document) -> bool:
    return document.media is None and not RATE_LANGUAGE.search(
        " ".join(block.text for block in document.blocks),
    )


def rewards_without_credit_terms(document: Document, catalog: Catalog) -> bool:
    if catalog.category != Category.CREDIT_CARD or document.unreadable_pages:
        return False
    copy = " ".join(block.text for block in document.text_blocks)
    if not REWARDS.search(copy):
        return False
    copy_without_rewards = REWARDS.sub("", copy)
    return not (RATE_LANGUAGE.search(copy_without_rewards) or CARD_AD_TRIGGER.search(copy))
