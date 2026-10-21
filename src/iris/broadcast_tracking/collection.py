"""Read-only Lark collection. Persistence and coverage commits belong to callers."""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from iris.core.exceptions import IrisRuntimeError, IrisValueError


class CollectionError(IrisRuntimeError):
    """CLI failure carrying any successfully collected pages for recovery."""

    def __init__(self, message: str, *, partial: dict[str, Any] | None = None):
        super().__init__(message)
        self.partial = partial


def _content(message: dict[str, Any]) -> Any:
    body = message.get("body")
    value = body.get("content") if isinstance(body, dict) else None
    value = message.get("content", "") if value is None else value
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def canonical_revision_hash(message: dict[str, Any]) -> str:
    """Hash source evidence, excluding retrieval time and display enrichments."""
    fields = ("chat_id", "message_id", "create_time", "update_time", "deleted", "updated")
    canonical = {key: message[key] for key in fields if key in message}
    canonical["msg_type"] = message.get("msg_type", message.get("message_type", ""))
    canonical["content"] = _content(message)
    sender = message.get("sender") or {}
    canonical["sender"] = {k: sender[k] for k in ("id", "open_id", "sender_type", "id_type") if k in sender}
    encoded = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def extract_resource_refs(message: dict[str, Any]) -> list[dict[str, str]]:
    """Find structured post images and CLI markers, retaining their message ID."""
    message_id = message.get("message_id", "")
    if not isinstance(message_id, str) or not message_id:
        raise IrisValueError("resource extraction requires message_id")
    if message.get("msg_type") in {"sticker", "folder"}:
        return []
    found: dict[tuple[str, str], dict[str, str]] = {}

    def add(key: Any, kind: str) -> None:
        if isinstance(key, str) and re.fullmatch(r"(?:img|file)_[A-Za-z0-9_-]+", key):
            found[(key, kind)] = {"message_id": message_id, "key": key, "type": kind}

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            add(value.get("image_key"), "image")
            add(value.get("file_key"), "file")
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)
        elif isinstance(value, str):
            for match in re.finditer(r"!?\[[^\]]*\]\(((?:img|file)_[A-Za-z0-9_-]+)\)", value):
                key = match.group(1)
                add(key, "image" if key.startswith("img_") else "file")
    walk(_content(message))
    return list(found.values())


def _titles(value: Any) -> list[str]:
    if isinstance(value, dict):
        own = [value["title"]] if isinstance(value.get("title"), str) else []
        return own + [title for child in value.values() for title in _titles(child)]
    if isinstance(value, list):
        return [title for child in value for title in _titles(child)]
    return []


def match_source(message: dict[str, Any], source: dict[str, Any]) -> dict[str, Any]:
    """AND sender_ids/title_keywords/message_types filters; preview exclusions."""
    reasons = []
    sender = message.get("sender") or {}
    sender_id = sender.get("id", sender.get("open_id", ""))
    if source.get("sender_ids") and sender_id not in source["sender_ids"]:
        reasons.append("sender_id_mismatch")
    types = source.get("message_types", source.get("types", []))
    if types and message.get("msg_type", message.get("message_type")) not in types:
        reasons.append("message_type_mismatch")
    content = _content(message)
    titles = _titles(content)
    if isinstance(message.get("title"), str):
        titles.append(message["title"])
    if not titles and isinstance(content, str):
        titles = content.splitlines()[:1]
    if not titles and isinstance(content, dict) and isinstance(content.get("text"), str):
        titles = content["text"].splitlines()[:1]
    if source.get("title_keywords") and not any(
        term.casefold() in title.casefold() for term in source["title_keywords"] for title in titles
    ):
        reasons.append("title_mismatch")
    return {"matched": not reasons, "reasons": reasons}


def _iso(value: str | datetime) -> tuple[datetime, str]:
    try:
        parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    except ValueError as exc:
        raise IrisValueError("collection times must be ISO 8601 with timezone") from exc
    if not isinstance(parsed, datetime) or parsed.tzinfo is None or parsed.utcoffset() is None:
        raise IrisValueError("collection times require an explicit timezone")
    return parsed, parsed.isoformat()


