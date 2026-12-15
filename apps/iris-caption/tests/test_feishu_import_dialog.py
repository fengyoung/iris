"""Synthetic public API fixtures; no network, real browser, credential or user data."""

import threading
import time
from unittest.mock import Mock

import pytest
from PySide6.QtWidgets import QDialog
from iris_caption import feishu_import_dialog as mod
from iris_caption.feishu import FeishuClient, FeishuDocument

URL = "https://example.feishu.cn/wiki/Demo123"


def until(app, check):
    deadline = time.monotonic() + 3
    while not check() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.002)
    assert check()


@pytest.fixture
def env(monkeypatch):
    class Client:
        parse_document_url = staticmethod(FeishuClient.parse_document_url)
        instances = []
        authorized = True

        def __init__(self, app_id, secret):
            self.app_id, self.secret, self.closed = app_id, secret, False
            self.instances.append(self)

        def fetch_document(self, url):
            assert threading.current_thread() is not threading.main_thread()
            if not Client.authorized:
                raise RuntimeError("SENSITIVE CALLBACK TOKEN")
            return FeishuDocument("演示", "正文", url, "Demo123")

        def authorization_url(self, redirect):
            self.redirect = redirect
            return "https://accounts.feishu.cn/demo"

        def exchange_redirect(self, callback):
            assert callback == "fake_callback"
            Client.authorized = True

        def close(self):
            self.closed = True

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.close()

    cfg = {"feishu_app_id": "demo"}
    monkeypatch.setattr(mod, "FeishuClient", Client)
    monkeypatch.setattr(mod.settings, "read_settings", lambda: dict(cfg))
    monkeypatch.setattr(mod.settings, "save_settings", cfg.update)
    monkeypatch.setattr(mod.settings, "get_secret", lambda _: "synthetic")
    monkeypatch.setattr(mod.settings, "set_secret", Mock())
    monkeypatch.setattr(mod.QDesktopServices, "openUrl", Mock(return_value=True))
    return Client


def test_direct_read_requires_confirmation_and_scrubs_query(app, env):
    d = mod.FeishuImportDialog(initial_url=URL + "?token=NOT_FOR_STORAGE")
    d.read_button.click()
    until(app, lambda: not d._busy)
    assert d.document is None and d.import_button.isEnabled()
    assert d.preview.toPlainText() == "演示\n\n正文" and env.instances[0].closed
    d.import_button.click()
    assert d.result() == QDialog.DialogCode.Accepted and d.document.url == URL
    mod.QDesktopServices.openUrl.assert_not_called()


def test_expiry_inline_authorization_retains_link_and_retries_read(app, env):
    env.authorized = False
    d = mod.FeishuImportDialog(initial_url=URL)
    d.read_button.click()
    until(app, lambda: not d._busy)
    assert URL == d.url.text() and not d.import_button.isEnabled() and "SENSITIVE" not in d.status.text()
    mod.QDesktopServices.openUrl.assert_not_called()
    d.auth_button.click()
    until(app, lambda: not d._busy)
    mod.QDesktopServices.openUrl.assert_called_once()
    d.callback.setText("fake_callback")
    d.exchange_button.click()
    until(app, lambda: not d._busy)
    assert d.import_button.isEnabled() and d.callback.text() == ""
    d.reject()
    assert d.document is None


def test_invalid_link_and_changed_identity_never_reuse_old_secret(app, env):
    d = mod.FeishuImportDialog(initial_url="https://example.invalid/wiki/demo")
    d.read_button.click()
    assert not env.instances
    d.url.setText(URL)
    d.auth_button.click()
    until(app, lambda: not d._busy)
    old = d._oauth
    d.app_id.setText("other")
    assert old.closed and d._oauth is None
    d.read_button.click()
    until(app, lambda: not d._busy)
    assert len(env.instances) == 1 and "密钥" in d.status.text() and d.document is None


def test_cancel_pending_auth_never_opens_browser(app, env, monkeypatch):
    gate = threading.Event()
    finished = threading.Event()
    monkeypatch.setattr(
        env, "authorization_url", lambda self, redirect: gate.wait(3) and "https://accounts.feishu.cn/demo"
    )
    monkeypatch.setattr(env, "close", lambda self: finished.set())
    d = mod.FeishuImportDialog(initial_url=URL)
    d.auth_button.click()
    d.reject()
    gate.set()
    until(app, finished.is_set)
    mod.QDesktopServices.openUrl.assert_not_called()
    assert d.document is None
