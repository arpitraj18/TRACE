"""Lightweight background jobs.

Two interchangeable backends (choose with JOB_BACKEND):
* "redis":  the API pushes a job onto a Redis list; a separate worker process
            (`python -m app.worker`) pops and runs it. Job status/logs live in Redis,
            so any API process can report progress.
* "inline": the job runs in a background thread of the API process and its status
            lives in memory. Handy for tests and running without Redis.

A job is a plain function `fn(ctx: JobContext, params: dict) -> dict`. The context
records steps and log lines, which the Fault Simulator page streams like a CI log.
"""
from __future__ import annotations

import json
import logging
import threading
import traceback
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from app.core.config import get_settings
from app.core.errors import NotFoundError, TraceError
from app.core.timeutils import utcnow

logger = logging.getLogger(__name__)
QUEUE_KEY = "trace:jobs:queue"
RECENT_KEY = "trace:jobs:recent"
JobFn = Callable[["JobContext", dict[str, Any]], dict[str, Any]]
_REGISTRY: dict[str, JobFn] = {}


def register(kind: str) -> Callable[[JobFn], JobFn]:
    def deco(fn: JobFn) -> JobFn:
        _REGISTRY[kind] = fn
        return fn
    return deco


class JobStore:
    def save(self, job: dict[str, Any]) -> None: ...
    def get(self, job_id: str) -> dict[str, Any] | None: ...
    def recent(self, limit: int) -> list[dict[str, Any]]: ...


class MemoryStore(JobStore):
    def __init__(self) -> None:
        self._jobs: dict[str, dict[str, Any]] = {}
        self._order: list[str] = []
        self._lock = threading.Lock()

    def save(self, job: dict[str, Any]) -> None:
        with self._lock:
            if job["id"] not in self._jobs:
                self._order.insert(0, job["id"])
                del self._order[100:]
            self._jobs[job["id"]] = json.loads(json.dumps(job, default=str))

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._jobs.get(job_id)

    def recent(self, limit: int) -> list[dict[str, Any]]:
        with self._lock:
            return [self._jobs[i] for i in self._order[:limit] if i in self._jobs]


class RedisStore(JobStore):
    def __init__(self, url: str) -> None:
        import redis

        # socket_timeout must exceed the worker's 5 s BLPOP wait, or idle waits look like errors.
        self.r = redis.Redis.from_url(url, decode_responses=True, socket_timeout=30, socket_connect_timeout=5)

    def save(self, job: dict[str, Any]) -> None:
        key = f"trace:job:{job['id']}"
        is_new = not self.r.exists(key)
        self.r.set(key, json.dumps(job, default=str), ex=7 * 24 * 3600)
        if is_new:
            self.r.lpush(RECENT_KEY, job["id"])
            self.r.ltrim(RECENT_KEY, 0, 99)

    def get(self, job_id: str) -> dict[str, Any] | None:
        raw = self.r.get(f"trace:job:{job_id}")
        return json.loads(raw) if raw else None

    def recent(self, limit: int) -> list[dict[str, Any]]:
        ids = self.r.lrange(RECENT_KEY, 0, limit - 1)
        return [j for j in (self.get(i) for i in ids) if j]


class JobContext:
    def __init__(self, job: dict[str, Any], store: JobStore):
        self.job, self.store = job, store

    def log(self, message: str, level: str = "info") -> None:
        self.job["logs"].append({"timestamp": utcnow().isoformat(), "level": level, "message": message})
        self._save()

    @contextmanager
    def step(self, name: str) -> Iterator[None]:
        entry = {"name": name, "status": "running", "started_at": utcnow().isoformat(), "finished_at": None}
        self.job["steps"].append(entry)
        self._save()
        try:
            yield
            entry["status"] = "succeeded"
        except Exception:
            entry["status"] = "failed"
            raise
        finally:
            entry["finished_at"] = utcnow().isoformat()
            self._save()

    def _save(self) -> None:
        self.job["updated_at"] = utcnow().isoformat()
        self.store.save(self.job)


_store: JobStore | None = None


def get_store() -> JobStore:
    global _store
    if _store is None:
        s = get_settings()
        _store = RedisStore(s.redis_url) if s.job_backend == "redis" else MemoryStore()
    return _store


def set_store(store: JobStore | None) -> None:
    global _store
    _store = store


def execute(job: dict[str, Any], store: JobStore) -> dict[str, Any]:
    """Run a job to completion (used by both the inline thread and the Redis worker)."""
    import app.services.simulation_service  # noqa: F401  (registers job kinds)

    ctx = JobContext(job, store)
    job["status"] = "running"
    ctx.log(f"Job {job['id']} started ({job['kind']})")
    try:
        fn = _REGISTRY[job["kind"]]
        job["result"] = fn(ctx, job["params"])
        job["status"] = "succeeded"
        ctx.log("Job finished successfully")
    except Exception as exc:  # report every failure to the UI
        logger.exception("Job %s failed", job["id"])
        job["status"] = "failed"
        job["error"] = str(exc)
        ctx.log(f"Job failed: {exc}", level="error")
        ctx.log(traceback.format_exc(limit=3), level="debug")
    return job


def submit(kind: str, params: dict[str, Any]) -> dict[str, Any]:
    import app.services.simulation_service  # noqa: F401

    if kind not in _REGISTRY:
        raise TraceError(f"Unknown job kind '{kind}'")
    now = utcnow().isoformat()
    job = {"id": uuid.uuid4().hex[:12], "kind": kind, "status": "queued", "params": params, "steps": [],
           "logs": [], "result": None, "error": None, "created_at": now, "updated_at": now,
           "backend": get_settings().job_backend}
    store = get_store()
    store.save(job)
    if get_settings().job_backend == "redis":
        assert isinstance(store, RedisStore)
        store.r.rpush(QUEUE_KEY, job["id"])
    else:
        threading.Thread(target=execute, args=(job, store), daemon=True, name=f"job-{job['id']}").start()
    return job


def get_job(job_id: str) -> dict[str, Any]:
    job = get_store().get(job_id)
    if job is None:
        raise NotFoundError(f"Job {job_id} not found")
    return job


def recent_jobs(limit: int = 20) -> list[dict[str, Any]]:
    return get_store().recent(limit)