def _pagination(response: dict[str, Any]) -> tuple[bool | None, str | None]:
    data = response["data"]
    meta = response.get("meta") or {}
    if not isinstance(meta, dict):
        raise CollectionError("invalid pagination metadata")
    pagination = meta.get("pagination") or {}
    if not isinstance(pagination, dict):
        raise CollectionError("invalid pagination metadata")
    more = data.get("has_more")
    complete = pagination.get("complete")
    if more is not None and not isinstance(more, bool):
        raise CollectionError("invalid has_more in Lark response")
    if complete is not None and not isinstance(complete, bool):
        raise CollectionError("invalid pagination.complete in Lark response")
    if more is not None and complete is not None and more == complete:
        raise CollectionError("contradictory pagination completeness")
    token = data.get("page_token") or pagination.get("next_token") or None
    if token is not None and not isinstance(token, str):
        raise CollectionError("invalid pagination cursor")
    return (not more if more is not None else complete), token


class LarkCollector:
    """Bounded explicit user-identity CLI adapter with no storage dependency."""

    def __init__(self, *, cwd: str | Path | None = None,
                 artifacts_root: str | Path = "data/broadcast_tracking/artifacts",
                 timeout: int = 60, max_resource_bytes: int = 20 * 1024 * 1024):
        self.cwd = Path(cwd or Path.cwd()).resolve()
        self.artifacts_root = (self.cwd / artifacts_root).resolve()
        if not self.artifacts_root.is_relative_to(self.cwd):
            raise IrisValueError("artifacts root must be inside cwd")
        if timeout <= 0 or max_resource_bytes <= 0:
            raise IrisValueError("timeout and resource byte limit must be positive")
        self.timeout = timeout
        self.max_resource_bytes = max_resource_bytes

    def _run(self, args: list[str]) -> dict[str, Any]:
        try:
            result = subprocess.run(
                ["lark-cli", "im", *args, "--as", "user", "--format", "json"],
                cwd=self.cwd, capture_output=True, text=True, timeout=self.timeout, shell=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise CollectionError(f"lark-cli timed out after {self.timeout}s") from exc
        except OSError as exc:
            raise CollectionError(f"lark-cli execution failed: {exc}") from exc
        if result.returncode != 0:
            raise CollectionError(f"lark-cli exit {result.returncode}: {result.stderr.strip() or result.stdout.strip()}")
        try:
            response = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            raise CollectionError("lark-cli returned invalid JSON") from exc
        if not isinstance(response, dict) or response.get("ok") is not True:
            error = response.get("error", response) if isinstance(response, dict) else response
            raise CollectionError(f"lark-cli unsuccessful response: {error}")
        if response.get("identity", "user") != "user":
            raise CollectionError("lark-cli returned a non-user identity")
        if not isinstance(response.get("data"), dict):
            raise CollectionError("lark-cli response is missing data object")
        return response

    def search_chats(self, query: str) -> list[dict[str, Any]]:
        if not isinstance(query, str) or not query.strip() or len(query) > 64:
            raise IrisValueError("chat query must contain 1–64 characters")
        response = self._run(["+chat-search", "--query", query, "--page-all", "--page-limit", "100"])
        chats = response["data"].get("chats")
        if not isinstance(chats, list) or not all(isinstance(chat, dict) for chat in chats):
            raise CollectionError("chat search response is missing chats")
        complete, _ = _pagination(response)
        if complete is not True:
            raise CollectionError("chat search pagination is incomplete or unverified")
        return chats

    def collect(self, chat_id: str, start: str | datetime, end: str | datetime,
                page_limit: int = 40, max_messages: int = 2000) -> dict[str, Any]:
        start_dt, start_iso = _iso(start)
        end_dt, end_iso = _iso(end)
        if start_dt >= end_dt:
            raise IrisValueError("collection start must precede end")
        if not isinstance(chat_id, str) or not chat_id or "," in chat_id:
            raise IrisValueError("collection requires a single chat_id")
        if type(page_limit) is not int or type(max_messages) is not int or min(page_limit, max_messages) <= 0:
            raise IrisValueError("page_limit and max_messages must be positive integers")
        errors: list[str] = []
        coverage: dict[str, Any] = {
            "chat_id": chat_id, "start": start_iso, "end": end_iso, "identity": "user",
            "pages": [], "count": 0, "next_cursor": None, "errors": errors, "complete": False,
        }
        output: dict[str, Any] = {"messages": [], "complete": False, "coverage": coverage, "errors": errors}
        cursor = None
        seen_cursors: set[str] = set()
        seen_revisions: set[tuple[str, str]] = set()
        for _ in range(page_limit):
            args = ["+messages-search", "--chat-id", chat_id, "--start", start_iso,
                    "--end", end_iso, "--page-size", str(min(50, max_messages - coverage["count"]))]
            if cursor is not None:
                args += ["--page-token", cursor]
            try:
                response = self._run(args)
                messages = response["data"].get("messages")
                if not isinstance(messages, list):
                    raise CollectionError("message response is missing messages")
                complete, next_cursor = _pagination(response)
                for message in messages:
                    if not isinstance(message, dict) or not message.get("message_id"):
                        raise CollectionError("message is missing message_id")
                    if message.get("chat_id", chat_id) != chat_id:
                        raise CollectionError("message belongs to a different chat")
                    raw = {**message, "chat_id": chat_id}
                    revision = canonical_revision_hash(raw)
                    key = (raw["message_id"], revision)
                    if key not in seen_revisions and len(output["messages"]) < max_messages:
                        output["messages"].append({**raw, "revision_hash": revision})
                        seen_revisions.add(key)
                coverage["count"] += len(messages)
                coverage["pages"].append({"cursor": cursor, "next_cursor": next_cursor,
                                          "count": len(messages), "complete": complete})
                coverage["next_cursor"] = next_cursor
            except CollectionError as exc:
                errors.append(str(exc))
                exc.partial = output
                raise
            if coverage["count"] > max_messages:
                errors.append("max_messages_exceeded")
                break
            if complete is True:
                output["complete"] = True
                break
            if complete is None:
                errors.append("pagination_status_missing")
                break
            if not next_cursor or next_cursor in seen_cursors:
                errors.append("pagination_cursor_missing_or_repeated")
                break
            if coverage["count"] >= max_messages:
                errors.append("max_messages_reached")
                break
            cursor = next_cursor
            seen_cursors.add(cursor)
        else:
            errors.append("page_limit_reached")
        coverage["complete"] = output["complete"]
        return output

    def download_resource(self, message_id: str, key: str, resource_type: str = "image") -> dict[str, Any]:
        """Validate downloads before exposing them. CLI has no transfer size cap;
        the byte limit is checked after transfer, and rejected files are removed.
        """
        if not re.fullmatch(r"om_[A-Za-z0-9_-]+", message_id):
            raise IrisValueError("resource requires an original om_ message_id")
        if resource_type not in {"image", "file"} or not re.fullmatch(r"(?:img|file)_[A-Za-z0-9_-]+", key):
            raise IrisValueError("invalid resource key or type")
        if (resource_type == "image") != key.startswith("img_"):
            raise IrisValueError("resource key/type mismatch")
        root = self.artifacts_root.resolve()
        if not root.is_relative_to(self.cwd) or root != self.artifacts_root:
            raise IrisValueError("artifacts root escaped cwd")
        try:
            root.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(prefix="resource-", suffix=".bin", dir=root, delete=False) as handle:
                target = Path(handle.name)
        except OSError as exc:
            raise CollectionError(f"resource directory failed: {exc}") from exc
        try:
            response = self._run(["+messages-resources-download", "--message-id", message_id,
                                  "--file-key", key, "--type", resource_type,
                                  "--output", str(target.relative_to(self.cwd))])
            saved = response["data"].get("saved_path")
            if not isinstance(saved, str) or (self.cwd / saved).resolve() != target:
                raise CollectionError("download saved_path differs from requested artifact")
            if target.is_symlink() or target.resolve() != target:
                raise CollectionError("download artifact must not be a symbolic link")
            size = target.stat().st_size
            if size <= 0 or size > self.max_resource_bytes:
                raise CollectionError(f"download size {size} violates resource byte limit {self.max_resource_bytes}")
            payload = target.read_bytes()
            mime = self._image_mime(target) if resource_type == "image" else "application/octet-stream"
            return {"message_id": message_id, "key": key, "type": resource_type,
                    "path": str(target.relative_to(self.cwd)), "mime_type": mime,
                    "size_bytes": size, "sha256": hashlib.sha256(payload).hexdigest()}
        except (CollectionError, OSError) as exc:
            # Exact unique path created above; unlink does not follow a symlink.
            target.unlink(missing_ok=True)
            if isinstance(exc, CollectionError):
                raise
            raise CollectionError(f"resource file failed: {exc}") from exc

    @staticmethod
    def _image_mime(path: Path) -> str:
        from PIL import Image, UnidentifiedImageError

        try:
            with Image.open(path) as image:
                mime = Image.MIME.get(image.format or "")
                image.verify()
        except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
            raise CollectionError(f"invalid resource image: {exc}") from exc
        if not mime or not mime.startswith("image/"):
            raise CollectionError("unrecognized resource image format")
        return mime
