"""Exercise dialog transitions offline, without invoking native credential APIs."""
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit
from iris_interview.connection_ui import ConnectionDialog
from iris_interview.preferences import DEFAULTS
from iris_interview.services import CredentialRejectedError


class Dummy:
    def __init__(self, failing=False):
        self.calls = []
        self.failing = failing

    def load(self):
        return dict(DEFAULTS)

    def connect(self, endpoint, model, secret):
        self.calls.append((endpoint, model, secret))
        if self.failing:
            raise CredentialRejectedError('密钥无效')


def drive(dialog):
    loop = QEventLoop()
    poll = QTimer()
    poll.timeout.connect(lambda: loop.quit() if dialog.job is None else None)
    poll.start(10)
    QTimer.singleShot(3000, loop.quit)
    loop.exec()
    poll.stop()
    assert dialog.job is None


def test_connection_only_probes_after_click(monkeypatch):
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    app = QApplication.instance() or QApplication([])
    prefs = Dummy()
    dialog = ConnectionDialog(prefs)
    dialog.show()
    assert dialog.key.echoMode() == QLineEdit.Password and dialog.endpoint.isHidden() is False
    assert not dialog.endpoint.isVisible() and not prefs.calls
    dialog.toggle.click()
    assert dialog.endpoint.isVisible()
    dialog.key.setText('dummy')
    dialog.try_connect()
    drive(dialog)
    assert prefs.calls == [(DEFAULTS['endpoint'], DEFAULTS['model'], 'dummy')]
    assert dialog.result() == QDialog.Accepted and dialog.key.text() == ''
    dialog.deleteLater()
    app.processEvents()


def test_failed_probe_dialog_remains_editable(monkeypatch):
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    app = QApplication.instance() or QApplication([])
    prefs = Dummy(failing=True)
    dialog = ConnectionDialog(prefs)
    dialog.show()
    dialog.key.setText('fake')
    dialog.try_connect()
    drive(dialog)
    assert dialog.isEnabled() and dialog.isVisible() and dialog.status.text() == '密钥无效'
    dialog.reject()
    assert dialog.result() == QDialog.Rejected and not dialog.key.text()
    dialog.deleteLater()
    app.processEvents()
