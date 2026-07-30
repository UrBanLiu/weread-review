"""FastAPI application entrypoint.

Run with:  uvicorn app.main:app --reload --port 8000
(or `python -m app.main` which calls uvicorn internally)
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from app.api.router import api_router
from app.config import BACKEND_DIR, settings
from app.database import init_db
from app.scheduler import shutdown_scheduler, start_scheduler

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    logger.info("Database initialized")
    start_scheduler()
    if settings.sync_on_startup:
        # Fire-and-forget initial sync (fails gracefully if cookies unset).
        asyncio.create_task(run_startup_sync())
    yield
    shutdown_scheduler()


async def run_startup_sync() -> None:
    from app.services.sync_service import run_sync

    logger.info("Running startup sync...")
    await run_sync("scheduler")


app = FastAPI(
    title="WeRead Review",
    description="微信读书阅读复盘工具 — 数据采集与同步服务",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)

# Serve the Phase 2 frontend (zero-build static files) at the site root.
# API routes are registered above and take precedence, so /api/* is unaffected.
_frontend_dir = BACKEND_DIR.parent / "frontend"
if _frontend_dir.is_dir():
    app.mount(
        "/",
        StaticFiles(directory=str(_frontend_dir), html=True),
        name="frontend",
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.port,
        reload=False,
        log_level=settings.log_level,
    )
