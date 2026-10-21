"""Deterministic, paginated detail images from verified immutable snapshots.

No model inference, external resource fetching, or message delivery occurs here.
PyMuPDF supplies a bundled CJK font, avoiding a mandatory Pillow dependency.
"""
from __future__ import annotations

import hashlib
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from iris.core.exceptions import IrisRuntimeError, IrisValueError

RENDER_VERSION = "broadcast-detail-v1"
WIDTH, HEIGHT = 1080, 1920
MARGIN = 72
BOTTOM = 1780
BODY_SIZE = 36
LINE_HEIGHT = 56


class ImageRenderError(IrisRuntimeError):
    """Font, renderer, or artifact publication failed."""


def _canonical(value: Any) -> bytes:
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                          allow_nan=False).encode("utf-8")
    except (ValueError, TypeError) as exc:
        raise IrisValueError("snapshot must contain finite JSON values") from exc


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise IrisValueError(f"{name} must be non-empty text")
    if any(ord(c) < 32 and c not in "\n\t\r" for c in value):
        raise IrisValueError(f"{name} contains unsupported control characters")
    return value.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")


def _texts(value: Any, name: str) -> list[str]:
    if not isinstance(value, list):
        raise IrisValueError(f"{name} must be a list of text")
    return [_text(item, name) for item in value]


