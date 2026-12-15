"""基于 playwright 的看板抓取。

安全模型（三层，全部 fail closed）：

1. **启动期**：``--host-resolver-rules`` 只解析获批主机，其余 ``~NOTFOUND``
2. **每请求**：``context.route`` 对每个请求（含重定向每一跳）判定，非获批即 abort
3. **事后**：最终 URL 不在获批集合则整页作废

其余约束：

- 只允许 https + 默认端口 443；拒绝内嵌凭据、异常 URL
- 访问 / 登录 / 设备授权三套主机策略，互不复用
- 不关闭反自动化检测、不开调试端口、不读取或导出 cookie、不自动点授权
- srcdoc / about:blank 只有**父 frame 获批**时才提取
- 错误信息只保留 scheme+host，不泄露路径与查询
- 抓取体量有上限（文本 / 表格行 / 单元格长度）
"""

from __future__ import annotations

import asyncio
import os
import socket
import socketserver
import threading
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit, urlunsplit

from iris.core.exceptions import IrisRuntimeError
from iris.core.locks import FileLock, FileLockError

DEFAULT_PROFILE = Path.home() / ".iris" / "browser-profile"
DEFAULT_TIMEOUT_S = 20.0
LOGIN_TIMEOUT_S = 180.0

ENV_ACCESS_HOSTS = "IRIS_DASHBOARD_ALLOWED_HOSTS"
ENV_LOGIN_HOSTS = "IRIS_DASHBOARD_LOGIN_HOSTS"
ENV_AUTH_HOSTS = "IRIS_DASHBOARD_AUTH_HOSTS"
ENV_LOGIN_URLS = "IRIS_DASHBOARD_LOGIN_URLS"
#: 浏览器通道：chrome（系统 Chrome）/ chromium（Playwright 自带）/ msedge 等
ENV_BROWSER_CHANNEL = "IRIS_DASHBOARD_BROWSER_CHANNEL"
#: 自定义浏览器可执行文件（例如套了 Iris 图标的独立 Chromium）
ENV_BROWSER_EXECUTABLE = "IRIS_DASHBOARD_BROWSER_EXECUTABLE"

PURPOSE_ACCESS = "access"
PURPOSE_LOGIN = "login"
PURPOSE_DEVICE = "device"

DEFAULT_ALLOWED_PORTS: frozenset[int | None] = frozenset({None, 443})
#: 单次抓取总预算上限（锁等待 + 导航），防止锁与超时叠加成无限等待
MAX_TOTAL_BUDGET_S = 90.0
_LOGIN_PATH_HINTS: tuple[str, ...] = ("/login", "/signin", "/sign-in", "/sso", "/passport")
_LOGIN_TEXT_HINTS: tuple[str, ...] = (
    "扫码登录", "设备授权", "等待授权", "请登录", "sign in", "log in",
)
_INLINE_FRAME_URLS: frozenset[str] = frozenset({"", "about:blank", "about:srcdoc"})

MAX_FRAME_TEXT = 200_000
MAX_TABLES = 20
MAX_TABLE_ROWS = 500
MAX_TABLE_CELL = 500
MAX_TOTAL_TABLE_ROWS = 2_000

_URL_IN_TEXT = re.compile(r"https?://[^\s)\]]+")

