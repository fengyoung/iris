import json
from unittest.mock import Mock

from iris_caption import settings
from iris_caption.briefing import BriefingSession, MaterialExcerpt
from iris_caption.briefing_preferences import Scope, template
from iris_caption.briefing_ui import BriefingDock
from iris_caption.ui import MainWindow


def test_template_is_not_consent(app, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", lambda: tmp_path)
    window = MainWindow()
    factory = Mock()
    dock = BriefingDock(window, factory)
    first = BriefingSession("listen", goal="private goal")
    dock.bind(first, True)
    dock.live_consent.click()
    dock.excerpt_consent.click()
    dock.save_pref.click()
    assert template("listen") == Scope(False, True, True)
    assert template("present") is None
    assert set(json.loads((tmp_path / "briefing_preferences.json").read_text())["modes"]["listen"]) == {
        "material",
        "live",
        "excerpts",
    }
    second = BriefingSession("listen")
    dock.bind(second, True)
    assert not second.live_consent and not second.excerpt_consent and dock.apply_pref.isEnabled()
    dock.apply_pref.click()
    assert second.live_consent and second.excerpt_consent and not second.material_consent
    dock.live_consent.click()
    assert template("listen").live and not second.live_consent
    second.set_materials([MaterialExcerpt("m", "private material", "private text")])
    dock.bind(second, True)
    assert not second.excerpt_consent  # replacement never reapplies template
    dock.bind(first)
    assert first.live_consent  # same meeting retains actual choice
    dock.forget_pref.click()
    assert template("listen") is None and first.live_consent
    factory.assert_not_called()
    dock.cancel()


def test_invalid_scope_preserved(app, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", lambda: tmp_path)
    path = tmp_path / "briefing_preferences.json"
    path.write_text('{"version":1,"modes":{"present":{"live":"yes"}}}')
    original = path.read_bytes()
    window = MainWindow()
    dock = BriefingDock(window, Mock())
    state = BriefingSession("present")
    dock.bind(state, True)
    assert not dock.apply_pref.isEnabled() and not state.live_consent and not dock.save_pref.isEnabled()
    dock.live_consent.click()
    assert state.live_consent and path.read_bytes() == original
    dock.cancel()
