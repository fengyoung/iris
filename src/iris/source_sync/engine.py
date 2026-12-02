"""Conservative, per-path two-sided baseline reconciliation (no deletes)."""

from __future__ import annotations

from collections import Counter
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from iris.core.exceptions import IrisValueError, SensitiveDocumentError
from iris.core.locks import FileLock
from iris.utils.shared import atomic_write_json, atomic_write_text

from . import codec
from .config import SyncConfig
from .remote import FeishuRemote, RemoteEntry
from .metadata import add_import_metadata, source_filename, strip_import_metadata
from .codec_local import split_front
from .storage import (
    beneath,
    check_collisions,
    check_title,
    excluded,
    in_scope,
    install_new,
    local_tree,
    manifest_path,
    read_manifest,
    valid_path,
)


def _record(node: RemoteEntry, digest: str) -> dict[str, Any]:
    return {
        "id": node.node_token,
        "revision": node.revision or "-",
        "kind": node.kind,
        "digest": digest,
        "target": node.obj_token,
    }


@dataclass
class _Pass:
    cfg: SyncConfig
    remote: FeishuRemote
    statefile: Path
    state: dict[str, Any]
    apply: bool
    resolve: str | None
    prefer_local: bool
    results: list[dict[str, str]] = field(default_factory=list)
    blocked_dirs: set[str] = field(default_factory=set)
    local: dict[str, str] = field(default_factory=dict)
    cloud: dict[str, RemoteEntry] = field(default_factory=dict)
    old_paths: dict[tuple[str, str], str] = field(default_factory=dict)

    def item(self, path: str, action: str, detail: str = "") -> str:
        self.results.append(
            {"path": path, "action": action, **({"detail": detail} if detail else {})}
        )
        return action

    def document_item(self, path: str, action: str, doc: codec.Document) -> str:
        footprint = f"正文内嵌资源：{len(doc.images)} 张不同图片，共 {sum(map(len, doc.images.values()))} 字节"
        return self.item(path, action, footprint)

    def save(self) -> None:
        if self.apply:
            atomic_write_json(self.statefile, self.state)

    def scan(self) -> None:
        roots = self.cfg.allowlist
        self.old_paths = {
            (e["id"], e["kind"]): p for p, e in self.state["entries"].items()
        }
        self.local = local_tree(self.cfg.source_root, roots)
        known = {
            p
            for p, e in self.state["entries"].items()
            if e["kind"] == "dir" and in_scope(p, roots)
        }
        known.update(p for p, k in self.local.items() if k == "dir")
        for node in self.remote.scan(known_dirs=known):
            valid_path(node.path)
            if not in_scope(node.path, roots):
                continue
            if (
                node.kind in ("doc", "shortcut")
                and not excluded(node.path)
                and (node.node_token, node.kind) not in self.old_paths
                and self.state["roots"]
                and node.path not in self.local
                and node.path not in self.state["entries"]
            ):
                node = self.with_metadata(node)
            path = self.local_path(node)
            if path in self.cloud:
                raise IrisValueError(f"飞书同名路径，无法唯一映射：{path}")
            self.cloud[path] = node
        check_collisions(set(self.cloud) | set(self.state["entries"]) | set(self.local))

    def with_metadata(self, node: RemoteEntry) -> RemoteEntry:
        if node.metadata is not None:
            return node
        lookup = getattr(self.remote, "metadata", None)
        return replace(node, metadata=lookup(node)) if lookup else node

    def local_path(self, node: RemoteEntry) -> str:
        old = self.old_paths.get((node.node_token, node.kind))
        parent = Path(node.path).parent
        if old and Path(old).parent == parent:
            return old
        if (
            old
            or node.kind not in ("doc", "shortcut")
            or not node.metadata
            or excluded(node.path)
        ):
            return node.path
        # Preserve legacy collision detection for unpaired same-title local notes.
        if node.path in self.local or node.path in self.state["entries"]:
            return node.path
        return (parent / source_filename(node.metadata)).as_posix()

    def bootstrap(self, permit: bool) -> list[str]:
        new = [
            r for r in self.cfg.allowlist if not in_scope(r, tuple(self.state["roots"]))
        ]
        if new and not permit:
            raise IrisValueError("新白名单必须先手动预览并完成首次铺设")
        for r in new:
            preexisting = any(
                in_scope(p, (r,)) and p not in self.state["entries"] for p in self.cloud
            )
            if self.local.get(r) != "dir" or preexisting:
                self.blocked_dirs.add(r)
                self.item(
                    r,
                    "conflict",
                    "首次铺设需要已有本地目录和未占用的飞书目标；未导入或覆盖",
                )
        return new

    def load(self, path: str) -> codec.Document:
        target = beneath(self.cfg.source_root, path)
        root = next(r for r in self.cfg.allowlist if in_scope(path, (r,)))
        doc = codec.load_document(
            target,
            self.cfg.source_root / root,
            self.cfg.pic_root,
            whiteboard_snapshot=getattr(self.remote, "whiteboard_snapshot", None),
        )
        check_title(doc.markdown)
        injected = self.state["entries"].get(path, {}).get("import_fields", {})
        doc.markdown = strip_import_metadata(doc.markdown, injected)
        codec.validate_document(doc)
        return doc

    @staticmethod
    def api_node(node: RemoteEntry) -> RemoteEntry:
        # The adapter verifies the exact inventory record, excluding enrichment.
        return replace(node, metadata=None) if node.metadata is not None else node

    def pull(
        self,
        path: str,
        node: RemoteEntry,
        before: codec.Document | None,
        incoming: codec.Document | None = None,
    ) -> str:
        target = beneath(self.cfg.source_root, path)
        if incoming is None:
            incoming = self.remote.read(self.api_node(node))
        check_title(incoming.markdown)
        markdown, images = codec.render_local(
            incoming, target, self.cfg.pic_root, previous=before
        )
        entry = self.state["entries"].get(path, {})
        fields = entry.get("import_fields", {})
        managed = entry.get("import_managed", False) or (
            before is None and node.metadata is not None
        )
        payload = incoming.markdown
        if managed and before is None and node.metadata is not None:
            markdown, fields = add_import_metadata(markdown, node.metadata)
        elif managed and before is not None:
            original = target.read_text(encoding="utf-8")
            saved_front, _ = split_front(original)
            remote_front, raw_body = split_front(markdown)
            previous_remote_front = entry.get("remote_front", "")
            if (
                remote_front != previous_remote_front
                and saved_front
                and remote_front != saved_front
            ):
                raise IrisValueError("两端元数据无法安全合并，保留本地原件")
            if saved_front:
                markdown = saved_front + "\n" + raw_body
                payload = saved_front + "\n" + split_front(incoming.markdown)[1]
        check_title(markdown)
        if self.apply:
            self.install_images(images)
            target = beneath(self.cfg.source_root, path)
            if before is None:
                install_new(target, markdown.encode())
            else:
                if self.load(path).digest() != before.digest():
                    raise IrisValueError("下载过程中本地内容发生变化，未覆盖")
                atomic_write_text(target, markdown)
            # Commit the incoming version, not a new version read from a racing editor.
            record = _record(
                node, codec.Document(strip_import_metadata(payload, fields)).digest()
            )
            if managed:
                record.update(
                    import_managed=True,
                    import_fields=fields,
                    remote_front=split_front(incoming.markdown)[0],
                    remote_digest=incoming.digest(),
                )
            self.state["entries"][path] = record
        return self.document_item(path, "pull", incoming)

    def install_images(self, images: dict[Path, bytes]) -> None:
        for img, content in images.items():
            rel = img.relative_to(self.cfg.pic_root).as_posix()
            dest = beneath(self.cfg.pic_root, rel)
            if dest.exists():
                if dest.read_bytes() != content:
                    raise IrisValueError(f"图片同名但内容不同，不覆盖：{rel}")
            else:
                install_new(dest, content)

    def migrate(self, path: str) -> None:
        entries = self.state["entries"]
        entry, node = entries.get(path), self.cloud.get(path)
        if (
            not entry
            or not node
            or self.local.get(path) != "doc"
            or node.kind not in ("doc", "shortcut")
        ):
            raise IrisValueError("只能迁移已配对且两端均存在的文档")
        if (
            entry.get("import_managed")
            or node.node_token != entry["id"]
            or node.obj_token != entry["target"]
            or node.revision != entry["revision"]
            or excluded(path)
            or excluded(node.path)
            or path in self.state.get("pending", {})
        ):
            raise IrisValueError("文档已经规范化、受保护或配对有变化，未迁移")
        node = self.with_metadata(node)
        if node.metadata is None:
            raise IrisValueError("无法读取飞书归档元数据")
        old = beneath(self.cfg.source_root, path)
        new_path = (Path(path).parent / source_filename(node.metadata)).as_posix()
        new = beneath(self.cfg.source_root, new_path)
        if new_path != path and (
            new.exists() or new_path in entries or new_path in self.cloud
        ):
            raise IrisValueError("规范化目标已存在，未覆盖")
        check_collisions(
            {path, new_path} | set(self.local) | set(entries) | set(self.cloud)
        )
        previous = self.load(path)
        incoming = self.remote.read(self.api_node(node))
        if previous.digest() != entry["digest"] or incoming.digest() != entry["digest"]:
            raise IrisValueError("有未同步的正文或图片修改，未迁移")
        original = old.read_bytes()
        markdown, images = codec.render_local(
            previous, new, self.cfg.pic_root, previous=previous if old == new else None
        )
        markdown, fields = add_import_metadata(markdown, node.metadata)
        payload = strip_import_metadata(
            add_import_metadata(previous.markdown, node.metadata)[0], fields
        )
        if self.apply:
            if (
                old.read_bytes() != original
                or self.load(path).digest() != previous.digest()
            ):
                raise IrisValueError("迁移期间本地内容发生变化，未覆盖")
            # Journal both names first: an interruption must not make either a new upload.
            pending = self.state.setdefault("pending", {})
            pending[path] = "migration"
            pending[new_path] = "migration"
            self.save()
            self.install_images(images)
            if old == new:
                atomic_write_text(old, markdown)
            else:
                install_new(new, markdown.encode())
                if old.read_bytes() != original:
                    raise IrisValueError("原件已改变，保留两份并停止")
                old.unlink()
            entries[new_path] = {
                **entry,
                "digest": codec.Document(payload).digest(),
                "import_managed": True,
                "import_fields": fields,
                "remote_front": split_front(incoming.markdown)[0],
                "remote_digest": incoming.digest(),
            }
            if new_path != path:
                del entries[path]
            for key in {path, new_path}:
                del pending[key]
            self.save()
        self.item(
            new_path,
            "migrate",
            f"原路径：{path}；{len(images)} 张图片写入规范目录（旧图片保留以免破坏其他引用）",
        )

    def push(self, path: str, node: RemoteEntry | None, doc: codec.Document) -> str:
        if self.apply:
            # A timeout can happen after Feishu has already accepted the request. A
            # durable intent makes later cron/watch runs stop rather than write twice.
            self.state.setdefault("pending", {})[path] = "update" if node else "create"
            self.save()
            updated = (
                self.remote.update(self.api_node(node), doc)
                if node
                else self.remote.create(path, doc)
            )
            previous = self.state["entries"].get(path, {})
            record = _record(updated, doc.digest())
            if previous.get("import_managed"):
                record.update(
                    import_managed=True,
                    import_fields=previous["import_fields"],
                    remote_front=split_front(doc.markdown)[0],
                    remote_digest=doc.digest(),
                )
            self.state["entries"][path] = record
            del self.state["pending"][path]
        return self.document_item(path, "push", doc)

    def directory(self, path: str, local: str | None, node: RemoteEntry | None) -> str:
        if (local and local != "dir") or (node and node.kind != "dir"):
            return self.item(path, "conflict", "文件与目录同名")
        action = (
            "unchanged"
            if local and node
            else ("mkdir_remote" if local else "mkdir_local")
        )
        if self.apply:
            if node is None:
                node = self.remote.mkdir(path)
            elif not local:
                beneath(self.cfg.source_root, path).mkdir(parents=True, exist_ok=False)
            self.state["entries"][path] = _record(node, "-")
        return self.item(path, action)

    def document(
        self,
        path: str,
        local: str | None,
        node: RemoteEntry | None,
        base: dict[str, str] | None,
    ) -> str:
        if (
            not path.lower().endswith(".md")
            or local not in ("doc", None)
            or (node and node.kind not in ("doc", "shortcut"))
        ):
            return self.item(path, "skipped", "不支持的文档、附件或链接")
        doc = self.load(path) if local else None
        if node is None and doc is not None:
            return self.push(path, None, doc)
        if node is None:
            raise IrisValueError("没有可读取的文档")
        if doc is None:
            return self.pull(path, node, None)
        if base is None:
            return self.item(path, "conflict", "两端存在未配对的同名文档，不覆盖")
        dirty = doc.digest() != base["digest"]
        changed = node.revision != base["revision"]
        if node.has_whiteboard:
            return self.board_document(
                path,
                node,
                doc,
                dirty,
                changed,
                base.get("remote_digest", base["digest"]),
            )
        conflict = dirty and (changed or node.kind == "shortcut")
        if self.resolve and not conflict:
            return self.item(path, "unchanged", "此文档当前没有双方冲突，未执行裁决")
        if not dirty and not changed:
            return self.item(path, "unchanged")
        if conflict:
            if self.resolve != path:
                return self.item(
                    path,
                    "conflict",
                    "本地快捷方式副本已修改"
                    if node.kind == "shortcut"
                    else "双方均有改动，保留原件",
                )
            if not self.prefer_local:
                return self.pull(path, node, doc)
            if node.kind == "shortcut":
                return self.item(path, "conflict", "不允许回写快捷方式原文")
        return self.push(path, node, doc) if dirty else self.pull(path, node, doc)

    def board_document(
        self,
        path: str,
        node: RemoteEntry,
        doc: codec.Document,
        dirty: bool,
        changed: bool,
        base_digest: str,
    ) -> str:
        if dirty and (self.resolve != path or self.prefer_local):
            return self.item(
                path, "conflict", "含画板的文档仅允许从飞书拉取，保留本地修改"
            )
        # Drawing edits may not advance the parent Docx revision.
        incoming = self.remote.read(self.api_node(node))
        if not (dirty or changed or incoming.digest() != base_digest):
            return self.item(path, "unchanged")
        return self.pull(path, node, doc, incoming)

    def one(self, path: str) -> str:
        local, node = self.local.get(path), self.cloud.get(path)
        base = self.state["entries"].get(path)
        if path in self.state.get("pending", {}):
            if (
                self.state["pending"][path] != "migration"
                and path == self.resolve
                and not self.prefer_local
                and base
                and node
                and local == "doc"
                and node.kind == base["kind"] == "doc"
                and node.obj_token == base.get("target")
                and node.node_token == base["id"]
                and not excluded(path)
            ):
                result = self.pull(path, node, self.load(path))
                del self.state["pending"][path]
                self.save()
                return result
            return self.item(
                path, "conflict", "上次飞书写入未获完整确认；请核对两端，禁止自动重试"
            )
        if node and node.kind == "unsupported":
            return self.item(
                path, "skipped", node.reason or "不支持或无权读取的飞书对象"
            )
        if node and self.old_paths.get((node.node_token, node.kind), path) != path:
            return self.item(path, "conflict", "节点移动或更名，需人工核对")
        if excluded(path) or (node and excluded(node.path)) or (local == "blocked"):
            return self.item(path, "skipped", "敏感文档、生成索引或符号链接")
        if base and (not local or not node):
            return self.item(path, "missing", "已配对项缺失，不删除、不复活")
        if (
            base
            and node
            and (
                node.node_token != base["id"]
                or node.kind != base["kind"]
                or node.obj_token != base.get("target")
            )
        ):
            return self.item(path, "conflict", "节点身份发生变化")
        if local == "dir" or (node and node.kind == "dir"):
            return self.directory(path, local, node)
        return self.document(path, local, node, base)

    def walk(self) -> None:
        entries = self.state["entries"]
        paths = set(self.cloud) | set(self.local) | set(entries)
        for path in sorted(paths, key=lambda p: (p.count("/"), p)):
            if not in_scope(path, self.cfg.allowlist) or (
                self.resolve and path != self.resolve
            ):
                continue
            if in_scope(path, tuple(self.blocked_dirs)):
                continue
            before = entries.get(path)
            try:
                if self.resolve and (
                    not before or not self.local.get(path) or path not in self.cloud
                ):
                    self.item(path, "conflict", "只能解决已配对且两端均存在的文档冲突")
                    continue
                action = self.one(path)
            except (codec.CodecError, SensitiveDocumentError) as exc:
                # Unsupported/sensitive files do not prevent independent documents
                # from completing bootstrap; an ambiguous remote write stays frozen.
                action = self.item(path, "skipped", str(exc))
            except (RuntimeError, OSError, ValueError) as exc:
                action = self.item(path, "error", str(exc))
            if action in ("error", "missing", "conflict", "skipped"):
                self.blocked_dirs.add(path)
            if entries.get(path) != before:
                self.save()


