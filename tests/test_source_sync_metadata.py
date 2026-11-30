"""Archive naming and import metadata are independent from cloud titles."""
from datetime import date
import json

import pytest

from iris.source_sync.metadata import FeishuMetadata, add_import_metadata, source_filename, strip_import_metadata
from iris.source_sync.remote import FeishuRemote
from iris.source_sync.remote_wire import RemoteError
from test_source_sync_remote import MemoryWire


def test_archive_filename_uses_china_creation_date_and_sanitization():
    meta = FeishuMetadata(' 设计/复盘: 终稿 ', created_at='2026-11-29T20:00:00Z', author='张 三')
    assert source_filename(meta) == '20261130-设计复盘-终稿-from张-三.md'
    assert source_filename(FeishuMetadata('资料'), fallback_date=date(2026, 11, 30)) == '20261130-资料.md'
    assert len(source_filename(FeishuMetadata('龙' * 120, author='🌏' * 120)).encode()) <= 240


def test_generated_frontmatter_roundtrip_keeps_user_values_and_structure():
    source = '---\ntitle: 用户已有标题\ntags:\n  - alpha\nnote: |\n  用户说明\n---\n\n原文\n'
    meta = FeishuMetadata('飞书标题', 'https://tenant.feishu.cn/docx/A', '1796019888')
    local, owned = add_import_metadata(source, meta)
    assert local.count('title:') == 1 and 'date: 2026-11-30' in local
    assert 'source_url: "https://tenant.feishu.cn/docx/A"' in local
    assert strip_import_metadata(local, owned) == source
    edited = local.replace('type: 飞书文档', 'type: 我改的')
    assert 'type: 我改的' in strip_import_metadata(edited, owned)


def test_unknown_date_is_not_fabricated_in_frontmatter():
    source = '\n原始正文\n'
    local, owned = add_import_metadata(source, FeishuMetadata('标题'))
    assert 'date' not in owned and 'author' not in owned
    assert strip_import_metadata(local, owned) == source


class MetadataWire(MemoryWire):
    def __init__(self):
        super().__init__()
        self.deny_metadata = False

    def call(self, args, cwd=None):
        if args[1] != 'metas':
            return super().call(args, cwd=cwd)
        self.calls.append(list(args))
        if self.deny_metadata:
            raise RemoteError('denied')
        request = json.loads(args[args.index('--data') + 1])
        token = request['request_docs'][0]['doc_token']
        return {'metas': [{
            'doc_token': token, 'doc_type': 'docx', 'title': '原文', 'author_name': '作者',
            'create_time': '1796019888', 'url': f'https://tenant.feishu.cn/docx/{token}?secret=excluded',
        }]}


def test_shortcut_metadata_uses_original_identity_and_is_lazy():
    wire = MetadataWire()
    parent = wire.add('A')
    origin = wire.add('原文', xml='<p>Hello</p>')
    shortcut = wire.add('快捷标题', parent, kind='shortcut', target=origin)
    wire.nodes[origin]['obj_create_time'] = '1796019888'
    remote = FeishuRemote('123', ['A'], wire=wire)
    entry = next(x for x in remote.scan() if x.node_token == shortcut)
    assert not any(args[1] == 'metas' for args in wire.calls)
    meta = remote.metadata(entry)
    assert meta.title == '原文' and meta.author == '作者'
    assert meta.source_url == f'https://tenant.feishu.cn/docx/{entry.obj_token}'
    assert meta.created_at == '1796019888'
    wire.deny_metadata = True
    fallback = remote.metadata(entry)
    assert fallback.title == '原文' and fallback.created_at == meta.created_at
    assert not fallback.source_url and not fallback.author
    wire.export = False
    with pytest.raises(RemoteError):
        remote.metadata(entry)
