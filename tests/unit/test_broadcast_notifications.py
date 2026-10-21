"""All deliveries are injected mocks; no external messaging commands run."""
import hashlib
import json
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
from unittest.mock import Mock

import pytest

from iris.broadcast_tracking.notifications import (
    DefiniteDeliveryFailure, NotificationPolicy, OutboxDispatcher,
    aggregate_preview, event_dedup_key, in_quiet_hours, policy_reason,
    render_notification,
)
from iris.core.exceptions import IrisValueError

NOW = datetime(2026, 10, 21, 4, tzinfo=timezone.utc)
POLICY = NotificationPolicy(enabled=True, active=True, recipient_id="ou_self",
                            recipient_confirmed=True, plan_version="1")
EVENT = {"event_key": "issue-1:opened", "title": "风险", "summary": "需要核实"}


class MemoryOutbox:
    def __init__(self):
        self.rows = {}
        self.claims = 0
        self.on_claim = None

    def enqueue_outbox(self, project_id, dedup_key, payload, issue_id=None):
        return self.rows.setdefault(dedup_key, {
            "id": dedup_key, "dedup_key": dedup_key, "project_id": project_id,
            "payload": deepcopy(payload), "status": "pending", "issue_id": issue_id,
        })

    def claim_outbox(self, owner, *, project_id, lease_seconds=60, now=None):
        self.claims += 1
        assert lease_seconds >= 3 * 45 + 30
        for row in self.rows.values():
            if row["project_id"] == project_id and row["status"] in {"pending", "failed"}:
                row.update(status="sending", lease_token="lease-" + str(self.claims))
                if self.on_claim:
                    self.on_claim()
                return deepcopy(row)
        return None

    def finish_outbox(self, id, lease_token, status, receipt=None):
        row = self.rows[id]
        assert row["lease_token"] == lease_token
        row.update(status=status, receipt=receipt)


@pytest.fixture
def setup_dispatcher():
    store = MemoryOutbox()
    sender = Mock(return_value={"message_id": "om_mock"})
    state = {"policy": POLICY}
    dispatcher = OutboxDispatcher(store, policy_loader=lambda _: state["policy"],
                                  confirmed_self_id="ou_self", sender=sender, clock=lambda: NOW)
    return dispatcher, store, sender, state


@pytest.mark.parametrize("policy,self_id,reason", [
    (replace(POLICY, enabled=False), "ou_self", "policy_disabled"),
    (replace(POLICY, active=False), "ou_self", "plan_inactive"),
    (replace(POLICY, paused=True), "ou_self", "policy_disabled"),
    (replace(POLICY, recipient_confirmed=False), "ou_self", "self_identity_unconfirmed"),
    (replace(POLICY, recipient_id="ou_other"), "ou_self", "self_identity_unconfirmed"),
    (POLICY, "", "self_identity_unconfirmed"),
    (replace(POLICY, timezone="bad"), "ou_self", "invalid_policy"),
])
def test_policy_fail_closed_without_claim(setup_dispatcher, policy, self_id, reason):
    dispatcher, store, sender, state = setup_dispatcher
    state["policy"] = policy
    dispatcher.confirmed_self_id = self_id
    assert dispatcher.enqueue("p", EVENT, dry_run=False)["status"] == "preview"
    assert dispatcher.dispatch("p", owner="worker", dry_run=False)["reason"] == reason
    assert store.claims == 0
    sender.assert_not_called()


def test_defaults_are_preview(setup_dispatcher):
    dispatcher, store, sender, _ = setup_dispatcher
    assert dispatcher.enqueue("p", EVENT)["reason"] == "dry_run"
    assert dispatcher.dispatch("p", owner="worker")["status"] == "preview"
    assert not store.rows and store.claims == 0
    sender.assert_not_called()


def test_policy_from_project_and_no_trust_in_confirmation_alone():
    project = {"status": "active", "plan_version": 4, "plan": {
        "notification": {"mode": "self_dm", "recipient_id": "ou_self", "recipient_confirmed": True},
        "timezone": "UTC"}}
    policy = NotificationPolicy.from_project(project)
    assert policy.enabled and policy.plan_version == "4"
    assert policy_reason(policy, "", NOW) == "self_identity_unconfirmed"
    assert not NotificationPolicy.from_project(project["plan"]).active
    assert not NotificationPolicy.from_project(None).enabled


@pytest.mark.parametrize("hour,expected", [(13, False), (14, True), (23, True), (0, False)])
def test_overnight_quiet_boundary(hour, expected):
    policy = replace(POLICY, quiet_start="22:00", quiet_end="08:00")
    assert in_quiet_hours(policy, NOW.replace(hour=hour)) is expected


def test_equal_quiet_endpoints_and_invalid_clock():
    assert in_quiet_hours(replace(POLICY, quiet_start="08:00", quiet_end="08:00"), NOW)
    assert policy_reason(replace(POLICY, quiet_start="bogus"), "ou_self", NOW) == "invalid_policy"
    with pytest.raises(IrisValueError):
        in_quiet_hours(POLICY, NOW.replace(tzinfo=None))