def run_sync(
    config: SyncConfig,
    *,
    apply: bool = False,
    resolve_local: str | None = None,
    resolve_remote: str | None = None,
    allow_bootstrap: bool = True,
    migrate_import: str | None = None,
    homepage_only: bool = False,
) -> dict[str, Any]:
    """Default preview never writes either endpoint or its sync baseline."""
    if not config.enabled:
        return {"mode": "disabled", "apply": apply, "counts": {}, "items": []}
    resolution = resolve_local or resolve_remote
    if resolution:
        valid_path(resolution)
        if (
            not apply
            or (resolve_local and resolve_remote)
            or not in_scope(resolution, config.allowlist)
        ):
            raise IrisValueError("冲突处理需要 --apply 和一个白名单内的文档路径")
    if migrate_import:
        valid_path(migrate_import)
        if resolution or not in_scope(migrate_import, config.allowlist):
            raise IrisValueError("迁移仅允许白名单内已配对的单篇文档")
    statefile = manifest_path(config.state_dir, config.source_root, config.space_id)
    with FileLock(statefile, blocking=False) if apply else nullcontext():
        state = read_manifest(statefile)
        if homepage_only:
            if resolution or migrate_import:
                raise IrisValueError('首页操作不能与文档裁决或迁移同时执行')
            from .homepage import refresh
            home = refresh(config, state, initialize=not bool(state.get('homepage')), preview=not apply)
            if apply:
                atomic_write_json(statefile, state)
            return {'mode': 'homepage', 'apply': apply, 'counts': {}, 'items': [], 'homepage': home}
        sync = _Pass(
            config,
            FeishuRemote(config.space_id, config.allowlist),
            statefile,
            state,
            apply,
            resolution,
            bool(resolve_local),
        )
        sync.scan()
        if migrate_import:
            sync.migrate(migrate_import)
            return {
                "mode": "migration",
                "apply": apply,
                "items": sync.results,
                "counts": {"migrate": 1},
            }
        new = sync.bootstrap(allow_bootstrap and not resolution)
        sync.walk()
        if resolution and not any(i["path"] == resolution for i in sync.results):
            sync.item(resolution, "error", "没有可处理的对应文档")
        # Keep per-item checkpoints after partial failure. Never bless an unseeded scope.
        for r in new:
            if (
                r not in sync.blocked_dirs
                and r in state["entries"]
                and not any(
                    i["action"] in ("error", "conflict") and in_scope(i["path"], (r,))
                    for i in sync.results
                )
            ):
                state["roots"].append(r)
                sync.save()
        report: dict[str, Any] = {
            "mode": "bootstrap" if new else "incremental",
            "apply": apply,
            "items": sync.results,
            "counts": dict(Counter(i["action"] for i in sync.results)),
        }
        if apply and config.homepage_url:
            from .homepage import now, refresh, sync_summary
            direction = ('本地 → 飞书' if resolve_local else '飞书 → 本地' if resolve_remote else '双向')
            state['last_sync'] = sync_summary(report, state, now(), direction)
            sync.save()  # durable even if the subsequent overview refresh fails
            try:
                report['homepage'] = refresh(config, state)
                sync.save()
            except (RuntimeError, OSError, ValueError) as exc:
                report['homepage'] = {'status': 'error', 'detail': str(exc)}
        return report
