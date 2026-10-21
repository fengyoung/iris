"""Application operations keep project ownership and plan revisions explicit."""
import pytest

from iris.broadcast_tracking.application import ApplicationError, ObserverApplication
from iris.broadcast_tracking.store import ConflictError


def configured_app(tmp_path):
    from unittest.mock import Mock
    from iris.broadcast_tracking.notifications import OutboxDispatcher
    app = ObserverApplication(tmp_path, delivery_enabled=True, scheduling_enabled=True)
    pid = app.create_project({"name": "notify", "goals": ["watch"]})["id"]
    plan = {"scope": {"name": "notify", "goals": ["watch"]}, "streams": [{"id": "s", "chat_id": "chat"}],
            "notification": {"mode": "self_dm", "recipient_id": "ou_self", "recipient_confirmed": True, "aggregation_minutes": 30}}
    draft = app.action(pid, "save_draft", {"plan": plan}, 0)["draft"]
    app.action(pid, "publish_plan", {"expected_hash": draft["content_hash"]}, draft["revision"])
    sender = Mock(return_value={"message_id": "om_mock"})
    app.delivery = OutboxDispatcher(app.store, policy_loader=app.notification_policy,
        confirmed_self_id="ou_self", sender=sender, image_sender=sender,
        artifacts_root=app.data_root / "artifacts", cwd=app.root)
    return app, pid, sender


def test_notification_cooldown_and_health(tmp_path):
    from datetime import datetime, timedelta, timezone
    app, pid, sender = configured_app(tmp_path)
    try:
        issue = app.store.put_record("issues", {"id": "risk", "status": "at_risk"}, project_id=pid)
        assert app.action(pid, "preview_notifications", {}, 0)["count"] == 1
        sender.assert_not_called()
        now = datetime.now(timezone.utc)
        app.delivery_tick(now=now)
        app.delivery_tick(now=now + timedelta(minutes=1))
        sender.assert_called_once()
        app.store.put_record("issues", {"id": "risk", "status": "resolved"}, record_id=issue["id"], project_id=pid,
                             expected_revision=issue["revision"])
        app.delivery_tick(now=now + timedelta(minutes=2))
        sender.assert_called_once()
        app.delivery_tick(now=now + timedelta(minutes=31))
        assert sender.call_count == 2
        assert app.state(pid)["health"]["real_delivery_enabled"]
        assert app.state(pid)["health"]["scheduling_enabled"]
        project = app.project(pid)
        app.action(pid, "update_project", {"status": "paused"}, project["revision"])
        app.delivery_tick(now=now + timedelta(minutes=70))
        assert sender.call_count == 2
    finally:
        app.close()


def test_images_preview_hash_and_explicit_enable(tmp_path):
    from iris.broadcast_tracking.images import DetailImageRenderer
    app, pid, sender = configured_app(tmp_path)
    try:
        issue = app.store.put_record("issues", {"id": "risk", "status": "at_risk"}, project_id=pid)
        manifest = DetailImageRenderer(artifacts_root=app.data_root / "artifacts", cwd=app.root).render(
            {"verified": True, "title": "详情", "conclusion": "待核实", "qualifications": [], "sections": [], "evidence": []})
        app.store.put_record("artifacts", {"path": manifest["manifest_path"], "issue_id": issue["id"]}, project_id=pid)
        payload = {"issue_id": issue["id"], "manifest_path": manifest["manifest_path"]}
        with pytest.raises(ApplicationError, match="Preview"):
            app.action(pid, "send_images", {**payload, "dry_run": False, "approved_manifest_hash": "unknown"}, 0)
        preview = app.action(pid, "preview_images", payload, 0)
        assert preview["status"] == "preview"
        sender.assert_not_called()
        app.delivery_enabled = False
        assert app.action(pid, "send_images", payload, 0)["status"] == "preview"
        with pytest.raises(ApplicationError, match="disabled"):
            app.action(pid, "send_images", {**payload, "dry_run": False}, 0)
        app.delivery_enabled = True
        result = app.action(pid, "send_images", {**payload, "dry_run": False,
                             "approved_manifest_hash": preview["manifest_hash"]}, 0)
        assert result["status"] == "queued"
        assert sender.call_count == len(manifest["pages"])
        app.action(pid, "send_images", {**payload, "dry_run": False,
                   "approved_manifest_hash": preview["manifest_hash"]}, 0)
        assert sender.call_count == len(manifest["pages"])
        other = app.create_project({"name": "other", "goals": ["watch"]})["id"]
        with pytest.raises(ApplicationError, match="Unknown issue"):
            app.action(other, "preview_images", payload, 0)
    finally:
        app.close()


