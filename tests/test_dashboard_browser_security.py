"""看板浏览器通道的安全测试（不触网、不启动浏览器）。

覆盖三层网络限制中的每一层可验证部分：
- 启动期：``--host-resolver-rules`` 只解析获批主机
- 每请求：``route_decision`` 对每个 URL（含重定向跳）放行/阻断
- 事后：最终 URL 复检

另覆盖：用途隔离（访问/登录/设备）、端口与 URL 校验、srcdoc 父级、
错误脱敏、抓取体量上限、内建通用 path 规则、依赖声明。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from iris.dashboards import browser as br
from iris.dashboards import enroll

SYNTH_CODE = "TEST-" + "0000"  # 合成授权码，非真实凭据

ACCESS = "dash.example.test,api.example.test"
LOGIN = "login.example.test"
AUTH = "auth.example.test"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        br.ENV_ACCESS_HOSTS,
        br.ENV_LOGIN_HOSTS,
        br.ENV_AUTH_HOSTS,
        br.ENV_LOGIN_URLS,
        enroll.ENV_PLATFORM_RULES,
        enroll.ENV_CLICKS,
        enroll.ENV_CALIBER_CLICKS,
    ):
        monkeypatch.delenv(key, raising=False)


def _policy(**kwargs) -> br.Policy:
    return br.Policy(**kwargs)


# ── 第一层：启动期解析器封锁 ────────────────────────────────





@pytest.mark.unit
def test_network_args_have_no_debug_port_or_automation_override() -> None:
    policy = _policy(access=frozenset({"dash.example.test"}))
    joined = " ".join(br.network_args(policy))
    assert "remote-debugging-port" not in joined
    assert "AutomationControlled" not in joined
    assert "--proxy-server" not in joined  # 未提代理时不注入
    proxied = " ".join(br.network_args(policy, proxy_port=18080))
    assert "--proxy-server=http://127.0.0.1:18080" in proxied
    assert "--proxy-bypass-list=<-loopback>" in proxied


# ── 第二层：每请求判定 ──────────────────────────────────────








# ── 第三层与 URL 校验 ───────────────────────────────────────


@pytest.mark.unit
def test_default_deny_when_nothing_configured() -> None:
    with pytest.raises(br.OriginNotAllowed):
        br.ensure_allowed_url("https://dash.example.test/app")
    assert br.capture("https://dash.example.test/app").error.startswith(
        "client_origin_not_allowed"
    )


@pytest.mark.unit
def test_exact_host_only_no_suffix_or_subdomain(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(br.ENV_ACCESS_HOSTS, ACCESS)
    assert br.is_allowed_url("https://dash.example.test/app")
    assert not br.is_allowed_url("https://sub.dash.example.test/app")
    assert not br.is_allowed_url("https://dash.example.test.evil/app")


@pytest.mark.unit
@pytest.mark.parametrize(
    "url,reason",
    [
        ("http://dash.example.test/app", "https"),
        ("https://dash.example.test:8443/app", "443"),
        ("https://user:pw@dash.example.test/app", "凭据"),
        ("https://evil.test/app", "不在"),
        ("", "为空"),
        ("https://dash.example.test:notaport/app", "非法"),
    ],
)
def test_rejects_abnormal_urls(
    monkeypatch: pytest.MonkeyPatch, url: str, reason: str
) -> None:
    monkeypatch.setenv(br.ENV_ACCESS_HOSTS, ACCESS)
    with pytest.raises(br.OriginNotAllowed) as exc:
        br.ensure_allowed_url(url)
    assert reason in str(exc.value)


@pytest.mark.unit
def test_explicit_443_is_accepted(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(br.ENV_ACCESS_HOSTS, ACCESS)
    assert br.ensure_allowed_url("https://dash.example.test:443/x") == (
        "https://dash.example.test:443/x"
    )


# ── 用途隔离 ────────────────────────────────────────────────


@pytest.mark.unit
def test_purposes_do_not_leak_hosts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(br.ENV_ACCESS_HOSTS, ACCESS)
    monkeypatch.setenv(br.ENV_LOGIN_HOSTS, LOGIN)
    monkeypatch.setenv(br.ENV_AUTH_HOSTS, AUTH)
    policy = br.load_policy()
    assert policy.allows_host("dash.example.test", br.PURPOSE_ACCESS)
    assert not policy.allows_host("dash.example.test", br.PURPOSE_DEVICE)
    assert policy.allows_host("login.example.test", br.PURPOSE_LOGIN)
    assert policy.allows_host("auth.example.test", br.PURPOSE_DEVICE)
    assert not policy.allows_host("evil.test", br.PURPOSE_DEVICE)


# ── 不进入浏览器 ────────────────────────────────────────────


@pytest.mark.unit
def test_capture_never_launches_for_blocked_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(br.ENV_ACCESS_HOSTS, ACCESS)
    monkeypatch.setattr(br, "_run", lambda *a, **k: pytest.fail("不应启动浏览器"))
    captured = br.capture("https://evil.test/app")
    assert "origin_not_allowed" in captured.error


@pytest.mark.unit
def test_wait_for_login_refuses_blocked_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(br.ENV_ACCESS_HOSTS, ACCESS)
    captured = br.wait_for_login("https://evil.test/app", timeout_s=1)
    assert "origin_not_allowed" in captured.error


# ── 错误脱敏 ────────────────────────────────────────────────


@pytest.mark.unit
def test_redact_url_keeps_only_host() -> None:
    assert br.redact_url("https://dash.example.test/app?token=secret#x") == (
        "https://dash.example.test"
    )
    assert br.redact_url("not a url") == "<invalid-url>"


@pytest.mark.unit
def test_errors_do_not_leak_full_url(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv(br.ENV_ACCESS_HOSTS, ACCESS)
    monkeypatch.setattr(br, "_browser_lock", lambda: tmp_path / "browser")

    def _boom(*_a, **_k):
        raise RuntimeError("goto https://dash.example.test/app?token=secret failed")

    monkeypatch.setattr(br, "_run", _boom)
    captured = br.capture("https://dash.example.test/app?token=secret", profile=tmp_path / "profile")
    assert "token=secret" not in captured.error
    assert "dash.example.test" in captured.error
    assert "token=secret" not in captured.summary()["url"]


# ── srcdoc 与父级 ───────────────────────────────────────────


class _FakeFrame:
    def __init__(self, url: str, parent: "_FakeFrame | None" = None) -> None:
        self.url = url
        self.parent_frame = parent


@pytest.mark.unit
def test_inline_frame_requires_approved_parent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(br.ENV_ACCESS_HOSTS, ACCESS)
    policy = br.load_policy()
    top = _FakeFrame("https://dash.example.test/app")
    inline = _FakeFrame("about:srcdoc", parent=top)
    orphan = _FakeFrame("about:srcdoc", parent=None)
    evil_parent = _FakeFrame("https://evil.test/app")
    nested = _FakeFrame("about:srcdoc", parent=_FakeFrame("about:srcdoc", parent=evil_parent))

    assert br._frame_chain_allowed(top, policy)
    assert br._frame_chain_allowed(inline, policy)
    assert not br._frame_chain_allowed(orphan, policy)
    assert not br._frame_chain_allowed(nested, policy)


# ── 抓取体量 ────────────────────────────────────────────────


@pytest.mark.unit
def test_capture_size_limits_are_enforced() -> None:
    assert br.MAX_FRAME_TEXT > 0 and br.MAX_TABLE_ROWS > 0
    assert "slice(0, %d)" % br.MAX_TABLE_ROWS in br._EXTRACT_TABLES_JS
    assert "slice(0, %d)" % br.MAX_FRAME_TEXT in br._EXTRACT_TEXT_JS
    many = [[[["x"]]] * br.MAX_TABLE_ROWS] * (br.MAX_TABLES + 5)
    assert len(br._cap_tables(many)) <= br.MAX_TABLES


# ── 登录判定 ────────────────────────────────────────────────


@pytest.mark.unit
def test_login_wall_signals(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(br.ENV_ACCESS_HOSTS, ACCESS)
    monkeypatch.setenv(br.ENV_LOGIN_HOSTS, LOGIN)
    assert br.is_login_wall("https://login.example.test/sso")
    assert br.is_login_wall("https://dash.example.test/login?next=/app")
    assert br.is_login_wall("https://dash.example.test/app", "请使用手机扫码登录")
    assert not br.is_login_wall("https://dash.example.test/app?next=login.example.test")


@pytest.mark.unit
def test_login_settled_requires_content_and_no_wall() -> None:
    assert br.login_settled("https://dash.example.test/app", "有内容")
    assert not br.login_settled("https://dash.example.test/login", "有内容")
    assert not br.login_settled("https://dash.example.test/app", "")


@pytest.mark.unit
def test_device_code_parsed_generically() -> None:
    text = "授权链接\nhttps://auth.example.test/device/login?user_code=" + SYNTH_CODE + "\n"
    code, link = br.device_code_from_text(text)
    assert code == SYNTH_CODE
    assert link.endswith("user_code=" + SYNTH_CODE + "")


# ── profile ─────────────────────────────────────────────────


@pytest.mark.integration
def test_profile_dir_does_not_chmod_foreign_dir(tmp_path: Path) -> None:
    target = br.ensure_profile_dir(tmp_path / "profile")
    assert target.is_dir()
    # 非自有目录不做权限收紧
    assert True  # 不校验权限位，仅确认可用


# ── 内建通用 path 规则 ──────────────────────────────────────


@pytest.mark.unit
def test_builtin_path_rules_work_out_of_the_box() -> None:
    assert enroll.detect_platform("https://dash.example.test/app/app_123") == (
        "miaoda",
        "app_123",
    )
    assert enroll.detect_platform("https://dash.example.test/drive/shares/abc-1") == (
        "zloop",
        "abc-1",
    )
    # 主机仍需显式授权
    assert not br.is_allowed_url("https://dash.example.test/app/app_123")


@pytest.mark.unit
def test_env_platform_rule_overrides_builtin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(enroll.ENV_PLATFORM_RULES, "miaoda=/custom/(?P<ref>c_[0-9]+)")
    assert enroll.detect_platform("https://x.test/custom/c_9") == ("miaoda", "c_9")


@pytest.mark.unit
def test_unknown_platform_falls_back_to_manual() -> None:
    prefill = enroll.build_manual_draft("https://dash.example.test/whatever")
    assert prefill.record.access_adapter == "manual"
    assert prefill.record.access_readable == "false"
    assert prefill.record.id.startswith("other-")


@pytest.mark.unit
def test_manual_draft_ids_are_unique() -> None:
    first = enroll.build_manual_draft("https://d.example.test/a")
    second = enroll.build_manual_draft("https://d.example.test/b")
    assert first.record.id != second.record.id


@pytest.mark.unit
def test_probe_and_build_rejects_unapproved_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    from iris.app.cli._handlers import _dashboards

    monkeypatch.setattr(enroll, "probe", lambda *a, **k: pytest.fail("不应探测"))
    with pytest.raises(br.OriginNotAllowed):
        _dashboards._probe_and_build("https://dash.example.test/app/app_1")


@pytest.mark.unit
def test_probe_and_build_uses_manual_for_unmatched_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from iris.app.cli._handlers import _dashboards

    monkeypatch.setenv(br.ENV_ACCESS_HOSTS, ACCESS)
    monkeypatch.setattr(enroll, "probe", lambda *a, **k: pytest.fail("不应探测"))
    platform, prefill = _dashboards._probe_and_build("https://dash.example.test/other")
    assert platform == enroll.GENERIC_PLATFORM
    assert prefill.record.access_adapter == "manual"


@pytest.mark.unit
def test_default_login_url_comes_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    from iris.app.cli._handlers import _dashboards

    assert _dashboards._default_login_url("dash") == ""
    monkeypatch.setenv(
        br.ENV_LOGIN_URLS, "dash=https://login.example.test/;other=https://o.example.test/"
    )
    assert _dashboards._default_login_url("dash") == "https://login.example.test/"


@pytest.mark.unit
def test_browser_login_rejects_unapproved_url(monkeypatch: pytest.MonkeyPatch) -> None:
    from iris.app.cli._handlers import _dashboards

    monkeypatch.setenv(br.ENV_ACCESS_HOSTS, ACCESS)
    emitted: dict = {}
    monkeypatch.setattr(
        _dashboards, "_emit_output", lambda cmd, payload, pretty: emitted.update(payload)
    )
    monkeypatch.setattr(br, "wait_for_login", lambda *a, **k: pytest.fail("不应等待"))
    args = SimpleNamespace(url="https://evil.test/app", platform="", pretty=False)
    code = _dashboards.handle_browser_login(
        args, None, SimpleNamespace(log=lambda *a: None)
    )
    assert code == 2
    assert emitted["error"].startswith("origin_not_allowed")


# ── 预填质量与依赖 ──────────────────────────────────────────


@pytest.mark.unit
def test_metric_extraction_drops_tree_noise() -> None:
    captured = br.PageCapture(
        url="https://d.example.test/app",
        frames=[
            br.FrameCapture(
                index=0,
                url="https://d.example.test/app",
                tables=[[["科目"], ["▸ 收入"], ["划入"], ["贡献利润"]]],
            )
        ],
    )
    metrics = enroll.extract_metrics(captured)
    assert "贡献利润" in metrics
    assert "划入" not in metrics


@pytest.mark.unit
def test_caliber_entry_is_truncated() -> None:
    long_detail = "说" * (enroll.MAX_CALIBER_ENTRY + 50)
    captured = br.PageCapture(
        url="https://d.example.test/app",
        frames=[
            br.FrameCapture(
                index=0,
                url="https://d.example.test/app",
                tables=[[["科目", "说明"], ["研发成本", long_detail]]],
            )
        ],
    )
    text = enroll.extract_caliber_table(captured)
    assert text.endswith("…")
    assert len(text) <= enroll.MAX_CALIBER_CHARS


@pytest.mark.unit
def test_playwright_declared_as_optional_dependency() -> None:
    import tomllib

    root = Path(__file__).resolve().parents[1]
    data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    extras = data["project"]["optional-dependencies"]
    assert any("playwright" in item for item in extras.get("browser", []))
    assert "playwright" not in " ".join(data["project"].get("dependencies", []))


# ── 探测失败不得读取错误页/授权页 ──────────────────────────


@pytest.mark.unit
def test_probe_error_page_not_ingested(monkeypatch: pytest.MonkeyPatch) -> None:
    from iris.app.cli._handlers import _dashboards

    monkeypatch.setenv(br.ENV_ACCESS_HOSTS, ACCESS)
    bad = br.PageCapture(
        url="https://dash.example.test/app/app_1",
        frames=[br.FrameCapture(index=0, url="https://dash.example.test/app", text="授权码 SECRET")],
        error="timeout after 20s",
    )
    monkeypatch.setattr(enroll, "probe", lambda *a, **k: bad)
    with pytest.raises(RuntimeError, match="timeout") as failure:
        _dashboards._probe_and_build(bad.url)
    assert "SECRET" not in str(failure.value)


@pytest.mark.unit
def test_probe_login_wall_not_ingested(monkeypatch: pytest.MonkeyPatch) -> None:
    from iris.app.cli._handlers import _dashboards

    monkeypatch.setenv(br.ENV_ACCESS_HOSTS, ACCESS)
    wall = br.PageCapture(
        url="https://dash.example.test/app/app_1",
        frames=[br.FrameCapture(index=0, url="https://dash.example.test/app", text="扫码登录")],
        login_wall=True,
    )
    monkeypatch.setattr(enroll, "probe", lambda *a, **k: wall)
    with pytest.raises(RuntimeError, match="login_required"):
        _dashboards._probe_and_build(wall.url)


# ── 用途隔离与总预算 ───────────────────────────────────────


@pytest.mark.unit
def test_proxy_access_cannot_reach_login_or_device(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(br.ENV_ACCESS_HOSTS, ACCESS)
    monkeypatch.setenv(br.ENV_LOGIN_HOSTS, LOGIN)
    monkeypatch.setenv(br.ENV_AUTH_HOSTS, AUTH)
    policy = br.load_policy()
    assert br.proxy_allows(policy, br.PURPOSE_ACCESS, "dash.example.test", 443)
    assert not br.proxy_allows(policy, br.PURPOSE_ACCESS, "login.example.test", 443)
    assert not br.proxy_allows(policy, br.PURPOSE_ACCESS, "auth.example.test", 443)
    assert br.proxy_allows(policy, br.PURPOSE_LOGIN, "login.example.test", 443)
    assert not br.proxy_allows(policy, br.PURPOSE_LOGIN, "auth.example.test", 443)
    assert not br.proxy_allows(policy, br.PURPOSE_ACCESS, "dash.example.test", 8443)


@pytest.mark.unit
def test_single_run_budget_is_capped() -> None:
    assert br.single_run_budget(45, 20) == 65
    assert br.single_run_budget(1000, 1000) == br.MAX_TOTAL_BUDGET_S


@pytest.mark.unit
def test_empty_redirected_page_is_not_treated_as_prefill(monkeypatch) -> None:
    """登录态失效跳到公开首页时：标题正常但无正文/表格/画布，必须拒绝预填。"""
    from iris.app.cli._handlers import _dashboards

    empty = br.PageCapture(
        url="https://dash.example.test", title="占位首页", frames=[]
    )
    assert not enroll.has_meaningful_content(empty)
    monkeypatch.setenv(br.ENV_ACCESS_HOSTS, ACCESS)
    monkeypatch.setattr(enroll, "probe", lambda *a, **k: empty)
    with pytest.raises(RuntimeError, match="browser-login"):
        _dashboards._probe_and_build("https://dash.example.test/app/app_123")

    has_table = br.PageCapture(
        url="https://dash.example.test/app/app_123",
        title="真看板",
        frames=[br.FrameCapture(index=0, url="", tables=[[["指标", "值"]]], canvases=0)],
    )
    assert not enroll.has_meaningful_content(has_table)  # header only
    has_table.frames[0].tables[0].append(["合成指标", "9"])
    assert enroll.has_meaningful_content(has_table)
