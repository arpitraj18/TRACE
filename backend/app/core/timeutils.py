"""Small helpers so that every timestamp in TRACE is timezone-aware UTC."""
from __future__ import annotations

from datetime import datetime, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def floor_to_step(value: datetime, step_seconds: int) -> datetime:
    value = ensure_utc(value)
    epoch = int(value.timestamp())
    return datetime.fromtimestamp(epoch - epoch % step_seconds, tz=timezone.utc)
