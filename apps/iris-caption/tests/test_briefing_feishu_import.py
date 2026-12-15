import json
from types import SimpleNamespace
from unittest.mock import Mock, patch
import pytest
from iris_caption.briefing import BriefingSession, MaterialExcerpt
from iris_caption.briefing_ui import BriefingDock
from iris_caption.ui import MainWindow


@pytest.mark.parametrize("mode", ["listen", "present"])
def test_direct_import_is_local_until_independent_consent(app, mode):
    w = MainWindow()
    factory = Mock()
    dock = BriefingDock(w, factory)
    state = BriefingSession(mode)
    dock.bind(state, True)
    dock.set_materials([MaterialExcerpt("m1", "旧材料", "旧内容")])
    dock.material_consent.click()
    dock.excerpt_consent.click()
    url = "https://example.feishu.cn/wiki/abc?secret=private"
    source = SimpleNamespace(title="报告", text="第一项\n" + "第二项" * 5000, url=url)
    with patch("iris_caption.feishu_import_dialog.FeishuImportDialog") as dialog:
        dialog.return_value.exec.return_value = 0
        dock.choose_feishu()
        assert "m1" in state.materials
        dialog.return_value.exec.return_value = 1
        dialog.return_value.document = source
        dock.choose_feishu()
    assert "m1" not in state.materials
    assert sum(len(e.text) for e in state.materials.values()) <= 12000 and "12000/" in dock.status.text()
    assert "正文第" in next(iter(state.materials.values())).section
    assert not state.material_consent and not state.excerpt_consent and not state.live_consent
    assert not state.begin("material", force=True)
    factory.assert_not_called()
    state.set_consent(material=True)
    batch = state.begin("material", force=True)
    assert "feishu.cn" not in json.dumps(batch.payload) and "private" not in json.dumps(batch.payload)
    assert set(state.local_source_links.values()) == {"https://example.feishu.cn/wiki/abc"}
    dock.cancel()


def test_dialog_return_after_new_meeting_is_discarded(app):
    w = MainWindow()
    dock = BriefingDock(w, Mock())
    old = BriefingSession("listen")
    new = BriefingSession("listen")
    dock.bind(old, True)

    def replace():
        dock.bind(new, True)
        return 1

    with patch("iris_caption.feishu_import_dialog.FeishuImportDialog") as dialog:
        dialog.return_value.exec.side_effect = replace
        dialog.return_value.document = SimpleNamespace(
            title="报告", text="私有资料", url="https://example.feishu.cn/docx/a"
        )
        dock.choose_feishu()
    assert not new.materials and not old.materials
    dock.cancel()
