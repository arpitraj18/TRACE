"""Hybrid retrieval = semantic (vector) search + keyword (full-text) search.

* Vector search finds chunks whose MEANING is close to the query (cosine
  similarity between embeddings), even if they use different words.
* Keyword search finds chunks containing the query's exact WORDS (good for
  specific terms such as "pool", "OOMKilled", "payment-service").

Each method returns a ranked list. We merge them with Reciprocal Rank Fusion:

    rrf_score(chunk) = sum over lists of 1 / (60 + rank_in_that_list)

A chunk ranked highly by both methods wins. RRF only uses ranks, so we never
have to compare a cosine similarity with a full-text score directly.

PostgreSQL: vector search uses pgvector's `<=>` (cosine distance) operator with
an HNSW index; keyword search uses `to_tsvector`/`to_tsquery` with a GIN index.
SQLite (tests only): the same logic runs in Python.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field

import numpy as np
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.database.session import is_postgres
from app.genai.embeddings.providers import get_embedder, tokenize
from app.models import DocumentChunk, Runbook

RRF_K = 60


@dataclass
class RetrievedChunk:
    chunk_id: int
    slug: str
    title: str
    doc_type: str
    heading: str
    content: str
    vector_rank: int | None = None
    keyword_rank: int | None = None
    vector_score: float | None = None
    keyword_score: float | None = None
    rrf_score: float = 0.0
    ref: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def chunk_ref(self) -> str:
        return f"{self.slug}#{self.extra.get('chunk_index', 0)}"


def _ts_query(query: str) -> str:
    terms = sorted({t for t in tokenize(query) if len(t) >= 3 and t.isalnum()})
    return " | ".join(terms[:30])


def _postgres_candidates(session: Session, query: str, qvec: list[float], doc_types: list[str] | None, n: int):
    type_filter = "AND r.doc_type = ANY(:types)" if doc_types else ""
    params = {"q": "[" + ",".join(f"{v:.6f}" for v in qvec) + "]", "n": n, "types": doc_types or []}
    vec = session.execute(text(
        f"SELECT c.id, 1 - (c.embedding <=> CAST(:q AS vector)) AS sim FROM document_chunks c "
        f"JOIN runbooks r ON r.id = c.runbook_id WHERE true {type_filter} "
        f"ORDER BY c.embedding <=> CAST(:q AS vector) LIMIT :n"), params).all()
    kw: list = []
    tsq = _ts_query(query)
    if tsq:
        kw = session.execute(text(
            f"SELECT c.id, ts_rank_cd(to_tsvector('english', c.heading || ' ' || c.content), "
            f"to_tsquery('english', :tsq)) AS rank FROM document_chunks c JOIN runbooks r ON r.id = c.runbook_id "
            f"WHERE to_tsvector('english', c.heading || ' ' || c.content) @@ to_tsquery('english', :tsq) "
            f"{type_filter} ORDER BY rank DESC LIMIT :n"), {**params, "tsq": tsq}).all()
    return [(r[0], float(r[1])) for r in vec], [(r[0], float(r[1])) for r in kw]


def _python_candidates(session: Session, query: str, qvec: list[float], doc_types: list[str] | None, n: int):
    stmt = select(DocumentChunk.id, DocumentChunk.embedding, DocumentChunk.heading, DocumentChunk.content) \
        .join(Runbook, Runbook.id == DocumentChunk.runbook_id)
    if doc_types:
        stmt = stmt.where(Runbook.doc_type.in_(doc_types))
    rows = session.execute(stmt).all()
    if not rows:
        return [], []
    q = np.asarray(qvec)
    mat = np.asarray([r[1] for r in rows])
    sims = mat @ q / (np.linalg.norm(mat, axis=1) * (np.linalg.norm(q) or 1.0) + 1e-12)
    vec = sorted(zip([r[0] for r in rows], sims.tolist()), key=lambda x: -x[1])[:n]
    # Keyword side: BM25, the classic ranking function behind most search engines.
    qterms = set(tokenize(query))
    docs = [tokenize(f"{r[2]} {r[3]}") for r in rows]
    avgdl = sum(len(d) for d in docs) / len(docs)
    df = Counter(t for d in docs for t in set(d))
    scored = []
    for (cid, *_), d in zip(rows, docs):
        tf = Counter(d)
        s = sum(math.log(1 + (len(docs) - df[t] + 0.5) / (df[t] + 0.5)) * tf[t] * 2.2 /
                (tf[t] + 1.2 * (0.25 + 0.75 * len(d) / avgdl)) for t in qterms if tf[t])
        if s > 0:
            scored.append((cid, s))
    kw = sorted(scored, key=lambda x: -x[1])[:n]
    return vec, kw


def hybrid_search(session: Session, query: str, k: int = 6, doc_types: list[str] | None = None,
                  candidates: int = 20, max_per_doc: int = 2) -> list[RetrievedChunk]:
    qvec = get_embedder().embed([query])[0]
    finder = _postgres_candidates if is_postgres(session) else _python_candidates
    vec, kw = finder(session, query, qvec, doc_types, candidates)
    fused: dict[int, dict] = {}
    for rank, (cid, score) in enumerate(vec, start=1):
        fused.setdefault(cid, {})["v"] = (rank, score)
    for rank, (cid, score) in enumerate(kw, start=1):
        fused.setdefault(cid, {})["k"] = (rank, score)
    if not fused:
        return []
    rows = {c.id: c for c in session.scalars(
        select(DocumentChunk).where(DocumentChunk.id.in_(list(fused))).join(Runbook))}
    results = []
    for cid, parts in fused.items():
        c = rows[cid]
        rrf = sum(1.0 / (RRF_K + r) for r, _ in parts.values())
        results.append(RetrievedChunk(
            chunk_id=cid, slug=c.runbook.slug, title=c.runbook.title, doc_type=c.runbook.doc_type,
            heading=c.heading, content=c.content,
            vector_rank=parts.get("v", (None, None))[0], vector_score=parts.get("v", (None, None))[1],
            keyword_rank=parts.get("k", (None, None))[0], keyword_score=parts.get("k", (None, None))[1],
            rrf_score=rrf, extra={"chunk_index": c.chunk_index, "services": c.runbook.services},
        ))
    results.sort(key=lambda r: -r.rrf_score)
    per_doc: Counter = Counter()
    final = []
    for r in results:
        if per_doc[r.slug] >= max_per_doc:
            continue
        per_doc[r.slug] += 1
        final.append(r)
        if len(final) == k:
            break
    return final