def test_retry_only_failed_and_default_preview(tmp_path):
    from iris.broadcast_tracking.notifications import DefiniteDeliveryFailure
    app, pid, sender = configured_app(tmp_path)
    try:
        sender.side_effect = DefiniteDeliveryFailure("rejected")
        app.delivery.enqueue(pid, {"event_key": "event", "title": "test"}, dry_run=False)
        app.delivery.dispatch(pid, owner="test", dry_run=False)
        row = app.store.list_records("outbox", pid)[0]
        assert app.action(pid, "retry_delivery", {"outbox_id": row["id"]}, 0)["status"] == "preview"
        sender.side_effect = None
        app.action(pid, "retry_delivery", {"outbox_id": row["id"], "dry_run": False}, 0)
        assert sender.call_count == 2
        with pytest.raises(ApplicationError, match="Only a definite"):
            app.action(pid, "retry_delivery", {"outbox_id": row["id"], "dry_run": False}, 0)
    finally:
        app.close()


def test_identity_mismatch_and_uncertain_retry_never_send(tmp_path):
    app, pid, sender = configured_app(tmp_path)
    try:
        app.store.put_record("issues", {"id": "risk", "status": "at_risk"}, project_id=pid)
        app.delivery.confirmed_self_id = "ou_other"
        assert app.delivery_tick()["projects"] == []
        sender.assert_not_called()
        app.delivery.confirmed_self_id = "ou_self"
        sender.side_effect = TimeoutError("unknown outcome")
        app.delivery_tick()
        row = app.store.list_records("outbox", pid)[0]
        assert row["status"] == "uncertain"
        with pytest.raises(ApplicationError, match="Only a definite"):
            app.action(pid, "retry_delivery", {"outbox_id": row["id"], "dry_run": False}, 0)
        app.delivery_tick()
        sender.assert_called_once()
    finally:
        app.close()


def test_project_plan_job_and_revision_lifecycle(tmp_path):
    app = ObserverApplication(tmp_path)
    try:
        project = app.create_project({"name": "图验", "goals": ["观察变化"]})
        pid = project["id"]
        stream = app.action(pid, "add_stream", {"chat_id": "chat"}, 0)
        plan = {"scope": {"name": "图验", "goals": ["观察变化"]},
                "streams": [{"id": stream["id"], "chat_id": "chat"}]}
        draft = app.action(pid, "save_draft", {"plan": plan}, 0)["draft"]
        published = app.action(pid, "publish_plan", {"expected_hash": draft["content_hash"]}, draft["revision"])
        assert published["payload"]["schedule"]["mode"] == "manual"
        job = app.action(pid, "run", {"start_date": "2026-10-01", "end_date": "2026-10-20"}, 0)["job"]
        assert job["plan_id"] == published["id"]
        with pytest.raises(ConflictError):
            app.action(pid, "save_draft", {"plan": plan}, 0)
        state = app.state(pid)
        app.action(pid, "update_project", {"status": "paused"}, state["project"]["revision"])
        with pytest.raises(ApplicationError, match="paused"):
            app.action(pid, "run", {}, 0)
        assert app.state(pid)["health"]["real_delivery_enabled"] is False
    finally:
        app.close()


def test_cross_project_cancel_and_issue_rejected(tmp_path):
    app = ObserverApplication(tmp_path)
    try:
        a = app.create_project({"name": "a", "goals": ["watch"]})["id"]
        b = app.create_project({"name": "b", "goals": ["watch"]})["id"]
        job = app.store.enqueue_job(a, "chat")
        issue = app.store.put_record("issues", {"status": "blocked"}, project_id=a)
        with pytest.raises(ApplicationError, match="Unknown job"):
            app.action(b, "cancel_job", {"job_id": job["id"]}, 0)
        with pytest.raises(ApplicationError, match="Unknown issue"):
            app.action(b, "update_issue", {"issue_id": issue["id"], "status": "handled"}, 0)
    finally:
        app.close()
