"""One-off backfill: populate Book.progress and reading_time_seconds.

The original sync ignored these two fields, so existing books have 0/0. This
script only calls the (cheap) shelf sync — it does NOT walk every book for
highlights/thoughts — and writes progress + reading time onto existing rows.
"""
from __future__ import annotations

import asyncio

from app.database import SessionLocal, init_db
from app.models import Book
from app.services.weread_client import create_client


async def main() -> None:
    init_db()  # make sure the new columns exist (idempotent migration)
    client = await create_client()
    if client is None:
        print("无法获取微信读书 Cookie，跳过回填")
        return
    books, _, _web_ok = await client.get_bookshelf()
    db = SessionLocal()
    updated = 0
    try:
        for info in books:
            b = db.get(Book, info.book_id)
            if b is None:
                continue
            if b.progress != info.progress or b.reading_time_seconds != info.reading_time:
                b.progress = info.progress
                b.reading_time_seconds = info.reading_time
                updated += 1
        db.commit()
    finally:
        db.close()
    print(f"回填完成：更新 {updated} / {len(books)} 本书的进度与时长")


if __name__ == "__main__":
    asyncio.run(main())
