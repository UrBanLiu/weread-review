"""Sync run log model."""
from __future__ import annotations

import time

from sqlalchemy import BigInteger, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class SyncLog(Base):
    """Records the outcome of each scheduled / manual sync run."""

    __tablename__ = "sync_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    started_at: Mapped[int] = mapped_column(BigInteger, default=lambda: int(time.time()))
    finished_at: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String, default="running")  # running/success/partial/failed
    trigger: Mapped[str] = mapped_column(String, default="manual")  # manual/scheduler
    books_synced: Mapped[int] = mapped_column(Integer, default=0)
    highlights_synced: Mapped[int] = mapped_column(Integer, default=0)
    thoughts_synced: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)
