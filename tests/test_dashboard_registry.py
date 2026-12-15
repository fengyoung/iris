"""看板台账核心逻辑测试（无网络、无浏览器）。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from iris.dashboards.adapters import Snapshot, Unreadable
from iris.dashboards import answer as ans
from iris.dashboards.answer import (
    allowed_numbers,
    guard_numbers,
    is_dashboard_path,
    needs_data,
    render,
)
from iris.dashboards.match import match, score_record
from iris.dashboards.models import (
    SECTIONS,
    STATUS_ACTIVE,
    STATUS_DEAD,
    DashboardRecord,
    make_fingerprint,
    make_id,
    normalize_url,
    parse_frontmatter_block,
    sanitize_filename,
)
from iris.dashboards.registry import DashboardNotFoundError, Registry


def _record(**overrides) -> DashboardRecord:
    base = dict(
        id="miaoda-app1",
        name="2042 年经营预算 · 演示业务",
        url="https://x.example.test/app/app1",
        platform="miaoda",
        business_objects=["演示业务"],
        metrics=["贡献利润", "质检单量"],
        dimensions=["期间-全年"],
        sections={
            "这个看板能回答什么": "预算损益。",
            "指标口径": "- **贡献利润**：收入 − 总成本。",
            "怎么看": "1. 切报表视图。",
            "常见误读": "- 参照含兴趣品类。",
        },
    )
    base.update(overrides)
    return DashboardRecord(**base)


# ── models ─────────────────────────────────────────────────────


@pytest.mark.unit
def test_record_roundtrip_keeps_flat_fields_and_sections() -> None:
    record = _record(aliases=["质检预算看板"])
    record.fingerprint = make_fingerprint(record.name, record.metrics, record.business_objects)
    text = record.render()

    assert "access_adapter:" in text
    assert "  - 贡献利润" in text
    back = DashboardRecord.from_text(text)
    assert back.id == record.id
    assert back.metrics == ["贡献利润", "质检单量"]
    assert back.aliases == ["质检预算看板"]
    assert back.sections["指标口径"].startswith("- **贡献利润**")
    assert back.validate() == []


@pytest.mark.unit
def test_parse_frontmatter_block_handles_quotes_and_inline_lists() -> None:
    fields, body = parse_frontmatter_block(
        '---\nname: "带: 冒号"\nmetrics: [a, b]\n---\n\n# 标题\n'
    )
    assert fields["name"] == "带: 冒号"
    assert fields["metrics"] == ["a", "b"]
    assert body.startswith("# 标题")


@pytest.mark.unit
def test_validate_rejects_bad_id_and_url() -> None:
    problems = _record(id="Bad ID", url="http://insecure").validate()
    assert any("id" in item for item in problems)
    assert any("https" in item for item in problems)


@pytest.mark.unit
def test_filename_and_id_normalization() -> None:
    assert sanitize_filename("2042 年经营预算 · 演示业务") == "2042-年经营预算-演示业务"
    assert sanitize_filename("a/b:c?d") == "a-bcd"
    assert make_id("miaoda", "app1") == "miaoda-app1"
    assert normalize_url("https://X.com/a?utm_source=1&keep=2#frag") == "https://x.com/a?keep=2"


# ── registry ───────────────────────────────────────────────────


@pytest.mark.integration
def test_registry_save_resolve_and_conflict(tmp_path: Path) -> None:
    registry = Registry(root=tmp_path / "10-看板台账")
    first = registry.save(_record())
    assert first.name == "2042-年经营预算-演示业务.md"

    second = registry.save(_record(id="miaoda-app2"))
    assert second.stem.endswith("-2")

    assert registry.resolve("miaoda-app1").id == "miaoda-app1"
    assert registry.resolve("2042-年经营预算-演示业务").id == "miaoda-app1"
    with pytest.raises(DashboardNotFoundError):
        registry.resolve("演示业务")  # 同名台账：模糊命中多个必须报歧义
    with pytest.raises(DashboardNotFoundError):
        registry.resolve("不存在的看板")


@pytest.mark.integration
def test_registry_dedup_by_url_and_fingerprint(tmp_path: Path) -> None:
    registry = Registry(root=tmp_path / "10-看板台账")
    record = _record()
    record.fingerprint = make_fingerprint(
        record.name, record.metrics, record.business_objects
    )
    registry.save(record)

    found = registry.find_by_url("https://x.example.test/app/app1?from=share")
    assert found is not None and found.id == record.id

    same = registry.find_by_fingerprint(
        record.name, list(reversed(record.metrics)), record.business_objects
    )
    assert same is not None and same.id == record.id

    registry.archive(record.id)
    assert registry.resolve(record.id).status == STATUS_DEAD


@pytest.mark.integration
def test_registry_merge_keeps_handwritten_body(tmp_path: Path) -> None:
    from iris.app.cli._handlers._dashboards import _merge_prefill

    existing = _record(sections={"指标口径": "手写口径", "怎么看": "", "常见误读": ""})
    fresh = _record(sections={"指标口径": "抓到的口径", "怎么看": "抓到的看法", "常见误读": ""})
    merged = _merge_prefill(existing, fresh)
    assert merged.sections["指标口径"] == "手写口径"
    assert merged.sections["怎么看"] == "抓到的看法"


# ── match ──────────────────────────────────────────────────────


@pytest.mark.unit
def test_match_scores_metric_and_rejects_unrelated() -> None:
    record = _record(status=STATUS_ACTIVE)
    hit = score_record("2042年演示业务的贡献利润是多少", record)
    assert hit.score >= 5
    assert any(reason.startswith("指标:贡献利润") for reason in hit.reasons)

    assert match("上周会议纪要说了什么", [record]) == []


@pytest.mark.unit
def test_match_prefers_primary_metric_board() -> None:
    plain = _record(id="miaoda-a", name="质检总量看板", metrics=["贡献利润"])
    primary = _record(
        id="miaoda-b",
        name="利润看板",
        metrics=["贡献利润"],
        primary_metrics=["贡献利润"],
    )
    hits = match("贡献利润是多少", [plain, primary])
    assert hits[0].record.id == "miaoda-b"


# ── answer ─────────────────────────────────────────────────────


@pytest.mark.unit
def test_dashboard_path_and_needs_data() -> None:
    assert is_dashboard_path("10-看板台账/某看板.md")
    assert not is_dashboard_path("05-会议纪要/某会议.md")
    assert needs_data("贡献利润是多少")
    assert not needs_data("这个看板怎么用")


@pytest.mark.unit
def test_guard_numbers_flags_unbacked_values() -> None:
    allowed = allowed_numbers(_record(status=STATUS_ACTIVE), None)
    assert guard_numbers("贡献利润为 999", allowed) == ["999"]
    assert guard_numbers("2042 年经营预算", allowed) == []


@pytest.mark.unit
def test_render_with_snapshot_lists_focused_metric() -> None:
    record = _record(status=STATUS_ACTIVE)
    snapshot = Snapshot(
        dashboard_id=record.id,
        url=record.url,
        title=record.name,
        source="miaoda",
        tables=[
            [
                ["科目", "金额"],
                ["质检单量", "11,222"],
                ["贡献利润", "-12,345"],
            ]
        ],
        data_as_of="12/07 11:45",
    )
    facts, reason = ans.select_facts("贡献利润是多少", record, snapshot)
    assert reason == ""
    text = render("贡献利润是多少", record, snapshot, facts=facts)
    assert "贡献利润" in text and "-12,345" in text
    assert "11,222" not in text  # 未被选中的指标不进入证据
    assert "数据时间：12/07 11:45" in text
    assert "【引用】" in text and record.url in text


@pytest.mark.unit
def test_render_without_data_has_no_unbacked_numbers() -> None:
    record = _record()
    text = render("贡献利润是多少", record, Unreadable("login_required"))
    allowed = allowed_numbers(record, None)
    assert guard_numbers(text, allowed) == []
    assert "未取到可用证据" in text
    assert "【台账状态】draft" in text


# ── diff 审查 ──────────────────────────────────────────────────


@pytest.mark.unit
def test_review_prefill_non_interactive_accepts_all(monkeypatch) -> None:
    from iris.app.cli._handlers import _dashboards

    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)
    record = _record()
    prefill = type("P", (), {"record": record})()

    changes = _dashboards._review_prefill(prefill, assume_yes=False)
    assert changes and changes[0].startswith("auto")
    assert record.metrics == ["贡献利润", "质检单量"]


@pytest.mark.unit
def test_review_prefill_interactive_overrides_metrics(monkeypatch) -> None:
    from iris.app.cli._handlers import _dashboards

    monkeypatch.setattr(_dashboards, "_is_tty", lambda: True)
    answers = iter(["", "", "贡献利润,营收", ""])
    monkeypatch.setattr(_dashboards, "_ask", lambda prompt, default="": next(answers))
    record = _record()
    prefill = type("P", (), {"record": record})()

    changes = _dashboards._review_prefill(prefill, assume_yes=False)
    assert "metrics" in changes
    assert record.metrics == ["贡献利润", "营收"]
    assert record.fingerprint  # 覆盖后指纹已重算


# ── 偏离修正 ──────────────────────────────────────────────────


@pytest.mark.unit
def test_match_requires_evidence_not_just_name_tokens() -> None:
    # 名称分词可凑分，但没有指标/别名/对象实词命中时必须拒绝
    record = _record(id="m1", name="经营预算分析看板", metrics=["质检单量"],
                     business_objects=["质检"], aliases=[])
    record.name = "经营预算 · 分析看板"
    hit = score_record("经营预算怎么样", record)
    assert hit.score > 0 and hit.evidence == 0
    assert match("经营预算怎么样", [record]) == []


@pytest.mark.unit
def test_registry_intent_and_list_answer_has_no_numbers() -> None:
    from iris.dashboards.answer import _list_answer, registry_intent

    assert registry_intent("我登记了哪些看板")
    assert not registry_intent("贡献利润是多少")
    answer = _list_answer("我登记了哪些看板", [_record()])
    assert "2042 年经营预算" in answer.answer
    # 只允许出现台账名称自带的年份，不得出现任何指标数值
    from iris.dashboards.answer import _numbers_in

    assert set(_numbers_in(answer.answer)) <= {"2042", "10"}  # 名称年份 + 目录号


@pytest.mark.unit
def test_render_includes_interpretation() -> None:
    record = _record()
    snapshot = Snapshot(
        dashboard_id=record.id, url=record.url, title=record.name, source="miaoda",
        tables=[[["科目"], ["贡献利润", "-12,345"]]],
    )
    text = render("贡献利润是多少", record, snapshot, interpretation="利润为负，需关注。")
    assert "【解读】" in text and "利润为负" in text


@pytest.mark.unit
def test_export_guard_blocks_registry_content() -> None:
    from iris.dashboards.guard import DashboardExportBlocked, ensure_exportable, scan_export_risk

    risky = "见 https://x.example.test/app/app1 ，贡献利润 -1,234.5 万元"
    assert scan_export_risk(risky)
    with pytest.raises(DashboardExportBlocked):
        ensure_exportable(risky)
    assert ensure_exportable(risky, force=True)
    assert scan_export_risk("普通会议纪要，无内部链接") == []


# ── 重复登记确认 ──────────────────────────────────────────────


@pytest.mark.integration
def test_duplicate_is_reported_even_when_auto_merged(tmp_path: Path, monkeypatch) -> None:
    from iris.app.cli._handlers import _dashboards

    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)
    registry = Registry(root=tmp_path / "10-看板台账")
    record = _record()
    record.fingerprint = make_fingerprint(
        record.name, record.metrics, record.business_objects
    )
    registry.save(record)
    prefilled = type("P", (), {"record": _record()})()

    outcome = _dashboards._save_draft(registry, prefilled, record.url)
    assert outcome["action"] == "updated"
    assert outcome["duplicates"]["by_url"] == record.id


@pytest.mark.integration
def test_duplicate_kept_as_separate_board_when_user_chooses_new(
    tmp_path: Path, monkeypatch
) -> None:
    from iris.app.cli._handlers import _dashboards

    monkeypatch.setattr(_dashboards, "_is_tty", lambda: True)
    monkeypatch.setattr(_dashboards, "_ask", lambda prompt, default="": "n")
    registry = Registry(root=tmp_path / "10-看板台账")
    record = _record()
    record.fingerprint = make_fingerprint(
        record.name, record.metrics, record.business_objects
    )
    registry.save(record)
    prefilled = type("P", (), {"record": _record(url="https://x.example.test/app/another")})()

    outcome = _dashboards._save_draft(
        registry, prefilled, prefilled.record.url, assume_yes=False
    )
    assert outcome["action"] == "created"
    assert outcome["id"] != record.id
    assert len(registry.load()) == 2


@pytest.mark.integration
def test_duplicate_skipped_when_user_chooses_skip(tmp_path: Path, monkeypatch) -> None:
    from iris.app.cli._handlers import _dashboards

    monkeypatch.setattr(_dashboards, "_is_tty", lambda: True)
    monkeypatch.setattr(_dashboards, "_ask", lambda prompt, default="": "q")
    registry = Registry(root=tmp_path / "10-看板台账")
    record = _record()
    record.fingerprint = make_fingerprint(
        record.name, record.metrics, record.business_objects
    )
    registry.save(record)
    prefilled = type("P", (), {"record": _record()})()

    outcome = _dashboards._save_draft(
        registry, prefilled, record.url, assume_yes=False
    )
    assert outcome["action"] == "skipped"
    assert len(registry.load()) == 1


@pytest.mark.unit
def test_staleness_is_a_note_not_a_problem() -> None:
    from iris.app.cli._handlers._dashboards import _check_one

    record = _record(status=STATUS_ACTIVE, last_verified="2025-01-01")
    record.update_frequency = "daily"
    problems, fixes, notes = _check_one(record, deep=False)
    assert problems == []
    assert fixes == []
    assert any("体检" in note for note in notes)


# ── 索引页 ────────────────────────────────────────────────────


@pytest.mark.unit
def test_overview_render_has_links_pending_and_status() -> None:
    from iris.dashboards.overview import render_overview

    active = _record(status=STATUS_ACTIVE, aliases=["质检预算"], business_domain="质检")
    draft = _record(id="m2", name="草稿看板", status="draft", business_domain="质检")
    text = render_overview([active, draft], {active.id: "2042年经营预算-演示业务"}, now="2026-12-07")
    assert "[[2042年经营预算-演示业务\\|" in text
    assert "## 待处理" in text and "草稿看板" in text
    assert "active 1 / draft 1" in text
    assert "不含口径与数值" in text


@pytest.mark.integration
def test_overview_write_is_idempotent(tmp_path: Path) -> None:
    from iris.dashboards.overview import write_overview

    registry = Registry(root=tmp_path / "10-看板台账")
    registry.save(_record(status=STATUS_ACTIVE, aliases=["a"]))
    first = write_overview(registry)
    assert first is not None
    assert write_overview(registry) is None  # 内容未变不重写


# ── 非交互预览 / 明确确认 ──────────────────────────────────────


class _Args:
    def __init__(self, **kw):
        self.url = ""
        self.subject = ""
        self.dash_id = ""
        self.aliases = ""
        self.domain = ""
        self.metrics = ""
        self.status = ""
        self.pretty = False
        self.dry_run = False
        self.assume_yes = False
        self.deep = False
        self.fix = False
        self.batch_file = ""
        for key, value in kw.items():
            setattr(self, key, value)


class _Logger:
    def log(self, *args, **kwargs):
        pass


def _handlers(tmp_path, monkeypatch):
    from iris.app.cli._handlers import _dashboards

    registry = Registry(root=tmp_path / "10-看板台账")
    monkeypatch.setattr(
        _dashboards.Registry, "from_bundle", classmethod(lambda cls, bundle: registry)
    )
    return _dashboards, registry


@pytest.mark.unit
def test_write_allowed_requires_explicit_confirmation(monkeypatch) -> None:
    from iris.app.cli._handlers import _dashboards

    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)
    assert _dashboards._write_allowed(_Args()) is False
    assert _dashboards._write_allowed(_Args(assume_yes=True)) is True
    assert _dashboards._write_allowed(_Args(assume_yes=True, dry_run=True)) is False
    monkeypatch.setattr(_dashboards, "_is_tty", lambda: True)
    assert _dashboards._write_allowed(_Args()) is True
    assert _dashboards._write_allowed(_Args(dry_run=True)) is False


@pytest.mark.integration
def test_add_preview_writes_nothing(tmp_path, monkeypatch) -> None:
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    prefilled = type("P", (), {"record": _record(), "provenance": {}, "review_needed": []})()
    outcome = _dashboards._save_draft(registry, prefilled, "https://e.com/x", commit=False)
    assert outcome["preview"] is True and outcome["action"] == "created"
    assert registry.load() == []


@pytest.mark.integration
def test_fingerprint_conflict_skipped_without_confirmation(tmp_path, monkeypatch) -> None:
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    existing = _record()
    registry.save(existing)
    fresh = _record(id="other-id", url="https://e.com/different")
    prefilled = type("P", (), {"record": fresh, "provenance": {}, "review_needed": []})()

    outcome = _dashboards._save_draft(
        registry, prefilled, "https://e.com/different", assume_yes=False, commit=True
    )
    assert outcome["action"] == "skipped"
    assert outcome["suspect_duplicate"] is True
    assert len(registry.load()) == 1  # 未误合并、也未新建


@pytest.mark.integration
def test_fill_reapplies_only_edited_fields_under_lock(tmp_path, monkeypatch):
    handlers, registry = _handlers(tmp_path, monkeypatch)
    registry.save(_record(status="draft"))
    update = registry.update

    def concurrent_update(query, fn, **kwargs):
        update(query, lambda r: r.sections.update({"常见误读": "同时写入的用户说明"}))
        return update(query, fn, **kwargs)

    monkeypatch.setattr(registry, 'update', concurrent_update)
    args = _Args(dash_id='miaoda-app1', domain='测试域', assume_yes=True)
    assert handlers.handle_dashboard_fill(args, None, _Logger()) == 0
    current = registry.resolve('miaoda-app1')
    assert current.business_domain == '测试域'
    assert current.sections['常见误读'] == '同时写入的用户说明'


@pytest.mark.integration
def test_fill_non_interactive_sets_aliases_domain_status(tmp_path, monkeypatch) -> None:
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)
    registry.save(_record(status="draft"))

    args = _Args(
        dash_id="miaoda-app1",
        aliases="甲,乙",
        domain="质检",
        status="active",
        assume_yes=True,
    )
    code = _dashboards.handle_dashboard_fill(args, bundle=None, logger=_Logger())

    record = registry.resolve("miaoda-app1")
    assert code == 0, record.validate()
    assert record.aliases == ["甲", "乙"]
    assert record.business_domain == "质检"
    assert record.status == "active"
    text = (tmp_path / "10-看板台账" / "2042-年经营预算-演示业务.md").read_text(encoding="utf-8")
    assert "> 别名：甲、乙" in text  # 正文别名行也要有
    assert (tmp_path / "10-看板台账" / "_DASHBOARD_INDEX.md").exists()


@pytest.mark.integration
def test_fill_blocked_status_reports_problems_not_crash(tmp_path, monkeypatch) -> None:
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)
    registry.save(_record(status="draft"))

    args = _Args(dash_id="miaoda-app1", status="active", assume_yes=True)
    code = _dashboards.handle_dashboard_fill(args, bundle=None, logger=_Logger())
    # record 本身已有完整四节与指标，active 合法 → 应为 0
    assert code == 0
    assert registry.resolve("miaoda-app1").status == "active"


@pytest.mark.integration
def test_fill_preview_does_not_write(tmp_path, monkeypatch) -> None:
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)
    registry.save(_record(status="draft"))
    before = (tmp_path / "10-看板台账" / "2042-年经营预算-演示业务.md").read_text(encoding="utf-8")

    args = _Args(dash_id="miaoda-app1", aliases="甲", dry_run=True)
    code = _dashboards.handle_dashboard_fill(args, bundle=None, logger=_Logger())
    after = (tmp_path / "10-看板台账" / "2042-年经营预算-演示业务.md").read_text(encoding="utf-8")
    assert code == 0 and before == after
    assert registry.resolve("miaoda-app1").aliases == []


@pytest.mark.integration
def test_archive_preview_then_write(tmp_path, monkeypatch) -> None:
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)
    registry.save(_record(status="active"))

    assert _dashboards.handle_dashboard_archive(
        _Args(dash_id="miaoda-app1", dry_run=True), None, _Logger()
    ) == 0
    assert registry.resolve("miaoda-app1").status == "active"

    assert _dashboards.handle_dashboard_archive(
        _Args(dash_id="miaoda-app1", assume_yes=True), None, _Logger()
    ) == 0
    assert registry.resolve("miaoda-app1").status == "dead"


@pytest.mark.integration
def test_check_returns_nonzero_when_issues(tmp_path, monkeypatch) -> None:
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    bad = _record(id="bad", url="http://insecure")  # 非法 url 会校验失败
    (tmp_path / "10-看板台账").mkdir(parents=True)
    (tmp_path / "10-看板台账" / "bad.md").write_text(bad.render(), encoding="utf-8")
    assert _dashboards.handle_dashboard_check(_Args(), None, _Logger()) == 1
    assert registry is not None


# ── registry 一致性 ────────────────────────────────────────────


@pytest.mark.integration
def test_path_of_survives_long_frontmatter(tmp_path: Path) -> None:
    registry = Registry(root=tmp_path / "10-看板台账")
    record = _record()
    record.extra_fields = {"filler": "x" * 800}  # 让 id 落在 600 字符之后
    registry.save(record)
    assert registry.path_of(record.id) is not None


@pytest.mark.integration
def test_unknown_fields_and_sections_survive_save(tmp_path: Path) -> None:
    registry = Registry(root=tmp_path / "10-看板台账")
    path = registry.save(_record(aliases=["甲"]))
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            "> 别名：", "## 我的备注\n人写的内容\n\n> 别名："
        ),
        encoding="utf-8",
    )
    text = path.read_text(encoding="utf-8")
    text = text.replace("updated_at:", "human_note: 别删我\nupdated_at:")
    path.write_text(text, encoding="utf-8")

    record = registry.resolve("miaoda-app1")
    registry.save(record)  # 任意一次保存都不应丢用户内容

    out = path.read_text(encoding="utf-8")
    assert "## 我的备注" in out and "人写的内容" in out
    assert "human_note: 别删我" in out


@pytest.mark.integration
def test_update_is_read_modify_write_in_one_lock(tmp_path: Path) -> None:
    registry = Registry(root=tmp_path / "10-看板台账")
    registry.save(_record(status="draft"))
    registry.update("miaoda-app1", lambda r: setattr(r, "business_domain", "质检"))
    assert registry.resolve("miaoda-app1").business_domain == "质检"


@pytest.mark.unit
def test_sanitize_filename_edges() -> None:
    assert sanitize_filename("") == "未命名看板"
    assert sanitize_filename("///:::") == "未命名看板"
    assert sanitize_filename("  .隐藏  ") == "隐藏"
    assert len(sanitize_filename("长" * 80)) == 50
    assert "/" not in sanitize_filename("a/b")


@pytest.mark.unit
def test_normalize_url_edges() -> None:
    assert normalize_url("HTTPS://X.COM:443/A/?utm_source=1&k=2#f") == "https://x.com:443/A/?k=2"
    assert normalize_url("") == ""
    assert normalize_url("not-a-url") == ""
    # 数组型 query 保持顺序稳定
    assert normalize_url("https://a.com/p?b=2&a=1") == "https://a.com/p?b=2&a=1"


@pytest.mark.integration
def test_add_batch_dedupes_and_preview_writes_nothing(tmp_path, monkeypatch, capsys) -> None:
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)

    from iris.dashboards.enroll import Prefill

    def _fake_probe(url: str):
        record = _record(id="miaoda-" + url.rsplit("/", 1)[-1], url=url)
        return "miaoda", Prefill(record=record, provenance={}, review_needed=[])

    monkeypatch.setattr(_dashboards, "_probe_and_build", _fake_probe)
    args = _Args(url="https://e.com/a,https://e.com/a,https://e.com/b")
    code = _dashboards.handle_dashboard_add(args, None, _Logger())
    payload = json.loads(capsys.readouterr().out)

    assert code == 0
    assert payload["mode"] == "preview"
    assert payload["total"] == 2  # 重复链接被批内去重
    assert registry.load() == []  # 预览不落盘


@pytest.mark.unit
def test_dashboard_commands_blocked_in_taskpanel() -> None:
    """面板会持久化 argv 与 stdout（含内部链接/数值），这些命令必须禁止控制台启动。"""
    from iris.taskpanel.catalog import build_catalog

    catalog = build_catalog(refresh=True)
    names = [n for n in catalog if n.startswith("dashboard-")] + ["browser-login"]
    assert names, "dashboard 命令未登记到 taskpanel catalog"
    for name in names:
        assert catalog[name].blocked, f"{name} 不应允许从面板启动"


# ── 单锁重复决策 / 非交互另建 / 预览 diff ──────────────────────


def _prefill(record):
    return type("P", (), {"record": record, "provenance": {}, "review_needed": []})()


@pytest.mark.integration
def test_assume_yes_alone_does_not_merge_on_fingerprint_only(
    tmp_path, monkeypatch
) -> None:
    """--assume-yes 只授权写入，不授权按指纹合并。"""
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)
    registry.save(_record())
    fresh = _record(id="miaoda-app2", url="https://x.example.test/app/app2")

    outcome = _dashboards._save_draft(
        registry, _prefill(fresh), fresh.url, assume_yes=True, commit=True
    )
    assert outcome["action"] == "skipped"
    assert len(registry.load()) == 1


@pytest.mark.integration
def test_on_duplicate_new_creates_separate_ledger(tmp_path, monkeypatch) -> None:
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)
    registry.save(_record())
    fresh = _record(id="miaoda-app1", url="https://x.example.test/app/app2")

    outcome = _dashboards._save_draft(
        registry, _prefill(fresh), fresh.url, policy="new", commit=True
    )
    assert outcome["action"] == "created"
    assert outcome["id"].endswith("-2")
    assert len(registry.load()) == 2


@pytest.mark.integration
def test_id_collision_never_overwrites_existing(tmp_path, monkeypatch) -> None:
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)
    original = _record()
    registry.save(original)
    before = registry.resolve(original.id)

    # 同 id 但 URL/指纹都不同：不得覆盖，应自动让位新 id
    intruder = _record(url="https://x.example.test/app/other", metrics=["另一个"])
    outcome = _dashboards._save_draft(
        registry, _prefill(intruder), intruder.url, policy="new", commit=True
    )
    assert outcome["id"] != original.id
    kept = registry.resolve(original.id)
    assert kept.url == before.url and kept.metrics == before.metrics


@pytest.mark.integration
def test_single_lock_revalidates_duplicate_missed_outside(
    tmp_path, monkeypatch
) -> None:
    """锁外没发现重复（返回空策略）时，锁内复核仍必须识别并合并。"""
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)
    registry.save(_record())
    monkeypatch.setattr(_dashboards, "_decide_duplicate", lambda *a, **k: "")

    fresh = _record(id="miaoda-app1", url="https://x.example.test/app/app1")
    outcome = _dashboards._save_draft(
        registry, _prefill(fresh), fresh.url, commit=True
    )
    assert outcome["action"] == "updated"
    assert outcome["duplicates"]["by_url"] == "miaoda-app1"


@pytest.mark.integration
def test_preview_returns_metadata_diff_without_url_or_sections(
    tmp_path, monkeypatch
) -> None:
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)
    registry.save(_record())
    fresh = _record(id="miaoda-app1", url="https://x.example.test/app/app1")
    fresh.business_domain = "质检"

    outcome = _dashboards._save_draft(
        registry, _prefill(fresh), fresh.url, policy="merge", commit=False
    )
    assert outcome["preview"] is True
    assert outcome["diff"]["business_domain"] == ["", "质检"]
    assert "url" not in outcome["after"] and "path" not in outcome["after"]
    assert "sections" not in outcome["after"]
    assert registry.load()  # 未写坏


@pytest.mark.integration
def test_add_next_hint_has_no_index_build_commands(tmp_path, monkeypatch, capsys) -> None:
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)

    from iris.dashboards.enroll import Prefill

    def _fake_probe(url):
        return "miaoda", Prefill(record=_record(), provenance={}, review_needed=[])

    monkeypatch.setattr(_dashboards, "_probe_and_build", _fake_probe)
    _dashboards.handle_dashboard_add(
        _Args(url="https://x.example.test/app/app1"), None, _Logger()
    )
    payload = json.loads(capsys.readouterr().out)
    assert "scan-source" not in payload["next"]
    assert "build-chunks" not in payload["next"]


# ── fill 非交互补正文 / 主指标 / 待确认清理 ────────────────────


@pytest.mark.integration
def test_fill_section_and_primary_metrics_and_review_cleanup(
    tmp_path, monkeypatch
) -> None:
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)
    seeded = _record(status="draft")
    seeded.review_needed = ["aliases"]
    registry.save(seeded)

    args = _Args(
        dash_id="miaoda-app1",
        aliases="甲,乙",
        primary_metrics="贡献利润",
        section=["怎么看=1. 打开报表视图", "我的备注=人写内容"],
        assume_yes=True,
    )
    code = _dashboards.handle_dashboard_fill(args, None, _Logger())
    assert code == 0

    record = registry.resolve("miaoda-app1")
    assert record.primary_metrics == ["贡献利润"]
    assert record.sections["怎么看"] == "1. 打开报表视图"
    assert record.extra_sections["我的备注"] == "人写内容"
    assert "aliases" not in record.review_needed
    text = (tmp_path / "10-看板台账" / "2042-年经营预算-演示业务.md").read_text(encoding="utf-8")
    assert "## 我的备注" in text


@pytest.mark.integration
def test_todo_sections_do_not_auto_activate(tmp_path, monkeypatch) -> None:
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)
    todo = _record(status="draft", sections={t: "TODO" for t in SECTIONS})
    registry.save(todo)

    args = _Args(dash_id="miaoda-app1", assume_yes=True)
    code = _dashboards.handle_dashboard_fill(args, None, _Logger())
    assert code == 0  # draft 仍合法，但不得被自动激活
    assert registry.resolve("miaoda-app1").status == "draft"


# ── 索引逃逸防护 ──────────────────────────────────────────────


@pytest.mark.integration
def test_overview_refuses_symlinked_index(tmp_path: Path) -> None:
    from iris.dashboards.overview import write_overview

    root = tmp_path / "10-看板台账"
    registry = Registry(root=root)
    registry.save(_record())
    write_overview(registry)

    outside = tmp_path / "outside.md"
    outside.write_text("原内容", encoding="utf-8")
    index = root / "_DASHBOARD_INDEX.md"
    index.unlink()
    index.symlink_to(outside)

    with pytest.raises(OSError):
        write_overview(registry)
    assert outside.read_text(encoding="utf-8") == "原内容"


# ── 预填建议（purpose / aliases）接入 ──────────────────────────


def _add_with(tmp_path, monkeypatch, capsys, record, **flags):
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)

    from iris.dashboards.enroll import Prefill

    monkeypatch.setattr(
        _dashboards, "_probe_and_build",
        lambda url: ("miaoda", Prefill(record=record, provenance={}, review_needed=[])),
    )
    code = _dashboards.handle_dashboard_add(
        _Args(url=record.url, **flags), None, _Logger()
    )
    return code, registry, json.loads(capsys.readouterr().out)


@pytest.mark.integration
def test_add_reports_rule_suggestions(tmp_path, monkeypatch, capsys) -> None:
    blank = _record(status="draft", sections={t: "" for t in SECTIONS})
    code, _, payload = _add_with(tmp_path, monkeypatch, capsys, blank)

    assert code == 0
    suggestion = payload["items"][0]["suggestions"]
    fields = {item["field"] for item in suggestion["items"]}
    assert "purpose" in fields and "aliases" in fields
    assert suggestion["used_llm"] is False
    assert all(item["needs_confirmation"] for item in suggestion["items"])


@pytest.mark.integration
def test_add_llm_suggest_requires_env_opt_in(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.delenv("IRIS_DASHBOARD_LLM_SUGGEST", raising=False)
    blank = _record(status="draft", sections={t: "" for t in SECTIONS})
    _, _, payload = _add_with(
        tmp_path, monkeypatch, capsys, blank, llm_suggest=True
    )
    suggestion = payload["items"][0]["suggestions"]
    assert suggestion["used_llm"] is False
    assert "IRIS_DASHBOARD_LLM_SUGGEST" in suggestion["fallback_reason"]


@pytest.mark.integration
def test_suggestions_applied_as_unconfirmed(tmp_path, monkeypatch, capsys) -> None:
    blank = _record(status="draft", sections={t: "" for t in SECTIONS})
    _, registry, _ = _add_with(
        tmp_path, monkeypatch, capsys, blank, assume_yes=True
    )
    record = registry.resolve("miaoda-app1")
    assert "AI 推测" in record.sections["这个看板能回答什么"]
    assert record.aliases, "规则建议的别名应写入台账"
    assert {"purpose", "aliases"} & set(record.review_needed)
    assert record.status == "draft"  # 猜测不得使台账自动转正


@pytest.mark.integration
def test_suggestion_failure_does_not_break_add(
    tmp_path, monkeypatch, capsys
) -> None:
    import iris.dashboards.suggestions as suggestions

    def _boom(*args, **kwargs):
        raise RuntimeError("suggester down")

    monkeypatch.setattr(suggestions, "suggest", _boom)
    record = _record(status="draft", sections={t: "" for t in SECTIONS})
    code, _, payload = _add_with(tmp_path, monkeypatch, capsys, record)
    assert code == 0
    assert "建议生成失败" in payload["items"][0]["suggestions"]["fallback_reason"]


# ── 读路径实物检查：符号链接 / 歧义 / 转义 ────────────────────


def _write_ledger(root: Path, filename: str, **fields) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    record = _record(**fields)
    path = root / filename
    path.write_text(record.render(), encoding="utf-8")
    return path


@pytest.mark.integration
def test_load_skips_symlinked_ledger(tmp_path: Path) -> None:
    root = tmp_path / "10-看板台账"
    _write_ledger(root, "real.md")
    outside = tmp_path / "outside.md"
    outside.write_text(_record(id="evil", name="外部台账").render(), encoding="utf-8")
    (root / "evil.md").symlink_to(outside)

    registry = Registry(root=root)
    assert [r.id for r in registry.load()] == ["miaoda-app1"]
    assert [p.name for p in registry.symlinked_entries()] == ["evil.md"]
    with pytest.raises(Exception):
        registry.resolve("evil")


@pytest.mark.integration
def test_root_symlink_is_rejected(tmp_path: Path) -> None:
    real = tmp_path / "real-root"
    _write_ledger(real, "real.md")
    link = tmp_path / "link-root"
    link.symlink_to(real)

    registry = Registry(root=link)
    from iris.dashboards.registry import DashboardRegistryError

    with pytest.raises(DashboardRegistryError):
        registry.load()


@pytest.mark.integration
def test_resolve_refuses_ambiguous_duplicate_id(tmp_path: Path) -> None:
    root = tmp_path / "10-看板台账"
    _write_ledger(root, "a.md", name="甲")
    _write_ledger(root, "b.md", name="乙")  # 同 id、不同文件
    registry = Registry(root=root)

    from iris.dashboards.registry import DashboardRegistryError

    assert registry.duplicate_ids()
    with pytest.raises(DashboardRegistryError):
        registry.resolve("miaoda-app1")


@pytest.mark.integration
def test_resolve_refuses_ambiguous_exact_name(tmp_path: Path) -> None:
    root = tmp_path / "10-看板台账"
    _write_ledger(root, "a.md", id="id-a", name="同名看板")
    _write_ledger(root, "b.md", id="id-b", name="同名看板")
    registry = Registry(root=root)

    from iris.dashboards.registry import DashboardRegistryError

    with pytest.raises(DashboardRegistryError):
        registry.resolve("同名看板")


@pytest.mark.integration
def test_resolve_uses_real_filename_not_derived(tmp_path: Path) -> None:
    root = tmp_path / "10-看板台账"
    _write_ledger(root, "abc.md", name="完全不同的名字")
    registry = Registry(root=root)
    assert registry.resolve("abc").id == "miaoda-app1"


# ── 索引：待处理 / 转义 / 计数 ────────────────────────────────


@pytest.mark.unit
def test_overview_pending_flags_todo_and_stale() -> None:
    from iris.dashboards.overview import render_overview

    todo = _record(id="a", name="占位看板", sections={t: "TODO" for t in SECTIONS})
    stale = _record(id="b", name="失效看板", status="stale")
    text = render_overview([todo, stale], {"a": "a", "b": "b"}, now="2026-12-07")
    pending = text.split("## 待处理")[1].split("## 按业务域")[0]
    assert "占位看板" in pending and "未填/占位符" in pending
    assert "失效看板" in pending and "看板已失效" in pending


@pytest.mark.unit
def test_overview_escapes_table_pipes() -> None:
    from iris.dashboards.overview import render_overview

    record = _record(id="a", name="甲|乙", business_domain="质|检", status="active")
    text = render_overview([record], {"a": "a"}, now="2026-12-07")
    assert "\\|" in text
    # 未转义的裸竖线只应出现在表格分隔行
    body = text.split("## 按业务域")[1]
    row = next(line for line in body.splitlines() if line.startswith("| [["))
    assert row.count("|") - row.count("\\|") == 9  # 8 列表格 = 9 个分隔符


@pytest.mark.unit
def test_overview_reports_active_and_dead_counts() -> None:
    from iris.dashboards.overview import render_overview

    alive = _record(id="a", status="active")
    dead = _record(id="b", name="停用看板", status="dead")
    text = render_overview([alive, dead], {"a": "a", "b": "b"}, now="2026-12-07")
    head = text.splitlines()[2]
    assert "共 1 条" in head and "active 1" in head and "已停用 1 条" in head
    assert "停用看板" in text.split("## 已停用")[1]


@pytest.mark.integration
def test_overview_idempotent_ignoring_timestamp(tmp_path: Path) -> None:
    from iris.dashboards.overview import write_overview

    registry = Registry(root=tmp_path / "10-看板台账")
    registry.save(_record(status="draft"))
    assert write_overview(registry) is not None
    for _ in range(3):
        assert write_overview(registry) is None


# ── 外发审计遵守 bundle.root ──────────────────────────────────


@pytest.mark.integration
def test_audit_outbound_uses_bundle_root(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from iris.app.cli._handlers._dashboards import _audit_outbound

    root = tmp_path / "bundle-root"
    (root / "config").mkdir(parents=True)
    (root / "config" / "source_sync.json").write_text(
        '{"enabled": true, "space_id": "s1", "allowlist": ["10-看板台账"]}',
        encoding="utf-8",
    )
    bundle = SimpleNamespace(root=root, data_source={"sources": {}})
    warnings = _audit_outbound(bundle)
    assert any("allowlist" in w for w in warnings)


# ── schema 回读：标量不拆字 / 不支持形态拒写 ──────────────────


@pytest.mark.unit
def test_scalar_list_fields_are_not_split_into_chars() -> None:
    text = (
        "---\nid: a-1\nname: 甲\nurl: https://e.com/a\n"
        "aliases: 质检预算\nmetrics: 贡献利润\n---\n# 甲\n"
    )
    record = DashboardRecord.from_text(text)
    assert record.aliases == ["质检预算"]
    assert record.metrics == ["贡献利润"]


@pytest.mark.unit
@pytest.mark.parametrize(
    "snippet",
    [
        "access:\n  adapter: manual\n",      # 嵌套映射
        "note: |\n  多行说明\n",             # 块标量
        "tags: [a,\n b]\n",                  # 跨行 flow list
        "id: dup\nid: dup2\n",               # 重复字段
        "anchor: &x value\n",                # 锚点
    ],
)
def test_unsupported_frontmatter_forms_are_rejected(snippet: str) -> None:
    from iris.dashboards.models import UnsupportedFrontmatter

    text = f"---\nid: a-1\nname: 甲\nurl: https://e.com/a\n{snippet}---\n# 甲\n"
    with pytest.raises(UnsupportedFrontmatter):
        DashboardRecord.from_text(text)


@pytest.mark.unit
def test_supported_shape_round_trips_without_loss() -> None:
    """兼容现有台账形态：扁平字段 + 块序列 + 带引号 URL。"""
    text = (
        "---\ntype: 看板台账\nid: a-1\nname: 甲\nurl: \"https://e.com/a\"\n"
        "metrics:\n  - 贡献利润\n  - 质检单量\nstatus: draft\n---\n"
        "# 甲\n\n## 指标口径\n- **贡献利润**：收入 − 总成本。\n"
    )
    record = DashboardRecord.from_text(text)
    assert record.metrics == ["贡献利润", "质检单量"]
    assert record.validate() == []
    assert "metrics:\n  - 贡献利润" in record.render()


@pytest.mark.integration
def test_unreadable_ledger_is_skipped_and_blocks_writes(tmp_path: Path) -> None:
    from iris.dashboards.registry import DashboardRegistryError

    root = tmp_path / "10-看板台账"
    root.mkdir(parents=True)
    (root / "broken.md").write_text(
        "---\nid: b-1\nname: 坏\naccess:\n  adapter: manual\n---\n# 坏\n",
        encoding="utf-8",
    )
    registry = Registry(root=root)

    assert registry.load() == []
    assert [p.name for p, _ in registry.unreadable_entries()] == ["broken.md"]
    assert (root / "broken.md").read_text(encoding="utf-8").startswith("---\nid: b-1")

    with pytest.raises(DashboardRegistryError):
        registry.save(_record(id="x-1", name="甲", url="https://e.com/a"))
    # 原件必须原样保留
    assert "adapter: manual" in (root / "broken.md").read_text(encoding="utf-8")


@pytest.mark.integration
def test_check_reports_unreadable_entries(tmp_path, monkeypatch, capsys) -> None:
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    (tmp_path / "10-看板台账").mkdir(parents=True, exist_ok=True)
    (tmp_path / "10-看板台账" / "broken.md").write_text(
        "---\nid: b-1\nname: 坏\naccess:\n  adapter: manual\n---\n# 坏\n",
        encoding="utf-8",
    )
    _dashboards.handle_dashboard_check(_Args(), None, _Logger())
    payload = json.loads(capsys.readouterr().out)
    assert payload["unreadable_entries"][0]["file"] == "broken.md"


# ── URL / 频率 / 主指标校验 ───────────────────────────────────


@pytest.mark.unit
@pytest.mark.parametrize(
    "url",
    [
        "https://",
        "http://e.com/a",
        "https://u:p@e.com/a",
        "https://e.com/a?user_code=ABCD",
        "https://e.com/a?X-Amz-Signature=abc",
        "https://e.com/a?token=abc",
        "https://e.com/a b",
        "https://e.com/a\nb",
    ],
)
def test_validate_rejects_unsafe_urls(url: str) -> None:
    record = _record(url=url)
    assert record.validate(), f"{url} 不应通过校验"


@pytest.mark.unit
def test_validate_rejects_bad_frequency_and_primary_subset() -> None:
    record = _record(metrics=["m1"], primary_metrics=["m2"], update_frequency="hourly")
    problems = record.validate()
    assert any("update_frequency" in p for p in problems)
    assert any("primary_metrics" in p for p in problems)


@pytest.mark.unit
def test_markdown_bold_and_ampersand_values_are_not_false_positive() -> None:
    text = (
        "---\nid: a-1\nname: \"**重要**看板\"\nurl: https://e.com/a\n"
        "business_domain: &设备折旧\n---\n# 甲\n"
    )
    record = DashboardRecord.from_text(text)
    assert record.name == "**重要**看板"
    assert record.business_domain == "&设备折旧"


# ── check 验收语义：异常即非 0、不写歧义、deep 保守 ──────────


def _fake_capture(**kw):
    from types import SimpleNamespace

    base = {"login_wall": False, "error": "", "text": "x" * 200, "title": "看板"}
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.mark.integration
def test_check_fails_on_unreadable_entries(tmp_path, monkeypatch, capsys) -> None:
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    registry.save(_record(status="active"))
    (tmp_path / "10-看板台账" / "broken.md").write_text(
        "---\nid: b-1\nname: 坏\naccess:\n  adapter: manual\n---\n# 坏\n",
        encoding="utf-8",
    )
    _dashboards.handle_dashboard_check(_Args(assume_yes=True), None, _Logger())
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["ambiguous"] is True
    assert payload["unreadable_entries"][0]["file"] == "broken.md"


@pytest.mark.integration
def test_check_fails_on_duplicate_ids_and_blocks_fix(
    tmp_path, monkeypatch, capsys
) -> None:
    import iris.dashboards.browser as browser_mod

    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    monkeypatch.setattr(
        browser_mod, "probe",
        lambda url: _fake_capture(login_wall=True, text="登录后可见" * 30),
    )
    root = tmp_path / "10-看板台账"
    root.mkdir(parents=True, exist_ok=True)
    (root / "a.md").write_text(
        _record(name="甲", access_adapter="miaoda", status="active").render(),
        encoding="utf-8",
    )
    (root / "b.md").write_text(
        _record(name="乙", access_adapter="miaoda", status="active").render(),
        encoding="utf-8",
    )

    code = _dashboards.handle_dashboard_check(
        _Args(fix=True, deep=True, assume_yes=True), None, _Logger()
    )
    payload = json.loads(capsys.readouterr().out)
    assert code == 1 and payload["ok"] is False
    assert payload["duplicate_ids"]
    assert all(item.get("fixes_applied") is False for item in payload["items"])
    assert any(item.get("fix_blocked") for item in payload["items"])


@pytest.mark.integration
def test_check_fails_on_outbound_warning(tmp_path, monkeypatch, capsys) -> None:
    from types import SimpleNamespace

    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    registry.save(_record(status="active"))
    cfg_root = tmp_path / "cfg"
    (cfg_root / "config").mkdir(parents=True)
    (cfg_root / "config" / "source_sync.json").write_text(
        '{"enabled": true, "space_id": "s", "allowlist": ["10-看板台账/子目录"]}',
        encoding="utf-8",
    )
    real_from_bundle = _dashboards.Registry.from_bundle
    monkeypatch.setattr(
        _dashboards.Registry, "from_bundle",
        classmethod(lambda cls, bundle: registry),
    )
    bundle = SimpleNamespace(root=cfg_root, data_source={"sources": {}})
    code = _dashboards.handle_dashboard_check(_Args(), bundle, _Logger())
    payload = json.loads(capsys.readouterr().out)
    assert code == 1 and payload["ok"] is False
    assert any("allowlist" in w for w in payload["outbound_warnings"])
    assert real_from_bundle is not None


@pytest.mark.unit
def test_unknown_frequency_is_problem_but_never_stale(tmp_path=None) -> None:
    from iris.app.cli._handlers._dashboards import _check_one

    record = _record(status="active", last_verified="2020-01-01")
    record.update_frequency = "hourly"
    problems, fixes, notes = _check_one(record, deep=False)
    assert any("未知更新频率" in p for p in problems)
    assert fixes == []            # 绝不自动改状态
    assert record.status == "active"


@pytest.mark.unit
def test_deep_blank_or_404_page_is_not_marked_readable(monkeypatch) -> None:
    import iris.dashboards.browser as browser_mod
    from iris.app.cli._handlers._dashboards import _check_one

    for capture in (
        _fake_capture(text="   ", title="看板"),
        _fake_capture(text="Not Found " * 20, title="404 Not Found"),
        _fake_capture(text="x" * 200, title="404"),
    ):
        monkeypatch.setattr(browser_mod, "probe", lambda url, _c=capture: _c)
        record = _record(status="active", access_adapter="miaoda")
        problems, fixes, _ = _check_one(record, deep=True)
        assert "access_readable:true" not in fixes
        assert problems


@pytest.mark.unit
def test_deep_skips_manual_adapter(monkeypatch) -> None:
    import iris.dashboards.browser as browser_mod
    from iris.app.cli._handlers._dashboards import _check_one

    called = {"n": 0}

    def _boom(url):
        called["n"] += 1
        raise AssertionError("manual 台账不应触发浏览器探测")

    monkeypatch.setattr(browser_mod, "probe", _boom)
    record = _record(status="active", access_adapter="manual")
    problems, fixes, notes = _check_one(record, deep=True)
    assert called["n"] == 0
    assert fixes == [] and not problems
    assert any("跳过页面探测" in n for n in notes)


@pytest.mark.unit
def test_audit_handles_non_object_and_nested_allowlist(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from iris.app.cli._handlers._dashboards import _audit_outbound

    root = tmp_path / "r"
    (root / "config").mkdir(parents=True)
    cfg = root / "config" / "source_sync.json"
    bundle = SimpleNamespace(root=root, data_source={"sources": {}})

    cfg.write_text("[1, 2, 3]", encoding="utf-8")
    warnings = _audit_outbound(bundle)
    assert any("不是对象" in w for w in warnings)

    cfg.write_text('{"allowlist": ["10-看板台账/子目录"]}', encoding="utf-8")
    warnings = _audit_outbound(bundle)
    assert any("allowlist" in w for w in warnings)


# ── fill：手补业务对象 / 改名 / 确认后清 review ────────────────


@pytest.mark.integration
def test_fill_manual_record_with_business_objects_activates(
    tmp_path, monkeypatch
) -> None:
    """手动登记的台账通常没有 business_objects，缺它无法升 active。"""
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)
    manual = _record(status="draft", business_objects=[])
    registry.save(manual)

    args = _Args(
        dash_id="miaoda-app1",
        business_objects="轻重质检,兴趣品类",
        assume_yes=True,
    )
    code = _dashboards.handle_dashboard_fill(args, None, _Logger())
    record = registry.resolve("miaoda-app1")
    assert code == 0
    assert record.business_objects == ["轻重质检", "兴趣品类"]
    assert record.status == "active"


@pytest.mark.integration
def test_fill_can_rename_without_changing_id(tmp_path, monkeypatch) -> None:
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)
    registry.save(_record(status="draft"))

    args = _Args(dash_id="miaoda-app1", dash_name="新的看板名", assume_yes=True)
    code = _dashboards.handle_dashboard_fill(args, None, _Logger())
    record = registry.resolve("miaoda-app1")
    assert code == 0
    assert record.name == "新的看板名"
    assert record.id == "miaoda-app1"  # id 永远不变


@pytest.mark.integration
def test_fill_section_clears_matching_review_entries(tmp_path, monkeypatch) -> None:
    _dashboards, registry = _handlers(tmp_path, monkeypatch)
    monkeypatch.setattr(_dashboards, "_is_tty", lambda: False)
    seeded = _record(
        status="draft",
        sections={
            "这个看板能回答什么": "",
            "指标口径": "",
            "怎么看": "1. 打开报表视图",
            "常见误读": "- 参照口径不同",
        },
    )
    seeded.review_needed = ["purpose", "aliases", "指标口径"]
    registry.save(seeded)

    args = _Args(
        dash_id="miaoda-app1",
        section=["这个看板能回答什么=2027 预算损益", "指标口径=贡献利润=收入-成本"],
        aliases="甲",
        business_objects="轻重质检",
        assume_yes=True,
    )
    code = _dashboards.handle_dashboard_fill(args, None, _Logger())
    record = registry.resolve("miaoda-app1")
    assert code == 0
    assert record.review_needed == []      # purpose / aliases / 指标口径 均被确认
    assert record.status == "active"