_EXTRACT_TABLES_JS = """
() => Array.from(document.querySelectorAll('table')).slice(0, %d).map(t => {
  const rows = Array.from(t.rows).slice(0, %d);
  const text = c => (c.innerText || '').slice(0, %d).trim();
  const headers = [];
  for (const row of rows) {
    const cells = Array.from(row.cells);
    if (row.parentElement.tagName !== 'THEAD' && !cells.every(c => c.tagName === 'TH')) break;
    headers.push(row);
  }
  const grid = headers.map(() => []);
  headers.forEach((row, y) => {
    let x = 0;
    for (const c of row.cells) {
      while (x < 128 && grid[y][x] !== undefined) x++;
      if (x >= 128) break;
      const span = Math.min(128 - x, c.colSpan || 1);
      for (let j = y; j < Math.min(headers.length, y + (c.rowSpan || headers.length)); j++)
        for (let i = x; i < x + span; i++) grid[j][i] = text(c);
      x += span;
    }
  });
  const body = rows.slice(headers.length).map(row => Array.from(row.cells).slice(0, 128).map(text));
  if (!headers.length) return body;
  const width = Math.max(...grid.map(r => r.length));
  const names = Array.from({length: width}, (_, i) => [...new Set(grid.map(r => r[i]).filter(Boolean))].join(' · '));
  return [names, ...body];
})
""" % (MAX_TABLES, MAX_TABLE_ROWS, MAX_TABLE_CELL)

_EXTRACT_TEXT_JS = "() => (document.body ? document.body.innerText.slice(0, %d) : '')" % (
    MAX_FRAME_TEXT,
)


class BrowserUnavailable(IrisRuntimeError):
    """playwright 未安装或无可用浏览器。"""


class BrowserError(IrisRuntimeError):
    """抓取失败（超时、导航错误等）。"""


class OriginNotAllowed(BrowserError):
    """目标 URL 不在对应用途的获批主机内。"""


@dataclass(frozen=True)
class Policy:
    """一套主机策略：只做精确匹配，默认端口 443。

    ``allow_ports`` / ``allow_http`` 仅供回环合成测试使用，生产恒为
    ``{None, 443}`` 与 ``False``。
    """

    access: frozenset[str] = frozenset()
    login: frozenset[str] = frozenset()
    device: frozenset[str] = frozenset()
    allow_ports: frozenset[int | None] = DEFAULT_ALLOWED_PORTS
    allow_http: bool = False

    def hosts_for(self, purpose: str) -> frozenset[str]:
        if purpose == PURPOSE_LOGIN:
            return self.access | self.login
        if purpose == PURPOSE_DEVICE:
            return self.device or self.login or self.access
        return self.access

    def allows_host(self, host: str, purpose: str = PURPOSE_ACCESS) -> bool:
        normalized = (host or "").strip().lower().rstrip(".")
        return bool(normalized) and normalized in self.hosts_for(purpose)

    def allows_url(self, url: str, purpose: str = PURPOSE_ACCESS) -> bool:
        try:
            ensure_allowed_url(url, purpose=purpose, policy=self)
        except OriginNotAllowed:
            return False
        return True

    @property
    def configured(self) -> bool:
        return bool(self.access or self.login or self.device)


def _split_hosts(env: Mapping[str, str], key: str) -> frozenset[str]:
    raw = (env.get(key) or "").strip()
    return frozenset(
        item.strip().lower().rstrip(".") for item in raw.split(",") if item.strip()
    )


def load_policy(env: Mapping[str, str] | None = None) -> Policy:
    source = env if env is not None else os.environ
    return Policy(
        access=_split_hosts(source, ENV_ACCESS_HOSTS),
        login=_split_hosts(source, ENV_LOGIN_HOSTS),
        device=_split_hosts(source, ENV_AUTH_HOSTS),
    )


def login_urls(env: Mapping[str, str] | None = None) -> dict[str, str]:
    raw = ((env if env is not None else os.environ).get(ENV_LOGIN_URLS) or "").strip()
    result: dict[str, str] = {}
    for chunk in raw.split(";"):
        name, sep, url = chunk.partition("=")
        if sep and name.strip() and url.strip():
            result[name.strip().lower()] = url.strip()
    return result


def default_login_url(platform: str) -> str:
    return login_urls().get((platform or "").strip().lower(), "")


def redact_url(url: str) -> str:
    """错误信息只保留 scheme://host[:port]，不泄露路径与查询。"""
    try:
        parts = urlsplit(url or "")
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        return "<invalid-url>"
    if not parts.scheme or not parts.hostname:
        return "<invalid-url>"
    return f"{parts.scheme}://{parts.hostname}{port}"


