"""LLM integration — calls the configured chat-completions endpoint (DeepSeek)."""
from __future__ import annotations

import asyncio
import logging

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


def _endpoint() -> str:
    base = (settings.llm_base_url or "").rstrip("/")
    return f"{base}/chat/completions"


async def chat_completion(
    messages: list[dict],
    *,
    max_tokens: int = 4000,
    temperature: float = 0.6,
    timeout: float = 180.0,
    max_retries: int = 3,
    require_complete_tail: bool = False,
) -> str:
    """Call the configured LLM and return the assistant message content.

    Retries up to ``max_retries`` times with a small backoff. This is the
    single most effective guard against reasoning models (e.g. DeepSeek
    reasoner / v4-pro) occasionally returning an empty body because the
    token budget was consumed by the thinking trace — a simple re-post
    usually succeeds.

    ``require_complete_tail`` additionally treats *truncated* output (non-empty
    but ending mid-sentence, i.e. the last char is not a closing punctuation)
    as a failure and retries. Reasoning models can also run out of generation
    budget mid-paragraph — empty-body retries alone do not catch that.
    Raises RuntimeError (friendly Chinese) only after all retries are
    exhausted, on misconfiguration, or on persistent errors.
    """
    if not settings.llm_api_key:
        raise RuntimeError("未配置 LLM API Key（请在 backend/.env 设置 llm_api_key）")

    # Closing punctuation that indicates a natural end of the text. An output
    # ending with any other character is presumed cut off mid-sentence.
    _CLOSING_TAIL = set("。！？…\"”\'’」』）】》〉.!?")
    _CLOSING_CODE_BLOCK = ("```", "~~~")

    payload = {
        "model": settings.llm_model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    headers = {
        "Authorization": f"Bearer {settings.llm_api_key}",
        "Content-Type": "application/json",
    }

    last_err: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                try:
                    resp = await client.post(_endpoint(), json=payload, headers=headers)
                except httpx.HTTPError as exc:
                    last_err = RuntimeError(f"调用大模型失败（网络错误）：{exc}")
                    logger.warning("LLM attempt %d/%d network error: %s", attempt, max_retries, exc)
                else:
                    if resp.status_code != 200:
                        snippet = resp.text[:400]
                        last_err = RuntimeError(
                            f"调用大模型失败（HTTP {resp.status_code}）：{snippet}"
                        )
                        logger.warning(
                            "LLM attempt %d/%d HTTP %d", attempt, max_retries, resp.status_code
                        )
                    else:
                        try:
                            data = resp.json()
                            content = data["choices"][0]["message"]["content"] or ""
                        except (KeyError, IndexError, TypeError, ValueError) as exc:
                            last_err = RuntimeError(f"大模型返回格式异常：{resp.text[:300]}")
                            logger.warning("LLM attempt %d/%d bad json", attempt, max_retries)
                        else:
                            content = content.strip()
                            if not content:
                                last_err = RuntimeError(
                                    "模型未返回正文内容（可能被推理过程占满），请重试或调大 max_tokens。"
                                )
                                logger.warning(
                                    "LLM attempt %d/%d empty body", attempt, max_retries
                                )
                            elif require_complete_tail and content[-1] not in _CLOSING_TAIL \
                                    and not content.endswith(_CLOSING_CODE_BLOCK):
                                last_err = RuntimeError(
                                    "模型输出疑似被截断（结尾不完整），请重试。"
                                )
                                logger.warning(
                                    "LLM attempt %d/%d truncated tail (ends with %r)",
                                    attempt, max_retries, content[-1],
                                )
                            else:
                                return content
            if attempt < max_retries:
                await asyncio.sleep(2 * attempt)
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            logger.warning("LLM attempt %d/%d unexpected: %s", attempt, max_retries, exc)
            if attempt < max_retries:
                await asyncio.sleep(2 * attempt)

    raise last_err or RuntimeError("大模型调用失败（未知错误）")
