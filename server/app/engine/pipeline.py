"""The seven review stages, usable with or without PostgreSQL."""

from collections.abc import Callable
from dataclasses import asdict, dataclass
from hashlib import sha256

from app.engine.checks import (
    PolicyCheck,
    check_disclosures,
    compare_terms,
    identify_policy_triggers,
)
from app.engine.context import ContextResult, Coverage, check_context
from app.engine.extract import extract
from app.engine.types import (
    AssetSource,
    Catalog,
    Issue,
    Journal,
    ReviewError,
    ReviewModel,
    Scope,
    StepRecord,
    json_object,
)
from app.models import JsonObject, Severity, Stage

SEVERITY_ORDER = {Severity.HIGH: 0, Severity.MEDIUM: 1, Severity.LOW: 2}


@dataclass(frozen=True)
class ReviewResult:
    findings: tuple[Issue, ...]
    summary: JsonObject


def review_asset(
    asset: AssetSource,
    catalog: Catalog,
    scope: Scope,
    model: ReviewModel,
    *,
    journal: Journal | None = None,
) -> ReviewResult:
    """Analyze one immutable asset/catalog pair. Raise ReviewError on execution failure."""

    def stage[T](
        name: Stage,
        inputs: JsonObject,
        work: Callable[[], T],
        record: Callable[[T], StepRecord],
    ) -> T:
        if journal is not None:
            journal.start(name, inputs)
        value = work()
        if journal is not None:
            journal.finish(name, record(value))
        return value

    # Every stage records the immutable input references or the results it consumes.
    document = stage(
        Stage.EXTRACT_CONTENT,
        {
            "filename": asset.filename,
            "media_type": asset.media_type,
            "bytes": len(asset.content),
            "sha256": sha256(asset.content).hexdigest(),
            "model": model.name,
        },
        lambda: extract(asset, model),
        lambda result: StepRecord(json_object({
            "blocks": [asdict(block) for block in result.blocks],
            "page_count": result.page_count,
            "unreadable_pages": list(result.unreadable_pages),
        }), [block.evidence() for block in result.blocks]),
    )

    def identify_policies() -> list[PolicyCheck]:
        if not document.blocks:
            raise ReviewError("insufficient_evidence", "No readable copy was extracted.")
        for policy in catalog.policies.values():
            for key, actual in (
                ("category", catalog.category), ("channel", scope.channel),
                ("organization_kind", scope.organization_kind),
            ):
                if policy.get(key) not in {None, actual}:
                    raise ReviewError("invalid_catalog", "A captured rule is outside the scope.")
        return identify_policy_triggers(document, catalog)

    stage(
        Stage.IDENTIFY_POLICIES,
        json_object({
            "content_stage": Stage.EXTRACT_CONTENT.value,
            "product_revision_id": catalog.revision_id,
            "policy_codes": sorted(catalog.policies),
            "scope": asdict(scope),
        }),
        identify_policies,
        lambda policies: StepRecord(json_object({
            "policy_candidates": [asdict(policy) for policy in policies],
            "disclosure_keys": sorted(catalog.disclosures),
        }), [quote for policy in policies for quote in policy.triggers]),
    )
    terms = stage(
        Stage.VERIFY_CLAIMS,
        json_object({
            "content_stage": Stage.EXTRACT_CONTENT.value,
            "approved_terms": catalog.terms,
            "approved_claims": catalog.claims,
        }),
        lambda: compare_terms(document, catalog),
        lambda result: StepRecord(json_object({
            "comparisons": [asdict(item) for item in result],
            "contextual_verification_stage": Stage.CHECK_MISLEADING_CONTENT.value,
        }), [item.evidence for item in result]),
    )
    disclosures = stage(
        Stage.CHECK_DISCLOSURES,
        json_object({
            "content_stage": Stage.EXTRACT_CONTENT.value,
            "approved_disclosures": catalog.disclosures,
        }),
        lambda: check_disclosures(document, catalog),
        lambda result: StepRecord(json_object({
            "checks": [asdict(item) for item in result],
            "contextual_verification_stage": Stage.CHECK_MISLEADING_CONTENT.value,
        }), [quote for item in result for quote in [*item.triggers, *item.exact_copy]]),
    )
    def record_context(result: ContextResult) -> StepRecord:
        items: list[Issue | Coverage] = [*result.issues, *result.policies, *result.disclosures]
        return StepRecord(
            json_object(asdict(result)), [quote for item in items for quote in item.evidence],
        )

    contextual = stage(
        Stage.CHECK_MISLEADING_CONTENT,
        json_object({
            "model": model.name,
            "prior_stages": [item.value for item in Stage if item.value < 5],
            "policy_codes": sorted(catalog.policies),
            "product_revision_id": catalog.revision_id,
        }),
        lambda: check_context(document, catalog, scope, terms, disclosures, model),
        record_context,
    )

    def generate_findings() -> tuple[Issue, ...]:
        unique: dict[tuple[object, ...], Issue] = {}
        for issue in [
            *(item.issue(catalog) for item in terms if not item.matches),
            *contextual.issues,
        ]:
            signature = (
                issue.category, issue.policy_code, issue.product_refs, issue.title.casefold(),
                tuple((entry["locator"], entry["quote"]) for entry in issue.evidence),
            )
            unique.setdefault(signature, issue)
        return tuple(sorted(unique.values(), key=lambda issue: (
            SEVERITY_ORDER[issue.severity], issue.uncertainty is not None, issue.title.casefold(),
        )))

    findings = stage(
        Stage.GENERATE_FINDINGS,
        {"finding_source_stages": [
            Stage.VERIFY_CLAIMS.value, Stage.CHECK_DISCLOSURES.value,
            Stage.CHECK_MISLEADING_CONTENT.value,
        ]},
        generate_findings,
        lambda result: StepRecord(
            {"finding_count": len(result)}, [quote for issue in result for quote in issue.evidence],
            result,
        ),
    )

    def summarize() -> JsonObject:
        counts = {severity.value: sum(item.severity == severity for item in findings)
                  for severity in SEVERITY_ORDER}
        unresolved = [
            item.key for item in [*contextual.policies, *contextual.disclosures]
            if item.status in {"uncertain", "unverified"}
        ]
        notes = []
        if document.unreadable_pages:
            notes.append("Verify unreadable copy against the original asset.")
        if unresolved:
            notes.append("Resolve uncertain or unverified requirements in the contextual step.")
        if contextual.rejected_issues or contextual.invalid_assessments:
            notes.append("Review model outputs that could not be substantiated.")
        uncertain = sum(item.uncertainty is not None for item in findings)
        if uncertain:
            notes.append("Verify findings that carry uncertainty.")
        if not catalog.policies:
            notes.append("The captured catalog has no in-scope policies.")
        return json_object({
            "assessment": (
                "issues_found" if findings else
                "needs_human_review" if notes else "no_issues_detected"
            ),
            "finding_count": len(findings),
            "severity_counts": counts,
            "uncertain_findings": uncertain,
            "headline": (
                f"{len(findings)} finding(s) for reviewer consideration." if findings
                else "Manual verification needed." if notes
                else "Automated checks detected no issues."
            ),
            "unresolved_requirements": unresolved,
            "unreadable_pages": list(document.unreadable_pages),
            "reviewer_notes": notes,
        })

    summary = stage(
        Stage.SUMMARIZE,
        {
            "content_stage": Stage.EXTRACT_CONTENT.value,
            "findings_stage": Stage.GENERATE_FINDINGS.value,
            "coverage_stage": Stage.CHECK_MISLEADING_CONTENT.value,
        },
        summarize,
        lambda result: StepRecord(
            result, [quote for item in findings for quote in item.evidence],
        ),
    )
    return ReviewResult(findings, summary)