def test_quiet_hours_prevent_claim(setup_dispatcher):
    dispatcher, store, sender, state = setup_dispatcher
    state["policy"] = replace(POLICY, quiet_start="11:00", quiet_end="13:00")
    assert dispatcher.dispatch("p", owner="w", dry_run=False)["reason"] == "quiet_hours"
    assert store.claims == 0
    sender.assert_not_called()


def test_render_short_safe_and_aggregate_dedup():
    text = render_notification({"title": "x" * 400, "summary": "![x](https://example.test) <at>" * 60})
    assert len(text) <= 600 and "![" not in text and "<at>" not in text
    result = aggregate_preview([EVENT, EVENT, {**EVENT, "event_key": "new"}], max_items=1)
    assert result["count"] == 2 and result["omitted"] == 1
    with pytest.raises(IrisValueError):
        aggregate_preview([{"title": "no stable key"}])


def test_event_dedup_not_day_or_content_scoped(setup_dispatcher):
    dispatcher, store, sender, _ = setup_dispatcher
    dispatcher.enqueue("p", EVENT, dry_run=False)
    dispatcher.enqueue("p", {**EVENT, "summary": "changed"}, dry_run=False)
    assert len(store.rows) == 1
    assert event_dedup_key("p", "event") != event_dedup_key("q", "event")
    dispatcher.dispatch("p", owner="w", dry_run=False)
    dispatcher.enqueue("p", EVENT, dry_run=False)
    dispatcher.dispatch("p", owner="w", dry_run=False)
    sender.assert_called_once()


@pytest.mark.parametrize("failure,status", [
    (TimeoutError("timeout"), "uncertain"),
    (RuntimeError("unknown"), "uncertain"),
    (DefiniteDeliveryFailure("definite rejection"), "failed"),
])
def test_delivery_outcomes_and_retries(setup_dispatcher, failure, status):
    dispatcher, store, sender, _ = setup_dispatcher
    sender.side_effect = failure
    dispatcher.enqueue("p", EVENT, dry_run=False)
    result = dispatcher.dispatch("p", owner="w", dry_run=False)
    assert result["results"][0]["status"] == status
    sender.side_effect = None
    dispatcher.dispatch("p", owner="w", dry_run=False)
    assert sender.call_count == (2 if status == "failed" else 1)


def test_empty_receipt_is_uncertain(setup_dispatcher):
    dispatcher, store, sender, _ = setup_dispatcher
    sender.return_value = None
    dispatcher.enqueue("p", EVENT, dry_run=False)
    assert dispatcher.dispatch("p", owner="w", dry_run=False)["results"][0]["status"] == "uncertain"


def test_closed_plan_and_revision_block_old_queue(setup_dispatcher):
    dispatcher, store, sender, state = setup_dispatcher
    dispatcher.enqueue("p", EVENT, dry_run=False)
    state["policy"] = replace(POLICY, active=False)
    dispatcher.dispatch("p", owner="w", dry_run=False)
    assert store.claims == 0
    state["policy"] = replace(POLICY, plan_version="2")
    assert dispatcher.dispatch("p", owner="w", dry_run=False)["results"][0]["reason"] == "stale_policy"
    sender.assert_not_called()


def test_close_during_claim_and_between_pages(setup_dispatcher):
    dispatcher, store, sender, state = setup_dispatcher
    dispatcher.enqueue("p", EVENT, dry_run=False)
    store.on_claim = lambda: state.update(policy=replace(POLICY, active=False))
    dispatcher.dispatch("p", owner="w", dry_run=False)
    sender.assert_not_called()


def make_manifest(tmp_path):
    root = tmp_path / "artifacts"
    root.mkdir()
    snapshot = b'{"verified":true}'
    (root / "snapshot.json").write_bytes(snapshot)
    pages = []
    for index in range(1, 3):
        data = b"mock-image-" + str(index).encode()
        path = root / f"page-{index}.png"
        path.write_bytes(data)
        pages.append({"page": index, "path": str(path.relative_to(tmp_path)),
                      "sha256": hashlib.sha256(data).hexdigest()})
    manifest = {"pages": pages, "snapshot_path": "artifacts/snapshot.json",
                "snapshot_hash": hashlib.sha256(snapshot).hexdigest(),
                "manifest_path": "artifacts/manifest.json"}
    (root / "manifest.json").write_text(json.dumps(manifest))
    return root, manifest


def image_dispatcher(setup_dispatcher, tmp_path):
    dispatcher, store, sender, state = setup_dispatcher
    root, manifest = make_manifest(tmp_path)
    dispatcher.cwd, dispatcher.artifacts_root = tmp_path, root
    dispatcher.image_sender = Mock(return_value={"message_id": "om_image"})
    return dispatcher, store, sender, state, manifest


