"""Behavioral tests for durable broadcast state; no network or model calls."""
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import time

import pytest

from iris.broadcast_tracking.store import (
    BroadcastStore, ConflictError, SCHEMA_VERSION, StoreError, StoreValueError,
)


@pytest.fixture
def store(tmp_path):
    with BroadcastStore(tmp_path / "tracking.sqlite") as value:
        value.create_project({"name": "示例"}, "p")
        yield value


def test_context_closes_and_data_survives(tmp_path):
    path = tmp_path / "db"
    with BroadcastStore(path) as store:
        store.create_project({"name": "中文"}, "p")
    with pytest.raises(StoreError, match="closed"):
        store.get("projects", "p")
    with BroadcastStore(path) as reopened:
        assert reopened.get("projects", "p")["payload"] == {"name": "中文"}
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


@pytest.mark.parametrize("version", [2, 900])
def test_future_schema_is_not_modified(tmp_path, version):
    path = tmp_path / "future"
    with closing(sqlite3.connect(path)) as conn:
        conn.execute(f"PRAGMA user_version={version}")
    with pytest.raises(StoreError, match="schema version"):
        BroadcastStore(path)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == version
        assert not conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()


def test_reject_unversioned_existing_database(tmp_path):
    path = tmp_path / "foreign"
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE unrelated(id TEXT)")
    with pytest.raises(StoreError, match="Unversioned"):
        BroadcastStore(path)


def test_foreign_keys_and_json_rollback(store):
    with pytest.raises(ConflictError):
        store.create_stream("absent", {})
    with pytest.raises(StoreValueError):
        store.create_project({"bad": float("nan")}, "invalid")
    assert store.get("projects", "invalid") is None
    with pytest.raises(StoreValueError):
        store.get("projects; DROP TABLE projects", "p")


def test_draft_publish_optimistic_revision_and_immutable_snapshot(store):
    draft = store.save_draft("p", {"rules": ["first"]})
    with pytest.raises(ConflictError):
        store.save_draft("p", {}, expected_revision=0)
    with pytest.raises(ConflictError):
        store.publish_plan("p", 1, "wrong-hash")
    plan = store.publish_plan("p", 1, draft["content_hash"])
    assert store.publish_plan("p", 1)["id"] == plan["id"]
    job = store.enqueue_job("p", "run")
    store.save_draft("p", {"rules": ["second"]}, 1)
    newer = store.publish_plan("p", 2)
    assert newer["parent_id"] == plan["id"]
    assert store.get("plans", plan["id"])["payload"] == {"rules": ["first"]}
    assert store.get_job(job["id"])["plan_id"] == plan["id"]
    assert store.get_published_plan("p")["id"] == newer["id"]
    with pytest.raises(StoreValueError):
        store.put_record("plans", {}, plan["id"], "p")
    with closing(sqlite3.connect(store.path)) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            conn.execute("UPDATE plans SET payload='{}' WHERE id=?", (plan["id"],))
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            conn.execute("DELETE FROM plans WHERE id=?", (plan["id"],))


def test_revision_updates_are_compare_and_swap(store):
    stream = store.create_stream("p", {}, "s")
    assert store.update_stream("s", {"new": True}, stream["revision"])["revision"] == 2
    with pytest.raises(ConflictError):
        store.update_stream("s", {}, 1)
    project = store.get("projects", "p")
    assert store.update_project("p", {"name": "new"}, project["revision"])["revision"] == 2
    with pytest.raises(ConflictError):
        store.update_project("p", {}, 1)


def test_raw_revision_dedup_and_history(store):
    store.create_stream("p", {}, "s")
    original = store.add_raw_revision("s", "chat", "msg", "h1", {"body": "one"})
    duplicate = store.add_raw_revision("s", "chat", "msg", "h1", {"body": "ignored"})
    changed = store.add_raw_revision("s", "chat", "msg", "h2", {"deleted": True})
    assert original == duplicate
    assert changed["id"] != original["id"]
    assert len(store.list_records("raw_messages", "p")) == 2


def test_transaction_rolls_back_issue_and_delivery_together(store):
    with pytest.raises(RuntimeError, match="crash"):
        with store.transaction():
            issue = store.put_record("issues", {"state": "open"}, project_id="p")
            store.enqueue_outbox("p", "change1", {"body": "alert"}, issue["id"])
            raise RuntimeError("crash")
    assert store.list_records("issues") == []
    assert store.list_records("outbox") == []
    with store.transaction():
        issue = store.put_record("issues", {}, project_id="p")
        with pytest.raises(ConflictError):
            store.create_project({}, "p")
        store.enqueue_outbox("p", "change1", {}, issue["id"])
    assert len(store.list_records("outbox")) == 1


