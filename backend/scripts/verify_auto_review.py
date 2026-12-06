"""Verify + repair the auto book-review path.

Lists every finished book that has notes but no cached single-book review
(the exact set the on-sync auto-review would pick up), runs the background
worker over them (which now retries empty LLM responses), and confirms each
one ends up with a freshly generated review. This both proves the auto-review
generation path works AND repairs any "finished but never reviewed" books
left in the DB.
"""
from __future__ import annotations

import asyncio
import sys

from sqlalchemy import select

from app.database import SessionLocal
from app.models import Book, Report
from app.services.sync_service import _auto_review_worker, _collect_pending_reviews


def pending_books(db) -> list[str]:
    return _collect_pending_reviews(db, None)


def has_review(db, book_id: str) -> bool:
    return (
        db.execute(
            select(Report).where(
                Report.report_type == "book",
                Report.period_start == book_id,
                Report.period_end == book_id,
            )
        ).scalar_one_or_none()
        is not None
    )


async def main() -> int:
    db = SessionLocal()
    try:
        pending = pending_books(db)
    finally:
        db.close()

    print(f"pending (finished + notes + no review): {len(pending)}")
    for bid in pending:
        print(f"  - {bid}")

    if not pending:
        print("nothing to do — auto-review path has no backlog.")
        return 0

    print("\nrunning _auto_review_worker (LLM calls w/ retry)…")
    await _auto_review_worker(pending)

    db2 = SessionLocal()
    try:
        missing = [bid for bid in pending if not has_review(db2, bid)]
    finally:
        db2.close()

    if missing:
        print(f"\nFAIL: {len(missing)} book(s) still have no review: {missing}")
        return 1
    print(f"\nSUCCESS: all {len(pending)} pending book review(s) generated.")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
