"""Scoped Feishu Wiki adapter for the independent, opt-in SOURCE synchronizer.

Wiki hierarchy is made of pages. A title-only docx can serve as a directory;
never infer that a page has no body merely because it also has children.
"""
from __future__ import annotations

import json
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlsplit

from iris.source_sync import codec
from iris.source_sync.metadata import FeishuMetadata
from iris.source_sync.remote_wire import RemoteError, Wire, _rev, _token, xml_root
from iris.wiki._sensitive import is_sensitive_title


def _text_value(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ''


def _document_url(value: Any, doc_token: str, node_token: Any) -> str:
    """Accept service-returned document links only; never manufacture a tenant URL."""
    raw = _text_value(value)
    if not raw or any(ord(c) <= 32 for c in raw):
        return ''
    try:
        url = urlsplit(raw)
        host = url.hostname or ''
        if (url.scheme == 'https' and not url.username and not url.password and not url.port
                and any(host == domain or host.endswith('.' + domain) for domain in ('feishu.cn', 'larksuite.com', 'doubao.com'))
                and (url.path == f'/docx/{doc_token}' or url.path == f'/wiki/{node_token}')):
            return url._replace(query='', fragment='').geturl()
    except ValueError:
        pass
    return ''


def _key(path: str) -> str:
    return unicodedata.normalize('NFC', path).casefold()


def _safe_name(name: str) -> bool:
    return bool(name and name.strip() == name and not name.startswith('.')
                and not any(c in '/\\:' or ord(c) < 32 or ord(c) == 127 for c in name))


def _reserved(title: str) -> bool:
    return title.casefold().removesuffix('.md') in {'_index', '首页'} or is_sensitive_title(title)


def _empty(xml: str) -> bool:
    root = xml_root(xml)
    if (root.text or '').strip() or any((el.tail or '').strip() for el in root):
        return False
    return all(el.tag in {'title', 'p'} and not len(el) and (el.tag == 'title' or not el.text)
               and set(el.attrib) <= {'id', 'block-id', 'align'} and el.get('align') in {None, 'left'}
               for el in root)


@dataclass(frozen=True)
class RemoteEntry:
    path: str
    node_token: str
    obj_token: str
    revision: str
    kind: str
    reason: str = ''
    has_whiteboard: bool = False
    metadata: FeishuMetadata | None = field(default=None, compare=False)


class FeishuRemote:
    """No network in constructor. A successful complete inventory must precede writes."""

    def __init__(self, space_id: str, allowlist: Sequence[str], *, wire: Wire | None = None):
        self.space_id = str(space_id)
        self.allowlist = tuple(allowlist)
        if not self.space_id.isascii() or not self.space_id.isdigit():
            raise RemoteError('需要明确的飞书知识空间 ID')
        if not self.allowlist or any(not all(_safe_name(n) and not _reserved(n) for n in a.split('/')) for a in self.allowlist):
            raise RemoteError('无效的同步白名单')
        self._wire = wire or Wire()
        self._scanned = False
        self._dirs: dict[str, str] = {'': ''}
        self._entries: dict[str, RemoteEntry] = {}
        self._parent_pages: set[str] = set()

    def _in_scope(self, path: str) -> bool:
        return any(path == a or path.startswith(a + '/') for a in self.allowlist)

    def _ancestor(self, path: str) -> bool:
        return any(a.startswith(path + '/') for a in self.allowlist)

    def _ls(self, parent: str) -> list[dict[str, Any]]:
        args = ['wiki', '+node-list', '--space-id', self.space_id, '--page-all', '--page-limit', '0']
        if parent:
            args.extend(['--parent-node-token', _token(parent)])
        result = self._wire.call(args)
        nodes = result.get('nodes')
        if result.get('has_more') is not False or not isinstance(nodes, list):
            raise RemoteError('飞书目录清单不完整')
        for n in nodes:
            if (not isinstance(n, dict) or n.get('space_id') != self.space_id
                    or n.get('parent_node_token') != parent or not isinstance(n.get('title'), str)):
                raise RemoteError('飞书目录归属无法核对')
        return nodes

    def _check_shortcut(self, base: RemoteEntry) -> dict[str, Any]:
        meta = self._wire.call(['wiki', '+node-get', '--node-token', base.node_token, '--space-id', self.space_id])
        if (meta.get('node_token') != base.node_token or meta.get('space_id') != self.space_id
                or meta.get('obj_token') != base.obj_token or meta.get('obj_type') != 'docx'
                or meta.get('node_type') != 'shortcut'):
            raise RemoteError('快捷方式身份无法核对')
        self._wire.can_export(base.obj_token)
        origin_ref = meta.get('origin_node_token')
        if origin_ref is None or origin_ref == '':
            # Drive-hosted documents may have no original Wiki node. Use only
            # the backing Docx already bound to the verified in-scope shortcut.
            doc = self._wire.document(base.obj_token)
            title = xml_root(doc['content']).findtext('title') or ''
            if not title.strip() or _reserved(title):
                raise RemoteError('快捷方式原文标题不明或受保护')
            return {'title': title, 'obj_create_time': meta.get('obj_create_time')}
        origin_token = _token(origin_ref)
        origin = self._wire.call(['wiki', '+node-get', '--node-token', origin_token])
        if (origin.get('node_token') != origin_token or origin.get('obj_token') != base.obj_token
                or meta.get('obj_token') != base.obj_token or origin.get('obj_type') != 'docx'
                or origin.get('node_type') != 'origin' or not origin.get('title') or _reserved(origin['title'])):
            raise RemoteError('快捷方式目标身份不明或原文受保护')
        return origin

    def metadata(self, entry: RemoteEntry) -> FeishuMetadata:
        """Fetch metadata only for a newly imported or explicitly migrated note."""
        self._check_path(entry.path)
        if self._entries.get(entry.path) != entry or entry.kind not in {'doc', 'shortcut'}:
            raise RemoteError('只能获取白名单内已登记文档的元数据')
        # Match the verified original for shortcuts, never metadata of an alias.
        if entry.kind == 'shortcut':
            node = self._check_shortcut(entry)
        else:
            node = self._find(self._parent(entry.path), PurePosixPath(entry.path).stem) or {}
            if node.get('node_token') != entry.node_token or node.get('obj_token') != entry.obj_token:
                raise RemoteError('飞书元数据目标已移动或替换')
        token = _token(entry.obj_token)
        payload = json.dumps({'request_docs': [{'doc_token': token, 'doc_type': 'docx'}], 'with_url': True})
        try:
            rows = self._wire.call(['drive', 'metas', 'batch_query', '--user-id-type', 'open_id', '--data', payload]).get('metas', [])
        except RemoteError:
            rows = []  # Restricted metadata scopes must not prevent import.
        matches = [r for r in rows if isinstance(r, dict) and r.get('doc_token') == token and r.get('doc_type') == 'docx'] if isinstance(rows, list) else []
        details = matches[0] if len(matches) == 1 else {}
        title = _text_value(details.get('title')) or _text_value(node.get('title')) or PurePosixPath(entry.path).stem
        return FeishuMetadata(
            title=title, source_url=_document_url(details.get('url'), token, node.get('node_token')),
            created_at=_text_value(details.get('create_time')) or _text_value(node.get('obj_create_time')),
            author=_text_value(details.get('author_name')) or _text_value(details.get('owner_name')),
        )

    def _document_entry(self, base: RemoteEntry, node: dict[str, Any], container: bool) -> RemoteEntry | None:
        try:
            if base.kind == 'shortcut':
                self._check_shortcut(base)
            elif node.get('obj_type') != 'docx':
                raise RemoteError('暂不支持该飞书对象类型')
            doc = self._wire.document(base.obj_token)
            if container and _empty(doc['content']):
                return None
            return replace(base, revision=_rev(doc['revision_id']),
                           has_whiteboard=any(xml_root(doc['content']).iter('whiteboard')))
        except RemoteError as exc:
            return replace(base, kind='unsupported', reason=str(exc))

    def _classify(self, path: str, n: dict[str, Any], known: set[str]) -> tuple[RemoteEntry, bool]:
        obj_type, typ = n.get('obj_type'), n.get('node_type')
        token = _token(n.get('node_token'))
        obj = _token(n.get('obj_token')) if obj_type != 'folder' else token
        folder = typ == 'origin' and (obj_type == 'folder' or (obj_type == 'docx' and (
            bool(n.get('has_child')) or path in known or path in self.allowlist or self._ancestor(path))))
        kind = 'shortcut' if typ == 'shortcut' and obj_type == 'docx' else 'doc'
        if typ not in {'origin', 'shortcut'} or obj_type != 'docx' or _reserved(n['title']):
            kind = 'unsupported'
        return RemoteEntry(path + '.md', token, obj, '', kind), folder and not _reserved(n['title'])

    def _register(self, entry: RemoteEntry) -> None:
        if entry.path in self._entries:
            raise RemoteError(f'飞书路径不唯一：{entry.path}')
        self._entries[entry.path] = entry

    def _children(self, parent_path: str, token: str) -> Iterable[tuple[str, dict[str, Any]]]:
        seen: set[str] = set()
        for n in self._ls(token):
            title = n['title']
            path = parent_path + '/' + title if parent_path else title
            if not self._in_scope(path) and not self._ancestor(path):
                continue
            if not _safe_name(title) or _key(title) in seen:
                raise RemoteError(f'飞书节点名称不安全或重名：{path}')
            seen.add(_key(title))
            yield path, n

    def scan(self, known_dirs: Iterable[str] = ()) -> list[RemoteEntry]:
        self._scanned = False
        self._dirs = {'': ''}
        self._entries.clear()
        self._parent_pages.clear()
        known = set(known_dirs)
        seen_tokens: set[str] = set()
        queue = [('', '')]
        while queue:
            parent, parent_token = queue.pop()
            for path, n in self._children(parent, parent_token):
                entry, folder = self._classify(path, n, known)
                if entry.node_token in seen_tokens:
                    raise RemoteError('飞书知识空间含重复节点，停止遍历')
                seen_tokens.add(entry.node_token)
                if folder:
                    self._dirs[path] = entry.node_token
                    self._parent_pages.add(entry.node_token)
                    self._register(replace(entry, path=path, kind='dir'))
                    if n.get('has_child'):
                        queue.append((path, entry.node_token))
                if not folder and (path in self.allowlist or self._ancestor(path)):
                    # Occupied namespace: report the configured directory as blocked
                    # even when its ancestor is outside the selected subtree.
                    for scope in self.allowlist:
                        if scope == path or scope.startswith(path + '/'):
                            self._register(replace(entry, path=scope, kind='unsupported', reason='白名单目录位置被非目录节点占用'))
                    continue
                if not self._in_scope(entry.path):
                    continue  # never read a directory-ancestor document outside whitelist
                if entry.kind == 'unsupported':
                    if not folder:
                        self._register(replace(entry, reason='不支持的对象、敏感标题或索引'))
                else:
                    body = self._document_entry(entry, n, folder)
                    if body is not None:
                        self._register(body)
        self._scanned = True
        return list(self._entries.values())

    def _find(self, parent: str, title: str) -> dict[str, Any] | None:
        matches = [n for n in self._ls(parent) if _key(n['title']) == _key(title)]
        if len(matches) > 1 or (matches and matches[0]['title'] != title):
            raise RemoteError(f'飞书目录内存在同名或近似名称：{title}')
        return matches[0] if matches else None

    def _check_path(self, path: str, *, directory: bool = False) -> None:
        if (not self._scanned or not all(_safe_name(p) for p in path.split('/'))
                or not (self._in_scope(path) or (directory and self._ancestor(path)))
                or _reserved(path.rsplit('/', 1)[-1]) or (not directory and not path.endswith('.md'))):
            raise RemoteError(f'目标不在可操作的白名单范围：{path}')

    def _parent(self, path: str) -> str:
        """Re-walk the exact named chain; old tokens alone are not write authority."""
        parts = path.split('/')[:-1]
        token = current = ''
        for part in parts:
            current = f'{current}/{part}' if current else part
            found = self._find(token, part)
            if (not found or found.get('node_type') != 'origin'
                    or found.get('node_token') != self._dirs.get(current)):
                raise RemoteError(f'飞书父目录已移动、删除或替换：{current}')
            token = _token(found['node_token'])
        return token

    def _verify(self, entry: RemoteEntry, *, writable: bool = False) -> dict[str, Any]:
        self._check_path(entry.path)
        if (self._entries.get(entry.path) != entry or entry.kind not in {'doc', 'shortcut'}
                or (writable and (entry.kind != 'doc' or entry.node_token in self._parent_pages))):
            raise RemoteError('拒绝操作未登记节点、快捷方式写入或结构页覆盖')
        found = self._find(self._parent(entry.path), PurePosixPath(entry.path).stem)
        if (not found or found.get('node_token') != entry.node_token or found.get('obj_token') != entry.obj_token
                or found.get('obj_type') != 'docx' or (writable and found.get('has_child'))
                or found.get('node_type') != ('shortcut' if entry.kind == 'shortcut' else 'origin')):
            raise RemoteError('飞书目标已移动、替换或变为结构页')
        if entry.kind == 'shortcut':
            self._check_shortcut(entry)
        snapshot = self._wire.document(entry.obj_token)
        if _rev(snapshot['revision_id']) != entry.revision:
            raise RemoteError('飞书文档版本已变化，停止该篇同步')
        return snapshot

    def whiteboard_snapshot(self, token: str) -> bytes:
        """Render a board to PNG for documents that cannot clone it as a block."""
        return self._wire.download_whiteboard(_token(token))

    def read(self, entry: RemoteEntry) -> codec.Document:
        return self._wire.decode(self._verify(entry))

    def _create_node(self, path: str, directory: bool) -> RemoteEntry:
        self._check_path(path, directory=directory)
        title = PurePosixPath(path).name if directory else PurePosixPath(path).stem
        if _reserved(title):
            raise RemoteError('受保护的文档标题')
        parent = self._parent(path)
        if self._find(parent, title):
            raise RemoteError(f'远端已经存在此名称：{path}')
        args = ['wiki', '+node-create', '--space-id', self.space_id, '--title', title, '--obj-type', 'docx']
        if parent:
            args.extend(['--parent-node-token', parent])
        result = self._wire.call(args)
        if (result.get('resolved_space_id') != self.space_id or result.get('title') != title
                or result.get('obj_type') != 'docx' or result.get('node_type') != 'origin'):
            raise RemoteError('无法核对新建节点；请先重新预览')
        entry = RemoteEntry(path, _token(result.get('node_token')), _token(result.get('obj_token')), '', 'dir' if directory else 'doc')
        if not directory:
            snap = self._wire.document(entry.obj_token)
            if not _empty(snap['content']):
                raise RemoteError('新文档已被编辑，停止填充')
            entry = replace(entry, revision=_rev(snap['revision_id']))
        self._register(entry)
        return entry

    def mkdir(self, path: str) -> RemoteEntry:
        self._check_path(path, directory=True)
        # A deep whitelist may need its namespace ancestors, but must never create
        # unrelated siblings or recreate a parent that disappeared since scan.
        parent = path.rpartition('/')[0]
        if parent and parent not in self._dirs and self._ancestor(parent):
            self.mkdir(parent)
        entry = self._create_node(path, directory=True)
        self._dirs[path] = entry.node_token
        self._parent_pages.add(entry.node_token)
        return entry

    def create(self, path: str, doc: codec.Document) -> RemoteEntry:
        # Validate all content/format before creating even the empty remote Wiki node.
        codec.write_xml(doc, lambda key, _: key + '.png')
        entry = self._create_node(path, directory=False)
        return self.update(entry, doc)

    def update(self, entry: RemoteEntry, doc: codec.Document) -> RemoteEntry:
        snap = self._verify(entry, writable=True)
        if any(xml_root(snap['content']).iter('whiteboard')):
            raise RemoteError('含飞书原生画板的文档只允许拉取，不能覆盖编辑原件')
        if snap.get('reference_map', {}).get('comments'):
            raise RemoteError('远端含评论，整体覆盖会丢失原有评论锚点')
        # Refuse lossy replacement even when the unsupported block pre-dates the baseline.
        # A fresh Wiki docx can contain a single placeholder <p id="..."/>.
        if not _empty(snap['content']):
            self._wire.decode(snap)
        rev = self._wire.overwrite(entry.obj_token, PurePosixPath(entry.path).stem, entry.revision, doc)
        after = self._wire.document(entry.obj_token)
        if _rev(after['revision_id']) != rev or not codec.equivalent(doc, self._wire.decode(after)):
            raise RemoteError('飞书回读校验未通过，请人工核对；不更新同步基线')
        result = replace(entry, revision=rev)
        self._entries[entry.path] = result
        return result
