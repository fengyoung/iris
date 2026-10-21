"""Application commands for the standalone project observer."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from iris.broadcast_tracking.notifications import OutboxDispatcher, aggregate_preview

from iris.core.exceptions import IrisValueError
from iris.broadcast_tracking.planning import plan_diff, validate_plan
from iris.broadcast_tracking.store import BroadcastStore


class ApplicationError(IrisValueError):
    """An application operation violates its project contract."""


class ObserverApplication:
    def __init__(self, root: Path, *, collector: Any = None,
                 delivery: Any = None, delivery_enabled: bool = False,
                 scheduling_enabled: bool = False):
        self.root = root.resolve()
        self.data_root = self.root / "data" / "broadcast_tracking"
        self.store = BroadcastStore(self.data_root / "observer.sqlite3")
        self.collector = collector
        self.delivery = delivery
        self.delivery_enabled = delivery_enabled
        self.scheduling_enabled = scheduling_enabled
        self.preview_delivery = OutboxDispatcher(
            self.store, policy_loader=self.notification_policy, artifacts_root=self.data_root / "artifacts", cwd=self.root)

    def close(self) -> None:
        self.store.close()

    def project(self, project_id: str) -> dict:
        row = self.store.get("projects", project_id)
        if not row:
            raise ApplicationError("Unknown project")
        return row

    def create_project(self, value: dict) -> dict:
        name = str(value.get("name", "")).strip()
        goals = value.get("goals", [])
        if isinstance(goals, str):
            goals = [goals]
        if not name or not goals or not all(isinstance(x, str) and x.strip() for x in goals):
            raise ApplicationError("Project name and goals are required")
        return self.store.create_project({"name": name, "goals": goals, "status": "active"})

    def state(self, project_id: str) -> dict:
        project = self.project(project_id)
        jobs = self.store.list_jobs(project_id)
        coverage = self.store.list_records("coverage", project_id)
        return {
            "project": project, "streams": self.store.list_records("streams", project_id),
            "draft": self.store.get("drafts", project_id),
            "plan": self.store.get_published_plan(project_id),
            "plans": self.store.list_records("plans", project_id),
            "issues": self.store.list_records("issues", project_id),
            "findings": self.store.list_records("findings", project_id),
            "facts": self.store.list_records("facts", project_id),
            "jobs": jobs[-100:], "outbox": self.store.list_records("outbox", project_id),
            "health": {"state": "not_run" if not jobs else jobs[-1]["status"],
                       "coverage": coverage, "scheduling_enabled": self.scheduling_enabled,
                       "real_delivery_enabled": self.delivery_enabled and self.delivery is not None},
        }

    def action(self, project_id: str, action: str, payload: dict, revision: int) -> Any:
        project = self.project(project_id)
        handlers = {
            "update_project": lambda: self._update_project(project, payload, revision),
            "add_stream": lambda: self._add_stream(project_id, payload),
            "save_draft": lambda: self._save_draft(project_id, payload, revision),
            "validate_plan": lambda: validate_plan(payload.get("plan", payload)).to_dict(),
            "publish_plan": lambda: self._publish(project_id, payload, revision),
            "update_issue": lambda: self._update_issue(project_id, payload),
            "cancel_job": lambda: self._cancel(project_id, payload),
            "preview_notifications": lambda: self.preview_notifications(project_id, payload),
            "preview_images": lambda: self.preview_images(project_id, payload),
            "send_images": lambda: self.send_images(project_id, payload),
            "retry_delivery": lambda: self.retry_delivery(project_id, payload),
        }
        if action in handlers:
            return handlers[action]()
        if action in {"run", "propose", "chat", "preview_source", "render_images"}:
            if project["payload"].get("status") != "active":
                raise ApplicationError("Project is paused or archived")
            if action == "run" and not self.store.get_published_plan(project_id):
                raise ApplicationError("Publish an observation plan before running")
            return {"job": self.store.enqueue_job(project_id, action, payload,
                                                  request_id=payload.get("request_id") or uuid4().hex)}
        raise ApplicationError("Unsupported project action")

    def notification_policy(self, project_id: str) -> dict:
        project = self.project(project_id)
        plan = self.store.get_published_plan(project_id)
        return {"status": project["payload"].get("status"),
                "plan": plan["payload"] if plan else {},
                "plan_version": f"{plan['id']}:{project['revision']}" if plan else ""}

    def _events(self, project_id: str, issue_id: str | None = None) -> list[dict]:
        rows = self.store.list_records("issues", project_id)
        if issue_id:
            rows = [row for row in rows if row["id"] == issue_id]
            if not rows:
                raise ApplicationError("Unknown issue")
        events = []
        for row in rows:
            value = row["payload"]
            objective = {k: v for k, v in value.items()
                         if k not in {"handling_state", "fact_ids", "evidence_refs", "updated_at"}}
            digest = hashlib.sha256(json.dumps(objective, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            events.append({"event_key": f"issue:{row['id']}:{digest}", "issue_id": row["id"],
                           "title": value.get("summary", value.get("id", "观察事项")),
                           "summary": "客观状态：" + str(value.get("status", "unknown"))})
        return events

    def preview_notifications(self, project_id: str, value: dict) -> dict:
        events = self._events(project_id, value.get("issue_id"))
        preview = aggregate_preview(events)
        return {**preview, "events": events, "delivery_enabled": self.delivery_enabled and self.delivery is not None}

    def _manifest(self, project_id: str, value: dict) -> dict:
        issue = self.store.get("issues", value.get("issue_id", ""))
        if not issue or issue["project_id"] != project_id:
            raise ApplicationError("Unknown issue")
        requested = value.get("manifest_path")
        if not isinstance(requested, str) or not requested:
            raise ApplicationError("manifest_path is required")
        registered = any(row["payload"].get("path") == requested
                         and row["payload"].get("issue_id") == issue["id"]
                         for row in self.store.list_records("artifacts", project_id))
        path = (self.root / requested).resolve()
        if not registered or not path.is_relative_to((self.data_root / "artifacts").resolve()):
            raise ApplicationError("Unknown project issue manifest")
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(manifest, dict) or manifest.get("manifest_path") != requested:
            raise ApplicationError("Invalid registered manifest")
        return manifest

    def preview_images(self, project_id: str, value: dict) -> dict:
        preview = self.preview_delivery.preview_images(self._manifest(project_id, value))
        result = preview.to_dict()
        # Only an actual server preview may authorize this manifest. Browser hashes
        # alone are insufficient, even when a caller can compute them locally.
        key = "image-preview:" + preview.manifest_hash
        if not self.store.find_by_key("coverage", project_id, key):
            self.store.put_record("coverage", {"kind": "image_preview", "manifest_hash": preview.manifest_hash,
                                  "issue_id": value["issue_id"]}, project_id=project_id, unique_key=key)
        return result

    def _require_delivery(self) -> Any:
        if not self.delivery_enabled or self.delivery is None:
            raise ApplicationError("Real delivery is disabled; preview remains available")
        return self.delivery

    def send_images(self, project_id: str, value: dict) -> dict:
        if value.get("dry_run", True) is not False:
            return self.preview_images(project_id, value)
        delivery = self._require_delivery()
        approved = value.get("approved_manifest_hash")
        previous = self.store.find_by_key("coverage", project_id, "image-preview:" + str(approved))
        if not previous or previous["payload"].get("issue_id") != value.get("issue_id"):
            raise ApplicationError("Preview images and approve their exact manifest hash first")
        preview = delivery.preview_images(self._manifest(project_id, value))
        queued = delivery.enqueue_images(project_id, "detail:" + value["issue_id"], preview,
                    approved_manifest_hash=approved, issue_id=value["issue_id"], dry_run=False)
        if queued["status"] != "queued":
            return queued
        return {**queued, "delivery": delivery.dispatch(project_id, owner="manual-images", dry_run=False)}

    def retry_delivery(self, project_id: str, value: dict) -> dict:
        row = self.store.get("outbox", value.get("outbox_id", ""))
        if not row or row["project_id"] != project_id:
            raise ApplicationError("Unknown delivery")
        if row["status"] != "failed":
            raise ApplicationError("Only a definite failed delivery can be retried")
        if value.get("dry_run", True) is not False:
            return {"status": "preview", "outbox": row}
        delivery = self._require_delivery()
        # Revalidate current plan before changing even a known failed row.
        from iris.broadcast_tracking.notifications import NotificationPolicy, policy_reason
        policy = NotificationPolicy.from_project(self.notification_policy(project_id))
        reason = policy_reason(policy, delivery.confirmed_self_id, delivery.clock())
        if reason or row["payload"].get("policy_fingerprint") != policy.fingerprint:
            raise ApplicationError("Current notification policy does not permit retry")
        self.store.retry_outbox(row["id"])
        return delivery.dispatch(project_id, owner="manual-retry", dry_run=False)

    def delivery_tick(self, *, now: datetime | None = None) -> dict:
        """Aggregate unseen objective issue events; persist a per-plan cooldown."""
        if not self.delivery_enabled or self.delivery is None:
            return {"enabled": False, "projects": []}
        from iris.broadcast_tracking.notifications import NotificationPolicy, policy_reason
        now = now or datetime.now(timezone.utc)
        result: dict[str, Any] = {"enabled": True, "projects": []}
        for project in self.store.list_records("projects"):
            pid = project["id"]
            policy = NotificationPolicy.from_project(self.notification_policy(pid))
            if policy_reason(policy, self.delivery.confirmed_self_id, now):
                continue
            cursor_key = "notification-cursor:" + policy.plan_version
            cursor = self.store.find_by_key("coverage", pid, cursor_key)
            data = cursor["payload"] if cursor else {}
            seen = set(data.get("event_keys", []))
            events = [e for e in self._events(pid) if e["event_key"] not in seen]
            due = now.timestamp() >= data.get("last_sent_at", 0) + policy.aggregation_minutes * 60
            if events and due:
                preview = aggregate_preview(events)
                key = hashlib.sha256(json.dumps(sorted(preview["event_keys"])).encode()).hexdigest()
                event = {"event_key": "aggregate:" + key, "title": f"{len(events)} 条观察更新", "summary": preview["text"]}
                with self.store.transaction():
                    queued = self.delivery.enqueue(pid, event, dry_run=False)
                    if queued["status"] == "queued":
                        self.store.put_record("coverage", {"kind": "notification_cursor",
                            "event_keys": sorted(seen | set(preview["event_keys"])), "last_sent_at": now.timestamp()},
                            record_id=cursor["id"] if cursor else None, project_id=pid, unique_key=cursor_key,
                            expected_revision=cursor["revision"] if cursor else None)
            result["projects"].append({"project_id": pid, **self.delivery.dispatch(pid, owner="notification-worker", dry_run=False)})
        return result

    def _update_project(self, project: dict, value: dict, revision: int) -> dict:
        if set(value) - {"name", "goals", "status"}:
            raise ApplicationError("Edit notification policy through a plan draft")
        if value.get("status", "active") not in {"active", "paused", "archived"}:
            raise ApplicationError("Invalid project status")
        return self.store.update_project(project["id"], {**project["payload"], **value}, revision)

    def _add_stream(self, project_id: str, value: dict) -> dict:
        if not value.get("chat_id"):
            raise ApplicationError("Select a chat first")
        clean = {k: v for k, v in value.items() if k != "id"}
        return self.store.create_stream(project_id, clean)

    def _save_draft(self, project_id: str, value: dict, revision: int) -> dict:
        proposed = value.get("plan", value)
        validation = validate_plan(proposed)
        if not validation.valid or validation.plan is None:
            return {"validation": validation.to_dict(), "saved": False}
        previous = self.store.get("drafts", project_id)
        plan = validation.plan.model_dump(mode="json")
        return {"draft": self.store.save_draft(project_id, plan, revision),
                "diff": plan_diff(previous["payload"] if previous else {}, plan),
                "saved": True}

    def _publish(self, project_id: str, value: dict, revision: int) -> dict:
        draft = self.store.get("drafts", project_id)
        if not draft:
            raise ApplicationError("Save a draft first")
        validation = validate_plan(draft["payload"])
        if not validation.valid:
            raise ApplicationError("Plan validation failed")
        return self.store.publish_plan(project_id, revision, value.get("expected_hash"))

    def _update_issue(self, project_id: str, value: dict) -> dict:
        row = self.store.get("issues", value.get("issue_id", ""))
        if not row or row["project_id"] != project_id:
            raise ApplicationError("Unknown issue")
        state = value.get("status")
        if state not in {"read", "tracking", "snoozed", "handled", "incorrect", "unread"}:
            raise ApplicationError("Invalid handling state")
        return self.store.put_record("issues", {**row["payload"], "handling_state": state},
                                     record_id=row["id"], project_id=project_id,
                                     expected_revision=value.get("expected_issue_revision"))

    def _cancel(self, project_id: str, value: dict) -> dict:
        row = self.store.get_job(value.get("job_id", ""))
        if not row or row["project_id"] != project_id:
            raise ApplicationError("Unknown job")
        result = self.store.cancel_job(row["id"])
        if result is None:
            raise ApplicationError("Unknown job")
        return result