def test_generic_uniqueness_updates_and_snapshots(store):
    fact = store.put_record("facts", {"valid": True}, project_id="p", unique_key="fact")
    with pytest.raises(ConflictError):
        store.put_record("facts", {}, project_id="p", unique_key="fact")
    updated = store.put_record("facts", {"valid": False}, fact["id"], "p", expected_revision=1)
    assert updated["revision"] == 2
    finding = store.put_record("findings", {}, project_id="p")
    with pytest.raises(ConflictError, match="immutable"):
        store.put_record("findings", {}, finding["id"], "p", expected_revision=1)


def test_concurrent_job_claims_one_winner(store):
    job = store.enqueue_job("p", "run", {"input": 1}, "request")
    assert store.enqueue_job("p", "run", {}, "request")["id"] == job["id"]
    with ThreadPoolExecutor(max_workers=8) as pool:
        claims = list(pool.map(lambda n: store.claim_job(f"w{n}"), range(8)))
    winners = [claim for claim in claims if claim]
    assert len(winners) == 1
    winner = winners[0]
    result = store.finish_job(job["id"], winner["lease_token"], result={"output": 2})
    assert result["payload"] == {"input": 1}
    assert result["result"] == {"output": 2}


def test_lease_recovery_fences_old_worker_and_keeps_steps(store):
    now = time.time()
    job = store.enqueue_job("p", "run", available_at=now)
    first = store.claim_job("first", lease_seconds=10, now=now)
    store.save_job_step(job["id"], "collect", {"cursor": 3}, lease_token=first["lease_token"], now=now + 1)
    assert store.claim_job("second", now=now + 9) is None
    second = store.claim_job("second", now=now + 11)
    assert first["lease_token"] != second["lease_token"]
    with pytest.raises(ConflictError):
        store.finish_job(job["id"], first["lease_token"], now=now + 12)
    with pytest.raises(ConflictError):
        store.save_job_step(job["id"], "collect", {}, lease_token=first["lease_token"], now=now + 12)
    assert store.list_records("job_steps")[0]["payload"] == {"cursor": 3}
    store.heartbeat_job(job["id"], second["lease_token"], now=now + 12)
    store.finish_job(job["id"], second["lease_token"], now=now + 13)


def test_cancel_fences_worker_and_not_recovered(store):
    job = store.enqueue_job("p", "run")
    claim = store.claim_job("w")
    store.cancel_job(job["id"])
    with pytest.raises(ConflictError):
        store.finish_job(job["id"], claim["lease_token"])
    store.recover_expired(time.time() + 1000)
    assert store.claim_job("other") is None
    assert store.get_job(job["id"])["status"] == "cancelled"


def test_atomic_attempt_limit_counts_crashed_pending_reservations(store):
    job = store.enqueue_job("p", "extract")
    store.claim_job("extract-worker", lease_seconds=300)

    def reserve(n):
        try:
            return store.reserve_attempt(job["id"], "image", {"model_id": str(n)})
        except ConflictError:
            return None

    with ThreadPoolExecutor(max_workers=12) as pool:
        reserved = [x for x in pool.map(reserve, range(12)) if x]
    assert sorted(x["attempt"] for x in reserved) == [1, 2, 3]
    assert all(x["status"] == "pending" for x in reserved)
    with BroadcastStore(store.path) as restarted:
        with pytest.raises(ConflictError, match="limit"):
            restarted.reserve_attempt(job["id"], "image")
        attempt = reserved[0]
        restarted.finish_attempt(attempt["id"], status="succeeded", result={"metric": 12})
        assert restarted.get_attempt(attempt["id"])["result"] == {"metric": 12}
        assert len(restarted.list_attempts(job["id"], "image")) == 3
        assert restarted.reserve_attempt(job["id"], "other-image")["attempt"] == 1


def test_outbox_uncertain_is_never_automatically_resent(store):
    now = time.time()
    out = store.enqueue_outbox("p", "stable-change", {"body": "alert"})
    assert store.enqueue_outbox("p", "stable-change", {"body": "alert"})["id"] == out["id"]
    with ThreadPoolExecutor(max_workers=6) as pool:
        claims = list(pool.map(lambda n: store.claim_outbox(str(n), now=now, lease_seconds=10), range(6)))
    assert len([x for x in claims if x]) == 1
    claim = next(x for x in claims if x)
    assert store.recover_expired(now + 11)["outbox"] == 1
    assert store.get("outbox", out["id"])["status"] == "uncertain"
    assert store.claim_outbox("retry", now=now + 12) is None
    assert store.enqueue_outbox("p", "stable-change", {"body": "alert"})["status"] == "uncertain"
    with pytest.raises(ConflictError):
        store.finish_outbox(out["id"], claim["lease_token"], "sent", now=now + 12)
    with pytest.raises(ConflictError):
        store.enqueue_outbox("p", "stable-change", {"body": "different"})


