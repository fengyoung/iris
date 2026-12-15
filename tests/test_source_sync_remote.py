"""Contract tests use an in-memory lark-cli responder, never the real CLI or vault."""
from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import replace
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from iris.source_sync.codec import Document, equivalent
from iris.source_sync.remote import FeishuRemote
from iris.source_sync.remote_wire import RemoteError, Wire, run_cli


class MemoryWire(Wire):
    def __init__(self):
        self.nodes = {}
        self.docs = {}
        self.media = {}
        self.calls = []
        self.export = True
        self.partial = False
        self.inject_revision_change = False

    def add(self, title, parent='', *, kind='origin', obj_type='docx', xml='', target=None):
        token = 'wiki' + str(len(self.nodes) + 1)
        obj = self.nodes[target]['obj_token'] if target else 'doc' + str(len(self.nodes) + 1)
        node = dict(title=title, node_type=kind, obj_type=obj_type, parent_node_token=parent,
                    has_child=False, space_id='123', obj_token=obj, node_token=token,
                    origin_node_token=target or token)
        if parent:
            self.nodes[parent]['has_child'] = True
        self.nodes[token] = node
        if not target:
            self.docs[obj] = dict(content=f'<title>{title}</title>' + xml, document_id=obj, revision_id=1)
        return token

    def call(self, args, cwd=None):
        self.calls.append(list(args))
        def arg(flag, default=None):
            return args[args.index(flag) + 1] if flag in args else default
        op = args[1]
        if op == '+node-list':
            return {'nodes': [n.copy() for n in self.nodes.values() if n['parent_node_token'] == arg('--parent-node-token', '')], 'has_more': False}
        if op == '+node-get':
            return self.nodes[arg('--node-token')].copy()
        if op == '+node-create':
            token = self.add(arg('--title'), arg('--parent-node-token', ''), xml='<p id="blank" align="left"></p>')
            return {**self.nodes[token], 'resolved_space_id': '123'}
        if op == 'permission.members':
            assert arg('--action') == 'export'
            return {'auth_result': self.export}
        if op == 'metas':
            return {'metas': []}
        if op == '+fetch':
            return {'document': self.docs[arg('--doc')].copy()}
        if op == '+media-download':
            (cwd / 'media.bin').write_bytes(self.media[arg('--token')])
            return {}
        if op == '+update':
            doc = self.docs[arg('--doc')]
            if self.inject_revision_change:
                doc.update(revision_id=doc['revision_id'] + 1, content='<title>N</title><p>another editor</p>')
            if int(arg('--revision-id')) != doc['revision_id']:
                raise RemoteError('revision changed')
            xml = (cwd / arg('--content').removeprefix('@')).read_text()
            root = ET.fromstring('<root>' + xml + '</root>')
            for image in root.iter('img'):
                token = 'asset' + str(len(self.media) + 1)
                self.media[token] = (cwd / image.attrib.pop('path').removeprefix('@')).read_bytes()
                image.attrib['token'] = token
            doc.update(content=''.join(ET.tostring(el, encoding='unicode') for el in root), revision_id=doc['revision_id'] + 1)
            return {'document': {'revision_id': doc['revision_id']}, 'result': 'partial_success' if self.partial else 'success'}
        pytest.fail(f'unexpected CLI: {args}')


def test_seed_scope_create_and_sync_inline_media():
    wire = MemoryWire()
    home = wire.add('首页')
    wire.add('ignored', home)
    remote = FeishuRemote('123', ['参考/2026'], wire=wire)
    assert not remote.scan()
    assert not any(home in args for args in wire.calls)
    year = remote.mkdir('参考/2026')
    assert year.kind == 'dir'
    image = b'\x89PNG\r\n\x1a\n' + b'example'
    digest = hashlib.sha256(image).hexdigest()
    doc = Document(f'# Report\n\n![image](iris-image:{digest})\n\n| A | B |\n| --- | --- |\n| 2 | 3 |\n', {digest: image})
    report = remote.create('参考/2026/Report.md', doc)
    assert report.revision == '2'
    assert equivalent(remote.read(report), doc)
    assert any(a[1] == '+update' and a[a.index('--revision-id') + 1] == '1' for a in wire.calls)
    again = remote.scan(['参考/2026'])
    assert {e.path for e in again} == {'参考', '参考/2026', '参考/2026/Report.md'}
    assert sum(a[1] == '+node-create' for a in wire.calls) == 3


