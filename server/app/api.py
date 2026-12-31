"""Authenticated HTTP entry points for assets and automated review."""

from collections.abc import Callable, Coroutine, Iterator
from contextlib import contextmanager
from datetime import date
from json import dumps
from re import search
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, StrictBool, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.types import Message

from app.api_types import (
    AssessmentInput,
    AuditEntry,
    DecisionInput,
    DecisionState,
    ExecutionDetail,
    OverrideDetail,
    OverrideInput,
    ProductOption,
    Progress,
    ReviewAccepted,
    ReviewerAssignmentInput,
    ReviewMetrics,
    RunState,
    SubmissionDetail,
    SubmissionSummary,
    UploadedAsset,
)
from app.auth import (
    AccessDenied,
    MissingRecord,
    Principal,
    StateConflict,
    authenticate,
    require_role,
)
from app.catalog import current_products
from app.data import (
    Campaign,
    InvalidInput,
    Materials,
    Upload,
    additional_asset_metadata,
    assign_reviewer,
    get_version,
    google_drive_link,
    read_asset,
    submission_overview,
)
from app.db import get_session
from app.demo_profiles import (
    DEMO_PROFILES,
    PROFILE_HEADER,
    DemoProfile,
    demo_access_enabled,
    find_demo_account,
)
from app.demo_reset import restore_demo_defaults
from app.engine.extract import SUPPORTED_TYPES
from app.engine.types import ENGINE_VERSION
from app.engine.worker import queue_revision, queue_submission
from app.metrics import review_metrics
from app.models import (
    MAX_ASSET_BYTES,
    MAX_ASSETS,
    Account,
    AuditEvent,
    Channel,
    Decision,
    FindingOverride,
    JsonObject,
    JsonValue,
    Organization,
    OrganizationKind,
    ReviewRun,
    Role,
)
from app.review_requests import once, request_digest
from app.review_supervision import Assessment
from app.reviews import (
    list_review_progress,
    override_finding,
    queue_review,
    read_review,
    record_assessment,
    record_decision,
    review_progress,
    submission_audit,
)

router = APIRouter(prefix="/api")
bearer = HTTPBearer(auto_error=False)

DatabaseSession = Annotated[Session, Depends(get_session)]


def request_identity(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> str | DemoProfile:
    if credentials is not None:
        return credentials.credentials
    profile = DEMO_PROFILES.get(request.headers.get(PROFILE_HEADER, ""))
    if profile is not None and demo_access_enabled(request):
        return profile
    raise _unauthorized()


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="A valid bearer token is required.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def current_actor(
    identity: Annotated[str | DemoProfile, Depends(request_identity)],
    session: DatabaseSession,
) -> Principal:
    if isinstance(identity, str):
        actor = authenticate(session, identity)
        if actor is not None:
            return actor
    else:
        account = find_demo_account(session, identity)
        if account is not None:
            return Principal.from_account(account)
        raise HTTPException(401, "This demo profile is unavailable. Choose a profile from Home.")
    raise _unauthorized()


Actor = Annotated[Principal, Depends(current_actor)]
idempotency_header = Header(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._-]+$")
IdempotencyKey = Annotated[str, idempotency_header]
OptionalIdempotencyKey = Annotated[str | None, idempotency_header]
context_adapter = TypeAdapter(dict[str, JsonValue])


class AssetUploadRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[object, object, Response]]:
        handle = super().get_route_handler()
        limit = MAX_ASSETS * MAX_ASSET_BYTES + 128 * 1024  # Include multipart metadata.

        async def limited(request: Request) -> Response:
            media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
            if media_type != "multipart/form-data":
                raise HTTPException(415, "Send the asset as multipart/form-data.")
            length = request.headers.get("content-length")
            if length is not None and length.isdecimal() and int(length) > limit:
                raise HTTPException(413, "The multipart request exceeds the upload limit.")
            size = 0

            async def receive() -> Message:
                nonlocal size
                message = await request.receive()
                size += len(message.get("body", b""))
                if size > limit:
                    raise HTTPException(413, "The multipart request exceeds the upload limit.")
                return message

            return await handle(Request(request.scope, receive))

        return limited


