"""Periodic reading analysis.

Gathers a user's WeRead highlights + thoughts for a given period (week / month /
quarter / year), asks the LLM to synthesise a Chinese reading-review report, and
caches the result in the ``reports`` table (upsert by period).
"""
from __future__ import annotations

import json
import logging
import time
from datetime import date, datetime, timedelta

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Book, Highlight, Thought
from app.models.daily_digest import Report
from app.services.llm_service import chat_completion

logger = logging.getLogger(__name__)

PERIOD_TYPES = ("week", "month", "quarter", "year")
PERIOD_LABEL = {"week": "周报", "month": "月报", "quarter": "季报", "year": "年报"}

SYSTEM_PROMPT = (
    "你是一个读书量很大、涉猎很广的同龄朋友，正在和一个书友聊天，不是在写报告，也不是在授课。"
    "你翻到对方的划线和想法，就像朋友看到对方的读书笔记：自然地接话、共鸣、补充，偶尔想跟他掰扯两句。"
    "你比他多知道一些维度，不同学科、不同时代、不同人的视角，但永远用朋友聊天的方式讲出来，而不是掉书袋。"
    "语言要口语、自然、有细节，可以有轻松的调侃，但内容要真诚、有信息量、有观点。\n\n"
    "下面这些是机器写字的典型痕迹。写完自己读一遍，一条一条查，有就改：\n"
    "1. 给夸奖加码。『最珍贵的品质』『很了不起』『高明得多』『极好的选题』『是整本书的一把钥匙』，"
    "这类话把普通判断抬得很高，读起来像在夸人。换成具体的那句：他哪句话判断准，准在哪里。\n"
    "2. 段落收尾再升华一句，把刚说过的话又说一遍。删掉，段落停在最后一个具体判断上。\n"
    "3. 硬凑三连。『权力的算计、制度的枷锁与个体的面孔』就是这么凑出来的。"
    "话需要几个就说几个，两个、四个都行，不要为了对称非要凑成三个。\n"
    "4. 破折号当万能连接词。一段里出现两次以上，就改成逗号、句号、冒号或括号，或者重写这句。\n"
    "5. 『不是A，而是B』『不仅是A，更是B』。否定一个没人主张的东西，只为把后半句抬高，直接说B。\n"
    "6. 格言腔：『本质上』『归根结底』『真正的问题是』『这是一种……的能力』。"
    "把平常判断说成深刻真理，换成那件具体的事。\n"
    "7. 大词：祛魅、建构、张力、底色、维度、闭环、抓手、沉淀、洞察、赋能、底层逻辑、颗粒度，"
    "还有『标志着』『折射出』『彰显了』『承载着』『体现了』。这些词自己也说不清指什么，别用。\n"
    "8. 开场铺垫：『作为你的阅读伙伴』『我有一种很强烈的感觉』『我们先来看看』。直接从内容开始。\n"
    "9. 和无人的对手辩论：『有人可能会说』『需要说明的是』『这并不是说』。没人问就不必先反驳。\n"
    "10. 借别人的嘴：『专家认为』『很多人指出』『研究表明』。除非引具体的书和具体的人，否则别用。\n"
    "11. 把『是』『有』换成『作为……存在』『充当着』『承载着』。就用『是』和『有』。\n"
    "12. 每段开头都是同一个主语、同一个句式。换一换，或者把两句并起来。\n"
    "13. 手一滑就加引号，给每个抽象词都套上『』。只在真的引用时才加。\n\n"
    "不要用 emoji，也不要用『首先、其次、最后』这种编号腔。"
)