def redact_text(text: str) -> str:
    """把文本里出现的完整 URL 降级为 host 级。"""
    return _URL_IN_TEXT.sub(lambda m: redact_url(m.group(0)), text or "")


def ensure_allowed_url(
    url: str,
    purpose: str = PURPOSE_ACCESS,
    policy: Policy | None = None,
) -> str:
    """校验 URL 是否可被带登录态的浏览器访问，返回去 fragment 的规范 URL。"""
    active = policy or load_policy()
    if not active.configured:
        raise OriginNotAllowed(
            f"未配置任何看板主机（{ENV_ACCESS_HOSTS} 等）：默认拒绝所有 origin"
        )
    raw = (url or "").strip()
    if not raw:
        raise OriginNotAllowed("URL 为空")
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in raw):
        raise OriginNotAllowed("URL 含控制字符")
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError as exc:
        raise OriginNotAllowed(f"URL 非法（{type(exc).__name__}）") from exc
    if parts.scheme != ("https" if not active.allow_http else "http") and not (
        active.allow_http and parts.scheme in ("http", "https")
    ):
        raise OriginNotAllowed("只允许 https")
    if parts.username or parts.password:
        raise OriginNotAllowed("URL 不得内嵌凭据")
    if port not in active.allow_ports:
        raise OriginNotAllowed(f"只允许默认端口 443，收到 {port}")
    host = (parts.hostname or "").lower()
    if not active.allows_host(host, purpose):
        raise OriginNotAllowed(f"主机 {host or '(空)'} 不在「{purpose}」获批列表")
    return urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ""))


def is_allowed_url(url: str, purpose: str = PURPOSE_ACCESS) -> bool:
    try:
        ensure_allowed_url(url, purpose=purpose)
    except OriginNotAllowed:
        return False
    return True


def proxy_allows(policy: Policy, purpose: str, host: str, port: int) -> bool:
    """代理判定：只放行**该用途**获批的主机，ACCESS 到不了 LOGIN/DEVICE 域。"""
    if port not in policy.allow_ports:
        return False
    return bool(host) and policy.allows_host(host, purpose)


def single_run_budget(lock_timeout: float, timeout_s: float) -> float:
    """单次抓取的墙钟预算：锁等待 + 导航，并受 MAX_TOTAL_BUDGET_S 封顶。"""
    return min(max(lock_timeout, 0.0) + max(timeout_s, 0.0), MAX_TOTAL_BUDGET_S)


class AllowlistProxy(socketserver.ThreadingTCPServer):
    """本机 CONNECT 允许列表代理。

    浏览器所有 HTTPS 流量（含重定向的每一跳）都必须经它转发；未获批目标
    直接被拒，**没有直连回退**。浏览器自己做重定向，因此每一跳都保留真实
    origin / cookie / 相对路径。
    """

    daemon_threads = True
    block_on_close = True

    def __init__(self, policy: Policy, purpose: str = PURPOSE_ACCESS) -> None:
        self.policy = policy
        self.purpose = purpose
        super().__init__(("127.0.0.1", 0), _ConnectHandler)

    @property
    def address_port(self) -> int:
        return int(self.server_address[1])


class _ConnectHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:  # noqa: C901
        sock: socket.socket = self.request
        try:
            data = sock.recv(8192).decode("latin-1")
            request_line = data.split("\r\n", 1)[0]
            parts = request_line.split(" ")
            if len(parts) != 3:
                sock.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
                return
            method, authority, version = parts
            if method != "CONNECT":
                sock.sendall(b"HTTP/1.1 405 Method Not Allowed\r\n\r\n")
                return
            if not version.startswith("HTTP/") or any(
                ord(ch) < 0x21 or ord(ch) == 0x7F for ch in authority
            ):
                sock.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
                return
            # 用 urlsplit 校验 authority，天然支持 [::1]:port 这类 bracketed IPv6
            try:
                parsed = urlsplit("//" + authority)
                port = parsed.port or 443
            except ValueError:
                sock.sendall(b"HTTP/1.1 400 Bad Request\r\n\r\n")
                return
            host = (parsed.hostname or "").lower()
            policy: Policy = self.server.policy  # type: ignore[attr-defined]
            purpose: str = self.server.purpose  # type: ignore[attr-defined]
            if not proxy_allows(policy, purpose, host, port):
                sock.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
                return
            upstream = socket.create_connection((host, port), timeout=15)
            sock.sendall(b"HTTP/1.1 200 Connection Established\r\n\r\n")
            _pipe(sock, upstream)
        except Exception:  # noqa: BLE001
            return
        finally:
            try:
                sock.close()
            except OSError:
                pass


