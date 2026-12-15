"""Exercise the real Qt coordinator/dock with synthetic, manually delivered cloud replies.

No credentials, clipboard reads, network, native input, or real meeting material.
"""

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from iris_caption.briefing import MaterialExcerpt
from iris_caption.briefing_coordinator import BriefingCoordinator
from iris_caption.ui import MainWindow


class FakeService:
    """Keep delayed replies deliverable even after cancel, like a late network callback."""

    def __init__(self, callback):
        self.callback = callback
        self.batches = []
        self.busy = False
        self.cancels = 0

    def submit(self, batch):
        if self.busy:
            return False
        self.batches.append(batch)
        self.busy = True
        return True

    def cancel(self):
        self.cancels += 1
        self.busy = False

    def reply(self, result, *, batch=None):
        sent = batch or self.batches[-1]
        self.busy = False
        QTimer.singleShot(0, lambda: self.callback(sent, result, None))
        for _ in range(3):
            QApplication.processEvents()


@pytest.fixture
def setup(app):
    window = MainWindow(persist_preferences=False)
    window.show()
    services = []

    def factory(callback):
        service = FakeService(callback)
        services.append(service)
        return service

    coordinator = BriefingCoordinator(window, factory)
    return SimpleNamespace(c=coordinator, w=window, d=coordinator.dock, services=services)


def batches(f):
    return [batch for service in f.services for batch in service.batches]


def deliver(f, result, batch=None):
    batch = batch or batches(f)[-1]
    service = next(s for s in f.services if batch in s.batches)
    service.reply(result, batch=batch)


def final(f, sid, raw, *, status="local"):
    f.c.final(
        dict(
            id=str(sid),
            raw=raw,
            corrected="DO_NOT_SEND_CORRECTION",
            status=status,
            start_ms=sid * 2000,
            end_ms=sid * 2000 + 1500,
            revision=1,
        )
    )


def question(text, sid, key="q"):
    return dict(
        key=key,
        text=text,
        why="不同的统计口径会影响结论是否成立。",
        kind="unverified_metric",
        evidence=[dict(source="transcript", id=str(sid))],
    )


def test_material_requires_separate_permission_and_returns_page_evidence(setup):
    f = setup
    f.c.prepare("listen")
    f.d.set_materials([MaterialExcerpt("m1", "合成试点", "合成资料：样本只包含熟练用户。", page=6)])
    f.d.live_consent.setChecked(True)
    f.d.analyze_materials()
    assert not batches(f), "授权会中辅助并不授权发送材料全文"
    f.d.material_consent.setChecked(True)
    f.d.analyze_materials()
    sent = batches(f)[-1]
    assert sent.kind.value == "material"
    assert sent.payload["transcript"] == []
    deliver(
        f,
        {
            "schema": 1,
            "claims": [{"text": "样本只包含熟练用户", "evidence": [{"source": "material", "id": "m1"}]}],
        },
    )
    fact = f.d.state.material_brief.claims[0]
    assert fact.evidence[0].page == 6
    assert "合成资料" in fact.evidence[0].text
    f.c.ready("listen-1", False)
    assert f.d.state.material_brief.claims[0].text == "样本只包含熟练用户"
    final(f, 1, "样本只包含熟练用户，请看统计口径。")
    f.d.analyze_live(force=True)
    assert batches(f)[-1].payload["materials"] == [], "材料理解授权不能用于会中转发摘录"


def test_listen_marks_asked_separately_from_answer_and_handoff(setup):
    f = setup
    f.c.prepare("listen")
    f.c.ready("listen", False)
    final(f, 1, "授权前的内容不发送")
    f.d.live_consent.setChecked(True)
    final(f, 2, "初稿里的数字不可靠", status="partial")
    final(f, 3, "这次试点节省了30%工时，但我们还没介绍计算口径。")
    f.d.analyze_live(force=True)
    sent = batches(f)[-1]
    assert [r["id"] for r in sent.payload["transcript"]] == ["3"]
    assert "DO_NOT_SEND_CORRECTION" not in str(sent.payload)
    text = "试点的工时节省是怎么计算的？"
    deliver(f, {"schema": 1, "questions": [question(text, 3)]})
    q = next(iter(f.d.state.questions.values()))
    assert not q.asked and q.text == text
    f.d.questions.setCurrentRow(0)
    f.d.review_selected(pinned=True)
    f.d.review_selected(asked=True)
    assert q.pinned and q.asked
    final(f, 4, "本次没有纳入新用户，但计算口径仍未对齐。")
    f.d.analyze_live(force=True)
    deliver(
        f,
        {
            "schema": 1,
            "questions": [],
            "updates": [
                dict(question_id=q.id, coverage="partial", evidence=[dict(source="transcript", id="4")])
            ],
        },
    )
    assert q.answer_status == "partial" and [e.id for e in q.answer_evidence] == ["4"]
    f.d.show_handoff()
    md = f.d.state.export_markdown()
    assert text in md.split("## 已问 · 未答清")[1].split("##")[0]
    assert "00:00:08" in md and "尚未明确" in md


