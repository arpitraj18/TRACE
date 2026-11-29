"""Chunking, ingestion and hybrid retrieval."""
from sqlalchemy import select

from app.genai.embeddings.providers import HashingEmbedder
from app.genai.rag.chunking import chunk_markdown, parse_front_matter
from app.genai.rag.knowledge import ingest_directory
from app.genai.retrieval.hybrid import hybrid_search
from app.models import Runbook


def test_front_matter_and_heading_sections():
    meta, body = parse_front_matter('---\ntitle: "Hello"\ntype: runbook\n---\n# A\ntext a\n## B\ntext b')
    assert meta == {"title": "Hello", "type": "runbook"}
    chunks = chunk_markdown(body)
    assert [c.heading for c in chunks] == ["A", "A > B"]


def test_long_sections_are_split_with_overlap():
    words = " ".join(f"word{i}" for i in range(400))
    chunks = chunk_markdown(f"# Long\n{words}", chunk_size=300, overlap=60)
    assert len(chunks) > 3
    assert all(len(c.content) <= 300 for c in chunks)
    first_tail = chunks[0].content.split()[-1]
    assert first_tail in chunks[1].content  # overlap carries context across the boundary


def test_mock_embeddings_are_deterministic_and_normalised():
    e = HashingEmbedder(dim=64)
    a, b = e.embed(["database pool exhausted"])[0], e.embed(["database pool exhausted"])[0]
    assert a == b and abs(sum(x * x for x in a) - 1) < 1e-9


def test_hybrid_search_finds_the_relevant_runbook(session):
    hits = hybrid_search(session, "Timeout acquiring DB connection from pool exhausted", k=3, doc_types=["runbook"])
    assert hits[0].slug == "database-connection-exhaustion"
    assert hits[0].keyword_rank is not None and hits[0].vector_rank is not None
    assert all(h.doc_type == "runbook" for h in hits)


def test_doc_type_filter_and_per_document_cap(session):
    hits = hybrid_search(session, "checkout failures payment pool", k=5, doc_types=["postmortem"], max_per_doc=1)
    assert hits and all(h.doc_type == "postmortem" for h in hits)
    assert len({h.slug for h in hits}) == len(hits)


def test_reingest_is_idempotent(session):
    stats = ingest_directory(session)
    assert stats["changed"] == 0 and stats["documents"] == len(session.scalars(
        select(Runbook).where(Runbook.doc_type != "incident")).all())
