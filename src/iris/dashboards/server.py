"""Resident browser with a same-user socket, not a remote-control endpoint.

One persistent, dedicated context owns the interactive login tab and bounded
capture tabs. Network traffic uses the fixed, exact ACCESS ∪ LOGIN policy;
RPC capture only accepts ACCESS URLs and only extracts ACCESS-origin frames.
RPC never writes captured data or handles login credentials.
"""
from __future__ import annotations

import asyncio
import ctypes
import hashlib
import json
import math
import os
import signal
import socket
import stat
import struct
import sys
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from iris.core.exceptions import IrisRuntimeError
from iris.core.locks import FileLock, FileLockError
from iris.dashboards import browser as br
from iris.utils.paths import get_project_root

DEFAULT_RESIDENT_PROFILE = br.DEFAULT_PROFILE.with_name("browser-profile-resident")
_MAX_REQUEST = 16 * 1024
_MAX_RESPONSE = 8 * 1024 * 1024
_MAX_CAPTURES = 3
_MAX_PEERS = 16
_RPC_TIMEOUT = 3.0
_REPLY_GRACE = 3.0
_HEADER = struct.Struct("!I")


class BrowserServerError(IrisRuntimeError):
    """Resident-browser startup or RPC failed."""


@dataclass(frozen=True)
class ServerInfo:
    headed: bool


def _socket_dir() -> Path:
    # Deliberately short, because Darwin sockaddr_un.sun_path is 104 bytes.
    key = hashlib.sha256(os.fsencode(get_project_root().resolve())).hexdigest()[:20]
    return Path("/tmp") / f"iris-db-{os.getuid()}-{key}"


def _check_private(path: Path, *, directory: bool) -> None:
    status = path.lstat()
    expected_type = stat.S_ISDIR if directory else stat.S_ISSOCK
    expected_mode = 0o700 if directory else 0o600
    if (not expected_type(status.st_mode) or status.st_uid != os.getuid()
            or stat.S_IMODE(status.st_mode) != expected_mode):
        raise BrowserServerError("常驻浏览器 RPC 路径或权限不安全")


def _make_socket_dir() -> Path:
    path = _socket_dir()
    path.mkdir(mode=0o700, exist_ok=True)
    _check_private(path, directory=True)
    return path


def _same_user(peer: Any) -> bool:
    if peer is None:
        return False
    try:
        if sys.platform.startswith("linux"):
            size = struct.calcsize("iII")
            _, uid, _ = struct.unpack("iII", peer.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, size))
            return uid == os.getuid()
        if sys.platform == "darwin" or "bsd" in sys.platform:
            uid, gid = ctypes.c_uint(), ctypes.c_uint()
            getpeereid = ctypes.CDLL(None).getpeereid
            return getpeereid(peer.fileno(), ctypes.byref(uid), ctypes.byref(gid)) == 0 and uid.value == os.getuid()
    except (OSError, AttributeError, ValueError, struct.error):
        pass
    return False


def _bounded_size(header: bytes, limit: int) -> int:
    (size,) = _HEADER.unpack(header)
    if not 0 < size <= limit:
        raise BrowserServerError("常驻浏览器 RPC 消息长度无效")
    return size


def _pack(payload: dict[str, Any], limit: int) -> bytes:
    data = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(data) > limit:
        raise BrowserServerError("常驻浏览器 RPC 消息超过大小限制")
    return _HEADER.pack(len(data)) + data


def _unpack(data: bytes) -> dict[str, Any]:
    message = json.loads(data)
    if not isinstance(message, dict):
        raise BrowserServerError("常驻浏览器 RPC 消息格式无效")
    return message


def _set_deadline(peer: socket.socket, deadline: float) -> None:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    peer.settimeout(remaining)


