"""Read-only inventory of the visible, allowlisted remote Wiki (not sync baselines)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from iris.source_sync.remote import FeishuRemote, _empty, _key, _safe_name
from iris.source_sync.remote_wire import RemoteError, Wire, _token
from iris.ingest.scope import is_knowledge_path
from iris.wiki._sensitive import is_sensitive_title

_NATIVE = frozenset({"doc", "docx", "sheet", "bitable", "slides", "mindnote"})
_KNOWN = _NATIVE | {"file", "folder"}


@dataclass(frozen=True)
class InventoryRow:
    path: str
    documents: int
    shortcuts: int
    is_leaf: bool
    node_token: str
    url: str


@dataclass
class _Directory:
    path: str
    token: str
    has_child: bool = True
    directories: int = 0
    documents: int = 0
    shortcuts: int = 0


def publishable(path: str) -> bool:
    """能否出现在可发布主页上：台账与生成制品一律不呈现。"""
    return is_knowledge_path(path)


def _origin(value: str) -> str:
    """Derive links from a trusted Feishu wiki base or homepage, never node titles."""
    try:
        u = urlsplit(value)
        host = u.hostname or ""
        if (
            u.scheme == "https"
            and u.netloc == host
            and not u.port
            and re.fullmatch(
                r"(?:[a-z0-9-]+\.)*(?:feishu\.cn|larksuite\.com|doubao\.com)", host
            )
            and (u.path in ("", "/") or re.fullmatch(r"/wiki/[a-zA-Z0-9_-]+/?", u.path))
        ):
            return "https://" + host
    except ValueError:
        pass
    return ""


class _Inventory:
    def __init__(
        self, remote: FeishuRemote, wire: Wire, known: Iterable[str], homepage: str
    ):
        self.remote = remote
        self.wire = wire
        self.known = set(known)
        self.homepage = homepage
        self.roots = set(remote.allowlist)
        self.seen: set[str] = set()
        self.found: set[str] = set()
        self.queue = [_Directory("", "")]

    def _in_scope(self, path: str) -> bool:
        return any(path == root or path.startswith(root + "/") for root in self.roots)

    def _visit_node(self, parent: _Directory, path: str, node: dict[str, Any]) -> None:
        token = _token(node.get("node_token"))
        if token in self.seen:
            raise RemoteError("盘点发现重复节点或目录环；不发布部分统计")
        self.seen.add(token)
        if token == self.homepage:
            return
        kind, obj, has_child = (
            node.get("node_type"),
            node.get("obj_type"),
            node.get("has_child"),
        )
        if (
            kind not in ("origin", "shortcut")
            or not isinstance(obj, str)
            or obj not in _KNOWN
            or not isinstance(has_child, bool)
        ):
            raise RemoteError("知识库包含未知节点类型或缺少层级信息；停止盘点")
        scoped = self._in_scope(path)
        required_dir = not scoped or path in self.roots
        if kind == "shortcut":
            if required_dir or has_child:
                raise RemoteError("白名单路径或目录层级不能用快捷方式代替")
            parent.shortcuts += 1
            return  # Never follow a reference, even if the original is in another space.
        structural = (
            obj == "folder"
            or has_child
            or (obj == "docx" and (required_dir or path in self.known))
        )
        if required_dir and not structural:
            raise RemoteError("白名单位置被非目录节点占用")
        if structural:
            self._visit_directory(parent, path, token, obj, node, has_child, scoped)
        elif obj in _NATIVE:
            parent.documents += 1
        # A binary file is neither a native document nor a shortcut.

    def _visit_directory(
        self,
        parent: _Directory,
        path: str,
        token: str,
        obj: str,
        node: dict[str, Any],
        has_child: bool,
        scoped: bool,
    ) -> None:
        if is_sensitive_title(node["title"]):
            raise RemoteError("目录标题受保护，不能发布到首页")
        child = _Directory(path, token, has_child)
        self.queue.append(child)
        if not scoped:
            return  # Ancestors needed for routing only; never read their bodies.
        self.found.add(path)
        parent.directories += 1
        if obj in _NATIVE:
            # A nonempty structural page counts once in its direct parent, or in
            # the root row if its parent is outside the authorized scope.
            count_at = parent if self._in_scope(parent.path) else child
            if obj != "docx" or not _empty(
                self.wire.document(_token(node.get("obj_token")))["content"]
            ):
                count_at.documents += 1

    def rows(self, origin: str) -> tuple[InventoryRow, ...]:
        result = []
        while self.queue:
            current = self.queue.pop()
            nodes = self.remote._ls(
                current.token
            )  # Validates space, parent and pagination completion.
            if current.token and bool(nodes) != current.has_child:
                raise RemoteError(
                    "子节点清单与层级标志不一致；可能权限受限或目录正在变化"
                )
            names: set[str] = set()
            for node in nodes:
                title = node["title"]
                path = current.path + "/" + title if current.path else title
                if not self._in_scope(path) and not any(
                    root.startswith(path + "/") for root in self.roots
                ):
                    continue
                if not publishable(path):
                    continue
                if not _safe_name(title) or _key(title) in names:
                    raise RemoteError("白名单中存在不安全或不唯一的节点名称")
                names.add(_key(title))
                self._visit_node(current, path, node)
            if (
                self._in_scope(current.path)
                and publishable(current.path)
                and (not current.directories or current.documents or current.shortcuts)
            ):
                result.append(
                    InventoryRow(
                        current.path,
                        current.documents,
                        current.shortcuts,
                        not current.directories,
                        current.token,
                        f"{origin}/wiki/{current.token}" if origin else "",
                    )
                )
        if not self.roots <= self.found:
            raise RemoteError(
                "未能定位所有白名单目录；目录不存在或不可见，不发布部分统计"
            )
        return tuple(sorted(result, key=lambda row: row.path))


def collect_inventory(
    space_id: str,
    allowlist: Sequence[str],
    *,
    known_dirs: Iterable[str] = (),
    homepage_node_token: str = "",
    wiki_base_url: str = "",
    wire: Wire | None = None,
) -> tuple[InventoryRow, ...]:
    """Return a complete breakdown, or raise RemoteError without partial counts.

    Hints distinguish known empty directories from blank Docx documents. Native
    Docs/Docx, Sheets, Base, Slides and Mindnotes count as documents. Shortcuts
    count separately; their targets are not followed. Binary attachments do not
    count. The caller's user identity defines the set of visible nodes.
    """
    wire = wire or Wire()
    remote = FeishuRemote(space_id, allowlist, wire=wire)
    return _Inventory(remote, wire, known_dirs, homepage_node_token).rows(
        _origin(wiki_base_url)
    )
