"""Read-only data endpoints for the frontend (Phase 2).

Exposes calendar heatmap data, day detail, paginated highlight/thought
browsers with filtering, a stats overview, and per-book detail. All values
are derived from the local SQLite store populated by the sync service.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    Book,
    DailyReading,
    Highlight,
    ReadingLog,
    Thought,
)

router = APIRouter(prefix="/api", tags=["data"])

CST = timezone(timedelta(hours=8))


# --------------------------------------------------------------------------
# serializers
# --------------------------------------------------------------------------

def _book_summary(book: Book) -> dict:
    return {
        "book_id": book.book_id,
        "title": book.title,
        "author": book.author,
        "cover": book.cover,
        "category": book.category,
        "score": book.score,
        "finished": book.finished,
    }


def _highlight_out(h: Highlight, book_title: str = "") -> dict:
    return {
        "id": h.id,
        "book_id": h.book_id,
        "book_title": book_title,
        "chapter_title": h.chapter_title,
        "mark_text": h.mark_text,
        "style": h.style,
        "color_style": h.color_style,
        "create_time": h.create_time,
        "book_range": h.book_range,
    }


def _thought_out(t: Thought, book_title: str = "") -> dict:
    return {
        "id": t.id,
        "book_id": t.book_id,
        "book_title": book_title,
        "chapter_title": t.chapter_title,
        "content": t.content,
        "quote": t.quote,
        "review_type": t.review_type,
        "create_time": t.create_time,
        "book_range": t.book_range,
    }


def _ms_to_date(ms: int) -> str:
    if not ms:
        return ""
    try:
        return datetime.fromtimestamp(ms / 1000, tz=CST).strftime("%Y-%m-%d")
    except (ValueError, OSError):
        return ""


# --------------------------------------------------------------------------
# book title lookup helper
# --------------------------------------------------------------------------

def _title_map(db: Session, book_ids: set[str]) -> dict[str, str]:
    if not book_ids:
        return {}
    rows = db.scalars(select(Book).where(Book.book_id.in_(book_ids))).all()
    return {b.book_id: b.title for b in rows}


# --------------------------------------------------------------------------
# calendar
# --------------------------------------------------------------------------

@router.get("/calendar/{year}")
async def calendar_year(year: int, db: Session = Depends(get_db)) -> dict:
    """Daily aggregated reading data for one year, for the heatmap.

    Response: { year, days: [{date, reading_seconds, books, highlights, thoughts}] }
    """
    start = f"{year}-01-01"
    end = f"{year}-12-31"

    logs = db.scalars(
        select(ReadingLog).where(
            ReadingLog.read_date >= start, ReadingLog.read_date <= end
        )
    ).all()

    # highlights / thoughts per day (use create_time -> CST date)
    hl_rows = db.scalars(select(Highlight)).all()
    th_rows = db.scalars(select(Thought)).all()

    # account-level daily reading TIME (real duration) from the Skills API
    dr_rows = db.scalars(select(DailyReading)).all()
    dr_map = {r.date: r.reading_seconds for r in dr_rows}

    days: dict[str, dict] = {}
    for d in logs:
        e = days.setdefault(d.read_date, {
            "reading_seconds": 0, "activity": 0, "books": 0,
            "highlights": 0, "thoughts": 0,
        })
        e["activity"] += d.activity_count or 0
        e["books"] += 1

    for h in hl_rows:
        d = _ms_to_date(h.create_time)
        if start <= d <= end:
            e = days.setdefault(d, {
                "reading_seconds": 0, "activity": 0, "books": 0,
                "highlights": 0, "thoughts": 0,
            })
            e["highlights"] += 1

    for t in th_rows:
        d = _ms_to_date(t.create_time)
        if start <= d <= end:
            e = days.setdefault(d, {
                "reading_seconds": 0, "activity": 0, "books": 0,
                "highlights": 0, "thoughts": 0,
            })
            e["thoughts"] += 1

    # Inject real reading time. Days the user read but left no highlights/thoughts
    # only exist in dr_map, so make sure they appear in the calendar too.
    for date, secs in dr_map.items():
        if start <= date <= end:
            days.setdefault(date, {
                "reading_seconds": 0, "activity": 0, "books": 0,
                "highlights": 0, "thoughts": 0,
            })
    for date, e in days.items():
        e["reading_seconds"] = dr_map.get(date, 0)

    items = [
        {
            "date": d,
            "reading_seconds": v["reading_seconds"],
            "activity": v["activity"],
            "books": v["books"],
            "highlights": v["highlights"],
            "thoughts": v["thoughts"],
        }
        for d, v in sorted(days.items())
    ]
    return {"year": year, "days": items}


@router.get("/calendar/day/{date}")
async def calendar_day(date: str, db: Session = Depends(get_db)) -> dict:
    """Detail for a single day: books read, highlights, thoughts.

    date format: YYYY-MM-DD
    """
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")

    # books read that day (from reading_log)
    logs = db.scalars(
        select(ReadingLog).where(ReadingLog.read_date == date)
    ).all()
    book_ids = {l.book_id for l in logs}
    titles = _title_map(db, book_ids)
    books = [
        {
            "book_id": l.book_id,
            "title": titles.get(l.book_id, ""),
            "activity": l.activity_count or 0,
            "progress": l.read_progress or 0,
        }
        for l in logs
    ]

    # highlights created that day
    hl_rows = db.scalars(select(Highlight)).all()
    day_hl = [h for h in hl_rows if _ms_to_date(h.create_time) == date]
    day_hl.sort(key=lambda x: x.create_time)
    hl_ids = {h.book_id for h in day_hl}
    hl_titles = _title_map(db, hl_ids)
    highlights = [_highlight_out(h, hl_titles.get(h.book_id, "")) for h in day_hl]

    # thoughts created that day
    th_rows = db.scalars(select(Thought)).all()
    day_th = [t for t in th_rows if _ms_to_date(t.create_time) == date]
    day_th.sort(key=lambda x: x.create_time)
    th_ids = {t.book_id for t in day_th}
    th_titles = _title_map(db, th_ids)
    thoughts = [_thought_out(t, th_titles.get(t.book_id, "")) for t in day_th]

    dr = db.get(DailyReading, date)
    reading_seconds = dr.reading_seconds if dr else 0

    return {
        "date": date,
        "books": books,
        "highlights": highlights,
        "thoughts": thoughts,
        "totals": {
            "reading_seconds": reading_seconds,
            "activity": sum(b["activity"] for b in books),
            "books": len(books),
            "highlights": len(highlights),
            "thoughts": len(thoughts),
        },
    }


# --------------------------------------------------------------------------
# highlights browser
# --------------------------------------------------------------------------

@router.get("/highlights")
async def list_highlights(
    db: Session = Depends(get_db),
    book_id: str | None = Query(None),
    keyword: str | None = Query(None),
    from_date: str | None = Query(None),
    to_date: str | None = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
) -> dict:
    query = select(Highlight)
    if book_id:
        query = query.where(Highlight.book_id == book_id)
    if keyword:
        like = f"%{keyword}%"
        query = query.where(
            or_(Highlight.mark_text.ilike(like), Highlight.chapter_title.ilike(like))
        )
    if from_date:
        query = query.where(Highlight.create_time >= _date_to_ms(from_date))
    if to_date:
        # inclusive: end of day
        query = query.where(Highlight.create_time <= _date_to_ms(to_date) + 86_399_000)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(
        query.order_by(Highlight.create_time.desc()).offset(skip).limit(limit)
    ).all()
    ids = {h.book_id for h in rows}
    titles = _title_map(db, ids)
    return {
        "total": total or 0,
        "items": [_highlight_out(h, titles.get(h.book_id, "")) for h in rows],
    }


# --------------------------------------------------------------------------
# thoughts browser
# --------------------------------------------------------------------------

@router.get("/thoughts")
async def list_thoughts(
    db: Session = Depends(get_db),
    book_id: str | None = Query(None),
    keyword: str | None = Query(None),
    from_date: str | None = Query(None),
    to_date: str | None = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
) -> dict:
    query = select(Thought)
    if book_id:
        query = query.where(Thought.book_id == book_id)
    if keyword:
        like = f"%{keyword}%"
        query = query.where(
            or_(
                Thought.content.ilike(like),
                Thought.quote.ilike(like),
                Thought.chapter_title.ilike(like),
            )
        )
    if from_date:
        query = query.where(Thought.create_time >= _date_to_ms(from_date))
    if to_date:
        query = query.where(Thought.create_time <= _date_to_ms(to_date) + 86_399_000)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(
        query.order_by(Thought.create_time.desc()).offset(skip).limit(limit)
    ).all()
    ids = {t.book_id for t in rows}
    titles = _title_map(db, ids)
    return {
        "total": total or 0,
        "items": [_thought_out(t, titles.get(t.book_id, "")) for t in rows],
    }


# --------------------------------------------------------------------------
# book detail
# --------------------------------------------------------------------------

@router.get("/books/{book_id}")
async def book_detail(book_id: str, db: Session = Depends(get_db)) -> dict:
    book = db.get(Book, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="book not found")
    hls = db.scalars(
        select(Highlight).where(Highlight.book_id == book_id)
        .order_by(Highlight.create_time)
    ).all()
    ths = db.scalars(
        select(Thought).where(Thought.book_id == book_id)
        .order_by(Thought.create_time)
    ).all()
    reading = db.scalars(
        select(ReadingLog).where(ReadingLog.book_id == book_id)
    ).all()
    # Per-day duration is not reliably available; report the book's lifetime
    # total (from WeRead's bookProgress) instead.
    total_seconds = book.reading_time_seconds or 0
    return {
        "book": _book_summary(book),
        "reading_seconds": total_seconds,
        "reading_days": len(reading),
        "highlights": [_highlight_out(h) for h in hls],
        "thoughts": [_thought_out(t) for t in ths],
    }


# --------------------------------------------------------------------------
# stats overview
# --------------------------------------------------------------------------

@router.get("/stats/overview")
async def stats_overview(db: Session = Depends(get_db)) -> dict:
    book_count = db.scalar(select(func.count()).select_from(Book)) or 0
    # "finished" per the shelf API is 1 for every book on the shelf, so real
    # completion is derived from reading progress >= 96 (see _derive_status).
    finished = (
        db.scalar(
            select(func.count()).select_from(Book).where(Book.progress >= 96)
        )
        or 0
    )
    hl_count = db.scalar(select(func.count()).select_from(Highlight)) or 0
    th_count = db.scalar(select(func.count()).select_from(Thought)) or 0
    log_rows = db.scalars(select(ReadingLog)).all()
    # Lifetime reading time: sum of each book's cumulative total from WeRead.
    # Per-day/hourly duration is NOT exposed by the web API, so we never claim
    # a per-day hours figure (that previously produced impossible values).
    total_seconds = (
        db.scalar(
            select(func.coalesce(func.sum(Book.reading_time_seconds), 0))
        )
        or 0
    )
    active_days = len({r.read_date for r in log_rows})

    # Monthly reading ACTIVITY trend (clips + notes per month), from reliable
    # daily activity counts — not fabricated hourly durations.
    monthly: dict[str, int] = {}
    for r in log_rows:
        if not r.read_date or r.read_date < "2000-01":
            continue
        month = r.read_date[:7]  # YYYY-MM
        monthly[month] = monthly.get(month, 0) + (r.activity_count or 0)
    trend = [
        {"month": m, "activity": s}
        for m, s in sorted(monthly.items())
    ]

    # top books by highlights
    top = (
        db.query(
            Book.book_id, Book.title, Book.author, Book.cover,
            func.count(Highlight.id).label("c"),
        )
        .join(Highlight, Highlight.book_id == Book.book_id)
        .group_by(Book.book_id)
        .order_by(func.count(Highlight.id).desc())
        .limit(12)
        .all()
    )
    top_books = [
        {"book_id": b, "title": t, "author": a or "", "cover": cv or "", "highlights": c}
        for b, t, a, cv, c in top
    ]

    return {
        "books": book_count,
        "finished_books": finished,
        "highlights": hl_count,
        "thoughts": th_count,
        "total_reading_seconds": total_seconds,
        "active_days": active_days,
        "monthly_trend": trend,
        "top_books_by_highlights": top_books,
    }


# --------------------------------------------------------------------------
# shelf (bookshelf grouped by category, with reading status + preferences)
# --------------------------------------------------------------------------

def _derive_status(progress: int) -> str:
    """Reading status derived from shelf progress (0-100).

    The `finished` flag from shelf sync is 1 for every book on the shelf and
    does NOT mean "read to completion", so status is computed from progress.
    We treat progress >= 96 as finished: WeRead often caps a book at 99% and
    never reports 100, so books stuck at 96-99% are effectively done.
    """
    if progress >= 96:
        return "finished"
    if progress > 0:
        return "reading"
    return "unread"


def _top_category(category: str | None) -> str:
    """Collapse '历史-中国古代' -> '历史' for folder grouping."""
    if not category:
        return "未分类"
    return category.split("-", 1)[0] or "未分类"


@router.get("/shelf")
async def shelf(db: Session = Depends(get_db)) -> dict:
    """Full bookshelf grouped by top-level category, with reading status.

    Response: { books:[{book_id,title,author,cover,category,top_category,
    finished,progress,reading_time_seconds,score,status,last_read_date}], summary:{
      total, by_status:{unread,reading,finished},
      folders:[{name,count,reading_seconds,unread,reading,finished}],
      preference:{by_book_count:[{category,count}], by_reading_time:[{category,seconds}]}
    } }
    """
    books = db.scalars(select(Book).order_by(Book.title)).all()

    # 每本书最近一次有阅读记录(划线/想法/阅读时长)的日期，用于"最近在读"排序
    last_q = (
        select(ReadingLog.book_id, func.max(ReadingLog.read_date))
        .group_by(ReadingLog.book_id)
    )
    last_map: dict[str, str] = {bid: lr for bid, lr in db.execute(last_q).all()}

    items = []
    for b in books:
        prog = b.progress or 0
        items.append({
            "book_id": b.book_id,
            "title": b.title,
            "author": b.author,
            "cover": b.cover,
            "category": b.category,
            "top_category": _top_category(b.category),
            "finished": bool(b.finished),
            "progress": prog,
            "status": _derive_status(prog),
            "reading_time_seconds": b.reading_time_seconds or 0,
            "score": b.score,
            "last_read_date": last_map.get(b.book_id, ""),
        })

    by_status = {"unread": 0, "reading": 0, "finished": 0}
    folders: dict[str, dict] = {}
    pref_count: dict[str, int] = {}
    pref_time: dict[str, int] = {}
    for it in items:
        by_status[it["status"]] += 1
        tc = it["top_category"]
        f = folders.setdefault(tc, {
            "name": tc, "count": 0, "reading_seconds": 0,
            "unread": 0, "reading": 0, "finished": 0,
        })
        f["count"] += 1
        f["reading_seconds"] += it["reading_time_seconds"]
        f[it["status"]] += 1
        pref_count[tc] = pref_count.get(tc, 0) + 1
        pref_time[tc] = pref_time.get(tc, 0) + it["reading_time_seconds"]

    folder_list = sorted(folders.values(), key=lambda x: (-x["count"], x["name"]))
    preference = {
        "by_book_count": sorted(
            ({"category": c, "count": n} for c, n in pref_count.items()),
            key=lambda x: -x["count"],
        ),
        "by_reading_time": sorted(
            ({"category": c, "seconds": s} for c, s in pref_time.items()),
            key=lambda x: -x["seconds"],
        ),
    }
    return {
        "books": items,
        "summary": {
            "total": len(items),
            "by_status": by_status,
            "folders": folder_list,
            "preference": preference,
        },
    }


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def _date_to_ms(date_str: str) -> int:
    """Convert YYYY-MM-DD (CST) to a millisecond epoch timestamp."""
    dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=CST)
    return int(dt.timestamp() * 1000)