def test_shortcut_resolves_readable_original_but_never_writes_to_it():
    wire = MemoryWire()
    a = wire.add('A')
    origin = wire.add('Original', xml='<p>text</p>')
    alias = wire.add('Alias', a, kind='shortcut', target=origin)
    remote = FeishuRemote('123', ['A'], wire=wire)
    link = next(n for n in remote.scan() if n.node_token == alias)
    assert link.kind == 'shortcut' and remote.read(link).markdown.strip() == 'text'
    with pytest.raises(RemoteError):
        remote.update(link, Document('new', {}))
    with pytest.raises(RemoteError):
        remote.update(replace(link, kind='doc'), Document('new', {}))
    wire.docs[link.obj_token]['revision_id'] = 9
    assert next(n for n in remote.scan() if n.node_token == alias).revision == '9'
    wire.export = False
    assert next(n for n in remote.scan() if n.node_token == alias).kind == 'unsupported'
    wire.export = True
    wire.nodes[origin]['title'] = '调薪方案'
    assert next(n for n in remote.scan() if n.node_token == alias).kind == 'unsupported'
    assert all(a[1] != '+update' for a in wire.calls)


@pytest.mark.parametrize('origin_ref', [None, ''])
def test_drive_backed_shortcut_without_wiki_origin_requires_export(origin_ref):
    wire = MemoryWire()
    parent = wire.add('A')
    original = wire.add('Original', xml='<p>内容</p>')
    alias = wire.add('Alias', parent, kind='shortcut', target=original)
    wire.nodes[alias]['origin_node_token'] = origin_ref
    remote = FeishuRemote('123', ['A'], wire=wire)

    entry = next(n for n in remote.scan() if n.node_token == alias)
    assert entry.kind == 'shortcut'
    assert remote.metadata(entry).title == 'Original'
    assert remote.read(entry).markdown.strip() == '内容'
    with pytest.raises(RemoteError):
        remote.update(entry, Document('new'))

    wire.export = False
    wire.calls.clear()
    entry = next(n for n in remote.scan(known_dirs=['A']) if n.node_token == alias)
    assert entry.kind == 'unsupported' and '不允许导出' in entry.reason
    assert not any(a[1] == '+fetch' and entry.obj_token in a for a in wire.calls)

    wire.export = True
    wire.docs[entry.obj_token]['content'] = '<title>调薪方案</title><p>内容</p>'
    assert next(n for n in remote.scan() if n.node_token == alias).kind == 'unsupported'


def test_recheck_entire_chain_and_reject_existing_sibling_before_create():
    wire = MemoryWire()
    root = wire.add('A')
    parent = wire.add('2026', root)
    remote = FeishuRemote('123', ['A'], wire=wire)
    remote.scan(['A/2026'])
    wire.add('N', parent)
    with pytest.raises(RemoteError, match='已经存在'):
        remote.create('A/2026/N.md', Document('x', {}))
    wire.nodes[root]['title'] = 'Outside'
    with pytest.raises(RemoteError, match='父目录'):
        remote.create('A/2026/New.md', Document('x', {}))
    assert not any(a[1] == '+node-create' for a in wire.calls)