def test_present_only_real_qa_and_each_subquestion_has_its_own_answer(setup):
    f = setup
    f.c.prepare("present")
    f.c.ready("present", False)
    f.d.live_consent.setChecked(True)
    final(f, 1, "介绍阶段：要不要纳入新用户？")
    f.d.analyze_live(force=True)
    assert not batches(f)
    f.d.enter_qa()
    final(f, 2, "请问这个比例如何计算？是否纳入新用户？")
    final(f, 3, "这个结果没有纳入新用户。")
    f.d.analyze_live(force=True)
    assert batches(f)[-1].transcript_ids == ("2", "3")
    deliver(
        f,
        {
            "schema": 1,
            "questions": [
                question("这个节省比例是如何计算的？", 2, "metric"),
                question("本次样本是否纳入了新用户？", 2, "sample"),
            ],
            "updates": [
                dict(question_id="sample", coverage="possible", evidence=[dict(source="transcript", id="3")])
            ],
        },
    )
    first, second = list(f.d.state.questions.values())
    assert first.asked and second.asked and not first.answer_evidence
    assert [e.id for e in second.answer_evidence] == ["3"] and second.answer_status != "clear"
    assert f.d.questions.count() == 2


def test_revocation_and_superseded_meeting_discard_late_results(setup):
    f = setup
    f.c.prepare("listen")
    f.c.ready("previous", False)
    old = f.d.state
    f.d.live_consent.setChecked(True)
    final(f, 1, "这项改动的收益仍需补充样本。")
    f.d.analyze_live(force=True)
    batch = batches(f)[-1]
    f.d.live_consent.setChecked(False)
    deliver(f, {"schema": 1, "questions": [question("不应出现于撤销授权后的问题列表", 1)]}, batch)
    assert not old.questions
    old.manual_question("保留旧场材料直到新会就绪")
    f.c.prepare("present")
    assert not old.closed and old.questions
    f.c.ready("next", False)
    assert f.d.state is not old and not f.d.state.questions and not f.d.state.live_consent
    deliver(f, {"schema": 1, "questions": [question("新会议绝不能采纳旧场的回包", 1)]}, batch)
    assert not f.d.state.questions


def test_projector_removes_private_workbench_even_if_open(setup):
    f = setup
    f.c.prepare("listen")
    f.c.ready("meeting", False)
    f.d.show()
    QApplication.processEvents()
    assert not f.d.isHidden()
    f.c.set_projector(True)
    assert f.d.isHidden()
    f.c.set_projector(False)
    assert not f.d.isHidden()


def test_periodic_update_waits_for_due_and_for_single_flight(setup, monkeypatch):
    from iris_caption import briefing

    tick = [100.0]
    monkeypatch.setattr(briefing, "monotonic", lambda: tick[0])
    f = setup
    f.c.prepare("listen")
    f.c.ready("meeting", False)
    f.d.live_consent.setChecked(True)
    final(f, 1, "合成测试：成本统计范围是否一致？")
    tick[0] = 124.9
    f.d.timer.timeout.emit()
    assert not batches(f)
    tick[0] = 125.0
    f.d.timer.timeout.emit()
    assert len(batches(f)) == 1
    tick[0] = 160.0
    final(f, 2, "第二批：新用户尚未纳入当前的计算。")
    f.d.timer.timeout.emit()
    assert len(batches(f)) == 1
    deliver(f, {"schema": 1, "questions": []})
    f.d.timer.timeout.emit()
    assert len(batches(f)) == 2
    assert batches(f)[-1].transcript_ids == ("2",)
    deliver(f, {"schema": 1, "questions": []})
    tick[0] = 300
    f.d.timer.timeout.emit()
    assert len(batches(f)) == 2, "没有新定稿时不得为了刷新而发请求"


