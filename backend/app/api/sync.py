"""Sync control endpoints."""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import SyncLog
from app.services.sync_service import get_last_sync, run_sync

router = APIRouter(prefix="/api/sync", tags=["sync"])


@router.get("/status")
async def sync_status(db: Session = Depends(get_db)) -> dict:
    last: SyncLog | None = get_last_sync(db)
    return {
        "last_sync": (
            {
                "status": last.status,
                "started_at": last.started_at,
                "finished_at": last.finished_at,
                "books_synced": last.books_synced,
                "highlights_synced": last.highlights_synced,
                "thoughts_synced": last.thoughts_synced,
                "error_message": last.error_message,
            }
            if last
            else None
        ),
        "auto_sync_enabled": settings.sync_interval_hours > 0,
        "sync_interval_hours": settings.sync_interval_hours,
    }


@router.post("/trigger")
async def trigger_sync(background_tasks: BackgroundTasks) -> dict:
    """Kick off a manual sync in the background and return immediately."""
    background_tasks.add_task(run_sync, "manual")
    return {"status": "triggered", "message": "同步任务已在后台启动"}
