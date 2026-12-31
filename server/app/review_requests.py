"""Account-scoped idempotency for lifecycle mutations."""

from collections.abc import Callable
from hashlib import sha256
from json import dumps

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, StateConflict
from app.data import Materials, Upload
from app.models import (
    Account,
    AuditEvent,
    Decision,
    FindingOverride,
    JsonObject,
    ReviewRequest,
    ReviewRun,
)

RECEIPT_FIELDS = {
    ReviewRun: "run_id", Decision: "decision_id", FindingOverride: "override_id",
    AuditEvent: "assessment_id",
}


def _file_payload(upload: Upload) -> JsonObject:
    return {
        "filename": upload.filename,
        "media_type": upload.media_type,
        "sha256": sha256(upload.content).hexdigest(),
    }


def request_digest(metadata: JsonObject, upload: Upload | Materials | None = None) -> str:
    payload = dict(metadata)
    if isinstance(upload, Materials):
        if len(upload.files) == 1 and not upload.google_drive_links:
            payload["asset"] = _file_payload(upload.files[0])
        else:
            payload["assets"] = [_file_payload(file) for file in upload.files]
            payload["google_drive_links"] = [*upload.google_drive_links]
    elif upload is not None:
        payload["asset"] = _file_payload(upload)
    encoded = dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(encoded.encode("ascii")).hexdigest()


def once[T: (ReviewRun, Decision, FindingOverride, AuditEvent)](
    session: Session,
    actor: Principal,
    key: str,
    digest: str,
    model: type[T],
    create: Callable[[], T],
) -> T:
    # Serialize writes for this account, including a key that does not exist yet.
    # FOR NO KEY UPDATE is compatible with foreign-key checks on the account.
    session.execute(
        select(Account.id).where(Account.id == actor.id).with_for_update(key_share=True)
    )
    field = RECEIPT_FIELDS[model]
    receipt = session.get(ReviewRequest, (actor.id, key))
    if receipt is not None:
        if receipt.request_digest != digest:
            raise StateConflict("This Idempotency-Key was used for a different request.")
        return session.get_one(model, getattr(receipt, field))
    result = create()
    session.add(ReviewRequest(
        actor_id=actor.id, key=key, request_digest=digest, **{field: result.id},
    ))
    return result
