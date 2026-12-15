"""Resident browser tests use Unix RPC and a fake context; no live websites."""
from __future__ import annotations

import asyncio
import socket
import stat
import tempfile
from pathlib import Path

import pytest

from iris.dashboards import browser as br
from iris.dashboards import server as srv


@pytest.fixture
def rpc_dir(monkeypatch):
    # pytest tmp_path can exceed Darwin's AF_UNIX sockaddr path limit.
    with tempfile.TemporaryDirectory(prefix='iris-rpc-test-', dir='/tmp') as directory:
        path = Path(directory)
        monkeypatch.setattr(srv, '_socket_dir', lambda: path)
        yield path


class _Page:
    closed = False

    async def close(self):
        self.closed = True


class _Context:
    def __init__(self):
        self.anchor = _Page()
        self.pages = [self.anchor]
        self.callbacks = {}

    def on(self, event, callback):
        self.callbacks[event] = callback

    async def new_page(self):
        page = _Page()
        self.pages.append(page)
        return page


@pytest.mark.integration
@pytest.mark.asyncio
async def test_rpc_multiple_captures_and_manual_stop(monkeypatch, rpc_dir):
    address = rpc_dir / 'rpc.sock'
    context = _Context()
    policy = br.Policy(access=frozenset({'dash.example.test'}), login=frozenset({'sso.example.test'}))
    seen = []

    async def capture(page, url, *, clicks, wait_ms, policy):
        assert page is not context.anchor and page in context.pages
        assert policy.access == frozenset({'dash.example.test'}) and not policy.login
        seen.append((url, clicks, wait_ms))
        if url.endswith('/sso'):
            return br.PageCapture('https://sso.example.test/login?private', title='credential-page', login_wall=True)
        return br.PageCapture(url, frames=[br.FrameCapture(0, url, text='synthetic')])

    monkeypatch.setattr(br, '_capture_page', capture)
    assert srv.running() is None
    task = asyncio.create_task(srv._serve_context(context, policy, True, '', address))
    try:
        async with asyncio.timeout(3):
            while not address.exists() or stat.S_IMODE(address.stat().st_mode) != 0o600:
                await asyncio.sleep(.01)
        assert await asyncio.to_thread(srv.running) == srv.ServerInfo(headed=True)
        first, second = await asyncio.gather(*[
            asyncio.to_thread(srv.capture_via_server, f'https://dash.example.test/{n}',
                              clicks=['demo'], wait_ms=100, timeout_s=2)
            for n in ('first', 'second')
        ])
        assert first and second and first.text == second.text == 'synthetic'
        assert len(seen) == 2 and all(clicks == ['demo'] and delay == 100 for _, clicks, delay in seen)
        assert not context.anchor.closed and all(p.closed for p in context.pages[1:])
        blocked = await asyncio.to_thread(srv.capture_via_server, 'https://sso.example.test/secret')
        assert blocked and blocked.error == 'origin_not_allowed' and len(seen) == 2
        login = await asyncio.to_thread(srv.capture_via_server, 'https://dash.example.test/sso')
        assert login and login.login_wall and not login.title and not login.frames
        with pytest.raises(srv.BrowserServerError):
            await asyncio.to_thread(srv._rpc, {'op': 'evaluate', 'code': 'not allowed'})
        assert await asyncio.to_thread(srv.stop)
        assert await asyncio.wait_for(task, 3) == 0
        assert not address.exists() and srv.running() is None
        assert list(rpc_dir.iterdir()) == []  # no captures or runtime metadata on disk
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


@pytest.mark.integration
def test_rpc_unsafe_path_does_not_fall_back(rpc_dir):
    address = rpc_dir / 'rpc.sock'
    address.symlink_to('/tmp/does-not-exist')
    with pytest.raises(srv.BrowserServerError):
        srv.running()
    with pytest.raises(srv.BrowserServerError):
        srv.stop()
    cap = srv.capture_via_server('https://dash.example.test/private')
    assert cap and cap.error.startswith('server_unavailable') and cap.url == 'https://dash.example.test'
    assert address.is_symlink()


