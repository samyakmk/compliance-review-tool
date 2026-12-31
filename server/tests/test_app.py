from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import create_app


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
async def test_production_app_serves_ui_and_preserves_api_errors(tmp_path: Path) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "sample.js").write_text("export {};")
    (tmp_path / "index.html").write_text("<html>ClearPath</html>")

    transport = ASGITransport(app=create_app(tmp_path))
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        for path in ("/", "/submit", "/queue", "/reviews/CP-1048", "/policies"):
            page = await client.get(path)
            assert page.status_code == 200
            assert page.text == "<html>ClearPath</html>"
            assert page.headers["Cache-Control"] == "no-cache"

        assert (await client.get("/assets/sample.js")).text == "export {};"
        assert (await client.get("/assets/missing.js")).status_code == 404
        assert (await client.get("/api/missing")).status_code == 404
        assert (await client.get("/api/health")).json() == {"status": "ok"}
        assert (await client.get("/.env")).status_code == 404


def test_start_requires_build_output(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="npm run build"):
        create_app(tmp_path)
