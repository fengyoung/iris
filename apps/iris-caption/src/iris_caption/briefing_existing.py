"""Explicit, read-only reuse of current meeting material. No I/O or cloud consent."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QListWidget, QListWidgetItem, QVBoxLayout

from .materials import MaterialIndex
from .theme import apply_theme


class ExistingMaterialDialog(QDialog):
    def __init__(self, parent, index: MaterialIndex):
        super().__init__(parent)
        self.index = index
        self.selection: tuple[str, str, str | None] | None = None
        self.setWindowTitle("从本场会议资料选取")
        self.resize(520, 360)
        apply_theme(self)
        layout = QVBoxLayout(self)
        self.notice = QLabel("选择一份资料加入本次汇报。本地正文不会上传；飞书资料将按当前权限重新读取。")
        self.notice.setTextFormat(Qt.TextFormat.PlainText)
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        self.list = QListWidget()
        self.list.setAccessibleName("本场会议资料")
        layout.addWidget(self.list, 1)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.ok = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok.setText("选取")
        self.ok.setEnabled(False)
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        layout.addWidget(self.buttons)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self.list.currentItemChanged.connect(self._sync)
        self._reload()

    def _reload(self):
        self.list.clear()
        for choice in self.index.briefing_choices():
            origin = "飞书／远程（重新读取）" if choice.remote else "本地文字"
            if not choice.available:
                origin = "待复验，暂不可选"
            item = QListWidgetItem(f"{choice.name} · {origin} · {choice.chars} 字")
            item.setData(Qt.ItemDataRole.UserRole, choice)
            if not choice.available:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled & ~Qt.ItemFlag.ItemIsSelectable)
            self.list.addItem(item)
        if not self.list.count():
            self.notice.setText("暂无可选的本场会议资料，可先从会议资料添加，或直接导入文件／飞书链接。")

    def _sync(self, item, _previous):
        self.ok.setEnabled(bool(item and item.flags() & Qt.ItemFlag.ItemIsEnabled))

    def accept(self):
        item = self.list.currentItem()
        if item is None or not item.flags() & Qt.ItemFlag.ItemIsEnabled:
            return
        self.selection = self.index.resolve_briefing_choice(item.data(Qt.ItemDataRole.UserRole))
        if self.selection is None:
            self._reload()
            self.notice.setText(
                "资料已变化、已移除或来源不受支持。请重新选择，远程资料可在会议资料中先复验。"
            )
            return
        super().accept()


def select_existing(parent, index: MaterialIndex) -> tuple[str, str, str | None] | None:
    """Return (name, local_text, None) or (name, '', Feishu_link_to_refetch).

    Caller must still check the bound meeting/index/workspace after the modal
    returns; switching sessions must not adopt the previous meeting's choice.
    """
    dialog = ExistingMaterialDialog(parent, index)
    return dialog.selection if dialog.exec() == QDialog.DialogCode.Accepted else None
