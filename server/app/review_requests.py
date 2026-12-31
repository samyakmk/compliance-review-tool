"""Idempotent HTTP writes that create or schedule a review."""

from collections.abc import Callable
from hashlib import sha256
from json import dumps

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, StateConflict
from app.data import Upload
from app.models import Account, JsonObject, ReviewRequest, ReviewRun


def request_digest(metadata: JsonObject, upload: Upload | None = None) -> str:
    payload = dict(metadata)
    if upload is not None:
        payload["asset"] = {
            "filename": upload.filename,
            "media_type": upload.media_type,
            "sha256": sha256(upload.content).hexdigest(),
        }
    encoded = dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(encoded.encode("ascii")).hexdigest()


def once(
    session: Session,
    actor: Principal,
    key: str,
    digest: str,
    create: Callable[[], ReviewRun],
) -> ReviewRun:
    # Serialize writes for this account, including a key that does not exist yet.
    # FOR NO KEY UPDATE is compatible with foreign-key checks on the account.
    session.execute(
        select(Account.id).where(Account.id == actor.id).with_for_update(key_share=True)
    )
    receipt = session.get(ReviewRequest, (actor.id, key))
    if receipt is not None:
        if receipt.request_digest != digest:
            raise StateConflict("This Idempotency-Key was used for a different request.")
        return session.get_one(ReviewRun, receipt.run_id)
    run = create()
    session.add(ReviewRequest(actor_id=actor.id, key=key, request_digest=digest, run_id=run.id))
    return run
