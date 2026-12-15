"""回环合成环境的代理级逐跳验证（真实 Chrome，仅 loopback）。

覆盖三件事：
1. 获批跨 host 跳转：最终 URL、``location.origin``、子资源来源都正确
2. 未获批目标：**0 次收到请求**（代理层拒绝，无直连回退）
3. 非法端口/控制字符：配置层直接拒绝
"""

from __future__ import annotations

import asyncio
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from iris.dashboards import browser as br


def _cert(tmp: Path) -> tuple[Path, Path]:
    key, crt = tmp / "k.pem", tmp / "c.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-subj", "/CN=127.0.0.1", "-keyout", str(key), "-out", str(crt)],
        check=True, capture_output=True,
    )
    return crt, key


class _V6(HTTPServer):
    address_family = __import__("socket").AF_INET6


def _serve(handler, crt: Path, key: Path, port: int = 0, v6: bool = False) -> HTTPServer:
    srv = (_V6 if v6 else HTTPServer)(("::1" if v6 else "127.0.0.1", port), handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(crt, key)
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _make_b(target: dict, hits: list[int], port_holder: dict):
    class B(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            hits.append(self.path)
            if self.path == "/app.js":
                body, ctype = b"window.__loaded=true;", "text/javascript"
            else:
                html = (
                    "<html><head><script src='/app.js'></script></head><body>"
                    "<table><thead><tr><th rowspan=2>Metric</th><th colspan=2>Total</th><th>Unit</th></tr>"
                    "<tr><th>Budget</th><th>Actual</th><th>Budget</th></tr></thead>"
                    "<tbody><tr><td>Demo</td><td>90</td><td>70</td><td>7</td></tr></tbody></table>"
                    "<script>document.title=location.origin;</script></body></html>"
                )
                body, ctype = html.encode(), "text/html; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args) -> None:
            return

    return B


def _skip_guard() -> None:
    try:
        import playwright  # noqa: F401
    except ImportError:
        pytest.skip("playwright 未安装")
    if not Path("/Applications/Google Chrome.app").exists():
        pytest.skip("无系统 Chrome")
    if subprocess.run(["which", "openssl"], capture_output=True).returncode != 0:
        pytest.skip("无 openssl")


def _run(url: str, policy: br.Policy, profile: Path) -> br.PageCapture:
    return asyncio.run(
        br._run(url, clicks=[], wait_ms=600, headed=False, profile=profile,
                policy=policy, ignore_https_errors=True)
    )


@pytest.mark.integration
def test_allowed_cross_host_redirect_keeps_real_origin(tmp_path: Path) -> None:
    _skip_guard()
    crt, key = _cert(tmp_path)
    hits: list[str] = []
    holder: dict = {}
    b_srv = _serve(_make_b(holder, hits, holder), crt, key)
    b_port = b_srv.server_address[1]

    class A(BaseHTTPRequestHandler):
        a_hits = 0

        def do_GET(self) -> None:  # noqa: N802
            A.a_hits += 1
            self.send_response(302)
            self.send_header("Location", f"https://localhost:{b_port}/page")
            self.end_headers()

        def log_message(self, *args) -> None:
            return

    a_srv = _serve(A, crt, key)
    a_port = a_srv.server_address[1]
    policy = br.Policy(
        access=frozenset({"127.0.0.1", "localhost"}),
        allow_ports=frozenset({None, 443, a_port, b_port}),
    )
    captured = _run(f"https://127.0.0.1:{a_port}/start", policy, tmp_path / "p1")

    assert captured.url == f"https://localhost:{b_port}/page"
    assert captured.title == f"https://localhost:{b_port}"  # JS location.origin
    assert captured.tables == [[["Metric", "Total · Budget", "Total · Actual", "Unit · Budget"],
                                ["Demo", "90", "70", "7"]]]
    assert A.a_hits >= 1  # 初始请求确实到达 A
    assert "/page" in hits and "/app.js" in hits  # 子资源同源加载
    a_srv.shutdown()
    b_srv.shutdown()


@pytest.mark.integration
def test_redirect_to_unapproved_host_gets_zero_requests(tmp_path: Path) -> None:
    _skip_guard()
    crt, key = _cert(tmp_path)
    hits: list[str] = []
    holder: dict = {}
    b_srv = _serve(_make_b(holder, hits, holder), crt, key)
    b_port = b_srv.server_address[1]

    class A(BaseHTTPRequestHandler):
        a_hits = 0

        def do_GET(self) -> None:  # noqa: N802
            A.a_hits += 1
            self.send_response(302)
            self.send_header("Location", f"https://localhost:{b_port}/page")
            self.end_headers()

        def log_message(self, *args) -> None:
            return

    a_srv = _serve(A, crt, key)
    a_port = a_srv.server_address[1]
    policy = br.Policy(
        access=frozenset({"127.0.0.1"}),  # localhost 未获批
        allow_ports=frozenset({None, 443, a_port, b_port}),
    )
    captured = _run(f"https://127.0.0.1:{a_port}/start", policy, tmp_path / "p2")

    assert A.a_hits >= 1  # 初始请求确实到达 A，拒绝发生在跳转目标
    assert hits == [], "未获批主机不应收到任何请求"
    assert "localhost" not in captured.url
    a_srv.shutdown()
    b_srv.shutdown()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_resident_reads_two_boards_after_one_browser_login(tmp_path):
    from iris.dashboards import server as srv

    _skip_guard()
    crt, key = _cert(tmp_path)

    class Site(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            if self.path == "/login":
                self.send_response(200)
                self.send_header("Set-Cookie", "demo=yes; Secure; HttpOnly; Path=/")
                body = b"Logged in"
            elif self.headers.get("Cookie") == "demo=yes":
                self.send_response(200)
                body = f"<table><tr><th>Metric</th></tr><tr><td>{self.path}</td></tr></table>".encode()
            else:
                self.send_response(302)
                self.send_header("Location", "/login")
                body = b""
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            pass

    site = _serve(Site, crt, key)
    port = site.server_address[1]
    origin = f"https://127.0.0.1:{port}"
    policy = br.Policy(access=frozenset({"127.0.0.1"}), allow_ports=frozenset({port}))
    proxy = br.AllowlistProxy(policy, br.PURPOSE_LOGIN)
    thread = threading.Thread(target=proxy.serve_forever, daemon=True)
    thread.start()
    try:
        async with br._require_playwright()() as pw:
            context = await br._launch(pw, tmp_path / "resident", headed=False, policy=policy,
                                       ignore_https_errors=True, proxy_port=proxy.address_port)
            try:
                anchor = context.pages[0]
                await anchor.goto(origin + "/login")
                service = srv._Service(context, policy, False, asyncio.Event())
                results = await asyncio.gather(*(
                    service.capture({"url": origin + path, "wait_ms": 0, "clicks": [], "timeout_s": 10})
                    for path in ("/board-a", "/board-b")
                ))
                assert all(result.ok for result in results)
                assert [result.tables[0][1][0] for result in results] == ["/board-a", "/board-b"]
                assert context.pages == [anchor]
            finally:
                await context.close()
    finally:
        proxy.shutdown()
        proxy.server_close()
        thread.join(timeout=2)
        site.shutdown()
        site.server_close()


@pytest.mark.unit
def test_control_chars_and_bad_ports_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(br.ENV_ACCESS_HOSTS, "dash.example.test")
    for url in (
        "https://dash.example.test/a\nb",
        "https://dash.example.test:8443/a",
    ):
        with pytest.raises(br.OriginNotAllowed):
            br.ensure_allowed_url(url)
