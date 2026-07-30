"""Daily digest and periodic report models."""
from __future__ import annotations

import time

from sqlalchemy import BigInteger, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class DailyDigest(Base):
    """LLM-generated daily thought organization."""

    __tablename__ = "daily_digests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    digest_date: Mapped[str] = mapped_column(String, nullable=False, unique=True)  # YYYY-MM-DD
    content: Mapped[str] = mapped_column(Text, nullable=False)  # Markdown
    highlights_count: Mapped[int] = mapped_column(Integer, default=0)
    thoughts_count: Mapped[int] = mapped_column(Integer, default=0)
    books_count: Mapped[int] = mapped_column(Integer, default=0)
    read_time_seconds: Mapped[int] = mapped_column(Integer, default=0)
    model_used: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[int] = mapped_column(BigInteger, default=lambda: int(time.time()))


class Report(Base):
    """Periodic (weekly / monthly / quarterly / yearly) report."""

    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_type: Mapped[str] = mapped_column(String, nullable=False, index=True)
    period_start: Mapped[str] = mapped_column(String, nullable=False)
    period_end: Mapped[str] = mapped_column(String, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)  # Markdown
    stats_json: Mapped[str | None] = mapped_column(Text)  # JSON string of statistics
    model_used: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[int] = mapped_column(BigInteger, default=lambda: int(time.time()))
