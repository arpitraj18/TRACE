"""Background job framework (inline and Redis backends)."""
import os

import pytest

from app.services import jobs


@jobs.register("unit-test-fail")
def _fails(ctx, params):
    with ctx.step("Explode"):
        raise RuntimeError("boom")


@jobs.register("unit-test-ok")
def _ok(ctx, params):
    with ctx.step("Add"):
        ctx.log("adding")
        return {"sum": params["a"] + params["b"]}


def make(kind, params):
    return {"id": f"t-{kind}", "kind": kind, "status": "queued", "params": params, "steps": [], "logs": [],
            "result": None, "error": None, "created_at": "", "updated_at": "", "backend": "test"}


def test_job_success_and_failure_are_recorded():
    store = jobs.MemoryStore()
    ok = jobs.execute(make("unit-test-ok", {"a": 2, "b": 3}), store)
    assert ok["status"] == "succeeded" and ok["result"] == {"sum": 5}
    bad = jobs.execute(make("unit-test-fail", {}), store)
    assert bad["status"] == "failed" and bad["error"] == "boom"
    assert bad["steps"][0]["status"] == "failed"
    assert store.get(bad["id"])["status"] == "failed"


@pytest.mark.skipif(not os.environ.get("TEST_REDIS_URL"), reason="set TEST_REDIS_URL to test the Redis store")
def test_redis_store_round_trip():
    store = jobs.RedisStore(os.environ["TEST_REDIS_URL"])
    job = make("unit-test-ok", {"a": 1, "b": 1})
    job["id"] = "redis-roundtrip"
    store.save(job)
    assert store.get("redis-roundtrip")["kind"] == "unit-test-ok"
    assert any(j["id"] == "redis-roundtrip" for j in store.recent(10))
