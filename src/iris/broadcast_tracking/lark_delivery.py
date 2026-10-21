"""Bot-only image transport. Construction never contacts Lark.

CLI contracts verified against lark-cli 1.0.96 local help/schema: images.create
uploads ``image=<cwd-relative path>``; +messages-send --image accepts image_key.
The native im.messages.create command is unavailable in that CLI, so the
supported shortcut supplies its native message-create UUID via idempotency-key.
"""
from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable, Mapping
from uuid import NAMESPACE_URL, uuid5

from iris.core.exceptions import IrisRuntimeError
from iris.broadcast_tracking.notifications import DefiniteDeliveryFailure


class UncertainDelivery(IrisRuntimeError):
    """Message may already be delivered; outbox must not automatically retry."""


def _object(text: str) -> dict:
    try:
        value = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise UncertainDelivery("Lark returned invalid JSON") from exc
    if not isinstance(value, dict):
        raise UncertainDelivery("Lark returned a non-object JSON envelope")
    return value


class LarkImageSender:
    """Use trusted Iris settings, never a browser-supplied profile or app id.

    ``settings`` uses the same feishu_profile/feishu_app_id keys as signals.
    Unlike signals, a configured app id is mandatory. The dispatcher separately
    enforces confirmed self identity and explicit notification enablement.
    """

    def __init__(self, settings: Mapping[str, Any], *, runner: Callable = subprocess.run):
        self.profile = settings.get("feishu_profile", "")
        self.expected_app_id = settings.get("feishu_app_id", "")
        self.runner = runner
        if not isinstance(self.expected_app_id, str) or not self.expected_app_id.strip():
            raise DefiniteDeliveryFailure("Iris feishu_app_id must be configured")
        if not isinstance(self.profile, str):
            raise DefiniteDeliveryFailure("invalid Iris feishu_profile")

    def _run(self, args: list[str], *, cwd: str, phase: str) -> dict:
        prefix = ["lark-cli"] + (["--profile", self.profile] if self.profile else [])
        try:
            result = self.runner(prefix + args, cwd=cwd, capture_output=True, text=True,
                                 timeout=45, check=False)
        except (OSError, subprocess.SubprocessError) as exc:
            if phase != "send":
                raise DefiniteDeliveryFailure(f"{phase} failed before message creation") from exc
            raise UncertainDelivery("message command interrupted; verify delivery manually") from exc
        # A validated explicit CLI rejection is known failure; any malformed or
        # unclassified transport result after send remains uncertain.
        if result.returncode:
            try:
                error = _object(result.stderr)
            except UncertainDelivery as exc:
                if phase != "send":
                    raise DefiniteDeliveryFailure(f"{phase} command failed") from exc
                raise
            kind = error.get("error", {}).get("type") if isinstance(error.get("error"), dict) else None
            known = {"validation", "authorization", "authentication", "permission", "confirmation_required"}
            if phase != "send" or (error.get("ok") is False and kind in known):
                raise DefiniteDeliveryFailure(f"Lark rejected {phase}: {kind or 'command failure'}")
            raise UncertainDelivery("Lark message failure has no definitive rejection")
        try:
            envelope = _object(result.stdout)
        except UncertainDelivery as exc:
            if phase != "send":
                raise DefiniteDeliveryFailure(f"{phase} returned invalid JSON") from exc
            raise
        if phase == "identity":
            return envelope
        if envelope.get("ok") is not True or envelope.get("identity") != "bot":
            if phase != "send":
                raise DefiniteDeliveryFailure("upload did not confirm bot identity")
            raise UncertainDelivery("message response did not confirm bot success")
        data = envelope.get("data")
        if not isinstance(data, dict):
            if phase != "send":
                raise DefiniteDeliveryFailure("upload response missing data")
            raise UncertainDelivery("message response missing receipt data")
        return data

    def __call__(self, user_id: str, image_bytes: bytes, dedup_key: str) -> dict:
        if not isinstance(user_id, str) or not user_id.startswith("ou_"):
            raise DefiniteDeliveryFailure("image recipient must be an open_id")
        if not isinstance(image_bytes, bytes) or not 0 < len(image_bytes) <= 10 * 1024 * 1024:
            raise DefiniteDeliveryFailure("image must contain 1..10 MB of bytes")
        if not isinstance(dedup_key, str) or not dedup_key:
            raise DefiniteDeliveryFailure("stable image dedup key required")
        # TemporaryDirectory is the cwd because CLI forbids absolute file paths.
        with tempfile.TemporaryDirectory(prefix="iris-lark-image-") as directory:
            identity = self._run(["whoami", "--as", "bot"], cwd=directory, phase="identity")
            if identity.get("appId") != self.expected_app_id:
                raise DefiniteDeliveryFailure("configured Iris bot app identity mismatch")
            image_path = Path(directory) / "page.png"
            image_path.write_bytes(image_bytes)
            uploaded = self._run(["im", "images", "create", "--as", "bot", "--format", "json",
                                  "--data", json.dumps({"image_type": "message"}),
                                  "--file", "image=./page.png"], cwd=directory, phase="upload")
            image_key = uploaded.get("image_key")
            if not isinstance(image_key, str) or not image_key.startswith("img_"):
                raise DefiniteDeliveryFailure("image upload returned no image_key")
            # Stable 36-character UUID, scoped to bot, recipient and event page.
            key = str(uuid5(NAMESPACE_URL, json.dumps(
                ["iris:broadcast-image", self.expected_app_id, user_id, dedup_key], separators=(",", ":"))))
            receipt = self._run(["im", "+messages-send", "--as", "bot", "--format", "json",
                                 "--user-id", user_id, "--image", image_key,
                                 "--idempotency-key", key], cwd=directory, phase="send")
            message_id = receipt.get("message_id")
            if not isinstance(message_id, str) or not message_id.startswith("om_"):
                raise UncertainDelivery("message creation returned no explicit message_id")
            return {"message_id": message_id, "image_key": image_key, "uuid": key}
