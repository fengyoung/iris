"""Bind optional private workspaces to confirmed capture, not to a pending attempt."""

from uuid import uuid4

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QInputDialog, QMessageBox

from .briefing import BriefingMode, BriefingSession
from .briefing_ui import BriefingDock, MODES


class BriefingCoordinator:
    def __init__(self, window, service_factory):
        self.window = window
        self.dock = BriefingDock(window, service_factory)
        window.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)
        self.dock.hide()
        self.active = self.draft = self.meeting_id = None
        self.private_hidden = False
        self.was_visible = False
        self.prepare_action = window.meeting_menu.addAction("准备下一场汇报…")
        self.prepare_action.triggered.connect(self.choose_mode)
        self.open_action = window.meeting_menu.addAction("本场汇报工作台…")
        self.open_action.triggered.connect(self.open_current)
        self.open_action.setEnabled(False)
        # Do not expose QMainWindow's default dock toggle in the projector context menu.
        window.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)

    def choose_mode(self):
        if self.private_hidden or self.window.capture_state not in {"idle", "error"}:
            self.window.set_status("请在开会前准备下一场汇报。")
            return
        labels = list(MODES.values())
        idx = list(MODES).index(self.draft.mode.value) if self.draft else 0
        value, ok = QInputDialog.getItem(
            self.window, "准备下一场会议", "选择本场身份；普通字幕不使用云端汇报辅助。", labels, idx, False
        )
        if ok:
            mode = list(MODES)[labels.index(value)]
            if self.draft and self.draft.mode.value != mode:
                if (
                    QMessageBox.question(
                        self.window,
                        "更换准备模式",
                        "是否丢弃当前会前草稿？已开始的会议不受影响。",
                        QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                        QMessageBox.StandardButton.Cancel,
                    )
                    != QMessageBox.StandardButton.Discard
                ):
                    return
            self.prepare(mode)

    def prepare(self, mode):
        if self.private_hidden or self.window.capture_state not in {"idle", "error"}:
            return False
        if not self.draft or self.draft.mode != BriefingMode(mode):
            if self.draft:
                self.draft.close()
            self.draft = BriefingSession(mode, session_id=uuid4().hex)
        self.dock.bind(self.draft, prep=True)
        if self.draft.mode != BriefingMode.PLAIN:
            self.dock.show()
            self.dock.raise_()
        else:
            self.dock.hide()
        return True

    def ready(self, session_id, resume=False):
        if resume and self.meeting_id == session_id:
            if self.active is not None and self.dock.state is not self.active:
                self.open_current()
            return
        self.dock.cancel()
        if self.active:
            self.active.close()
        self.meeting_id = session_id
        self.active = self.draft or BriefingSession("plain", session_id=session_id)
        self.draft = None
        self.dock.bind(self.active)
        enabled = self.active.mode != BriefingMode.PLAIN and not self.private_hidden
        self.open_action.setEnabled(enabled)
        self.dock.setVisible(enabled)

    def final(self, segment):
        if self.active and self.active.mode != BriefingMode.PLAIN:
            self.active.ingest(segment)

    def open_current(self):
        if self.private_hidden or not self.active or self.active.mode == BriefingMode.PLAIN:
            return
        if self.dock.state is not self.active:
            self.dock.bind(self.active)
        self.dock.show()
        self.dock.raise_()

    def set_projector(self, enabled):
        self.private_hidden = enabled
        self.prepare_action.setEnabled(not enabled)
        self.open_action.setEnabled(
            not enabled and self.active is not None and self.active.mode != BriefingMode.PLAIN
        )
        if enabled:
            self.was_visible = self.dock.isVisible()
            self.dock.hide()
        elif self.was_visible and self.dock.state and self.dock.state.mode != BriefingMode.PLAIN:
            self.dock.show()

    def configuration_changed(self):
        if self.dock.state:
            self.dock.bind(self.dock.state, self.dock.is_prep)
            self.dock.status.setText("云端配置已变更，旧请求已取消。")

    def close(self):
        self.dock.cancel()
        self.dock.hide()
        for state in (self.active, self.draft):
            if state:
                state.close()
