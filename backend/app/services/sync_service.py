"""Incremental sync service: pull from WeRead and persist to the database.

The service is idempotent — re-running only inserts newly-discovered books,
highlights and thoughts (deduped by bookmark_id / review_id). Reading activity
dates are derived from highlight/thought timestamps so the calendar has data
even before a dedicated reading-time API is wired up (Phase 2+).
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import Book, DailyReading, Highlight, ReadingLog, SyncLog, Thought
from app.services.weread_client import create_client

logger = logging.getLogger(__name__)

CST = timezone(timedelta(hours=8))


def ms_to_date(ms: int) -> str:
    """Convert a WeRead millisecond timestamp to a YYYY-MM-DD date (China TZ)."""
    if not ms:
        return ""
    try:
        dt = datetime.fromtimestamp(ms / 1000, tz=CST)
        return dt.strftime("%Y-%m-%d")
    except (ValueError, OSError):
        return ""


# ---- per-entity upserts ----------------------------------------------------

def _upsert_book(db: Session, info) -> None:
    book = db.get(Book, info.book_id)
    if book is None:
        book = Book(book_id=info.book_id)
        db.add(book)
    book.title = info.title
    book.author = info.author
    book.translator = info.translator
    book.cover = info.cover
    book.category = info.category
    book.publisher = info.publisher
    book.publish_time = info.publish_time
    book.isbn = info.isbn
    book.intro = info.intro
    book.score = info.score
    book.finished = info.finished
    # Reading status is derived from `progress` (0-100), not `finished`.
    # Guard against the gateway fallback zeroing out richer web-sourced values:
    # only overwrite when the new value is non-zero or nothing was stored yet.
    if info.progress or not book.progress:
        book.progress = info.progress
    if info.reading_time or not book.reading_time_seconds:
        book.reading_time_seconds = info.reading_time


def _highlight_exists(db: Session, hl) -> bool:
    if hl.bookmark_id:
        return db.scalar(
            select(Highlight.id).where(Highlight.bookmark_id == hl.bookmark_id)
        ) is not None
    return (
        db.scalar(
            select(Highlight.id).where(
                Highlight.book_id == hl.book_id,
                Highlight.create_time == hl.create_time,
                Highlight.mark_text == hl.mark_text,
            )
        )
        is not None
    )


def _upsert_highlight(db: Session, hl, chapter_title: str) -> bool:
    if _highlight_exists(db, hl):
        return False
    db.add(
        Highlight(
            book_id=hl.book_id,
            chapter_uid=hl.chapter_uid,
            chapter_title=chapter_title,
            chapter_idx=hl.chapter_idx,
            mark_text=hl.mark_text,
            style=hl.style,
            color_style=hl.color_style,
            create_time=hl.create_time,
            bookmark_id=hl.bookmark_id,
            book_range=hl.book_range,
        )
    )
    return True


def _upsert_thought(db: Session, th, chapter_title: str) -> bool:
    existing = None
    if th.review_id:
        existing = db.scalar(
            select(Thought).where(Thought.review_id == th.review_id)
        )
    if existing is None:
        existing = db.scalar(
            select(Thought).where(
                Thought.book_id == th.book_id,
                Thought.create_time == th.create_time,
                Thought.content == th.content,
            )
        )
    if existing is None:
        db.add(
            Thought(
                book_id=th.book_id,
                chapter_uid=th.chapter_uid,
                chapter_title=chapter_title,
                content=th.content,
                quote=th.quote or None,
                review_id=th.review_id,
                review_type=th.review_type,
                create_time=th.create_time,
                book_range=th.book_range,
            )
        )
        return True
    # exists: backfill quote (and chapter title) if it was previously missing
    changed = False
    if not existing.quote and th.quote:
        existing.quote = th.quote
        changed = True
    if not existing.chapter_title and chapter_title:
        existing.chapter_title = chapter_title
        changed = True
    return changed


# ---- main entrypoint -------------------------------------------------------

async def run_sync(trigger: str = "manual") -> dict:
    """Run a full sync. Returns a summary dict and writes a SyncLog row."""
    db = SessionLocal()
    log = SyncLog(trigger=trigger, status="running")
    db.add(log)
    db.commit()

    try:
        client = await create_client()
        if client is None:
            msg = "无法获取微信读书 Cookie，请检查 CookieCloud 或 WEREAD_COOKIE 配置"
            log.status = "failed"
            log.error_message = msg
            log.finished_at = int(time.time())
            db.commit()
            return {"status": "failed", "error": msg}

        result = await client.sync_all()
        chapter_titles = result.chapters

        new_highlights = 0
        new_thoughts = 0
        daily_activity: dict[tuple[str, str], int] = {}

        # Daily reading ACTIVITY is derived from highlight/thought timestamps —
        # the only reliable per-day signal the web API exposes. WeRead does NOT
        # provide a per-day reading DURATION, so we do not fabricate hourly data
        # (attributing a book's lifetime total to its last-update day was wrong
        # and produced impossible values like 350h in a single day).
        for info in result.books:
            _upsert_book(db, info)
        db.flush()  # ensure books exist before FK references are committed

        for hl in result.highlights:
            ch_title = chapter_titles.get(hl.chapter_uid, "")
            if _upsert_highlight(db, hl, ch_title):
                new_highlights += 1
                date = ms_to_date(hl.create_time)
                if date:
                    daily_activity[(hl.book_id, date)] = (
                        daily_activity.get((hl.book_id, date), 0) + 1
                    )

        for th in result.thoughts:
            ch_title = chapter_titles.get(th.chapter_uid, "")
            if _upsert_thought(db, th, ch_title):
                new_thoughts += 1
                date = ms_to_date(th.create_time)
                if date:
                    daily_activity[(th.book_id, date)] = (
                        daily_activity.get((th.book_id, date), 0) + 1
                    )

        # Merge daily activity into reading_log as activity_count (reliable).
        # read_time_seconds is intentionally left at 0 here — per-day duration is
        # not available; lifetime totals live on the Book row instead.
        for (book_id, date), count in daily_activity.items():
            existing = db.scalar(
                select(ReadingLog).where(
                    ReadingLog.book_id == book_id, ReadingLog.read_date == date
                )
            )
            if existing:
                existing.activity_count = (existing.activity_count or 0) + count
                existing.read_time_seconds = 0
            else:
                db.add(
                    ReadingLog(
                        book_id=book_id, read_date=date,
                        read_time_seconds=0, activity_count=count,
                    )
                )

        db.commit()

        # Daily reading TIME (real duration) from the WeRead Skills API. This is
        # account-level (not per book) and fills the calendar's reading_seconds,
        # which the highlight/thought-derived activity alone could never show.
        try:
            await _sync_daily_reading(db, client)
        except Exception as exc:  # noqa: BLE001
            logger.warning("daily reading-time sync failed (non-fatal): %s", exc)

        log.status = "success" if not result.errors else "partial"
        log.books_synced = len(result.books)
        log.highlights_synced = new_highlights
        log.thoughts_synced = new_thoughts
        log.finished_at = int(time.time())
        log.error_message = "; ".join(result.errors) if result.errors else None
        db.commit()

        logger.info(
            "Sync %s: books=%d highlights=+%d thoughts=+%d errors=%d",
            log.status, len(result.books), new_highlights, new_thoughts, len(result.errors),
        )
        return {
            "status": log.status,
            "books_synced": len(result.books),
            "highlights_synced": new_highlights,
            "thoughts_synced": new_thoughts,
            "errors": result.errors,
            "started_at": log.started_at,
            "finished_at": log.finished_at,
        }
    except Exception as exc:  # noqa: BLE001
        logger.exception("Sync run failed")
        log.status = "failed"
        log.error_message = str(exc)
        log.finished_at = int(time.time())
        db.commit()
        return {"status": "failed", "error": str(exc)}
    finally:
        db.close()


async def _sync_daily_reading(db: Session, client) -> None:
    """Backfill / refresh account-level daily reading time from the gateway.

    The WeRead Skills API only exposes fixed natural periods, so we fetch the
    `monthly` view per month. Strategy:
      * First run (table empty): backfill every month from BACKFILL_START_YEAR
        to the current month — gives full history for the heatmap.
      * Subsequent runs: only the current and previous month (cheap, keeps
        "today" fresh). History is immutable once written.
    """
    BACKFILL_START_YEAR = 2022
    now = datetime.now(CST)

    row_count = db.scalar(select(func.count()).select_from(DailyReading)) or 0
    if row_count == 0:
        months: list[tuple[int, int]] = []
        for y in range(BACKFILL_START_YEAR, now.year + 1):
            for m in range(1, 13):
                if (y, m) > (now.year, now.month):
                    break
                months.append((y, m))
    else:
        prev = (now.year - 1, 12) if now.month == 1 else (now.year, now.month - 1)
        months = [(now.year, now.month), prev]

    for y, m in months:
        base_time = int(datetime(y, m, 1, 0, 0, 0, tzinfo=CST).timestamp())
        try:
            read_times = await client.get_readdata("monthly", base_time=base_time)
        except Exception as exc:  # noqa: BLE001
            logger.warning("readdata %04d-%02d failed: %s", y, m, exc)
            continue
        for epoch_s, secs in read_times.items():
            date = ms_to_date(int(epoch_s) * 1000)
            if not date:
                continue
            row = db.get(DailyReading, date)
            if row is None:
                row = DailyReading(date=date)
                db.add(row)
            row.reading_seconds = int(secs or 0)
            row.updated_at = int(time.time())
        db.commit()
        await asyncio.sleep(0.3)


def get_last_sync(db: Session) -> Optional[SyncLog]:
    return db.scalar(
        select(SyncLog).order_by(SyncLog.id.desc()).limit(1)
    )
