"""Highlight (划线 / 标注) model."""
from __future__ import annotations

import time

from sqlalchemy import BigInteger, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Highlight(Base):
    """A user highlight (划线) or bookmark on a book page."""

    __tablename__ = "highlights"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    book_id: Mapped[str] = mapped_column(
        String, ForeignKey("books.book_id"), nullable=False, index=True
    )
    chapter_uid: Mapped[int | None] = mapped_column(Integer)
    chapter_title: Mapped[str | None] = mapped_column(String)
    chapter_idx: Mapped[int | None] = mapped_column(Integer)
    mark_text: Mapped[str] = mapped_column(Text, nullable=False)
    style: Mapped[int] = mapped_column(Integer, default=0)  # 0:波浪线 1:直线 2:高亮
    color_style: Mapped[int] = mapped_column(Integer, default=0)
    create_time: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    bookmark_id: Mapped[str | None] = mapped_column(String)
    book_range: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[int] = mapped_column(BigInteger, default=lambda: int(time.time()))
