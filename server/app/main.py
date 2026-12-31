from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api import router
from app.config import REPO_ROOT


def create_app(client_dist: Path | None = None) -> FastAPI:
    app = FastAPI(
        title="ClearPath API",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
    )

    app.include_router(router)

    @app.get("/api/health", tags=["system"])
    def health() -> dict[str, Literal["ok"]]:
        return {"status": "ok"}

    if client_dist is not None:
        index = client_dist / "index.html"
        assets = client_dist / "assets"
        if not index.is_file() or not assets.is_dir():
            raise RuntimeError("Run npm run build before npm start.")
        app.mount("/assets", StaticFiles(directory=assets), name="client-assets")

        @app.get("/{path:path}", include_in_schema=False)
        def serve_client(path: str) -> FileResponse:
            first_segment = path.split("/", 1)[0]
            if first_segment not in {"", "submit", "queue", "reviews", "policies"}:
                raise HTTPException(status_code=404, detail="Not Found")
            return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return app


def create_production_app() -> FastAPI:
    return create_app(REPO_ROOT / "client" / "dist")
