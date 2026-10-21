"""Loopback transport rejects cross-origin writes and malformed payloads."""
import json
import threading
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

from iris.broadcast_tracking.http import LocalHandler


class Handler(LocalHandler):
    def do_POST(self):
        if not self.trusted_request(write=True):
            return
        try:
            self.send_json(200, self.read_json())
        except (ValueError, json.JSONDecodeError):
            self.send_json(400, {"error": "invalid_json"})


def test_origin_token_and_body_guard():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.write_token = "token"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_port
        for extra, body, status in [
            ({}, '{}', 403),
            ({"X-Iris-Token": "token", "Origin": "https://evil.example"}, '{}', 403),
            ({"X-Iris-Token": "token", "Host": "evil.example"}, '{}', 403),
            ({"X-Iris-Token": "token"}, '[]', 400),
            ({"X-Iris-Token": "token", "Origin": f"http://127.0.0.1:{port}"}, '{"ok":true}', 200),
        ]:
            conn = HTTPConnection("127.0.0.1", port, timeout=3)
            conn.request("POST", "/api/test", body, {"Content-Type": "application/json", **extra})
            response = conn.getresponse()
            assert response.status == status
            response.read()
            conn.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