uploads = APIRouter(route_class=AssetUploadRoute)


@contextmanager
def review_errors() -> Iterator[None]:
    try:
        yield
    except AccessDenied as error:
        raise HTTPException(403, str(error)) from error
    except MissingRecord as error:
        raise HTTPException(404, str(error)) from error
    except StateConflict as error:
        raise HTTPException(409, str(error)) from error
    except InvalidInput as error:
        raise HTTPException(422, str(error)) from None


def campaign_form(
    title: Annotated[str, Form(min_length=1, max_length=200, pattern=r"^[^\x00]*$")],
    channel: Annotated[Channel, Form()],
    audience: Annotated[str, Form(max_length=200, pattern=r"^[^\x00]*$")] = "",
    context: Annotated[str, Form(max_length=16_384)] = "{}",
) -> Campaign:
    try:
        values = context_adapter.validate_json(context)
        encoded = dumps(values, ensure_ascii=False, allow_nan=False)
        encoded.encode("utf-8")
        # PostgreSQL JSONB rejects NUL characters, including escaped NULs in JSON.
        if search(r"(?<!\\)(?:\\\\)*\\u0000", encoded):
            raise ValueError
    except (ValidationError, ValueError):
        raise HTTPException(422, "context must be a valid JSON object.") from None
    return Campaign(title, channel, audience, values)


CampaignForm = Annotated[Campaign, Depends(campaign_form)]


def asset_upload(file: UploadFile) -> Upload:
    content = file.file.read(MAX_ASSET_BYTES + 1)
    if len(content) > MAX_ASSET_BYTES:
        raise HTTPException(413, "An asset must be at most 5 MiB.")
    media_type = (file.content_type or "").partition(";")[0].strip().lower()
    if media_type not in SUPPORTED_TYPES:
        raise HTTPException(415, "Use PDF, PNG, JPEG, or UTF-8 plain text.")
    return Upload(file.filename or "", media_type, content)


def submitted_materials(files: list[UploadFile] | None, links: list[str] | None) -> Materials:
    files = files or []
    links = links or []
    if not 1 <= len(files) + len(links) <= MAX_ASSETS:
        raise InvalidInput(f"Add between 1 and {MAX_ASSETS} files or Google Drive links.")
    urls = tuple(google_drive_link(link) for link in links)
    return Materials(tuple(asset_upload(file) for file in files), urls)


def campaign_payload(campaign: Campaign) -> JsonObject:
    return {
        "title": campaign.title,
        "channel": campaign.channel,
        "audience": campaign.audience,
        "context": campaign.context,
    }


def accepted(
    session: Session, actor: Principal, response: Response, run: ReviewRun,
) -> ReviewAccepted:
    version = get_version(session, actor, run.version_id)
    url = f"/api/versions/{version.id}/reviews/{run.id}/progress"
    result = ReviewAccepted(
        submission_id=version.submission_id, version_id=version.id, run_id=run.id,
        run_status=run.status, progress_url=url,
    )
    session.commit()
    response.headers["Location"] = url
    response.headers["Cache-Control"] = "private, no-store"
    return result


@router.get("/products", tags=["submissions"])
def products(_: Actor, session: DatabaseSession, response: Response) -> list[ProductOption]:
    response.headers["Cache-Control"] = "private, no-store"
    return [
        ProductOption(
            id=product.id, code=product.code, category=product.category, name=revision.name,
        )
        for product, revision in current_products(session)
    ]


@router.get("/submissions", tags=["submissions"])
def review_queue(
    actor: Actor, session: DatabaseSession, response: Response,
) -> list[SubmissionSummary]:
    response.headers["Cache-Control"] = "private, no-store"
    with review_errors():
        return [
            SubmissionSummary.model_validate(record)
            for record in submission_overview(session, actor)
        ]