def _pipe(client: socket.socket, upstream: socket.socket) -> None:
    def _copy(src: socket.socket, dst: socket.socket) -> None:
        try:
            while True:
                chunk = src.recv(65536)
                if not chunk:
                    break
                dst.sendall(chunk)
        except OSError:
            pass
        finally:
            try:
                dst.shutdown(socket.SHUT_WR)
            except OSError:
                pass

    t1 = threading.Thread(target=_copy, args=(client, upstream), daemon=True)
    t2 = threading.Thread(target=_copy, args=(upstream, client), daemon=True)
    t1.start()
    t2.start()
    t1.join()
    t2.join()


def network_args(policy: Policy, *, proxy_port: int | None = None) -> list[str]:
    """启动参数：唯一出口是本机允许列表代理，无直连回退。"""
    args = ["--no-default-browser-check", "--disable-features=Translate,MediaRouter"]
    if proxy_port:
        args += [
            f"--proxy-server=http://127.0.0.1:{proxy_port}",
            "--proxy-bypass-list=<-loopback>",
        ]
    return args


def browser_args(policy: Policy | None = None) -> list[str]:
    return network_args(policy or load_policy())


def is_login_wall(url: str, text: str = "", *, policy: Policy | None = None) -> bool:
    """三重信号：配置的登录主机 → 通用路径特征 → 页面文案特征。"""
    parts = urlsplit(url or "")
    host = (parts.hostname or "").lower()
    policy = policy or load_policy()
    if host and policy.allows_host(host, PURPOSE_LOGIN) and not policy.allows_host(
        host, PURPOSE_ACCESS
    ):
        return True
    path = (parts.path or "").lower()
    if any(hint in path for hint in _LOGIN_PATH_HINTS):
        return True
    lowered = (text or "").lower()
    # Some SPAs render their anonymous landing shell at the share URL itself.
    if len(lowered.strip()) < 120 and any(line.strip() == "登录" for line in lowered.splitlines()):
        return True
    return any(hint in lowered for hint in _LOGIN_TEXT_HINTS)


def device_code_from_text(text: str) -> tuple[str, str]:
    link = re.search(r"(https://\S+/device/login\?user_code=([A-Za-z0-9-]+))", text)
    if link:
        return link.group(2), link.group(1)
    code = re.search(r"授权码\s*\n+\s*([A-Z0-9][A-Z0-9-]{3,})", text)
    if code:
        return code.group(1), ""
    return "", ""


def login_settled(url: str, text: str, tables: int = 0) -> bool:
    return not is_login_wall(url, text) and bool((text or "").strip() or tables > 0)


def _require_playwright() -> Any:
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:  # pragma: no cover
        raise BrowserUnavailable(
            "未安装 playwright。执行 `pip install iris3[browser]` 后重试；使用系统 Chrome"
        ) from exc
    return async_playwright


def ensure_profile_dir(profile: Path | None = None) -> Path:
    """创建 profile 目录。

    不跟随符号链接（避免把登录态写进别人的目录），且**只**对
    自有默认目录收紧权限，不对调用方传入的目录做 chmod。
    """
    target = Path(profile).expanduser() if profile else DEFAULT_PROFILE
    if target.is_symlink():
        raise BrowserError("profile 目录不得为符号链接")
    target.mkdir(parents=True, exist_ok=True)
    try:
        owned = target.resolve().is_relative_to(DEFAULT_PROFILE.parent.resolve())
    except (OSError, ValueError):
        owned = False
    if owned:
        try:
            target.chmod(0o700)
        except OSError:
            pass
    return target


