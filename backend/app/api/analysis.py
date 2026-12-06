"""Analysis API — periodic LLM reading-review reports."""
from __future__ import annotations

import asyncio
import json
import logging
import time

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


class BookReviewReq(BaseModel):
    book_id: str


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


@router.get("/book-review")
def get_book_review(book_id: str, db: Session = Depends(get_db)):
    rep = svc.get_cached_book_review(book_id, db)
    if rep:
        return {
            "book_id": book_id,
            "content": rep.content,
            "stats": json.loads(rep.stats_json or "{}"),
            "created_at": rep.created_at,
            "model": rep.model_used,
        }
    st = _GENERATING.get(("book", book_id))
    if st and st["state"] == "generating":
        return JSONResponse(status_code=202, content={"status": "generating"})
    if st and st["state"] == "failed":
        return JSONResponse(status_code=202, content={"status": "failed", "error": st.get("error", "未知错误")})
    raise HTTPException(status_code=404, detail="该书复盘尚未生成，点「生成复盘」吧。")


@router.post("/book-review")
async def generate_book_review(req: BookReviewReq, db: Session = Depends(get_db)):
    # Fast path: already cached → return immediately (no regeneration, saves tokens).
    cached = svc.get_cached_book_review(req.book_id, db)
    if cached:
        return {
            "book_id": req.book_id,
            "content": cached.content,
            "stats": json.loads(cached.stats_json or "{}"),
            "created_at": cached.created_at,
            "model": cached.model_used,
        }

    key = ("book", req.book_id)
    st = _GENERATING.get(key)
    if st and st["state"] == "generating":
        return JSONResponse(status_code=202, content={"status": "generating"})
    if st and st["state"] == "failed":
        _GENERATING.pop(key, None)  # allow retry

    task = asyncio.create_task(_bg_generate_book(req.book_id))
    _GENERATING[key] = {"state": "generating", "task": task}
    return JSONResponse(status_code=202, content={"status": "generating"})


async def _bg_generate_book(book_id: str) -> None:
    key = ("book", book_id)
    entry = _GENERATING.get(key)
    try:
        db = SessionLocal()
        try:
            await svc.generate_book_review(book_id, db)
        finally:
            db.close()
        if entry is not None:
            entry["state"] = "done"
    except Exception as exc:  # noqa: BLE001
        logger.exception("后台生成单本书复盘失败 %s", book_id)
        if entry is not None:
            entry["state"] = "failed"
            entry["error"] = str(exc)
    finally:
        if entry is not None and entry.get("state") == "done":
            _GENERATING.pop(key, None)


@router.get("/book-review-books")
def book_review_books(db: Session = Depends(get_db)):
    """Finished books that have notes — for the single-book review search box."""
    return {"books": svc.list_finished_reviewable_books(db)}


# --------------------------------------------------------------------------- #
# Batch: generate single-book reviews for ALL finished (read) books.
# --------------------------------------------------------------------------- #
_BATCH: dict = {
    "running": False,
    "total": 0,
    "done": 0,
    "current": "",
    "skipped": 0,
    "results": [],
    "started_at": 0,
    "finished_at": 0,
    "error": None,
}


@router.post("/book-review-all")
async def generate_all_book_reviews():
    """Kick off single-book reviews for every finished book that has notes.

    Already-cached reviews are skipped to save tokens/time; the status endpoint
    reports progress so the UI can poll.
    """
    if _BATCH.get("running"):
        return {"accepted": False, "detail": "已有批量生成任务在运行中。", "status": _BATCH}
    asyncio.create_task(_bg_generate_all_book_reviews())
    return {
        "accepted": True,
        "detail": "已启动全部「已读完」书的单本复盘生成，可轮询 GET /api/analysis/book-review-all 查看进度。",
    }


@router.get("/book-review-all")
def book_review_all_status():
    return _BATCH


async def _bg_generate_all_book_reviews() -> None:
    global _BATCH
    _BATCH = {
        "running": True,
        "total": 0,
        "done": 0,
        "current": "",
        "skipped": 0,
        "results": [],
        "started_at": int(time.time()),
        "finished_at": 0,
        "error": None,
    }
    try:
        db0 = SessionLocal()
        try:
            books = svc.list_finished_reviewable_books(db0)
        finally:
            db0.close()

        todo = [b for b in books if not b["has_review"]]
        _BATCH["total"] = len(todo)
        _BATCH["skipped"] = sum(1 for b in books if b["has_review"])

        for b in todo:
            _BATCH["current"] = f"{b['title']}（{b['book_id']}）"
            try:
                db = SessionLocal()
                try:
                    await svc.generate_book_review(b["book_id"], db)
                finally:
                    db.close()
                _BATCH["results"].append({"book_id": b["book_id"], "title": b["title"], "ok": True})
            except Exception as exc:  # noqa: BLE001
                logger.exception("批量单本复盘失败 %s", b["book_id"])
                _BATCH["results"].append(
                    {"book_id": b["book_id"], "title": b["title"], "ok": False, "error": str(exc)}
                )
            _BATCH["done"] += 1
    except Exception as exc:  # noqa: BLE001
        logger.exception("批量单本复盘任务异常")
        _BATCH["error"] = str(exc)
    finally:
        _BATCH["running"] = False
        _BATCH["finished_at"] = int(time.time())
        _BATCH["current"] = ""


@router.post("/send-weekly-email")
async def send_weekly_email():
    """Manually trigger the Monday weekly-report job (for testing).

    Generates the previous complete week's report and emails it when email is
    enabled — the same work the Monday cron does.
    """
    from app.scheduler import weekly_report_job

    await weekly_report_job()
    return {"ok": True, "detail": "已尝试生成并发送上周周报，详见后端日志。"}
