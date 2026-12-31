"""The seven review stages, usable with or without PostgreSQL."""

from collections.abc import Callable
from dataclasses import asdict, dataclass
from hashlib import sha256
from time import monotonic

from httpx import Client

from app.engine.checks import (
    PolicyCheck,
    check_disclosures,
    compare_terms,
    identify_policy_triggers,
)
from app.engine.context import ContextResult, Coverage, PolicyInteraction, check_context
from app.engine.drive import DOWNLOAD_BUDGET, download_asset
from app.engine.extract import assemble_materials, extract
from app.engine.types import (
    AssetSource,
    Catalog,
    Document,
    Issue,
    Journal,
    ReviewError,
    ReviewModel,
    Scope,
    StepRecord,
    json_object,
)
from app.models import JsonObject, PolicyKind, Severity, Stage

SEVERITY_ORDER = {Severity.HIGH: 0, Severity.MEDIUM: 1, Severity.LOW: 2}


@dataclass(frozen=True)
class ReviewResult:
    findings: tuple[Issue, ...]
    summary: JsonObject


def _asset_details(source: AssetSource) -> JsonObject:
    return {
        "filename": source.filename, "media_type": source.media_type,
        "bytes": len(source.content), "sha256": sha256(source.content).hexdigest(),
    }


def _extract_review(
    files: tuple[AssetSource, ...], links: tuple[str, ...], model: ReviewModel, supporting: str,
) -> tuple[Document, list[JsonObject]]:
    downloaded: dict[int, AssetSource] = {}
    errors: dict[int, ReviewError] = {}
    if links:
        deadline = monotonic() + DOWNLOAD_BUDGET
        with Client(trust_env=False, follow_redirects=False) as client:
            for number, link in enumerate(links, 1):
                try:
                    downloaded[number] = download_asset(client, link, number, deadline)
                except ReviewError as error:
                    errors[number] = error

    extracted = [(source, extract(source, model)) for source in files]
    reviewed: dict[int, AssetSource] = {}
    for number, source in downloaded.items():
        try:
            document = extract(source, model)
            if not document.blocks:
                raise ReviewError("insufficient_evidence", "No readable copy was extracted.")
        except ReviewError as error:
            if error.code not in {
                "unsupported_file", "file_size", "text_limit", "extraction_failed", "encrypted_pdf",
                "page_limit", "image_limit", "animated_image", "insufficient_evidence",
            }:
                raise
            errors[number] = error
        else:
            reviewed[number] = source
            extracted.append((source, document))

    if not extracted:
        first = min(errors)
        raise ReviewError(
            "drive_assets_unavailable", f"Google Drive link {first} · {errors[first]}"
            + (f" ({len(errors)} links could not be checked.)" if len(errors) > 1 else ""),
            retryable=any(error.retryable for error in errors.values()),
        )
    result: list[JsonObject] = [
        {"link_number": number, "error": str(errors[number])} if number in errors else
        {"link_number": number, **_asset_details(reviewed[number])}
        for number in range(1, len(links) + 1)
    ]
    return assemble_materials(extracted, supporting), result


def review_asset(
    asset: AssetSource | None,
    catalog: Catalog,
    scope: Scope,
    model: ReviewModel,
    *,
    journal: Journal | None = None,
    supporting_material: str = "",
    additional_assets: tuple[AssetSource, ...] = (),
    google_drive_links: tuple[str, ...] = (),
) -> ReviewResult:
    """Analyze the submitted assets against the captured catalog."""

    files = (asset, *additional_assets) if asset is not None else additional_assets
    if not files and not google_drive_links:
        raise ReviewError("missing_asset", "Add a file or a Google Drive link.")
    regulatory = {
        code for code, policy in catalog.policies.items() if policy["kind"] == PolicyKind.REGULATORY
    }
    manual_asset_review_required = bool(google_drive_links or additional_assets)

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
    document, drive_results = stage(
        Stage.EXTRACT_CONTENT,
        {
            **(_asset_details(asset) if asset else {}),
            "model": model.name,
            **({"supporting_material_included": True} if supporting_material.strip() else {}),
            **({"google_drive_link_count": len(google_drive_links)} if google_drive_links else {}),
            **({"additional_files": [_asset_details(file) for file in additional_assets]}
               if additional_assets else {}),
        },
        lambda: _extract_review(files, google_drive_links, model, supporting_material),
        lambda result: StepRecord(json_object({
            "blocks": [asdict(block) for block in result[0].blocks],
            "page_count": result[0].page_count,
            "unreadable_pages": list(result[0].unreadable_pages),
            **({"google_drive_assets": result[1]} if result[1] else {}),
        }), [block.evidence() for block in result[0].blocks]),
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

    policies = stage(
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
        items: list[Issue | Coverage | PolicyInteraction] = [
            *result.issues, *result.policies, *result.disclosures, *result.policy_interactions,
            *result.claims,
        ]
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
        lambda: check_context(document, catalog, scope, terms, disclosures, policies, model),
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
            issue.policy_code not in regulatory, SEVERITY_ORDER[issue.severity],
            issue.uncertainty is not None, issue.title.casefold(),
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
        regulatory_blockers = sorted({
            item.key for item in contextual.policies if item.key in regulatory
            and (item.status not in {"satisfied", "not_triggered"} or document.unreadable_pages)
        } | {
            item.policy_code for item in findings
            if item.policy_code is not None and item.policy_code in regulatory
        } | {
            item.regulatory_code for item in contextual.policy_interactions
            if item.status == "possible_conflict"
        })
        internal_conflicts = sorted({
            item.internal_code for item in contextual.policy_interactions
            if item.status == "conflict"
        })
        notes = []
        exception_notes = []
        if regulatory_blockers:
            notes.append("Resolve the regulatory requirements before approving this version.")
        for interaction in contextual.policy_interactions:
            regulation, internal = interaction.regulatory_code, interaction.internal_code
            if interaction.status == "exception":
                exception_notes.append(
                    f"Internal exception: {internal} permits wording required by {regulation}."
                )
            else:
                label = "Policy conflict" if interaction.status == "conflict" else (
                    "Possible policy conflict"
                )
                notes.append(
                    f"{label}: {regulation} governs. Review {internal} and document any deviation."
                )
        if document.unreadable_pages:
            notes.append("Verify unreadable copy against the original asset.")
        for result in drive_results:
            if "error" in result:
                notes.append(
                    f"Google Drive link {result['link_number']} needs manual review. "
                    f"{result['error']}",
                )
        if google_drive_links:
            notes.append("Verify the current Google Drive content before approving.")
        if additional_assets:
            notes.append("Verify requirements and disclosure placement in each uploaded file.")
        if unresolved:
            notes.append("Resolve uncertain or unverified requirements in the contextual step.")
        uncertain = sum(item.uncertainty is not None for item in findings)
        if uncertain:
            notes.append("Verify findings that carry uncertainty.")
        if not catalog.policies:
            notes.append("The captured catalog has no in-scope policies.")
        diagnostics = []
        if contextual.rejected_issues or contextual.invalid_assessments:
            diagnostics.append("See the contextual stage for discarded model outputs.")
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
            "regulatory_blockers": regulatory_blockers,
            "internal_conflicts": internal_conflicts,
            "unreadable_pages": list(document.unreadable_pages),
            **({"manual_asset_review_required": True} if manual_asset_review_required else {}),
            "reviewer_notes": [*notes, *exception_notes, *diagnostics],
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
