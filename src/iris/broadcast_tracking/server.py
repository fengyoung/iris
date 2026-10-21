"""Standalone local server; all slow operations are durable background jobs."""
from __future__ import annotations

import argparse
import mimetypes
import secrets
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from iris.core.exceptions import IrisError
from iris.broadcast_tracking.application import ObserverApplication
from iris.broadcast_tracking.http import LocalHandler, is_loopback
from iris.broadcast_tracking.store import ConflictError

def _registered_paths(value: object) -> set[str]:
    paths: set[str] = set()
    if isinstance(value, dict):
        for key, item in value.items():
            if (key == "path" or key.endswith("_path")) and isinstance(item, str):
                paths.add(item)
            elif isinstance(item, (dict, list)):
                paths.update(_registered_paths(item))
    elif isinstance(value, list):
        for item in value:
            paths.update(_registered_paths(item))
    return paths


_STATIC = Path(__file__).parent / "static"


class ObserverServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], application: ObserverApplication):
        if not is_loopback(address[0]):
            raise ValueError("Observer accepts loopback addresses only")
        self.application = application
        self.write_token = secrets.token_urlsafe(32)
        super().__init__(address, ObserverHandler)


class ObserverHandler(LocalHandler):
    server: ObserverServer

    def do_GET(self) -> None:  # noqa: N802
        if not self.trusted_request():
            return
        route = urlsplit(self.path)
        query = parse_qs(route.query)
        app = self.server.application
        try:
            if route.path == "/api/bootstrap":
                self.send_json(200, {"token": self.server.write_token,
                                     "projects": app.store.list_records("projects")})
            elif route.path.startswith("/api/projects/"):
                project_id = route.path.removeprefix("/api/projects/")
                self.send_json(200, app.state(project_id))
            elif route.path == "/api/chats":
                if app.collector is None:
                    self.send_json(503, {"error": "Chat collector unavailable"})
                else:
                    self.send_json(200, {"items": app.collector.search_chats(query.get("q", [""])[0])})
            elif route.path == "/api/artifact":
                self._artifact(query.get("path", [""])[0])
            else:
                self._static(route.path)
        except (IrisError, OSError, ValueError) as exc:
            self.send_json(400, {"error": str(exc)})

    def do_POST(self) -> None:  # noqa: N802
        if not self.trusted_request(write=True):
            return
        try:
            value = self.read_json()
            route = urlsplit(self.path).path
            app = self.server.application
            if route == "/api/projects":
                result = app.create_project(value)
            elif route.startswith("/api/projects/") and route.endswith("/action"):
                project_id = route.removeprefix("/api/projects/").removesuffix("/action")
                result = app.action(project_id, value.get("action", ""),
                                    value.get("payload", {}), value.get("expected_revision", 0))
            else:
                self.send_json(404, {"error": "Unknown endpoint"})
                return
            self.send_json(200, {"result": result})
        except ConflictError as exc:
            self.send_json(409, {"error": str(exc)})
        except (IrisError, OSError, ValueError, TypeError, KeyError) as exc:
            self.send_json(400, {"error": str(exc)})

    def _static(self, route: str) -> None:
        name = {"/": "index.html", "/index.html": "index.html",
                "/app.js": "app.js", "/style.css": "style.css",
                "/static/app.js": "app.js", "/static/style.css": "style.css"}.get(route)
        if name is None:
            self.send_json(404, {"error": "not_found"})
            return
        path = _STATIC / name
        if not path.is_file():
            self.send_json(503, {"error": "Static interface unavailable"})
            return
        mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
        self.send_bytes(200, path.read_bytes(), mime + "; charset=utf-8")

    def _artifact(self, requested: str) -> None:
        app = self.server.application
        path = (app.root / requested).resolve()
        allowed = app.data_root / "artifacts"
        if not path.is_relative_to(allowed.resolve()) or not path.is_file():
            self.send_json(404, {"error": "artifact_not_found"})
            return
        # Only immutable artifacts registered by the application may be served.
        rows = app.store.list_records("artifacts")
        registered = any(requested in _registered_paths(r["payload"]) for r in rows)
        if not registered:
            self.send_json(404, {"error": "artifact_not_registered"})
            return
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_bytes(200, path.read_bytes(), mime)


def main() -> None:
    parser = argparse.ArgumentParser(description="Iris 项目观察助手（仅本机）")
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--port", type=int, default=7864)
    parser.add_argument("--enable-delivery", action="store_true", help="显式允许已确认本人私聊投递")
    parser.add_argument("--self-open-id", default="", help="服务端确认的本人飞书 open_id")
    parser.add_argument("--enable-scheduling", action="store_true", help="显式启用已发布计划调度")
    args = parser.parse_args()
    if args.enable_delivery and not args.self_open_id.startswith("ou_"):
        parser.error("--enable-delivery requires --self-open-id ou_...")
    from iris.broadcast_tracking.collection import LarkCollector
    from iris.broadcast_tracking.runner import ObserverWorker
    from iris.config.loader import load_config_bundle
    from iris.llm.service import LLMService
    root = args.project_root.resolve()
    application = ObserverApplication(root, collector=LarkCollector(cwd=root),
                                      delivery_enabled=args.enable_delivery, scheduling_enabled=args.enable_scheduling)
    bundle = load_config_bundle(root)
    if args.enable_delivery:
        from functools import partial
        from iris.broadcast_tracking.lark_delivery import LarkImageSender
        from iris.broadcast_tracking.notifications import OutboxDispatcher
        from iris.intelligence.context import settings
        from iris.signals.delivery import send_lark
        config = settings(bundle)
        images = LarkImageSender(config)
        application.delivery = OutboxDispatcher(
            application.store, policy_loader=application.notification_policy, confirmed_self_id=args.self_open_id,
            sender=partial(send_lark, profile=images.profile, expected_app_id=images.expected_app_id),
            image_sender=images, artifacts_root=application.data_root / "artifacts", cwd=root)
    from iris.broadcast_tracking.scheduler import Scheduler
    scheduler = Scheduler(application.store, enabled=args.enable_scheduling)
    from iris.broadcast_tracking.knowledge import KnowledgeAdapter
    worker = ObserverWorker(application, service_factory=lambda: LLMService(bundle),
                            knowledge_factory=lambda: KnowledgeAdapter.from_bundle(bundle))
    stop = threading.Event()

    def run_worker() -> None:
        import logging
        while not stop.is_set():
            try:
                scheduler.tick()
                worked = worker.run_once()
                application.delivery_tick()
            except (IrisError, OSError, ValueError) as exc:
                logging.getLogger(__name__).exception("Observer background tick failed: %s", exc)
                worked = False
            if not worked:
                stop.wait(0.5)

    thread = threading.Thread(target=run_worker, name="observer-worker", daemon=True)
    server = ObserverServer(("127.0.0.1", args.port), application)
    thread.start()
    print(f"项目观察助手：http://127.0.0.1:{server.server_port}"
          f"（调度={'开启' if args.enable_scheduling else '关闭'}，真实发送={'开启' if args.enable_delivery else '关闭'}）", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
        thread.join()
        application.close()


if __name__ == "__main__":
    main()
