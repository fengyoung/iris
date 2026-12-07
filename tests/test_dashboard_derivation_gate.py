"""衍生链路闸门回归：看板台账私有答案不得进入模型 / 日志 / 导出。"""

from __future__ import annotations

from typing import Any

import pytest

from iris.analysis._dashboard_gate import (
    DashboardDerivationRefused,
    ensure_derivable,
    is_dashboard_response,
)
from iris.qa.models import QAResponse

SECRET = "测试私密指标 12.3 万元（演示口径）"


class _FakeLogger:
    def __init__(self) -> None:
        self.events: list[tuple[str, Any]] = []

    def log(self, event: str, payload: Any = None) -> None:
        self.events.append((event, payload))


class _FakeLLM:
    def __init__(self) -> None:
        self.calls = 0

    def generate(self, *args: Any, **kwargs: Any) -> Any:  # pragma: no cover - 不应被调用
        self.calls += 1
        raise AssertionError("LLM 不应在拒绝路径上被调用")


def _dashboard_response() -> QAResponse:
    return QAResponse(
        question="质检预算的贡献利润是多少",
        answer=SECRET,
        retrieval_total_hits=0,
        mode="dashboard",
        blocks=[],
        structured={"dashboard": {"dashboard_id": "miaoda-x"}},
    )


@pytest.mark.unit
def test_gate_detects_dashboard_mode_and_structured_marker() -> None:
    assert is_dashboard_response(_dashboard_response()) is True
    normal = QAResponse(question="q", answer="a", retrieval_total_hits=0, mode="local", blocks=[])
    assert is_dashboard_response(normal) is False
    assert is_dashboard_response(None) is False
    with pytest.raises(DashboardDerivationRefused):
        ensure_derivable(_dashboard_response(), surface="test")


@pytest.mark.unit
def test_log_refusal_carries_no_content() -> None:
    from iris.analysis._dashboard_gate import log_refusal

    logger = _FakeLogger()
    log_refusal(logger, "build-report")
    assert logger.events == [
        ("dashboard_derivation_refused", {"surface": "build-report", "reason": "dashboard_private"})
    ]
    assert SECRET not in str(logger.events)


@pytest.mark.integration
def test_report_refuses_dashboard_answer_before_llm_and_logs(monkeypatch) -> None:
    from iris.analysis.service import AnalysisReportService

    service = object.__new__(AnalysisReportService)
    service._qa = type("QA", (), {"ask": staticmethod(lambda *a, **k: _dashboard_response())})()
    llm = _FakeLLM()
    service._llm = llm
    logger = _FakeLogger()
    service._logger = logger

    result = service.build_report("质检查询", top_k=4, mode="llm")

    assert result.mode == "refused"
    assert SECRET not in result.markdown
    assert llm.calls == 0
    assert [event for event, _ in logger.events] == ["dashboard_derivation_refused"]
    assert SECRET not in str(logger.events)


@pytest.mark.integration
def test_mindmap_refuses_dashboard_answer_before_llm_and_logs() -> None:
    from iris.analysis.mindmap import MindmapService

    service = object.__new__(MindmapService)
    service._qa = type("QA", (), {"ask": staticmethod(lambda *a, **k: _dashboard_response())})()
    llm = _FakeLLM()
    service._llm = llm
    logger = _FakeLogger()
    service._logger = logger

    result = service.build_mindmap("质检查询", top_k=4, mode="llm")

    assert "看板台账私有数据" in result.markdown
    assert SECRET not in result.markdown
    assert llm.calls == 0
    assert [event for event, _ in logger.events] == ["dashboard_derivation_refused"]


@pytest.mark.unit
def test_report_sources_supports_dict_blocks() -> None:
    from iris.app.cli._handlers._content import _report_sources

    blocks = [
        {"relative_path": "05-会议纪要/a.md", "score": 1},
        {"citation": {"relative_path": "10-看板台账/x.md"}},
        {"citation": None},
        {},
    ]
    assert _report_sources(blocks) == ["05-会议纪要/a.md", "10-看板台账/x.md"]
    assert _report_sources(None) == []


