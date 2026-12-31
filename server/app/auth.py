"""Account-backed bearer authentication and service authorization."""

import re
from dataclasses import dataclass
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Account, Role


class AccessDenied(PermissionError):
    pass


class MissingRecord(LookupError):
    pass


class StateConflict(ValueError):
    pass


@dataclass(frozen=True)
class Principal:
    id: UUID
    email: str
    display_name: str
    role: Role
    organization_id: UUID | None

    @classmethod
    def from_account(cls, account: Account) -> "Principal":
        return cls(
            account.id, account.email, account.display_name, account.role, account.organization_id,
        )


def require_role(actor: Principal, *roles: Role) -> None:
    if actor.role not in roles:
        raise AccessDenied("This action is unavailable for your role.")


def authenticate(session: Session, token: str) -> Principal | None:
    # token_urlsafe(32) produces 43 base64url characters.
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
        return None
    account = session.scalar(
        select(Account).where(
            Account.active.is_(True),
            Account.token_digest == sha256(token.encode("ascii")).hexdigest(),
        )
    )
    if account is None:
        return None
    return Principal.from_account(account)


def rotate_token(session: Session, email: str) -> str:
    """Operator-only credential issuance. Commit before returning the token to its owner."""
    account = session.scalar(
        select(Account)
        .where(
            Account.email == email.strip().lower(),
            Account.active.is_(True),
        )
        .with_for_update()
    )
    if account is None:
        raise MissingRecord("No active account has that email.")
    token = token_urlsafe(32)
    account.token_digest = sha256(token.encode("ascii")).hexdigest()
    return token
