"""看板台账的目录扫描、定位与写入。"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterable

from iris.core.exceptions import IrisRuntimeError
from iris.core.locks import FileLock
from iris.dashboards.models import (
    parse_frontmatter_block,
    REGISTRY_DIR_NAME,
    STATUS_DEAD,
    DashboardRecord,
    UnsupportedFrontmatter,
    make_fingerprint,
    normalize_url,
    sanitize_filename,
)
from iris.utils.paths import resolve_source_root
from iris.utils.shared import atomic_write_text


class DashboardRegistryError(IrisRuntimeError):
    """看板台账读写失败。"""


class DashboardNotFoundError(DashboardRegistryError):
    """按查询条件找不到台账。"""


class DashboardIdConflict(DashboardRegistryError):
    """目标 id 已被占用（新建时不得静默覆盖已有台账）。"""


def registry_lock() -> FileLock:
    """台账读改写锁；overview 等派生制品复用同一把锁。"""
    return FileLock(_lock_path())


def _lock_path() -> Path:
    from iris.utils.paths import resolve_data_path

    target = resolve_data_path("data/dashboards")
    target.mkdir(parents=True, exist_ok=True)
    return target / ".registry.lock"


@dataclass
class Registry:
    """`SOURCE/10-看板台账/` 的读写入口。"""

    root: Path
    bundle: Any | None = None

    def __post_init__(self) -> None:
        self._unreadable: list[tuple[Path, str]] = []

    @classmethod
    def from_bundle(cls, bundle: Any) -> "Registry":
        source_root = resolve_source_root(bundle)
        if source_root is None:
            raise DashboardRegistryError("SOURCE 目录未配置，无法定位看板台账")
        return cls(root=Path(source_root) / REGISTRY_DIR_NAME, bundle=bundle)

    # ── 读 ──────────────────────────────────────────────────

    def ensure_dir(self) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        return self.root

    def _assert_root_safe(self) -> None:
        """台账根目录本身必须是真实目录，不能是符号链接（防止整目录被替换）。"""
        if self.root.is_symlink():
            raise DashboardRegistryError(
                f"台账根目录是符号链接，拒绝读取/写入: {self.root}"
            )

    def symlinked_entries(self) -> list[Path]:
        """台账目录内被跳过的符号链接（供 check 报告，不参与读取）。"""
        self._assert_root_safe()
        if not self.root.is_dir():
            return []
        return sorted(
            p for p in self.root.glob("*.md") if p.is_symlink()
        )

    def files(self) -> list[Path]:
        self._assert_root_safe()
        if not self.root.is_dir():
            return []
        return sorted(
            p
            for p in self.root.glob("*.md")
            if p.is_file()
            and not p.name.startswith("_")
            and not p.is_symlink()
        )

    def entries(self) -> list[tuple[Path, DashboardRecord]]:
        """(真实文件, 记录) 列表；符号链接已被 files() 排除。

        无法忠实解析的台账（嵌套 / 块标量 / 跨行 flow list 等）会被跳过并
        记入 :meth:`unreadable_entries`，绝不猜测内容、也绝不重写原件。
        """
        items: list[tuple[Path, DashboardRecord]] = []
        self._unreadable = []
        for path in self.files():
            try:
                text = path.read_text(encoding="utf-8")
                record = DashboardRecord.from_text(text)
                if not record.id or not record.url:
                    raise UnsupportedFrontmatter("缺少有效的 id/url，无法作为台账解析")
            except (UnsupportedFrontmatter, OSError, UnicodeError) as exc:
                self._unreadable.append((path, type(exc).__name__))
                continue
            if not record.name:
                record.name = path.stem
            items.append((path, record))
        return items

    def unreadable_entries(self) -> list[tuple[Path, str]]:
        """上次 :meth:`entries` 中无法解析的台账（文件, 原因）。"""
        return list(getattr(self, "_unreadable", []))

    def load(self) -> list[DashboardRecord]:
        return sorted((record for _, record in self.entries()), key=lambda r: r.name)

    def duplicate_ids(self) -> dict[str, list[Path]]:
        """id → 对应文件列表，仅返回出现多次的（数据异常，需人工处理）。"""
        seen: dict[str, list[Path]] = {}
        for path, record in self.entries():
            if record.id:
                seen.setdefault(record.id, []).append(path)
        return {key: paths for key, paths in seen.items() if len(paths) > 1}

    def path_of(self, record_id: str) -> Path | None:
        """按 id 找文件。完整解析 frontmatter——frontmatter 可能很长，
        只读前 600 字符会漏掉靠后的 id，进而把更新写成新建文件。"""
        hits = [path for path in self.files() if self._read_id(path) == record_id]
        if len(hits) > 1:
            raise DashboardIdConflict(f"id {record_id} 对应多个文件，拒绝写入")
        return hits[0] if hits else None

    def _read_id(self, path: Path) -> str:
        try:
            fields, _ = parse_frontmatter_block(path.read_text(encoding="utf-8"))
        except (UnsupportedFrontmatter, OSError, UnicodeError):
            return ""
        return str(fields.get("id") or "").strip()

    # ── 查找 ────────────────────────────────────────────────

    def resolve(self, query: str) -> DashboardRecord:
        """按 id / 文件名 / 中文名模糊匹配定位唯一台账。"""
        return self._resolve_locked(query)

    def _resolve_locked(self, query: str) -> DashboardRecord:
        needle = (query or "").strip()
        if not needle:
            raise DashboardNotFoundError("查询条件为空")
        entries = self.entries()

        # 1) id 精确匹配；重复 id 属于数据异常，拒绝猜测
        id_hits = [(p, r) for p, r in entries if r.id == needle]
        if len(id_hits) > 1:
            paths = "、".join(p.name for p, _ in id_hits)
            raise DashboardRegistryError(f"id {needle} 对应多个文件，拒绝猜测: {paths}")
        if len(id_hits) == 1:
            return id_hits[0][1]

        # 2) 真实 .md 文件名（不是用 name 反推的文件名）
        stem_hits = [r for p, r in entries if p.stem == needle]
        if len(stem_hits) == 1:
            return stem_hits[0]

        # 3) 看板全名；重名同样拒绝猜测
        name_hits = [r for _, r in entries if r.name == needle]
        if len(name_hits) > 1:
            ids = "、".join(r.id or "?" for r in name_hits)
            raise DashboardRegistryError(f"名称为「{needle}」的台账有多条，请改用 id: {ids}")
        if len(name_hits) == 1:
            return name_hits[0]

        # 4) 模糊匹配：真实文件名 / 名称 / 别名
        lowered = needle.casefold()
        for matcher in (_startswith, _contains):
            hits = [r for _, r in entries if matcher(r, lowered, self._file_stems())]
            if len(hits) == 1:
                return hits[0]
            if len(hits) > 1:
                names = "、".join(f"{r.name} ({r.id})" for r in hits[:5])
                raise DashboardNotFoundError(f"「{needle}」命中多个台账：{names}")
        raise DashboardNotFoundError(f"未找到台账：{needle}")

    def _file_stems(self) -> dict[str, str]:
        """id → 真实文件名（不改扩展名）；用于按文件名定位。"""
        stems: dict[str, str] = {}
        for path in self.files():
            record_id = self._read_id(path)
            if record_id:
                stems[record_id] = path.stem
        return stems

    def find_by_url(self, url: str) -> DashboardRecord | None:
        key = normalize_url(url)
        if not key:
            return None
        for record in self.load():
            candidates = [record.url, *record.url_history]
            if any(normalize_url(item) == key for item in candidates):
                return record
        return None

    def find_duplicates(
        self, url: str, name: str, metrics: Iterable[str], objects: Iterable[str], *, merge_id: str = ""
    ) -> tuple[DashboardRecord | None, DashboardRecord | None]:
        """一次扫描同时给出 (URL 命中, 指纹命中)，用于锁内复核重复决策。"""
        key = normalize_url(url)
        fp = make_fingerprint(name, list(metrics), list(objects))
        url_hits: list[DashboardRecord] = []
        fp_hits: list[DashboardRecord] = []
        for record in self.load():
            if key and any(
                normalize_url(item) == key
                for item in [record.url, *record.url_history]
            ):
                url_hits.append(record)
            if record.fingerprint == fp:
                fp_hits.append(record)
        if len(url_hits) > 1:
            ids = "、".join(r.id for r in url_hits)
            raise DashboardRegistryError(f"同一 URL 对应多条台账，请先清理: {ids}")
        if merge_id:
            candidates = url_hits or fp_hits
            if merge_id not in {item.id for item in candidates}:
                raise DashboardRegistryError("指定合并 id 不在当前重复候选中")
            fp_hits = [item for item in fp_hits if item.id == merge_id]
        if not url_hits and len(fp_hits) > 1:
            raise DashboardRegistryError("多个指纹候选，请用 --on-duplicate merge --dash-id 确认合并目标: " + "、".join(r.id for r in fp_hits))
        return (
            url_hits[0] if url_hits else None,
            fp_hits[0] if fp_hits else None,
        )

    def find_by_fingerprint(
        self, name: str, metrics: Iterable[str], objects: Iterable[str]
    ) -> DashboardRecord | None:
        fp = make_fingerprint(name, list(metrics), list(objects))
        for record in self.load():
            if record.fingerprint == fp:
                return record
        return None

    # ── 写 ──────────────────────────────────────────────────

    def save(self, record: DashboardRecord, *, touch_verified: bool = False) -> Path:
        """按 id 存在与否自动选择新建/更新。同 id 但内容不同也不会覆盖。"""
        with registry_lock():
            return self._save_locked(record, touch_verified=touch_verified)

    def create(self, record: DashboardRecord, *, touch_verified: bool = False) -> Path:
        """新建；id 已存在时抛 :class:`DashboardIdConflict`，绝不覆盖。"""
        with registry_lock():
            return self._save_locked(record, touch_verified=touch_verified, mode="create")

    def update_by_id(
        self, record: DashboardRecord, *, touch_verified: bool = False
    ) -> Path:
        """按 id 更新；目标不存在时抛错，避免悄悄变成新建。"""
        with registry_lock():
            return self._save_locked(record, touch_verified=touch_verified, mode="update")

    def reconcile(
        self,
        incoming: DashboardRecord,
        url: str,
        decide: Callable[[DashboardRecord | None, DashboardRecord | None], str],
        merge: Callable[[DashboardRecord, DashboardRecord], None],
        *,
        commit: bool = True,
        merge_id: str = "",
        touch_verified: bool = False,
    ) -> Dict[str, Any]:
        """在**单把锁**内完成「复核重复 → 决策 → 合并/新建 → 写回」。

        ``decide(by_url, by_fp)`` 在锁内被调用，返回 ``merge`` / ``new`` / ``skip``；
        因此调用方在锁外做的任何判断都只是建议，最终以锁内状态为准。
        ``commit=False`` 时执行同样的计算但不落盘（预览与写入结果一致）。
        """
        with registry_lock():
            by_url, by_fp = self.find_duplicates(
                url, incoming.name, incoming.metrics, incoming.business_objects, merge_id=merge_id
            )
            action = decide(by_url, by_fp) if (by_url or by_fp) else "new"
            if action == "new" and by_url is not None:
                raise DashboardIdConflict("该 URL 已登记；不能重复新建，请合并或跳过")
            target = by_url or by_fp
            dups = {
                "by_url": by_url.id if by_url else "",
                "by_fingerprint": by_fp.id if by_fp else "",
            }
            if action == "skip":
                return {
                "duplicates": dups,
                    "action": "skipped",
                    "record": target or incoming,
                    "path": None,
                    "before": _metadata_view(target) if target else None,
                    "after": _metadata_view(target) if target else _metadata_view(incoming),
                }
            if action == "merge" and target is not None:
                before = _metadata_view(target)
                original = deepcopy(target)
                merge(target, incoming)
                changed = (original != target
                           or (touch_verified and target.last_verified != _today()))
                path = self._persist_locked(target, touch_verified=touch_verified,
                                            mode="update", commit=commit and changed)
                return {
                "duplicates": dups,
                    "action": "updated",
                    "record": target,
                    "path": path,
                    "before": before,
                    "after": _metadata_view(target),
                }
            # 新建：id 被占用时自动让位，绝不覆盖已有台账
            if self.path_of(incoming.id) is not None:
                incoming.id = self.next_free_id(incoming.id)
            path = self._persist_locked(incoming, touch_verified=touch_verified, mode="create", commit=commit)
            return {
                "duplicates": dups,
                "action": "created",
                "record": incoming,
                "path": path,
                "before": None,
                "after": _metadata_view(incoming),
            }

    def next_free_id(self, base_id: str) -> str:
        """返回未被占用的 ``base``、``base-2``、``base-3`` …"""
        candidate = base_id
        index = 2
        while self.path_of(candidate) is not None:
            candidate = f"{base_id}-{index}"
            index += 1
        return candidate

    def _save_locked(
        self,
        record: DashboardRecord,
        *,
        touch_verified: bool = False,
        mode: str = "auto",
    ) -> Path:
        if touch_verified:
            record.last_verified = _today()
        target = self._preflight_locked(record, mode)
        text = record.render()
        self._write(target, text)
        return target

    def _persist_locked(self, record: DashboardRecord, *, mode: str, commit: bool,
                        touch_verified: bool) -> Path | None:
        if commit:
            return self._save_locked(record, mode=mode, touch_verified=touch_verified)
        self._preflight_locked(record, mode)
        return None

    def _preflight_locked(self, record: DashboardRecord, mode: str) -> Path:
        # 指纹是派生值：名称/指标/业务对象变了就必须重算，否则去重语义失效
        record.fingerprint = make_fingerprint(
            record.name, record.metrics, record.business_objects
        )
        problems = record.validate()
        if problems:
            raise DashboardRegistryError("台账校验未通过: " + "；".join(problems))
        self.entries()  # 触发扫描以填充 _unreadable
        broken = self.unreadable_entries()
        if broken:
            names = "、".join(p.name for p, _ in broken[:5])
            raise DashboardRegistryError(
                f"存在无法解析的台账，拒绝写入以免覆盖原件: {names}"
            )
        existing = self.path_of(record.id)
        if mode == "create" and existing is not None:
            raise DashboardIdConflict(f"id 已被占用: {record.id}")
        if mode == "update" and existing is None:
            raise DashboardRegistryError(f"要更新的台账不存在: {record.id}")
        target = existing or self._allocate_path(record)
        self._guard_target(target)
        return target

    def update(
        self,
        query: str,
        mutator: Callable[[DashboardRecord], None],
        *,
        touch_verified: bool = False,
    ) -> DashboardRecord:
        """在**同一把锁**内完成 读取 → 修改 → 写回，避免并发丢更新。"""
        with registry_lock():
            record = self._resolve_locked(query)
            original_id = record.id
            if self.path_of(original_id) is None:
                raise DashboardRegistryError("目标文件不存在")
            mutator(record)
            if original_id != record.id:
                raise DashboardRegistryError("更新不允许修改台账 id")
            self._save_locked(record, touch_verified=touch_verified, mode="update")
            return record

    def _allocate_path(self, record: DashboardRecord) -> Path:
        stem = sanitize_filename(record.name)
        candidate = self.root / f"{stem}.md"
        index = 2
        existing = {p.stem for p in self.files()}
        while candidate.stem in existing:
            candidate = self.root / f"{stem}-{index}.md"
            index += 1
        return candidate

    def _guard_target(self, target: Path) -> None:
        """禁止写到台账根之外，也禁止穿过符号链接写（防逃逸）。"""
        if target.is_symlink():
            raise DashboardRegistryError(f"拒绝写入符号链接: {target}")
        root = self.root.resolve()
        parent = target.parent.resolve()
        if parent != root and root not in parent.parents:
            raise DashboardRegistryError(f"拒绝写入台账根之外的路径: {target}")

    def _write(self, target: Path, text: str) -> None:
        self._guard_target(target)
        if self.bundle is not None:
            from iris.core.write_guard import safe_write_text

            safe_write_text(target, text, self.bundle)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(target, text)

    def archive(self, record_id: str) -> Path:
        def _kill(record: DashboardRecord) -> None:
            record.status = STATUS_DEAD

        self.update(record_id, _kill)
        target = self.path_of(self._resolve_locked(record_id).id)
        if target is None:
            raise DashboardRegistryError(f"归档后台账文件丢失: {record_id}")
        return target


_VIEW_LIST_CAP = 12


def _metadata_view(record: DashboardRecord | None) -> Dict[str, Any] | None:
    """最小化台账元数据视图（供预览 diff）：不含 URL、路径与正文口径。"""
    if record is None:
        return None
    return {
        "id": record.id,
        "name": record.name,
        "platform": record.platform,
        "kind": record.kind,
        "analysis_type": record.analysis_type,
        "status": record.status,
        "business_domain": record.business_domain,
        "business_objects": record.business_objects[:_VIEW_LIST_CAP],
        "metrics": record.metrics[:_VIEW_LIST_CAP],
        "primary_metrics": record.primary_metrics[:_VIEW_LIST_CAP],
        "aliases": record.aliases[:_VIEW_LIST_CAP],
        "update_frequency": record.update_frequency,
        "completeness": record.completeness(),
    }


def metadata_view(record: DashboardRecord | None) -> Dict[str, Any] | None:
    """对外暴露的最小化视图（测试与 CLI 复用）。"""
    return _metadata_view(record)


def metadata_diff(
    before: Dict[str, Any] | None, after: Dict[str, Any] | None
) -> Dict[str, list[Any]]:
    """前后差异：``{field: [old, new]}``。"""
    if not before or not after:
        return {}
    return {k: [before.get(k), after.get(k)] for k in after if before.get(k) != after.get(k)}


def _today() -> str:
    from datetime import datetime, timezone

    return datetime.now(tz=timezone.utc).strftime("%Y-%m-%d")


def _haystack(record: DashboardRecord, stems: dict[str, str]) -> list[str]:
    stem = stems.get(record.id, "")
    return [record.name, record.id, stem, *record.aliases]


def _startswith(
    record: DashboardRecord, needle: str, stems: dict[str, str] | None = None
) -> bool:
    return any(
        item.casefold().startswith(needle)
        for item in _haystack(record, stems or {})
        if item
    )


def _contains(
    record: DashboardRecord, needle: str, stems: dict[str, str] | None = None
) -> bool:
    return any(
        needle in item.casefold() for item in _haystack(record, stems or {}) if item
    )
