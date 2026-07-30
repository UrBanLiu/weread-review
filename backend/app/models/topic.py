"""Topic clustering models."""
from __future__ import annotations

import time

from sqlalchemy import BigInteger, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Topic(Base):
    """A clustered topic across highlights and thoughts."""

    __tablename__ = "topics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    topic_name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[int] = mapped_column(BigInteger, default=lambda: int(time.time()))


class TopicItem(Base):
    """Link between a topic and a highlight/thought item."""

    __tablename__ = "topic_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    topic_id: Mapped[int] = mapped_column(
        ForeignKey("topics.id"), nullable=False, index=True
    )
    item_type: Mapped[str] = mapped_column(String, nullable=False)  # highlight / thought
    item_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    relevance_score: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[int] = mapped_column(BigInteger, default=lambda: int(time.time()))
