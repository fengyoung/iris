"""In-memory transcript review controls. No indexing or storage outside the meeting."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget


class TranscriptSearch(QWidget):
    changed = Signal()
    live_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.query = QLineEdit()
        self.query.setAccessibleName("搜索本场字幕、校正文字或说话人")
        self.query.setPlaceholderText("搜索本场原文、校正或说话人…")
        self.filters = QComboBox()
        for title, key in [
            ("全部片段", "all"),
            ("中断稿", "interrupted"),
            ("校正失败", "failed"),
            ("校正待确认", "review"),
            ("说话人未确定", "unknown"),
        ]:
            self.filters.addItem(title, key)
        self.count = QLabel()
        back = QPushButton("回到实时")
        back.clicked.connect(self.live_requested.emit)
        for widget in (self.query, self.filters, self.count, back):
            row.addWidget(widget, int(widget is self.query))
        self.query.textChanged.connect(lambda _text: self.changed.emit())
        self.filters.currentIndexChanged.connect(lambda _index: self.changed.emit())

    def matches(self, item):
        term = self.query.text().strip().casefold()
        if term and not any(
            term in str(item.get(key) or "").casefold() for key in ("raw", "corrected", "speaker_name")
        ):
            return False
        key = self.filters.currentData()
        status = item.get("status")
        return (
            key == "all"
            or (key == "interrupted" and status == "interrupted")
            or (key == "failed" and status in {"error", "retry_required", "retry_exhausted"})
            or (key == "review" and status == "correction_review")
            or (key == "unknown" and item.get("speaker_state") in {"unknown", "pending", "overlap"})
        )