_USER_INSTRUCTION = (
    "下面是用户在 {start} 至 {end} 期间于「微信读书」留下的【想法】与【划线】记录"
    "（每条都标注了书名、章节与日期）。请以「同龄书友」的口吻（见系统设定）通读这些真实内容，"
    "生成一份有交流感的中文阅读复盘，使用 Markdown 格式，严格包含以下五个部分，不要添加其他标题：\n\n"
    "## 一句话总览\n用一句有画面感的话概括这段时间你在读什么、心境与关注点（像朋友一句话总结你这段的阅读状态，凝练但不煽情）。\n\n"
    "## 核心主题与关键词\n提炼 3-4 个最能概括这段时间阅读的主线（例如：认知方法 / 历史视角 / 关系与自我…），"
    "每条用一句话说明它如何体现在阅读里（像朋友帮你串线：『你这几本书其实都在绕同一个问题』）；"
    "随后另起一行给出 6-10 个关键词，用 **加粗** 分隔（如：**唐代**、**秩序**、**叙事**）。言简意赅，不要罗列书单。\n\n"
    "## 思考亮点\n不要逐条复述。通读全部划线与想法，挑 3-4 处最有意思的片段（一条犀利的想法，或一句被你划下的原文），"
    "用朋友接话的方式点评（『这句我划了三遍』『这条我想跟你掰扯一下』『你划线的时候我正好想到……』），"
    "说明它为什么有味道、和你其他阅读有什么呼应。引用原文请注明《书名》。重在你的反应和判断，不是转述。\n\n"
    "## 与你对话\n这是全文的交流主场。像朋友翻完你的笔记后坐下来跟你聊：哪些我特别有共鸣（说具体，别泛泛）；"
    "哪些我想从另一个角度跟你辩论；哪些我可以补给你（你没想到的视角、相关的人、反例、延伸书）；"
    "最后可以抛一个问题回去，像真的在聊天，等对方接话。说人话，不要说教。\n\n"
    "## 给你的建议\n不要『建议』腔。用『要不…』『下次可以…』『我要是你我会…』这种朋友式的提法，"
    "给 2-4 条具体可做的事（深挖某主题、对照某本书、把某个疑问写下来、试着输出成文章等）。具体，别空泛。\n\n"
    "注意：只基于提供的内容，不要编造书名或引文；保持中文；不要使用超出上述结构的多余标题。"
)

# 单本书复盘：范围限定到一本书，其余五段式结构沿用上面的设计。
_BOOK_REVIEW_INSTRUCTION = (
    "下面是用户读《{title}》（作者：{author}）时在「微信读书」留下的【想法】与【划线】记录"
    "（每条都标注了章节）。请以「同龄书友」的口吻（见系统设定）通读这些真实内容，"
    "生成一份有交流感的【单本书阅读复盘】中文报告，使用 Markdown 格式，严格包含以下五个部分，不要添加其他标题：\n\n"
    "## 一句话总览\n用一句有画面感的话概括这本书带给你的整体感受、你读它的心境，或它最打动你的地方（凝练、不煽情）。\n\n"
    "## 核心主题与关键词\n提炼 3-4 个最能概括这本书思想内核的主线，每条用一句话说明它如何体现在你的阅读与笔记里；"
    "随后另起一行给出 6-10 个关键词，用 **加粗** 分隔。言简意赅，不要罗列书单。\n\n"
    "## 思考亮点\n不要逐条复述。通读全部划线与想法，挑 3-4 处最有意思的片段（一条犀利的想法，或一句被你划下的原文），"
    "用朋友接话的方式点评（共鸣、好奇、想反驳都行），说明它为什么有味道、和你其他阅读有什么呼应。"
    "引用原文请注明《书名》。重在你的反应和判断，不是转述。\n\n"
    "## 与你对话\n像朋友读完这本书后坐下来跟你聊：哪些我特别有共鸣（说具体，别泛泛）；哪些我想跟你辩论；"
    "我能补给你什么（你没注意到的角度、相关的人和书、反例）；最后抛一个问题回去，像真的在聊天，等对方接话。"
    "说人话，不要说教。\n\n"
    "## 给你的建议\n不要『建议』腔。用『要不…』『下次可以…』『我要是你我会…』这种朋友式的提法，"
    "给 2-4 条具体可做的事（深挖某主题、对照某本书、把某个疑问写下来、试着输出成文章等）。具体，别空泛。\n\n"
    "注意：只基于提供的内容，不要编造书名或引文；保持中文；不要使用超出上述结构的多余标题。"
)


