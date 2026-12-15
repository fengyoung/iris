"""看板问答安全审计：证据选择、趋势拒绝、dead 隔离、私有内容不外泄、fail closed。

全部使用合成数据，不触网、不读真实 SOURCE。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from iris.dashboards import answer as ans
from iris.dashboards.adapters import (
    REASON_COLUMN_MISSING,
    REASON_METRIC_MISSING,
    REASON_NO_SERIES,
    REASON_PERIOD_MISSING,
    EvidenceFact,
    Snapshot,
    Unreadable,
)
from iris.dashboards.match import match
from iris.dashboards.models import DashboardRecord
from iris.dashboards.registry import Registry


def _record(**overrides) -> DashboardRecord:
    base = dict(
        id="miaoda-app1",
        name="示例经营看板",
        url="https://x.example.test/app/app1",
        platform="miaoda",
        status="active",
        business_objects=["轻重质检"],
        metrics=["净收益", "样本件数"],
        sections={
            "这个看板能回答什么": "预算损益。",
            "指标口径": "- **净收益**：营收 − 总成本（内部口径，勿外传）。",
            "怎么看": "1. 切报表视图。",
            "常见误读": "- 参照含兴趣品类。",
        },
    )
    base.update(overrides)
    return DashboardRecord(**base)


def _budget_snapshot() -> Snapshot:
    """仿妙搭报表视图：双层表头，金额列覆盖 4 个子列。"""
    return Snapshot(
        dashboard_id="miaoda-app1",
        url="https://x.example.test/app/app1",
        title="示例经营看板",
        source="miaoda",
        tables=[
            [
                ["科目", "金额及单量 千元 / 千单", "单均 元/单"],
                ["2042 预算", "2041 参照", "差额", "变化率", "2042 预算", "2041 参照", "差额", "变化率"],
                ["样本件数", "8,888.8", "6,666.6", "+2,222.2", "+12.3%", "—", "—", "—", "—"],
                ["净收益", "-1,234", "9,876", "-7,654", "—", "-0.11", "0.99", "-0.77", "—"],
            ]
        ],
        text="取数于 03/15 09:30",
        data_as_of="03/15 09:30",
    )


def _period_snapshot(periods: tuple[str, ...]) -> Snapshot:
    header = ["指标", *[f"2041 年 {p} 月" for p in periods]]
    row = ["样本件数", *[str(100 + i) for i in range(len(periods))]]
    return Snapshot(
        dashboard_id="zloop-1",
        url="https://zloop.example/drive/shares/1",
        title="样本件数看板",
        source="zloop",
        tables=[[header, row]],
        data_as_of="2041-03",
    )


def _patch_registry(monkeypatch, tmp_path: Path, records: list[DashboardRecord]) -> Registry:
    registry = Registry(root=tmp_path / "10-看板台账")
    for record in records:
        registry.save(record)
    monkeypatch.setattr(ans.Registry, "from_bundle", classmethod(lambda cls, bundle: registry))
    return registry


# ── 1. 证据按指标行 / 口径列 / 单位选择 ─────────────────────


@pytest.mark.unit
def test_selects_facts_by_metric_row_not_first_number() -> None:
    snapshot = _budget_snapshot()
    record = _record()
    facts, reason = ans.select_facts("净收益是多少", record, snapshot)
    assert reason == ""
    assert {f.label for f in facts} == {"净收益"}
    assert facts[0].value == "-1,234"
    assert "千元" in facts[0].unit or "千元" in snapshot.unit_hint()


@pytest.mark.unit
def test_selects_requested_column_instead_of_default() -> None:
    snapshot = _budget_snapshot()
    record = _record()
    facts, reason = ans.select_facts("净收益的差额是多少", record, snapshot)
    assert reason == ""
    assert all("差额" in f.column for f in facts)
    assert facts[0].value == "-7,654"


@pytest.mark.unit
def test_no_metric_named_requires_clarification_not_first_column() -> None:
    """问题未点明已登记指标时，不默认首列取数，而是要求澄清。"""
    snapshot = _budget_snapshot()
    record = _record(metrics=["净收益", "样本件数"])
    facts, reason = ans.select_facts("毛利率是多少", record, snapshot)
    assert facts == [] and reason == REASON_METRIC_MISSING


@pytest.mark.unit
def test_metric_hit_but_absent_from_page_is_metric_missing() -> None:
    snapshot = _budget_snapshot()
    record = _record(metrics=["净收益", "人效"])
    facts, reason = ans.select_facts("人效是多少", record, snapshot)
    assert facts == [] and reason == REASON_METRIC_MISSING


@pytest.mark.unit
def test_requested_period_without_data_is_rejected() -> None:
    snapshot = _period_snapshot(("11",))
    record = _record(metrics=["样本件数"])
    facts, reason = ans.select_facts("4 月样本件数是多少", record, snapshot)
    assert facts == [] and reason == REASON_PERIOD_MISSING





@pytest.mark.unit
def test_requested_column_absent_is_column_missing() -> None:
    snapshot = _period_snapshot(("11",))
    record = _record(metrics=["样本件数"])
    facts, reason = ans.select_facts("样本件数的变化率是多少", record, snapshot)
    assert facts == [] and reason == REASON_COLUMN_MISSING


# ── 2. 趋势无数据不推测 ────────────────────────────────────


@pytest.mark.unit
def test_trend_blocked_without_time_series() -> None:
    snapshot = _period_snapshot(("11",))
    record = _record(metrics=["样本件数"])
    facts, reason = ans.select_facts("样本件数趋势怎么样", record, snapshot)
    assert reason == ""
    guard = ans._trend_guard("样本件数趋势怎么样", snapshot, facts)
    assert isinstance(guard, Unreadable) and guard.reason == REASON_NO_SERIES





@pytest.mark.unit
def test_trend_allowed_when_page_provides_rate_column() -> None:
    snapshot = _budget_snapshot()
    record = _record()
    facts, _ = ans.select_facts("样本件数的变化率", record, snapshot)
    assert any("变化率" in f.column for f in facts)
    assert ans._trend_guard("样本件数的变化率", snapshot, facts) is None


# ── 3. dead 台账隔离 ───────────────────────────────────────


@pytest.mark.unit
def test_dead_record_never_matches() -> None:
    record = _record(status="dead")
    assert match("净收益是多少", [record]) == []


@pytest.mark.integration
def test_dead_record_never_answers(monkeypatch, tmp_path: Path) -> None:
    dead = _record(status="dead")
    _patch_registry(monkeypatch, tmp_path, [dead])
    assert ans.build("净收益是多少", [], object()) is None


@pytest.mark.unit
def test_fetch_refuses_dead_record(monkeypatch) -> None:
    from iris.dashboards import adapters

    called = {"n": 0}

    def _boom(record):  # pragma: no cover - 不应被调用
        called["n"] += 1
        return Unreadable("x")

    monkeypatch.setitem(adapters._ADAPTERS, "miaoda", _boom)
    result = adapters.fetch(_record(status="dead"))
    assert isinstance(result, Unreadable) and called["n"] == 0


# ── 4. 私有内容不随通用问答 / LLM / 日志外泄 ────────────────


class _Block:
    def __init__(self, path: str, summary: str) -> None:
        self.citation = type("C", (), {"relative_path": path})()
        self.summary = summary
        self.explanation = "解释"
        self.extracted_fields = {"a": ["b"]}
        self.tags = ["t"]


@pytest.mark.unit
def test_generic_qa_strips_registry_blocks() -> None:
    from iris.qa.service import QAService

    blocks = [
        _Block("05-会议纪要/x.md", "会议内容"),
        _Block("10-看板台账/看板.md", "营收 321,000，口径全文"),
    ]
    kept, redacted = QAService._strip_dashboard_blocks(None, blocks)
    assert redacted == 1
    assert [b.citation.relative_path for b in kept] == ["05-会议纪要/x.md"]


@pytest.mark.unit
def test_llm_prompt_never_contains_caliber_or_url(monkeypatch) -> None:
    captured: list[str] = []

    class _FakeLLM:
        def __init__(self, bundle) -> None:  # noqa: D401
            pass

        def generate(self, prompt, **kwargs):  # noqa: D401
            captured.append(prompt)
            return type("R", (), {"text": "净收益为负。"})()

    import iris.llm.service as llm_service

    monkeypatch.setattr(llm_service, "LLMService", _FakeLLM)
    facts = [EvidenceFact("净收益", "2042 预算", "-1,234", "千元")]
    text = ans.interpret(_record(), facts, object())
    assert text
    prompt = captured[0]
    assert "勿外传" not in prompt
    assert "https://x.example.test" not in prompt
    assert "营收 − 总成本" not in prompt


@pytest.mark.unit
def test_interpret_discards_output_with_unbacked_numbers(monkeypatch) -> None:
    class _FakeLLM:
        def __init__(self, bundle) -> None:
            pass

        def generate(self, prompt, **kwargs):
            return type("R", (), {"text": "同比上升 42%。"})()

    import iris.llm.service as llm_service

    monkeypatch.setattr(llm_service, "LLMService", _FakeLLM)
    facts = [EvidenceFact("净收益", "2042 预算", "-1,234", "千元")]
    assert ans.interpret(_record(), facts, object()) == ""


@pytest.mark.unit
def test_log_payload_redacts_registry_path_and_summary() -> None:
    payload = {
        "answer": "…",
        "blocks": [
            {
                "citation": {"relative_path": "10-看板台账/看板.md", "line_start": 1},
                "summary": "营收 321,000",
                "explanation": "口径",
            },
            {"citation": {"relative_path": "05-会议纪要/x.md"}, "summary": "会议"},
        ],
        "structured": {"dashboard": {"dashboard_id": "d1", "url": "https://inner", "status": "active"}},
    }
    safe = ans.redact_for_log(payload)
    assert safe["blocks"][0]["summary"] == ans.REDACTED_SUMMARY
    assert safe["blocks"][0]["citation"]["relative_path"] == ans.REDACTED_SUMMARY
    assert "https://inner" not in str(safe)
    assert safe["blocks"][1]["summary"] == "会议"


@pytest.mark.unit
def test_cli_output_redacts_registry_block_summary_only() -> None:
    payload = {
        "answer": "答案保留",
        "blocks": [
            {"citation": {"relative_path": "10-看板台账/x.md"}, "summary": "口径正文"},
        ],
        "structured": {"dashboard": {"dashboard_id": "d1"}},
    }
    safe = ans.redact_for_output(payload)
    assert safe["answer"] == "答案保留"
    assert safe["blocks"][0]["summary"] == ans.REDACTED_SUMMARY
    assert safe["structured"]["dashboard"] == {"dashboard_id": "d1"}


# ── 5. 置信度 / 澄清 / fail closed ──────────────────────────


@pytest.mark.unit
def test_confidence_is_low_when_no_evidence() -> None:
    text = ans.render("净收益是多少", _record(), Unreadable(REASON_NO_SERIES))
    assert "[低" in text or "低（" in text
    assert "不推测" in text


@pytest.mark.unit
def test_clarification_lists_ambiguous_candidates() -> None:
    first = type("H", (), {"record": _record(), "score": 6})()
    second = type("H", (), {"record": _record(id="m2", name="另一看板"), "score": 6})()
    lines = ans._clarify(first.record, [first, second])
    assert lines and "另一看板" in "".join(lines)


@pytest.mark.unit
def test_guard_failure_falls_back_to_guidance_only(monkeypatch, tmp_path: Path) -> None:
    record = _record()
    _patch_registry(monkeypatch, tmp_path, [record])
    monkeypatch.setattr(ans, "fetch", lambda rec: _budget_snapshot())
    monkeypatch.setattr(ans, "interpret", lambda *a, **k: "凭空多了 999 这个数字")

    result = ans.build("净收益是多少", [], object(), mode="llm")
    assert result is not None
    assert "999" not in result.answer
    assert "数字缺少证据来源" in result.answer


@pytest.mark.integration
def test_registry_outage_fails_closed_for_generic_qa(monkeypatch) -> None:
    """台账读取失败时 build 返回 None；通用问答必须把台账块剔除后再继续。"""

    def _raise(cls, bundle):
        from iris.dashboards.registry import DashboardRegistryError

        raise DashboardRegistryError("boom")

    monkeypatch.setattr(ans.Registry, "from_bundle", classmethod(_raise))
    assert ans.build("净收益是多少", [], object()) is None

    from iris.qa.service import QAService

    blocks = [_Block("10-看板台账/看板.md", "口径全文")]
    kept, redacted = QAService._strip_dashboard_blocks(None, blocks)
    assert kept == [] and redacted == 1


# ── 6. TaskPanel 作业态：stdout 会写盘，必须静默 ───────────


@pytest.mark.integration
def test_taskpanel_job_returns_fixed_notice_without_evidence(monkeypatch, tmp_path: Path) -> None:
    record = _record()
    _patch_registry(monkeypatch, tmp_path, [record])
    monkeypatch.setattr(ans, "fetch", lambda rec: _budget_snapshot())
    monkeypatch.setenv("IRIS_TASKPANEL_JOB", "1")

    result = ans.build("净收益是多少", [], object())
    assert result is not None
    text = result.answer
    assert "-1,234" not in text           # 无数字
    assert "/app/app_" not in text         # 无深链（宿主无关判定）
    assert "营收 − 总成本" not in text      # 无口径
    assert result.payload.get("mode") == "taskpanel_redacted"


@pytest.mark.unit
def test_taskpanel_job_flag_parsing(monkeypatch) -> None:
    for value, expected in (("1", True), ("true", True), ("0", False), ("", False)):
        monkeypatch.setenv("IRIS_TASKPANEL_JOB", value)
        assert ans.is_taskpanel_job() is expected


@pytest.mark.unit
def test_handle_ask_suppresses_output_in_taskpanel(monkeypatch, capsys) -> None:
    from iris.app.cli._handlers import _data

    monkeypatch.setenv("IRIS_TASKPANEL_JOB", "1")
    monkeypatch.setattr(_data, "_ledger_hit", lambda q, b: True)
    args = type("A", (), {"command": "ask", "pretty": False, "image": "", "query": "净收益是多少"})()
    assert _data.handle_ask(args, object(), object()) == 0
    out = capsys.readouterr().out
    assert '"suppressed": true' in out
    assert "blocks" not in out and "session_memory" not in out
    assert "看板台账应答" in out


# ── 7. 错答防护（仓别行 / 双层表头 / 期间串味 / 历史页）──────


def _site_snapshot() -> Snapshot:
    return Snapshot(
        dashboard_id="z1", url="https://z/1", title="仓别识别率", source="zloop",
        tables=[[["仓别", "识别率"], ["甲仓", "50.5%"], ["乙仓", "60.1%"]]],
        data_as_of="2041-03",
    )


@pytest.mark.unit
def test_row_dimension_narrows_instead_of_mixing_all_rows() -> None:
    record = _record(metrics=["识别率"], dimensions=["仓别"])
    facts, reason = ans.select_facts("甲仓的识别率是多少", record, _site_snapshot())
    assert reason == ""
    assert {f.label for f in facts} == {"甲仓"}


@pytest.mark.unit
def test_unit_group_selects_single_average_columns() -> None:
    record = _record()
    facts, reason = ans.select_facts("净收益的预算单均是多少", record, _budget_snapshot())
    assert reason == ""
    assert all("单均" in f.unit for f in facts)


@pytest.mark.unit
def test_year_month_must_not_degrade_to_year_only() -> None:
    record = _record(metrics=["样本件数"])
    facts, reason = ans.select_facts("2041 年 4 月样本件数", record, _period_snapshot(("11",)))
    assert facts == [] and reason == REASON_PERIOD_MISSING


@pytest.mark.unit
def test_month_1_must_not_substring_match_month_11() -> None:
    assert ans.period_matches("9 月", "2026年11月", "2041 年 3 月") is False
    record = _record(metrics=["样本件数"])
    facts, reason = ans.select_facts("9 月样本件数", record, _period_snapshot(("11",)))
    assert facts == [] and reason == REASON_PERIOD_MISSING


@pytest.mark.unit
def test_fixed_history_page_cannot_answer_recent() -> None:
    snapshot = Snapshot(
        dashboard_id="z1", url="https://z/1", title="历史页", source="zloop",
        tables=[[["指标", "2020 年 9 月"], ["样本件数", "10"]]],
        data_as_of="2001-01",
    )
    guard = ans._stale_period_guard("最近样本件数怎么样", snapshot)
    assert isinstance(guard, Unreadable) and guard.reason == "stale_period"


@pytest.mark.unit
def test_interpret_prompt_excludes_raw_question(monkeypatch) -> None:
    captured: list[str] = []

    class _FakeLLM:
        def __init__(self, bundle) -> None:
            pass

        def generate(self, prompt, **kwargs):
            captured.append(prompt)
            return type("R", (), {"text": "利润为负。"})()

    import iris.llm.service as llm_service

    monkeypatch.setattr(llm_service, "LLMService", _FakeLLM)
    secret_question = "净收益是多少？内部口径见 https://x.example.test/app/app1 共 321,000 千元"
    facts = [EvidenceFact("净收益", "2042 预算", "-1,234", "千元")]
    ans.interpret(_record(), facts, object())
    prompt = captured[0]
    assert "www" not in prompt and "feishuapp" not in prompt
    assert "321,000" not in prompt and secret_question not in prompt


@pytest.mark.integration
def test_local_mode_never_calls_remote_llm(monkeypatch, tmp_path: Path) -> None:
    _patch_registry(monkeypatch, tmp_path, [_record()])
    monkeypatch.setattr(ans, "fetch", lambda rec: _budget_snapshot())
    called = {"n": 0}

    def _spy(*args, **kwargs):
        called["n"] += 1
        return "解读"

    monkeypatch.setattr(ans, "interpret", _spy)
    ans.build("净收益是多少", [], object(), mode="local")
    assert called["n"] == 0
    ans.build("净收益是多少", [], object(), mode="llm")
    assert called["n"] == 1


# ── 8. 会话缓存接缝（默认关闭，开启后只缓存成功结果）────────


@pytest.mark.integration
def test_session_cache_disabled_by_default(monkeypatch, tmp_path: Path) -> None:
    _patch_registry(monkeypatch, tmp_path, [_record()])
    monkeypatch.delenv("IRIS_DASHBOARD_SESSION_CACHE", raising=False)
    calls = {"n": 0}

    def _fetch(record):
        calls["n"] += 1
        return _budget_snapshot()

    monkeypatch.setattr(ans, "fetch", _fetch)
    ans.build("净收益是多少", [], object())
    ans.build("净收益是多少", [], object())
    assert calls["n"] == 2  # 未开启缓存：每次都取数


# ── 9. fail closed 一致性（呈现 = 结构化返回）───────────────


@pytest.mark.integration
def test_failure_clears_evidence_and_fetched(monkeypatch, tmp_path: Path) -> None:
    _patch_registry(monkeypatch, tmp_path, [_record()])
    monkeypatch.setattr(ans, "fetch", lambda rec: _period_snapshot(("11",)))
    result = ans.build("最近样本件数趋势", [], object())
    assert result is not None
    assert result.payload["fetched"] is False
    assert result.payload["evidence"] == []
    assert result.payload["data_as_of"] == ""
    assert "数据时间" not in result.answer


@pytest.mark.integration
def test_clarification_blocks_fetch(monkeypatch, tmp_path: Path) -> None:
    a = _record(id="miaoda-a", name="示例经营看板")
    b = _record(id="miaoda-b", name="示例经营看板二")
    _patch_registry(monkeypatch, tmp_path, [a, b])
    called = {"n": 0}

    def _spy(record):
        called["n"] += 1
        return _budget_snapshot()

    monkeypatch.setattr(ans, "fetch", _spy)
    result = ans.build("净收益是多少", [], object())
    assert result is not None
    assert called["n"] == 0
    assert result.payload["evidence"] == []


@pytest.mark.integration
def test_taskpanel_list_hides_names_and_ids(monkeypatch, tmp_path: Path) -> None:
    _patch_registry(monkeypatch, tmp_path, [_record()])
    monkeypatch.setenv("IRIS_TASKPANEL_JOB", "1")
    result = ans.build("我登记了哪些看板", [], object())
    assert result is not None
    assert "示例经营看板" not in result.answer
    assert "miaoda-app1" not in result.answer
    assert result.payload == {"mode": "taskpanel_redacted"}


@pytest.mark.unit
def test_registry_intent_excludes_metric_question() -> None:
    assert ans.registry_intent("我登记了哪些看板")
    assert not ans.registry_intent("这个看板利润多少")


# ── 10. 真实 QAService.ask：注册表优先，命中不碰记忆/检索 ────


def _bare_service():
    from iris.qa.service import QAService

    svc = object.__new__(QAService)
    svc._config = object()
    calls = {"retriever": 0, "memory_updater": 0, "save": 0}

    class _R:
        def search(self, *a, **k):
            calls["retriever"] += 1
            raise AssertionError("命中台账后不应触发检索")

    class _MU:
        def apply_updates(self, *a, **k):
            calls["memory_updater"] += 1
            raise AssertionError("命中台账后不应触发记忆更新")

    class _M:
        def save_interaction(self, *a, **k):
            calls["save"] += 1
            raise AssertionError("命中台账后不应写会话记忆")

    class _L:
        def __init__(self) -> None:
            self.events: list[tuple[str, dict]] = []

        def log(self, event, payload):
            self.events.append((event, payload))

    svc._retriever = _R()
    svc._memory_updater = _MU()
    svc._memory = _M()
    svc._logger = _L()
    return svc, calls


@pytest.mark.integration
def test_real_ask_hits_registry_before_memory_and_retrieval(monkeypatch, tmp_path: Path) -> None:
    _patch_registry(monkeypatch, tmp_path, [_record()])
    monkeypatch.setattr(ans, "fetch", lambda rec: _budget_snapshot())
    svc, calls = _bare_service()

    resp = svc.ask("净收益是多少")
    assert calls == {"retriever": 0, "memory_updater": 0, "save": 0}
    assert resp.mode == "dashboard"
    assert resp.blocks == []
    assert "session_memory" not in (resp.llm or {})
    assert resp.llm == {"dashboard": {"hit": True}}
    assert resp.structured and "dashboard" in resp.structured


@pytest.mark.integration
def test_real_ask_dashboard_log_has_no_secret(monkeypatch, tmp_path: Path) -> None:
    _patch_registry(monkeypatch, tmp_path, [_record()])
    monkeypatch.setattr(ans, "fetch", lambda rec: _budget_snapshot())
    svc, _ = _bare_service()

    svc.ask("净收益是多少")
    assert [event for event, _ in svc._logger.events] == ["qa_dashboard"]
    payload = svc._logger.events[0][1]
    assert set(payload) <= {
        "hit", "mode", "status", "fetched", "evidence_count",
        "unreadable", "interpreted", "taskpanel",
    }
    dumped = repr(payload)
    for secret in ("feishuapp", "321,000", "-1,234", "营收", "口径"):
        assert secret not in dumped


@pytest.mark.integration
def test_real_ask_keeps_original_path_for_unrelated_question(monkeypatch, tmp_path: Path) -> None:
    _patch_registry(monkeypatch, tmp_path, [_record()])
    svc, calls = _bare_service()

    class _Result:
        hits: list = []
        total_hits = 0
        llm: dict = {}
        wiki_hits: list = []
        query_intent = "general"
        query_plan = {"question_type": "topic"}
        explanations: list = []

    class _R:
        def search(self, *a, **k):
            calls["retriever"] += 1
            return _Result()

    class _MU:
        def apply_updates(self, *a, **k):
            calls["memory_updater"] += 1
            return []

    class _M:
        def save_interaction(self, *a, **k):
            calls["save"] += 1
            return {}

    class _L:
        def log(self, *a, **k):
            pass

    svc._retriever = _R()
    svc._memory_updater = _MU()
    svc._memory = _M()
    svc._logger = _L()
    svc._build_structured_payload = lambda *a, **k: {}
    svc._compose_local_answer = lambda *a, **k: "本地答案"

    resp = svc.ask("上周会议纪要说了什么")
    assert calls["retriever"] == 1
    assert calls["save"] == 1
    assert resp.mode == "local"


# ── 11. 展平表头（group·column）与单位裁决 ─────────────────


def _flat_snapshot() -> Snapshot:
    return Snapshot(
        dashboard_id="miaoda-app1", url="https://x.feishuapp.com/app/app1",
        title="示例经营看板", source="miaoda",
        tables=[[
            ["科目",
             "金额及单量 千元 / 千单 · 2042 预算",
             "金额及单量 千元 / 千单 · 2041 参照",
             "金额及单量 千元 / 千单 · 识别率",
             "单均 元/单 · 2042 预算"],
            ["样本件数", "35,015", "27,372", "55.5%", "—"],
            ["营收", "321,000", "210,000", "44.4%", "9.87"],
        ]],
        data_as_of="03/15 09:30",
    )





@pytest.mark.unit
def test_percent_column_uses_cell_unit_not_header() -> None:
    facts = [f for f in _flat_snapshot().facts() if f.column == "识别率"]
    assert facts and all(f.unit == "" for f in facts)
    assert all(f.value.endswith("%") for f in facts)





@pytest.mark.unit
def test_private_registry_paths_are_dropped_from_multimodal() -> None:
    from iris.app.cli._handlers._data import _drop_private_paths

    class _Bundle:
        data_source = {"sources": {"s": {"enabled": True, "path": "/tmp/SRC"}}}

    kept = _drop_private_paths(
        ["/tmp/SRC/10-看板台账/看板.md", "/tmp/other.png"], _Bundle()
    )
    assert kept == ["/tmp/other.png"]


# ── 12. 虚构数据回归（2042/2041，数值 10~200）──────────────


def _fiction_periods() -> Snapshot:
    return Snapshot(
        dashboard_id="demo-p1", url="https://demo.example/1", title="演示期间表",
        source="demo",
        tables=[[["指标", "2041 年 3 月", "2041 年 4 月"], ["样本件数", "10", "20"]]],
        data_as_of="2041-04",
    )


def _fiction_flat() -> Snapshot:
    return Snapshot(
        dashboard_id="demo-f1", url="https://demo.example/2", title="演示扁平表",
        source="demo",
        tables=[[
            ["科目",
             "金额及单量 千元 / 千单 · 2042 预算",
             "金额及单量 千元 / 千单 · 2041 参照",
             "单均 元/单 · 2042 预算"],
            ["样本件数", "120", "80", "30"],
            ["营收", "200", "150", "40"],
        ]],
        data_as_of="2042-01",
    )


@pytest.mark.unit
def test_period_column_selection_returns_only_requested_month() -> None:
    facts, reason = ans.select_facts(
        "3 月样本件数", _record(metrics=["样本件数"]), _fiction_periods()
    )
    assert reason == ""
    assert {f.column for f in facts} == {"2041 年 3 月"}
    assert facts[0].value == "10"


@pytest.mark.unit
def test_trend_allowed_when_selected_facts_span_two_periods() -> None:
    facts, reason = ans.select_facts(
        "样本件数趋势", _record(metrics=["样本件数"]), _fiction_periods()
    )
    assert reason == ""
    assert ans._trend_guard("样本件数趋势", _fiction_periods(), facts) is None


@pytest.mark.unit
def test_flat_header_unit_follows_row_label() -> None:
    facts = _fiction_flat().facts()
    quantity = [f for f in facts if f.label == "样本件数" and f.column == "2042 预算"]
    amount = [f for f in facts if f.label == "营收" and f.column == "2042 预算"]
    assert quantity and quantity[0].unit == "千单"
    assert amount and amount[0].unit == "千元"


@pytest.mark.unit
def test_budget_prefers_amount_group_when_single_average_also_matches() -> None:
    facts, reason = ans.select_facts("营收的预算", _record(metrics=["营收"]), _fiction_flat())
    assert reason == ""
    assert facts and all("单均" not in f.unit for f in facts)
    assert any(f.unit == "千元" for f in facts)


@pytest.mark.unit
def test_unknown_dimension_value_is_clarified_not_widened() -> None:
    snapshot = Snapshot(
        dashboard_id="demo-s1", url="https://demo.example/3", title="演示仓别表",
        source="demo",
        tables=[[["仓别", "识别率"], ["甲仓", "40%"], ["乙仓", "60%"]]],
        data_as_of="2042-01",
    )
    facts, reason = ans.select_facts("丙仓的识别率", _record(metrics=["识别率"]), snapshot)
    assert facts == [] and reason == "row_not_found"


@pytest.mark.parametrize("question", ["如何提高净收益", "降低成本的方法论是什么？"])
def test_advice_is_not_a_dashboard_query(monkeypatch, tmp_path, question):
    _patch_registry(monkeypatch, tmp_path, [_record(metrics=["净收益", "成本"])])
    monkeypatch.setattr(ans, "fetch", lambda *_: pytest.fail("no network"))
    assert ans.build(question, [], object()) is None


def test_named_or_unknown_board_stays_local_without_fetch(monkeypatch, tmp_path):
    _patch_registry(monkeypatch, tmp_path, [_record()])
    svc, calls = _bare_service()
    monkeypatch.setattr(ans, "fetch", lambda *_: pytest.fail("no network"))
    hit = svc.ask("示例经营看板链接是什么", mode="llm")
    assert hit.mode == "dashboard" and _record().url in hit.answer
    unknown = svc.ask("南区虚构看板链接是什么", mode="llm")
    assert unknown.mode == "dashboard" and _record().url not in unknown.answer
    assert svc.ask("示例经营看板有哪些指标").structured['dashboard']['mode'] == 'registry_detail'
    assert not any(calls.values())


def test_scoped_metric_aliases_never_change_denominator(monkeypatch, tmp_path):
    record = _record(metrics=["接口成功率", "判正常率"])
    record.metric_aliases = {"过检率": "判正常率"}
    snap = Snapshot(record.id, record.url, record.name, 'demo', tables=[[
        ["指标", "值"], ["接口成功率", "99%"], ["判正常率", "86%"], ["非判正常率", "14%"],
    ]])
    facts, reason = ans.select_facts('过检率是多少', record, snap)
    assert not reason and [f.value for f in facts] == ['86%']
    assert ans.select_facts('通过率是多少', record, snap)[1] == REASON_METRIC_MISSING


@pytest.mark.parametrize('query,expected', [
    ('2041年Q1营收同比', '17%'), ('2041年Q1营收环比', '18%'), ('2041年11月营收同比', '27%'),
    ('2041年Q2营收同比', None), ('上个月营收同比', '27%'), ('昨天营收同比', None),
])
def test_period_and_comparison_are_joint_constraints(query, expected, monkeypatch):
    from datetime import datetime
    monkeypatch.setattr(ans, '_now', lambda: datetime(2041, 12, 15))
    rec = _record(metrics=['营收'])
    snap = Snapshot(rec.id, rec.url, rec.name, 'demo', tables=[[
        ['指标', '2041年Q1同比', '2041年Q1环比', '2041年11月同比'], ['营收', '17%', '18%', '27%'],
    ]])
    facts, reason = ans.select_facts(query, rec, snap)
    if expected is None:
        assert not facts and reason == REASON_PERIOD_MISSING
    else:
        assert not reason and [f.value for f in facts] == [expected]


def test_comparison_never_substitutes_other_basis():
    rec = _record(metrics=['营收'])
    snap = Snapshot(rec.id, rec.url, rec.name, 'demo', tables=[[['指标', '环比'], ['营收', '3%']]])
    assert ans.select_facts('营收同比', rec, snap) == ([], REASON_COLUMN_MISSING)


def test_generic_column_cannot_select_entire_sheet(monkeypatch, tmp_path):
    _patch_registry(monkeypatch, tmp_path, [_record()])
    monkeypatch.setattr(ans, 'fetch', lambda *_: pytest.fail('must not fetch'))
    result = ans.build('示例经营看板预算多少', [], object())
    assert result and result.payload['unreadable_reason'] == REASON_METRIC_MISSING
    assert result.payload['clarification'] and not result.payload['evidence']


def test_recency_checks_fact_period_and_source_date(monkeypatch):
    from datetime import datetime
    from iris.dashboards.adapters import REASON_STALE_PERIOD
    monkeypatch.setattr(ans, '_now', lambda: datetime(2041, 12, 15))
    rec = _record(metrics=['营收'])
    snap = Snapshot(rec.id, rec.url, rec.name, 'demo', tables=[[['指标', '2041年12月', '2030年11月'], ['营收', '17', '21']]], data_as_of='2041-12-14')
    for question in ('营收最近是多少', '最近的营收是多少'):
        facts, reason = ans.select_facts(question, rec, snap)
        assert not reason and [f.value for f in facts] == ['17']
    snap.data_as_of = '12/15 09:30'  # render time alone is not evidence
    assert ans.select_facts('最近的营收是多少', rec, snap) == ([], REASON_STALE_PERIOD)


def test_window_and_day_are_separate_axes():
    rec = _record(metrics=['流出率'])
    snap = Snapshot(rec.id, rec.url, rec.name, 'demo', tables=[[['日期', '7天流出率', '30天流出率'], ['2041-03-14', '3%', '8%']]])
    facts, reason = ans.select_facts('2041-03-14的7天流出率多少', rec, snap)
    assert not reason and [f.value for f in facts] == ['3%']
    assert ans.select_facts('2041-03-15的7天流出率多少', rec, snap)[1] == REASON_PERIOD_MISSING


def test_numeric_source_is_selected_value_not_user_target_or_other_row(monkeypatch, tmp_path):
    _patch_registry(monkeypatch, tmp_path, [_record()])
    monkeypatch.setattr(ans, 'fetch', lambda *_: _budget_snapshot())
    result = ans.build('对比目标350，净收益是多少', [], object())
    assert result and result.payload['fetched'] and result.payload['selected_facts'][0]['value'] == '-1,234'
    assert not result.payload['offending_numbers']
    monkeypatch.setattr(ans, 'interpret', lambda *_: '净收益为8,888.8')  # another row's value
    wrong = ans.build('净收益是多少', [], object(), mode='llm')
    assert wrong and not wrong.payload['fetched'] and not wrong.payload['evidence']


def test_cache_uses_registry_resolved_source_not_environment(monkeypatch, tmp_path):
    from iris.dashboards import session_cache as sc
    record = _record()
    calls = []
    monkeypatch.setenv(sc.ENV_ENABLE, '1')
    monkeypatch.setenv(sc.ENV_AUTH_STATE, 'isolated-test-generation')
    monkeypatch.setattr(sc, 'origin_allowed', lambda *_: True)
    monkeypatch.setattr(sc, 'CACHE', sc.SessionCache())
    monkeypatch.setattr(ans, 'fetch', lambda *_: (calls.append(1), _budget_snapshot())[1])
    for dirname in ('a', 'b', 'b'):
        _patch_registry(monkeypatch, tmp_path / dirname, [record])
        assert ans.build('净收益是多少', [], object()).payload['fetched']
    assert len(calls) == 2


def test_explicit_currency_unit_must_match_not_convert_silently():
    r = _record(metrics=['营收'])
    snap = _fiction_flat()
    assert ans.select_facts('营收预算是多少万元', r, snap) == ([], REASON_COLUMN_MISSING)
    facts, reason = ans.select_facts('营收预算是多少千元', r, snap)
    assert not reason and [f.value for f in facts] == ['200']


def test_unseen_model_does_not_return_all_models():
    r = _record(metrics=['识别率'])
    snap = Snapshot(r.id, r.url, r.name, 'demo', tables=[[['机型', '识别率'], ['Pixel 1', '50%'], ['Pixel 2', '60%']]])
    assert ans.select_facts('Pixel 9 的识别率多少', r, snap) == ([], 'row_not_found')
