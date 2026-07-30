"""Application configuration loaded from environment / .env file."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

# Project root = backend/
BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # CookieCloud
    cc_url: str = "https://cc.chenge.ink"
    cc_id: str = ""
    cc_password: str = ""

    # Direct cookie (fallback)
    weread_cookie: str = ""

    # WeRead Skills API (V2 Agent API) — Bearer token, bound to user vid.
    # Obtained from https://weread.qq.com/api/skills/apikeyGet (logged in).
    # Enables endpoints on i.weread.qq.com (e.g. /book/bookmarklist) that reject
    # the plain web cookie with -2012.
    weread_api_key: str = ""

    # LLM
    llm_provider: str = "deepseek"
    llm_api_key: str = ""
    llm_model: str = "deepseek-chat"
    llm_base_url: str = "https://api.deepseek.com/v1"

    # Database
    database_url: str = f"sqlite:///{DATA_DIR / 'weread.db'}"

    # Scheduler
    sync_interval_hours: int = 2
    sync_on_startup: bool = True

    # Server
    host: str = "0.0.0.0"
    port: int = 8000
    log_level: str = "info"

    # Weekly email report (optional). When enabled, the scheduler sends the
    # previous week's AI reading report to EMAIL_TO every Monday at 09:00
    # (Asia/Shanghai). Uses stdlib smtplib — no extra dependency.
    email_enabled: bool = False
    email_smtp_host: str = ""
    email_smtp_port: int = 465  # 465 = SSL, 587 = STARTTLS
    email_smtp_user: str = ""
    email_smtp_password: str = ""
    email_from: str = ""
    email_to: str = ""
    weekly_report_cron: str = "0 9 * * mon"  # minute hour day month weekday


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
