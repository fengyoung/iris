"""Synthetic captures, actual Qt completion signals; no devices or network."""

from __future__ import annotations

from copy import deepcopy
import threading

import pytest
from PySide6.QtCore import QThreadPool, Signal
from PySide6.QtWidgets import QTabWidget, QWidget, QPushButton

from iris_interview.capture_ui import _CaptureSession, _is_feishu
from iris_interview.evaluation_ui import EvaluationPanel
from iris_interview.review_flow import AutoReviewController, evidence_hints, form_text
from iris_interview.services import DIMENSIONS


def company_form(text="自动生成"):
    return {
        "summary": text,
        "result": "待定",
        "conclusion": "有待核实",
        "follow_up": "",
        "suggested_level": "绝不采用",
        "skills": {"match": "待补充", "evidence": ["tail"]},
        "leadership": [
            {"dimension": name, "rating": "证据不足", "reason": "信息有限", "evidence": ["tail"]}
            for name in DIMENSIONS
        ],
    }


def segment():
    return {
        "id": "tail",
        "speaker": "候选人",
        "source": "remote",
        "start": 1,
        "raw": "最后一句回答",
        "status": "本地转写",
    }


class Host(QWidget):
    audio_event = Signal(object)

    def __init__(self):
        super().__init__()
        self.pool = QThreadPool(self)
        self.evaluation = EvaluationPanel()
        self.aligned = QWidget()
        self.tabs = QTabWidget(self)
        self.tabs.addTab(self.evaluation, "评价")
        self.tabs.addTab(self.aligned, "简历")
        self.pause_button = QPushButton(self)
        self.tasks = []
        self.runtime = object()
        self.project = {
            "id": "one",
            "status": "interviewing",
            "evaluation": {"draft": {}, "suggested_level": "人工P5"},
            "transcript": [],
            "job_snapshot": {"management_required": False},
            "leadership_standard": {"version": "1.0"},
        }
        self.saves = []
        self.fail_save = False
        self.calls = []
        self.failed_cloud = False
        self.block = threading.Event()
        self.block.set()
        self.started = threading.Event()
        self.flow = self.review_flow = AutoReviewController(self)
        self.flow.bind(self.project)
        self.audio_event.connect(self.on_audio)
        self.errors = []

    def save(self):
        if self.fail_save:
            return False
        self.saves.append(deepcopy(self.project))
        return True

    def cloud(self):
        return self

    def error(self, message):
        self.errors.append(message)

    def on_audio(self, event):
        if event["type"] == "final":
            self.project["transcript"].append(segment())

    def evaluate(self, snapshot, _):
        self.calls.append(snapshot)
        self.started.set()
        assert self.block.wait(3)
        if self.failed_cloud:
            raise RuntimeError("网络离线")
        return company_form()


def drain(app, host):
    assert host.pool.waitForDone(3500)
    for _ in range(3):
        app.processEvents()
    assert not host.tasks


@pytest.fixture
def host(qt_application_lifetime):
    window = Host()
    yield window
    window.block.set()
    drain(qt_application_lifetime, window)
    window.close()


def test_success_after_tail_flush_persists_then_copies(qt_application_lifetime, host):
    session = _CaptureSession(host, "one")
    session.dispatch({"type": "status", "state": "recording"})
    session.dispatch({"type": "status", "state": "processing"})
    assert host.calls == []
    session.dispatch(
        {
            "type": "final",
            "text": "最后一句回答",
            "start_ms": 1000,
            "track": "remote",
            "speaker_state": "uncertain",
            "boundary_uncertain": True,
        }
    )
    session.dispatch({"type": "finalized", "state": "stopped"})
    drain(qt_application_lifetime, host)
    assert host.saves[1]["transcript"][0]["raw"] == "最后一句回答"
    assert host.calls[0]["transcript"][0]["speaker_uncertain"]
    assert host.project["evaluation"]["draft"]["summary"] == "自动生成"
    assert host.project["evaluation"]["suggested_level"] == "人工P5"
    assert host.evaluation.confirm.isHidden()
    assert "说话人归属待核实" in host.evaluation.hints[0].text()
    host.evaluation.conclusion.setPlainText("人工改定")
    host.evaluation.copy_review()
    text = qt_application_lifetime.clipboard().text()
    assert all(x in text for x in ("领导力评估", "专项技能及个人情况评估", "人工改定", "人工P5"))
    assert "绝不采用" not in text and "tail" not in text


def test_wait_for_correction_before_model(qt_application_lifetime, host):
    host.runtime = None
    s = segment()
    s["status"] = "等待云端校正"
    host.project["transcript"] = [s]
    host.flow.after_capture("one")
    assert not host.calls and host.flow._wait.isActive()
    s.update(status="已校正", corrected="完整校正后的陈述")
    host.flow._poll()
    drain(qt_application_lifetime, host)
    assert host.calls[0]["transcript"][0]["corrected"] == "完整校正后的陈述"


def test_late_correction_discards_stale_response(qt_application_lifetime, host):
    host.runtime = None
    host.project["transcript"] = [segment()]
    host.block.clear()
    host.flow.after_capture("one")
    assert host.started.wait(2)
    host.project["transcript"][0]["corrected"] = "不同结论"
    host.block.set()
    drain(qt_application_lifetime, host)
    assert not host.project["evaluation"]["draft"] and "未采用旧评价" in host.evaluation.review_status.text()
    host.flow.retry()
    drain(qt_application_lifetime, host)
    assert len(host.calls) == 2 and host.project["evaluation"]["draft"]


