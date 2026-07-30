"""Book listing endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Book, Highlight, Thought

router = APIRouter(prefix="/api/books", tags=["books"])


def _serialize(book: Book, counts: dict | None = None) -> dict:
    counts = counts or {"highlights": 0, "thoughts": 0}
    return {
        "book_id": book.book_id,
        "title": book.title,
        "author": book.author,
        "translator": book.translator,
        "cover": book.cover,
        "category": book.category,
        "publisher": book.publisher,
        "publish_time": book.publish_time,
        "isbn": book.isbn,
        "intro": book.intro,
        "score": book.score,
        "finished": book.finished,
        "highlights": counts.get("highlights", 0),
        "thoughts": counts.get("thoughts", 0),
        "progress": book.progress or 0,
    }


@router.get("")
async def list_books(
    db: Session = Depends(get_db),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=300),
    keyword: str | None = Query(None),
) -> dict:
    query = select(Book)
    if keyword:
        like = f"%{keyword}%"
        query = query.where(or_(Book.title.ilike(like), Book.author.ilike(like)))
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    books = db.scalars(query.order_by(Book.title).offset(skip).limit(limit)).all()

    # Per-book highlight / thought counts for the book-library grid.
    hl_rows = db.execute(
        select(Highlight.book_id, func.count(Highlight.id)).group_by(Highlight.book_id)
    ).all()
    th_rows = db.execute(
        select(Thought.book_id, func.count(Thought.id)).group_by(Thought.book_id)
    ).all()
    hl_counts = {r[0]: r[1] for r in hl_rows}
    th_counts = {r[0]: r[1] for r in th_rows}
    counts = {
        b.book_id: {"highlights": hl_counts.get(b.book_id, 0),
                    "thoughts": th_counts.get(b.book_id, 0)}
        for b in books
    }
    return {"total": total or 0, "items": [_serialize(b, counts.get(b.book_id)) for b in books]}
