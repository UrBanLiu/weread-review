"""Account-level daily total reading time (seconds), sourced from the WeRead
Skills API (/readdata/detail). Unlike ReadingLog (per book per day, derived
from highlight/thought timestamps), this is the *actual* reading duration
WeRead tracks — but only at account granularity (not per book).
"""
from __future__ import annotations

from sqlalchemy import Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class DailyReading(Base):
    """One row per calendar day with the account's total reading seconds."""

    __tablename__ = "daily_reading"

    date: Mapped[str] = mapped_column(String, primary_key=True)  # YYYY-MM-DD (CST)
    reading_seconds: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[int] = mapped_column(Integer, default=0)
