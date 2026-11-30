"""Offline acceptance of the default (not legacy) application workflow."""

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog
import pytest
from iris_interview.simple_ui import InterviewWindow
from iris_interview.capture_ui import _CaptureSession
from iris_interview.services import DIMENSIONS


def until(predicate):
    deadline = time.monotonic() + 6
    while not predicate() and time.monotonic() < deadline:
        QTest.qWait(15)
    assert predicate()


class FakeService:
    def __init__(self):
        self.analyses = []
        self.evaluations = 0

    def analyze_resume(self, resume, jobs, specified):
        self.analyses.append(specified)
        job = next((j for j in jobs if j["id"] == specified), jobs[0])
        bid = resume["blocks"][0]["id"]
        return {
            "job_snapshot": job,
            "summary": "基本匹配：有相关项目经验",
            "match": {"evidence": [bid], "gaps": ["个人贡献"]},
            "questions": [{"id": str(i), "block_id": bid, "text": f"问题{i}？"} for i in range(3)],
        }

    def evaluate(self, p, standards):
        self.evaluations += 1
        return {
            "summary": "合成回答总结",
            "leadership": [
                {"dimension": d, "rating": "未考察", "reason": "没有相关事例", "evidence": []}
                for d in DIMENSIONS
            ],
            "skills": {"match": "待补充", "reason": "资料有限", "evidence": []},
            "result": "待定",
            "conclusion": "建议补充考察",
        }


@pytest.mark.parametrize("specified", [False, True])
def test_import_resume_end_capture_and_reopen(qt_application_lifetime, tmp_path, monkeypatch, specified):
    w = InterviewWindow(tmp_path / "user")
    service = FakeService()
    # Connection is already ready when the user drags in the resume.
    monkeypatch.setattr(w.preferences, "connection_status", lambda: "ready")
    monkeypatch.setattr(w, "cloud", lambda: service)
    role = w.catalog.save({"name": "产品工程", "jd": "能设计并验证方案"})
    w.refresh_roles()
    monkeypatch.setattr(w.intake, "selected_job_id", lambda: role["id"] if specified else None)
    file = tmp_path / "合成简历.txt"
    file.write_text("进行了两次项目迭代。\n\n设计了评估方法。")
    errors = []
    monkeypatch.setattr(w, "error", errors.append)
    w.import_path(str(file))
    until(lambda: not w.tasks)
    # With job + ready connection, analysis auto-starts; no dialog should have appeared.
    assert not errors
    assert service.analyses == [role["id"] if specified else None]
    p = w.project
    assert p["resume"]["text"] == file.read_text() and len(p["plan"]["questions"]) == 3
    assert w.tabs.currentWidget() is w.aligned and not w.record.isChecked()
    session = _CaptureSession(w, p["id"])
    session.runtime = w.runtime = object()
    session.dispatch({"type": "status", "state": "recording"})
    session.dispatch(
        {"type": "final", "track": "remote", "text": "我们先建立了对照组。", "start_ms": 0, "end_ms": 2000}
    )
    session.dispatch({"type": "finalized", "state": "stopped"})
    until(lambda: not w.tasks)
    saved = w.store.get_project(p["id"])
    assert saved["transcript"] and saved["evaluation"]["draft"]["summary"] == "合成回答总结"
    assert w.tabs.currentWidget() is w.evaluation and not saved["evaluation"]["suggested_level"]
    assert service.evaluations == 1 and not errors
    w.go_home()
    w.import_path(str(file))
    until(lambda: not w.tasks)
    assert len(w.store.list_projects()) == 2 and not errors
    pid = saved["id"]
    w.close()
    reopened = InterviewWindow(tmp_path / "user")
    reopened.open_project(reopened.store.get_project(pid))
    assert reopened.tabs.currentWidget() is reopened.evaluation
    reopened.close()


def test_import_without_connection_saves_resume_then_analyze_triggers_dialog(
    qt_application_lifetime, tmp_path, monkeypatch
):
    """Resume is saved even when model is not connected; analysis only runs on explicit action."""
    w = InterviewWindow(tmp_path / "user")
    service = FakeService()
    connected = []
    monkeypatch.setattr(w.preferences, "connection_status", lambda: "ready" if connected else "missing")
    monkeypatch.setattr(
        "iris_interview.simple_ui.ConnectionDialog.exec",
        lambda self: connected.append(True) or QDialog.Accepted,
    )
    monkeypatch.setattr(w, "cloud", lambda: service)
    w.catalog.save({"name": "产品工程", "jd": "能设计并验证方案"})
    w.refresh_roles()
    file = tmp_path / "合成简历.txt"
    file.write_text("进行了两次项目迭代。\n\n设计了评估方法。")
    errors = []
    monkeypatch.setattr(w, "error", errors.append)
    # Import while disconnected: resume should be saved, no dialog, no analysis.
    w.import_path(str(file))
    until(lambda: not w.tasks)
    assert not errors and not connected and not service.analyses
    assert w.project["resume"]["text"] == file.read_text()
    # User explicitly triggers analysis; that is when the connection dialog appears.
    w.analyze()
    until(lambda: not w.tasks)
    assert connected == [True] and service.analyses and not errors
    w.close()


def test_cancel_connection_keeps_resume_then_retry(qt_application_lifetime, tmp_path, monkeypatch):
    w = InterviewWindow(tmp_path / "user")
    svc = FakeService()
    # connection_status missing means import_path will not auto-trigger analysis
    monkeypatch.setattr(w.preferences, "connection_status", lambda: "missing")
    monkeypatch.setattr(w, "cloud", lambda: svc)
    monkeypatch.setattr(w, "ensure_connection", lambda: False)
    w.catalog.save({"name": "合成岗位", "jd": "要求"})
    w.refresh_roles()
    source = tmp_path / "demo.md"
    source.write_text("项目内容")
    w.import_path(str(source))
    until(lambda: not w.tasks)
    pid = w.project["id"]
    assert w.store.get_project(pid)["resume"]["text"] == "项目内容" and not svc.analyses
    # simulate connection becoming available and user retrying analysis explicitly
    monkeypatch.setattr(w.preferences, "connection_status", lambda: "ready")
    monkeypatch.setattr(w, "ensure_connection", lambda: True)
    w.analyze()
    until(lambda: not w.tasks)
    assert len(w.store.list_projects()) == 1 and len(w.project["plan"]["questions"]) == 3
    w.close()
