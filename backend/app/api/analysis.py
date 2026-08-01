"""Analysis API — periodic LLM reading-review reports."""
from __future__ import annotations

import asyncio
import json
import logging

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import SessionLocal, get_db
from app.services import analysis_service as svc

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/analysis", tags=["analysis"])

# (type, key) -> generation status. Lets the GET endpoint report progress
# instead of a bare 404 while a (slow, year-long) report is being generated.
_GENERATING: dict[tuple[str, str], dict] = {}


class GenerateReq(BaseModel):
    type: str
    key: str


@router.get("/periods")
def periods(type: str, db: Session = Depends(get_db)):
    try:
        return {"type": type, "periods": svc.list_periods(type, db)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("")
def get_report(type: str, key: str, db: Session = Depends(get_db)):
    rep = svc.get_cached_report(type, key, db)
    if rep:
        return {
            "type": type,
            "key": key,
            "content": rep.content,
            "stats": json.loads(rep.stats_json or "{}"),
            "created_at": rep.created_at,
            "model": rep.model_used,
        }
    # Not cached yet — surface generation status if a job is running/failed.
    st = _GENERATING.get((type, key))
    if st and st["state"] == "generating":
        return JSONResponse(status_code=202, content={"status": "generating"})
    if st and st["state"] == "failed":
        return JSONResponse(status_code=202, content={"status": "failed", "error": st.get("error", "未知错误")})
    raise HTTPException(status_code=404, detail="该周期报告尚未生成，请点击「生成报告」。")


@router.post("/generate")
async def generate(req: GenerateReq, db: Session = Depends(get_db)):
    # Fast path: already cached → return immediately (no regeneration, saves tokens).
    cached = svc.get_cached_report(req.type, req.key, db)
    if cached:
        return {
            "type": req.type,
            "key": req.key,
            "content": cached.content,
            "stats": json.loads(cached.stats_json or "{}"),
            "created_at": cached.created_at,
            "model": cached.model_used,
        }

    key = (req.type, req.key)
    st = _GENERATING.get(key)
    if st and st["state"] == "generating":
        return JSONResponse(status_code=202, content={"status": "generating"})
    if st and st["state"] == "failed":
        _GENERATING.pop(key, None)  # allow retry

    # Generate in the background so the HTTP request returns immediately.
    # A whole-year report can take ~1 minute; the frontend polls GET until ready.
    task = asyncio.create_task(_bg_generate(req.type, req.key))
    _GENERATING[key] = {"state": "generating", "task": task}
    return JSONResponse(status_code=202, content={"status": "generating"})


async def _bg_generate(ptype: str, pkey: str) -> None:
    key = (ptype, pkey)
    entry = _GENERATING.get(key)
    try:
        db = SessionLocal()
        try:
            await svc.generate_report(ptype, pkey, db)
        finally:
            db.close()
        if entry is not None:
            entry["state"] = "done"
    except Exception as exc:  # noqa: BLE001
        logger.exception("后台生成报告失败 %s/%s", ptype, pkey)
        if entry is not None:
            entry["state"] = "failed"
            entry["error"] = str(exc)
    finally:
        # 'done' entries are redundant once cached — drop to keep the map small.
        # 'failed' entries stay so GET can report the error and POST can retry.
        if entry is not None and entry.get("state") == "done":
            _GENERATING.pop(key, None)


@router.post("/send-weekly-email")
async def send_weekly_email():
    """Manually trigger the Monday weekly-report email job (for testing)."""
    from app.scheduler import weekly_report_email_job

    await weekly_report_email_job()
    return {"ok": True, "detail": "已尝试生成并发送上周周报，详见后端日志。"}