def _recv(peer: socket.socket, size: int, deadline: float) -> bytes:
    result = bytearray()
    while len(result) < size:
        _set_deadline(peer, deadline)
        chunk = peer.recv(min(size - len(result), 65536))
        if not chunk:
            raise BrowserServerError("常驻浏览器 RPC 连接提前关闭")
        result.extend(chunk)
    return bytes(result)


def _rpc(message: dict[str, Any], *, timeout: float = _RPC_TIMEOUT) -> dict[str, Any] | None:
    directory = _socket_dir()
    address = directory / "rpc.sock"
    try:
        _check_private(directory, directory=True)
        _check_private(address, directory=False)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise BrowserServerError("无法读取常驻浏览器 RPC 路径") from exc
    deadline = time.monotonic() + timeout
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
            _set_deadline(peer, deadline)
            try:
                peer.connect(os.fspath(address))
            except (FileNotFoundError, ConnectionRefusedError):
                return None  # No listener, possibly a socket left after a crash.
            if not _same_user(peer):
                raise BrowserServerError("无法确认常驻浏览器 RPC 属于当前用户")
            _set_deadline(peer, deadline)
            peer.sendall(_pack(message, _MAX_REQUEST))
            size = _bounded_size(_recv(peer, _HEADER.size, deadline), _MAX_RESPONSE)
            reply = _unpack(_recv(peer, size, deadline))
    except (OSError, ValueError, RecursionError) as exc:
        raise BrowserServerError("常驻浏览器 RPC 通信失败") from exc
    if reply.get("ok") is not True:
        raise BrowserServerError("常驻浏览器拒绝了 RPC 请求")
    return reply


def running() -> ServerInfo | None:
    reply = _rpc({"op": "status"})
    if reply is None:
        return None
    if type(reply.get("headed")) is not bool:
        raise BrowserServerError("常驻浏览器状态响应无效")
    return ServerInfo(headed=reply["headed"])


def stop() -> bool:
    """Request graceful stop; never signals a PID from a file."""
    return _rpc({"op": "stop"}) is not None


def _capture_fields(message: dict[str, Any]) -> tuple[str, int, list[str], float]:
    url = message.get("url")
    wait_ms = message.get("wait_ms")
    clicks = message.get("clicks")
    timeout_s = message.get("timeout_s")
    if not isinstance(url, str) or not 0 < len(url) <= 4096:
        raise BrowserServerError("看板 URL 不合法")
    if type(wait_ms) is not int or not 0 <= wait_ms <= 60_000:
        raise BrowserServerError("等待时长不合法")
    if (not isinstance(clicks, list) or len(clicks) > 8 or any(
        not isinstance(label, str) or not 0 < len(label) <= 128 for label in clicks
    )):
        raise BrowserServerError("看板交互参数不合法")
    if (not isinstance(timeout_s, (float, int)) or isinstance(timeout_s, bool)
            or not 0 < timeout_s <= br.MAX_TOTAL_BUDGET_S):
        raise BrowserServerError("抓取时长不合法")
    return url, wait_ms, clicks, float(timeout_s)


def _error(url: str, reason: str, *, login_wall: bool = False) -> br.PageCapture:
    return br.PageCapture(url=br.redact_url(url), error=reason, login_wall=login_wall)


def capture_via_server(url: str, *, wait_ms: int = 8_000, clicks: list[str] | None = None,
                       timeout_s: float = br.DEFAULT_TIMEOUT_S) -> br.PageCapture | None:
    """None means no listening server. Do not fall back after an RPC failure."""
    budget = float(min(timeout_s, br.MAX_TOTAL_BUDGET_S))
    if not math.isfinite(budget) or budget <= 0:
        budget = 0
    message = {"op": "capture", "url": url, "wait_ms": wait_ms,
               "clicks": [] if clicks is None else clicks, "timeout_s": budget}
    try:
        reply = _rpc(message, timeout=budget + _REPLY_GRACE)
        if reply is None:
            return None
        fields = dict(reply["capture"])
        fields["frames"] = [br.FrameCapture(**frame) for frame in fields["frames"]]
        return br.PageCapture(**fields)
    except (BrowserServerError, OSError, ValueError, KeyError, TypeError, RecursionError):
        return _error(url, "server_unavailable: 常驻浏览器请求失败，未启动备用浏览器")


