"""Desktop resume intake and a compact reader for source-linked interview questions."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .ocr import IMAGE_SUFFIXES

SUPPORTED = {".pdf", ".docx", ".md", ".txt"} | IMAGE_SUFFIXES
FILE_FILTER = "简历 (" + " ".join("*" + suffix for suffix in sorted(SUPPORTED)) + ")"


def _plain(text: str, name: str = "") -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.PlainText)
    label.setObjectName(name)
    label.setWordWrap(True)
    return label


class _ReadingText(QLabel):
    """Selectable plain text with a keyboard-accessible source highlight."""

    activated = Signal()

    def __init__(self, text, name):
        super().__init__(text)
        self.setObjectName(name)
        self.setTextFormat(Qt.PlainText)
        self.setWordWrap(True)
        self.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.setMinimumWidth(1)
        policy = QSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.activated.emit()
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.activated.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class AnnotationReader(QWidget):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.project = {}
        self.rows = {}
        self.highlight_block = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        layout.addWidget(self.scroll)
        self.bind({})

    def bind(self, project):
        preserve = self.project is project or bool(
            project.get("id") and project["id"] == self.project.get("id")
        )
        offset = self.scroll.verticalScrollBar().value() if preserve else 0
        self.project = project
        if not preserve:
            self.highlight_block = None
        blocks = project.get("resume", {}).get("blocks", [])
        questions_by_block = self._annotations({block["id"] for block in blocks})
        body = QWidget()
        stack = QVBoxLayout(body)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.setSpacing(0)
        stack.setAlignment(Qt.AlignTop)
        self.rows = {}
        for block in blocks:
            stack.addWidget(self._row(block, questions_by_block.get(block["id"], [])))
        if not blocks:
            stack.addWidget(_plain(project.get("resume", {}).get("text") or "尚无简历原文", "muted"))
        self.scroll.setWidget(body)
        self.scroll.verticalScrollBar().setValue(offset)

    def _annotations(self, block_ids):
        """Distribute up to 5 questions across blocks: first pass one per block,
        second pass fills remaining slots, so every block gets at least one question
        before any block gets a second.
        """
        eligible = [
            q
            for q in self.project.get("plan", {}).get("questions", [])
            if q.get("block_id") in block_ids and q.get("text", "").strip()
        ]
        # Preserve per-block order; deduplicate block slots across two rounds.
        seen_first: dict[str, bool] = {}
        first_round: list = []
        second_round: list = []
        for q in eligible:
            bid = q["block_id"]
            if bid not in seen_first:
                seen_first[bid] = True
                first_round.append(q)
            else:
                second_round.append(q)
        selected = (first_round + second_round)[:5]
        by_block: dict[str, list] = {}
        for q in selected:
            by_block.setdefault(q["block_id"], []).append(q)
        return by_block

    def _row(self, block, questions):
        block_id = block["id"]
        row = QFrame()
        row.setObjectName("activeRow" if self.highlight_block == block_id else "resumeRow")
        self.rows[block_id] = row
        columns = QGridLayout(row)
        columns.setContentsMargins(14, 8, 14, 8)
        columns.setHorizontalSpacing(20)
        columns.setColumnStretch(0, 3)
        columns.setColumnStretch(1, 2)
        source = _ReadingText(block["text"], "sourceText")
        source.activated.connect(lambda: self.highlight(block_id))
        columns.addWidget(source, 0, 0, Qt.AlignTop)
        if questions:
            margin = QVBoxLayout()
            margin.setContentsMargins(0, 0, 0, 0)
            margin.setSpacing(6)
            for question in questions:
                margin.addWidget(self._annotation(block_id, question))
            columns.addLayout(margin, 0, 1, Qt.AlignTop)
        return row

    def _annotation(self, block_id, question):
        widget = QWidget()
        widget.setObjectName("annotation")
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        title = _ReadingText(question["text"], "annotationText")
        title.activated.connect(lambda: self.highlight(block_id))
        layout.addWidget(title)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        for caption, callback in [("编辑", self._edit), ("删除", self._delete)]:
            button = QToolButton()
            button.setText(caption)
            button.setAutoRaise(True)
            button.clicked.connect(lambda checked=False, fn=callback: fn(question))
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)
        return widget

    def highlight(self, block_id):
        previous = self.highlight_block
        self.highlight_block = block_id
        for key in {previous, block_id}:
            row = self.rows.get(key)
            if row is not None:
                row.setObjectName("activeRow" if key == block_id else "resumeRow")
                row.style().unpolish(row)
                row.style().polish(row)
                row.update()

    def _edit(self, question):
        self.highlight(question["block_id"])
        text, ok = QInputDialog.getMultiLineText(self, "编辑旁注", "面试问题", question["text"])
        if ok and text.strip() and text.strip() != question["text"]:
            question.update(text=text.strip(), manual=True)
            self.bind(self.project)
            self.changed.emit()

    def _delete(self, question):
        self.project["plan"]["questions"].remove(question)
        self.bind(self.project)
        self.changed.emit()


class IntakePage(QWidget):
    resume_requested = Signal(str)
    history_requested = Signal()
    settings_requested = Signal()
    jobs_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(32, 24, 32, 24)
        top = QHBoxLayout()
        top.addWidget(_plain("知遇", "heading"))
        top.addStretch()
        for caption, signal in [
            ("历史", self.history_requested),
            ("岗位库", self.jobs_requested),
            ("设置", self.settings_requested),
        ]:
            button = QToolButton()
            button.setText(caption)
            button.setAutoRaise(True)
            button.clicked.connect(signal.emit)
            top.addWidget(button)
        outer.addLayout(top)
        outer.addStretch()
        panel = QFrame()
        panel.setObjectName("resumeRow")
        panel.setMaximumWidth(640)
        panel.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        form = QVBoxLayout(panel)
        form.setContentsMargins(24, 24, 24, 20)
        form.setSpacing(14)
        form.addWidget(_plain("拖入一份简历", "heading"))
        form.addWidget(_plain("支持 PDF、Word (.docx)、文本和图片", "muted"))
        row = QHBoxLayout()
        self.jobs = QComboBox()
        self.jobs.setAccessibleName("目标岗位")
        self.set_jobs([])
        row.addWidget(_plain("目标岗位"))
        row.addWidget(self.jobs, 1)
        form.addLayout(row)
        choose = QPushButton("选择简历")
        choose.setObjectName("primary")
        choose.clicked.connect(self.choose_file)
        form.addWidget(choose, alignment=Qt.AlignLeft)
        self.feedback = _plain("", "error")
        self.feedback.hide()
        form.addWidget(self.feedback)
        center = QHBoxLayout()
        center.addStretch(1)
        center.addWidget(panel, 4)
        center.addStretch(1)
        outer.addLayout(center)
        outer.addStretch()

    def set_jobs(self, jobs):
        selected = self.selected_job_id()
        self.jobs.clear()
        self.jobs.addItem("自动推荐匹配岗位", None)
        for job in jobs:
            self.jobs.addItem(job["name"], job["id"])
        self.jobs.setCurrentIndex(max(self.jobs.findData(selected), 0))

    def selected_job_id(self) -> str | None:
        return self.jobs.currentData()

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择一份简历", "", FILE_FILTER)
        if path:
            self._submit([Path(path)])

    def _error(self, text):
        self.feedback.setText(text)
        self.feedback.show()

    def _validate(self, paths):
        if len(paths) != 1:
            return "请每次选择一份简历。"
        path = paths[0]
        if not path.is_file():
            return "请选择本地简历文件。"
        if path.suffix.lower() not in SUPPORTED:
            return "暂不支持此格式，请选择 PDF、DOCX、文本或图片。"
        return ""

    def _submit(self, paths):
        message = self._validate(paths)
        if message:
            self._error(message)
            return False
        self.feedback.hide()
        self.resume_requested.emit(str(paths[0]))
        return True

    def _drop_paths(self, event):
        urls = event.mimeData().urls()
        if not urls or any(not url.isLocalFile() for url in urls):
            self._error("请从访达拖入本地简历文件。")
            return None
        return [Path(url.toLocalFile()) for url in urls]

    def dragEnterEvent(self, event):
        paths = self._drop_paths(event)
        if paths is not None:
            message = self._validate(paths)
            if not message:
                self.feedback.hide()
                event.acceptProposedAction()
                return
            self._error(message)
        event.ignore()

    def dropEvent(self, event):
        paths = self._drop_paths(event)
        if paths is not None and self._submit(paths):
            event.acceptProposedAction()
        else:
            event.ignore()
