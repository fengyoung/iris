"""Durable, bounded image extraction through the Iris model router."""
from __future__ import annotations

import base64
import hashlib
import json
import time
from pathlib import Path
from typing import Any, Callable

from iris.core.exceptions import IrisValueError
from iris.llm import LLMProviderError


class ExtractionInputError(IrisValueError):
    """The source cannot safely be submitted for extraction."""


class ImageExtractor:
    """Each reservation consumes budget even if the process dies mid-request.

    Store owns the atomic three-attempt limit. Results are never silently repaired
    by an additional model request. Validation warnings are preserved as evidence.
    """

    def __init__(self, service: Any, store: Any, *, max_bytes: int = 20_000_000):
        self.service = service
        self.store = store
        self.max_bytes = max_bytes

    def extract(
        self, job_id: str, image_id: str, path: Path, *, mime_type: str,
        prompt: str, validate: Callable[[dict], dict],
        cancelled: Callable[[], bool] = lambda: False,
    ) -> dict:
        if mime_type not in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
            raise ExtractionInputError("Unsupported image MIME type")
        if not path.is_file() or path.stat().st_size > self.max_bytes:
            raise ExtractionInputError("Image missing or exceeds configured size limit")
        content = path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        context = {"input_type": "multimodal", "task_type": "broadcast_image_extraction",
                   "complexity": "complex", "source": "broadcast_tracking"}
        candidates = self.service.routing_candidates(context, multimodal=True)
        attempts = self.store.list_attempts(job_id, image_id)
        for attempt in attempts:
            result = attempt.get("result", {})
            if attempt.get("status") == "succeeded" and result:
                return result
        used = {(a.get("payload", {}).get("role"),
                 a.get("payload", {}).get("model_id")) for a in attempts}
        parts = [{"type": "text", "text": prompt},
                 {"type": "image_url", "image_url": {
                     "url": f"data:{mime_type};base64," + base64.b64encode(content).decode()}}]
        for candidate in candidates:
            if cancelled():
                return {"status": "cancelled", "image_id": image_id}
            identity = candidate["role"], candidate["model_id"]
            if identity in used:
                continue
            if len(attempts) >= 3:
                break
            attempt = self.store.reserve_attempt(job_id, image_id,
                                                 {**candidate, "sha256": digest})
            started = time.monotonic()
            result = self._call(candidate, parts, context, validate)
            result.update(image_id=image_id, sha256=digest,
                          elapsed_seconds=round(time.monotonic() - started, 3),
                          candidate=candidate)
            status = "succeeded" if result["status"] == "validated" else "failed"
            self.store.finish_attempt(attempt["id"], status=status, result=result)
            attempts.append(attempt)
            used.add(identity)
            if status == "succeeded":
                return result
        return {"status": "blocked", "image_id": image_id,
                "reason": "attempt_budget_exhausted" if len(attempts) >= 3 else "no_available_model",
                "attempt_count": len(attempts)}

    def _call(self, candidate: dict, parts: list, context: dict,
              validate: Callable[[dict], dict]) -> dict:
        try:
            # Omit temperature: some image providers reject even temperature=0.
            text = self.service.generate_multimodal_as(
                candidate["role"], candidate["model_id"], parts,
                route_context=context, max_tokens=4000, max_retries=0,
            )
            clean = text.strip()
            if clean.startswith("```"):
                clean = clean.split("\n", 1)[1].rsplit("```", 1)[0]
            value = json.loads(clean)
            if not isinstance(value, dict):
                return {"status": "failed", "reason": "json_object_required"}
            validation = validate(value)
            usable = validation.get("counts_usable", validation.get("valid", False))
            return {"status": "validated" if usable else "failed", "data": value,
                    "validation": validation, "reason": None if usable else "field_validation"}
        except LLMProviderError:
            # Provider error strings may contain endpoint diagnostics: expose only type.
            return {"status": "failed", "reason": "provider_error"}
        except (json.JSONDecodeError, IndexError, TypeError, ValueError) as exc:
            return {"status": "failed", "reason": "invalid_output", "error_type": type(exc).__name__}