def _exact_policy() -> br.Policy:
    policy = br.load_policy()
    if not policy.access or any(host.startswith(".") or "*" in host
                                for host in policy.access | policy.login | policy.device):
        raise BrowserServerError("常驻浏览器需要访问主机；白名单必须使用精确主机名")
    return br.Policy(access=policy.access, login=policy.login)


class _Service:
    def __init__(self, context: Any, policy: br.Policy, headed: bool, closing: asyncio.Event):
        self.context = context
        self.policy = policy
        self.access_only = br.Policy(access=policy.access, allow_ports=policy.allow_ports,
                                     allow_http=policy.allow_http)
        self.headed = headed
        self.closing = closing
        self.slots = asyncio.Semaphore(_MAX_CAPTURES)
        self.peers: set[asyncio.Task[Any]] = set()

    async def capture(self, message: dict[str, Any]) -> br.PageCapture:
        url, wait_ms, clicks, timeout = _capture_fields(message)
        try:
            url = br.ensure_allowed_url(url, br.PURPOSE_ACCESS, self.access_only)
        except br.OriginNotAllowed:
            return _error(url, "origin_not_allowed")
        try:
            async with asyncio.timeout(timeout), self.slots:
                return await self._read_tab(url, wait_ms, clicks)
        except TimeoutError:
            return _error(url, "timeout: 常驻浏览器抓取超过时限")
        except Exception:  # Browser exception strings can contain private URLs.
            return _error(url, "server_capture_failed")

    async def _read_tab(self, url: str, wait_ms: int, clicks: list[str]) -> br.PageCapture:
        page = await self.context.new_page()
        try:
            captured = await br._capture_page(page, url, clicks=clicks, wait_ms=wait_ms, policy=self.access_only)
            login = captured.login_wall or (
                not self.access_only.allows_url(captured.url)
                and self.policy.allows_url(captured.url, br.PURPOSE_LOGIN)
            )
            if login:
                return _error(url, "login_required: 请在常驻窗口中登录", login_wall=True)
            if not self.access_only.allows_url(captured.url):
                return _error(url, "origin_not_allowed_after_redirect")
            if captured.error:
                reason = br.capture_state(captured)
                return _error(url, reason)
            return captured
        finally:
            try:
                await asyncio.wait_for(page.close(), timeout=1.0)
            except Exception:
                pass

    async def _dispatch(self, message: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        op = message.get("op")
        if op == "status" and set(message) == {"op"}:
            return {"ok": True, "headed": self.headed}, False
        if op == "stop" and set(message) == {"op"}:
            return {"ok": True}, True
        if op == "capture" and set(message) == {"op", "url", "wait_ms", "clicks", "timeout_s"}:
            captured = await self.capture(message)
            return {"ok": True, "capture": asdict(captured)}, False
        raise BrowserServerError("不支持的常驻浏览器 RPC")

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        task = asyncio.current_task()
        assert task is not None
        stopping = False
        try:
            if (self.closing.is_set() or len(self.peers) >= _MAX_PEERS
                    or not _same_user(writer.get_extra_info("socket"))):
                return
            self.peers.add(task)
            try:
                async with asyncio.timeout(_RPC_TIMEOUT):
                    header = await reader.readexactly(_HEADER.size)
                    size = _bounded_size(header, _MAX_REQUEST)
                    request = _unpack(await reader.readexactly(size))
                reply, stopping = await self._dispatch(request)
                data = _pack(reply, _MAX_RESPONSE)
            except (BrowserServerError, ValueError, RecursionError, TimeoutError, asyncio.IncompleteReadError):
                data = _pack({"ok": False}, _MAX_RESPONSE)
            writer.write(data)
            await asyncio.wait_for(writer.drain(), _REPLY_GRACE)
        except (OSError, TimeoutError):
            pass
        finally:
            if stopping:
                self.closing.set()
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
            except (OSError, TimeoutError):
                pass
            finally:
                self.peers.discard(task)

    async def cancel_peers(self) -> None:
        tasks = tuple(self.peers)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=2.0)