@pytest.mark.integration
def test_stale_owned_socket_absent_and_cleaned(rpc_dir):
    address = rpc_dir / 'rpc.sock'
    with socket.socket(socket.AF_UNIX) as peer:
        peer.bind(str(address))
        address.chmod(0o600)
    assert srv.capture_via_server('https://dash.example.test/board') is None
    assert srv.stop() is False
    srv._clear_stale_socket(address)
    assert not address.exists()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_rpc_fails_closed_when_peer_not_authenticated(monkeypatch, rpc_dir):
    address = rpc_dir / 'rpc.sock'
    accepted = asyncio.Event()

    async def reject(reader, writer):
        try:
            await reader.read()
        finally:
            writer.close()
            await writer.wait_closed()
            accepted.set()

    listener = await asyncio.start_unix_server(reject, path=str(address))
    address.chmod(0o600)
    monkeypatch.setattr(srv, '_same_user', lambda _: False)
    try:
        result = await asyncio.to_thread(srv.capture_via_server, 'https://dash.example.test/board')
        assert result and result.error.startswith('server_unavailable')
        with pytest.raises(srv.BrowserServerError, match='当前用户'):
            await asyncio.to_thread(srv.stop)
        await asyncio.wait_for(accepted.wait(), 1)
    finally:
        listener.close()
        await listener.wait_closed()


@pytest.mark.unit
@pytest.mark.asyncio
async def test_loading_shell_is_not_success(monkeypatch):
    url = 'https://dash.example.test/board'
    policy = br.Policy(access=frozenset({'dash.example.test'}))

    class LoadingPage:
        async def goto(self, *_args, **_kwargs):
            pass

        wait_for_load_state = wait_for_timeout = goto

    page = LoadingPage()
    page.url = url

    async def collect(*_args):
        return br.PageCapture(url, frames=[br.FrameCapture(0, url, text='正在打开分享\n\n正在准备预览内容')])

    monkeypatch.setattr(br, '_collect', collect)
    result = await br._capture_page(page, url, clicks=[], wait_ms=0, policy=policy)
    assert not result.ok and not result.login_wall
    assert result.error.startswith('preview_pending:') and not result.frames


@pytest.mark.unit
def test_exact_policy_rejects_wildcards(monkeypatch):
    monkeypatch.setattr(br, 'load_policy', lambda: br.Policy(
        access=frozenset({'dash.example.test'}), login=frozenset({'.example.test'}),
    ))
    with pytest.raises(srv.BrowserServerError, match='精确'):
        srv._exact_policy()


@pytest.mark.unit
@pytest.mark.parametrize('patch', [{'wait_ms': True}, {'clicks': [42]}, {'timeout_s': 0}, {'timeout_s': float('nan')}])
def test_validate_capture(patch):
    message = {'url': 'https://dash.example.test/board', 'wait_ms': 1, 'clicks': [], 'timeout_s': 1}
    with pytest.raises(srv.BrowserServerError):
        srv._capture_fields(message | patch)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_capture_concurrency_and_deadline(monkeypatch):
    context = _Context()
    policy = br.Policy(access=frozenset({'dash.example.test'}))
    service = srv._Service(context, policy, True, asyncio.Event())
    started = asyncio.Event()
    gate = asyncio.Event()
    calls = []

    async def slow(page, url, **_):
        calls.append(page)
        if len(calls) == 3:
            started.set()
        await gate.wait()
        return br.PageCapture(url)

    monkeypatch.setattr(br, '_capture_page', slow)
    msg = {'url': 'https://dash.example.test/board', 'wait_ms': 0, 'clicks': [], 'timeout_s': 2}
    tasks = [asyncio.create_task(service.capture(msg)) for _ in range(3)]
    try:
        await asyncio.wait_for(started.wait(), 1)
        fourth = await service.capture(msg | {'timeout_s': .02})
        assert fourth.error.startswith('timeout') and len(calls) == 3
    finally:
        gate.set()
        await asyncio.gather(*tasks)
    assert all(page.closed for page in calls) and not context.anchor.closed
