"""One-time app connection. No contact with the provider before the user's click."""

from PySide6.QtCore import Qt, QThreadPool, Slot
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from .workers import Job


class ConnectionDialog(QDialog):
    def __init__(self, preferences, parent=None):
        super().__init__(parent)
        self.preferences = preferences
        settings = preferences.load()
        self.setWindowTitle("连接模型")
        self.resize(560, 300)
        layout = QVBoxLayout(self)
        hint = QLabel("只需设置一次。连接测试仅发送测试文字，不发送简历、录音或面试记录。")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("API 密钥（已有连接可留空沿用）")
        self.key.setAccessibleName("API 密钥")
        layout.addWidget(self.key)
        self.toggle = QPushButton("更改接口或模型")
        self.toggle.setCheckable(True)
        layout.addWidget(self.toggle)
        advanced = QWidget()
        form = QFormLayout(advanced)
        self.endpoint = QLineEdit(settings["endpoint"])
        self.model = QLineEdit(settings["model"])
        form.addRow("兼容接口", self.endpoint)
        form.addRow("模型名称", self.model)
        self.toggle.toggled.connect(advanced.setVisible)
        advanced.hide()
        layout.addWidget(advanced)
        self.status = QLabel("密钥仅存储于本机钥匙串。")
        self.status.setTextFormat(Qt.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText("测试并连接")
        self.buttons.button(QDialogButtonBox.Cancel).setText("稍后")
        self.buttons.accepted.connect(self.try_connect)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)
        self.job = None

    @Slot()
    def try_connect(self):
        if self.job is not None:
            return
        endpoint, model, token = self.endpoint.text(), self.model.text(), self.key.text()
        self.setEnabled(False)
        self.status.setText("正在验证接口与模型…")
        connect = self.preferences.connect
        self.job = Job(lambda: connect(endpoint, model, token))
        self.job.signals.result.connect(self._success)
        self.job.signals.error.connect(self._failure)
        QThreadPool.globalInstance().start(self.job)

    @Slot(object)
    def _success(self, _):
        self.job = None
        self.key.clear()
        self.accept()

    @Slot(str)
    def _failure(self, message):
        self.job = None
        self.setEnabled(True)
        self.status.setText(message)

    def reject(self):
        if self.job is None:
            self.key.clear()
            super().reject()

    def closeEvent(self, event):
        if self.job is not None:
            event.ignore()
        else:
            super().closeEvent(event)
