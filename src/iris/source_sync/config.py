"""Independent SOURCE sync policy; nothing here reads or updates Iris memory."""
from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from iris.config.loader import ConfigError, load_env_file
from iris.ingest.scope import LEDGER_DIR, normalize


@dataclass(frozen=True)
class SyncConfig:
    enabled: bool
    space_id: str
    allowlist: tuple[str, ...]
    source_root: Path
    pic_root: Path
    state_dir: Path
    homepage_url: str = ""


def validate_relative(value: object) -> str:
    """Literal POSIX relative path, never a glob, hidden path or Windows alias."""
    if not isinstance(value, str) or not value or value != value.strip():
        raise ConfigError("路径必须是非空的 SOURCE 相对路径")
    parts = value.split("/")
    if (any(not p or p.startswith(".") or p.endswith((" ", ".")) for p in parts)
            or any(c in value for c in '\\:*?"<>|[]')
            or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        raise ConfigError(f"不安全或不规范的 SOURCE 相对路径: {value!r}")
    return value


def _scope_paths(raw: object, source: Path | None) -> tuple[str, ...]:
    if not isinstance(raw, list) or not raw:
        raise ConfigError("allowlist 必须是非空目录列表，不能同步整个 SOURCE")
    paths: list[str] = []
    seen: list[tuple[str, ...]] = []
    for item in raw:
        name = validate_relative(item.removesuffix("/") if isinstance(item, str) else item)
        segments = tuple(unicodedata.normalize("NFC", s).casefold() for s in name.split("/"))
        if segments[0] == "首页" or any(p.startswith("_index.") for p in segments):
            raise ConfigError(f"不允许同步保留路径: {name}")
        if any(segments[:len(p)] == p or p[:len(segments)] == segments for p in seen):
            raise ConfigError(f"allowlist 目录重复或重叠: {name}")
        if source is not None:
            cursor = source
            for part in name.split("/"):
                cursor = cursor / part
                if cursor.is_symlink() or (cursor.exists() and not cursor.is_dir()):
                    raise ConfigError(f"白名单只允许普通目录: {name}")
        paths.append(name)
        seen.append(segments)
    return tuple(paths)


SPACE_ID_PLACEHOLDER = "YOUR_FEISHU_WIKI_SPACE_ID"


def load_sync_config(project_root: Path) -> SyncConfig:
    root = project_root.resolve()
    path = root / "config" / "source_sync.json"
    example = not path.exists()
    if example:
        path = path.with_suffix(".json.example")
    policy = json.loads(path.read_text(encoding="utf-8"))
    required = {"enabled", "space_id", "allowlist"}
    optional = {"homepage_url", "denylist"}
    if not isinstance(policy, dict) or not required <= policy.keys() <= required | optional:
        raise ConfigError("同步配置需要 enabled、space_id、allowlist，可选 homepage_url / denylist")
    deny_raw = policy.get("denylist", [])
    if not isinstance(deny_raw, list):
        raise ConfigError("denylist 必须是目录列表")
    deny = {validate_relative(str(item).removesuffix("/")) for item in deny_raw}
    allow = {str(item).removesuffix("/") for item in policy["allowlist"]}
    overlap = deny & allow
    if overlap:
        raise ConfigError(
            "denylist 与 allowlist 冲突（禁止同步的目录不得出现在白名单）: "
            + ", ".join(sorted(overlap))
        )
    # fail closed：任何与台账目录存在包含关系（相等 / 嵌套 / 父级）的白名单条目都拒绝，
    # 避免用 "10-看板台账/2026" 或上层目录绕过 denylist。
    ledger = normalize(LEDGER_DIR).casefold()
    for item in sorted(allow):
        norm = normalize(item).casefold()
        if norm == ledger or norm.startswith(ledger + "/") or ledger.startswith(norm + "/"):
            raise ConfigError(
                f"看板台账目录禁止同步（allowlist 含 {item!r}）；台账只由本地 registry 维护"
            )
    home = policy.get("homepage_url", "")
    if not isinstance(home, str) or (home and not re.fullmatch(
            r"https://[a-zA-Z0-9-]+\.(?:feishu\.cn|larksuite\.com)/wiki/[a-zA-Z0-9]+", home)):
        raise ConfigError("homepage_url 必须是固定的飞书 Wiki 首页链接（不带查询参数）")
    enabled, space = policy["enabled"], policy["space_id"]
    if type(enabled) is not bool or (example and enabled):
        raise ConfigError("enabled 必须是布尔值；示例配置不能启用同步")
    # The published example carries a placeholder, never a real tenant space ID.
    placeholder = not enabled and space == SPACE_ID_PLACEHOLDER
    if not isinstance(space, str) or not (placeholder or re.fullmatch(r"[1-9][0-9]{0,19}", space)):
        raise ConfigError("space_id 必须是飞书知识空间 ID 的数字字符串")

    source_value = os.environ.get("IRIS_WORK_DOCS_DIR")
    if source_value is None:
        source_value = load_env_file(root / ".env").get("IRIS_WORK_DOCS_DIR", "")
    source = Path(source_value).expanduser() if source_value else root / "SOURCE"
    if enabled:
        if not source_value or not source.is_absolute() or not source.is_dir():
            raise ConfigError("启用同步需要 IRIS_WORK_DOCS_DIR 指向已挂载的绝对 SOURCE 目录")
        if source.is_symlink() or source.resolve() == Path(source.anchor):
            raise ConfigError("SOURCE 不得是符号链接或文件系统根目录")
        source = source.resolve()
    paths = _scope_paths(policy["allowlist"], source if enabled else None)
    pic = source.parent / "Pic"
    digest = hashlib.sha256(os.fsencode(source)).hexdigest()[:24]
    state = root / "data" / "source_sync" / space / digest
    if enabled and (pic == source or pic.is_symlink() or state.resolve() != state
                    or state.is_relative_to(source) or source.is_relative_to(root / "data")):
        raise ConfigError("SOURCE、Pic 与同步状态目录必须独立且不可重定向")
    return SyncConfig(enabled, space, paths, source, pic, state, home)
