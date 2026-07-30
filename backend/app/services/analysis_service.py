"""Periodic reading analysis.

Gathers a user's WeRead highlights + thoughts for a given period (week / month /
quarter / year), asks the LLM to synthesise a Chinese reading-review report, and
caches the result in the ``reports`` table (upsert by period).
"""
from __future__ import annotations

import json
import logging
import time
from datetime import date, datetime, timedelta

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Book, Highlight, Thought
from app.models.daily_digest import Report
from app.services.llm_service import chat_completion

logger = logging.getLogger(__name__)

PERIOD_TYPES = ("week", "month", "quarter", "year")
PERIOD_LABEL = {"week": "周报", "month": "月报", "quarter": "季报", "year": "年报"}

SYSTEM_PROMPT = (
    "你是一位细腻、有洞察力的中文阅读复盘分析师，擅长从一个读者的划线与想法中"
    "提炼出思想脉络、主题演化与值得回味的片段。语言要真诚、有温度，避免套话和空泛的总结。"
)

_USER_INSTRUCTION = (
    "下面是用户在 {start} 至 {end} 期间于「微信读书」留下的【想法】与【划线】记录"
    "（每条都标注了书名与日期）。请基于这些真实内容，生成一份有洞察的中文阅读复盘报告，"
    "使用 Markdown 格式，包含以下部分：\n\n"
    "## 一句话总览\n这段时间阅读的主题与心境。\n\n"
    "## 核心主题与关键词\n列出 3-6 个最能概括这段时间关注点的关键词（用短句说明）。\n\n"
    "## 思考亮点\n挑选 3-5 条最有代表性的想法或划线，结合原文做点评（引用原文时注明《书名》）。\n\n"
    "## 思维脉络\n这些阅读反映出用户关注什么、观点如何深入或发生变化。\n\n"
    "## 值得重温\n推荐几本或几个片段值得回头再读，并说明原因。\n\n"
    "## 小结\n一两句真诚收尾。\n\n"
    "注意：只基于提供的内容，不要编造书名或引文；保持中文；不要使用超出上述结构的多余标题。"
)


# --------------------------------------------------------------------------- #
# Period helpers
# --------------------------------------------------------------------------- #
def _parse_key(period_type: str, key: str) -> tuple[date, date]:
    """Return (start, end) exclusive-end date for a period key."""
    if period_type == "month":
        y, m = (int(x) for x in key.split("-"))
        start = date(y, m, 1)
        end = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
        return start, end
    if period_type == "year":
        y = int(key)
        return date(y, 1, 1), date(y + 1, 1, 1)
    if period_type == "quarter":
        y, q = key.split("-Q")
        y, q = int(y), int(q)
        sm = (q - 1) * 3 + 1
        em = sm + 3
        end = date(y + 1, em - 12, 1) if em > 12 else date(y, em, 1)
        return date(y, sm, 1), end
    if period_type == "week":
        y, w = (int(x) for x in key.split("-W"))
        start = date.fromisocalendar(y, w, 1)  # Monday
        return start, start + timedelta(days=7)
    raise ValueError(f"未知周期类型: {period_type}")


def _ms(d: date) -> int:
    return int(datetime(d.year, d.month, d.day).timestamp() * 1000)