class DetailImageRenderer:
    """Render a caller-verified snapshot to a new immutable artifact generation.

    ``verified=True`` or ``status='validated'`` is required. First-page title,
    conclusion, and qualifications must fit together; oversized summaries fail
    explicitly. All other text wraps at fixed readable font size across pages.
    Failed generations have no manifest and must not be exposed by callers.
    """

    def __init__(self, *, artifacts_root: str | Path, cwd: str | Path | None = None,
                 font_path: str | Path | None = None, max_text_chars: int = 100000,
                 max_pages: int = 50):
        self.cwd = Path(cwd or Path.cwd()).resolve()
        self.root = (self.cwd / artifacts_root).resolve()
        if not self.root.is_relative_to(self.cwd):
            raise IrisValueError("image artifacts root must be inside cwd")
        if type(max_text_chars) is not int or type(max_pages) is not int or min(max_text_chars, max_pages) < 1:
            raise IrisValueError("image limits must be positive integers")
        self.font_path = Path(font_path).resolve() if font_path is not None else None
        self.max_text_chars = max_text_chars
        self.max_pages = max_pages

    def _font(self):
        try:
            import fitz
        except ImportError as exc:
            raise ImageRenderError("PyMuPDF is required for detail images") from exc
        try:
            font = fitz.Font(fontfile=str(self.font_path)) if self.font_path else fitz.Font("cjk")
        except (RuntimeError, ValueError, OSError, fitz.mupdf.FzErrorBase) as exc:
            raise ImageRenderError(f"Cannot load detail image font: {exc}") from exc
        return fitz, font

    def _prepare(self, snapshot: dict[str, Any]) -> tuple[dict[str, Any], bytes, list[tuple[str, str]]]:
        encoded = _canonical(snapshot)
        frozen = json.loads(encoded)
        if not isinstance(frozen, dict) or not (frozen.get("verified") is True or frozen.get("status") == "validated"):
            raise IrisValueError("detail images require a verified snapshot")
        title = _text(frozen.get("title"), "title")
        conclusion = _text(frozen.get("conclusion"), "conclusion")
        qualifications = _texts(frozen.get("qualifications", []), "qualifications")
        warnings = _texts(frozen.get("warnings", []), "warnings")
        sections = frozen.get("sections", [])
        if not isinstance(sections, list) or not all(isinstance(section, dict) for section in sections):
            raise IrisValueError("sections must be a list of title/text objects")
        blocks = [("title", title), ("heading", "结论"), ("body", conclusion)]
        for qualification in qualifications:
            blocks += [("heading", "适用条件 / 限定"), ("body", qualification)]
        # Warnings can qualify the conclusion; they must be visible on page one.
        for warning in warnings:
            blocks += [("heading", "注意"), ("body", warning)]
        blocks.append(("page_break", ""))
        for section in sections:
            blocks += [("heading", _text(section.get("title"), "section title")),
                       ("body", _text(section.get("text"), "section text"))]
        evidence = _texts(frozen.get("evidence", []), "evidence")
        if evidence:
            blocks.append(("heading", "证据与来源"))
            blocks.extend(("body", item) for item in evidence)
        if sum(len(text) for _, text in blocks) > self.max_text_chars:
            raise IrisValueError("snapshot exceeds text limit; shorten explicitly without dropping qualifications")
        return frozen, encoded, blocks

    @staticmethod
    def _wrap(text: str, font: Any, size: int) -> list[str]:
        lines: list[str] = []
        for paragraph in text.split("\n"):
            current = ""
            width = 0.0
            for char in paragraph:
                if not char.isspace() and not font.has_glyph(ord(char)):
                    raise ImageRenderError(f"font cannot render character U+{ord(char):04X}")
                advance = font.text_length(char, fontsize=size)
                if advance > WIDTH - 2 * MARGIN:
                    raise ImageRenderError("font glyph exceeds available image width")
                if current and width + advance > WIDTH - 2 * MARGIN:
                    lines.append(current)
                    current, width = "", 0.0
                current += char
                width += advance
            lines.append(current)
        return lines

    def _layout(self, blocks: list[tuple[str, str]], font: Any) -> list[list[dict[str, Any]]]:
        pages: list[list[dict[str, Any]]] = [[]]
        y = 130
        summary = True
        for kind, text in blocks:
            if kind == "page_break":
                summary = False
                continue
            # The first detail block always starts a new page.
            if not summary and len(pages) == 1:
                pages.append([])
                y = 130
            size = 48 if kind == "title" else (40 if kind == "heading" else BODY_SIZE)
            lines = self._wrap(text, font, size)
            if kind == "heading" and y + 2 * LINE_HEIGHT > BOTTOM and not summary:
                pages.append([])
                y = 130
            for line in lines:
                if y + LINE_HEIGHT > BOTTOM:
                    if summary:
                        raise IrisValueError("conclusion and qualifications do not fit the first page; revise summary explicitly")
                    pages.append([])
                    y = 130
                pages[-1].append({"text": line, "size": size, "y": y, "kind": kind})
                y += LINE_HEIGHT if size < 48 else 70
            y += 22
        if len(pages) > self.max_pages:
            raise IrisValueError("snapshot exceeds page limit; no content was truncated")
        return pages

    def render(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        frozen, encoded, blocks = self._prepare(snapshot)
        fitz, font = self._font()
        pages = self._layout(blocks, font)
        digest = hashlib.sha256(encoded).hexdigest()
        if self.root.resolve() != self.root or not self.root.is_relative_to(self.cwd):
            raise IrisValueError("image artifacts root escaped cwd")
        generation = self.root / f"generation-{uuid.uuid4().hex}"
        try:
            generation.mkdir(parents=True, exist_ok=False)
            (generation / "snapshot.json").write_bytes(encoded)
            manifest: dict[str, Any] = {
                "snapshot_hash": digest, "render_version": RENDER_VERSION,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "snapshot_path": str((generation / "snapshot.json").relative_to(self.cwd)),
                "manifest_path": str((generation / "manifest.json").relative_to(self.cwd)),
                "font": font.name, "font_sha256": hashlib.sha256(font.buffer).hexdigest(),
                "warnings": frozen.get("warnings", []), "pages": [],
            }
            for index, lines in enumerate(pages, 1):
                path = generation / f"page-{index:03d}.png"
                with fitz.open() as document:
                    page = document.new_page(width=WIDTH, height=HEIGHT)
                    page.draw_rect(page.rect, fill=(0.97, 0.98, 1), color=None)
                    page.draw_rect(fitz.Rect(0, 0, WIDTH, 22), fill=(0.12, 0.32, 0.55), color=None)
                    writer = fitz.TextWriter(page.rect)
                    for line in lines:
                        writer.append((MARGIN, line["y"]), line["text"], font=font, fontsize=line["size"])
                    writer.append((MARGIN, 1850), f"{index} / {len(pages)}  |  {digest[:16]}",
                                  font=font, fontsize=24)
                    writer.write_text(page, color=(0.10, 0.15, 0.22))
                    page.get_pixmap(alpha=False).save(str(path))
                manifest["pages"].append({
                    "path": str(path.relative_to(self.cwd)), "page": index,
                    "width": WIDTH, "height": HEIGHT, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                    "text": "\n".join(line["text"] for line in lines),
                })
            pending = generation / "manifest.pending"
            with pending.open("xb") as stream:
                stream.write(_canonical(manifest))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(pending, generation / "manifest.json")
        except (OSError, RuntimeError, ValueError, fitz.mupdf.FzErrorBase) as exc:
            raise ImageRenderError(f"detail image generation failed: {exc}") from exc
        return manifest