def test_outbox_project_filter_and_receipt(store):
    store.create_project({}, "other")
    store.enqueue_outbox("other", "other-key", {})
    own = store.enqueue_outbox("p", "own-key", {})
    claim = store.claim_outbox("worker", project_id="p")
    assert claim["id"] == own["id"]
    done = store.finish_outbox(own["id"], claim["lease_token"], "sent", {"message_id": "receipt"})
    assert done["receipt"] == {"message_id": "receipt"}
    assert store.claim_outbox("worker", project_id="p") is None


def test_project_jobs_are_serialized_but_other_projects_can_run(store):
    store.create_project({}, "p2")
    store.enqueue_job("p", "one")
    store.enqueue_job("p", "two")
    store.enqueue_job("p2", "three")
    with ThreadPoolExecutor(max_workers=8) as pool:
        claims = [row for row in pool.map(lambda n: store.claim_job(str(n)), range(8)) if row]
    assert sorted(row["project_id"] for row in claims) == ["p", "p2"]
    first = next(row for row in claims if row["project_id"] == "p")
    store.finish_job(first["id"], first["lease_token"])
    assert store.claim_job("next", project_id="p")["kind"] == "two"


def test_attempt_reservation_requires_running_non_cancelled_job(store):
    job = store.enqueue_job("p", "extract")
    with pytest.raises(ConflictError):
        store.reserve_attempt(job["id"], "image")
    store.claim_job("worker")
    for digest in ["sha1", "sha2", "sha3"]:
        store.reserve_attempt(job["id"], "image", {"sha": digest})
    with pytest.raises(ConflictError, match="limit"):
        store.reserve_attempt(job["id"], "image", {"sha": "sha4"})
    store.cancel_job(job["id"])
    with pytest.raises(ConflictError):
        store.reserve_attempt(job["id"], "new-image")


def test_shared_raw_revision_keeps_each_project_association(store):
    store.create_project({}, "p2")
    store.create_stream("p", {}, "s1")
    store.create_stream("p2", {}, "s2")
    first = store.add_raw_revision("s1", "chat", "msg", "hash", {"body": "same"})
    second = store.add_raw_revision("s2", "chat", "msg", "hash", {"body": "same"})
    assert first["id"] == second["id"]
    assert store.list_raw_for_stream("s2") == [first]
    assert store.list_records("raw_messages", "p2") == [first]
    assert len(store.list_records("raw_messages")) == 1


def test_explicit_failed_delivery_retry_preserves_receipts(store):
    item = store.enqueue_outbox("p", "retry", {})
    claim = store.claim_outbox("one")
    store.finish_outbox(item["id"], claim["lease_token"], "failed", {"error": "not sent"})
    assert store.retry_outbox(item["id"])["status"] == "pending"
    claim = store.claim_outbox("two")
    store.finish_outbox(item["id"], claim["lease_token"], "sent", {"message_id": "ok"})
    history = store.list_outbox_attempts(item["id"])
    assert [row["status"] for row in history] == ["failed", "sent"]
    assert history[0]["receipt"] == {"error": "not sent"}
    with pytest.raises(ConflictError):
        store.retry_outbox(item["id"])
    other = store.enqueue_outbox("p", "uncertain-retry", {})
    claim = store.claim_outbox("three")
    store.finish_outbox(other["id"], claim["lease_token"], "uncertain")
    with pytest.raises(ConflictError):
        store.retry_outbox(other["id"])


def test_find_by_key_and_step_query(store):
    issue = store.put_record("issues", {}, project_id="p", unique_key="stable")
    assert store.find_by_key("issues", "p", "stable") == issue
    assert store.find_by_key("issues", "p", "absent") is None
    job = store.enqueue_job("p", "run")
    claim = store.claim_job("w")
    store.save_job_step(job["id"], "collect", {}, lease_token=claim["lease_token"])
    assert store.get_job_steps(job["id"])[0]["name"] == "collect"


@pytest.mark.parametrize("seconds", [0, -1, float("inf"), float("nan")])
def test_invalid_lease_rejected(store, seconds):
    with pytest.raises(StoreValueError):
        store.claim_job("worker", lease_seconds=seconds)
