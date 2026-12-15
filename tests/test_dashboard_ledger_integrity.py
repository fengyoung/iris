"""Integrity and freshness checks run only against synthetic, isolated ledgers."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from iris.app.cli._handlers import _dashboards as h
from iris.dashboards import browser as br
from iris.dashboards.models import DashboardRecord, OVERVIEW_FILENAME, normalize_url, url_problems
from iris.dashboards.overview import write_overview
from iris.dashboards.registry import DashboardRegistryError, Registry


@pytest.fixture
def registry(tmp_path, monkeypatch):
    monkeypatch.setattr('iris.dashboards.registry._lock_path', lambda: tmp_path / 'lock')
    reg = Registry(tmp_path / 'SOURCE' / '10-看板台账')
    monkeypatch.setattr(Registry, 'from_bundle', classmethod(lambda cls, bundle: reg))
    monkeypatch.setattr(h, '_audit_outbound', lambda bundle: [])
    monkeypatch.setattr(h, '_is_tty', lambda: False)
    return reg


def record(**kwargs):
    return DashboardRecord(**({'id': 'demo', 'name': '示例', 'url': 'https://dash.example.test/a',
                               'metrics': ['正常率'], 'access_adapter': 'zloop'} | kwargs))


def args(**kwargs):
    return SimpleNamespace(**({'url': '', 'subject': '', 'pretty': False} | kwargs))


logger = SimpleNamespace(log=lambda *_: None)


def test_duplicate_id_by_filename_never_changes_either_record(registry):
    first = registry.create(record())
    second = first.with_name('other.md')
    second.write_text(record(name='乙').render())
    old = (first.read_bytes(), second.read_bytes())
    with pytest.raises(DashboardRegistryError):
        registry.update('other', lambda rec: setattr(rec, 'name', '新名'))
    assert old == (first.read_bytes(), second.read_bytes())


def test_partial_scan_cannot_replace_index(registry, capsys):
    registry.create(record())
    path = write_overview(registry)
    old = path.read_bytes()
    (registry.root / 'broken.md').write_bytes(b'\xff')
    assert h.handle_dashboard_list(args(), None, logger) == 1
    out = json.loads(capsys.readouterr().out)
    assert out['partial'] and out['unreadable_entries'] == ['broken.md']
    assert h.handle_dashboard_overview(args(), None, logger) == 1
    assert not json.loads(capsys.readouterr().out)['written']
    assert path.read_bytes() == old


@pytest.mark.parametrize('url', ['http://dash.example.test/a', 'https://dash.example.test/a?token=PRIVATE',
                                 'https://dash.example.test/#/view?code=PRIVATE', 'https://[INVALID'])
def test_unsafe_input_rejected_before_probe_in_preview_or_write(registry, monkeypatch, capsys, url):
    monkeypatch.setattr(h, '_probe_and_build', lambda _: pytest.fail('must reject before probe'))
    for commit in [False, True]:
        assert h.handle_dashboard_add(args(url=url, assume_yes=commit), None, logger) == 1
        raw = capsys.readouterr().out
        assert 'PRIVATE' not in raw and json.loads(raw)['written'] == 0
    assert not registry.root.exists()


def test_history_and_duplicate_policy(registry):
    reg = record()
    registry.create(reg)
    bad = record(id='other', url_history=['https://dash.example.test/b?signature=PRIVATE'])
    assert any('url_history' in p and 'PRIVATE' not in p for p in bad.validate())
    with pytest.raises(DashboardRegistryError, match='不能重复新建'):
        registry.reconcile(reg, reg.url, lambda *_: 'new', h._merge_prefill, commit=False)
    assert normalize_url(reg.url + '#/one') != normalize_url(reg.url + '#/two')
    assert normalize_url(reg.url + '?fromDate=1') != normalize_url(reg.url + '?fromDate=2')
    assert url_problems('https://u:PRIVATE@example.test/') and 'PRIVATE' not in str(url_problems('http://u:PRIVATE@example.test/'))


def test_ambiguous_fp_requires_explicit_target(registry):
    records = [record(id=f'b{i}', url=f'https://dash.example.test/{i}') for i in range(3)]
    for item in records[:2]:
        registry.create(item)
    newest = records[2]
    with pytest.raises(DashboardRegistryError, match='多个指纹候选'):
        registry.reconcile(newest, newest.url, lambda *_: 'merge', h._merge_prefill)
    result = registry.reconcile(newest, newest.url, lambda *_: 'merge', h._merge_prefill, merge_id='b1')
    assert result['record'].id == 'b1' and registry.resolve('b1').url_history == [newest.url]
    assert registry.resolve('b0').url_history == []


def test_freshness_preview_explicit_apply_and_no_rollback(registry, monkeypatch, capsys):
    path = registry.create(record(data_as_of='2026-01-01', sections={'怎么看': '人工说明'}))
    old = path.read_bytes()
    text = ['更新日期 2026-01-02']
    def probe(url, **_):
        return br.PageCapture(url, title='示例', frames=[br.FrameCapture(0, url, text=text[0] + '\n示例内容' * 22,
                                                                     tables=[[['值'], ['1']]])])
    monkeypatch.setattr(br, 'probe', probe)
    for commit in [False, True]:
        assert h.handle_dashboard_check(args(deep=True, freshness=True, fix=commit, assume_yes=commit), None, logger) == 0
        item = json.loads(capsys.readouterr().out)['items'][0]
        assert item['freshness'] == {'status': 'updatable', 'recorded': '2026-01-01',
                                     'online': '2026-01-02', 'evidence_label': '更新日期'}
        if not commit:
            assert path.read_bytes() == old
    text[0] = '更新日期 2026-01-01'
    assert h.handle_dashboard_check(args(deep=True, freshness=True, fix=True, assume_yes=True), None, logger) == 0
    assert json.loads(capsys.readouterr().out)['items'][0]['freshness']['status'] == 'source_older'
    loaded = registry.resolve('demo')
    assert loaded.data_as_of == '2026-01-02' and loaded.sections['怎么看'] == '人工说明'


def test_pending_and_unknown_are_not_unchanged(registry, monkeypatch, capsys):
    registry.create(record(data_as_of='2026-01'))
    monkeypatch.setattr(br, 'probe', lambda url, **_: br.PageCapture(url, error='preview_pending: demo'))
    assert h.handle_dashboard_check(args(deep=True, freshness=True), None, logger) == 1
    item = json.loads(capsys.readouterr().out)['items'][0]
    assert item['freshness']['status'] == 'preview_pending' and not item['fixes']
    assert h._compare_stamp('2026-01', '2026-01', '统计期间') == 'period_unchanged'
    assert h._compare_stamp('2026-01', '', '') == 'date_unknown'
    assert h._compare_stamp('2026-01', '2026-01-03', '更新日期') == 'incomparable'


def test_five_board_check_reports_partial_refresh_without_writes(registry, monkeypatch, capsys):
    old = {}
    for n in range(5):
        path = registry.create(record(id=f'demo{n}', name=f'合成看板{n}',
            url=f'https://dash.example.test/board/{n}', data_as_of='2041-11' if n == 3 else '2041-12-07'))
        old[path] = path.read_bytes()

    def probe(url, **_):
        n = int(url[-1])
        if n == 4:
            return br.PageCapture(url, error='origin_not_allowed')
        text = '报告期 2041年11月' if n == 3 else '数据截至 2041-12-09；生成于 2041-12-10'
        return br.PageCapture(url, frames=[br.FrameCapture(0, url, text=text, tables=[[['指标'], ['合成值']]])])

    monkeypatch.setattr(br, 'probe', probe)
    assert h.handle_dashboard_check(args(deep=True, freshness=True), None, logger) == 1
    result = json.loads(capsys.readouterr().out)
    states = {item['id']: item['freshness']['status'] for item in result['items']}
    assert states == {**{f'demo{n}': 'updatable' for n in range(3)},
                      'demo3': 'period_unchanged', 'demo4': 'origin_not_allowed'}
    assert result['partial'] and result['written'] == 0
    assert all(path.read_bytes() == original for path, original in old.items())


def test_metric_alias_cli_roundtrip_without_touching_verified(registry, capsys):
    path = registry.create(record())
    assert not registry.resolve('demo').last_verified
    def fill(mapping, commit=True):
        code = h.handle_dashboard_fill(args(dash_id='demo', assume_yes=commit, metric_aliases=mapping), None, logger)
        return code, json.loads(capsys.readouterr().out)
    old = path.read_bytes()
    assert fill('{"通过率":"正常率"}', False)[1]['changed'] == ['metric_aliases']
    assert path.read_bytes() == old
    assert fill('{"通过率":"正常率"}')[0] == 0
    loaded = registry.resolve('demo')
    assert loaded.metric_aliases == {'通过率': '正常率'} and not loaded.last_verified
    assert fill('{"通过率":"不存在"}')[0] == 1
    assert registry.resolve('demo').metric_aliases == loaded.metric_aliases
    assert fill('{}')[0] == 0 and registry.resolve('demo').metric_aliases == {}
    assert (registry.root / OVERVIEW_FILENAME).exists()
