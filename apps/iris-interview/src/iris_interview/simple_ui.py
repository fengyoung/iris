"""One-resume workspace; the existing store and capture pipeline remain the data boundary."""

from __future__ import annotations

import copy
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Slot, QObject
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QTableWidget,
    QTabWidget,
    QToolButton,
    QMenu,
    QVBoxLayout,
    QWidget,
)

from .catalog import leadership_standard
from .connection_ui import ConnectionDialog
from .evaluation_ui import EvaluationPanel
from .job_ui import JobDialog
from .ocr import IMAGE_SUFFIXES, extract_with_ocr
from .reader_ui import AnnotationReader, IntakePage
from .resume import extract_resume, make_blocks
from .review_flow import AutoReviewController
from .theme import apply_theme
from .ui import MainWindow
from .workers import Job


class _Delivery(QObject):
    """Explicit GUI thread receiver; keep alive through finished, including nested dialogs."""

    def __init__(self, window, work, success, failure, finally_):
        super().__init__(window)
        self.window, self.work = window, work
        self.success, self.failure, self.finally_ = success, failure, finally_
        work.signals.result.connect(self.result)
        work.signals.error.connect(self.error)
        work.signals.finished.connect(self.finished)

    @Slot(object)
    def result(self, value):
        try:
            self.success(value)
        except Exception as exc:
            self.failure(str(exc))

    @Slot(str)
    def error(self, message):
        self.failure(message)

    @Slot()
    def finished(self):
        if self.work in self.window.tasks:
            self.window.tasks.remove(self.work)
        self.finally_()
        self.deleteLater()


