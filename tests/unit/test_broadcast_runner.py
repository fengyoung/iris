"""Mock end-to-end observer queue replay and failure boundary tests."""
import json
import threading
import time
from types import SimpleNamespace

import pytest

from iris.broadcast_tracking.application import ObserverApplication
from iris.broadcast_tracking.collection import CollectionError
from iris.broadcast_tracking.runner import ObserverWorker


REPORT = {"window_start": "2026-10-01", "window_end": "2026-10-07", "definition_version": "v1",
          "total": {"direct": 20, "total": 100}, "brands": {"A": {"direct": 20, "total": 100}}}
PROGRESS = {"facts": [{"metric": "delay", "value": 5, "date": "2026-10-07", "sample_size": 10}],
            "events": [{"id": "launch", "status": "blocked", "summary": "发布受阻"}]}


class Collector:
    def __init__(self, root, messages=None, complete=True):
        self.root, self.complete = root, complete
        self.messages = messages if messages is not None else [
            {"message_id": "om_one", "msg_type": "text", "body": {"content": '{"text":"发布受阻"}'}}]
        self.windows = []

    def collect(self, chat_id, start, end):
        self.windows.append((chat_id, start, end))
        return {"messages": self.messages, "complete": self.complete, "coverage": {"pages": [1]}}

    def download_resource(self, message_id, key, resource_type):
        path = self.root / "data/broadcast_tracking/artifacts" / (key + ".png")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"mock image bytes")
        return {"path": str(path.relative_to(self.root)), "mime_type": "image/png", "key": key}


class Service:
    def __init__(self):
        self.calls = 0
        self.response = PROGRESS

    def generate(self, *args, **kwargs):
        self.calls += 1
        return SimpleNamespace(text=json.dumps(self.response))

    def routing_candidates(self, *args, **kwargs):
        return [{"role": "adv_model", "model_id": "vision"}]

    def generate_multimodal_as(self, *args, **kwargs):
        self.calls += 1
        return json.dumps(REPORT)


