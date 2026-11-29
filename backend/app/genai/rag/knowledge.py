"""Knowledge base ingestion: markdown runbooks/postmortems -> chunks -> embeddings -> PostgreSQL."""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.genai.embeddings.providers import get_embedder
from app.genai.rag.chunking import chunk_markdown, parse_front_matter
from app.models import DocumentChunk, Incident, Runbook

logger = logging.getLogger(__name__)


def _embedding_text(title: str, heading: str, content: str) -> str:
    # Including the title and heading gives each chunk context ("which runbook am I from?").
    return f"{title}\n{heading}\n{content}"


def upsert_document(session: Session, slug: str, title: str, doc_type: str, content: str,
                    services: list[str], source_path: str = "", force: bool = False) -> tuple[Runbook, bool]:
    """Insert or update one document and (re)build its chunks. Returns (runbook, changed)."""
    s = get_settings()
    embedder = get_embedder()
    digest = hashlib.sha256(content.encode()).hexdigest()
    doc = session.scalar(select(Runbook).where(Runbook.slug == slug))
    if doc and not force and doc.content_hash == digest and doc.embedding_provider == embedder.name:
        return doc, False
    if doc is None:
        doc = Runbook(slug=slug, title=title, doc_type=doc_type, content=content, content_hash=digest)
        session.add(doc)
    doc.title, doc.doc_type, doc.content, doc.content_hash = title, doc_type, content, digest
    doc.services, doc.source_path, doc.embedding_provider = services, source_path, embedder.name
    session.flush()
    session.execute(delete(DocumentChunk).where(DocumentChunk.runbook_id == doc.id))
    chunks = chunk_markdown(content, s.chunk_size, s.chunk_overlap)
    vectors = embedder.embed([_embedding_text(title, c.heading, c.content) for c in chunks])
    for c, vec in zip(chunks, vectors):
        session.add(DocumentChunk(runbook_id=doc.id, chunk_index=c.index, heading=c.heading, content=c.content,
                                  chunk_metadata={"doc_type": doc_type, "services": services, "chars": len(c.content)},
                                  embedding=vec))
    session.flush()
    session.expire(doc, ["chunks"])
    return doc, True


def ingest_directory(session: Session, directory: Path | None = None, force: bool = False) -> dict:
    directory = directory or get_settings().runbooks_dir
    if not directory.exists():
        raise FileNotFoundError(f"Runbook directory not found: {directory}")
    stats = {"documents": 0, "changed": 0, "chunks": 0}
    for path in sorted(directory.rglob("*.md")):
        meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
        slug = path.relative_to(directory).with_suffix("").as_posix().replace("/", "-")
        title = meta.get("title") or path.stem.replace("-", " ").title()
        services = [x.strip() for x in meta.get("services", "").split(",") if x.strip()]
        doc, changed = upsert_document(session, slug, title, meta.get("type", "runbook"), body, services,
                                       source_path=path.relative_to(directory.parents[1]).as_posix(), force=force)
        stats["documents"] += 1
        stats["changed"] += int(changed)
        stats["chunks"] += len(doc.chunks)
    logger.info("Knowledge ingestion: %s", stats)
    return stats


def index_resolved_incident(session: Session, inc: Incident) -> Runbook:
    """Store a resolved TRACE incident as a searchable 'historical incident' document."""
    from app.services.incident_service import latest_report

    top = inc.predictions[0] if inc.predictions else None
    report = latest_report(session, inc.id)
    lines = [
        f"# {inc.number}: {inc.title}", "",
        "Historical incident recorded by TRACE from simulated telemetry.", "",
        "## Overview",
        f"Severity {inc.severity}. Window {inc.start_time:%Y-%m-%d %H:%M} to {inc.end_time:%H:%M} UTC. "
        f"Services involved: {', '.join(s.service.name for s in inc.services)}.", "",
        f"{inc.summary}", "",
        "## Root cause analysis",
        (f"The {top.model_name} model ranked {top.service.name} first (ranking score {top.score:.3f}). "
         f"{top.explanation}") if top else "No root-cause ranking was recorded.",
    ]
    if report:
        lines += ["", "## Investigation summary", str(report.report.get("summary", ""))]
        steps = [s.get("text", "") for s in report.report.get("recommended_steps", [])][:5]
        if steps:
            lines += ["", "## Recommended steps at the time"] + [f"- {x}" for x in steps]
    doc, _ = upsert_document(
        session, f"incident-{inc.id}", f"{inc.number}: {inc.title}", "incident", "\n".join(lines),
        [s.service.name for s in inc.services], source_path="trace-database", force=True,
    )
    return doc
