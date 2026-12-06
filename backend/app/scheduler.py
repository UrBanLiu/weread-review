"""APScheduler setup for periodic background sync and weekly email reports."""
from __future__ import annotations

import logging
from datetime import date, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.config import settings
from app.database import SessionLocal
from app.services.analysis_service import generate_report, get_cached_report
from app.services.cookiecloud import peek_wr_skey
from app.services.email_service import md_to_html, send_email
from app.services.sync_service import run_sync

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler(timezone="Asia/Shanghai")

# Last wr_skey seen by the cookie watcher. A change means the user logged in
# again on weread.qq.com, so the stored cookie is worth re-syncing immediately.
_last_wr_skey: str | None = None


async def _generate_week_report(key: str) -> dict | None:
    """Build one ISO week's report, or return None when it cannot be built.

    A week with no highlights or thoughts raises inside ``generate_report``.
    That is a normal outcome (a break from reading) and must not fail the job.
    """
    db = SessionLocal()
    try:
        return await generate_report("week", key, db)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Weekly report %s not generated: %s", key, exc)
        return None
    finally:
        db.close()


def _week_key(day: date) -> str:
    iso = day.isocalendar()
    return f"{iso[0]}-W{iso[1]:02d}"


def _last_complete_week_monday(today: date) -> date:
    """Monday of the most recent full Monday-Sunday week."""
    return today - timedelta(days=today.weekday() + 7)


def _last_complete_month(today: date) -> tuple[int, int]:
    """(year, month) of the most recent full calendar month."""
    return (today.year, today.month - 1) if today.month > 1 else (today.year - 1, 12)


def _shift_month(year: int, month: int, back: int) -> tuple[int, int]:
    """Walk a (year, month) pair back by ``back`` months."""
    total = year * 12 + (month - 1) - back
    return total // 12, total % 12 + 1


async def _generate_month_report(key: str) -> dict | None:
    """Build one calendar month's report, or None when it cannot be built.

    A month with no highlights or thoughts raises inside ``generate_report``;
    that is a normal outcome (a break from reading) and must not fail the job.
    """
    db = SessionLocal()
    try:
        return await generate_report("month", key, db)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Monthly report %s not generated: %s", key, exc)
        return None
    finally:
        db.close()


async def monthly_report_catchup_job() -> None:
    """Build monthly reports the 1st-of-month cron missed.

    Mirrors ``weekly_report_catchup_job``: the cron only fires while the process
    is up, so a machine switched off on the 1st skips that month silently. On
    start-up we walk back over the last ``monthly_report_catchup_months``
    complete months and build any with no cached report.
    """
    months = max(0, settings.monthly_report_catchup_months)
    if months == 0:
        return
    y, m = _last_complete_month(date.today())
    missing: list[str] = []
    for i in range(months):
        yy, mm = _shift_month(y, m, i)
        key = f"{yy}-{mm:02d}"
        db = SessionLocal()
        try:
            cached = get_cached_report("month", key, db)
        finally:
            db.close()
        if cached is None:
            missing.append(key)
    if not missing:
        return
    logger.info("Monthly report catch-up: %s", ", ".join(missing))
    for key in reversed(missing):  # oldest first, so the DB reads in order
        await _generate_month_report(key)


async def _email_report(label: str, key: str, result: dict) -> None:
    try:
        subject = f"📚 微信读书{label} · {key}（{result['stats'].get('books', 0)} 本书）"
        html = md_to_html(result["content"])
        ok = send_email(subject, html)
        logger.info("%s %s emailed: %s", label, key, ok)
    except Exception as exc:  # noqa: BLE001
        logger.error("%s %s email failed: %s", label, key, exc)


async def weekly_report_job() -> None:
    """Generate the previous complete week's report, then email it if enabled.

    Runs every Monday at ``weekly_report_cron`` (default 09:00, Asia/Shanghai).
    Generation happens even with email off — the report lands in the DB and the
    UI shows it either way.
    """
    key = _week_key(_last_complete_week_monday(date.today()))
    result = await _generate_week_report(key)
    if result is None:
        return
    logger.info(
        "Weekly report %s generated: %d thoughts, %d highlights",
        key, result["stats"].get("thoughts", 0), result["stats"].get("highlights", 0),
    )
    if settings.email_enabled:
        await _email_report("周报", key, result)


