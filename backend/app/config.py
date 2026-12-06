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

    # Report generation needs a much larger budget than a plain chat call:
    # reasoning models (deepseek-v4-pro / reasoner) spend `max_tokens` on the
    # thinking trace first, and a report that runs out mid-thought comes back
    # with an empty body instead of partial text. 8000 was routinely exhausted.
    llm_report_max_tokens: int = 32000
    llm_report_timeout_seconds: int = 600

    # Database
    database_url: str = f"sqlite:///{DATA_DIR / 'weread.db'}"

    # Scheduler
    sync_interval_hours: int = 2
    sync_on_startup: bool = True

    # Cookie watcher: poll CookieCloud for a fresh wr_skey and sync immediately
    # when it changes. A re-login then takes effect within minutes instead of
    # waiting up to `sync_interval_hours` for the next periodic run.
    cookie_watch_enabled: bool = True
    cookie_watch_interval_minutes: int = 5

    # Server
    host: str = "0.0.0.0"
    port: int = 8000
    log_level: str = "info"

    # Weekly report. The report itself is generated every Monday at 09:00
    # (Asia/Shanghai) regardless of this flag; enabling email additionally sends
    # it to EMAIL_TO. Uses stdlib smtplib — no extra dependency.
    email_enabled: bool = False
    email_smtp_host: str = ""
    email_smtp_port: int = 465  # 465 = SSL, 587 = STARTTLS
    email_smtp_user: str = ""
    email_smtp_password: str = ""
    email_from: str = ""
    email_to: str = ""
    weekly_report_cron: str = "0 9 * * mon"  # minute hour day month weekday
    monthly_report_cron: str = "0 9 1 * *"  # 每月 1 日 09:00 自动生成上月月报

    # A book whose shelf progress reaches this percentage counts as finished even
    # when the shelf's `finishReading` flag has not flipped yet. Crossing it
    # triggers the same auto book-review as a real finish. 0 disables the rule.
    finish_progress_threshold: int = 95

    # On start-up, build any of the last N complete weeks that have no cached
    # report. Covers Mondays when the machine was off at the cron time.
    weekly_report_catchup_weeks: int = 3

    # Same idea for the month report: on start-up, build any of the last N
    # complete months with no cached report. Covers the 1st falling on a day
    # the machine was off.
    monthly_report_catchup_months: int = 3

    # A cron run missed by less than this many seconds still fires (the machine
    # was asleep at 09:00 and woke up later that morning). APScheduler's own
    # default is 1 second, so any job without this is skipped outright when the
    # machine is off at the cron time.
    weekly_report_misfire_grace_seconds: int = 3600
    monthly_report_misfire_grace_seconds: int = 3600
    periodic_sync_misfire_grace_seconds: int = 3600


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
