"""Headless synthetic reader and intake interactions; no model, network or devices."""

from pathlib import Path

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import (
    QFileDialog,
    QInputDialog,
    QLabel,
    QPushButton,
    QScrollArea,
    QToolButton,
    QWidget,
)

from iris_interview.reader_ui import AnnotationReader, IntakePage
from iris_interview.theme import apply_theme


def project():
    return {
        "id": "demo",
        "resume": {
            "blocks": [
                {"id": "b0", "text": "<b>原样展示</b>\n"},
                {"id": "b1", "text": "这是一段完整的合成项目经历。" * 250 + "【末尾】"},
                {"id": "b2", "text": "合成技术经验\n第二行"},
            ]
        },
        "plan": {
            "questions": [
                {"id": f"q{i}", "text": f"具体问题{i}？", "block_id": block}
                for i, block in enumerate(["b0", "b0", "b2"])
            ]
        },
    }


def test_reader_aligns_plain_text_without_empty_cards(qt_application_lifetime):
    reader = AnnotationReader()
    doc = project()
    reader.resize(720, 340)
    reader.bind(doc)
    reader.show()
    qt_application_lifetime.processEvents()
    try:
        assert reader.findChildren(QScrollArea) == [reader.scroll]
        assert reader.scroll.verticalScrollBar().maximum() > 0
        for block in doc["resume"]["blocks"]:
            source = reader.rows[block["id"]].findChild(QLabel, "sourceText")
            assert source.text() == block["text"]
            assert source.textFormat() == Qt.PlainText
        assert reader.rows["b1"].findChild(QWidget, "annotation") is None
        assert len(reader.rows["b0"].findChildren(QWidget, "annotation")) == 2
        long_text = reader.rows["b1"].findChild(QLabel, "sourceText")
        assert long_text.height() >= long_text.heightForWidth(long_text.width())
        assert reader.rows["b2"].y() >= reader.rows["b1"].height()
        for theme in ("dark", "light"):
            apply_theme(qt_application_lifetime, theme)
            source = reader.rows["b0"].findChild(QLabel, "sourceText")
            QTest.mouseClick(source, Qt.LeftButton)
            assert reader.rows["b0"].objectName() == "activeRow"
            annotation = reader.rows["b2"].findChild(QLabel, "annotationText")
            QTest.mouseClick(annotation, Qt.LeftButton)
            assert reader.rows["b2"].objectName() == "activeRow"
            assert reader.rows["b0"].objectName() == "resumeRow"
    finally:
        reader.close()


def test_edit_delete_only_changes_question(qt_application_lifetime, monkeypatch):
    reader = AnnotationReader()
    doc = project()
    reader.bind(doc)
    spy = QSignalSpy(reader.changed)
    source = doc["resume"]["blocks"][2]["text"]
    monkeypatch.setattr(QInputDialog, "getMultiLineText", lambda *args: ("改写的问题", True))
    next(b for b in reader.rows["b2"].findChildren(QToolButton) if b.text() == "编辑").click()
    assert spy.count() == 1
    assert doc["plan"]["questions"][2] == {"id": "q2", "block_id": "b2", "text": "改写的问题", "manual": True}
    assert reader.rows["b2"].findChild(QLabel, "annotationText").text() == "改写的问题"
    next(b for b in reader.rows["b2"].findChildren(QToolButton) if b.text() == "删除").click()
    assert spy.count() == 2
    assert len(doc["plan"]["questions"]) == 2
    assert reader.rows["b2"].findChild(QWidget, "annotation") is None
    assert reader.rows["b2"].findChild(QLabel, "sourceText").text() == source


def test_reader_handles_legacy_more_than_five_without_truncating_plan(qt_application_lifetime):
    reader = AnnotationReader()
    doc = project()
    questions = doc["plan"]["questions"]
    questions.extend({"id": f"extra{i}", "text": f"问题{i}", "block_id": "b0"} for i in range(8))
    reader.bind(doc)
    assert len(reader.scroll.widget().findChildren(QWidget, "annotation")) == 5
    assert len(questions) == 11
    reader.bind({})
    assert not reader.rows


def events(urls):
    mime = QMimeData()
    mime.setUrls(urls)
    return (
        mime,
        QDragEnterEvent(QPoint(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier),
        QDropEvent(QPointF(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier),
    )


def test_intake_valid_drop_and_job_selection(qt_application_lifetime, tmp_path):
    intake = IntakePage()
    spy = QSignalSpy(intake.resume_requested)
    resume = tmp_path / "合成简历.TXT"
    resume.write_text("合成经历")
    intake.set_jobs([{"id": "eng", "name": "合成工程岗"}])
    assert intake.selected_job_id() is None
    intake.jobs.setCurrentIndex(1)
    assert intake.selected_job_id() == "eng"
    intake.set_jobs([{"id": "eng", "name": "新名称"}])
    assert intake.selected_job_id() == "eng"
    mime, enter, drop = events([QUrl.fromLocalFile(str(resume))])
    intake.dragEnterEvent(enter)
    assert enter.isAccepted() and spy.count() == 0
    intake.dropEvent(drop)
    assert drop.isAccepted() and spy.count() == 1 and spy.at(0) == [str(resume)]
    intake.set_jobs([])
    assert intake.selected_job_id() is None


@pytest.mark.parametrize("kind", ["multiple", "remote", "directory", "unknown", "missing"])
def test_invalid_drop_shows_hint_without_emitting(qt_application_lifetime, tmp_path, kind):
    page = IntakePage()
    resume = tmp_path / "synthetic.txt"
    resume.write_text("合成简历")
    other = tmp_path / "unsupported.exe"
    other.write_bytes(b"dummy")
    url = QUrl.fromLocalFile(str(resume))
    urls = {
        "multiple": [url, url],
        "remote": [QUrl("https://example.invalid/file.pdf")],
        "directory": [QUrl.fromLocalFile(str(tmp_path))],
        "unknown": [QUrl.fromLocalFile(str(other))],
        "missing": [QUrl.fromLocalFile(str(tmp_path / "missing.pdf"))],
    }[kind]
    spy = QSignalSpy(page.resume_requested)
    mime, enter, drop = events(urls)
    page.dragEnterEvent(enter)
    assert not enter.isAccepted()
    page.dropEvent(drop)
    assert not drop.isAccepted() and spy.count() == 0
    assert page.feedback.text() and not page.feedback.isHidden()


def test_picker_and_secondary_actions(qt_application_lifetime, tmp_path, monkeypatch):
    page = IntakePage()
    fake = tmp_path / "synthetic.md"
    fake.write_text("# 合成简历")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(fake), ""))
    spy = QSignalSpy(page.resume_requested)
    page.findChild(QPushButton, "primary").click()
    assert Path(spy.at(0)[0]) == fake
    for text, signal in [
        ("设置", page.settings_requested),
        ("历史", page.history_requested),
        ("岗位库", page.jobs_requested),
    ]:
        observed = QSignalSpy(signal)
        next(b for b in page.findChildren(QToolButton) if b.text() == text).click()
        assert observed.count() == 1