def test_unmapped_and_reserved_targets_never_create_nodes():
    wire = MemoryWire()
    remote = FeishuRemote('123', ['A'], wire=wire)
    remote.scan()
    for p in ('Other/x.md', 'A/../Outside.md', 'A/_INDEX.md', 'A/薪酬方案.md'):
        with pytest.raises(RemoteError):
            remote.create(p, Document('x', {}))
    assert not any(a[1] == '+node-create' for a in wire.calls)


def test_revision_race_and_partial_response_are_not_successful_writes():
    wire = MemoryWire()
    root = wire.add('A')
    wire.add('N', root, xml='<p>old</p>')
    remote = FeishuRemote('123', ['A'], wire=wire)
    entry = next(n for n in remote.scan() if n.kind == 'doc')
    wire.inject_revision_change = True
    with pytest.raises(RemoteError, match='revision changed'):
        remote.update(entry, Document('new', {}))
    assert 'another editor' in wire.docs[entry.obj_token]['content']
    wire.inject_revision_change = False
    wire.partial = True
    entry = next(n for n in remote.scan() if n.kind == 'doc')
    with pytest.raises(RemoteError, match='未完整写入'):
        remote.update(entry, Document('new', {}))
    assert sum(args[1] == '+update' for args in wire.calls) == 2


def test_body_of_structural_page_is_not_discarded_or_replaced():
    wire = MemoryWire()
    a = wire.add('A')
    p = wire.add('P', a, xml='<p>Real content</p>')
    wire.add('Child', p)
    remote = FeishuRemote('123', ['A'], wire=wire)
    entries = {e.path: e for e in remote.scan()}
    assert entries['A/P'].kind == 'dir'
    body = entries['A/P.md']
    assert remote.read(body).markdown.strip() == 'Real content'
    with pytest.raises(RemoteError, match='结构页'):
        remote.update(body, Document('other', {}))


def test_missing_data_pagination_collision_and_comments_fail_closed(monkeypatch):
    wire = MemoryWire()
    a = wire.add('A')
    p = wire.add('N', a)
    remote = FeishuRemote('123', ['A'], wire=wire)
    entry = next(n for n in remote.scan() if n.node_token == p)
    wire.docs[entry.obj_token]['reference_map'] = {'comments': {'c1': {}}}
    with pytest.raises(RemoteError, match='评论'):
        remote.update(entry, Document('x', {}))
    wire.add('n', a)
    with pytest.raises(RemoteError, match='重名'):
        remote.scan()
    monkeypatch.setattr(wire, 'call', lambda _: {'nodes': [], 'has_more': True})
    with pytest.raises(RemoteError, match='不完整'):
        remote.scan()


def test_occupied_deep_scope_is_visible_without_traversing_shortcut():
    wire = MemoryWire()
    origin = wire.add('external')
    wire.add('A', kind='shortcut', target=origin)
    remote = FeishuRemote('123', ['A/selected'], wire=wire)
    [entry] = remote.scan()
    assert entry.path == 'A/selected' and entry.kind == 'unsupported'
    assert [args[1] for args in wire.calls] == ['+node-list']
    with pytest.raises(RemoteError, match='已经存在'):
        remote.mkdir('A/selected')


def test_transport_strict_errors_and_user_identity(monkeypatch, tmp_path):
    calls = []
    def mock(cmd, **opts):
        calls.append((cmd, opts))
        return subprocess.CompletedProcess(cmd, 0, json.dumps({'ok': True, 'identity': 'user', 'data': {'a': 1}}), '')
    monkeypatch.setattr(subprocess, 'run', mock)
    assert run_cli(['docs', '+fetch'], tmp_path) == {'a': 1}
    cmd, opts = calls[0]
    assert cmd[-2:] == ['--as', 'user'] and Path(opts['cwd']) == tmp_path
    monkeypatch.setattr(subprocess, 'run', lambda *a, **k: subprocess.CompletedProcess([], 0, '{"ok":true}', ''))
    with pytest.raises(RemoteError):
        run_cli(['wiki', '+node-list'])