@pytest.mark.unit
def test_export_guard_blocks_when_sources_extracted_from_dicts() -> None:
    from iris.app.cli._handlers._content import _report_sources
    from iris.dashboards.guard import DashboardExportBlocked, ensure_exportable

    blocks = [{"citation": {"relative_path": "10-看板台账/x.md"}}]
    with pytest.raises(DashboardExportBlocked):
        ensure_exportable("普通正文", sources=_report_sources(blocks))


# ── contextvars：衍生链路 0 取数 / 0 模型 ────────────────────


@pytest.mark.integration
def test_build_refuses_before_fetch_when_deriving(tmp_path, monkeypatch) -> None:
    from iris.analysis._dashboard_gate import deriving
    from iris.dashboards import answer as ans
    from iris.dashboards.models import DashboardRecord
    from iris.dashboards.registry import Registry

    registry = Registry(root=tmp_path / "10-看板台账")
    registry.save(
        DashboardRecord(
            id="miaoda-t1",
            name="质检预算看板",
            url="https://x.example.test/app/app1",
            platform="miaoda",
            status="draft",
            business_objects=["质检"],
            metrics=["贡献利润"],
            aliases=["质检预算"],
            sections={"指标口径": "贡献利润 = 收入 − 总成本"},
        )
    )
    monkeypatch.setattr(Registry, "from_bundle", classmethod(lambda cls, bundle: registry))

    calls = {"fetch": 0, "interpret": 0}

    def _boom_fetch(record):  # pragma: no cover - 不应被调用
        calls["fetch"] += 1
        raise AssertionError("衍生链路不应取数")

    def _boom_interpret(*args, **kwargs):  # pragma: no cover
        calls["interpret"] += 1
        raise AssertionError("衍生链路不应调用模型")

    monkeypatch.setattr(ans, "fetch", _boom_fetch)
    monkeypatch.setattr(ans, "interpret", _boom_interpret)

    with deriving():
        refused = ans.build("质检预算的贡献利润是多少", [], object())

    assert refused is not None
    assert refused.payload.get("mode") == "refused"
    assert "看板台账私有数据" in refused.answer
    assert calls == {"fetch": 0, "interpret": 0}


@pytest.mark.integration
def test_report_wraps_ask_inside_deriving_context() -> None:
    from iris.analysis._dashboard_gate import is_deriving
    from iris.analysis.service import AnalysisReportService

    seen: dict[str, bool] = {}

    def _ask(*args, **kwargs):
        seen["deriving"] = is_deriving()
        return _dashboard_response()

    service = object.__new__(AnalysisReportService)
    service._qa = type("QA", (), {"ask": staticmethod(_ask)})()
    service._logger = _FakeLogger()

    result = service.build_report("质检查询", mode="llm")
    assert seen["deriving"] is True
    assert result.mode == "refused"


@pytest.mark.integration
def test_handler_returns_nonzero_and_writes_nothing_on_refused(tmp_path, monkeypatch) -> None:
    import iris.analysis as analysis_pkg
    from iris.analysis.service import ReportResponse
    from iris.app.cli._handlers import _content

    class _Service:
        def __init__(self, bundle):
            pass

        def build_report(self, *args, **kwargs):
            return ReportResponse(
                query="q", mode="refused", markdown="不应写入", blocks=[]
            )

    monkeypatch.setattr(analysis_pkg, "AnalysisReportService", _Service)

    target = tmp_path / "report.docx"
    args = type(
        "Args",
        (),
        {
            "query": "质检预算",
            "top_k": 4,
            "mode": "llm",
            "two_stage": False,
            "output_file": str(target),
            "output_format": "docx",
            "pretty": False,
        },
    )()
    code = _content.handle_build_report(args, object(), _FakeLogger())
    assert code == 2
    assert not target.exists()
    assert not target.with_suffix(".md").exists()