def _browser_lock() -> Path:
    from iris.utils.paths import resolve_data_path

    target = resolve_data_path("data/dashboards")
    target.mkdir(parents=True, exist_ok=True)
    return target / ".browser.lock"


@dataclass
class FrameCapture:
    index: int
    url: str
    text: str = ""
    tables: list[list[list[str]]] = field(default_factory=list)
    canvases: int = 0
    text_len: int = 0


@dataclass
class PageCapture:
    url: str
    title: str = ""
    frames: list[FrameCapture] = field(default_factory=list)
    login_wall: bool = False
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error and not self.login_wall

    @property
    def text(self) -> str:
        return "\n".join(f.text for f in self.frames if f.text.strip())

    @property
    def tables(self) -> list[list[list[str]]]:
        merged: list[list[list[str]]] = []
        for frame in self.frames:
            merged.extend(frame.tables)
        return merged

    @property
    def canvas_count(self) -> int:
        return sum(f.canvases for f in self.frames)

    def summary(self) -> dict[str, Any]:
        return {
            "url": redact_url(self.url),
            "title": self.title,
            "ok": self.ok,
            "login_wall": self.login_wall,
            "error": self.error,
            "frames": len(self.frames),
            "text_len": len(self.text),
            "tables": len(self.tables),
            "canvases": self.canvas_count,
        }


def _frame_chain_allowed(frame: Any, policy: Policy) -> bool:
    """srcdoc/about:blank 只有在父 frame 获批时才允许提取。"""
    current = frame
    while current is not None:
        frame_url = getattr(current, "url", "") or ""
        parent = getattr(current, "parent_frame", None)
        if frame_url in _INLINE_FRAME_URLS:
            if parent is None:
                return False  # 顶层 about:blank：无获批父级
        elif not policy.allows_url(frame_url, PURPOSE_ACCESS):
            return False
        current = parent
    return True


async def _frame_capture(index: int, frame: Any, policy: Policy) -> FrameCapture:
    frame_url = getattr(frame, "url", "") or ""
    if not _frame_chain_allowed(frame, policy):
        return FrameCapture(index=index, url=redact_url(frame_url))
    try:
        text = await frame.evaluate(_EXTRACT_TEXT_JS)
        tables = await frame.evaluate(_EXTRACT_TABLES_JS)
        canvases = await frame.evaluate("() => document.querySelectorAll('canvas').length")
    except Exception:  # noqa: BLE001
        return FrameCapture(index=index, url=redact_url(frame_url))
    return FrameCapture(
        index=index,
        url=redact_url(frame_url),
        text=text or "",
        tables=tables or [],
        canvases=int(canvases or 0),
        text_len=len(text or ""),
    )


async def _collect(page: Any, policy: Policy) -> PageCapture:
    frames: list[FrameCapture] = []
    for index, frame in enumerate(page.frames):
        frames.append(await _frame_capture(index, frame, policy))
    title = ""
    try:
        title = await page.title()
    except Exception:  # noqa: BLE001
        pass
    captured = PageCapture(url=page.url, title=title, frames=frames)
    captured.login_wall = is_login_wall(page.url, captured.text[:2000], policy=policy)
    return captured


def _cap_tables(tables: list[list[list[str]]]) -> list[list[list[str]]]:
    capped: list[list[list[str]]] = []
    total_rows = 0
    for table in tables[:MAX_TABLES]:
        rows = table[:MAX_TABLE_ROWS]
        total_rows += len(rows)
        if total_rows > MAX_TOTAL_TABLE_ROWS:
            break
        capped.append(rows)
    return capped


