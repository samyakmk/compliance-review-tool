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
from pydantic import BaseModel, TypeAdapter, ValidationError
from sqlalchemy.orm import Session
from starlette.types import Message

from app.api_types import ExecutionDetail, ProductOption, Progress, ReviewAccepted, RunState
from app.auth import (
    AccessDenied,
    MissingRecord,
    Principal,
    StateConflict,
    authenticate,
    require_role,
)
from app.catalog import current_products
from app.data import Campaign, Upload, get_version, read_asset
from app.db import get_session
from app.engine.extract import SUPPORTED_TYPES
from app.engine.types import ENGINE_VERSION
from app.engine.worker import queue_revision, queue_submission
from app.models import MAX_ASSET_BYTES, Channel, JsonObject, JsonValue, ReviewRun, Role
from app.review_requests import once, request_digest
from app.reviews import list_review_progress, queue_review, read_review, review_progress

router = APIRouter(prefix="/api")
bearer = HTTPBearer(auto_error=False)

DatabaseSession = Annotated[Session, Depends(get_session)]


def require_token(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> str:
    if credentials is None:
        raise _unauthorized()
    return credentials.credentials


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="A valid bearer token is required.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def current_actor(
    token: Annotated[str, Depends(require_token)],
    session: DatabaseSession,
) -> Principal:
    actor = authenticate(session, token)
    if actor is None:
        raise _unauthorized()
    return actor


Actor = Annotated[Principal, Depends(current_actor)]
IdempotencyKey = Annotated[str, Header(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._-]+$")]
context_adapter = TypeAdapter(dict[str, JsonValue])


class AssetUploadRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[object, object, Response]]:
        handle = super().get_route_handler()
        limit = MAX_ASSET_BYTES + 128 * 1024  # Allow space for multipart metadata.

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
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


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


@uploads.post("/submissions", status_code=202, tags=["submissions"])
def submit(
    actor: Actor,
    session: DatabaseSession,
    response: Response,
    idempotency_key: IdempotencyKey,
    product_id: Annotated[UUID, Form()],
    campaign: CampaignForm,
    file: Annotated[UploadFile, File()],
    due_on: Annotated[date | None, Form()] = None,
) -> ReviewAccepted:
    with review_errors():
        require_role(actor, Role.SUBMITTER)
        upload = asset_upload(file)
        digest = request_digest({
            "action": "submit",
            "product_id": str(product_id),
            "campaign": campaign_payload(campaign),
            "due_on": due_on.isoformat() if due_on is not None else None,
        }, upload)
        run = once(session, actor, idempotency_key, digest, lambda: queue_submission(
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
    file: Annotated[UploadFile, File()],
) -> ReviewAccepted:
    with review_errors():
        require_role(actor, Role.SUBMITTER)
        upload = asset_upload(file)
        digest = request_digest({
            "action": "revise", "submission_id": str(submission_id),
            "campaign": campaign_payload(campaign),
        }, upload)
        run = once(session, actor, idempotency_key, digest, lambda: queue_revision(
            session, actor, submission_id, campaign, upload,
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
        run = once(session, actor, idempotency_key, digest, lambda: queue_review(
            session, actor, version_id, engine_version=ENGINE_VERSION,
        ))
        return accepted(session, actor, response, run)


@router.get("/versions/{version_id}/reviews", tags=["reviews"])
def history(
    version_id: UUID, actor: Actor, session: DatabaseSession, response: Response,
) -> list[RunState]:
    response.headers["Cache-Control"] = "private, no-store"
    with review_errors():
        return [
            RunState.model_validate(run) for run in list_review_progress(session, actor, version_id)
        ]


@router.get("/versions/{version_id}/reviews/{run_id}/progress", tags=["reviews"])
def progress(
    version_id: UUID, run_id: UUID, actor: Actor, session: DatabaseSession, response: Response,
) -> Progress:
    response.headers["Cache-Control"] = "private, no-store"
    with review_errors():
        run, steps = review_progress(session, actor, version_id, run_id)
        return Progress.model_validate({"run": run, "steps": steps})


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


class AccountIdentity(BaseModel):
    id: UUID
    email: str
    display_name: str
    role: Role
    organization_id: UUID | None


@router.get("/auth/me", tags=["auth"])
def who_am_i(actor: Actor, response: Response) -> AccountIdentity:
    response.headers["Cache-Control"] = "private, no-store"
    return AccountIdentity(
        id=actor.id,
        email=actor.email,
        display_name=actor.display_name,
        role=actor.role,
        organization_id=actor.organization_id,
    )


@router.get(
    "/versions/{version_id}/asset",
    tags=["submissions"],
    response_class=Response,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
def download_asset(version_id: UUID, actor: Actor, session: DatabaseSession) -> Response:
    try:
        asset = read_asset(session, actor, version_id)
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
