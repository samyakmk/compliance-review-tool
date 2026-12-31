"""HTTP errors and production diagnostics that omit request data."""

import logging
from uuid import uuid4

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

LOGGER = logging.getLogger("app.http")
REQUEST_FAILURE = "Request failed (incident=%s)."
RESPONSE_EVENT = "HTTP response (endpoint=%s, status=%d)."

# Validation locations can contain keys supplied by the caller, including nested map keys.
PUBLIC_FIELDS = frozenset({
    "asset_id", "audience", "base_version_id", "category", "channel", "claims", "code", "context",
    "disclosures", "disposition", "due_on", "expected_decision_id", "expected_override_id",
    "expected_reviewer_id", "expected_revision", "file", "finding_id", "google_drive_url",
    "idempotency-key", "kind",
    "name", "organization_kind", "outcome", "product_id", "reason", "requirement",
    "reviewer_id", "revision_id", "run_id", "scenario", "source", "submission_id",
    "terms", "title", "version_id",
})
VALIDATION_MESSAGES = {
    "date_from_datetime_parsing": "Use a valid date.",
    "enum": "Choose a supported value.",
    "extra_forbidden": "Remove unexpected fields.",
    "json_invalid": "Use valid JSON.",
    "missing": "This field is required.",
    "string_too_long": "This text is too long.",
    "string_too_short": "Enter a value.",
    "uuid_parsing": "Use a valid identifier.",
}


async def public_validation_error(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, RequestValidationError)
    detail = []
    for item in error.errors():
        parts: tuple[object, ...] = item["loc"]
        section = parts[0] if parts else None
        field = parts[1] if len(parts) > 1 else None
        location = [
            section if isinstance(section, str) and section in {"body", "header", "path", "query"}
            else "request"
        ]
        if isinstance(field, str) and field in PUBLIC_FIELDS and item["type"] != "extra_forbidden":
            location.append(field)
        message = VALIDATION_MESSAGES.get(item["type"], "Enter a valid value.")
        entry = {"loc": location, "msg": message}
        if entry not in detail:
            detail.append(entry)
    return JSONResponse({"detail": detail}, status_code=422)


class SafeHTTPMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        status: int | None = None

        async def send_response(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers.setdefault("Referrer-Policy", "no-referrer")
                if scope["path"].startswith("/api/"):
                    headers.setdefault("Cache-Control", "private, no-store")
            await send(message)

        try:
            await self.app(scope, receive, send_response)
        except Exception:
            # Starlette's outer server-error handler would otherwise re-raise to Uvicorn.
            incident = uuid4().hex
            LOGGER.error(REQUEST_FAILURE, incident)
            if status is None:
                response = JSONResponse(
                    {"detail": "Internal server error."}, status_code=500,
                    headers={"X-Request-ID": incident},
                )
                await response(scope, receive, send_response)
        finally:
            if status is not None:
                # The declared endpoint name comes from code. Raw request targets may hold secrets.
                endpoint = getattr(scope.get("route"), "name", "unmatched")
                LOGGER.info(RESPONSE_EVENT, endpoint, status)


SERVER_EVENTS = {
    "Started server process [%d]": "Server process started.",
    "Finished server process [%d]": "Server process stopped.",
    "Waiting for application startup.": "Starting application.",
    "Application startup complete.": "Application started.",
    "Application startup failed. Exiting.": "Application startup failed.",
    "Shutting down": "Stopping server.",
    "Application shutdown complete.": "Application stopped.",
    "Invalid HTTP request received.": "Invalid HTTP request received.",
}


class SafeServerEvents(logging.Filter):
    """Keep Uvicorn lifecycle signals and replace free-form server diagnostics."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.msg
        event = SERVER_EVENTS.get(message) if isinstance(message, str) else None
        if event is None and isinstance(message, str) and message.startswith("Uvicorn running on "):
            event = "Server listening."
        if event is None:
            if record.levelno < logging.WARNING:
                return False
            event = "Server reported a warning or failure."
        record.msg = event
        record.args = ()
        return omit_traceback(record)


class SafeApplicationEvents(logging.Filter):
    """Only application events with a defined set of safe fields reach the log sink."""

    def filter(self, record: logging.LogRecord) -> bool:
        if record.msg in (REQUEST_FAILURE, RESPONSE_EVENT, "Review worker iteration failed."):
            return omit_traceback(record)
        return False


def omit_traceback(record: logging.LogRecord) -> bool:
    record.exc_info = None
    record.exc_text = None
    record.stack_info = None
    return True
