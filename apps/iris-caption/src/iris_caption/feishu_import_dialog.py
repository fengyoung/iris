"""Read one user-selected Feishu document. This dialog does not call an AI service."""

from __future__ import annotations

import threading
from urllib.parse import urlsplit, urlunsplit

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

from . import settings
from .feishu import FeishuClient, FeishuDocument
from .materials_dialog import REDIRECT_URI
from .theme import apply_theme


class _Bridge(QObject):
    finished = Signal(str, object, str)


def _make_client(app_id, entered):
    saved_id = settings.read_settings().get("feishu_app_id", "")
    secret = entered or (settings.get_secret("feishu_app_secret") if saved_id == app_id else "")
    if not secret:
        raise ValueError("missing_secret")
    return FeishuClient(app_id, secret)


def _error_message(op, exc):
    # Never display vendor/transport exceptions: they may contain secrets or URLs.
    if str(exc) == "missing_secret":
        return "请填写个人应用 Secret。更换 App ID 时不能沿用旧应用的密钥。"
    if op == "auth":
        return "无法开始授权，请检查个人 App ID、Secret、回调地址及钥匙串。"
    if op == "exchange":
        return "授权未完成或回调已过期。请点击“打开浏览器授权”重试，文档链接已保留。"
    return "未能读取文档。若未授权或授权过期，请在下方授权；也请检查网络和文档只读权限。"


