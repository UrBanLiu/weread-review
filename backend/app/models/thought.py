"""Thought (想法 / 评论) model."""
from __future__ import annotations

import time

from sqlalchemy import BigInteger, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Thought(Base):
    """A user-written thought/idea (想法) or public review (书评)."""

    __tablename__ = "thoughts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    book_id: Mapped[str] = mapped_column(
        String, ForeignKey("books.book_id"), nullable=False, index=True
    )
    chapter_uid: Mapped[int | None] = mapped_column(Integer)
    chapter_title: Mapped[str | None] = mapped_column(String)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    quote: Mapped[str | None] = mapped_column(Text)  # 被划线的原文(abstract)；纯感想为 None
    review_id: Mapped[str | None] = mapped_column(String)
    review_type: Mapped[int] = mapped_column(Integer, default=0)  # 0:想法 1:书评
    create_time: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    book_range: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[int] = mapped_column(BigInteger, default=lambda: int(time.time()))
