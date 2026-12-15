"""进程内热缓存测试：模拟时钟 + 合成数据，不触网、不落盘。"""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from iris.dashboards.adapters import Snapshot, Unreadable
from iris.dashboards import session_cache as sc
from iris.dashboards.session_cache import (
    ENV_AUTH_STATE,
    ENV_ENABLE,
    ENV_SHARED_MODE,
    CacheKey,
    SessionCache,
    auth_generation,
    cacheable,
    fetch_cached,
    host_of,
    is_enabled,
    make_key,
    url_hash,
)

URL = "https://example.internal/app/x"


class FakeClock:
    def __init__(self, start: float = 0.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _snapshot(tag: str = "示例", tables=None) -> Snapshot:
    return Snapshot(
        dashboard_id="demo-app1",
        url=URL,
        title=f"示例看板-{tag}",
        source="demo",
        tables=(
            [[["科目", "值"], ["示例率", "1"]]] if tables is None else tables
        ),
        text="示例正文",
    )


def _record(url: str = URL, readable: str = "true", status: str = "active"):
    return SimpleNamespace(
        id="demo-app1", url=url, access_readable=readable, status=status
    )


def _key(**overrides: str) -> CacheKey:
    base = dict(
        dashboard_id="demo-app1",
        url_hash=url_hash(URL),
        host="example.internal",
        auth="g1",
        status="active",
    )
    base.update(overrides)
    return CacheKey(**base)


@pytest.fixture
def safe_env(monkeypatch):
    monkeypatch.setenv(ENV_ENABLE, "1")
    monkeypatch.setenv(ENV_AUTH_STATE, "g1")
    monkeypatch.setattr(sc, "origin_allowed", lambda url: True)
    return monkeypatch


# ── 启用与安全前提 ──────────────────────────────────────────────


@pytest.mark.unit
def test_disabled_by_default_bypasses(monkeypatch) -> None:
    monkeypatch.delenv(ENV_ENABLE, raising=False)
    assert is_enabled() is False
    calls: list[int] = []

    def _fetch(record):
        calls.append(1)
        return _snapshot()

    for _ in range(2):
        fetch_cached(_record(), fetch=_fetch)
    assert len(calls) == 2


@pytest.mark.unit
def test_shared_mode_forces_disable(safe_env) -> None:
    safe_env.setenv(ENV_SHARED_MODE, "1")
    assert is_enabled() is False


@pytest.mark.unit
def test_without_auth_generation_cache_is_bypassed_by_design(monkeypatch) -> None:
    monkeypatch.setenv(ENV_ENABLE, "1")
    monkeypatch.delenv(ENV_AUTH_STATE, raising=False)
    monkeypatch.setattr(sc, "origin_allowed", lambda url: True)
    assert auth_generation() == ""
    assert make_key(_record()) is None
    assert cacheable(_record()) is False

    calls: list[int] = []
    store = SessionCache(ttl=300, clock=FakeClock())

    def _fetch(record):
        calls.append(1)
        return _snapshot()

    fetch_cached(_record(), fetch=_fetch, cache=store)
    fetch_cached(_record(), fetch=_fetch, cache=store)
    assert len(calls) == 2
    assert store.stats()["size"] == 0


@pytest.mark.unit
def test_origin_revoked_returns_no_cache_and_purges_host(safe_env) -> None:
    store = SessionCache(ttl=300, clock=FakeClock())
    assert fetch_cached(_record(), fetch=lambda r: _snapshot("old"), cache=store)
    assert store.stats()["size"] == 1

    safe_env.setattr(sc, "origin_allowed", lambda url: False)  # 运行中撤销
    fresh = fetch_cached(_record(), fetch=lambda r: _snapshot("new"), cache=store)
    assert fresh.title.endswith("new")
    assert store.stats()["size"] == 0  # 该 host 旧条目被清掉


@pytest.mark.unit
def test_unreadable_record_bypasses_cache(safe_env) -> None:
    store = SessionCache(ttl=300, clock=FakeClock())
    fetch_cached(_record(), fetch=lambda r: _snapshot(), cache=store)
    calls: list[int] = []

    def _fetch(record):
        calls.append(1)
        return _snapshot("x")

    fetch_cached(_record(readable="false"), fetch=_fetch, cache=store)
    assert len(calls) == 1
    assert store.stats()["size"] == 0


# ── 命中 / 过期 ─────────────────────────────────────────────────


@pytest.mark.unit
def test_hit_within_ttl_then_expire(safe_env) -> None:
    clock = FakeClock()
    store = SessionCache(ttl=300, max_entries=8, clock=clock)
    calls: list[int] = []

    def _fetch(record):
        calls.append(1)
        return _snapshot(f"v{len(calls)}")

    first = fetch_cached(_record(), fetch=_fetch, cache=store)
    second = fetch_cached(_record(), fetch=_fetch, cache=store)
    assert first is second
    assert len(calls) == 1

    clock.advance(301)
    third = fetch_cached(_record(), fetch=_fetch, cache=store)
    assert third is not first
    assert len(calls) == 2
    assert store.stats()["size"] == 1


@pytest.mark.unit
def test_entry_removed_on_expired_get() -> None:
    clock = FakeClock()
    store = SessionCache(ttl=10, clock=clock)
    store.put(_key(), _snapshot())
    clock.advance(11)
    assert store.get(_key()) is None
    assert store.stats()["size"] == 0


# ── 键的完整性 ──────────────────────────────────────────────────


@pytest.mark.unit
def test_url_change_with_same_host_and_id_misses(safe_env) -> None:
    store = SessionCache(ttl=300, clock=FakeClock())
    fetch_cached(_record(url=f"{URL}?v=1"), fetch=lambda r: _snapshot("old"), cache=store)

    calls: list[int] = []

    def _fetch(record):
        calls.append(1)
        return _snapshot("new")

    out = fetch_cached(_record(url=f"{URL}?v=2"), fetch=_fetch, cache=store)
    assert out.title.endswith("new")
    assert len(calls) == 1
    assert store.stats()["size"] == 2


@pytest.mark.unit
def test_status_and_selection_and_workspace_are_keyed(safe_env) -> None:
    store = SessionCache(ttl=300, clock=FakeClock())
    store.put(_key(status="active"), _snapshot("a"))
    assert store.get(_key(status="stale")) is None

    store.put(_key(selection="view=report"), _snapshot("b"))
    assert store.get(_key(selection="view=board")) is None
    assert store.get(_key(selection="view=report")) is not None

    store.put(_key(workspace="ws-a"), _snapshot("c"))
    assert store.get(_key(workspace="ws-b")) is None


@pytest.mark.unit
def test_auth_generation_change_invalidates(safe_env) -> None:
    store = SessionCache(ttl=300, clock=FakeClock())
    fetch_cached(_record(), fetch=lambda r: _snapshot("old"), cache=store)
    assert store.get(make_key(_record())) is not None

    safe_env.setenv(ENV_AUTH_STATE, "g2")  # 登录/撤权后自增
    assert make_key(_record()).auth == "g2"
    assert store.get(make_key(_record())) is None


@pytest.mark.unit
def test_host_parsing_and_url_hash_are_stable() -> None:
    assert host_of(URL) == "example.internal"
    assert host_of("https://EXAMPLE.internal/a") == "example.internal"
    assert host_of("") == ""
    assert url_hash(URL) == url_hash(URL)
    assert url_hash(URL) != url_hash(URL + "?v=2")


# ── 不缓存错误与空表 ────────────────────────────────────────────


@pytest.mark.unit
def test_empty_tables_are_not_cached() -> None:
    store = SessionCache(ttl=300, clock=FakeClock())
    assert store.put(_key(), _snapshot(tables=[])) is False
    assert not store.put(_key(), _snapshot(tables=[[["示例", "金额"]]]))
    assert store.stats()["size"] == 0


@pytest.mark.unit
def test_errors_are_not_cached() -> None:
    store = SessionCache(ttl=300, clock=FakeClock())
    assert store.put(_key(), Unreadable("login_required")) is False
    assert store.put(_key(), "not a snapshot") is False
    assert store.put(_key(), None) is False
    assert store.stats()["size"] == 0


@pytest.mark.unit
def test_failed_fetch_is_retried(safe_env) -> None:
    store = SessionCache(ttl=300, clock=FakeClock())
    calls: list[int] = []

    def _fetch(record):
        calls.append(1)
        return Unreadable("timeout")

    fetch_cached(_record(), fetch=_fetch, cache=store)
    fetch_cached(_record(), fetch=_fetch, cache=store)
    assert len(calls) == 2
    assert store.stats()["size"] == 0


# ── 容量与并发 ──────────────────────────────────────────────────


@pytest.mark.unit
def test_capacity_is_bounded() -> None:
    clock = FakeClock()
    store = SessionCache(ttl=300, max_entries=2, clock=clock)
    for index in range(3):
        clock.advance(1)
        store.put(_key(dashboard_id=f"d{index}"), _snapshot(str(index)))
    assert store.stats()["size"] == 2
    assert store.get(_key(dashboard_id="d0")) is None


@pytest.mark.unit
def test_concurrent_access_is_thread_safe(safe_env) -> None:
    store = SessionCache(ttl=300, max_entries=8, clock=FakeClock())
    errors: list[BaseException] = []

    def worker(index: int) -> None:
        try:
            for step in range(50):
                store.put(_key(dashboard_id=f"d{index}"), _snapshot(str(step)))
                store.get(_key(dashboard_id=f"d{index}"))
                store.stats()
        except BaseException as exc:  # noqa: BLE001 - 测试要捕获任何异常
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert store.stats()["size"] <= 8


@pytest.mark.unit
def test_stats_report_memory_only(safe_env) -> None:
    store = SessionCache(ttl=300, clock=FakeClock())
    store.put(_key(), _snapshot())
    stats = store.stats()
    assert stats["persistent"] is False
    assert stats["enabled"] is True
    assert stats["size"] == 1


@pytest.mark.unit
def test_module_singleton_exists_and_is_clearable(safe_env) -> None:
    assert isinstance(sc.CACHE, SessionCache)
    assert sc.CACHE.clear() >= 0


@pytest.mark.unit
def test_with_auth_present_but_origin_allowed_false_it_still_bypasses(safe_env) -> None:
    safe_env.setattr(sc, "origin_allowed", lambda url: False)
    assert cacheable(_record()) is False


@pytest.mark.unit
def test_source_dir_is_keyed_and_falls_back_to_env(safe_env, tmp_path) -> None:
    safe_env.setenv("IRIS_WORK_DOCS_DIR", str(tmp_path / "A"))
    key_a = make_key(_record())
    assert key_a is not None and key_a.source_dir.endswith("A")

    safe_env.setenv("IRIS_WORK_DOCS_DIR", str(tmp_path / "B"))
    key_b = make_key(_record())
    assert key_b is not None and key_b.source_dir.endswith("B")
    assert key_a != key_b  # 换数据源目录不共享缓存
