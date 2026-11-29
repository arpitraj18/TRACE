"""Idempotent database initialisation.

Strategy (deliberately simple for a single-developer project):
1. `CREATE EXTENSION IF NOT EXISTS vector` on PostgreSQL.
2. `Base.metadata.create_all()` creates any missing tables (never drops data).
3. PostgreSQL-only indexes that SQLAlchemy cannot express portably (HNSW vector
   index and a GIN full-text index) are created with `IF NOT EXISTS`.

Running it twice is safe. Schema *changes* to existing tables are not migrated
automatically; see docs/database_schema.md ("Migrations") for the Alembic upgrade path.
"""
from __future__ import annotations

import logging

from sqlalchemy import text
from sqlalchemy.engine import Engine

import app.models  # noqa: F401  (registers tables)
from app.core.config import get_settings
from app.database.session import Base, get_engine

logger = logging.getLogger(__name__)

POSTGRES_INDEXES = [
    # Approximate-nearest-neighbour index for cosine similarity search.
    "CREATE INDEX IF NOT EXISTS ix_chunks_embedding_hnsw ON document_chunks "
    "USING hnsw (embedding vector_cosine_ops)",
    # Full-text (keyword) search index.
    "CREATE INDEX IF NOT EXISTS ix_chunks_content_fts ON document_chunks "
    "USING gin (to_tsvector('english', heading || ' ' || content))",
]


def init_db(engine: Engine | None = None) -> None:
    engine = engine or get_engine()
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(engine)
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            for ddl in POSTGRES_INDEXES:
                conn.execute(text(ddl))
            _check_embedding_dimension(conn)
    logger.info("Database initialised (%s)", engine.dialect.name)


def _check_embedding_dimension(conn) -> None:
    """Fail loudly if EMBEDDING_DIM no longer matches the existing vector column."""
    row = conn.execute(
        text(
            "SELECT format_type(a.atttypid, a.atttypmod) FROM pg_attribute a "
            "JOIN pg_class c ON a.attrelid = c.oid WHERE c.relname = 'document_chunks' "
            "AND a.attname = 'embedding'"
        )
    ).scalar()
    expected = f"vector({get_settings().embedding_dim})"
    if row and row != expected:
        raise RuntimeError(
            f"document_chunks.embedding is {row} but EMBEDDING_DIM expects {expected}. "
            "Run `python scripts/seed_database.py --reset-knowledge` to rebuild the knowledge base."
        )


if __name__ == "__main__":
    from app.core.logging import configure_logging

    configure_logging()
    init_db()