def _fmt_date(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%d")


# --------------------------------------------------------------------------- #
# Data gathering
# --------------------------------------------------------------------------- #
def _gather(db: Session, start: date, end: date) -> dict:
    lo, hi = _ms(start), _ms(end)

    t_rows = (
        db.execute(
            select(Thought, Book.title, Book.author)
            .join(Book, Book.book_id == Thought.book_id)
            .where(and_(Thought.create_time >= lo, Thought.create_time < hi))
            .order_by(Thought.create_time)
        )
        .all()
    )
    h_rows = (
        db.execute(
            select(Highlight, Book.title, Book.author)
            .join(Book, Book.book_id == Highlight.book_id)
            .where(and_(Highlight.create_time >= lo, Highlight.create_time < hi))
            .order_by(Highlight.create_time)
        )
        .all()
    )

    thoughts = []
    for th, title, author in t_rows:
        line = {
            "date": _fmt_date(th.create_time),
            "book": title or "未知书名",
            "chapter": th.chapter_title or "",
            "content": (th.content or "").strip(),
            "quote": (th.quote or "").strip(),
        }
        if line["content"]:
            thoughts.append(line)
    # Keep the meatiest thoughts when there are too many.
    if len(thoughts) > 200:
        thoughts = sorted(thoughts, key=lambda x: len(x["content"]), reverse=True)[:200]

    highlights = []
    for hl, title, author in h_rows:
        txt = (hl.mark_text or "").strip()
        if not txt:
            continue
        highlights.append(
            {
                "date": _fmt_date(hl.create_time),
                "book": title or "未知书名",
                "chapter": hl.chapter_title or "",
                "content": txt,
            }
        )
    # Cap highlights to keep the prompt bounded; prefer the longest (richest) ones.
    if len(highlights) > 150:
        highlights = sorted(highlights, key=lambda x: len(x["content"]), reverse=True)[:150]

    books = {x["book"] for x in thoughts} | {x["book"] for x in highlights}
    return {
        "thoughts": thoughts,
        "highlights": highlights,
        "books": len(books),
    }


def _build_prompt(period_type: str, start: date, end: date, data: dict) -> str:
    blocks = [_USER_INSTRUCTION.format(start=start.isoformat(), end=(end - timedelta(days=1)).isoformat())]

    blocks.append("\n===== 想法（按时间）=====")
    if data["thoughts"]:
        for t in data["thoughts"]:
            chap = f"[{t['chapter']}] " if t["chapter"] else ""
            line = f"{t['date']} 《{t['book']}》{chap}想法：{t['content']}"
            if t["quote"]:
                line += f"\n    划线原文：{t['quote']}"
            blocks.append(line)
    else:
        blocks.append("（该周期无想法记录）")

    blocks.append("\n===== 划线（精选）=====")
    if data["highlights"]:
        for h in data["highlights"]:
            chap = f"[{h['chapter']}] " if h["chapter"] else ""
            blocks.append(f"{h['date']} 《{h['book']}》{chap}{h['content']}")
    else:
        blocks.append("（该周期无划线记录）")

    return "\n".join(blocks)


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
async def generate_report(period_type: str, key: str, db: Session) -> dict:
    if period_type not in PERIOD_TYPES:
        raise ValueError(f"不支持的周期类型: {period_type}（可选：{', '.join(PERIOD_TYPES)}）")
    start, end = _parse_key(period_type, key)
    data = _gather(db, start, end)
    if not data["thoughts"] and not data["highlights"]:
        raise RuntimeError("该周期没有划线或想法数据，无法生成报告。")

    prompt = _build_prompt(period_type, start, end, data)
    logger.info("Generating %s %s (%d thoughts, %d highlights)…",
                period_type, key, len(data["thoughts"]), len(data["highlights"]))
    content = await chat_completion(
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ]
    )

    stats = {
        "thoughts": len(data["thoughts"]),
        "highlights": len(data["highlights"]),
        "books": data["books"],
    }
    p_start, p_end = start.isoformat(), end.isoformat()
    existing = db.execute(
        select(Report).where(
            and_(Report.report_type == period_type, Report.period_start == p_start, Report.period_end == p_end)
        )
    ).scalar_one_or_none()

    if existing:
        existing.content = content
        existing.stats_json = json.dumps(stats, ensure_ascii=False)
        existing.model_used = settings.llm_model
        existing.created_at = int(time.time())
        rep = existing
    else:
        rep = Report(
            report_type=period_type,
            period_start=p_start,
            period_end=p_end,
            content=content,
            stats_json=json.dumps(stats, ensure_ascii=False),
            model_used=settings.llm_model,
        )
        db.add(rep)
    db.commit()
    db.refresh(rep)

    return {
        "type": period_type,
        "key": key,
        "content": content,
        "stats": stats,
        "created_at": rep.created_at,
        "model": settings.llm_model,
    }


def get_cached_report(period_type: str, key: str, db: Session) -> Report | None:
    start, end = _parse_key(period_type, key)
    return db.execute(
        select(Report).where(
            and_(
                Report.report_type == period_type,
                Report.period_start == start.isoformat(),
                Report.period_end == end.isoformat(),
            )
        )
    ).scalar_one_or_none()


def _data_bounds(db: Session) -> tuple[date | None, date | None]:
    tmin = db.scalar(select(func.min(Thought.create_time)))
    tmax = db.scalar(select(func.max(Thought.create_time)))
    hmin = db.scalar(select(func.min(Highlight.create_time)))
    hmax = db.scalar(select(func.max(Highlight.create_time)))
    vals = [v for v in (tmin, tmax, hmin, hmax) if v]
    if not vals:
        return None, None
    return datetime.fromtimestamp(min(vals) / 1000).date(), datetime.fromtimestamp(max(vals) / 1000).date()


def list_periods(period_type: str, db: Session) -> list[dict]:
    if period_type not in PERIOD_TYPES:
        raise ValueError(f"不支持的周期类型: {period_type}")
    lo, hi = _data_bounds(db)
    if not lo:
        return []

    periods: list[dict] = []
    if period_type == "year":
        for y in range(lo.year, hi.year + 1):
            periods.append({"key": str(y), "label": f"{y} 年"})
    elif period_type == "quarter":
        yq = set()
        d = lo
        while d <= hi:
            q = (d.month - 1) // 3 + 1
            yq.add((d.year, q))
            # step by 3 months, rolling the year over correctly for any month
            nm = d.month + 3
            d = date(d.year + (nm - 1) // 12, (nm - 1) % 12 + 1, 1)
        for y, q in sorted(yq):
            periods.append({"key": f"{y}-Q{q}", "label": f"{y} 年 Q{q}"})
    elif period_type == "month":
        ym = set()
        d = lo
        while d <= hi:
            ym.add((d.year, d.month))
            nm = d.month + 1
            d = date(d.year + (nm - 1) // 12, (nm - 1) % 12 + 1, 1)
        for y, m in sorted(ym):
            periods.append({"key": f"{y}-{m:02d}", "label": f"{y} 年 {m} 月"})
    else:  # week
        # Snap to Monday, step weekly.
        d = lo - timedelta(days=lo.weekday())
        seen = set()
        while d <= hi:
            iso = d.isocalendar()
            k = f"{iso[0]}-W{iso[1]:02d}"
            if k not in seen:
                seen.add(k)
                periods.append({"key": k, "label": f"{iso[0]} 年第 {iso[1]} 周"})
            d += timedelta(days=7)

    # newest first, capped for sane dropdowns
    periods.reverse()
    cap = {"week": 60, "month": 48, "quarter": 24, "year": 40}[period_type]
    return periods[:cap]
