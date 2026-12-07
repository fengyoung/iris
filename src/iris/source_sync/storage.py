"""Filesystem and manifest boundary for SOURCE synchronisation."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import unicodedata
from pathlib import Path
from html import unescape
from typing import Any

from iris.core.exceptions import IrisValueError, SensitiveDocumentError
from iris.core.frontmatter import parse_frontmatter
from iris.ingest.scope import is_generated_relpath, is_ledger_path
from iris.wiki._sensitive import is_sensitive_path, is_sensitive_title


def valid_path(rel: str) -> None:
    if not rel or any(
        p in ("", ".", "..") or p.startswith(".") for p in rel.split("/")
    ):
        raise IrisValueError(f"不安全的同步路径：{rel!r}")
    if any(ord(c) < 32 or c in "\\:\x7f" for c in rel):
        raise IrisValueError(f"不支持的路径字符：{rel!r}")


def beneath(root: Path, rel: str) -> Path:
    valid_path(rel)
    if is_ledger_path(rel):
        raise IrisValueError(f"看板台账目录不同步：{rel}")
    path = root / rel
    if root.is_symlink() or path.resolve(strict=False) != root.resolve() / rel:
        raise IrisValueError(f"拒绝跟随符号链接：{rel}")
    return path


def excluded(rel: str) -> bool:
    if is_ledger_path(rel) or is_generated_relpath(rel):
        return True
    return Path(rel).name.casefold() == "_index.md" or is_sensitive_path(rel)


def check_title(markdown: str) -> None:
    fields, body = parse_frontmatter(markdown)
    title = fields.get('title', '')
    first = body.lstrip().split("\n", 1)[0]
    h1 = re.match(r"^#\s+(.+?)\s*#*$", first)
    legacy_title = re.match(r"^<title>([^<>]+)</title>$", first.strip())
    if (
        is_sensitive_title(title)
        or (h1 and is_sensitive_title(h1.group(1)))
        or (legacy_title and is_sensitive_title(unescape(legacy_title.group(1))))
    ):
        raise SensitiveDocumentError("文档标题命中敏感文档规则，禁止同步")


def in_scope(path: str, roots: tuple[str, ...]) -> bool:
    return any(path == r or path.startswith(r + "/") for r in roots)


def local_tree(root: Path, roots: tuple[str, ...]) -> dict[str, str]:
    if not root.is_dir() or root.is_symlink():
        raise IrisValueError("SOURCE 根目录不可用")
    tree: dict[str, str] = {}

    def walk(rel: str) -> None:
        tree[rel] = "dir"
        with os.scandir(root / rel) as entries:
            for entry in entries:
                child = rel + "/" + entry.name
                if entry.name.startswith("."):
                    continue
                if entry.is_symlink():
                    tree[child] = "blocked"
                elif entry.is_dir(follow_symlinks=False):
                    valid_path(child)
                    walk(child)
                elif entry.name.lower().endswith(".md") and entry.is_file(
                    follow_symlinks=False
                ):
                    valid_path(child)
                    tree[child] = "doc"
                else:
                    tree[child] = "unsupported"

    for rel in roots:
        path = beneath(root, rel)
        if path.is_dir():
            walk(rel)
        elif path.exists():
            raise IrisValueError(f"白名单根不是目录：{rel}")
    return tree


def check_collisions(paths: set[str]) -> None:
    seen: dict[str, str] = {}
    for path in paths:
        valid_path(path)
        key = unicodedata.normalize("NFC", path).casefold()
        if key in seen and seen[key] != path:
            raise IrisValueError(f"目录中存在 Mac 同名路径：{path} / {seen[key]}")
        seen[key] = path


def manifest_path(state_dir: Path, source: Path, space: str) -> Path:
    key = hashlib.sha256(f"{source.resolve()}\0{space}".encode()).hexdigest()
    return state_dir / (key + ".json")


def read_manifest(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"version": 1, "roots": [], "entries": {}}
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict) or data.get("version") != 1:
        raise IrisValueError("同步状态文件版本无效，拒绝重新初始化")
    if not isinstance(data.get("roots"), list) or not isinstance(
        data.get("entries"), dict
    ):
        raise IrisValueError("同步状态文件损坏，拒绝重新初始化")
    for r in data["roots"]:
        valid_path(r)
    for p, e in data["entries"].items():
        valid_path(p)
        if not isinstance(e, dict) or not all(
            isinstance(e.get(k), str) and e[k]
            for k in ("kind", "id", "revision", "digest")
        ):
            raise IrisValueError("同步基线缺失，拒绝覆盖")
    return data


def install_new(path: Path, data: bytes) -> None:
    """Atomic no-clobber publish on macOS, even if another writer just created it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".iris-") as temp:
        temp.write(data)
        temp.flush()
        os.fsync(temp.fileno())
        os.link(temp.name, path)
