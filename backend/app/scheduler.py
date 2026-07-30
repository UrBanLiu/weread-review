"""APScheduler setup for periodic background sync and weekly email reports."""
from __future__ import annotations

import logging
from datetime import date, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.config import settings
from app.database import SessionLocal
from app.services.analysis_service import generate_report
from app.services.email_service import md_to_html, send_email
from app.services.sync_service import run_sync

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler(timezone="Asia/Shanghai")


async def weekly_report_email_job() -> None:
    """Generate the previous complete week's report and email it.

    Runs every Monday 09:00 (Asia/Shanghai). The "previous week" is the last
    full Monday–Sunday window that just ended.
    """
    try:
        today = date.today()
        last_monday = today - timedelta(days=today.weekday() + 7)
        iso = last_monday.isocalendar()
        key = f"{iso[0]}-W{iso[1]:02d}"

        db = SessionLocal()
        try:
            result = await generate_report("week", key, db)
        finally:
            db.close()

        subject = f"📚 微信读书周报 · {key}（{result['stats'].get('books', 0)} 本书）"
        html = md_to_html(result["content"])
        ok = send_email(subject, html)
        logger.info("Weekly report %s emailed: %s", key, ok)
    except Exception as exc:  # noqa: BLE001
        logger.error("Weekly report email job failed: %s", exc)


def start_scheduler() -> None:
    if settings.sync_interval_hours > 0:
        scheduler.add_job(
            run_sync,
            IntervalTrigger(hours=settings.sync_interval_hours),
            id="periodic_sync",
            kwargs={"trigger": "scheduler"},
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )

    if settings.email_enabled:
        scheduler.add_job(
            weekly_report_email_job,
            CronTrigger.from_crontab(settings.weekly_report_cron, timezone="Asia/Shanghai"),
            id="weekly_report_email",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )

    jobs = scheduler.get_jobs()
    if jobs:
        scheduler.start()
        logger.info("Scheduler started (jobs: %s)", [j.id for j in jobs])
    else:
        logger.info("Scheduler: no jobs configured (sync & email both disabled).")


def shutdown_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