class FeishuImportDialog(QDialog):
    """After Accepted, document is the exact locally previewed FeishuDocument."""

    def __init__(self, parent=None, *, initial_url=""):
        super().__init__(parent)
        apply_theme(self)
        self.setWindowTitle("从飞书导入本场材料")
        self.resize(660, 540)
        self.document = self._preview = self._oauth = None
        self._cancelled = threading.Event()
        self._busy = False
        self._bridge = _Bridge(self)
        self._bridge.finished.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("读取权限来自飞书；导入只放入本场内存，不会开启云端理解或发送材料。"))
        self.url = QLineEdit(initial_url)
        self.url.setPlaceholderText("粘贴飞书 docx 文档或 wiki 知识库文档链接")
        self.url.setAccessibleName("飞书文档链接")
        layout.addWidget(self.url)
        row = QHBoxLayout()
        self.read_button = QPushButton("读取并预览")
        row.addWidget(self.read_button)
        self.config_button = QPushButton("飞书应用与授权…")
        row.addWidget(self.config_button)
        layout.addLayout(row)
        self.auth_box = QGroupBox("个人应用 · 只读文档与知识库权限")
        form = QFormLayout(self.auth_box)
        try:
            saved_id = settings.read_settings().get("feishu_app_id", "")
        except (ValueError, OSError):
            saved_id = ""
        self.app_id = QLineEdit(saved_id)
        self.secret = QLineEdit()
        self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.secret.setPlaceholderText("同一应用可留空，使用钥匙串中的密钥")
        self.redirect = QLineEdit(REDIRECT_URI)
        self.callback = QLineEdit()
        self.callback.setEchoMode(QLineEdit.EchoMode.Password)
        self.callback.setPlaceholderText("粘贴浏览器地址栏完整回调（含 code 与 state）")
        form.addRow("App ID", self.app_id)
        form.addRow("App Secret", self.secret)
        form.addRow("已登记回调地址", self.redirect)
        self.auth_button = QPushButton("打开浏览器授权")
        form.addRow(self.auth_button)
        form.addRow("授权后回调", self.callback)
        self.exchange_button = QPushButton("完成授权并读取")
        form.addRow(self.exchange_button)
        layout.addWidget(self.auth_box)
        self.auth_box.setVisible(not bool(saved_id))
        self.status = QLabel("输入链接后点击读取。")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.preview = QTextEdit()
        self.preview.setReadOnly(True)
        layout.addWidget(self.preview)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        self.import_button = buttons.addButton("确认导入本场", QDialogButtonBox.ButtonRole.AcceptRole)
        layout.addWidget(buttons)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        self.config_button.clicked.connect(lambda: self.auth_box.setVisible(self.auth_box.isHidden()))
        self.url.textChanged.connect(self._clear_preview)
        for field in [self.app_id, self.secret, self.redirect]:
            field.textChanged.connect(self._identity_changed)
        self.callback.textChanged.connect(self._refresh)
        self.read_button.clicked.connect(self.read_document)
        self.auth_button.clicked.connect(self.authorize)
        self.exchange_button.clicked.connect(self.exchange)
        self._refresh()

    def _clear_preview(self):
        self._preview = None
        self.preview.clear()
        self._refresh()

    def _identity_changed(self):
        if self._oauth:
            self._oauth.close()
            self._oauth = None
        self.callback.clear()
        self._clear_preview()

    def _refresh(self):
        self.url.setEnabled(not self._busy)
        self.auth_box.setEnabled(not self._busy)
        self.config_button.setEnabled(not self._busy)
        self.read_button.setEnabled(not self._busy and bool(self.url.text().strip()))
        self.auth_button.setEnabled(not self._busy and bool(self.app_id.text().strip()))
        self.exchange_button.setEnabled(not self._busy and bool(self._oauth and self.callback.text().strip()))
        self.import_button.setEnabled(not self._busy and self._preview is not None)

    def _url(self):
        try:
            url = self.url.text().strip()
            FeishuClient.parse_document_url(url)
            parsed = urlsplit(url)
            return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
        except ValueError:
            self.status.setText("请输入 HTTPS 飞书 docx 或 wiki 文档链接。")
            return None

    def _start(self, op, work):
        if self._busy or self._cancelled.is_set():
            return
        self._busy = True
        self._clear_preview()
        self.status.setText("正在处理，请稍候…")
        cancelled, bridge = self._cancelled, self._bridge

        def run():
            result, error = None, ""
            try:
                result = work()
            except Exception as exc:
                error = _error_message(op, exc)
            if cancelled.is_set():
                if op == "auth" and result:
                    result[0].close()
                return
            try:
                bridge.finished.emit(op, result, error)
            except RuntimeError:
                if op == "auth" and result:
                    result[0].close()

        threading.Thread(target=run, name="caption-feishu-import", daemon=True).start()

    def read_document(self):
        url = self._url()
        app_id, secret = self.app_id.text().strip(), self.secret.text()
        if not url:
            return
        if not app_id:
            self.auth_box.show()
            self.status.setText("请先配置个人飞书 App ID，再读取文档。")
            return

        def read():
            with _make_client(app_id, secret) as client:
                return client.fetch_document(url)

        self._start("read", read)

    def authorize(self):
        if self._busy or self._cancelled.is_set():
            return
        self._identity_changed()
        app_id, secret = self.app_id.text().strip(), self.secret.text()
        redirect = self.redirect.text().strip()

        def begin():
            client = _make_client(app_id, secret)
            try:
                return client, client.authorization_url(redirect)
            except Exception:
                client.close()
                raise

        self._start("auth", begin)

    def exchange(self):
        url = self._url()
        if not url or self._busy or not self._oauth:
            return
        client, self._oauth = self._oauth, None
        callback, secret = self.callback.text().strip(), self.secret.text()
        self.callback.clear()
        self.secret.clear()

        def finish():
            with client:
                client.exchange_redirect(callback)
                if self._cancelled.is_set():
                    return None
                if secret:
                    settings.set_secret("feishu_app_secret", secret)
                settings.save_settings({"feishu_app_id": client.app_id})
                return client.fetch_document(url)

        self._start("exchange", finish)

    def _finished(self, op, result, error):
        if self._cancelled.is_set():
            if op == "auth" and result:
                result[0].close()
            return
        self._busy = False
        if error:
            self.status.setText(error)
            self.auth_box.show()
        elif op == "auth":
            self._oauth, url = result
            opened = QDesktopServices.openUrl(QUrl(url))
            self.status.setText(
                "已打开浏览器；授权后请粘贴地址栏的完整回调地址。"
                if opened
                else "未能打开浏览器，请检查系统默认浏览器。"
            )
        elif isinstance(result, FeishuDocument) and result.text.strip():
            self._preview = result
            self.preview.setPlainText(result.title + "\n\n" + result.text[:1200])
            size = len(result.text.strip())
            self.status.setText(f"已读取 {size} 字。上方预览前 1200 字；确认后最多采用前 {min(size, 12000)} 字。")
        else:
            self.status.setText("文档没有可导入的文字内容。")
        self._refresh()

    def accept(self):
        if not self._busy and self._preview is not None:
            self.document = self._preview
            self.done(QDialog.DialogCode.Accepted)

    def done(self, result):
        self._cancelled.set()
        if self._oauth:
            self._oauth.close()
            self._oauth = None
        if result != QDialog.DialogCode.Accepted:
            self.document = None
        super().done(result)
