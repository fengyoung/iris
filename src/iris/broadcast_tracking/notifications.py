"""Fail-closed self-DM previews and lease-based outbox delivery.

Images have no real adapter: inject image_sender(user_id, image_bytes, key).
Senders return a non-empty confirmed receipt; only DefiniteDeliveryFailure is
retryable. No CLI runs until explicitly authorized dispatch uses text sender.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, time, timezone
from pathlib import Path
from typing import Any, Callable, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from iris.core.exceptions import IrisRuntimeError, IrisValueError
from iris.signals.delivery import send_lark


class DefiniteDeliveryFailure(IrisRuntimeError):
    """Transport confirms no message was sent; retry is safe."""


class OutboxStore(Protocol):
    """Atomic claims exclude sent/uncertain; expired in-flight means uncertain.

    Enqueue must not reset an existing dedup key. Finish uses lease fencing.
    """

    def enqueue_outbox(self, project_id: str, dedup_key: str, payload: dict,
                       issue_id: str | None = None) -> Any: ...

    def claim_outbox(self, owner: str, *, project_id: str, lease_seconds: int = 60,
                     now: float | None = None) -> Any: ...

    def finish_outbox(self, id: str, lease_token: str, status: str,
                      receipt: Any = None) -> Any: ...


def _canonical(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise IrisValueError("notification data must be finite JSON") from exc


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


@dataclass(frozen=True)
class NotificationPolicy:
    enabled: bool = False
    recipient_id: str = ""
    recipient_confirmed: bool = False
    active: bool = False
    paused: bool = False
    timezone: str = "Asia/Shanghai"
    quiet_start: str = ""
    quiet_end: str = ""
    aggregation_minutes: int = 30
    plan_version: str = ""

    @classmethod
    def from_project(cls, project: Any) -> NotificationPolicy:
        if isinstance(project, cls):
            return project
        if not isinstance(project, dict):
            return cls()
        plan = project.get("plan", {})
        if hasattr(plan, "model_dump"):
            plan = plan.model_dump()
        if not isinstance(plan, dict):
            return cls()
        config = plan.get("notification", {})
        if not isinstance(config, dict):
            return cls()
        quiet = config.get("quiet_hours") or {}
        if not isinstance(quiet, dict):
            return cls()
        return cls(
            enabled=config.get("mode") == "self_dm",
            recipient_id=config.get("recipient_id") or "",
            recipient_confirmed=config.get("recipient_confirmed") is True,
            active=project.get("status") == "active",
            paused=config.get("paused", False) is not False,
            timezone=plan.get("timezone", "Asia/Shanghai"),
            quiet_start=quiet.get("start", ""), quiet_end=quiet.get("end", ""),
            aggregation_minutes=config.get("aggregation_minutes", 30),
            plan_version=str(project.get("plan_version", project.get("version", ""))),
        )

    @property
    def fingerprint(self) -> str:
        return _digest(self.__dict__)


def in_quiet_hours(policy: NotificationPolicy, now: datetime) -> bool:
    if now.tzinfo is None:
        raise IrisValueError("timezone-aware now required")
    try:
        local = now.astimezone(ZoneInfo(policy.timezone)).time().replace(tzinfo=None)
        if not policy.quiet_start and not policy.quiet_end:
            return False
        if any(not isinstance(v, str) or len(v) != 5 for v in (policy.quiet_start, policy.quiet_end)):
            raise ValueError("quiet hours must use HH:MM")
        start, end = (time.fromisoformat(v) for v in (policy.quiet_start, policy.quiet_end))
    except (ValueError, TypeError, ZoneInfoNotFoundError) as exc:
        raise IrisValueError("invalid notification timezone or quiet hours") from exc
    return start <= local < end if start < end else local >= start or local < end


def policy_reason(policy: NotificationPolicy, confirmed_self_id: str, now: datetime) -> str:
    if not policy.active:
        return "plan_inactive"
    if not policy.enabled or policy.paused:
        return "policy_disabled"
    if not (isinstance(confirmed_self_id, str) and confirmed_self_id.startswith("ou_")
            and policy.recipient_confirmed is True and policy.recipient_id == confirmed_self_id):
        return "self_identity_unconfirmed"
    try:
        return "quiet_hours" if in_quiet_hours(policy, now) else ""
    except IrisValueError:
        return "invalid_policy"


def event_dedup_key(project_id: str, event_key: str, *, kind: str = "text", page_hash: str = "") -> str:
    if not project_id or not event_key:
        raise IrisValueError("project_id and stable event_key required")
    return _digest([project_id, event_key, kind, page_hash])[:40]


def _short(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    # Text transport uses markdown; prevent resource expansion and mention markup.
    text = text.replace("!", "！").replace("<", "＜").replace(">", "＞")
    return text if len(text) <= limit else text[:limit - 1] + "…"


def render_notification(event: dict, *, max_chars: int = 600) -> str:
    if max_chars < 80:
        raise IrisValueError("max_chars must be at least 80")
    lines = [f"【播报观察】{_short(event.get('title', '观察更新'), 100)}",
             _short(event.get("summary", event.get("conclusion", "")), 280)]
    if event.get("action"):
        lines.append("建议：" + _short(event["action"], 120))
    if event.get("issue_id"):
        lines.append("事项：" + _short(event["issue_id"], 60))
    return "\n".join(filter(None, lines))[:max_chars]


def aggregate_preview(events: list[dict], *, max_items: int = 5) -> dict:
    if max_items < 1:
        raise IrisValueError("max_items must be positive")
    unique: dict[str, dict] = {}
    for event in events:
        key = event.get("event_key")
        if not isinstance(key, str) or not key:
            raise IrisValueError("every preview event needs a stable event_key")
        unique.setdefault(key, event)
    rows = list(unique.values())
    text = "\n\n".join(render_notification(event) for event in rows[:max_items])
    if len(rows) > max_items:
        text += f"\n另有 {len(rows) - max_items} 条待查看。"
    return {"status": "preview", "text": text, "event_keys": list(unique),
            "count": len(rows), "omitted": max(0, len(rows) - max_items)}


@dataclass(frozen=True)
class ImageManifestPreview:
    """Immutable serialized copy, detached from mutable caller dictionaries."""

    manifest_json: str
    manifest_hash: str

    def to_dict(self) -> dict:
        return {"status": "preview", "manifest_hash": self.manifest_hash,
                "manifest": json.loads(self.manifest_json)}


class OutboxDispatcher:
    def __init__(self, store: OutboxStore, *, policy_loader: Callable[[str], Any],
                 confirmed_self_id: str = "", sender: Callable = send_lark,
                 image_sender: Callable | None = None, artifacts_root: str | Path | None = None,
                 cwd: str | Path | None = None, clock: Callable[[], datetime] | None = None):
        self.store, self.policy_loader = store, policy_loader
        self.confirmed_self_id, self.sender, self.image_sender = confirmed_self_id, sender, image_sender
        self.cwd = Path(cwd or Path.cwd()).resolve()
        self.artifacts_root = (self.cwd / artifacts_root).resolve() if artifacts_root is not None else None
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def _policy(self, project_id: str) -> NotificationPolicy:
        return NotificationPolicy.from_project(self.policy_loader(project_id))

    def _path(self, value: str) -> Path:
        if self.artifacts_root is None:
            raise IrisValueError("artifact root required")
        path = (self.cwd / value).resolve()
        if not path.is_relative_to(self.artifacts_root) or not path.is_file():
            raise IrisValueError("image artifact escaped root or is missing")
        return path

    def _verify_manifest(self, manifest: dict) -> list[bytes]:
        if not isinstance(manifest, dict) or not manifest.get("pages"):
            raise IrisValueError("image manifest requires pages")
        stored = json.loads(self._path(manifest["manifest_path"]).read_text(encoding="utf-8"))
        if _canonical(stored) != _canonical(manifest):
            raise IrisValueError("image manifest changed since preview")
        snapshot = self._path(manifest["snapshot_path"]).read_bytes()
        if hashlib.sha256(snapshot).hexdigest() != manifest["snapshot_hash"]:
            raise IrisValueError("image snapshot hash mismatch")
        images = []
        for index, page in enumerate(manifest["pages"], 1):
            if page.get("page") != index:
                raise IrisValueError("image manifest pages must be contiguous")
            content = self._path(page["path"]).read_bytes()
            if hashlib.sha256(content).hexdigest() != page["sha256"]:
                raise IrisValueError("image page hash mismatch")
            images.append(content)
        return images

    def preview_images(self, manifest: dict) -> ImageManifestPreview:
        encoded = _canonical(manifest)
        self._verify_manifest(json.loads(encoded))
        return ImageManifestPreview(encoded, _digest(json.loads(encoded)))

    def enqueue(self, project_id: str, event: dict, *, dry_run: bool = True) -> dict:
        preview = aggregate_preview([event])
        policy = self._policy(project_id)
        reason = policy_reason(policy, self.confirmed_self_id, self.clock())
        if dry_run or reason:
            return {**preview, "reason": reason or "dry_run"}
        key = event_dedup_key(project_id, event["event_key"])
        payload = {"kind": "text", "text": preview["text"], "recipient_id": policy.recipient_id,
                   "policy_fingerprint": policy.fingerprint}
        row = self.store.enqueue_outbox(project_id, key, payload, issue_id=event.get("issue_id"))
        return {"status": "queued", "dedup_key": key, "row": row}

    def enqueue_images(self, project_id: str, event_key: str, preview: ImageManifestPreview,
                       *, approved_manifest_hash: str, issue_id: str | None = None,
                       dry_run: bool = True) -> dict:
        manifest = json.loads(preview.manifest_json)
        if approved_manifest_hash != preview.manifest_hash or _digest(manifest) != preview.manifest_hash:
            raise IrisValueError("explicit approval must match the previewed manifest hash")
        self._verify_manifest(manifest)
        policy = self._policy(project_id)
        reason = policy_reason(policy, self.confirmed_self_id, self.clock())
        if dry_run or reason:
            return {**preview.to_dict(), "reason": reason or "dry_run"}
        rows = []
        for page in manifest["pages"]:
            key = event_dedup_key(project_id, event_key, kind="image",
                                  page_hash=f"{preview.manifest_hash}:{page['page']}:{page['sha256']}")
            payload = {"kind": "image", "manifest": manifest, "manifest_hash": preview.manifest_hash,
                       "page": page["page"], "recipient_id": policy.recipient_id,
                       "policy_fingerprint": policy.fingerprint}
            rows.append(self.store.enqueue_outbox(project_id, key, payload, issue_id=issue_id))
        return {"status": "queued", "pages": rows, "manifest_hash": preview.manifest_hash}

    def dispatch(self, project_id: str, *, owner: str, dry_run: bool = True, limit: int = 20) -> dict:
        policy = self._policy(project_id)
        reason = policy_reason(policy, self.confirmed_self_id, self.clock())
        if dry_run or reason:
            return {"status": "preview", "reason": reason or "dry_run", "results": []}
        results = []
        for _ in range(max(0, limit)):
            current = self._policy(project_id)
            if policy_reason(current, self.confirmed_self_id, self.clock()):
                break
            # Image identity/upload/send each have a 45-second bound; include
            # artifact verification and persistence overhead within the lease.
            row = self.store.claim_outbox(owner, project_id=project_id, lease_seconds=180)
            if not row:
                break
            result = self._deliver(project_id, row)
            results.append(result)
            if result["status"] == "failed":
                break
        return {"status": "dispatched", "results": results}

    def _deliver(self, project_id: str, row: dict) -> dict:
        payload = row["payload"]
        policy = self._policy(project_id)
        reason = policy_reason(policy, self.confirmed_self_id, self.clock())
        if row.get("project_id", project_id) != project_id:
            reason = "project_mismatch"
        if (payload.get("policy_fingerprint") != policy.fingerprint
                or payload.get("recipient_id") != policy.recipient_id):
            reason = "stale_policy"
        if reason:
            self.store.finish_outbox(row["id"], row["lease_token"], "suppressed", receipt={"reason": reason})
            return {"id": row["id"], "status": "suppressed", "reason": reason}
        try:
            receipt = self._send(project_id, payload, row)
            if not receipt:
                raise IrisRuntimeError("sender returned no confirmed receipt")
        except DefiniteDeliveryFailure as exc:
            status, receipt = "failed", {"error": str(exc)}
        except Exception as exc:
            # Transport/plugin boundary: unknown failure may already be delivered.
            # Persist uncertainty, never silently return it to pending.
            status, receipt = "uncertain", {"error": str(exc)}
        else:
            status = "sent"
        self.store.finish_outbox(row["id"], row["lease_token"], status, receipt=receipt)
        return {"id": row["id"], "status": status}

    def _authorize_send(self, project_id: str, payload: dict) -> None:
        policy = self._policy(project_id)
        if (policy_reason(policy, self.confirmed_self_id, self.clock())
                or payload.get("policy_fingerprint") != policy.fingerprint):
            raise DefiniteDeliveryFailure("policy revoked before transport call")

    def _send(self, project_id: str, payload: dict, row: dict) -> Any:
        key = row.get("dedup_key", row["id"])
        if payload.get("kind") == "text":
            self._authorize_send(project_id, payload)
            return self.sender(payload["recipient_id"], payload["text"], key)
        if payload.get("kind") != "image":
            raise DefiniteDeliveryFailure("unsupported notification kind")
        if self.image_sender is None:
            raise DefiniteDeliveryFailure("real image adapter not connected; inject image_sender")
        try:
            manifest = payload["manifest"]
            if _digest(manifest) != payload["manifest_hash"]:
                raise IrisValueError("manifest hash mismatch")
            images = self._verify_manifest(manifest)
            content = images[payload["page"] - 1]
        except (OSError, ValueError, KeyError, TypeError, IndexError, IrisValueError) as exc:
            raise DefiniteDeliveryFailure(str(exc)) from exc
        self._authorize_send(project_id, payload)
        return self.image_sender(payload["recipient_id"], content, key)
