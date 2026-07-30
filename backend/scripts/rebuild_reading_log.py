"""One-off: rebuild reading_log from corrected highlight/thought timestamps.

The web API does not expose a reliable per-day reading *duration*, so the
previous sync attributed each book's lifetime total to its last-update day
(producing impossible values like 350h in a single day) and also mis-handled
the timestamp unit (seconds vs milliseconds), dumping everything into 1970.

This script recomputes reading_log purely from highlight/thought timestamps,
storing a reliable per-day `activity_count` (number of clips + notes made that
day). `read_time_seconds` is set to 0 — honest per-day duration is unavailable;
lifetime totals live on the Book row.

Run:  python scripts/rebuild_reading_log.py
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from app.database import SessionLocal, init_db
from app.models import Highlight, ReadingLog, Thought

CST = timezone(timedelta(hours=8))


def ms_to_date(ms: int) -> str:
    if not ms:
        return ""
    try:
        return datetime.fromtimestamp(ms / 1000, tz=CST).strftime("%Y-%m-%d")
    except (ValueError, OSError):
        return ""


def main() -> None:
    # Ensure schema + the create_time seconds->ms fixup have run.
    init_db()
    db = SessionLocal()

    # Reset existing (bogus) rows.
    deleted = db.query(ReadingLog).delete()
    db.commit()
    print(f"cleared reading_log rows: {deleted}")

    daily: dict[tuple[str, str], int] = defaultdict(int)

    for h in db.scalars(db.query(Highlight)).all():
        d = ms_to_date(h.create_time)
        if d:
            daily[(h.book_id, d)] += 1

    for t in db.scalars(db.query(Thought)).all():
        d = ms_to_date(t.create_time)
        if d:
            daily[(t.book_id, d)] += 1

    for (book_id, date), count in daily.items():
        db.add(
            ReadingLog(
                book_id=book_id,
                read_date=date,
                read_time_seconds=0,
                activity_count=count,
            )
        )
    db.commit()

    print(f"rebuilt reading_log rows: {len(daily)}")
    # sanity: show a few active days
    top = sorted(daily.items(), key=lambda kv: -kv[1])[:8]
    for (bid, d), c in top:
        print(f"  {d}  book={bid}  activity={c}")


if __name__ == "__main__":
    main()
