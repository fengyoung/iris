"""Index and explicitly type-scoped lookups; all records are synthetic."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from iris.analysis._dashboard_gate import deriving
from iris.dashboards import answer
from iris.dashboards.adapters import Snapshot
from iris.dashboards.models import DashboardRecord
from iris.dashboards.overview import render_overview


def _record(name: str, key: str, analysis_type: str = "", **values: str) -> DashboardRecord:
    return DashboardRecord(
        id=key, name=name, url=f"https://example.test/{key}", analysis_type=analysis_type,
        aliases=[name], metrics=["识别率"], business_objects=["样本归因"],
        sections={"指标口径": "合成内部口径"}, **values,
    )


@pytest.fixture
def records():
    return [
        _record("示例运营监控", "routine-demo", "routine", business_domain="质量"),
        _record("示例归因研究", "thematic-demo", "thematic", business_domain="质量"),
        _record("旧条目", "legacy-demo"),
        _record("停用研究", "archived-demo", "thematic", status="dead"),
    ]


@pytest.fixture
def registry(monkeypatch, records):
    instance = SimpleNamespace(load=lambda: records)
    monkeypatch.setattr(answer.Registry, "from_bundle", lambda _: instance)
    monkeypatch.setattr(answer, "is_taskpanel_job", lambda: False)
    return instance


def _forbid_fetch(*args, **kwargs):
    pytest.fail("This request must not fetch a dashboard")


def test_index_type_column_preserves_groups_and_keeps_unclassified(records):
    text = render_overview(records, {}, now="2042-01-01")
    assert "### 质量" in text
    assert "### 未分类" in text
    assert "| 台账 | 看板类型 | 状态 |" in text
    assert "| 示例运营监控 | 常规看板 |" in text
    assert "| 示例归因研究 | 专题分析 |" in text
    assert "| 旧条目 | 未分类 |" in text
    assert "合成内部口径" not in text


@pytest.mark.parametrize("question, kind, expected", [
    ("列出所有专题分析", "thematic", "示例归因研究"),
    ("常规看板有哪些？", "routine", "示例运营监控"),
    ("我登记了哪些专题分析看板？", "thematic", "示例归因研究"),
])
def test_typed_lists_do_not_fetch_or_include_private_fields(registry, monkeypatch, question, kind, expected):
    monkeypatch.setattr(answer, "_fetch_snapshot", _forbid_fetch)
    result = answer.build(question, [], None)
    assert result is not None
    assert result.payload["mode"] == "registry_list"
    assert result.payload["analysis_type"] == kind
    assert [item["name"] for item in result.payload["items"]] == [expected]
    assert "https://" not in result.answer
    assert "合成内部口径" not in result.answer


def test_find_is_scoped_and_not_treated_as_an_indicator_query(registry, monkeypatch):
    monkeypatch.setattr(answer, "_fetch_snapshot", _forbid_fetch)
    result = answer.build("在专题分析里找有识别率的看板", [], None)
    assert result is not None
    assert result.payload["mode"] == "registry_find"
    assert [item["name"] for item in result.payload["items"]] == ["示例归因研究"]
    assert "示例运营监控" not in result.answer


def test_find_by_business_object_without_an_indicator(registry, monkeypatch):
    monkeypatch.setattr(answer, "_fetch_snapshot", _forbid_fetch)
    result = answer.build("在专题分析里找样本归因", [], None)
    assert result is not None
    assert [item["name"] for item in result.payload["items"]] == ["示例归因研究"]


def test_explicit_metric_reaches_only_scoped_dashboard(registry, monkeypatch):
    def fetch(record, **_):
        assert record.id == "thematic-demo"
        return Snapshot(record.id, record.url, record.name, "synthetic", tables=[[["指标", "识别率"], ["合计", "21%"]]])

    monkeypatch.setattr(answer, "_fetch_snapshot", fetch)
    result = answer.build("在专题分析里查识别率是多少？", [], None)
    assert result is not None
    assert result.payload["analysis_type"] == "thematic"
    assert result.payload["dashboard_id"] == "thematic-demo"
    assert result.payload["fetched"]
    assert "21%" in result.answer


def test_scoped_no_match_never_falls_back(registry, monkeypatch):
    monkeypatch.setattr(answer, "_fetch_snapshot", _forbid_fetch)
    result = answer.build("在常规看板里查不存在的比率是多少", [], None)
    assert result is not None
    assert result.payload["mode"] == "registry_no_match"
    assert "未查询其他类型" in result.answer
    assert "示例归因研究" not in result.answer


@pytest.mark.parametrize("question", [
    "列出所有专题分析和常规看板",
    "不要在专题分析里查识别率是多少",
    "在常规看板里查识别率，排除专题分析",
])
def test_ambiguous_types_request_clarification(registry, monkeypatch, question):
    monkeypatch.setattr(answer, "_fetch_snapshot", _forbid_fetch)
    result = answer.build(question, [], None)
    assert result is not None
    assert result.payload["mode"] == "registry_type_clarification"
    assert not result.payload["fetched"]


@pytest.mark.parametrize("question", ["如何做专题分析？", "专题分析方法论是什么？", "这周例会有哪些结论？"])
def test_ordinary_questions_keep_original_route(registry, question):
    assert not answer.registry_intent(question)
    assert answer.build(question, [], None) is None


@pytest.mark.parametrize("question", ["列出所有专题分析", "在专题分析里找识别率", "在专题分析里查识别率是多少"])
def test_typed_routes_keep_privacy_boundaries(registry, monkeypatch, question):
    monkeypatch.setattr(registry, "load", _forbid_fetch)
    monkeypatch.setattr(answer, "_fetch_snapshot", _forbid_fetch)
    assert answer.registry_intent(question)
    with deriving():
        result = answer.build(question, [], None)
        assert result is not None and result.payload == {"mode": "refused"}
    monkeypatch.setattr(answer, "is_taskpanel_job", lambda: True)
    result = answer.build(question, [], None)
    assert result is not None and result.payload == {"mode": "taskpanel_redacted"}


@pytest.mark.unit
def test_pass_rate_is_not_an_alias_of_api_success_rate() -> None:
    from iris.dashboards.match import match, normalize_question

    record = _record("接口质量", "synthetic", "routine")
    record.metrics = ["成功率"]
    assert normalize_question("审核通过率") == "审核通过率"
    assert not match("审核通过率是多少", [record])
