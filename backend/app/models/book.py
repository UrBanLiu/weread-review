"""Book metadata model."""
from __future__ import annotations

import time

from sqlalchemy import BigInteger, Boolean, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Book(Base):
    __tablename__ = "books"

    book_id: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str] = mapped_column(String, nullable=False, index=True)
    author: Mapped[str | None] = mapped_column(String)
    translator: Mapped[str | None] = mapped_column(String)
    cover: Mapped[str | None] = mapped_column(String)
    category: Mapped[str | None] = mapped_column(String, index=True)
    publisher: Mapped[str | None] = mapped_column(String)
    publish_time: Mapped[str | None] = mapped_column(String)
    isbn: Mapped[str | None] = mapped_column(String)
    intro: Mapped[str | None] = mapped_column(Text)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    finished: Mapped[bool] = mapped_column(Boolean, default=False)
    # Reading progress from the WeRead shelf (0-100). This is the authoritative
    # signal for reading status — the `finished` flag from shelf sync is 1 for
    # every book on the shelf and does NOT mean "read to completion".
    progress: Mapped[int] = mapped_column(Integer, default=0)
    # Accumulated reading time in seconds (from shelf bookProgress.readingTime).
    reading_time_seconds: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[int] = mapped_column(BigInteger, default=lambda: int(time.time()))
    updated_at: Mapped[int] = mapped_column(BigInteger, default=lambda: int(time.time()))