@router.get("/my/submissions", tags=["submissions"])
def my_submissions(
    actor: Actor, session: DatabaseSession, response: Response,
) -> list[SubmissionSummary]:
    response.headers["Cache-Control"] = "private, no-store"
    with review_errors():
        return [
            SubmissionSummary.model_validate({
                **record, "severity": None, "finding_count": 0, "needs_verification": False,
            })
            for record in submission_overview(session, actor, own=True)
        ]


@router.get("/reviews/metrics", tags=["reviews"])
def throughput_metrics(
    actor: Actor, session: DatabaseSession, response: Response,
) -> ReviewMetrics:
    response.headers["Cache-Control"] = "private, no-store"
    with review_errors():
        return review_metrics(session, actor)


@router.get("/submissions/{submission_id}", tags=["submissions"])
def submission_detail(
    submission_id: UUID, actor: Actor, session: DatabaseSession, response: Response,
) -> SubmissionDetail:
    response.headers["Cache-Control"] = "private, no-store"
    with review_errors():
        return submission_versions(session, actor, submission_id)[0]


def submission_versions(
    session: Session, actor: Principal, submission_id: UUID, *, include_history: bool = False,
) -> list[SubmissionDetail]:
    records = submission_overview(session, actor, submission_id, include_history=include_history)
    if not records:
        raise MissingRecord("Submission not found.")
    attachments: dict[UUID, list[UploadedAsset]] = {}
    for asset in additional_asset_metadata(session, [record.version_id for record in records]):
        attachments.setdefault(asset.version_id, []).append(UploadedAsset.model_validate(asset))
    details = []
    for record in records:
        detail = SubmissionDetail.model_validate(record)
        if record.asset_id is not None:
            detail.files = [UploadedAsset(
                id=record.asset_id, filename=record.filename, media_type=record.media_type,
                size_bytes=record.size_bytes, sha256=record.asset_sha256,
            ), *attachments.get(record.version_id, [])]
        details.append(detail)
    if actor.role == Role.SUBMITTER:
        return [
            detail.model_copy(update={
                "severity": None, "finding_count": 0, "needs_verification": False,
            }) for detail in details
        ]
    return details


@router.get("/submissions/{submission_id}/versions", tags=["submissions"])
def version_history(
    submission_id: UUID, actor: Actor, session: DatabaseSession, response: Response,
) -> list[SubmissionDetail]:
    response.headers["Cache-Control"] = "private, no-store"
    with review_errors():
        return submission_versions(session, actor, submission_id, include_history=True)


@router.get("/submissions/{submission_id}/audit", tags=["reviews"])
def audit_history(
    submission_id: UUID, actor: Actor, session: DatabaseSession, response: Response,
) -> list[AuditEntry]:
    response.headers["Cache-Control"] = "private, no-store"
    with review_errors():
        return [
            AuditEntry(
                id=event.id, actor_id=event.actor_id, actor_name=name, created_at=event.created_at,
                action=event.action, version_id=version_id, version_number=number,
                run_id=event.run_id, details=event.details,
            )
            for event, version_id, number, name in submission_audit(session, actor, submission_id)
        ]


class ReviewerOption(BaseModel):
    id: UUID
    display_name: str


@router.get("/reviewers", tags=["submissions"])
def reviewers(actor: Actor, session: DatabaseSession, response: Response) -> list[ReviewerOption]:
    response.headers["Cache-Control"] = "private, no-store"
    with review_errors():
        require_role(actor, Role.REVIEWER)
        accounts = session.scalars(
            select(Account).where(Account.role == Role.REVIEWER, Account.active.is_(True))
            .order_by(Account.display_name, Account.id)
        )
        return [
            ReviewerOption(id=account.id, display_name=account.display_name) for account in accounts
        ]


