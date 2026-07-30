"""Analysis API — periodic LLM reading-review reports."""
from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.services import analysis_service as svc

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/analysis", tags=["analysis"])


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
    if not rep:
        raise HTTPException(status_code=404, detail="该周期报告尚未生成，请点击「生成报告」。")
    return {
        "type": type,
        "key": key,
        "content": rep.content,
        "stats": json.loads(rep.stats_json or "{}"),
        "created_at": rep.created_at,
        "model": rep.model_used,
    }


@router.post("/generate")
async def generate(req: GenerateReq, db: Session = Depends(get_db)):
    try:
        result = await svc.generate_report(req.type, req.key, db)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return result


@router.post("/send-weekly-email")
async def send_weekly_email():
    """Manually trigger the Monday weekly-report email job (for testing)."""
    from app.scheduler import weekly_report_email_job

    await weekly_report_email_job()
    return {"ok": True, "detail": "已尝试生成并发送上周周报，详见后端日志。"}
