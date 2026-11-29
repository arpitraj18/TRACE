"""Shared request helpers."""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import Query
from sqlalchemy.orm import Session

from app.core.errors import TraceError
from app.core.timeutils import ensure_utc
from app.services.telemetry_service import window_bounds


class Pagination:
    def __init__(self, page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=500)):
        self.page, self.page_size = page, page_size


def resolve_range(session: Session, start: datetime | None, end: datetime | None,
                  minutes: int) -> tuple[datetime, datetime]:
    """Explicit start/end win; otherwise the last `minutes` of data (anchored at the latest sample)."""
    if start and end:
        start, end = ensure_utc(start), ensure_utc(end)
        if end <= start:
            raise TraceError("end must be after start")
        return start, end
    s, e = window_bounds(session, minutes)
    if end:
        e = ensure_utc(end)
        s = e - timedelta(minutes=minutes)
    if start:
        s = ensure_utc(start)
    return s, e
