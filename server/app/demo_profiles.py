"""Preset account selection for the local, fictional ClearPath demo."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.requests import Request

from app.config import load_settings
from app.models import Account, Role

PROFILE_HEADER = "X-ClearPath-Demo-Profile"
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}


@dataclass(frozen=True)
class DemoProfile:
    email: str
    role: Role


DEMO_PROFILES = {
    "submitter": DemoProfile("growth@clearpath.example", Role.SUBMITTER),
    "reviewer": DemoProfile("reviewer@clearpath.example", Role.REVIEWER),
    "policy-admin": DemoProfile("policy@clearpath.example", Role.POLICY_ADMIN),
}


def demo_access_enabled(request: Request) -> bool:
    # Require a local destination as well as a local peer to reject DNS rebinding.
    return (
        getattr(request.app.state, "allow_demo", False) is True
        and request.url.hostname in LOOPBACK_HOSTS
        and request.client is not None
        and request.client.host in LOOPBACK_HOSTS
        and load_settings().demo_mode
    )


def find_demo_account(session: Session, profile: DemoProfile) -> Account | None:
    return session.scalar(select(Account).where(
        Account.email == profile.email,
        Account.role == profile.role,
        Account.active.is_(True),
    ))
