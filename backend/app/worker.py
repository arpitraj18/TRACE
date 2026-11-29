"""Background worker: `python -m app.worker` (used when JOB_BACKEND=redis)."""
from __future__ import annotations

import logging
import time

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.database.init_db import init_db
from app.services import jobs

logger = logging.getLogger("trace.worker")


def main() -> None:
    configure_logging(get_settings().log_level)
    settings = get_settings()
    if settings.job_backend != "redis":
        raise SystemExit("JOB_BACKEND is not 'redis'; jobs run inside the API process. Nothing to do.")
    init_db()
    store = jobs.get_store()
    assert isinstance(store, jobs.RedisStore)
    logger.info("Worker listening on %s (queue %s)", settings.redis_url, jobs.QUEUE_KEY)
    while True:
        try:
            item = store.r.blpop([jobs.QUEUE_KEY], timeout=5)
        except Exception as exc:  # Redis restarting: wait and retry
            logger.warning("Redis unavailable (%s); retrying in 3s", exc)
            time.sleep(3)
            continue
        if not item:
            continue
        job = store.get(item[1])
        if job is None:
            continue
        logger.info("Running job %s (%s)", job["id"], job["kind"])
        jobs.execute(job, store)


if __name__ == "__main__":
    main()