def test_late_human_edits_and_repeat_retry_preserve_touched_fields(qt_application_lifetime, host):
    host.runtime = None
    host.project["transcript"] = [segment()]
    host.block.clear()
    host.flow.after_capture("one")
    assert host.started.wait(2)
    host.evaluation.summary.setPlainText("我的观察")
    host.evaluation.level.setText("人工P6")
    host.block.set()
    drain(qt_application_lifetime, host)
    assert host.project["evaluation"]["draft"]["summary"] == "我的观察"
    assert host.project["evaluation"]["draft"]["conclusion"] == "有待核实"
    host.flow.retry()
    drain(qt_application_lifetime, host)
    assert host.project["evaluation"]["draft"]["summary"] == "我的观察"
    assert host.project["evaluation"]["suggested_level"] == "人工P6"


def test_failure_and_retry_are_non_destructive(qt_application_lifetime, host):
    host.runtime = None
    host.project["transcript"] = [segment()]
    host.failed_cloud = True
    host.flow.after_capture("one")
    drain(qt_application_lifetime, host)
    assert (
        host.project["transcript"][0] == segment() and "无需重新记录" in host.evaluation.review_status.text()
    )
    host.failed_cloud = False
    host.flow.retry()
    drain(qt_application_lifetime, host)
    assert host.project["evaluation"]["draft"]


def test_capture_errors_do_not_generate(qt_application_lifetime, host):
    session = _CaptureSession(host, "one")
    session.dispatch({"type": "status", "state": "recording"})
    host.project["transcript"] = [segment()]
    session.dispatch({"type": "finalized", "state": "failed"})
    assert not host.calls and "未完整结束" in host.evaluation.review_status.text()
    host.fail_save = True
    host.flow.retry()
    assert not host.calls and "尚未保存" in host.evaluation.review_status.text()


def test_ignore_worker_when_switching_project(qt_application_lifetime, host):
    host.runtime = None
    host.project["transcript"] = [segment()]
    host.block.clear()
    host.flow.after_capture("one")
    assert host.started.wait(2)
    host.project = {**host.project, "id": "two", "evaluation": {"draft": {}}}
    host.flow.bind(host.project)
    host.block.set()
    drain(qt_application_lifetime, host)
    assert not host.project["evaluation"]["draft"]


def test_no_transcript_no_generation(host):
    host.runtime = None
    host.flow.after_capture("one")
    assert host.calls == [] and "未收到转写" in host.evaluation.review_status.text()
    assert form_text(host.project) == ""
    assert evidence_hints(host.project, {"evidence": ["missing"]})


def test_result_save_failure_rolls_back_and_allows_retry(qt_application_lifetime, host):
    host.runtime = None
    host.project["transcript"] = [segment()]
    host.block.clear()
    host.flow.after_capture("one")
    assert host.started.wait(2)
    host.evaluation.summary.setPlainText("只保留这个人工判断")
    host.fail_save = True
    host.block.set()
    drain(qt_application_lifetime, host)
    assert host.project["evaluation"]["draft"]["summary"] == "只保留这个人工判断"
    assert not host.project["evaluation"]["draft"]["conclusion"]
    assert host.project["status"] != "completed" and "评价未保存" in host.evaluation.review_status.text()
    host.fail_save = False
    host.flow.retry()
    drain(qt_application_lifetime, host)
    assert host.project["evaluation"]["draft"]["summary"] == "只保留这个人工判断"


def test_timeout_generates_on_durable_raw_then_marks_late_source_change(qt_application_lifetime, host):
    host.runtime = None
    row = segment()
    row["status"] = "等待云端校正"
    host.project["transcript"] = [row]
    host.flow.wait_limit_seconds = 0
    host.flow.after_capture("one")
    drain(qt_application_lifetime, host)
    assert "校正未完成" in host.evaluation.hints[0].text()
    row.update(corrected="最后确认的陈述", status="已校正")
    host.flow._check_sources()
    assert "记录或岗位标准已更新" in host.evaluation.review_status.text()
    assert not host.evaluation.retry_button.isHidden()
    assert host.project["evaluation"]["draft"]["summary"] == "自动生成"


def test_wait_barrier_blocks_switch_and_duplicate_requests(qt_application_lifetime, host):
    host.runtime = None
    row = segment()
    row["status"] = "等待云端校正"
    host.project["transcript"] = [row]
    host.flow.after_capture("one")
    assert host.flow.is_busy
    host.flow.retry()
    host.flow.after_capture("one")
    assert not host.calls
    row["manual"] = "人工原话"
    row["corrected"] = "过期校正"
    row["status"] = "人工修改已保留"
    host.flow._poll()
    drain(qt_application_lifetime, host)
    assert len(host.calls) == 1 and not host.flow.is_busy
    payload = host.calls[0]
    assert "evaluation" not in payload
    assert payload["transcript"][0]["manual"] == "人工原话"
    assert not {"corrected", "raw"}.intersection(payload["transcript"][0])


def test_capture_device_scope():
    assert _is_feishu({"bundle_id": "com.electron.lark", "name": "飞书"})
    assert _is_feishu({"name": "Lark"})
    assert not _is_feishu({"bundle_id": "com.electron.lark.helper", "name": "Lark"})
    assert not _is_feishu({"bundle_id": "com.tencent.meeting", "name": "会议"})