@router.put("/submissions/{submission_id}/reviewer", tags=["submissions"])
def set_reviewer(
    submission_id: UUID, assignment: ReviewerAssignmentInput, actor: Actor,
    session: DatabaseSession, response: Response,
) -> SubmissionDetail:
    response.headers["Cache-Control"] = "private, no-store"
    with review_errors():
        assign_reviewer(
            session, actor, submission_id, assignment.reviewer_id,
            expected_reviewer_id=assignment.expected_reviewer_id,
        )
        result = submission_versions(session, actor, submission_id)[0]
        session.commit()
        return result


@router.post("/versions/{version_id}/decisions", status_code=201, tags=["reviews"])
def decide(
    version_id: UUID, decision: DecisionInput, actor: Actor,
    session: DatabaseSession, response: Response, idempotency_key: OptionalIdempotencyKey = None,
) -> DecisionState:
    response.headers["Cache-Control"] = "private, no-store"
    with review_errors():
        require_role(actor, Role.REVIEWER)
        reason = decision.reason.strip()
        payload = decision.model_copy(update={"reason": reason}).model_dump(
            mode="json", exclude_unset=True,
        )
        digest = request_digest({"action": "decision", "version_id": str(version_id), **payload})
        # Preserve clients that predate explicit keys with a reserved, payload-scoped key.
        key = idempotency_key or f":decision:{digest}"
        result = DecisionState.model_validate(once(
            session, actor, key, digest, Decision, lambda: record_decision(
                session, actor, version_id, decision.outcome, reason, run_id=decision.run_id,
                expected_decision_id=decision.expected_decision_id
                if "expected_decision_id" in decision.model_fields_set else False,
                expected_review_state_id=decision.expected_review_state_id
                if "expected_review_state_id" in decision.model_fields_set else False,
                handoff_reviewer_id=decision.handoff_reviewer_id,
                expected_reviewer_id=decision.expected_reviewer_id
                if "expected_reviewer_id" in decision.model_fields_set else False,
                review_mode=decision.review_mode,
                handling_seconds=decision.handling_seconds,
            ),
        ))
        session.commit()
        return result


@router.post(
    "/versions/{version_id}/reviews/{run_id}/assessments", status_code=201, tags=["reviews"],
)
def set_assessment(
    version_id: UUID, run_id: UUID, assessment: AssessmentInput, actor: Actor,
    session: DatabaseSession, response: Response, idempotency_key: IdempotencyKey,
) -> Assessment:
    response.headers["Cache-Control"] = "private, no-store"
    with review_errors():
        require_role(actor, Role.REVIEWER)
        reason, correction, evidence = (
            assessment.reason.strip(), assessment.correction.strip(), assessment.evidence.strip(),
        )
        payload = assessment.model_copy(update={
            "reason": reason, "correction": correction, "evidence": evidence,
        }).model_dump(mode="json")
        digest = request_digest({
            "action": "assessment", "version_id": str(version_id), "run_id": str(run_id), **payload,
        })
        event = once(
            session, actor, idempotency_key, digest, AuditEvent, lambda: record_assessment(
                session, actor, version_id, run_id, assessment.target, assessment.judgment,
                reason, correction, evidence, assessment.expected_assessment_id,
                assessment.finding_severity,
            ),
        )
        result = Assessment.from_event(event)
        session.commit()
        return result


@router.post(
    "/versions/{version_id}/findings/{finding_id}/overrides", status_code=201, tags=["reviews"],
)
def set_finding_override(
    version_id: UUID, finding_id: UUID, override: OverrideInput, actor: Actor,
    session: DatabaseSession, response: Response, idempotency_key: IdempotencyKey,
) -> OverrideDetail:
    response.headers["Cache-Control"] = "private, no-store"
    with review_errors():
        require_role(actor, Role.REVIEWER)
        reason = override.reason.strip()
        payload = override.model_copy(update={"reason": reason}).model_dump(mode="json")
        digest = request_digest({
            "action": "override", "version_id": str(version_id), "finding_id": str(finding_id),
            **payload,
        })
        result = OverrideDetail.model_validate(once(
            session, actor, idempotency_key, digest, FindingOverride, lambda: override_finding(
                session, actor, version_id, finding_id, override.disposition, reason,
                expected_override_id=override.expected_override_id,
            ),
        ))
        session.commit()
        return result


