"""Daily reading log model (aggregated per book per day)."""
from __future__ import annotations

from sqlalchemy import Float, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class ReadingLog(Base):
    """Aggregated reading record for a book on a specific day."""

    __tablename__ = "reading_log"
    __table_args__ = (
        UniqueConstraint("book_id", "read_date", name="_book_date_uc"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    book_id: Mapped[str] = mapped_column(String, nullable=False, index=True)
    read_date: Mapped[str] = mapped_column(String, nullable=False, index=True)  # YYYY-MM-DD
    read_time_seconds: Mapped[int] = mapped_column(Integer, default=0)
    read_progress: Mapped[float] = mapped_column(Float, default=0.0)  # 0.0 ~ 1.0
    activity_count: Mapped[int] = mapped_column(Integer, default=0)  # 当日划线+想法条数