class InterviewWindow(MainWindow):
    def __init__(self, root=None):
        self.busy_intake = False
        self.busy_analysis = False
        self.stopping = False
        super().__init__(root)
        self.review_flow = AutoReviewController(self)
        self.review_flow.opened.connect(lambda: self.tabs.setCurrentWidget(self.evaluation))
        self.refresh_roles()

    def build_home(self):
        self.home = QStackedWidget()
        self.intake = IntakePage()
        self.intake.resume_requested.connect(self.import_path)
        self.intake.settings_requested.connect(self.open_settings)
        self.intake.jobs_requested.connect(self.manage_jobs)
        self.intake.history_requested.connect(self.show_history_list)
        self.home.addWidget(self.intake)
        history = QWidget()
        layout = QVBoxLayout(history)
        layout.addWidget(self.button("‹ 返回简历入口", self.intake_home), alignment=Qt.AlignLeft)
        # Full archive controls remain available deliberately outside the main path.
        layout.addWidget(super().build_home())
        self.home.addWidget(history)
        return self.home

    def show_history_list(self):
        if not self.busy_intake:
            self.refresh()
            self.home.setCurrentIndex(1)

    def refresh_roles(self):
        self.intake.set_jobs(self.catalog.list())

    def manage_jobs(self):
        super().manage_jobs()
        self.refresh_roles()

    def intake_home(self):
        self.home.setCurrentIndex(0)
        self.refresh_roles()

    def new_project(self):
        self.intake_home()

    def refresh(self):
        # History lists a preview as such; no confirmation ceremony in this edition.
        super().refresh()
        for index, project in enumerate(self.listed):
            draft = project.get("evaluation", {}).get("draft", {})
            if draft.get("result"):
                self.projects.item(index, 4).setText(str(draft["result"]) + "（预览）")

    def go_home(self):
        if self.review_flow.is_busy:
            self.statusBar().showMessage("正在整理评价，请稍候")
            return
        super().go_home()
        if self.stack.currentIndex() == 0:
            self.intake_home()
            self.review_flow.bind(None)
            self.project = None

    def build_workspace(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 18, 24, 14)
        top = QHBoxLayout()
        top.addWidget(self.button("‹ 首页", self.go_home))
        self.title = QLabel()
        self.title.setTextFormat(Qt.PlainText)
        self.title.setObjectName("heading")
        top.addWidget(self.title, 1)
        self.elapsed = QLabel("00:00")
        top.addWidget(self.elapsed)
        more = QToolButton()
        more.setText("更多")
        more.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(more)
        for label, fn in [
            ("指定或更换岗位", self.change_role),
            ("对照原件校对", self.edit_source),
            ("设置", self.open_settings),
            ("完整备份", self.export_project),
            ("恢复录音", self.recover_recordings),
            ("回听选中片段", self.play_selected),
            ("查看历史版本", self.show_history),
        ]:
            menu.addAction(label, fn)
        self.keep_audio = menu.addAction("本次保留录音")
        self.keep_audio.setCheckable(True)
        self.record = QCheckBox(page)
        self.record.hide()
        self.keep_audio.toggled.connect(self.record.setChecked)
        more.setMenu(menu)
        top.addWidget(more)
        layout.addLayout(top)
        row = QHBoxLayout()
        self.match_text = QLabel("")
        self.match_text.setWordWrap(True)
        self.match_text.setTextFormat(Qt.PlainText)
        self.match_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        row.addWidget(self.match_text, 1)
        self.retry_analysis = self.button("继续分析", self.analyze)
        row.addWidget(self.retry_analysis)
        layout.addLayout(row)
        self.tabs = QTabWidget()
        self.aligned = AnnotationReader()
        self.aligned.changed.connect(self.schedule_save)
        self.tabs.addTab(self.aligned, "简历与批注")
        self.transcripts = QTableWidget(0, 4)
        self.transcripts.setHorizontalHeaderLabels(["时间", "说话人", "文字", "状态"])
        self.transcripts.setEditTriggers(QTableWidget.NoEditTriggers)
        self.transcripts.cellDoubleClicked.connect(self.edit_transcript)
        self.tabs.addTab(self.transcripts, "转写记录")
        self.evaluation = EvaluationPanel()
        self.evaluation.changed.connect(self.schedule_save)
        self.evaluation.evidence_requested.connect(self.locate_evidence)
        self.tabs.addTab(self.evaluation, "评价预览")
        layout.addWidget(self.tabs, 1)
        footer = QHBoxLayout()
        self.audio_levels = {k: QLabel("") for k in ("local", "remote")}
        for label in self.audio_levels.values():
            footer.addWidget(label)
        self.partial_label = QLabel("")
        self.partial_label.setTextFormat(Qt.PlainText)
        self.partial_label.setWordWrap(True)
        self.partial_label.setMaximumHeight(50)
        footer.addWidget(self.partial_label, 1)
        self.pause_button = self.button("暂停", self.pause_capture)
        footer.addWidget(self.pause_button)
        self.record_button = self.button("开始记录", self.toggle_capture, True)
        footer.addWidget(self.record_button)
        layout.addLayout(footer)
        self.save_label = QLabel("")
        self.save_label.setObjectName("muted")
        layout.addWidget(self.save_label)
        return page

    def schedule_save(self):
        if self.project and not self.loading:
            self.save_label.setText("正在保存…")
            self.save_timer.start(350)
            if hasattr(self, "review_flow"):
                self.review_flow.sources_changed()

    def save(self):
        if not self.project:
            return True
        self.save_timer.stop()
        try:
            saved = self.store.save_project(self.project)
            for key in ("revision", "updated_at", "created_at"):
                self.project[key] = saved[key]
            self.project["evaluation"]["needs_review"] = saved["evaluation"]["needs_review"]
            self.save_label.setText("已保存到本机")
            return True
        except Exception as exc:
            self.save_label.setText(f"保存失败：{exc}")
            self.error(str(exc))
            return False

    def tick(self):
        seconds = int(self.current_time())
        self.elapsed.setText(f"{seconds // 60:02d}:{seconds % 60:02d}")
        self.sync_controls()

    def sync_controls(self):
        running = self.runtime is not None
        self.record_button.setText("结束记录" if running else "开始记录")
        self.record_button.setEnabled(
            not self.stopping
            and (
                running
                or (
                    bool(self.project)
                    and not self.busy_analysis
                    and not self.tasks
                    and not self.review_flow.is_busy
                )
            )
        )
        self.pause_button.setVisible(running)
        self.keep_audio.setEnabled(not running)

    def closeEvent(self, event):
        if self.review_flow.is_busy:
            self.statusBar().showMessage("正在保存并整理评价，完成后可退出")
            event.ignore()
            return
        super().closeEvent(event)

    def toggle_capture(self):
        if self.runtime:
            if self.stopping:
                return
            self.stopping = True
            self.sync_controls()
            self.end_capture()
        elif self.project:
            self.start_capture()
        self.sync_controls()

    def on_audio(self, event):
        super().on_audio(event)
        if event.get("type") == "finalized":
            self.stopping = False
            self.partial_label.clear()
            for label in self.audio_levels.values():
                label.clear()
            QTimer.singleShot(0, self.sync_controls)

    def open_project(self, project):
        self.loading = True
        self.project = project
        if not self.runtime:
            self.started_at = None
        if project.get("status") == "interviewing":
            project["status"] = "review"
            project.setdefault("interruptions", []).append({"reason": "重新打开后未自动采集"})
        self.title.setText(project.get("name") or "面试记录")
        self.aligned.bind(project)
        self.evaluation.bind(project)
        self.review_flow.bind(project)
        self.keep_audio.setChecked(False)
        self.refresh_transcripts()
        self.match_text.setText(
            project.get("match_summary")
            or project.get("plan", {}).get("summary")
            or "简历已保存，可开始分析。"
        )
        self.retry_analysis.setVisible(not project.get("match_summary"))
        self.partial_label.clear()
        self.tabs.setCurrentWidget(
            self.evaluation if project.get("evaluation", {}).get("draft") else self.aligned
        )
        self.stack.setCurrentIndex(1)
        self.loading = False
        self.sync_controls()

    def locate_evidence(self, ref):
        self.tabs.setCurrentWidget(self.transcripts)
        for i, row in enumerate(self.project["transcript"]):
            if row["id"] == ref:
                self.transcripts.selectRow(i)
                self.transcripts.scrollToItem(self.transcripts.item(i, 0))
                break

    def open_selected(self):
        p = self.selected_project()
        if p and not p.get("trashed_at"):
            self.open_project(self.store.get_project(p["id"]))

    def launch(self, label, fn, success, failure, final=lambda: None):
        work = Job(fn)
        self.tasks.append(work)
        _Delivery(self, work, success, failure, final)
        self.statusBar().showMessage(label)
        self.pool.start(work)

    def import_path(self, filename):
        if self.busy_intake or self.busy_analysis or self.runtime:
            return
        source = Path(filename)
        specified = self.intake.selected_job_id()
        self.busy_intake = True
        self.intake.setEnabled(False)

        def load():
            value = (
                extract_with_ocr(source)
                if source.suffix.lower() in IMAGE_SUFFIXES | {".pdf"}
                else extract_resume(source)
            )
            if not value.get("text", "").strip():
                raise ValueError("没有提取到简历文字，请更换清晰文件。")
            return value

        def ready(resume):
            p = self.store.create_project(name=source.stem)
            p = self.store.add_attachment(p["id"], source, kind="resume", expected_revision=p["revision"])
            p.update(resume=resume, target_job_id=specified, leadership_standard=leadership_standard())
            self.open_project(self.store.save_project(p))
            # Don't auto-trigger analyze here: show the resume first so the user
            # can see it and confirm whether they want to run analysis (or add a
            # job if none exists yet). The match_text area already shows a prompt.
            if self.catalog.list() and self.preferences.connection_status() == "ready":
                self.analyze()

        def done():
            self.busy_intake = False
            self.intake.setEnabled(True)

        self.launch("正在读取简历…", load, ready, self.error, done)

    def ensure_role(self):
        jobs = self.catalog.list()
        if jobs:
            return jobs
        dialog = JobDialog({"name": "", "jd": "", "dimensions": []}, self)
        dialog.setWindowTitle("首次使用：添加一个目标岗位，之后可重复使用")
        if dialog.exec() != QDialog.Accepted:
            return []
        self.catalog.save(dialog.value())
        self.refresh_roles()
        return self.catalog.list()

    def ensure_connection(self):
        state = self.preferences.connection_status()
        if state == "ready":
            return True
        dialog = ConnectionDialog(self.preferences, self)
        connected = dialog.exec() == QDialog.Accepted
        if connected:
            self.settings = self.preferences.load()
        return connected

    def cloud(self):
        return self.preferences.cloud_service()

    def analyze(self):
        if self.busy_analysis or self.runtime or not self.project:
            return
        try:
            jobs = self.ensure_role()
            if not jobs:
                self.analysis_error("请先添加目标岗位，再开始分析。", config_needed=True)
                return
            if not self.ensure_connection():
                self.analysis_error("请连接模型后再分析。", config_needed=True)
                return
        except Exception as exc:
            self.analysis_error(str(exc), config_needed=True)
            return
        project = self.project
        resume = copy.deepcopy(project["resume"])
        specified = project.get("target_job_id")
        original_questions = copy.deepcopy(project["plan"].get("questions", []))
        self.aligned.setEnabled(False)
        self.busy_analysis = True
        self.retry_analysis.hide()
        self.match_text.setText("正在比对岗位要求，并为简历添加问题…")

        def ready(value):
            if (
                self.project is not project
                or resume != project["resume"]
                or specified != project.get("target_job_id")
            ):
                return
            if original_questions != project["plan"].get("questions", []):
                self.analysis_error("批注已改动，已保留你的版本；需要时可重新分析。")
                return
            summary = value["summary"]
            references = set(value["match"].get("evidence", []))
            snippets = [b["text"].strip()[:100] for b in resume["blocks"] if b["id"] in references]
            if snippets:
                summary += "\n简历依据：" + "；".join(snippets[:2])
            if value["match"].get("gaps"):
                summary += "\n待核实：" + "；".join(value["match"]["gaps"][:3])
            project.update(
                job=value["job_snapshot"]["name"],
                job_snapshot=value["job_snapshot"],
                match=value["match"],
                match_summary=summary,
                plan={"summary": summary, "questions": value["questions"]},
            )
            if self.save():
                self.aligned.bind(project)
                self.match_text.setText(summary)
                self.retry_analysis.hide()
                self.statusBar().showMessage("简历批注已就绪", 4000)

        def done():
            self.busy_analysis = False
            self.aligned.setEnabled(True)
            self.sync_controls()

        self.launch(
            "正在分析简历…",
            lambda: self.cloud().analyze_resume(resume, jobs, specified),
            ready,
            lambda msg: self.analysis_error(msg, config_needed=False),
            done,
        )

    def analysis_error(self, message, config_needed=False):
        if config_needed:
            self.match_text.setText(message)
        else:
            self.match_text.setText("分析未成功，可以直接重试：" + message)
        self.retry_analysis.show()
        self.statusBar().showMessage("补充配置后可继续分析" if config_needed else "临时错误，可直接重试")

    def change_role(self):
        if self.busy_analysis or self.runtime:
            return
        jobs = self.ensure_role()
        if not jobs:
            return
        names = ["从岗位库推荐"] + [j["name"] for j in jobs]
        choice, ok = QInputDialog.getItem(
            self, "目标岗位", "重新匹配并更新本份简历的批注", names, editable=False
        )
        if ok:
            idx = names.index(choice)
            self.project["target_job_id"] = jobs[idx - 1]["id"] if idx else None
            if self.save():
                self.analyze()

    def edit_source(self):
        if self.busy_analysis or self.runtime:
            return
        from .material_ui import ResumeReviewDialog

        p = self.project
        resume = p["resume"]
        files = [a for a in p["attachments"] if a.get("kind") == "resume"]
        source = self.store.attachment_path(p["id"], files[-1]["id"]) if files else None
        dialog = ResumeReviewDialog(source, resume["text"], self)
        if dialog.exec() == QDialog.Accepted and dialog.text() != resume["text"]:
            from PySide6.QtWidgets import QMessageBox

            text = dialog.text()
            resume.update(text=text, blocks=make_blocks(text), verified=True)
            p.update(plan={"questions": []}, match_summary="", match={})
            self.aligned.bind(p)
            if self.save():
                self.match_text.setText("简历文字已更新，批注已清空。")
                self.retry_analysis.show()
                if (
                    QMessageBox.question(
                        self,
                        "重新生成批注",
                        "是否立即重新分析并生成批注？",
                    )
                    == QMessageBox.Yes
                ):
                    self.analyze()

    def open_settings(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("知遇设置")
        dialog.resize(700, 420)
        form = QFormLayout(dialog)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)

        # Show current connection status inline so users know state before clicking.
        status_map = {
            "ready": ("● 已连接", "color: #2a7d4e;"),
            "rejected": ("● 密钥被拒绝，需要更新", "color: #c0392b;"),
            "missing": ("● 未连接", "color: #888;"),
        }
        current_state = self.preferences.connection_status()
        status_text, status_style = status_map.get(current_state, ("● 未知", "color: #888;"))
        self.conn_status_label = QLabel(status_text)
        self.conn_status_label.setStyleSheet(status_style)
        status_row = QHBoxLayout()
        status_row.addWidget(self.conn_status_label, 1)
        connect_btn = QPushButton("连接或更换模型…")

        def open_connection():
            result = ConnectionDialog(self.preferences, dialog).exec()
            if result == QDialog.Accepted:
                self.settings = self.preferences.load()
                new_state = self.preferences.connection_status()
                txt, sty = status_map.get(new_state, ("● 未知", "color: #888;"))
                self.conn_status_label.setText(txt)
                self.conn_status_label.setStyleSheet(sty)
                connect_btn.setText("更换模型…")

        connect_btn.clicked.connect(open_connection)
        status_row.addWidget(connect_btn)
        form.addRow("云端模型", status_row)

        theme = QComboBox()
        theme.addItem("浅色", "light")
        theme.addItem("深色", "dark")
        theme.setCurrentIndex(max(0, theme.findData(self.settings["theme"])))
        form.addRow("界面主题", theme)
        fields = {}
        for key, name in [("asr_model", "Paraformer 语音模型"), ("vad_model", "FSMN 语音检测")]:
            line = QHBoxLayout()
            field = QLineEdit(self.settings.get(key, ""))
            fields[key] = field
            line.addWidget(field, 1)

            def choose(checked=False, field=field):
                path = QFileDialog.getExistingDirectory(dialog, "选择本地模型目录")
                if path:
                    field.setText(path)

            btn = QPushButton("选择目录")
            btn.clicked.connect(choose)
            line.addWidget(btn)
            form.addRow(name, line)
        note = QLabel("模型连接为应用级设置，不随候选人或面试改变。音频在本地转写。")
        note.setWordWrap(True)
        form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() == QDialog.Accepted:
            self.settings = self.preferences.update(
                theme=theme.currentData(), **{k: v.text() for k, v in fields.items()}
            )
            apply_theme(QApplication.instance(), self.settings["theme"])