async def _apply_clicks(page: Any, clicks: list[str], policy: Policy) -> None:
    """只在页面已通过 origin 校验且不在登录墙时才点击。"""
    if not clicks or not policy.allows_url(page.url, PURPOSE_ACCESS):
        return
    if is_login_wall(page.url, policy=policy):
        return
    # Check identity again after every await that can navigate between labels.
    origin = urlsplit(page.url)
    for label in clicks:
        if (not policy.allows_url(page.url, PURPOSE_ACCESS) or is_login_wall(page.url, policy=policy)
                or urlsplit(page.url).netloc != origin.netloc):
            break
        try:
            await page.get_by_text(label, exact=True).first.click(timeout=6_000)
            await page.wait_for_timeout(2_500)
        except Exception:  # noqa: BLE001
            continue


_PENDING_LINES = frozenset({"正在打开分享", "正在准备预览内容", "加载中", "加载中…", "加载中..."})
_KNOWN_ERRORS = frozenset({"origin_not_allowed", "client_origin_not_allowed", "origin_not_allowed_after_redirect",
                           "network_error", "timeout", "no_evidence", "preview_pending", "permission_denied",
                           "redirect_mismatch", "server_unavailable", "lock_unavailable", "server_capture_failed"})


def capture_state(captured: Any) -> str:
    """Classify without releasing raw page contents or exception strings."""
    if getattr(captured, "login_wall", False):
        return "login_required"
    error = getattr(captured, "error", "") or ""
    if error:
        code = error.partition(":")[0].split()[0]
        return code if code in _KNOWN_ERRORS else "network_error"
    text = (getattr(captured, "text", "") or "").strip()
    lines = {line.strip() for line in text.splitlines() if line.strip()}
    if lines and lines <= _PENDING_LINES:
        return "preview_pending"
    if any(line.lower() in {"403 forbidden", "无权限", "暂无访问权限", "无访问权限"} for line in lines):
        return "permission_denied"
    tables = getattr(captured, "tables", [])
    if any(any(any(str(v).strip() for v in row) for row in table[1:]) for table in tables):
        return "ready"
    if tables:  # headers alone are not evidence
        return "no_evidence"
    return "ready" if len(text) >= 80 else "no_evidence"


async def _read_ready(page: Any, url: str, policy: Policy, wait_ms: int) -> PageCapture:
    # Poll the same navigation, never restart the SPA just to wait for its table.
    for attempt in range(9):
        if is_login_wall(page.url, policy=policy):
            return PageCapture(url=redact_url(page.url), login_wall=True)
        if not policy.allows_url(page.url, PURPOSE_ACCESS):
            return PageCapture(url=redact_url(page.url), error="origin_not_allowed_after_redirect")
        cap = await _collect(page, policy)
        if cap.login_wall:
            return PageCapture(url=redact_url(cap.url), login_wall=True)
        if not policy.allows_url(cap.url, PURPOSE_ACCESS):
            return PageCapture(url=redact_url(cap.url), error="origin_not_allowed_after_redirect")
        requested, final = urlsplit(url), urlsplit(cap.url)
        if requested.path.startswith("/drive/shares/") and (
            requested.netloc != final.netloc or requested.path.rstrip("/") != final.path.rstrip("/")
        ):
            return PageCapture(url=redact_url(cap.url), error="redirect_mismatch")
        state = capture_state(cap)
        if state == "ready":
            return cap
        if state not in {"no_evidence", "preview_pending"} or wait_ms == 0 or attempt == 8:
            return PageCapture(url=redact_url(cap.url), error=f"{state}: 未取得有效看板内容")
        await page.wait_for_timeout(1250)
    raise AssertionError("unreachable")


