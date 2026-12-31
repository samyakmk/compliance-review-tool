"""Anonymous Google download boundary tests with synthetic responses."""

from time import monotonic

import httpx
import pytest
from review_examples import asset, catalog
from test_review_engine import EMAIL, MemoryJournal, ScriptedModel

from app.engine import pipeline
from app.engine.drive import download_asset
from app.engine.types import ReviewError
from app.models import MAX_ASSET_BYTES, Category, Stage

DOC = "https://docs.google.com/document/d/fixture/edit?usp=sharing"
FILE = "https://drive.google.com/file/d/fixture/view?resourcekey=0-test"


def test_download_follows_google_content_redirect_without_forwarding_cookies() -> None:
    def google(request: httpx.Request) -> httpx.Response:
        assert "cookie" not in request.headers and "authorization" not in request.headers
        assert request.headers["accept-encoding"] == "identity"
        if request.url.host == "drive.google.com":
            assert request.url.path == "/uc"
            assert dict(request.url.params) == {
                "id": "fixture", "export": "download", "resourcekey": "0-test",
            }
            return httpx.Response(303, headers={
                "Location": "https://drive.usercontent.google.com/download?id=fixture",
                "Set-Cookie": "unused=value; Domain=.google.com; Path=/",
            })
        assert request.url.host == "drive.usercontent.google.com"
        return httpx.Response(200, headers={
            "Content-Type": "application/octet-stream",
            "Content-Disposition": 'attachment; filename="creative.txt"',
        }, stream=httpx.ByteStream(b"Fictional creative copy."))

    with httpx.Client(transport=httpx.MockTransport(google)) as client:
        result = download_asset(client, FILE, 2, monotonic() + 5)
    assert result.drive_link_number == 2
    assert result.media_type == "text/plain" and result.content == b"Fictional creative copy."


@pytest.mark.parametrize(("location", "code"), [
    ("https://example.org/download", "drive_download"),
    ("https://drive.usercontent.google.com@localhost/download", "drive_download"),
    ("https://accounts.google.com/ServiceLogin", "drive_access"),
])
def test_rejects_redirects_outside_download_routes(location: str, code: str) -> None:
    def redirect(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "drive.google.com"
        return httpx.Response(302, headers={"Location": location})

    with (httpx.Client(transport=httpx.MockTransport(redirect), follow_redirects=True) as client,
          pytest.raises(ReviewError, match=code)):
        download_asset(client, FILE, 1, monotonic() + 5)


@pytest.mark.parametrize(("kind", "content", "code"), [
    ("text/html", b"<html>Sign in to Google</html>", "drive_access"),
    ("text/plain", b"x" * (MAX_ASSET_BYTES + 1), "file_size"),
])
def test_rejects_html_and_oversized_streams(kind: str, content: bytes, code: str) -> None:
    def google(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"Content-Type": kind}, stream=httpx.ByteStream(content))

    with (httpx.Client(transport=httpx.MockTransport(google)) as client,
          pytest.raises(ReviewError, match=code)):
        download_asset(client, FILE, 1, monotonic() + 5)


def test_link_only_review_uses_pdf_export_and_records_partial_coverage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    creative = asset("ambiguous-mortgage.pdf")

    def google(request: httpx.Request) -> httpx.Response:
        if request.url.host == "drive.google.com":
            return httpx.Response(403)
        assert str(request.url) == "https://docs.google.com/document/d/fixture/export?format=pdf"
        return httpx.Response(200, headers={"Content-Type": "application/pdf"},
                              stream=httpx.ByteStream(creative.content))

    client = httpx.Client(transport=httpx.MockTransport(google))
    monkeypatch.setattr(pipeline, "Client", lambda **_: client)
    model = ScriptedModel(
        {"issues": [], "policy_assessments": [], "disclosure_assessments": []},
        {"pages": [{"page": 1, "has_unreadable_text": False,
                    "blocks": [{"region": "middle", "text": "Get prequalified"}]}]},
    )
    journal = MemoryJournal()
    result = pipeline.review_asset(
        None, catalog(Category.MORTGAGE_PREQUALIFICATION, EMAIL), EMAIL, model,
        google_drive_links=(FILE, DOC), journal=journal, supporting_material="Caption for review.",
    )
    assert journal.started == list(Stage)
    extraction = journal.results[Stage.EXTRACT_CONTENT]
    assert any(item["locator"].startswith("Google Drive link 2 · ") for item in extraction.evidence)
    assert any(item["quote"] == "Caption for review." for item in extraction.evidence)
    assert "sha256" in str(extraction.result["google_drive_assets"])
    assert "Google Drive link 1 needs manual review" in str(result.summary["reviewer_notes"])
    assert any(item["type"] == "input_file" for item in model.requests[-1])


def test_unavailable_link_only_review_fails_extraction_without_calling_model() -> None:
    folder = "https://drive.google.com/drive/folders/fixture"
    model = ScriptedModel()
    journal = MemoryJournal()
    with pytest.raises(ReviewError, match=r"drive_assets_unavailable: Google Drive link 1"):
        pipeline.review_asset(None, catalog(Category.PERSONAL_LOAN, EMAIL), EMAIL, model,
                              google_drive_links=(folder,), journal=journal)
    assert not model.requests
    assert journal.started == [Stage.EXTRACT_CONTENT]
