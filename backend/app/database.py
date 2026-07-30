"""SQLAlchemy engine, session factory and declarative base."""
from __future__ import annotations

import logging

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

# For SQLite we need check_same_thread=False for async usage in FastAPI,
# and pool_pre_ping helps with dropped connections.
connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}

engine = create_engine(
    settings.database_url,
    echo=False,
    future=True,
    pool_pre_ping=True,
    connect_args=connect_args,
)

SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
    class_=Session,
)


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


def get_db():
    """FastAPI dependency that yields a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create all tables. Import models so they register on Base.metadata."""
    from app import models  # noqa: F401  (ensures models are imported)

    Base.metadata.create_all(bind=engine)
    _migrate_columns()


def _migrate_columns() -> None:
    """Best-effort ALTER for columns added after the schema was first created.

    SQLAlchemy's create_all() does not add new columns to existing tables, so we
    reconcile the live schema against the models here. Safe to call repeatedly.
    """
    try:
        inspector = inspect(engine)
        existing = {c["name"] for c in inspector.get_columns("thoughts")}
        desired = {
            "quote",  # added 2026-07-30: 被划线的原文(abstract)
        }
        for col in sorted(desired - existing):
            with engine.begin() as conn:
                conn.execute(text(f'ALTER TABLE thoughts ADD COLUMN "{col}" TEXT'))
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).warning("thoughts migration skipped: %s", exc)

    try:
        inspector = inspect(engine)
        existing = {c["name"] for c in inspector.get_columns("books")}
        desired = {
            "progress",  # added 2026-07-30: 阅读进度 0-100 (状态判定依据)
            "reading_time_seconds",  # added 2026-07-30: 累计阅读时长(秒)
        }
        for col in sorted(desired - existing):
            with engine.begin() as conn:
                conn.execute(text(f'ALTER TABLE books ADD COLUMN "{col}" INTEGER NOT NULL DEFAULT 0'))
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).warning("books migration skipped: %s", exc)

    try:
        inspector = inspect(engine)
        existing = {c["name"] for c in inspector.get_columns("reading_log")}
        desired = {
            "activity_count",  # added 2026-07-30: 当日阅读活跃度(划线+想法条数)
        }
        for col in sorted(desired - existing):
            with engine.begin() as conn:
                conn.execute(text(f'ALTER TABLE reading_log ADD COLUMN "{col}" INTEGER NOT NULL DEFAULT 0'))
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).warning("reading_log migration skipped: %s", exc)

    # Data fix: WeRead returns highlight/thought createTime in SECONDS but the
    # code historically divided by 1000, landing everything in 1970. We now store
    # milliseconds, so any pre-fix row (value < 1e12) must be multiplied by 1000.
    # Idempotent: rows already in ms are left untouched.
    try:
        with engine.begin() as conn:
            for tbl in ("highlights", "thoughts"):
                conn.execute(
                    text(
                        f'UPDATE {tbl} SET create_time = create_time * 1000 '
                        f'WHERE create_time IS NOT NULL AND create_time > 0 AND create_time < 1000000000000'
                    )
                )
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).warning("create_time fixup skipped: %s", exc)