async def _capture_page(
    page: Any,
    url: str,
    *,
    clicks: list[str],
    wait_ms: int,
    policy: Policy,
) -> PageCapture:
    nav_error = ""
    try:
        await page.goto(url, wait_until="commit", timeout=45_000)
    except Exception as exc:  # noqa: BLE001
        message = f"{type(exc).__name__}: {exc}"
        if "ERR_ABORTED" not in message:
            nav_error = redact_text(message)
    if not nav_error:
        try:
            await page.wait_for_load_state("domcontentloaded", timeout=20_000)
        except Exception:  # noqa: BLE001
            pass
        await page.wait_for_timeout(min(wait_ms, 15_000))
        await _apply_clicks(page, clicks, policy)

    if nav_error:
        return PageCapture(url=redact_url(url), error=f"network_error: {nav_error}")
    return await _read_ready(page, url, policy, wait_ms)


async def _install_ws_blocker(context: Any) -> None:
    """除代理外，唯一的额外外发通道（WebSocket）一律关闭。"""
    blocker = getattr(context, "route_web_socket", None)
    if not callable(blocker):
        return

    async def _close(ws: Any) -> None:
        await ws.close()

    await blocker("**/*", _close)


async def _launch(
    pw: Any,
    profile: Path,
    *,
    headed: bool,
    policy: Policy,
    ignore_https_errors: bool = False,
    proxy_port: int | None = None,
    native_viewport: bool = False,
) -> Any:
    channel = (os.environ.get(ENV_BROWSER_CHANNEL, "chrome") or "chrome").strip()
    executable = (os.environ.get(ENV_BROWSER_EXECUTABLE, "") or "").strip()
    if executable and not Path(executable).exists():
        raise BrowserError("配置的浏览器可执行文件不存在")
    return await pw.chromium.launch_persistent_context(
        str(ensure_profile_dir(profile)),
        executable_path=executable or None,
        channel=None if executable or channel.lower() in {"chromium", "bundled", "none"} else channel,
        headless=not headed,
        viewport=None if native_viewport else {"width": 1600, "height": 1000},
        no_viewport=native_viewport,
        chromium_sandbox=True,
        args=network_args(policy, proxy_port=proxy_port),
        service_workers="block",
        ignore_https_errors=ignore_https_errors,
    )


async def _run(
    url: str,
    *,
    clicks: list[str],
    wait_ms: int,
    headed: bool,
    profile: Path,
    policy: Policy,
    ignore_https_errors: bool = False,
) -> PageCapture:
    async_playwright = _require_playwright()
    async with async_playwright() as pw:
        proxy = AllowlistProxy(policy)
        threading.Thread(target=proxy.serve_forever, daemon=True).start()
        context: Any = None
        try:
            context = await _launch(
                pw, profile, headed=headed, policy=policy,
                ignore_https_errors=ignore_https_errors,
                proxy_port=proxy.address_port,
            )
            await _install_ws_blocker(context)
            page = context.pages[0] if context.pages else await context.new_page()
            return await _capture_page(
                page, url, clicks=clicks, wait_ms=wait_ms, policy=policy
            )
        finally:
            try:
                if context is not None:
                    await context.close()
            finally:
                proxy.shutdown()
                proxy.server_close()


def capture(
    url: str,
    *,
    clicks: list[str] | None = None,
    wait_ms: int = 6_000,
    headed: bool = False,
    profile: Path | None = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    lock_timeout: float = 45.0,
) -> PageCapture:
    """同步抓取一个页面；任何失败都返回带 error 的 PageCapture，不抛异常。"""
    policy = load_policy()
    try:
        ensure_allowed_url(url, PURPOSE_ACCESS, policy)
    except OriginNotAllowed as exc:
        return PageCapture(url=redact_url(url), error=f"client_origin_not_allowed: {exc}")

    # Prefer the existing context without assuming where the platform stores authentication.
    from iris.dashboards import server as _server

    reused = _server.capture_via_server(url, wait_ms=wait_ms, clicks=clicks, timeout_s=timeout_s) if profile is None else None
    if reused is not None:
        return reused

    started = time.monotonic()
    budget = single_run_budget(lock_timeout, timeout_s)
    try:
        with FileLock(_browser_lock(), timeout=min(lock_timeout, budget)):
            remaining = min(timeout_s, budget - (time.monotonic() - started))
            if remaining <= 0:
                return PageCapture(
                    url=redact_url(url),
                    error=f"timeout before navigation (budget {timeout_s:.0f}s)",
                )
            return asyncio.run(
                asyncio.wait_for(
                    _run(
                        url,
                        clicks=clicks or [],
                        wait_ms=wait_ms,
                        headed=headed,
                        profile=profile or DEFAULT_PROFILE,
                        policy=policy,
                    ),
                    timeout=remaining,
                )
            )
    except FileLockError as exc:
        return PageCapture(
            url=redact_url(url), error=f"lock_unavailable: {redact_text(str(exc))}"
        )
    except asyncio.TimeoutError:
        return PageCapture(
            url=redact_url(url),
            error=f"timeout after {timeout_s:.0f}s "
            f"(elapsed {time.monotonic() - started:.0f}s)",
        )
    except BrowserUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        return PageCapture(
            url=redact_url(url),
            error=f"{type(exc).__name__}: {redact_text(str(exc))}",
        )


