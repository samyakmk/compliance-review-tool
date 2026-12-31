from asyncio import to_thread
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Event, Thread
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api import router
from app.catalog_api import router as catalog_router
from app.config import REPO_ROOT, load_settings
from app.db import database_url, session_factory
from app.engine.worker import run_worker


@asynccontextmanager
async def review_lifespan(_: FastAPI) -> AsyncIterator[None]:
    if not load_settings().database_url:
        yield
        return
    stop = Event()
    worker = Thread(
        target=run_worker,
        args=(session_factory(database_url()), stop),
        name="clearpath-reviews",
        daemon=True,
    )
    worker.start()
    try:
        yield
    finally:
        stop.set()
        await to_thread(worker.join, 1)


def create_app(client_dist: Path | None = None) -> FastAPI:
    app = FastAPI(
        title="ClearPath API",
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
        lifespan=review_lifespan,
    )

    app.include_router(router)
    app.include_router(catalog_router)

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
