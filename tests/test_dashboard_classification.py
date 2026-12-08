"""Regression tests for locally suggested and human-confirmed dashboard types."""
from types import SimpleNamespace

import pytest

from iris.app.cli._handlers import _dashboards as cli
from iris.dashboards.enroll import suggest_analysis_type
from iris.dashboards.models import DashboardRecord


def prefill(suggestion=None):
    return SimpleNamespace(
        record=DashboardRecord('demo', '样例', 'https://example.test/board'),
        analysis_type_suggestion=suggestion,
    )


def test_classification_ignores_refresh_schedule():
    assert suggest_analysis_type('看板', '每日刷新；上一版日期 2042-01-01') is None
    assert suggest_analysis_type('样例', '归因分析，每日刷新')[0] == 'thematic'
    assert suggest_analysis_type('样例', '日常监控、按需刷新')[0] == 'routine'
    assert suggest_analysis_type('专题分析', '日常监控') is None


@pytest.mark.parametrize(('specified', 'interactive', 'answer', 'expected'), [
    ('routine', True, '', 'routine'),
    ('', False, '', ''),
    ('', True, '', ''),
    ('', True, 'y', 'thematic'),
    ('', True, '1', 'routine'),
])
def test_only_manual_or_confirmed_type_is_persistable(monkeypatch, specified, interactive, answer, expected):
    monkeypatch.setattr(cli, '_ask', lambda *_: answer)
    item = prefill(('thematic', '合成页面证据'))
    result = cli._review_analysis_type(item, specified, interactive=interactive)
    assert result['confirmed'] is bool(expected)
    assert DashboardRecord.from_text(item.record.render()).analysis_type == expected


def test_invalid_type_fails_schema_validation():
    item = prefill()
    item.record.analysis_type = 'unknown'
    assert any('analysis_type' in problem for problem in item.record.validate())


def test_no_page_evidence_does_not_invent_type():
    item = prefill()
    result = cli._review_analysis_type(item, '', interactive=False)
    assert result['suggested'] is None
    assert result['label'] == '未分类'
    assert 'analysis_type:' not in item.record.render()
