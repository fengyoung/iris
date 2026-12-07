"""看板台账「用途归纳 / 别名建议」测试：隐私红线、opt-in、降级与标记。

全部使用合成数据，不访问网络、不调用真实模型、不含任何业务数据。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from iris.dashboards.models import DashboardRecord
from iris.dashboards.suggestions import (
    ENV_LLM_OPT_IN,
    INFERRED_MARK,
    SuggestionPrivacyError,
    SuggestOptions,
    answer_notes,
    apply,
    assert_payload_safe,
    build_payload,
    build_rule,
    merge_rule,
    preview_block,
    redact_token,
    rule_aliases,
    suggest,
)

SYNTHETIC_NAME = "示例年度额度看板 · 示例条线"
SYNTHETIC_METRICS = ["示例率", "示例单量"]
#: 故意混入金额与链接，验证它们不会出现在外发负载里
SYNTHETIC_SECTION = "内部口径：示例金额 1,234.5 万元；来源 https://example.internal/app/x"


def _record(**overrides) -> DashboardRecord:
    base = dict(
        id="demo-app1",
        name=SYNTHETIC_NAME,
        url="https://example.internal/app/x",
        platform="other",
        business_objects=["示例条线"],
        metrics=list(SYNTHETIC_METRICS),
        dimensions=["期间-月"],
        sections={
            "这个看板能回答什么": "",
            "指标口径": SYNTHETIC_SECTION,
            "怎么看": "1. 按月份筛选",
            "常见误读": "- 口径示例",
        },
    )
    base.update(overrides)
    return DashboardRecord(**base)


class _FakeLLM:
    def __init__(self, payload: dict | None = None, error: Exception | None = None):
        self.payload = payload or {"purpose": "示例用途", "aliases": ["示例别名"]}
        self.error = error
        self.calls: list[tuple[str, dict]] = []

    def generate(self, prompt: str, **kwargs):
        self.calls.append((prompt, kwargs))
        if self.error is not None:
            raise self.error
        return SimpleNamespace(text=json.dumps(self.payload, ensure_ascii=False))


def _bundle(rules: list[dict] | None = None) -> SimpleNamespace:
    return SimpleNamespace(llm={"routing": {"rules": rules or []}})


# ── 默认：纯规则、不联网 ────────────────────────────────────────


@pytest.mark.unit
def test_default_is_rules_only_without_touching_model(monkeypatch) -> None:
    monkeypatch.setenv(ENV_LLM_OPT_IN, "1")
    llm = _FakeLLM()
    result = suggest(_record(), bundle=_bundle(), llm=llm)
    assert result.used_llm is False
    assert {item.source for item in result.items} == {"rule"}
    assert llm.calls == []


@pytest.mark.unit
def test_llm_requires_env_opt_in_even_if_caller_asks(monkeypatch) -> None:
    monkeypatch.delenv(ENV_LLM_OPT_IN, raising=False)
    llm = _FakeLLM()
    result = suggest(
        _record(), options=SuggestOptions(use_llm=True), bundle=_bundle(), llm=llm
    )
    assert result.used_llm is False
    assert "opt-in" in result.fallback_reason
    assert llm.calls == []


# ── 隐私：负载最小化 ────────────────────────────────────────────


@pytest.mark.unit
def test_payload_contains_no_link_amount_or_raw_text() -> None:
    payload = build_payload(_record())
    blob = json.dumps(payload, ensure_ascii=False)
    assert "http" not in blob.lower()
    assert "万元" not in blob and "1,234" not in blob
    assert "内部口径" not in blob  # 正文原文不外发
    assert set(payload) == {"metrics", "dimensions", "objects"}


@pytest.mark.unit
def test_redact_token_strips_sensitive_fragments() -> None:
    assert redact_token("https://x.internal/a") == ""
    assert redact_token("1,234 万元") == ""
    assert redact_token("a@b.com") == ""
    assert redact_token("示例率 ") == "示例率"


@pytest.mark.unit
def test_privacy_guard_rejects_unsafe_text() -> None:
    with pytest.raises(SuggestionPrivacyError):
        assert_payload_safe("见 https://example.internal/app")
    with pytest.raises(SuggestionPrivacyError):
        assert_payload_safe("金额 12 万元")
    with pytest.raises(SuggestionPrivacyError):
        assert_payload_safe("占比 12.3%")
    assert_payload_safe("示例率、示例单量")


@pytest.mark.unit
def test_prompt_has_no_raw_section_text_and_no_cache(monkeypatch) -> None:
    monkeypatch.setenv(ENV_LLM_OPT_IN, "1")
    llm = _FakeLLM()
    result = suggest(
        _record(), options=SuggestOptions(use_llm=True), bundle=_bundle(), llm=llm
    )
    assert result.used_llm is True
    prompt, kwargs = llm.calls[0]
    assert "内部口径" not in prompt
    assert "1,234" not in prompt and "万元" not in prompt
    assert "http" not in prompt.lower()
    assert kwargs["use_cache"] is False
    assert kwargs["temperature"] != 0


@pytest.mark.unit
def test_route_context_reuses_standard_rule_when_custom_absent() -> None:
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setenv(ENV_LLM_OPT_IN, "1")
    try:
        llm = _FakeLLM()
        suggest(_record(), options=SuggestOptions(use_llm=True), bundle=_bundle(), llm=llm)
        assert llm.calls[0][1]["route_context"]["task_type"] == "qa"

        llm2 = _FakeLLM()
        rules = [build_rule()]
        suggest(
            _record(), options=SuggestOptions(use_llm=True), bundle=_bundle(rules), llm=llm2
        )
        assert llm2.calls[0][1]["route_context"]["task_type"] == "dashboard_suggest"
    finally:
        monkeypatch.undo()


# ── 降级 ────────────────────────────────────────────────────────


@pytest.mark.unit
def test_model_failure_falls_back_to_rules(monkeypatch) -> None:
    monkeypatch.setenv(ENV_LLM_OPT_IN, "1")
    result = suggest(
        _record(),
        options=SuggestOptions(use_llm=True),
        bundle=_bundle(),
        llm=_FakeLLM(error=RuntimeError("boom")),
    )
    assert result.used_llm is False
    assert "已降级" in result.fallback_reason
    assert any(item.source == "rule" for item in result.items)


@pytest.mark.unit
def test_missing_bundle_falls_back_to_rules_without_crashing(monkeypatch) -> None:
    monkeypatch.setenv(ENV_LLM_OPT_IN, "1")
    monkeypatch.setattr(
        "iris.dashboards.suggestions._resolve_bundle",
        lambda _b: (_ for _ in ()).throw(RuntimeError("no config")),
    )
    result = suggest(_record(), options=SuggestOptions(use_llm=True), bundle=None)
    assert result.used_llm is False
    assert "配置不可用" in result.fallback_reason
    assert result.items


@pytest.mark.unit
def test_bundle_is_resolved_lazily_only_when_opted_in(monkeypatch) -> None:
    monkeypatch.delenv(ENV_LLM_OPT_IN, raising=False)
    called: list[object] = []
    monkeypatch.setattr(
        "iris.dashboards.suggestions._resolve_bundle",
        lambda bundle: called.append(bundle),
    )
    suggest(_record(), bundle=None)
    assert called == []  # 纯规则模式不读配置


# ── 规则质量与标记 ──────────────────────────────────────────────


@pytest.mark.unit
def test_rule_aliases_derive_from_name_structure() -> None:
    aliases = rule_aliases(_record())
    assert "示例年度额度看板示例条线" in aliases
    assert "示例年度额度" in aliases  # 去掉「看板」后缀
    assert SYNTHETIC_NAME not in aliases


@pytest.mark.unit
def test_apply_writes_marker_and_review_needed_without_confirming() -> None:
    record = _record()
    result = suggest(record, bundle=_bundle())
    apply(record, result)
    purpose = record.sections["这个看板能回答什么"]
    assert purpose.startswith(INFERRED_MARK)
    assert "未经确认" in purpose
    assert "purpose" in record.review_needed
    assert record.status == "draft"  # 未被当作事实
    assert record.aliases


@pytest.mark.unit
def test_apply_keeps_user_written_section() -> None:
    record = _record(sections={"这个看板能回答什么": "用户手写内容"})
    apply(record, suggest(record, bundle=_bundle()))
    assert record.sections["这个看板能回答什么"] == "用户手写内容"


@pytest.mark.unit
def test_answer_notes_warn_only_when_pending() -> None:
    record = _record()
    assert answer_notes(record) == []
    apply(record, suggest(record, bundle=_bundle()))
    notes = answer_notes(record)
    assert notes and "未经确认" in notes[0] and "不要当作事实" in notes[0]


@pytest.mark.unit
def test_preview_block_marks_source_and_confirmation() -> None:
    record = _record()
    text = preview_block(record, suggest(record, bundle=_bundle()))
    assert "均未经确认" in text
    assert "rule / low" in text


# ── 配置规则：幂等 ──────────────────────────────────────────────


@pytest.mark.unit
def test_merge_rule_is_idempotent_and_does_not_duplicate() -> None:
    rules: list[dict] = [{"name": "qa_rule", "match": {"task_type": "qa"}}]
    assert merge_rule(rules) is True
    assert merge_rule(rules) is False
    assert sum(1 for r in rules if r["name"] == "dashboard_suggest") == 1