@pytest.fixture
def env(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config/llm_pricing.json").write_text(json.dumps({"_default": {"input_per_1k": 0, "output_per_1k": 0}}))
    app = ObserverApplication(tmp_path)
    project = app.create_project({"name": "试点", "goals": ["客观观察"]})
    plan = {"scope": {"name": "试点", "goals": ["客观观察"]},
            "streams": [{"id": "daily", "chat_id": "oc_test", "message_types": ["text", "image"]}],
            "rules": [{"id": "delay", "stream_id": "daily", "kind": "threshold", "metric": "delay",
                       "threshold": 3, "operator": "gt"}], "timezone": "Asia/Shanghai"}
    app.store.save_draft(project["id"], plan)
    published = app.store.publish_plan(project["id"], 1)
    collector, service = Collector(tmp_path), Service()
    worker = ObserverWorker(app, lambda: service, lambda: collector)
    yield app, project["id"], published, collector, service, worker
    app.close()


def enqueue(env, kind="run", payload=None):
    app, project, *_ = env
    return app.store.enqueue_job(project, kind, payload or {"start_date": "2026-10-01", "end_date": "2026-10-07"})


def test_queue_replay_persists_evidence_rules_and_issue(env):
    app, project, plan, collector, service, worker = env
    job = enqueue(env)
    assert worker.run_once() is True
    assert worker.run_once() is False
    result = app.store.get_job(job["id"])
    assert result["status"] == "succeeded"
    assert result["result"]["plan_id"] == plan["id"]
    _, start, end = collector.windows[0]
    assert start.isoformat() == "2026-10-01T00:00:00+08:00"
    assert end.isoformat() == "2026-10-08T00:00:00+08:00"
    facts = app.store.list_records("facts", project)
    assert facts[0]["payload"]["extractor"] == "narrative_progress_v1"
    assert facts[0]["payload"]["evidence_refs"]
    assert any(f["payload"].get("triggered") for f in app.store.list_records("findings", project))
    assert len(app.store.list_records("issues", project)) == 2


def test_partial_persists_raw_and_blocks_clean_analysis(env):
    app, project, _, collector, _, worker = env
    collector.complete = False
    job = enqueue(env)
    worker.run_once()
    assert app.store.get_job(job["id"])["result"]["status"] == "partial"
    assert app.store.list_records("raw_messages", project)
    assert app.store.list_records("coverage", project)[0]["payload"]["complete"] is False
    assert app.store.list_records("findings", project)[0]["payload"]["reason"] == "incomplete_collection"
    assert not app.store.list_records("issues", project)


def test_collection_exception_partial_is_saved_and_sanitized(env):
    app, project, _, collector, _, worker = env
    original = collector.collect
    def fail(*args):
        partial = original(*args)
        partial.update(complete=False, errors=["Bearer secret"])
        partial["coverage"]["errors"] = ["token=secret"]
        raise CollectionError("Authorization secret", partial=partial)
    collector.collect = fail
    job = enqueue(env)
    worker.run_once()
    assert app.store.list_records("raw_messages", project)
    assert "secret" not in json.dumps(app.store.get_job(job["id"]))
    assert "secret" not in json.dumps(app.store.list_records("coverage", project))


def test_cancel_during_model_never_finishes_over_cancel(env):
    app, project, _, _, service, worker = env
    job = enqueue(env)
    original = service.generate
    def cancel(*args, **kwargs):
        app.store.cancel_job(job["id"])
        return original(*args, **kwargs)
    service.generate = cancel
    worker.run_once()
    assert app.store.get_job(job["id"])["status"] == "cancelled"
    assert not app.store.list_records("facts", project)


def test_recovery_reuses_successful_text_attempt(env):
    app, project, _, collector, service, worker = env
    job = enqueue(env)
    first = app.store.claim_job("dead")
    stream = app.store.create_stream(project, {"id": "daily", "chat_id": "oc_test", "message_types": ["text", "image"]})
    from iris.broadcast_tracking.collection import canonical_revision_hash
    raw = collector.messages[0]
    saved = app.store.add_raw_revision(stream["id"], "oc_test", raw["message_id"], canonical_revision_hash(raw), raw)
    attempt = app.store.reserve_attempt(job["id"], "text:" + saved["id"])
    data = json.loads(json.dumps(PROGRESS))
    for row in data["facts"] + data["events"]:
        row["evidence_refs"] = [{"raw_id": saved["id"]}]
    app.store.finish_attempt(attempt["id"], result={"status": "validated", "data": data})
    app.store.recover_expired(now=time.time() + 120)
    worker.run_once()
    assert first["lease_token"] != app.store.get_job(job["id"])["lease_token"]
    assert app.store.get_job(job["id"])["status"] == "succeeded"
    assert service.calls == 0


def test_images_use_new_schema_and_unique_ids(env):
    app, project, plan, collector, service, worker = env
    app.store.save_draft(project, {**plan["payload"], "rules": []}, expected_revision=1)
    app.store.publish_plan(project, 2)
    collector.messages = [{"message_id": "om_image", "msg_type": "image", "body": {
        "content": json.dumps({"images": [{"image_key": "img_a"}, {"image_key": "img_b"}]})}}]
    job = enqueue(env)
    worker.run_once()
    assert app.store.get_job(job["id"])["status"] == "succeeded"
    assert len(app.store.list_records("artifacts", project)) == 2
    facts = app.store.list_records("facts", project)
    assert len(facts) == 2
    assert facts[0]["payload"]["image_id"] != facts[1]["payload"]["image_id"]
    assert all(f["payload"]["validation"]["counts_usable"] for f in facts)
    assert service.calls == 2


def test_revision_supersedes_facts_and_corrects_finding(env):
    app, project, _, collector, _, worker = env
    enqueue(env)
    worker.run_once()
    collector.messages[0]["update_time"] = "123"
    collector.messages[0]["body"]["content"] = '{"text":"发布恢复"}'
    enqueue(env)
    worker.run_once()
    assert any(f["payload"]["status"] == "superseded" for f in app.store.list_records("facts", project))
    assert any(f["payload"].get("correction_of") for f in app.store.list_records("findings", project))


def test_chat_knowledge_factory_and_propose_have_no_plan_side_effect(env):
    app, project, plan, _, service, worker = env
    service.response = {"answer": "暂无足够证据", "citations": []}
    job = enqueue(env, "chat", {"question": "现状如何"})
    worker.run_once()
    assert app.store.get_job(job["id"])["result"]["proposal_only"] is True
    assert app.store.get_published_plan(project)["id"] == plan["id"]
    service.response = {"proposal": plan["payload"], "citations": []}
    propose = enqueue(env, "propose", {"request": "观察建议"})
    worker.run_once()
    assert app.store.get_job(propose["id"])["result"]["proposal_only"] is True
    assert len(app.store.list_records("plans", project)) == 1


def test_heartbeat_renews_lease_while_collector_is_blocked(env):
    app, _, _, collector, _, worker = env
    worker.lease_seconds, worker.heartbeat_seconds = 0.3, 0.02
    started, release = threading.Event(), threading.Event()
    original = collector.collect
    def wait(*args):
        started.set()
        assert release.wait(3)
        return original(*args)
    collector.collect = wait
    job = enqueue(env)
    thread = threading.Thread(target=worker.run_once)
    thread.start()
    try:
        assert started.wait(3)
        initial = app.store.get_job(job["id"])["lease_until"]
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and app.store.get_job(job["id"])["lease_until"] <= initial:
            threading.Event().wait(0.01)
        assert app.store.get_job(job["id"])["lease_until"] > initial
    finally:
        release.set()
        thread.join(3)
    assert app.store.get_job(job["id"])["status"] == "succeeded"


def test_render_rejects_other_project_issue(env):
    app, _, _, _, _, worker = env
    other = app.create_project({"name": "other", "goals": ["test"]})
    issue = app.store.put_record("issues", {"id": "x"}, project_id=other["id"])
    job = enqueue(env, "render_images", {"issue_id": issue["id"]})
    worker.run_once()
    assert app.store.get_job(job["id"])["status"] == "failed"


def test_bad_schema_exhausts_three_text_attempts(env):
    app, _, _, _, service, worker = env
    service.response = {"events": "done"}
    job = enqueue(env)
    worker.run_once()
    attempts = [a for a in app.store.list_attempts(job["id"]) if a["image_id"].startswith("text:")]
    assert len(attempts) == 3
    assert app.store.get_job(job["id"])["result"]["status"] == "partial"


def test_blocked_fact_can_recover_in_new_job(env):
    app, project, _, _, service, worker = env
    service.response = {"events": "invalid"}
    enqueue(env)
    worker.run_once()
    assert app.store.list_records("facts", project)[0]["payload"]["status"] == "blocked"
    service.response = PROGRESS
    job = enqueue(env)
    worker.run_once()
    assert app.store.get_job(job["id"])["status"] == "succeeded"
    assert app.store.list_records("facts", project)[0]["payload"]["status"] == "validated"


def test_repeated_job_does_not_increment_same_event(env):
    app, project, _, _, service, worker = env
    enqueue(env)
    worker.run_once()
    issue = next(i for i in app.store.list_records("issues", project) if i["payload"]["id"] == "launch")
    before = issue["payload"]["blocked_mentions"]
    calls = service.calls
    enqueue(env)
    worker.run_once()
    assert app.store.get("issues", issue["id"])["payload"]["blocked_mentions"] == before
    assert service.calls == calls


def test_render_images_registers_manifest_and_pages(env):
    app, project, _, _, _, worker = env
    enqueue(env)
    worker.run_once()
    issue = next(i for i in app.store.list_records("issues", project) if i["payload"]["id"] == "launch")
    job = enqueue(env, "render_images", {"issue_id": issue["id"]})
    worker.run_once()
    saved = app.store.get_job(job["id"])
    assert saved["status"] == "succeeded"
    assert saved["result"]["manifest"]["pages"]
    assert len(app.store.list_records("artifacts", project)) >= 2


def test_missing_pricing_blocks_before_provider_call(env):
    app, _, _, _, service, worker = env
    (app.root / "config/llm_pricing.json").write_text("{}")
    job = enqueue(env)
    worker.run_once()
    saved = app.store.get_job(job["id"])
    assert saved["status"] == "failed"
    assert saved["result"]["reason"] == "cost_guard_unavailable"
    assert service.calls == 0


def test_chat_rejects_cross_project_issue(env):
    app, _, _, _, service, worker = env
    other = app.create_project({"name": "other", "goals": ["test"]})
    issue = app.store.put_record("issues", {"id": "private"}, project_id=other["id"])
    job = enqueue(env, "chat", {"message": "现状", "issue_id": issue["id"]})
    worker.run_once()
    assert app.store.get_job(job["id"])["status"] == "failed"
    assert service.calls == 0


def test_corrected_completion_rebuilds_previous_blocked_status(env):
    app, project, _, collector, service, worker = env
    collector.messages[0]["create_time"] = "100"
    enqueue(env)
    worker.run_once()
    collector.messages.append({"message_id": "om_two", "create_time": "200", "msg_type": "text",
                               "body": {"content": '{"text":"完成"}'}})
    service.response = {"facts": [], "events": [{"id": "launch", "status": "completed", "summary": "已完成"}]}
    enqueue(env)
    worker.run_once()
    issue = next(i for i in app.store.list_records("issues", project) if i["payload"]["id"] == "launch")
    assert issue["payload"]["status"] == "completed"
    app.store.put_record("issues", {**issue["payload"], "handling_state": "handled"}, record_id=issue["id"], project_id=project, expected_revision=issue["revision"])
    collector.messages[1]["update_time"] = "300"
    service.response = {"facts": [], "events": []}
    enqueue(env)
    worker.run_once()
    restored = app.store.get("issues", issue["id"])["payload"]
    assert restored["status"] == "blocked"
    assert restored["handling_state"] == "handled"
    assert restored["blocked_mentions"] == 1


def test_planning_forces_provider_retries_off(env):
    app, _, _, _, service, worker = env
    captured = []
    original = service.generate
    def generate(*args, **kwargs):
        captured.append(kwargs["max_retries"])
        return original(*args, **kwargs)
    service.generate = generate
    service.response = {"answer": "未知", "citations": []}
    job = enqueue(env, "chat", {"message": "现状"})
    worker.run_once()
    assert app.store.get_job(job["id"])["status"] == "succeeded"
    assert captured == [0]


def test_large_image_base64_reservation_blocks_before_provider(env):
    app, _, _, collector, service, worker = env
    collector.messages = [{"message_id": "large", "msg_type": "image",
                           "body": {"content": '{"image_key":"img_large"}'}}]
    download = collector.download_resource
    def large(*args):
        value = download(*args)
        (app.root / value["path"]).write_bytes(b"x" * 30000)
        return value
    collector.download_resource = large
    job = enqueue(env)
    worker.run_once()
    assert app.store.get_job(job["id"])["status"] == "budget_exhausted"
    assert service.calls == 0


def test_recovery_preserves_first_execution_time(env):
    app, _, _, _, service, worker = env
    job = enqueue(env)
    first = app.store.claim_job("crashed")
    started_at = time.time() - 600
    app.store.save_job_step(job["id"], "task_started_at", {"wall_time": started_at}, lease_token=first["lease_token"])
    app.store.recover_expired(now=time.time() + 120)
    worker.run_once()
    assert app.store.get_job(job["id"])["status"] == "budget_exhausted"
    assert service.calls == 0
    starts = [s for s in app.store.get_job_steps(job["id"]) if s["name"] == "task_started_at"]
    assert starts[0]["payload"]["wall_time"] == started_at
