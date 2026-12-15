"""Cross-meeting dialog and lifecycle checks; no device, network or keychain access."""
from types import SimpleNamespace
from unittest.mock import Mock

from iris_caption import controller as module
from iris_caption.session import Session
from test_controller import control, final  # noqa: F401


def test_save_dialog_switch_preserves_bound_snapshot(control, monkeypatch, tmp_path):  # noqa: F811
    c = control
    final(c)
    c.session.title = '../演示:周报'
    target = tmp_path / 'old.md'
    new = Session(title='新场')

    def switch(_parent, _caption, default, _filter):
        assert '/' not in default and ':' not in default
        c.session = new
        return str(target), ''

    monkeypatch.setattr(module.QFileDialog, 'getSaveFileName', switch)
    assert not c.export('markdown', 'both')
    text = target.read_text()
    assert 'apple' in text and '新场' not in text
    c.window.mark_saved.assert_not_called()


def test_save_dialog_changed_same_meeting_keeps_new_content_dirty(control, monkeypatch, tmp_path):  # noqa: F811
    c = control
    s = final(c)
    target = tmp_path / 'snap.md'

    def edit(*_):
        s.raw = 'newer text'
        return str(target), ''

    monkeypatch.setattr(module.QFileDialog, 'getSaveFileName', edit)
    assert not c.export('markdown', 'both')
    assert 'apple' in target.read_text() and 'newer text' not in target.read_text()
    c.window.mark_saved.assert_not_called()


def test_title_uses_topic_not_participants(control):  # noqa: F811
    control._material_dialog = SimpleNamespace(background='主题：迭代会\n参会人：private')
    control._background_changed()
    assert control.session.title == '迭代会'


def test_slow_capture_wait_and_abort_retains_old_meeting(control, monkeypatch):  # noqa: F811
    c = control
    c.capture_state = 'loading'
    c._audio_failure = None
    c._audio_deadline = 15
    c.process = Mock()
    c.process.is_alive.return_value = True
    monkeypatch.setattr(module.time,'monotonic',lambda:16)
    c._check_audio_deadline()
    c.process.terminate.assert_not_called()
    assert c._capture_slow
    monkeypatch.setattr(module.time,'monotonic',lambda:40)
    c.continue_waiting()
    assert c._audio_deadline == 85
    c.abort_capture()
    c.process.terminate.assert_called_once()
    assert '保留' in c._audio_failure


def test_preflight_never_requires_optional_services(control):  # noqa: F811
    c = control
    c._device_ready = True
    c._readiness_models = dict(asr_model_available=True,vad_model_available=True,speaker_mode='missing')
    assert c.readiness_summary()['state'] == 'warning'
    assert c.readiness_summary()['microphone_permission'] == 'unknown'
    assert c.readiness_summary()['cloud_correction'] == 'unconfigured'
    c._readiness_models['vad_model_available'] = False
    assert c.readiness_summary()['state'] == 'blocked'