def test_recovery_preserves_review_material_replacement_invalidates_old_reply(setup):
    f = setup
    f.c.prepare("listen")
    f.d.set_materials([MaterialExcerpt("a", "模拟 A", "仅限第一次会前分析的合成材料。")])
    f.d.material_consent.setChecked(True)
    f.d.excerpt_consent.setChecked(True)
    f.d.analyze_materials()
    old = batches(f)[-1]
    f.d.set_materials([MaterialExcerpt("b", "模拟 B", "新的合成材料。")])
    assert not f.d.state.material_consent and not f.d.state.excerpt_consent
    deliver(
        f, {"schema": 1, "claims": [{"text": "旧材料", "evidence": [{"source": "material", "id": "a"}]}]}, old
    )
    assert f.d.state.material_brief is None
    f.c.ready("meeting", False)
    session = f.d.state
    q = session.manual_question("下一个阶段应讨论哪些问题？")
    f.c.prepare("present")
    assert f.d.state is not session and q.id in session.questions
    f.c.ready("meeting", True)
    assert f.d.state is session and session.questions[q.id].text == q.text


def test_plain_mode_never_constructs_service_and_exports_capture_opening_snapshot(
    setup, tmp_path, monkeypatch
):
    from PySide6.QtWidgets import QFileDialog

    f = setup
    f.c.prepare("plain")
    f.c.ready("plain", False)
    final(f, 1, "普通字幕不产生汇报辅助请求。")
    assert not f.d.analyze_live(force=True) and not f.services
    f.c.prepare("listen")
    f.c.ready("A", False)
    f.d.state.manual_question("保留上一场的快照。")
    f.d.show_handoff()
    assert "保留上一场的快照。" in f.d.wrap.toPlainText()
    dest = tmp_path / "交接.md"

    def change_meeting_during_dialog(*_args, **_kwargs):
        f.c.prepare("present")
        f.c.ready("B", False)
        f.d.state.manual_question("这句绝不可串入旧场快照。")
        return str(dest), "Markdown (*.md)"

    monkeypatch.setattr(QFileDialog, "getSaveFileName", change_meeting_during_dialog)
    f.d.export_handoff()
    content = dest.read_text(encoding="utf-8")
    assert "保留上一场的快照。" in content and "绝不可串入" not in content


def test_verified_evidence_navigation_and_copy_do_not_accept_remote_quote(setup, monkeypatch):
    f = setup
    f.c.prepare("listen")
    f.d.set_materials([MaterialExcerpt("m1", "合成材料", "样本纳入标准仍待说明。", page=7)])
    f.d.live_consent.setChecked(True)
    f.d.excerpt_consent.setChecked(True)
    f.c.ready("review", False)
    final(f, 1, "报告没有给出样本纳入标准，需补充说明。")
    f.d.analyze_live(force=True)
    q = question("样本纳入标准对收益有多少影响？", 1)
    q["evidence"].append({"source": "material", "id": "m1", "text": "远端伪造摘抄", "page": 999})
    deliver(f, {"schema": 1, "questions": [q]})
    refs = f.d.refs
    positions = {refs.itemData(i).source: i for i in range(refs.count())}
    refs.setCurrentIndex(positions["material"])
    f.d.jump()
    assert "第7页" in f.d.detail.toPlainText()
    assert "样本纳入标准仍待说明。" in f.d.detail.toPlainText()
    assert "远端伪造" not in f.d.detail.toPlainText()
    located = []
    monkeypatch.setattr(f.w, "locate_segment", located.append)
    refs.setCurrentIndex(positions["transcript"])
    f.d.jump()
    assert located == ["1"]
    f.d.review_selected(pinned=True)
    copied = []
    monkeypatch.setattr(QApplication, "clipboard", lambda: SimpleNamespace(setText=copied.append))
    f.d.copy_handoff()
    assert "样本纳入标准对收益有多少影响？" in copied[0] and "远端伪造" not in copied[0]