def test_image_preview_immutable_and_per_page_dedup(setup_dispatcher, tmp_path):
    dispatcher, store, sender, state, manifest = image_dispatcher(setup_dispatcher, tmp_path)
    preview = dispatcher.preview_images(manifest)
    manifest["pages"][0]["sha256"] = "mutated caller"
    kwargs = {"approved_manifest_hash": preview.manifest_hash, "dry_run": False}
    dispatcher.enqueue_images("p", "event", preview, **kwargs)
    dispatcher.enqueue_images("p", "event", preview, **kwargs)
    assert len(store.rows) == 2
    result = dispatcher.dispatch("p", owner="w", dry_run=False)
    assert [r["status"] for r in result["results"]] == ["sent", "sent"]
    assert dispatcher.image_sender.call_count == 2
    assert dispatcher.image_sender.call_args_list[0].args[1] == b"mock-image-1"
    sender.assert_not_called()


@pytest.mark.parametrize("tamper", ["page", "snapshot", "manifest", "outside", "symlink"])
def test_image_tamper_never_sends(setup_dispatcher, tmp_path, tamper):
    dispatcher, store, sender, state, manifest = image_dispatcher(setup_dispatcher, tmp_path)
    preview = dispatcher.preview_images(manifest)
    dispatcher.enqueue_images("p", "event", preview, approved_manifest_hash=preview.manifest_hash, dry_run=False)
    if tamper in {"page", "snapshot", "manifest"}:
        name = {"page": "page-1.png", "snapshot": "snapshot.json", "manifest": "manifest.json"}[tamper]
        (tmp_path / "artifacts" / name).write_bytes(b"tampered")
    elif tamper == "outside":
        store.rows[next(iter(store.rows))]["payload"]["manifest"]["pages"][0]["path"] = "../outside"
    else:
        outside = tmp_path / "outside"
        outside.write_bytes(b"mock-image-1")
        page = tmp_path / "artifacts/page-1.png"
        page.unlink()
        page.symlink_to(outside)
    result = dispatcher.dispatch("p", owner="w", dry_run=False)
    assert result["results"][0]["status"] == "failed"
    dispatcher.image_sender.assert_not_called()


def test_image_approval_hash_and_missing_adapter(setup_dispatcher, tmp_path):
    dispatcher, store, sender, state, manifest = image_dispatcher(setup_dispatcher, tmp_path)
    preview = dispatcher.preview_images(manifest)
    with pytest.raises(IrisValueError):
        dispatcher.enqueue_images("p", "e", preview, approved_manifest_hash="wrong", dry_run=False)
    dispatcher.enqueue_images("p", "e", preview, approved_manifest_hash=preview.manifest_hash, dry_run=False)
    dispatcher.image_sender = None
    assert dispatcher.dispatch("p", owner="w", dry_run=False)["results"][0]["status"] == "failed"
    sender.assert_not_called()


def test_sqlite_lease_covers_full_image_pipeline_and_prevents_second_claim(tmp_path):
    import time
    from iris.broadcast_tracking.store import BroadcastStore

    with BroadcastStore(tmp_path / "lease.db") as store:
        store.create_project({"name": "test"}, project_id="p")
        def sender(*args):
            row = store.list_records("outbox", "p")[0]
            assert row["lease_until"] - row["updated_at"] >= 165
            assert store.claim_outbox("competing-worker", project_id="p", now=time.time() + 135) is None
            assert store.get("outbox", row["id"])["status"] == "sending"
            return {"message_id": "om_mock"}
        dispatcher = OutboxDispatcher(store, policy_loader=lambda _: POLICY,
                                      confirmed_self_id="ou_self", sender=sender, clock=lambda: NOW)
        dispatcher.enqueue("p", EVENT, dry_run=False)
        result = dispatcher.dispatch("p", owner="first-worker", dry_run=False)
        assert result["results"][0]["status"] == "sent"


def test_sqlite_store_with_mock_sender(tmp_path):
    from iris.broadcast_tracking.store import BroadcastStore

    sender = Mock(side_effect=TimeoutError("unknown transport result"))
    with BroadcastStore(tmp_path / "outbox.db") as store:
        store.create_project({"name": "test"}, project_id="p")
        dispatcher = OutboxDispatcher(store, policy_loader=lambda _: POLICY,
                                      confirmed_self_id="ou_self", sender=sender, clock=lambda: NOW)
        dispatcher.enqueue("p", EVENT, dry_run=False)
        result = dispatcher.dispatch("p", owner="w", dry_run=False)
        assert result["results"][0]["status"] == "uncertain"
        dispatcher.enqueue("p", EVENT, dry_run=False)
        assert dispatcher.dispatch("p", owner="w", dry_run=False)["results"] == []
        sender.assert_called_once()


def test_image_close_after_first_page_blocks_rest(setup_dispatcher, tmp_path):
    dispatcher, store, sender, state, manifest = image_dispatcher(setup_dispatcher, tmp_path)
    preview = dispatcher.preview_images(manifest)
    dispatcher.enqueue_images("p", "e", preview, approved_manifest_hash=preview.manifest_hash, dry_run=False)
    def close_after_send(*args):
        state["policy"] = replace(POLICY, active=False)
        return {"message_id": "om_mock"}
    dispatcher.image_sender.side_effect = close_after_send
    dispatcher.dispatch("p", owner="w", dry_run=False)
    dispatcher.image_sender.assert_called_once()
    assert list(store.rows.values())[1]["status"] == "pending"