async def weekly_report_catchup_job() -> None:
    """Build weekly reports the Monday cron missed while the app was not running.

    The cron only fires while the process is up, so a machine switched off at
    09:00 skips that week silently. On start-up we walk back over the last
    ``weekly_report_catchup_weeks`` complete weeks and build any with no cached
    report. No email: a backlog is stale news by the time it lands.
    """
    weeks = max(0, settings.weekly_report_catchup_weeks)
    if weeks == 0:
        return
    today = date.today()
    missing: list[str] = []
    for i in range(weeks):
        monday = _last_complete_week_monday(today) - timedelta(days=7 * i)
        key = _week_key(monday)
        db = SessionLocal()
        try:
            cached = get_cached_report("week", key, db)
        finally:
            db.close()
        if cached is None:
            missing.append(key)
    if not missing:
        return
    logger.info("Weekly report catch-up: %s", ", ".join(missing))
    for key in reversed(missing):  # oldest first, so the DB reads in order
        await _generate_week_report(key)


async def monthly_report_job() -> None:
    """Auto-generate the previous calendar month's AI reading report.

    Runs on the 1st of each month (Asia/Shanghai). The "previous month" is the
    last complete calendar month. Report is saved to the DB (same as manual
    generation via the UI); an email is sent only when email is enabled.
    """
    y, m = _last_complete_month(date.today())
    key = f"{y}-{m:02d}"
    result = await _generate_month_report(key)
    if result is None:
        return
    logger.info("Monthly report %s generated: %d thoughts, %d highlights",
                key, result["stats"].get("thoughts", 0), result["stats"].get("highlights", 0))

    if settings.email_enabled:
        try:
            subject = f"📚 微信读书月报 · {y}年{m}月（{result['stats'].get('books', 0)} 本书）"
            html = md_to_html(result["content"])
            ok = send_email(subject, html)
            logger.info("Monthly report %s emailed: %s", key, ok)
        except Exception as exc:  # noqa: BLE001
            logger.error("Monthly report %s email failed: %s", key, exc)


async def cookie_watch_job() -> None:
    """Sync immediately once CookieCloud carries a fresh wr_skey.

    Logging in again on weread.qq.com issues a new wr_skey, which the browser
    extension pushes to CookieCloud within its own sync interval. Rather than
    waiting up to ``sync_interval_hours`` for the next periodic run (during
    which the shelf progress % would stay stale), we poll this cheap
    fingerprint and fire a sync the moment it changes.
    """
    global _last_wr_skey
    try:
        skey = await peek_wr_skey()
    except Exception as exc:  # noqa: BLE001
        logger.debug("Cookie watch failed: %s", exc)
        return
    if not skey:
        return
    if _last_wr_skey is None:
        # First observation after start-up: just record the baseline — the
        # start-up sync already covered this cookie.
        _last_wr_skey = skey
        logger.info("Cookie watch baseline set (wr_skey=%s...)", skey[:4])
        return
    if skey == _last_wr_skey:
        return
    old = _last_wr_skey
    _last_wr_skey = skey
    logger.info("CookieCloud wr_skey changed (%s... -> %s...); syncing now",
                old[:4], skey[:4])
    await run_sync("cookie-watch")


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
            misfire_grace_time=settings.periodic_sync_misfire_grace_seconds,
        )

    # Weekly report: generated every Monday whether or not email is on. The
    # email is an optional extra inside the job, same shape as the monthly job.
    scheduler.add_job(
        weekly_report_job,
        CronTrigger.from_crontab(settings.weekly_report_cron, timezone="Asia/Shanghai"),
        id="weekly_report",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=settings.weekly_report_misfire_grace_seconds,
    )

    # Auto-generate the previous month's report on the 1st of each month.
    # Runs even when email is disabled — the report is stored in the DB and
    # visible in the UI; the email is an optional extra inside the job.
    scheduler.add_job(
        monthly_report_job,
        CronTrigger.from_crontab(settings.monthly_report_cron, timezone="Asia/Shanghai"),
        id="monthly_report",
        replace_existing=True,
        coalesce=True,
        max_instances=1,
        misfire_grace_time=settings.monthly_report_misfire_grace_seconds,
    )

    # Watch CookieCloud for a freshly re-logged-in wr_skey and sync right away,
    # so a re-login takes effect within minutes rather than on the next 2-hour tick.
    if settings.cookie_watch_enabled:
        scheduler.add_job(
            cookie_watch_job,
            IntervalTrigger(minutes=settings.cookie_watch_interval_minutes),
            id="cookie_watch",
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
