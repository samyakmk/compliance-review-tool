"""Minimal HTTP integration for account identity and version-scoped asset access."""

from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import AccessDenied, MissingRecord, Principal, authenticate
from app.data import read_asset
from app.db import get_session
from app.models import Role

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
