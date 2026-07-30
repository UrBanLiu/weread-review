"""LLM integration — calls the configured chat-completions endpoint (DeepSeek)."""
from __future__ import annotations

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
) -> str:
    """Call the configured LLM and return the assistant message content.

    Raises RuntimeError with a friendly Chinese message on misconfiguration,
    network errors, or unexpected response shapes.
    """
    if not settings.llm_api_key:
        raise RuntimeError("未配置 LLM API Key（请在 backend/.env 设置 llm_api_key）")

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

    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(_endpoint(), json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise RuntimeError(f"调用大模型失败（网络错误）：{exc}") from exc

    if resp.status_code != 200:
        snippet = resp.text[:400]
        raise RuntimeError(f"调用大模型失败（HTTP {resp.status_code}）：{snippet}")

    try:
        data = resp.json()
        content = data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise RuntimeError(f"大模型返回格式异常：{resp.text[:300]}") from exc

    content = content.strip()
    if not content:
        raise RuntimeError("模型未返回正文内容（可能被推理过程占满），请重试或调大 max_tokens。")
    return content
