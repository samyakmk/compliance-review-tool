import logging
import subprocess
import sys
from pathlib import Path
from textwrap import dedent

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import review_errors
from app.catalog_api import ProductInput
from app.main import create_app, create_production_app


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_health_is_available_without_external_connections() -> None:
    transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}
        assert (await client.get("/api/openapi.json")).status_code == 200


@pytest.mark.anyio
async def test_production_app_serves_ui_and_disables_demo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    dist = tmp_path / "client" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "assets" / "sample.js").write_text("export {};")
    (dist / "index.html").write_text("<html>ClearPath</html>")
    monkeypatch.setattr("app.main.REPO_ROOT", tmp_path)
    monkeypatch.setenv("CLEARPATH_DEMO_MODE", "1")

    transport = ASGITransport(app=create_production_app())
    async with AsyncClient(transport=transport, base_url="http://localhost") as client:
        for path in ("/", "/submit", "/queue", "/reviews", "/reviews/CP-1048", "/policies"):
            page = await client.get(path)
            assert page.status_code == 200
            assert page.text == "<html>ClearPath</html>"
            assert page.headers["Cache-Control"] == "no-cache"

        assert (await client.get("/assets/sample.js")).text == "export {};"
        assert (await client.get("/assets/missing.js")).status_code == 404
        assert (await client.get("/api/missing")).status_code == 404
        assert (await client.get("/api/health")).json() == {"status": "ok"}
        assert (await client.get("/.env")).status_code == 404

        assert (await client.get("/api/auth/demo-profiles")).status_code == 404
        assert (await client.post(
            "/api/demo/reset", json={"confirmed": True}, headers={"Origin": "http://localhost"},
        )).status_code == 404
        demo_headers = {"X-ClearPath-Demo-Profile": "submitter"}
        assert (await client.get("/api/auth/me", headers=demo_headers)).status_code == 401
        response = await client.post("/api/demo/drafts/campaign", json={}, headers=demo_headers)
        assert response.status_code == 401


@pytest.mark.anyio
async def test_errors_omit_sensitive_input_and_keep_diagnostic_reference(
    caplog: pytest.LogCaptureFixture,
) -> None:
    private = "sentinel-private-request-content"
    app = create_app(allow_demo=False)

    @app.get("/api/test/error/{value}")
    def fail(value: str) -> None:
        with review_errors():
            raise ValueError(f"Unexpected failure with {value}")

    @app.post("/api/test/catalog")
    def catalog(_entry: ProductInput) -> None:
        pytest.fail("Validation should reject the input.")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://localhost") as client:
        with caplog.at_level(logging.INFO, logger="app.http"):
            failed = await client.get(
                f"/api/test/error/{private}",
                params={"query": private}, headers={"Authorization": f"Bearer {private}"},
            )
            invalid = await client.post("/api/test/catalog", json={
                "code": private + " invalid",
                "category": private,
                "terms": {private: {"value": {"sensitive": private}, "unit": ""}},
                private: private,
            })

    assert failed.status_code == 500
    assert failed.json() == {"detail": "Internal server error."}
    assert failed.headers["x-request-id"] in caplog.text
    assert invalid.status_code == 422
    assert {"loc": ["body", "category"], "msg": "Choose a supported value."} in (
        invalid.json()["detail"]
    )
    for response in (failed, invalid):
        assert response.headers["cache-control"] == "private, no-store"
        assert private not in response.text
    assert "endpoint=fail, status=500" in caplog.text
    assert "endpoint=catalog, status=422" in caplog.text
    assert private not in caplog.text
    assert all(record.exc_info is None for record in caplog.records)


def test_production_logging_suppresses_server_and_dependency_payloads() -> None:
    program = dedent("""
        import json
        import logging
        import logging.config
        import warnings

        with open("production-logging.json") as config:
            logging.config.dictConfig(json.load(config))
        logging.captureWarnings(True)
        secret = "sentinel-private-log-content"

        import openai

        for name in ("openai._base_client", "httpx", "psycopg", "pypdf", "uvicorn.access"):
            logging.getLogger(name).warning("Request: %s", secret)
        warnings.warn(secret)

        server = logging.getLogger("uvicorn.error")
        server.info("Application startup complete.")
        server.error("Traceback: " + secret)
        try:
            raise ValueError(secret)
        except ValueError:
            server.exception("Unexpected failure: %s", secret)
        app = logging.getLogger("app.http")
        app.error("Unexpected raw application detail: %s", secret)
        app.info("HTTP response (endpoint=%s, status=%d).", "health", 200)
    """)
    result = subprocess.run(
        [sys.executable, "-c", program], cwd=Path(__file__).resolve().parents[1],
        env={"OPENAI_LOG": "debug"}, capture_output=True, text=True, check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "Application started." in output
    assert "Server reported a warning or failure." in output
    assert "endpoint=health, status=200" in output
    assert "sentinel-private-log-content" not in output


def test_start_requires_build_output(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="npm run build"):
        create_app(tmp_path)
