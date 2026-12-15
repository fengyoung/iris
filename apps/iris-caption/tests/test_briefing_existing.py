"""Synthetic material selection; never reads credentials, calls a model or opens a network connection."""

from threading import Thread

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog

from iris_caption.briefing_existing import ExistingMaterialDialog, select_existing
from iris_caption.materials import MaterialIndex


URL = "https://example.feishu.cn/docx/abc"


def test_live_local_remote_and_quarantine_boundaries(tmp_path):
    current = MaterialIndex()
    local = current.add_text("本地", "本地合成资料")
    remote = current.add_text("远程", "不应直接复用的远程正文", "feishu:" + URL + "?demo=1#ref")
    local_row, remote_row = current.briefing_choices()
    assert current.resolve_briefing_choice(local_row) == ("本地", "本地合成资料", None)
    assert current.resolve_briefing_choice(remote_row) == ("远程", "", URL)
    assert "不应直接复用的远程正文" not in repr(remote_row)
    current.save_retained(tmp_path, [remote, local])
    current.load_retained(tmp_path)
    assert current.resolve_briefing_choice(remote_row) is None
    quarantined = next(c for c in current.briefing_choices() if c.remote)
    assert not quarantined.available and current.resolve_briefing_choice(quarantined) is None
    url = URL + "?demo=1#ref"
    current.verify_retained(remote, url, "复验后的文字也不直接复用")
    assert current.resolve_briefing_choice(quarantined) is None
    assert current.resolve_briefing_choice(next(c for c in current.briefing_choices() if c.remote)) == (
        "远程",
        "",
        URL,
    )
    assert not current.snapshot().briefing_choices()
    assert current.snapshot().resolve_briefing_choice(local_row) is None
    assert MaterialIndex().resolve_briefing_choice(local_row) is None


def test_modal_cancel_select_and_thread_removal(app, monkeypatch):
    index = MaterialIndex()
    key = index.add_text("示例", "测试正文")

    def cancel(dialog):
        dialog.list.setCurrentRow(0)
        dialog.reject()
        return dialog.result()

    monkeypatch.setattr(ExistingMaterialDialog, "exec", cancel)
    assert select_existing(None, index) is None

    def pick(dialog):
        dialog.list.setCurrentRow(0)
        dialog.ok.click()
        return dialog.result()

    monkeypatch.setattr(ExistingMaterialDialog, "exec", pick)
    assert select_existing(None, index) == ("示例", "测试正文", None)
    d = ExistingMaterialDialog(None, index)
    d.list.setCurrentRow(0)
    thread = Thread(target=index.remove, args=(key,))
    thread.start()
    thread.join(2)
    assert not thread.is_alive()
    d.accept()
    assert d.result() != QDialog.DialogCode.Accepted and d.selection is None and d.list.count() == 0


def test_quarantined_row_disabled_and_untrusted_url_cannot_export_text(app, tmp_path):
    index = MaterialIndex()
    key = index.add_text("已保留", "私有正文", URL)
    index.save_retained(tmp_path, [key])
    index.load_retained(tmp_path)
    d = ExistingMaterialDialog(None, index)
    item = d.list.item(0)
    assert not item.flags() & Qt.ItemFlag.ItemIsEnabled
    assert not d.ok.isEnabled() and "私有正文" not in item.text()
    index.add_text("其他来源", "不应直接导入", "https://example.org/path")
    assert index.resolve_briefing_choice(index.briefing_choices()[-1]) is None
