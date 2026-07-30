"""Send reading reports by email via SMTP (stdlib only, no extra dependency).

Used by the weekly-report scheduler job. Converts the Markdown report into a
minimal, email-safe HTML body.
"""
from __future__ import annotations

import logging
import re
import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from html import escape

from app.config import settings

logger = logging.getLogger(__name__)


def _inline(text: str) -> str:
    """Escape and apply inline **bold** / *italic* / `code` markup."""
    s = escape(text)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<em>\1</em>", s)
    s = re.sub(r"`([^`]+?)`", r"<code>\1</code>", s)
    return s


def md_to_html(md: str) -> str:
    """Tiny Markdown → HTML converter for the report body.

    Supports: #/##/### headings, ordered/unordered lists, paragraphs, inline
    **bold** / *italic* / `code`, and soft line breaks. Good enough for the
    structured report we generate; not a general-purpose Markdown parser.
    """
    lines = md.split("\n")
    out: list[str] = []
    in_ul = in_ol = False

    def close_lists() -> None:
        nonlocal in_ul, in_ol
        if in_ul:
            out.append("</ul>")
            in_ul = False
        if in_ol:
            out.append("</ol>")
            in_ol = False

    for raw in lines:
        s = raw.rstrip()
        if not s.strip():
            close_lists()
            continue
        if s.startswith("### "):
            close_lists()
            out.append(f"<h3>{_inline(s[4:])}</h3>")
        elif s.startswith("## "):
            close_lists()
            out.append(f"<h2>{_inline(s[3:])}</h2>")
        elif s.startswith("# "):
            close_lists()
            out.append(f"<h1>{_inline(s[2:])}</h1>")
        elif re.match(r"^\d+\.\s", s):
            if not in_ol:
                close_lists()
                out.append("<ol>")
                in_ol = True
            m = re.match(r"^\d+\.\s", s)
            out.append(f"<li>{_inline(s[m.end():])}</li>")
        elif s.startswith("- "):
            if not in_ul:
                close_lists()
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{_inline(s[2:])}</li>")
        else:
            close_lists()
            out.append(f"<p>{_inline(s)}</p>")
    close_lists()
    return "\n".join(out)


def send_email(subject: str, body_html: str, to: str | None = None) -> bool:
    """Send an HTML email. Returns True on success, False if unconfigured/error."""
    to = to or settings.email_to
    missing = [
        settings.email_smtp_host,
        settings.email_smtp_user,
        settings.email_smtp_password,
        to,
    ]
    if not all(missing):
        logger.warning("Email not configured (EMAIL_ENABLED / SMTP / recipients); skip send.")
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = settings.email_from or settings.email_smtp_user
    msg["To"] = to
    msg.attach(MIMEText(body_html, "html", "utf-8"))

    host, port = settings.email_smtp_host, settings.email_smtp_port
    try:
        if port == 465:
            ctx = ssl.create_default_context()
            with smtplib.SMTP_SSL(host, port, timeout=30, context=ctx) as s:
                s.login(settings.email_smtp_user, settings.email_smtp_password)
                s.send_message(msg)
        else:  # STARTTLS (e.g. 587)
            with smtplib.SMTP(host, port, timeout=30) as s:
                s.starttls(context=ssl.create_default_context())
                s.login(settings.email_smtp_user, settings.email_smtp_password)
                s.send_message(msg)
        logger.info("Email sent to %s", to)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.error("Email send failed: %s", exc)
        return False
