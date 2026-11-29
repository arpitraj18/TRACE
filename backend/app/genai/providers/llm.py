"""Hosted LLM clients (Anthropic and any OpenAI-compatible API), called with plain HTTP.

We use `httpx` directly rather than vendor SDKs so every request is visible and
easy to explain: one POST with a JSON body, one JSON response.

When LLM_PROVIDER=mock or no API key is set, `get_llm()` returns None and the
callers fall back to clearly labelled template output.
"""
from __future__ import annotations

import logging
import time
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

        # Temporary errors worth retrying: 429 = rate limit, 503 = model overloaded.
    RETRY_STATUS = {429, 503}
    RETRY_DELAYS = (2, 5, 10)  # seconds to wait before each retry

    def complete(self, system: str, messages: list[dict[str, str]], max_tokens: int | None = None) -> str:
        for attempt in range(len(self.RETRY_DELAYS) + 1):
            try:
                if self.provider == "anthropic":
                    return self._anthropic(system, messages, max_tokens or self.max_tokens)
                return self._openai(system, messages, max_tokens or self.max_tokens)
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if status in self.RETRY_STATUS and attempt < len(self.RETRY_DELAYS):
                    wait = self.RETRY_DELAYS[attempt]
                    logger.warning("%s API returned %s; retrying in %ss", self.provider, status, wait)
                    time.sleep(wait)
                    continue
                body = exc.response.text[:400]
                raise ExternalServiceError(f"{self.provider} API returned {status}: {body}") from exc
            except httpx.HTTPError as exc:
                raise ExternalServiceError(f"Could not reach the {self.provider} API: {exc}") from exc
        raise ExternalServiceError(f"{self.provider} API did not succeed after retries")
    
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
