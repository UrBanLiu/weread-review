"""阅读洞察（Reading Insights）— live data from the WeRead Skills gateway.

These endpoints proxy the Skills API (apikey) for data that does NOT live in
the local SQLite store and is inherently dynamic:

    /recommend     个性化推荐（为你推荐）
    /similar       相似书推荐（基于某本书）
    /bestbookmarks 书籍热门划线（含划线原文 + 划线人数）
    /book-reviews  书籍公开点评
    /reading-rank  阅读排行 / 偏好分析（来自 /readdata/detail）

All require WEREAD_API_KEY. Failures surface as 502/503 with a Chinese message.
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.config import settings
from app.services.weread_client import WeReadClient

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/insights", tags=["insights"])


# --------------------------------------------------------------------------
# client helper
# --------------------------------------------------------------------------

def _client() -> WeReadClient:
    if not settings.weread_api_key:
        raise HTTPException(
            status_code=503,
            detail="未配置 WEREAD_API_KEY，无法访问微信读书 Skills 网关。"
            "请在 backend/.env 设置 WEREAD_API_KEY 后重启后端。",
        )
    return WeReadClient(api_key=settings.weread_api_key)


# --------------------------------------------------------------------------
# normalizers
# --------------------------------------------------------------------------

def _norm_rating(r: Any) -> float:
    try:
        return float((r or {}).get("score", 0) or 0)
    except (TypeError, ValueError):
        return 0.0


def _norm_books(books: list[dict]) -> list[dict]:
    out = []
    for b in books or []:
        if not isinstance(b, dict):
            continue
        out.append({
            "book_id": str(b.get("bookId", "")),
            "title": b.get("title", ""),
            "author": b.get("author", ""),
            "cover": b.get("cover", ""),
            "intro": b.get("intro", ""),
            "category": b.get("category", ""),
            "reason": b.get("reason", ""),
            "rating": _norm_rating(b.get("newRating")),
            "rating_count": int(b.get("newRatingCount", 0) or 0),
            "reading_count": int(b.get("readingCount", 0) or 0),
            "deep_link": b.get("deepLink", ""),
        })
    return out


def _norm_similar(items: list[dict]) -> list[dict]:
    out = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        info = (it.get("book") or {}).get("bookInfo") or {}
        if not info:
            continue
        out.append({
            "book_id": str(info.get("bookId", "")),
            "title": info.get("title", ""),
            "author": info.get("author", ""),
            "cover": info.get("cover", ""),
            "intro": info.get("intro", ""),
            "category": info.get("category", ""),
            "rating": _norm_rating(info.get("newRating")),
            "deep_link": info.get("deepLink", ""),
            "idx": int(it.get("idx", 0) or 0),
        })
    return out


def _norm_chapters(chapters: list[dict]) -> dict[int, str]:
    m: dict[int, str] = {}
    for c in chapters or []:
        try:
            m[int(c.get("chapterUid", 0))] = c.get("title", "")
        except (TypeError, ValueError):
            pass
    return m


def _norm_best(items: list[dict], chapters: dict[int, str]) -> list[dict]:
    out = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        cuid = int(it.get("chapterUid", 0) or 0)
        out.append({
            "book_id": str(it.get("bookId", "")),
            "bookmark_id": str(it.get("bookmarkId", "")),
            "chapter_uid": cuid,
            "chapter_title": chapters.get(cuid, ""),
            "range": it.get("range", ""),
            "mark_text": it.get("markText", ""),
            "total_count": int(it.get("totalCount", 0) or 0),
        })
    return out


def _norm_reviews(reviews: list[dict]) -> list[dict]:
    out = []
    for item in reviews or []:
        if not isinstance(item, dict):
            continue
        wrapper = item.get("review", item)
        inner = wrapper.get("review", wrapper) if isinstance(wrapper, dict) else {}
        if not isinstance(inner, dict):
            inner = {}
        author = inner.get("author", {}) or {}
        book = inner.get("book", {}) or {}
        star = inner.get("star", 0)
        out.append({
            "review_id": str(inner.get("reviewId", "")),
            "idx": int(item.get("idx", 0) or 0),
            "content": inner.get("content", ""),
            "html_content": inner.get("htmlContent", ""),
            "star": int(star) if star else 0,
            "create_time": int(inner.get("createTime", 0) or 0) * 1000,
            "chapter_name": inner.get("chapterName", ""),
            "is_finish": bool(inner.get("isFinish", 0)),
            "author_name": author.get("name", "") if isinstance(author, dict) else "",
            "author_avatar": author.get("avatar", "") if isinstance(author, dict) else "",
            "book_id": book.get("bookId", "") if isinstance(book, dict) else "",
            "book_title": book.get("title", "") if isinstance(book, dict) else "",
        })
    return out


def _norm_readdata(data: dict) -> dict:
    read_longest = []
    for r in data.get("readLongest", []) or []:
        # The gateway returns either `book` (ebook) or `albumInfo` (audiobook);
        # only one is present per entry.
        book = r.get("book") or r.get("albumInfo") or {}
        read_longest.append({
            "book_id": str(book.get("bookId", "")),
            "title": book.get("title", "") or "有声内容",
            "author": book.get("author", ""),
            "cover": book.get("cover", ""),
            "read_time": int(r.get("readTime", 0) or 0),
            "tags": r.get("tags", []) or [],
            "deep_link": book.get("deepLink", ""),
        })
    prefer_category = []
    for c in data.get("preferCategory", []) or []:
        prefer_category.append({
            "category": c.get("categoryTitle", ""),
            "parent": c.get("parentCategoryTitle", ""),
            "reading_time": int(c.get("readingTime", 0) or 0),
            "reading_count": int(c.get("readingCount", 0) or 0),
            "val": c.get("val", 0),
        })
    prefer_author = []
    for a in data.get("preferAuthor", []) or []:
        prefer_author.append({
            "name": a.get("name", ""),
            "count": int(a.get("count", 0) or 0),
            "read_time": a.get("readTime", ""),
        })
    read_stat = [
        {"stat": s.get("stat", ""), "counts": s.get("counts", "")}
        for s in data.get("readStat", []) or []
    ]
    return {
        "mode": data.get("mode", ""),
        "base_time": data.get("baseTime", 0),
        "total_read_time": int(data.get("totalReadTime", 0) or 0),
        "read_days": int(data.get("readDays", 0) or 0),
        "day_average_read_time": int(data.get("dayAverageReadTime", 0) or 0),
        "prefer_category_word": data.get("preferCategoryWord", ""),
        "prefer_time_word": data.get("preferTimeWord", ""),
        "read_longest": read_longest,
        "prefer_category": prefer_category,
        "prefer_author": prefer_author,
        "read_stat": read_stat,
        "prefer_time": data.get("preferTime", []) or [],
        "rank": data.get("rank") or {},
    }


# --------------------------------------------------------------------------
# endpoints
# --------------------------------------------------------------------------

@router.get("/recommend")
async def recommend(count: int = Query(12, ge=1, le=50)) -> dict:
    """个性化推荐（为你推荐），来自 /book/recommend。"""
    client = _client()
    try:
        data = await client.get_recommend(count=count)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("recommend failed: %s", exc)
        raise HTTPException(status_code=502, detail=f"推荐获取失败：{exc}")
    return {"books": _norm_books(data.get("books", []) or [])}


@router.get("/similar")
async def similar(
    book_id: str = Query(..., description="书籍 ID"),
    count: int = Query(12, ge=1, le=50),
    max_idx: int = 0,
    session_id: str = Query("", description="翻页会话 ID（首次为空）"),
) -> dict:
    """相似书推荐，来自 /book/similar。"""
    client = _client()
    try:
        data = await client.get_similar(
            book_id=book_id, count=count, max_idx=max_idx, session_id=session_id
        )
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("similar failed: %s", exc)
        raise HTTPException(status_code=502, detail=f"相似推荐获取失败：{exc}")
    sim = data.get("booksimilar", {}) or {}
    return {
        "session_id": sim.get("sessionId", ""),
        "books": _norm_similar(sim.get("books", []) or []),
    }


@router.get("/bestbookmarks")
async def bestbookmarks(
    book_id: str = Query(..., description="书籍 ID"),
    chapter_uid: int = 0,
) -> dict:
    """书籍热门划线（含划线原文 + 划线人数），来自 /book/bestbookmarks。"""
    client = _client()
    try:
        data = await client.get_book_bestbookmarks(book_id=book_id, chapter_uid=chapter_uid)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("bestbookmarks failed: %s", exc)
        raise HTTPException(status_code=502, detail=f"热门划线获取失败：{exc}")
    chapters = _norm_chapters(data.get("chapters", []) or [])
    return {
        "total": int(data.get("totalCount", 0) or 0),
        "items": _norm_best(data.get("items", []) or [], chapters),
    }


@router.get("/book-reviews")
async def book_reviews(
    book_id: str = Query(..., description="书籍 ID"),
    review_list_type: int = Query(0, description="0全部 1推荐 2不行 3最新 4一般"),
    count: int = Query(20, ge=1, le=50),
    max_idx: int = 0,
    synckey: int = 0,
) -> dict:
    """书籍公开点评，来自 /review/list。"""
    client = _client()
    try:
        data = await client.get_book_reviews(
            book_id=book_id,
            review_list_type=review_list_type,
            count=count,
            max_idx=max_idx,
            synckey=synckey,
        )
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("book-reviews failed: %s", exc)
        raise HTTPException(status_code=502, detail=f"公开点评获取失败：{exc}")
    return {
        "total": int(data.get("reviewsCnt", 0) or 0),
        "has_more": data.get("reviewsHasMore", 0) == 1,
        "has_5star": data.get("reviewsHas5Star", 0) == 1,
        "has_1star": data.get("reviewsHas1Star", 0) == 1,
        "synckey": int(data.get("synckey", 0) or 0),
        "reviews": _norm_reviews(data.get("reviews", []) or []),
    }


@router.get("/reading-rank")
async def reading_rank(
    mode: str = Query("overall", description="overall|weekly|monthly|annually"),
) -> dict:
    """阅读排行 / 偏好分析，来自 /readdata/detail。"""
    if mode not in ("overall", "weekly", "monthly", "annually"):
        mode = "overall"
    client = _client()
    try:
        data = await client.get_readdata_insights(mode=mode)
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("reading-rank failed: %s", exc)
        raise HTTPException(status_code=502, detail=f"阅读统计获取失败：{exc}")
    return _norm_readdata(data)
