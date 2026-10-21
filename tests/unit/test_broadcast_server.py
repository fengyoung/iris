"""Real HTTP requests exercise the observer command boundary."""
import json
import threading
from http.client import HTTPConnection

from iris.broadcast_tracking.application import ObserverApplication
from iris.broadcast_tracking.server import ObserverServer


def test_http_project_lifecycle_and_artifact_confinement(tmp_path):
    app = ObserverApplication(tmp_path)
    server = ObserverServer(("127.0.0.1", 0), app)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def request(method, path, value=None, token=None):
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Iris-Token"] = token
        connection.request(method, path, json.dumps(value) if value is not None else None, headers)
        response = connection.getresponse()
        body = response.read()
        connection.close()
        return response.status, json.loads(body)

    try:
        status, bootstrap = request("GET", "/api/bootstrap")
        assert status == 200
        token = bootstrap["token"]
        assert request("POST", "/api/projects", {"name": "demo", "goals": ["watch"]})[0] == 403
        status, result = request("POST", "/api/projects", {"name": "demo", "goals": ["watch"]}, token)
        assert status == 200
        project = result["result"]
        status, state = request("GET", "/api/projects/" + project["id"])
        assert status == 200 and state["health"]["state"] == "not_run"
        assert request("GET", "/api/artifact?path=../../pyproject.toml")[0] == 404
        route = "/api/projects/" + project["id"] + "/action"
        assert request("POST", route, {"action": "send_images", "payload": {}}, token)[0] == 400
        status, preview = request("POST", route, {"action": "preview_notifications", "payload": {}}, token)
        assert status == 200 and preview["result"]["status"] == "preview"
        assert preview["result"]["delivery_enabled"] is False
        assert state["health"]["real_delivery_enabled"] is False
        assert state["health"]["scheduling_enabled"] is False
        assert request("POST", route, {"action": "update_project", "payload": {"status": "paused"},
                                       "expected_revision": 99}, token)[0] == 409
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
        app.close()