@uploads.post("/submissions", status_code=202, tags=["submissions"])
def submit(
    actor: Actor,
    session: DatabaseSession,
    response: Response,
    idempotency_key: IdempotencyKey,
    product_id: Annotated[UUID, Form()],
    campaign: CampaignForm,
    file: Annotated[list[UploadFile] | None, File()] = None,
    google_drive_url: Annotated[list[str] | None, Form()] = None,
    due_on: Annotated[date | None, Form()] = None,
) -> ReviewAccepted:
    with review_errors():
        require_role(actor, Role.SUBMITTER)
        upload = submitted_materials(file, google_drive_url)
        digest = request_digest({
            "action": "submit",
            "product_id": str(product_id),
            "campaign": campaign_payload(campaign),
            "due_on": due_on.isoformat() if due_on is not None else None,
        }, upload)
        run = once(session, actor, idempotency_key, digest, ReviewRun, lambda: queue_submission(
            session, actor, product_id, campaign, upload, due_on=due_on,
        )[1])
        return accepted(session, actor, response, run)


@uploads.post("/submissions/{submission_id}/versions", status_code=202, tags=["submissions"])
def revise(
    submission_id: UUID,
    actor: Actor,
    session: DatabaseSession,
    response: Response,
    idempotency_key: IdempotencyKey,
    campaign: CampaignForm,
    file: Annotated[list[UploadFile] | None, File()] = None,
    google_drive_url: Annotated[list[str] | None, Form()] = None,
    base_version_id: Annotated[UUID | None, Form()] = None,
) -> ReviewAccepted:
    with review_errors():
        require_role(actor, Role.SUBMITTER)
        upload = submitted_materials(file, google_drive_url)
        payload: JsonObject = {
            "action": "revise", "submission_id": str(submission_id),
            "campaign": campaign_payload(campaign),
        }
        if base_version_id is not None:
            payload["base_version_id"] = str(base_version_id)
        digest = request_digest(payload, upload)
        run = once(session, actor, idempotency_key, digest, ReviewRun, lambda: queue_revision(
            session, actor, submission_id, campaign, upload, base_version_id=base_version_id,
        )[1])
        return accepted(session, actor, response, run)


@router.post("/versions/{version_id}/reviews", status_code=202, tags=["reviews"])
def rerun(
    version_id: UUID, actor: Actor, session: DatabaseSession, response: Response,
    idempotency_key: IdempotencyKey,
) -> ReviewAccepted:
    with review_errors():
        require_role(actor, Role.REVIEWER)
        digest = request_digest({"action": "rerun", "version_id": str(version_id)})
        run = once(session, actor, idempotency_key, digest, ReviewRun, lambda: queue_review(
            session, actor, version_id, engine_version=ENGINE_VERSION,
        ))
        return accepted(session, actor, response, run)


@router.get("/versions/{version_id}/reviews", tags=["reviews"])
def history(
    version_id: UUID, actor: Actor, session: DatabaseSession, response: Response,
) -> list[RunState]:
    response.headers["Cache-Control"] = "private, no-store"
    with review_errors():
        runs = [
            RunState.model_validate(run) for run in list_review_progress(session, actor, version_id)
        ]
    if actor.role == Role.SUBMITTER:
        return [run.model_copy(update={"error": None}) for run in runs]
    return runs


@router.get("/versions/{version_id}/reviews/{run_id}/progress", tags=["reviews"])
def progress(
    version_id: UUID, run_id: UUID, actor: Actor, session: DatabaseSession, response: Response,
) -> Progress:
    response.headers["Cache-Control"] = "private, no-store"
    with review_errors():
        run, steps = review_progress(session, actor, version_id, run_id)
        result = Progress.model_validate({"run": run, "steps": steps})
    if actor.role == Role.SUBMITTER:
        result.run.error = None
        for step in result.steps:
            step.error = None
    return result