def probe(url: str, *, headed: bool = False, wait_ms: int = 4_000) -> PageCapture:
    """Readiness probe; callers comparing business dates need a longer wait_ms."""
    return capture(url, wait_ms=wait_ms, headed=headed, timeout_s=DEFAULT_TIMEOUT_S)


async def _run_login(
    url: str,
    *,
    timeout_s: float,
    interval_s: float,
    profile: Path,
    policy: Policy,
) -> PageCapture:
    async_playwright = _require_playwright()
    deadline = time.monotonic() + timeout_s
    async with async_playwright() as pw:
        proxy = AllowlistProxy(policy, PURPOSE_LOGIN)
        threading.Thread(target=proxy.serve_forever, daemon=True).start()
        context: Any = None
        try:
            context = await _launch(
                pw, profile, headed=True, policy=policy,
                proxy_port=proxy.address_port,
            )
            await _install_ws_blocker(context)
            page = context.pages[0] if context.pages else await context.new_page()
            try:
                await page.goto(url, wait_until="commit", timeout=45_000)
            except Exception:  # noqa: BLE001
                pass
            while time.monotonic() < deadline:
                await page.wait_for_timeout(int(interval_s * 1000))
                captured = await _collect(page, policy)
                if (policy.allows_url(captured.url, PURPOSE_ACCESS)
                        and capture_state(captured) == "ready"
                        and login_settled(captured.url, captured.text, len(captured.tables))):
                    captured.error = ""
                    return captured
            captured = await _collect(page, policy)
            captured.error = f"login_timeout after {timeout_s:.0f}s"
            return captured
        finally:
            try:
                if context is not None:
                    await context.close()
            finally:
                proxy.shutdown()
                proxy.server_close()


def wait_for_login(
    url: str,
    *,
    timeout_s: float = LOGIN_TIMEOUT_S,
    interval_s: float = 2.0,
    profile: Path | None = None,
    lock_timeout: float = 10.0,
) -> PageCapture:
    """打开有头窗口并真正等待用户完成扫码 / 设备授权（不代替用户授权）。"""
    policy = load_policy()
    try:
        ensure_allowed_url(url, PURPOSE_LOGIN, policy)
    except OriginNotAllowed as exc:
        return PageCapture(url=redact_url(url), error=f"origin_not_allowed: {exc}")

    try:
        with FileLock(_browser_lock(), timeout=lock_timeout):
            return asyncio.run(
                _run_login(
                    url,
                    timeout_s=timeout_s,
                    interval_s=interval_s,
                    profile=profile or DEFAULT_PROFILE,
                    policy=policy,
                )
            )
    except FileLockError as exc:
        return PageCapture(
            url=redact_url(url), error=f"lock_unavailable: {redact_text(str(exc))}"
        )
    except BrowserUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        return PageCapture(
            url=redact_url(url),
            error=f"{type(exc).__name__}: {redact_text(str(exc))}",
        )
