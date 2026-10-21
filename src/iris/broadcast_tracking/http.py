"""Loopback-only HTTP transport shared by observer API handlers."""
from __future__ import annotations

import hmac
import ipaddress
import json
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlsplit

MAX_REQUEST_BYTES = 1_000_000


def is_loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


class LocalHandler(BaseHTTPRequestHandler):
    """Subclasses dispatch only after validating Host, Origin and write token."""

    server_version = "IrisObserver/1.0"

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def trusted_request(self, *, write: bool = False) -> bool:
        host = self.headers.get("Host", "")
        expected = getattr(self.server, "server_port")
        allowed = {f"127.0.0.1:{expected}", f"localhost:{expected}", f"[::1]:{expected}"}
        if host not in allowed:
            self.send_json(403, {"error": "untrusted_host"})
            return False
        origin = self.headers.get("Origin")
        if origin:
            parsed = urlsplit(origin)
            if parsed.scheme != "http" or parsed.netloc != host or parsed.path not in ("", "/"):
                self.send_json(403, {"error": "untrusted_origin"})
                return False
        if self.headers.get("Sec-Fetch-Site") == "cross-site":
            self.send_json(403, {"error": "cross_site_request"})
            return False
        if write:
            expected_token = getattr(self.server, "write_token", "")
            supplied = self.headers.get("X-Iris-Token", "")
            if not expected_token or not hmac.compare_digest(supplied, expected_token):
                self.send_json(403, {"error": "write_token_required"})
                return False
        return True

    def read_json(self) -> dict:
        if self.headers.get("Transfer-Encoding"):
            raise ValueError("Transfer encoding is not supported")
        if self.headers.get_content_type() != "application/json":
            raise ValueError("Expected application/json")
        length = int(self.headers.get("Content-Length", "0"))
        if length < 1 or length > MAX_REQUEST_BYTES:
            raise ValueError("Request exceeds size limit or is empty")
        value = json.loads(self.rfile.read(length))
        if not isinstance(value, dict):
            raise ValueError("Expected JSON object")
        return value

    def send_json(self, status: int, value: dict | list) -> None:
        self.send_bytes(status, json.dumps(value, ensure_ascii=False).encode(),
                        "application/json; charset=utf-8")

    def send_bytes(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)
