"""Retrieve downloadable, link-shared Google assets without a Google session."""

import re
from time import monotonic
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import httpx

from app.engine.extract import SUPPORTED_TYPES
from app.engine.types import AssetSource, ReviewError
from app.models import MAX_ASSET_BYTES

DOWNLOAD_BUDGET = 35
_REQUEST_TIMEOUT = 8
_MAX_REDIRECTS = 4
_ID = r"[A-Za-z0-9_-]+"
_EDITORS = {
    "document": {"docs.google.com"},
    "spreadsheets": {"docs.google.com", "sheets.google.com"},
    "presentation": {"docs.google.com", "slides.google.com"},
    "drawings": {"docs.google.com", "drawings.google.com"},
}
_SIGNATURES = {b"%PDF-": "application/pdf", b"\x89PNG\r\n\x1a\n": "image/png",
               b"\xff\xd8\xff": "image/jpeg"}
_EXTENSIONS = {"application/pdf": "pdf", "image/png": "png", "image/jpeg": "jpg",
               "text/plain": "txt"}


def _download_url(link: str) -> str:
    parsed = urlsplit(link)
    host = parsed.netloc.lower()
    if parsed.scheme != "https":
        raise ReviewError("drive_link_type", "Use an HTTPS Google file link.")
    query = parse_qs(parsed.query)
    key = query.get("resourcekey", [""])[0]
    params = {"resourcekey": key} if re.fullmatch(_ID, key) else {}
    editor = re.match(rf"^/([^/]+)/(?:u/\d+/)?d/({_ID})(?:/|$)", parsed.path)
    if editor and host in _EDITORS.get(editor[1], set()):
        kind, file_id = editor.groups()
        suffix = "pdf" if kind in {"presentation", "drawings"} else ""
        export = f"https://docs.google.com/{kind}/d/{file_id}/export"
        if suffix:
            return f"{export}/{suffix}" + (f"?{urlencode(params)}" if params else "")
        return f"{export}?{urlencode({'format': 'pdf', **params})}"
    if host == "drive.google.com":
        file = re.match(rf"^/file/(?:u/\d+/)?d/({_ID})(?:/|$)", parsed.path)
        file_id = file[1] if file else ""
        if parsed.path in {"/open", "/uc"}:
            file_id = query.get("id", [""])[0]
        if re.fullmatch(_ID, file_id):
            download = urlencode({"export": "download", "id": file_id, **params})
            return f"https://drive.google.com/uc?{download}"
    raise ReviewError(
        "drive_link_type",
        "Use an individual Drive file, Google Doc, Sheet, Slide deck or Drawing.",
    )


def _redirect_url(current: str, location: str) -> str:
    if not location or len(location) > 8192 or re.search(r"[\s\\\x00-\x1f\x7f]", location):
        raise ReviewError("drive_download", "Google returned an invalid download redirect.")
    url = urljoin(current, location)
    parsed = urlsplit(url)
    host = parsed.netloc.lower()
    if parsed.scheme == "https":
        if host == "accounts.google.com":
            raise ReviewError(
                "drive_access", "Google requires sign-in. Check sharing and download access.",
            )
        if (host, parsed.path) in {
            ("drive.google.com", "/uc"), ("drive.usercontent.google.com", "/download"),
        } or (re.fullmatch(r"doc-[a-z0-9-]+\.googleusercontent\.com", host)
              and parsed.path.startswith(("/export/", "/docs/"))):
            return url
        if host == "docs.google.com":
            return _download_url(url)
    raise ReviewError("drive_download", "Google returned an unsupported download redirect.")


def _read(response: httpx.Response, deadline: float) -> tuple[str, bytes]:
    declared = response.headers.get("content-type", "").partition(";")[0].strip().lower()
    if declared not in {*SUPPORTED_TYPES, "", "application/octet-stream"}:
        if declared == "text/html":
            raise ReviewError(
                "drive_access", "Google did not provide a file. Check sharing and download access.",
            )
        raise ReviewError("unsupported_file", "Use PDF, PNG, JPEG, or UTF-8 plain text.")
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise ReviewError("drive_download", "Google returned an unsupported content encoding.")
    length = response.headers.get("content-length", "")
    if length.isascii() and length.isdigit() and int(length) > MAX_ASSET_BYTES:
        raise ReviewError("file_size", "Provide a nonempty asset of at most 5 MiB.")
    content = bytearray()
    for chunk in response.iter_raw():
        if monotonic() >= deadline:
            raise ReviewError("drive_timeout", "The Google download timed out.", retryable=True)
        if len(content) + len(chunk) > MAX_ASSET_BYTES:
            raise ReviewError("file_size", "Provide a nonempty asset of at most 5 MiB.")
        content.extend(chunk)
    if not content:
        raise ReviewError("file_size", "Provide a nonempty asset of at most 5 MiB.")
    media_type = next((kind for prefix, kind in _SIGNATURES.items() if content.startswith(prefix)),
                      declared)
    disposition = response.headers.get("content-disposition", "").lower()
    if media_type in {"", "application/octet-stream"} and re.search(
        r"\.txt(?:[\";]|$)", disposition,
    ):
        media_type = "text/plain"
    if media_type not in SUPPORTED_TYPES:
        raise ReviewError("unsupported_file", "Use PDF, PNG, JPEG, or UTF-8 plain text.")
    return media_type, bytes(content)


def download_asset(client: httpx.Client, link: str, number: int, deadline: float) -> AssetSource:
    try:
        url = _download_url(link)
        for _ in range(_MAX_REDIRECTS + 1):
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise ReviewError("drive_timeout", "The Google download timed out.", retryable=True)
            client.cookies.clear()
            with client.stream(
                "GET", url, headers={"Accept-Encoding": "identity"},
                timeout=min(_REQUEST_TIMEOUT, remaining), follow_redirects=False,
            ) as response:
                if response.is_redirect:
                    url = _redirect_url(url, response.headers.get("location", ""))
                    continue
                if response.status_code in {401, 403, 404, 410}:
                    raise ReviewError(
                        "drive_access", "Check that anyone with the link can open and download it.",
                    )
                if response.status_code != 200:
                    raise ReviewError(
                        "drive_download", "Google could not provide the file.",
                        retryable=response.status_code in {408, 429} or response.is_server_error,
                    )
                kind, content = _read(response, deadline)
                return AssetSource(f"Google Drive link {number}.{_EXTENSIONS[kind]}", kind, content,
                                   drive_link_number=number)
    except httpx.TransportError:
        raise ReviewError("drive_download", "The Google download could not complete.",
                          retryable=True) from None
    except (ValueError, httpx.InvalidURL):
        raise ReviewError("drive_link_type", "The Google file link is invalid.") from None
    raise ReviewError("drive_download", "Google returned too many download redirects.")
