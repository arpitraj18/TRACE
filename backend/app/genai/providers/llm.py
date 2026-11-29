"""Hosted LLM clients (Anthropic and any OpenAI-compatible API), called with plain HTTP.

We use `httpx` directly rather than vendor SDKs so every request is visible and
easy to explain: one POST with a JSON body, one JSON response.

When LLM_PROVIDER=mock or no API key is set, `get_llm()` returns None and the
callers fall back to clearly labelled template output.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

from app.core.config import get_settings
from app.core.errors import ExternalServiceError

logger = logging.getLogger(__name__)


@dataclass
class LLMClient:
    provider: str
    model: str
    api_key: str
    base_url: str
    timeout: float
    max_tokens: int
    temperature: float

    def complete(self, system: str, messages: list[dict[str, str]], max_tokens: int | None = None) -> str:
        try:
            if self.provider == "anthropic":
                return self._anthropic(system, messages, max_tokens or self.max_tokens)
            return self._openai(system, messages, max_tokens or self.max_tokens)
        except httpx.HTTPStatusError as exc:
            body = exc.response.text[:400]
            raise ExternalServiceError(f"{self.provider} API returned {exc.response.status_code}: {body}") from exc
        except httpx.HTTPError as exc:
            raise ExternalServiceError(f"Could not reach the {self.provider} API: {exc}") from exc

    def _anthropic(self, system: str, messages: list[dict[str, str]], max_tokens: int) -> str:
        body: dict = {"model": self.model, "max_tokens": max_tokens, "system": system, "messages": messages}
        if self.temperature >= 0:
            body["temperature"] = self.temperature
        resp = httpx.post(
            "https://api.anthropic.com/v1/messages",
            headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
            json=body, timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        return "".join(block.get("text", "") for block in data.get("content", []) if block.get("type") == "text")

    def _openai(self, system: str, messages: list[dict[str, str]], max_tokens: int) -> str:
        body: dict = {"model": self.model, "max_tokens": max_tokens,
                      "messages": [{"role": "system", "content": system}, *messages]}
        if self.temperature >= 0:
            body["temperature"] = self.temperature
        resp = httpx.post(
            f"{self.base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"}, json=body, timeout=self.timeout,
        )
        resp.raise_for_status()
        return resp.json()["choices"][0]["message"]["content"] or ""


def get_llm() -> LLMClient | None:
    s = get_settings()
    if s.llm_is_mock:
        return None
    return LLMClient(s.llm_provider, s.llm_model, s.llm_api_key, s.llm_base_url, s.llm_timeout_seconds,
                     s.llm_max_tokens, s.llm_temperature)


def llm_status() -> dict:
    s = get_settings()
    if s.llm_is_mock:
        reason = "LLM_PROVIDER is 'mock'" if s.llm_provider == "mock" else "LLM_API_KEY is empty"
        return {"mode": "mock", "provider": "mock", "model": "template", "reason": reason}
    return {"mode": "llm", "provider": s.llm_provider, "model": s.llm_model, "reason": ""}
