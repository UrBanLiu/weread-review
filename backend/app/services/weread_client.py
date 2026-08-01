"""WeRead (微信读书) unofficial API client.

Endpoints reverse-engineered from the weread.qq.com web app (verified against the
mcp-server-weread project, 2025). They may change without notice. The client is
defensive: every request carries the resolved cookie header, adds a cache-busting
timestamp, checks `errcode` (expired cookie -> -2012/-2010), and callers decide
how to handle empty results.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx

from app.config import settings
from app.services.cookiecloud import resolve_cookies

logger = logging.getLogger(__name__)

BASE_URL = "https://weread.qq.com"
# WeRead Skills API (V2 Agent API) gateway. Required for endpoints that live on
# i.weread.qq.com (e.g. /book/bookmarklist) — the plain web cookie is rejected
# there with -2012. The API Key (Bearer token) is bound to the user's vid, so
# identity is auto-injected; no manual userVid needed.
GATEWAY_URL = "https://i.weread.qq.com/api/agent/gateway"
SKILL_VERSION = "1.0.5"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/135.0.0.0 Safari/537.36"
    ),
    "Referer": "https://weread.qq.com/",
    "Accept": "application/json, text/plain, */*",
}


@dataclass
class BookInfo:
    book_id: str
    title: str = ""
    author: str = ""
    translator: str = ""
    cover: str = ""
    category: str = ""
    publisher: str = ""
    publish_time: str = ""
    isbn: str = ""
    intro: str = ""
    score: float = 0.0
    finished: bool = False
    progress: int = 0  # 0-100, authoritative reading-status signal
    reading_time: int = 0  # accumulated reading seconds


@dataclass
class RawHighlight:
    book_id: str
    bookmark_id: str
    mark_text: str
    chapter_uid: int = 0
    chapter_idx: int = 0
    style: int = 0
    color_style: int = 0
    create_time: int = 0
    book_range: str = ""


@dataclass
class RawThought:
    book_id: str
    review_id: str
    content: str
    chapter_uid: int = 0
    review_type: int = 0  # 0:想法 1:书评
    create_time: int = 0
    book_range: str = ""
    quote: str = ""  # 被划线的原文(abstract)；纯感想时为空


@dataclass
class SyncResult:
    books: list[BookInfo] = field(default_factory=list)
    highlights: list[RawHighlight] = field(default_factory=list)
    thoughts: list[RawThought] = field(default_factory=list)
    chapters: dict[int, str] = field(default_factory=dict)  # chapterUid -> title
    progress: dict[str, dict] = field(default_factory=dict)  # bookId -> progress info
    errors: list[str] = field(default_factory=list)


class WeReadClient:
    def __init__(self, cookie_header: str) -> None:
        self.cookie_header = cookie_header
        self._headers = {**HEADERS, "Cookie": cookie_header}

    async def _get(self, path: str, params: Optional[dict] = None) -> Any:
        url = f"{BASE_URL}{path}"
        params = dict(params or {})
        params["_"] = int(time.time() * 1000)  # cache-bust, mirrors web app
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            resp = await client.get(url, params=params, headers=self._headers)
            resp.raise_for_status()
            data = resp.json()
        self._check_errcode(data, url)
        return data

    async def _post(self, path: str, json_body: dict) -> Any:
        url = f"{BASE_URL}{path}"
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            resp = await client.post(url, json=json_body, headers=self._headers)
            resp.raise_for_status()
            data = resp.json()
        self._check_errcode(data, url)
        return data

    @staticmethod
    def _check_errcode(data: Any, url: str) -> None:
        # WeRead returns the error code as `errcode` (gateway) or `errCode`
        # (web app) — handle both so login timeouts aren't silently ignored.
        if isinstance(data, dict):
            code = data.get("errcode")
            if code is None:
                code = data.get("errCode")
            if code not in (None, 0):
                msg = data.get("errmsg") or data.get("errMsg") or ""
                if code in (-2012, -2010):
                    raise RuntimeError(f"微信读书 Cookie 已过期（errcode={code}），请重新登录并同步")
                raise RuntimeError(f"微信读书接口返回错误: {msg} (code={code}) @ {url}")

    async def _gateway(self, api_name: str, **params: Any) -> Any:
        """Call the WeRead Skills API (V2 Agent API) gateway.

        POST i.weread.qq.com/api/agent/gateway with Bearer auth. Business params
        are flattened to the top level; `api_name` and `skill_version` are required.
        The API Key is bound to the user's vid, so identity is auto-injected.
        """
        if not settings.weread_api_key:
            raise RuntimeError("未配置 WEREAD_API_KEY，无法调用 Skills API 网关")
        body = {"api_name": api_name, "skill_version": SKILL_VERSION, **params}
        headers = {
            "Authorization": f"Bearer {settings.weread_api_key}",
            "Content-Type": "application/json",
            "User-Agent": HEADERS["User-Agent"],
            "Referer": "https://weread.qq.com/",
        }
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            resp = await client.post(GATEWAY_URL, json=body, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        if isinstance(data, dict):
            if data.get("errcode") not in (None, 0):
                raise RuntimeError(
                    f"Skills API 错误: {data.get('errmsg')} (code={data.get('errcode')}) @ {api_name}"
                )
            if "upgrade_info" in data:
                raise RuntimeError(f"Skills API 需要升级: {data.get('upgrade_info')}")
        return data

    # ---- high level fetch helpers ------------------------------------------

    async def get_bookshelf(self) -> tuple[list[BookInfo], dict[str, dict]]:
        """Fetch the full bookshelf (all books the user added).

        Returns (books, progress_map) where progress_map maps bookId to
        {progress, reading_time, update_time} parsed from the shelf's
        `bookProgress` array (real accumulated reading seconds + last update).
        """
        data = await self._get("/web/shelf/sync")
        # Build the progress map first so each book can pick up its own progress.
        progress_map: dict[str, dict] = {}
        for prog in data.get("bookProgress", []):
            bid = str(prog.get("bookId", ""))
            progress_map[bid] = {
                "progress": int(prog.get("progress", 0) or 0),
                "reading_time": int(prog.get("readingTime", 0) or 0),
                "update_time": int(prog.get("updateTime", 0) or 0),
            }
        books: list[BookInfo] = []
        for raw in data.get("books", []):
            bid = str(raw.get("bookId", ""))
            prog = progress_map.get(bid, {})
            books.append(
                BookInfo(
                    book_id=bid,
                    title=raw.get("title", ""),
                    author=raw.get("author", ""),
                    translator=raw.get("translator", ""),
                    cover=raw.get("cover", ""),
                    category=raw.get("category", ""),
                    publisher=raw.get("publisher", ""),
                    publish_time=str(raw.get("publishTime", "")),
                    isbn=raw.get("isbn", ""),
                    intro=raw.get("intro", ""),
                    score=float(raw.get("newRating", {}).get("score", 0) or 0),
                    finished=bool(raw.get("finished", 0)),
                    progress=int(prog.get("progress", 0) or 0),
                    reading_time=int(prog.get("reading_time", 0) or 0),
                )
            )
        return books, progress_map

    async def get_notebooklist(self) -> list[str]:
        """Return bookIds of books that actually have notes/highlights/thoughts."""
        data = await self._get("/api/user/notebook")
        ids: list[str] = []
        for entry in data.get("books", []):
            bid = entry.get("bookId") or (entry.get("book") or {}).get("bookId")
            if bid:
                ids.append(str(bid))
        return ids

    async def get_book_info(self, book_id: str) -> BookInfo:
        data = await self._get("/api/book/info", params={"bookId": book_id})
        return BookInfo(
            book_id=book_id,
            title=data.get("title", ""),
            author=data.get("author", ""),
            translator=data.get("translator", ""),
            cover=data.get("cover", ""),
            category=data.get("category", ""),
            publisher=data.get("publisher", ""),
            publish_time=str(data.get("publishTime", "")),
            isbn=data.get("isbn", ""),
            intro=data.get("intro", ""),
            score=float(data.get("newRating", {}).get("score", 0) or 0),
            finished=bool(data.get("finished", 0)),
        )

    async def get_chapter_infos(
        self, book_ids: list[str], batch_size: int = 20
    ) -> dict[str, dict[int, str]]:
        """Return mapping bookId -> {chapterUid: title}.

        The chapterInfos endpoint rejects the call with -2003 (参数格式错误)
        when too many bookIds are sent at once, so we split into batches.
        A failing batch is logged but does not abort the whole fetch.
        """
        if not book_ids:
            return {}
        result: dict[str, dict[int, str]] = {}
        for i in range(0, len(book_ids), batch_size):
            chunk = book_ids[i : i + batch_size]
            try:
                data = await self._post(
                    "/web/book/chapterInfos", json_body={"bookIds": chunk}
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("chapterInfos batch %d failed: %s", i // batch_size, exc)
                await asyncio.sleep(0.2)
                continue
            for entry in data.get("data", []):
                bid = str(entry.get("bookId", ""))
                chapters: dict[int, str] = {}
                for ch in entry.get("updated", []):
                    chapters[int(ch.get("chapterUid", 0))] = ch.get("title", "")
                result[bid] = chapters
            await asyncio.sleep(0.2)
        return result

    async def get_bookmarklist(self, book_id: str) -> list[RawHighlight]:
        # Highlights live on i.weread.qq.com and reject the plain web cookie with
        # -2012. Route through the Skills API gateway when a Key is configured;
        # otherwise fall back to the (usually empty) web endpoint.
        if settings.weread_api_key:
            data = await self._gateway("/book/bookmarklist", bookId=book_id)
        else:
            data = await self._get("/web/book/bookmarklist", params={"bookId": book_id})
        out: list[RawHighlight] = []
        for item in data.get("updated", []):
            mark = item.get("markText") or item.get("content")
            if not mark:
                continue
            out.append(
                RawHighlight(
                    book_id=book_id,
                    bookmark_id=str(item.get("bookmarkId", "")),
                    mark_text=mark,
                    chapter_uid=int(item.get("chapterUid", 0)),
                    chapter_idx=int(item.get("chapterIdx", 0)),
                    style=int(item.get("style", 0)),
                    color_style=int(item.get("colorStyle", 0)),
                    # WeRead returns createTime in SECONDS; store as milliseconds
                    # so the rest of the code (which divides by 1000) stays consistent.
                    create_time=int(item.get("createTime", 0)) * 1000,
                    book_range=item.get("range", ""),
                )
            )
        return out

    async def get_readdata(self, mode: str, base_time: Optional[int] = None) -> dict:
        """Fetch reading-time statistics via the Skills gateway (/readdata/detail).

        Returns the `readTimes` dict: { day_start_epoch(str, seconds, CST): seconds(int) }.
        `mode` is one of overall | annually | monthly | weekly. When `base_time`
        (a CST day/month-start epoch in seconds) is given, the gateway returns
        that specific historical period (lets us backfill daily data for past months).
        """
        params: dict = {"mode": mode}
        if base_time is not None:
            params["baseTime"] = base_time
        data = await self._gateway("/readdata/detail", **params)
        return data.get("readTimes", {}) or {}

    async def get_reviewlist(self, book_id: str) -> list[RawThought]:
        data = await self._get(
            "/web/review/list",
            params={
                "bookId": book_id,
                "listType": 4,
                "maxIdx": 0,
                "count": 0,
                "listMode": 2,
                "syncKey": 0,
            },
        )
        out: list[RawThought] = []
        for item in data.get("reviews", []):
            review = item.get("review", item) if isinstance(item, dict) else {}
            content = review.get("content", "")
            if not content:
                continue
            out.append(
                RawThought(
                    book_id=book_id,
                    review_id=str(review.get("reviewId", "")),
                    content=content,
                    chapter_uid=int(review.get("chapterUid", 0)),
                    review_type=int(review.get("type", 0)),
                    # WeRead returns createTime in SECONDS; store as milliseconds.
                    create_time=int(review.get("createTime", 0)) * 1000,
                    book_range=review.get("range", ""),
                    quote=review.get("abstract", "") or "",
                )
            )
        return out

    # ---- orchestration ------------------------------------------------------

    async def sync_all(self, delay: float = 0.4) -> SyncResult:
        """Fetch everything: full shelf, then per-book chapters/highlights/thoughts."""
        result = SyncResult()
        cookies = await resolve_cookies()
        if not cookies.cookie_header:
            result.errors.append("无法获取微信读书 Cookie")
            return result

        # 1) Full shelf (metadata for all books -> reading calendar / book list)
        try:
            result.books, result.progress = await self.get_bookshelf()
        except Exception as exc:  # noqa: BLE001
            result.errors.append(f"bookshelf failed: {exc}")
            return result

        # 2) Only books that actually have notes/highlights/thoughts need detail fetches
        try:
            notebook_ids = set(await self.get_notebooklist())
        except Exception as exc:  # noqa: BLE001
            result.errors.append(f"notebook list failed: {exc}")
            notebook_ids = set()

        target_ids = [b.book_id for b in result.books if b.book_id in notebook_ids] or [
            b.book_id for b in result.books if b.book_id
        ]

        # 3) Chapters for the target books (batched)
        try:
            chapters_map = await self.get_chapter_infos(target_ids)
            for bid, ch in chapters_map.items():
                result.chapters.update(ch)
        except Exception as exc:  # noqa: BLE001
            result.errors.append(f"chapters failed: {exc}")

        # 4) Per-book highlights + thoughts
        for bid in target_ids:
            await asyncio.sleep(delay)
            try:
                hl = await self.get_bookmarklist(bid)
                result.highlights.extend(hl)
            except Exception as exc:  # noqa: BLE001
                result.errors.append(f"highlights[{bid}] failed: {exc}")
            try:
                th = await self.get_reviewlist(bid)
                result.thoughts.extend(th)
            except Exception as exc:  # noqa: BLE001
                result.errors.append(f"thoughts[{bid}] failed: {exc}")

        return result


async def create_client() -> Optional[WeReadClient]:
    """Resolve cookies and build a client, or None if cookies are unavailable."""
    cookies = await resolve_cookies()
    if not cookies.cookie_header:
        return None
    return WeReadClient(cookie_header=cookies.cookie_header)