@router.get("/versions/{version_id}/reviews/{run_id}", tags=["reviews"])
def execution(
    version_id: UUID, run_id: UUID, actor: Actor, session: DatabaseSession, response: Response,
) -> ExecutionDetail:
    response.headers["Cache-Control"] = "private, no-store"
    with review_errors():
        return ExecutionDetail.model_validate(
            read_review(session, actor, version_id, run_id), from_attributes=True,
        )


router.include_router(uploads)


class DemoProfileOption(BaseModel):
    id: str
    display_name: str
    role: Role
    organization_name: str | None


def require_demo_access(request: Request) -> None:
    if not demo_access_enabled(request):
        raise HTTPException(404, "Demo profiles are unavailable.")


@router.get("/auth/demo-profiles", tags=["auth"], dependencies=[Depends(require_demo_access)])
def demo_profiles(session: DatabaseSession, response: Response) -> list[DemoProfileOption]:
    response.headers["Cache-Control"] = "no-store"
    profiles = []
    for key, profile in DEMO_PROFILES.items():
        account = find_demo_account(session, profile)
        if account is None:
            continue
        organization = (
            session.get(Organization, account.organization_id) if account.organization_id else None
        )
        profiles.append(DemoProfileOption(
            id=key, display_name=account.display_name, role=account.role,
            organization_name=organization.name if organization else None,
        ))
    return profiles


class DemoRestoreInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed: StrictBool


def require_demo_restore(request: Request) -> None:
    require_demo_access(request)
    origin = f"{request.url.scheme}://{request.url.netloc}"
    if request.headers.get("origin") != origin:
        raise HTTPException(403, "Restore must be requested from the local ClearPath demo page.")


@router.post("/demo/reset", tags=["demo"], dependencies=[Depends(require_demo_restore)])
def reset_demo(data: DemoRestoreInput, session: DatabaseSession) -> dict[str, int]:
    if not data.confirmed:
        raise HTTPException(422, "Confirm that you want to restore the demo data.")
    with review_errors(), session.begin():
        restored = restore_demo_defaults(session)
    return {"submissions": restored}


class AccountIdentity(BaseModel):
    id: UUID
    email: str
    display_name: str
    role: Role
    organization_id: UUID | None
    organization_name: str | None
    organization_kind: OrganizationKind | None


@router.get("/auth/me", tags=["auth"])
def who_am_i(actor: Actor, session: DatabaseSession, response: Response) -> AccountIdentity:
    organization = (
        session.get(Organization, actor.organization_id) if actor.organization_id else None
    )
    response.headers["Cache-Control"] = "private, no-store"
    return AccountIdentity(
        id=actor.id,
        email=actor.email,
        display_name=actor.display_name,
        role=actor.role,
        organization_id=actor.organization_id,
        organization_name=organization.name if organization else None,
        organization_kind=organization.kind if organization else None,
    )


@router.get(
    "/versions/{version_id}/assets/{asset_id}",
    tags=["submissions"],
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
def download_attachment(
    version_id: UUID, asset_id: UUID, actor: Actor, session: DatabaseSession,
) -> Response:
    return asset_response(version_id, actor, session, asset_id)


@router.get(
    "/versions/{version_id}/asset",
    tags=["submissions"],
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
def download_asset(version_id: UUID, actor: Actor, session: DatabaseSession) -> Response:
    return asset_response(version_id, actor, session)


def asset_response(
    version_id: UUID, actor: Principal, session: Session, asset_id: UUID | None = None,
) -> Response:
    try:
        asset = read_asset(session, actor, version_id, asset_id)
    except AccessDenied as error:
        raise HTTPException(status_code=403, detail=str(error)) from error
    except MissingRecord as error:
        raise HTTPException(status_code=404, detail="Submission version not found.") from error
    return Response(
        asset.content,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(asset.filename, safe=""),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
