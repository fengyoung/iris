"""Freshness and readiness contracts; no live services or credentials."""
from types import SimpleNamespace

import pytest

from iris.app.cli._handlers import _dashboards as handlers
from iris.dashboards import browser as br, server
from iris.dashboards.adapters import Snapshot, _classify, extract_data_stamp, generated_stamp


@pytest.mark.parametrize(('text', 'stamp'), [
    ('数据截至 2041-12-09；生成于 2041-12-10 06:12', ('2041-12-09', '数据截至')),
    ('取数分区 2041-12-09\n数据区间 2041-11-10 ~ 2041-12-09', ('2041-12-09', '取数分区')),
    ('报告期：2041 年 11 月；生成于 2041-12-10', ('2041-11', '统计期间')),
    ('生成于 2041-12-10；取数于 12/10 09:30；上年 2040年11月', ('', '')),
    ('更新日期 2041-12-09；更新日期 2041-12-10', ('', '')),
    ('更新日期 2041-02-30', ('', '')),
])
def test_only_labeled_valid_business_dates(text, stamp):
    assert extract_data_stamp(text) == stamp


def test_generated_and_local_fact_period_are_distinct():
    assert generated_stamp('生成于 2041-12-10 06:12') == '2041-12-10 06:12'
    snap = Snapshot('demo', 'https://dash.example.test/app', 'Example', 'manual',
                    tables=[[['指标', '预算'], ['成本', '300\n占 30%']]], data_as_of='2041-12-09')
    assert [(f.value, f.period) for f in snap.facts()] == [('300', '')]


@pytest.mark.asyncio
async def test_pending_then_ready_uses_same_page(monkeypatch):
    url = 'https://dash.example.test/drive/shares/demo'
    class Page:
        async def wait_for_timeout(self, delay):
            assert delay > 0
    page = Page()
    page.url = url
    pending = br.PageCapture(url, frames=[br.FrameCapture(0, url, text='正在准备预览内容')])
    ready = br.PageCapture(url, frames=[br.FrameCapture(0, url, tables=[[['指标', '值'], ['样例', '9']]])])
    replies = iter([pending, ready])
    async def collect(current, policy):
        assert current is page
        return next(replies)
    monkeypatch.setattr(br, '_collect', collect)
    policy = br.Policy(access=frozenset({'dash.example.test'}))
    assert await br._read_ready(page, url, policy, 100) is ready
    replies = iter([ready])
    wrong_board = await br._read_ready(page, url.replace('demo', 'another'), policy, 0)
    assert wrong_board.error == 'redirect_mismatch' and not wrong_board.frames


@pytest.mark.parametrize('code', ['preview_pending', 'network_error', 'permission_denied', 'client_origin_not_allowed'])
def test_query_preserves_diagnostic_code(code):
    assert _classify(br.PageCapture('https://dash.example.test', error=code)).reason == code


def test_login_result_does_not_forward_auth_material(monkeypatch):
    url = 'https://dash.example.test/app'
    monkeypatch.setenv(br.ENV_ACCESS_HOSTS, 'dash.example.test')
    monkeypatch.setattr(server, 'running', lambda: None)
    monkeypatch.setattr(br, 'wait_for_login', lambda url: br.PageCapture(url, title='PRIVATE',
                         frames=[br.FrameCapture(0, url, text='PRIVATE')]))
    emitted = {}
    monkeypatch.setattr(handlers, '_emit_output', lambda _, payload, **kw: emitted.update(payload))
    args = SimpleNamespace(url=url, platform='', pretty=False)
    assert handlers.handle_browser_login(args, None, SimpleNamespace(log=lambda *args: None)) == 0
    assert not {'device_link', 'device_code', 'title'} & emitted.keys()
    assert 'PRIVATE' not in str(emitted)
