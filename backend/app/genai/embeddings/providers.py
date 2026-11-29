"""Embedding providers.

An *embedding* turns text into a list of numbers (a vector) such that texts with
similar meaning get vectors that point in similar directions. "Database pool
exhausted" and "no free DB connections" share few words but end up close
together with a real embedding model. We measure closeness with cosine
similarity (1 = same direction, 0 = unrelated).

* `OpenAICompatibleEmbedder` calls a hosted embedding API (OpenAI by default;
  any service exposing the same `/embeddings` endpoint works).
* `HashingEmbedder` is the MOCK used when no key is configured. It hashes words
  and word pairs into a fixed-size vector. It is deterministic and free, but it is
  LEXICAL, not semantic: it only matches shared words. TRACE labels it clearly.
"""
from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass

import httpx

from app.core.config import get_settings
from app.core.errors import ExternalServiceError

STOPWORDS = set("""a an and are as at be by for from has have in is it its of on or that the this to was
were will with what which who why how when where does do did can could should would i you we they""".split())


def tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOPWORDS and len(t) > 1]


@dataclass
class HashingEmbedder:
    dim: int
    name: str = "mock-hashing"
    is_mock: bool = True

    def _vector(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        tokens = tokenize(text)
        features = [(t, 1.0) for t in tokens] + [(f"{a}_{b}", 0.5) for a, b in zip(tokens, tokens[1:])]
        for feat, weight in features:
            h = int.from_bytes(hashlib.blake2b(feat.encode(), digest_size=8).digest(), "big")
            vec[h % self.dim] += weight if (h >> 63) & 1 else -weight
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._vector(t) for t in texts]


@dataclass
class OpenAICompatibleEmbedder:
    model: str
    api_key: str
    base_url: str
    dim: int
    name: str = "openai-compatible"
    is_mock: bool = False

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 64):
            batch = texts[i: i + 64]
            body: dict = {"model": self.model, "input": batch}
            if self.model.startswith(("text-embedding-3", "gemini-embedding")):
                body["dimensions"] = self.dim  # these models can shorten vectors to the column size
            try:
                resp = httpx.post(f"{self.base_url.rstrip('/')}/embeddings",
                                  headers={"Authorization": f"Bearer {self.api_key}"}, json=body, timeout=60)
                resp.raise_for_status()
            except httpx.HTTPStatusError as exc:
                raise ExternalServiceError(
                    f"Embedding API returned {exc.response.status_code}: {exc.response.text[:300]}") from exc
            except httpx.HTTPError as exc:
                raise ExternalServiceError(f"Could not reach the embedding API: {exc}") from exc
                        # Some providers (e.g. Gemini) omit "index"; they return results in request order,
            # and Python's sort is stable, so missing indexes keep that order.
            data = sorted(resp.json()["data"], key=lambda d: d.get("index", 0))
            for item in data:
                if len(item["embedding"]) != self.dim:
                    raise ExternalServiceError(
                        f"Embedding model returned {len(item['embedding'])} dimensions but EMBEDDING_DIM="
                        f"{self.dim}. Set EMBEDDING_DIM to match and rebuild the knowledge base.")
                out.append(item["embedding"])
        return out


def get_embedder() -> HashingEmbedder | OpenAICompatibleEmbedder:
    s = get_settings()
    if s.embeddings_are_mock:
        return HashingEmbedder(dim=s.embedding_dim)
    return OpenAICompatibleEmbedder(model=s.embedding_model, api_key=s.embedding_api_key,
                                    base_url=s.embedding_base_url, dim=s.embedding_dim,
                                    name=f"openai-compatible:{s.embedding_model}")


def embedding_status() -> dict:
    e = get_embedder()
    return {"mode": "mock" if e.is_mock else "api", "provider": e.name, "dimensions": e.dim}