def _clear_stale_socket(address: Path) -> None:
    try:
        _check_private(address, directory=False)
    except FileNotFoundError:
        return
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
        peer.settimeout(0.5)
        try:
            peer.connect(os.fspath(address))
        except ConnectionRefusedError:
            address.unlink()
            return
    raise BrowserServerError("常驻浏览器已运行")


async def _serve_context(context: Any, policy: br.Policy, headed: bool,
                         start_url: str, address: Path) -> int:
    closing = asyncio.Event()
    loop = asyncio.get_running_loop()
    service = _Service(context, policy, headed, closing)
    original = {}
    listener: asyncio.AbstractServer | None = None
    context.on("close", lambda _: closing.set())
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            original[sig] = signal.getsignal(sig)
            loop.add_signal_handler(sig, closing.set)
        await br._install_ws_blocker(context)
        if start_url:
            page = context.pages[0] if context.pages else await context.new_page()
            try:
                await page.goto(start_url, wait_until="commit", timeout=45_000)
            except Exception:
                # Keep the native browser available for manual navigation.
                if closing.is_set():
                    return 0
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as endpoint:
            endpoint.bind(os.fspath(address))
            try:
                address.chmod(0o600)
                endpoint.listen(_MAX_PEERS)
                listener = await asyncio.start_unix_server(service.handle, sock=endpoint)
                print("Iris 常驻浏览器已启动；需要登录时请在原生窗口操作。", flush=True)
                await closing.wait()
            finally:
                closing.set()
                if listener is not None:
                    listener.close()
                await service.cancel_peers()
                if listener is not None:
                    await listener.wait_closed()
                address.unlink(missing_ok=True)
        return 0
    finally:
        for sig, previous in original.items():
            loop.remove_signal_handler(sig)
            signal.signal(sig, previous)


async def serve(*, headed: bool = True, profile: Path | None = None, start_url: str = "") -> int:
    """Manually controlled browser; no idle or absolute session timeout."""
    policy = _exact_policy()
    if start_url:
        try:
            start_url = br.ensure_allowed_url(start_url, br.PURPOSE_LOGIN, policy)
        except br.OriginNotAllowed as exc:
            raise BrowserServerError("起始页不在登录或访问白名单内") from exc
    try:
        address = _make_socket_dir() / "rpc.sock"
        with FileLock(address.parent / "serve", blocking=False), FileLock(br._browser_lock(), blocking=False):
            _clear_stale_socket(address)
            async with br._require_playwright()() as pw:
                proxy = br.AllowlistProxy(policy, br.PURPOSE_LOGIN)
                thread = threading.Thread(target=proxy.serve_forever, daemon=True)
                thread.start()
                context = None
                try:
                    context = await br._launch(
                        pw, profile or DEFAULT_RESIDENT_PROFILE, headed=headed, policy=policy,
                        proxy_port=proxy.address_port, native_viewport=headed,
                    )
                    return await _serve_context(context, policy, headed, start_url, address)
                finally:
                    try:
                        if context is not None:
                            await asyncio.wait_for(context.close(), timeout=5.0)
                    finally:
                        proxy.shutdown()
                        proxy.server_close()
                        thread.join(timeout=1.0)
    except FileLockError as exc:
        raise BrowserServerError("已有常驻浏览器或正在进行一次性浏览器操作") from exc
    except (OSError, br.BrowserError, br.BrowserUnavailable, TimeoutError) as exc:
        raise BrowserServerError("常驻浏览器启动或关闭失败") from exc