# --------------------------------------------------------------------------- #
# Period helpers
# --------------------------------------------------------------------------- #
def _parse_key(period_type: str, key: str) -> tuple[date, date]:
    """Return (start, end) exclusive-end date for a period key."""
    if period_type == "month":
        y, m = (int(x) for x in key.split("-"))
        start = date(y, m, 1)
        end = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
        return start, end
    if period_type == "year":
        y = int(key)
        return date(y, 1, 1), date(y + 1, 1, 1)
    if period_type == "quarter":
        y, q = key.split("-Q")
        y, q = int(y), int(q)
        sm = (q - 1) * 3 + 1
        em = sm + 3
        end = date(y + 1, em - 12, 1) if em > 12 else date(y, em, 1)
        return date(y, sm, 1), end
    if period_type == "week":
        y, w = (int(x) for x in key.split("-W"))
        start = date.fromisocalendar(y, w, 1)  # Monday
        return start, start + timedelta(days=7)
    raise ValueError(f"未知周期类型: {period_type}")


def _ms(d: date) -> int:
    return int(datetime(d.year, d.month, d.day).timestamp() * 1000)


def _fmt_date(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%d")


# --------------------------------------------------------------------------- #
# Data gathering
# --------------------------------------------------------------------------- #
def _gather(db: Session, start: date, end: date) -> dict:
    lo, hi = _ms(start), _ms(end)

    t_rows = (
        db.execute(
            select(Thought, Book.title, Book.author)
            .join(Book, Book.book_id == Thought.book_id)
            .where(and_(Thought.create_time >= lo, Thought.create_time < hi))
            .order_by(Thought.create_time)
        )
        .all()
    )
    h_rows = (
        db.execute(
            select(Highlight, Book.title, Book.author)
            .join(Book, Book.book_id == Highlight.book_id)
            .where(and_(Highlight.create_time >= lo, Highlight.create_time < hi))
            .order_by(Highlight.create_time)
        )
        .all()
    )

    thoughts = []
    for th, title, author in t_rows:
        line = {
            "date": _fmt_date(th.create_time),
            "book": title or "未知书名",
            "chapter": th.chapter_title or "",
            "content": (th.content or "").strip(),
            "quote": (th.quote or "").strip(),
        }
        if line["content"]:
            thoughts.append(line)
    # Keep the meatiest thoughts when there are too many.
    if len(thoughts) > 200:
        thoughts = sorted(thoughts, key=lambda x: len(x["content"]), reverse=True)[:200]

    highlights = []
    for hl, title, author in h_rows:
        txt = (hl.mark_text or "").strip()
        if not txt:
            continue
        highlights.append(
            {
                "date": _fmt_date(hl.create_time),
                "book": title or "未知书名",
                "chapter": hl.chapter_title or "",
                "content": txt,
            }
        )
    # Cap highlights to keep the prompt bounded; prefer the longest (richest) ones.
    if len(highlights) > 150:
        highlights = sorted(highlights, key=lambda x: len(x["content"]), reverse=True)[:150]

    books = {x["book"] for x in thoughts} | {x["book"] for x in highlights}
    return {
        "thoughts": thoughts,
        "highlights": highlights,
        "books": len(books),
    }


def _build_prompt(period_type: str, start: date, end: date, data: dict) -> str:
    blocks = [_USER_INSTRUCTION.format(start=start.isoformat(), end=(end - timedelta(days=1)).isoformat())]

    blocks.append("\n===== 想法（按时间）=====")
    if data["thoughts"]:
        for t in data["thoughts"]:
            chap = f"[{t['chapter']}] " if t["chapter"] else ""
            line = f"{t['date']} 《{t['book']}》{chap}想法：{t['content']}"
            if t["quote"]:
                line += f"\n    划线原文：{t['quote']}"
            blocks.append(line)
    else:
        blocks.append("（该周期无想法记录）")

    blocks.append("\n===== 划线（精选）=====")
    if data["highlights"]:
        for h in data["highlights"]:
            chap = f"[{h['chapter']}] " if h["chapter"] else ""
            blocks.append(f"{h['date']} 《{h['book']}》{chap}{h['content']}")
    else:
        blocks.append("（该周期无划线记录）")

    return "\n".join(blocks)


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
async def generate_report(period_type: str, key: str, db: Session) -> dict:
    if period_type not in PERIOD_TYPES:
        raise ValueError(f"不支持的周期类型: {period_type}（可选：{', '.join(PERIOD_TYPES)}）")
    start, end = _parse_key(period_type, key)
    data = _gather(db, start, end)
    if not data["thoughts"] and not data["highlights"]:
        raise RuntimeError("该周期没有划线或想法数据，无法生成报告。")

    prompt = _build_prompt(period_type, start, end, data)
    logger.info("Generating %s %s (%d thoughts, %d highlights)…",
                period_type, key, len(data["thoughts"]), len(data["highlights"]))
    content = await chat_completion(
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        temperature=0.7,
        max_tokens=settings.llm_report_max_tokens,
        timeout=settings.llm_report_timeout_seconds,
        require_complete_tail=True,
    )

    stats = {
        "thoughts": len(data["thoughts"]),
        "highlights": len(data["highlights"]),
        "books": data["books"],
    }
    p_start, p_end = start.isoformat(), end.isoformat()
    existing = db.execute(
        select(Report).where(
            and_(Report.report_type == period_type, Report.period_start == p_start, Report.period_end == p_end)
        )
    ).scalar_one_or_none()

    if existing:
        existing.content = content
        existing.stats_json = json.dumps(stats, ensure_ascii=False)
        existing.model_used = settings.llm_model
        existing.created_at = int(time.time())
        rep = existing
    else:
        rep = Report(
            report_type=period_type,
            period_start=p_start,
            period_end=p_end,
            content=content,
            stats_json=json.dumps(stats, ensure_ascii=False),
            model_used=settings.llm_model,
        )
        db.add(rep)
    db.commit()
    db.refresh(rep)

    return {
        "type": period_type,
        "key": key,
        "content": content,
        "stats": stats,
        "created_at": rep.created_at,
        "model": settings.llm_model,
    }


def get_cached_report(period_type: str, key: str, db: Session) -> Report | None:
    start, end = _parse_key(period_type, key)
    return db.execute(
        select(Report).where(
            and_(
                Report.report_type == period_type,
                Report.period_start == start.isoformat(),
                Report.period_end == end.isoformat(),
            )
        )
    ).scalar_one_or_none()


def _data_bounds(db: Session) -> tuple[date | None, date | None]:
    tmin = db.scalar(select(func.min(Thought.create_time)))
    tmax = db.scalar(select(func.max(Thought.create_time)))
    hmin = db.scalar(select(func.min(Highlight.create_time)))
    hmax = db.scalar(select(func.max(Highlight.create_time)))
    vals = [v for v in (tmin, tmax, hmin, hmax) if v]
    if not vals:
        return None, None
    return datetime.fromtimestamp(min(vals) / 1000).date(), datetime.fromtimestamp(max(vals) / 1000).date()


def list_periods(period_type: str, db: Session) -> list[dict]:
    if period_type not in PERIOD_TYPES:
        raise ValueError(f"不支持的周期类型: {period_type}")
    lo, hi = _data_bounds(db)
    if not lo:
        return []

    periods: list[dict] = []
    if period_type == "year":
        for y in range(lo.year, hi.year + 1):
            periods.append({"key": str(y), "label": f"{y} 年"})
    elif period_type == "quarter":
        yq = set()
        d = lo
        while d <= hi:
            q = (d.month - 1) // 3 + 1
            yq.add((d.year, q))
            # step by 3 months, rolling the year over correctly for any month
            nm = d.month + 3
            d = date(d.year + (nm - 1) // 12, (nm - 1) % 12 + 1, 1)
        for y, q in sorted(yq):
            periods.append({"key": f"{y}-Q{q}", "label": f"{y} 年 Q{q}"})
    elif period_type == "month":
        ym = set()
        d = lo
        while d <= hi:
            ym.add((d.year, d.month))
            nm = d.month + 1
            d = date(d.year + (nm - 1) // 12, (nm - 1) % 12 + 1, 1)
        for y, m in sorted(ym):
            periods.append({"key": f"{y}-{m:02d}", "label": f"{y} 年 {m} 月"})
    else:  # week
        # Snap to Monday, step weekly.
        d = lo - timedelta(days=lo.weekday())
        seen = set()
        while d <= hi:
            iso = d.isocalendar()
            k = f"{iso[0]}-W{iso[1]:02d}"
            if k not in seen:
                seen.add(k)
                periods.append({"key": k, "label": f"{iso[0]} 年第 {iso[1]} 周"})
            d += timedelta(days=7)

    # newest first, capped for sane dropdowns
    periods.reverse()
    cap = {"week": 60, "month": 48, "quarter": 24, "year": 40}[period_type]
    return periods[:cap]


# --------------------------------------------------------------------------- #
# Single-book review
# --------------------------------------------------------------------------- #
async def generate_book_review(book_id: str, db: Session) -> dict:
    """Generate a five-part reading review for a single book, cached in ``reports``."""
    book = db.execute(select(Book).where(Book.book_id == book_id)).scalar_one_or_none()
    if not book:
        raise RuntimeError("未找到该书（book_id 不存在或尚未同步）。")
    # 单本书复盘仅面向「已读完」的书（网关 finishReading=1）。书架里大量书只是「在读/
    # 未读」，不适合做完整复盘，避免产出空泛内容。
    if not book.finished:
        raise RuntimeError(
            "单本书复盘仅支持「已读完」的书（微信读书里标记过「读完」）。"
            "《%s》当前未标记为读完，暂不可生成复盘。" % (book.title or "未知书名")
        )

    h_rows = (
        db.execute(
            select(Highlight, Book.title, Book.author)
            .join(Book, Book.book_id == Highlight.book_id)
            .where(Highlight.book_id == book_id)
            .order_by(Highlight.create_time)
        )
        .all()
    )
    t_rows = (
        db.execute(
            select(Thought, Book.title, Book.author)
            .join(Book, Book.book_id == Thought.book_id)
            .where(Thought.book_id == book_id)
            .order_by(Thought.create_time)
        )
        .all()
    )

    highlights = []
    for hl, title, author in h_rows:
        txt = (hl.mark_text or "").strip()
        if not txt:
            continue
        highlights.append({"chapter": hl.chapter_title or "", "content": txt})
    thoughts = []
    for th, title, author in t_rows:
        content = (th.content or "").strip()
        if not content:
            continue
        thoughts.append(
            {"chapter": th.chapter_title or "", "content": content, "quote": (th.quote or "").strip()}
        )

    if not highlights and not thoughts:
        raise RuntimeError("这本书还没有划线或想法记录，无法生成复盘。")

    # Cap to keep the prompt bounded; prefer the richest (longest) ones.
    if len(highlights) > 150:
        highlights = sorted(highlights, key=lambda x: len(x["content"]), reverse=True)[:150]
    if len(thoughts) > 200:
        thoughts = sorted(thoughts, key=lambda x: len(x["content"]), reverse=True)[:200]

    prompt = _build_book_prompt(book.title or "未知书名", book.author or "未知作者", thoughts, highlights)
    logger.info("Generating book review %s/%s (%d thoughts, %d highlights)…",
                book_id, book.title, len(thoughts), len(highlights))
    content = await chat_completion(
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        temperature=0.7,
        max_tokens=settings.llm_report_max_tokens,
        timeout=settings.llm_report_timeout_seconds,
        require_complete_tail=True,
    )

    stats = {
        "thoughts": len(thoughts),
        "highlights": len(highlights),
        "books": 1,
        "title": book.title,
        "author": book.author,
    }
    existing = db.execute(
        select(Report).where(
            and_(
                Report.report_type == "book",
                Report.period_start == book_id,
                Report.period_end == book_id,
            )
        )
    ).scalar_one_or_none()

    if existing:
        existing.content = content
        existing.stats_json = json.dumps(stats, ensure_ascii=False)
        existing.model_used = settings.llm_model
        existing.created_at = int(time.time())
        rep = existing
    else:
        rep = Report(
            report_type="book",
            period_start=book_id,
            period_end=book_id,
            content=content,
            stats_json=json.dumps(stats, ensure_ascii=False),
            model_used=settings.llm_model,
        )
        db.add(rep)
    db.commit()
    db.refresh(rep)

    return {
        "book_id": book_id,
        "content": content,
        "stats": stats,
        "created_at": rep.created_at,
        "model": settings.llm_model,
    }


def _build_book_prompt(title: str, author: str, thoughts: list, highlights: list) -> str:
    blocks = [_BOOK_REVIEW_INSTRUCTION.format(title=title, author=author)]

    blocks.append("\n===== 想法（按时间）=====")
    if thoughts:
        for t in thoughts:
            chap = f"[{t['chapter']}] " if t["chapter"] else ""
            line = f"{chap}想法：{t['content']}"
            if t["quote"]:
                line += f"\n    划线原文：{t['quote']}"
            blocks.append(line)
    else:
        blocks.append("（本书无想法记录）")

    blocks.append("\n===== 划线（精选）=====")
    if highlights:
        for h in highlights:
            chap = f"[{h['chapter']}] " if h["chapter"] else ""
            blocks.append(f"{chap}{h['content']}")
    else:
        blocks.append("（本书无划线记录）")

    return "\n".join(blocks)


def get_cached_book_review(book_id: str, db: Session) -> Report | None:
    return db.execute(
        select(Report).where(
            and_(
                Report.report_type == "book",
                Report.period_start == book_id,
                Report.period_end == book_id,
            )
        )
    ).scalar_one_or_none()


def list_finished_reviewable_books(db: Session) -> list[dict]:
    """Finished books (gateway finishReading=1) that have at least one highlight or
    thought. Powers the single-book review search box and the batch generator.

    Returns books with ``has_review`` flag so the UI can show what's already done
    and the batch job can skip cached ones.
    """
    books = db.execute(select(Book).where(Book.finished == True)).scalars().all()  # noqa: E712
    hl_rows = db.execute(
        select(Highlight.book_id, func.count(Highlight.id)).group_by(Highlight.book_id)
    ).all()
    th_rows = db.execute(
        select(Thought.book_id, func.count(Thought.id)).group_by(Thought.book_id)
    ).all()
    hl_counts = {r[0]: r[1] for r in hl_rows}
    th_counts = {r[0]: r[1] for r in th_rows}

    out = []
    for b in books:
        n_hl = hl_counts.get(b.book_id, 0)
        n_th = th_counts.get(b.book_id, 0)
        if n_hl + n_th == 0:
            continue  # nothing to review
        cached = db.execute(
            select(Report).where(
                and_(
                    Report.report_type == "book",
                    Report.period_start == b.book_id,
                    Report.period_end == b.book_id,
                )
            )
        ).scalar_one_or_none()
        out.append(
            {
                "book_id": b.book_id,
                "title": b.title,
                "author": b.author,
                "highlights": n_hl,
                "thoughts": n_th,
                "has_review": cached is not None,
                "review_created_at": cached.created_at if cached else None,
            }
        )
    # Not-yet-reviewed first, then by note volume (richest books on top).
    out.sort(key=lambda x: (x["has_review"], -(x["highlights"] + x["thoughts"])))
    return out
