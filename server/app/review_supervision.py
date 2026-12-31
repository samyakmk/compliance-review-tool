"""Findings, source checks, and human judgments for one immutable review attempt."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    AuditAction,
    AuditEvent,
    Disposition,
    Evidence,
    Finding,
    FindingOverride,
    JsonObject,
    JsonValue,
    PolicyKind,
    ProductRevision,
    ReviewJudgment,
    ReviewRun,
    ReviewStep,
    RunStatus,
    Severity,
    Stage,
)

MANUAL = "summary"
ADJUSTMENT_ACTIONS = (AuditAction.REVIEW_ADJUSTED, AuditAction.FINDING_OVERRIDDEN)


@dataclass(frozen=True)
class Assessment:
    id: UUID
    reviewer_id: UUID
    created_at: datetime
    target: str
    judgment: ReviewJudgment
    reason: str
    correction: str
    evidence: str
    finding_severity: Severity | None

    @classmethod
    def from_event(cls, event: AuditEvent) -> "Assessment":
        assert event.actor_id is not None
        severity = event.details.get("finding_severity")
        return cls(
            event.id, event.actor_id, event.created_at,
            str(event.details["target"]), ReviewJudgment(str(event.details["judgment"])),
            str(event.details["reason"]), str(event.details["correction"]),
            str(event.details["evidence"]),
            Severity(severity) if isinstance(severity, str) else None,
        )


@dataclass(frozen=True)
class ReviewItem:
    target: str
    title: str
    status: str
    explanation: str
    stage: int | None = None
    evidence: list[Evidence] = field(default_factory=list)
    related: list[str] = field(default_factory=list)
    correction: str = ""


@dataclass(frozen=True)
class ApprovalIssue:
    target: str
    title: str


@dataclass(frozen=True)
class ReviewState:
    revision: UUID | None
    assessments: list[Assessment]

    @property
    def latest(self) -> dict[str, Assessment]:
        return {item.target: item for item in self.assessments}


def review_state(session: Session, run: ReviewRun) -> ReviewState:
    events = list(session.scalars(
        select(AuditEvent)
        .where(AuditEvent.version_id == run.version_id, AuditEvent.run_id == run.id,
               AuditEvent.action.in_(ADJUSTMENT_ACTIONS))
        .order_by(AuditEvent.created_at, AuditEvent.id)
    ))
    return ReviewState(
        events[-1].id if events else None,
        [Assessment.from_event(event) for event in events
         if event.action == AuditAction.REVIEW_ADJUSTED],
    )


def _rows(value: JsonValue) -> list[JsonObject]:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _evidence(value: JsonValue) -> list[Evidence]:
    return [
        cast(Evidence, item) for item in _rows(value)
        if isinstance(item.get("quote"), str) and isinstance(item.get("locator"), str)
    ]


def _list(value: JsonValue) -> list[str]:
    return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []


def review_items(
    run: ReviewRun, product: ProductRevision, steps: list[ReviewStep],
    findings: list[Finding], state: ReviewState,
) -> list[ReviewItem]:
    results = {step.position: step.result or {} for step in steps}
    context = results.get(Stage.CHECK_MISLEADING_CONTENT, {})
    summary = run.summary or {}
    items = [ReviewItem(
        MANUAL, "Overall assessment", str(summary.get("assessment", run.status)),
        "\n".join([
            str(summary.get("headline") or run.error or "No completed assessment is available."),
            *_list(summary.get("reviewer_notes")),
        ]),
        Stage.SUMMARIZE,
        related=[f"policy:{key}" for key in _list(summary.get("regulatory_blockers"))],
    )]
    for step in steps:
        stage = Stage(step.position)
        items.append(ReviewItem(
            f"stage:{stage.value}", stage.name.replace("_", " ").capitalize(), step.status,
            step.error or "See the recorded inputs, results, and source evidence for this check.",
            stage, step.evidence,
        ))
    for kind, catalog, key in (
        ("policy", run.policies, "policies"),
        ("disclosure", product.disclosures, "disclosures"),
    ):
        coverage = {str(row.get("key")): row for row in _rows(context.get(key))}
        cues = {str(row.get("code")): row for row in _rows(
            results.get(Stage.IDENTIFY_POLICIES, {}).get("policy_candidates"),
        )} if kind == "policy" else {str(row.get("key")): row for row in _rows(
            results.get(Stage.CHECK_DISCLOSURES, {}).get("checks"),
        )}
        for code in catalog:
            automated = coverage.get(code, {})
            policy = run.policies[code] if kind == "policy" else None
            disclosure = product.disclosures[code] if kind == "disclosure" else None
            cue = cues.get(code, {})
            trigger = _evidence(cue.get("triggers"))
            specification = policy["requirement"] if policy else (
                f'{disclosure["text"]}\n{disclosure["condition"]}' if disclosure else ""
            )
            items.append(ReviewItem(
                f"{kind}:{code}", f'{code} · {policy["title"]}' if policy else code,
                str(automated.get("status", "unverified")),
                f'{automated.get("explanation") or "No assessment was recorded."}'
                f"\n\n{specification}",
                Stage.CHECK_MISLEADING_CONTENT,
                _evidence(automated.get("evidence")) or trigger,
                [f"finding:{finding.id}" for finding in findings
                 if finding.policy_code == code or f"{kind}:{code}" in finding.product_refs],
            ))
    for index, comparison in enumerate(
        _rows(results.get(Stage.VERIFY_CLAIMS, {}).get("comparisons")),
    ):
        evidence = _evidence([comparison["evidence"]]) if "evidence" in comparison else []
        items.append(ReviewItem(
            f"term:{index}", str(comparison.get("advertised", "Product term")),
            "satisfied" if comparison.get("matches") else "issue",
            f'Captured approved value: {comparison.get("approved", "Unavailable")}'
            + ("\nConfirm visibility in the original."
               if comparison.get("display_unverified") else ""),
            Stage.VERIFY_CLAIMS, evidence,
        ))
    for index, claim in enumerate(_rows(context.get("claims"))):
        evidence = _evidence(claim.get("evidence"))
        related = [
            *(f"policy:{code}" for code in _list(claim.get("policy_codes"))),
            *(ref for ref in _list(claim.get("product_refs")) if ref.startswith("disclosure:")),
        ]
        related.extend(f"finding:{finding.id}" for finding in findings if any(
            quote["locator"] == anchor["locator"] and (
                quote["quote"] in anchor["quote"] or anchor["quote"] in quote["quote"]
            )
            for quote in finding.evidence for anchor in evidence
        ))
        items.append(ReviewItem(
            f"claim:{index}", evidence[0]["quote"] if evidence else "Extracted claim",
            str(claim.get("status", "unverified")), str(claim.get("explanation", "")),
            Stage.CHECK_MISLEADING_CONTENT, evidence, related,
        ))
    for block in _rows(results.get(Stage.EXTRACT_CONTENT, {}).get("blocks")):
        block_id, quote, locator, page = (
            block.get("id"), block.get("text"), block.get("locator"), block.get("page"),
        )
        if isinstance(block_id, str) and isinstance(quote, str) and isinstance(locator, str):
            evidence_block: Evidence = {"quote": quote, "locator": locator}
            if isinstance(page, int):
                evidence_block["page"] = page
            items.append(ReviewItem(
                f"source:{block_id}", locator, str(block.get("source", "extracted")),
                quote, Stage.EXTRACT_CONTENT, [evidence_block],
            ))
    for finding in findings:
        related = [f"policy:{finding.policy_code}"] if finding.policy_code else []
        related.extend(ref for ref in finding.product_refs if ref.startswith("disclosure:"))
        items.append(ReviewItem(
            f"finding:{finding.id}", finding.title, finding.severity,
            "\n\n".join(part for part in (finding.reasoning, finding.uncertainty) if part),
            Stage.GENERATE_FINDINGS, finding.evidence, related, finding.correction,
        ))
    # Older attempts and audited offline examples did not return a claim inventory.
    if not any(item.target.startswith("claim:") for item in items):
        checked = [item for item in items if item.target.startswith("term:") and item.evidence]
        items.extend(ReviewItem(
            f"claim:{item.target}", item.evidence[0]["quote"], item.status, item.explanation,
            item.stage, item.evidence, [item.target],
        ) for item in checked)
    for assessment in state.latest.values():
        if assessment.target.startswith("manual:"):
            items.append(ReviewItem(
                assessment.target, assessment.correction or "Reviewer-added check", "manual",
                "This check was added by a reviewer.",
            ))
    return items


def finding_dismissed(
    finding: Finding, dispositions: dict[UUID, FindingOverride], latest: dict[str, Assessment],
) -> bool:
    override = dispositions.get(finding.id)
    assessment = latest.get(f"finding:{finding.id}")
    if assessment and (override is None or assessment.created_at >= override.created_at):
        return assessment.judgment == ReviewJudgment.CLEARED
    return override is not None and override.disposition == Disposition.DISMISSED


def approval_issues(
    run: ReviewRun, steps: list[ReviewStep], findings: list[Finding],
    overrides: list[FindingOverride], state: ReviewState,
) -> list[ApprovalIssue]:
    latest = state.latest
    manual = latest.get(MANUAL)
    manual_complete = bool(
        manual and manual.id == state.revision
        and manual.judgment == ReviewJudgment.CLEARED and manual.evidence.strip()
    )
    issues = {
        target: ApprovalIssue(target, "Resolve the reviewer’s open assessment")
        for target, item in latest.items()
        if item.judgment in {ReviewJudgment.ISSUE, ReviewJudgment.UNCERTAIN}
    }
    if run.status != RunStatus.SUCCEEDED and not manual_complete:
        issues[MANUAL] = ApprovalIssue(MANUAL, "Record a manual review of this attempt")
    summary = run.summary or {}
    if summary.get("manual_asset_review_required") is True and not manual_complete:
        issues[MANUAL] = ApprovalIssue(MANUAL, "Record a manual review of the submitted assets")
    regulatory = {
        code for code, item in run.policies.items() if item["kind"] == PolicyKind.REGULATORY
    }
    blockers = _list(summary.get("regulatory_blockers"))
    legacy_summary = run.status == RunStatus.SUCCEEDED and not isinstance(
        summary.get("regulatory_blockers"), list,
    )
    coverage: dict[str, JsonValue] = {}
    if regulatory and (legacy_summary or (manual_complete and blockers)):
        context = next((step.result or {} for step in steps
                        if step.position == Stage.CHECK_MISLEADING_CONTENT), {})
        coverage = {
            str(row.get("key")): row.get("status") for row in _rows(context.get("policies"))
        }
    if regulatory and legacy_summary:
        # Read the original assessments when an older attempt predates the summary field.
        unreadable = next(((step.result or {}).get("unreadable_pages") for step in steps
                           if step.position == Stage.EXTRACT_CONTENT), None)
        unresolved = set(_list(summary.get("unresolved_requirements")))
        blockers = sorted(code for code in regulatory if (
            not isinstance(unreadable, list) or unreadable or code in unresolved
            or coverage.get(code) not in ("satisfied", "not_triggered")
        ))
    clear = {target for target, item in latest.items() if item.judgment == ReviewJudgment.CLEARED}
    dispositions = {item.finding_id: item for item in overrides}
    finding_policies = {finding.policy_code for finding in findings}
    for code in blockers:
        target = f"policy:{code}"
        if target not in clear and (
            not manual_complete or coverage.get(code) == "issue" or code in finding_policies
        ):
            issues[target] = ApprovalIssue(target, f"Resolve regulatory assessment {code}")
    internal = set(_list(summary.get("internal_conflicts")))
    for finding in findings:
        policy_code = finding.policy_code
        if ((policy_code in regulatory or policy_code in internal)
                and f"policy:{policy_code}" not in clear
                and not finding_dismissed(finding, dispositions, latest)):
            target = f"finding:{finding.id}"
            title = ("Resolve" if policy_code in regulatory
                     else "Record the reason for deviating from")
            issues[target] = ApprovalIssue(target, f"{title} {policy_code} · {finding.title}")
    return list(issues.values())
