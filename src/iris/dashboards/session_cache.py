"""看板取数的进程内热缓存（仅内存，TTL 5 分钟）。

安全边界（比「能跑」更保守）：

- **默认关闭**：需 ``IRIS_DASHBOARD_SESSION_CACHE=1``。
- **必须有显式授权代际**：``IRIS_DASHBOARD_AUTH_STATE`` 为空时**一律绕过缓存**。
  profile 的 mtime 只是「文件被写过」，不是授权态，因此不再作为指纹。
- **每次读缓存都重新校验**：origin 仍在 allowlist、记录仍可读、授权代际未变；
  任何一项不满足即删除相关条目并直连，撤销立即生效。
- **键覆盖完整身份**：``dashboard_id + 完整 URL hash + host + 源目录 + workspace
  + 授权代际 + 记录状态 + 选择参数``；同 host+id 但 URL 变化不会读到旧表。
- **不缓存错误与空表**：只接受含表格的 ``Snapshot``。
- **并发安全**：内部线程锁保护全部读写。
- **仅内存**：无磁盘、无后台线程、无守护进程。
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import urlsplit

from iris.dashboards.adapters import Snapshot, Unreadable

ENV_ENABLE = "IRIS_DASHBOARD_SESSION_CACHE"
#: 显式授权代际：登录/登出/切号后必须自增，否则缓存不会失效
ENV_AUTH_STATE = "IRIS_DASHBOARD_AUTH_STATE"
#: 共享/多租户标记：出现时拒绝启用缓存
ENV_SHARED_MODE = "IRIS_SHARED_MODE"

DEFAULT_TTL_SECONDS = 300.0
DEFAULT_MAX_ENTRIES = 32

_FALSEY = ("", "0", "false", "False")


def is_enabled() -> bool:
    """缓存是否启用。默认关闭，共享模式强制关闭。"""
    if os.environ.get(ENV_SHARED_MODE, "").strip() not in _FALSEY:
        return False
    return os.environ.get(ENV_ENABLE, "0").strip() == "1"


def auth_generation() -> str:
    """显式授权代际；空串表示「没有安全指纹」，调用方必须绕过缓存。"""
    return os.environ.get(ENV_AUTH_STATE, "").strip()


def host_of(url: str) -> str:
    parts = urlsplit(str(url or "").strip())
    return (parts.hostname or "").lower()


def url_hash(url: str) -> str:
    return hashlib.sha1(str(url or "").strip().encode("utf-8")).hexdigest()[:16]


def origin_allowed(url: str) -> bool:
    """origin 是否仍在 allowlist 内；模块不可用时按「不允许」处理。"""
    try:
        from iris.dashboards import browser

        return bool(browser.is_allowed_url(url))
    except Exception:  # noqa: BLE001 - 校验失败一律视为未授权
        return False


def record_readable(record: Any) -> bool:
    """台账是否仍标记为可读。"""
    return str(getattr(record, "access_readable", "true") or "true") != "false"


@dataclass(frozen=True)
class CacheKey:
    """缓存键：完整身份，任何一项不同都不共享快照。"""

    dashboard_id: str
    url_hash: str
    host: str
    source_dir: str = ""
    workspace: str = ""
    auth: str = ""
    status: str = ""
    selection: str = ""
    profile: str = ""


@dataclass
class _Entry:
    snapshot: Snapshot
    expires_at: float = 0.0


@dataclass
class SessionCache:
    """有界 TTL 缓存，线程安全，所有方法都不抛异常。"""

    ttl: float = DEFAULT_TTL_SECONDS
    max_entries: int = DEFAULT_MAX_ENTRIES
    clock: Callable[[], float] = time.monotonic
    _entries: dict[CacheKey, _Entry] = field(default_factory=dict)
    _lock: threading.RLock = field(
        default_factory=threading.RLock, compare=False, repr=False
    )
    hits: int = 0
    misses: int = 0

    # ── 读写 ────────────────────────────────────────────────

    def get(self, key: CacheKey) -> Snapshot | None:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                self.misses += 1
                return None
            if entry.expires_at <= self.clock():
                del self._entries[key]  # 过期即删
                self.misses += 1
                return None
            self.hits += 1
            return entry.snapshot

    def put(self, key: CacheKey, value: Any) -> bool:
        """只接受含表格的 Snapshot；错误、空表、空正文一律不入缓存。"""
        if not isinstance(value, Snapshot) or isinstance(value, Unreadable):
            return False
        if not value.facts(limit=1):
            return False
        if self.ttl <= 0 or self.max_entries <= 0:
            return False
        with self._lock:
            self._prune_locked()
            self._ensure_capacity_locked()
            self._entries[key] = _Entry(
                snapshot=value, expires_at=self.clock() + self.ttl
            )
            return True

    # ── 失效 ────────────────────────────────────────────────

    def invalidate(
        self,
        *,
        profile: str | None = None,
        workspace: str | None = None,
        host: str | None = None,
        dashboard_id: str | None = None,
        source_dir: str | None = None,
    ) -> int:
        """按维度批量失效；不传参数则清空。返回删除条数。"""
        if all(
            v is None for v in (profile, workspace, host, dashboard_id, source_dir)
        ):
            return self.clear()
        with self._lock:
            dropped = 0
            for key in list(self._entries):
                if (
                    (profile is not None and key.profile != profile)
                    or (workspace is not None and key.workspace != workspace)
                    or (host is not None and key.host != host)
                    or (dashboard_id is not None and key.dashboard_id != dashboard_id)
                    or (source_dir is not None and key.source_dir != source_dir)
                ):
                    continue
                del self._entries[key]
                dropped += 1
            return dropped

    def invalidate_auth(self) -> int:
        """授权代际变化时清空（登录/登出/切换账号/撤权）。"""
        return self.clear()

    def clear(self) -> int:
        with self._lock:
            dropped = len(self._entries)
            self._entries.clear()
            return dropped

    # ── 观测 ────────────────────────────────────────────────

    def stats(self) -> dict[str, Any]:
        with self._lock:
            self._prune_locked()
            return {
                "size": len(self._entries),
                "max_entries": self.max_entries,
                "ttl_seconds": self.ttl,
                "hits": self.hits,
                "misses": self.misses,
                "persistent": False,
                "enabled": is_enabled(),
            }

    # ── 内部（调用方已持锁） ────────────────────────────────

    def _prune_locked(self) -> None:
        now = self.clock()
        for key in [k for k, e in self._entries.items() if e.expires_at <= now]:
            del self._entries[key]

    def _ensure_capacity_locked(self) -> None:
        while len(self._entries) >= self.max_entries:
            oldest = min(self._entries, key=lambda k: self._entries[k].expires_at)
            del self._entries[oldest]


#: 进程级单例（唯一的共享状态，仅内存）
CACHE = SessionCache()


def make_key(
    record: Any,
    *,
    workspace: str = "",
    selection: str = "",
    source_dir: str = "",
    profile: str = "",
) -> CacheKey | None:
    """构造缓存键；没有显式授权代际时返回 ``None``（表示必须绕过缓存）。"""
    auth = auth_generation()
    if not auth:
        return None
    url = str(getattr(record, "url", "") or "")
    # 源目录必须入键；调用方不传时用数据源根目录兜底
    source_dir = source_dir or os.environ.get("IRIS_WORK_DOCS_DIR", "")
    return CacheKey(
        dashboard_id=str(getattr(record, "id", "") or ""),
        url_hash=url_hash(url),
        host=host_of(url),
        source_dir=source_dir,
        workspace=workspace,
        auth=auth,
        status=str(getattr(record, "status", "") or ""),
        selection=selection,
        profile=profile,
    )


def cacheable(record: Any) -> bool:
    """读/写缓存前的安全前提：可读 + origin 仍获批 + 有授权代际。"""
    if not auth_generation():
        return False
    if not record_readable(record):
        return False
    return origin_allowed(str(getattr(record, "url", "") or ""))


def fetch_cached(
    record: Any,
    *,
    fetch: Callable[[Any], Any],
    workspace: str = "",
    selection: str = "",
    source_dir: str = "",
    profile: str = "",
    cache: SessionCache | None = None,
) -> Any:
    """包装 adapters.fetch：只在安全前提下读写缓存。

    未启用、无授权代际、origin 被撤销、记录不可读时，行为与直接调用
    ``fetch(record)`` 完全一致（并顺手清掉该 host 的旧条目）。
    """
    if not is_enabled():
        return fetch(record)
    store = cache or CACHE
    if not cacheable(record):
        store.invalidate(host=host_of(str(getattr(record, "url", "") or "")))
        return fetch(record)
    key = make_key(
        record,
        workspace=workspace,
        selection=selection,
        source_dir=source_dir,
        profile=profile,
    )
    if key is None:
        return fetch(record)
    hit = store.get(key)
    if hit is not None:
        return hit
    value = fetch(record)
    store.put(key, value)
    return value
