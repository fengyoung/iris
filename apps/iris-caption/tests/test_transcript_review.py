"""Synthetic UI review. No devices, clipboard reads, cloud or user preferences."""

from unittest.mock import patch
from PySide6.QtWidgets import QInputDialog
from iris_caption.ui import MainWindow
from iris_caption.session import Session
from iris_caption.controller import Controller


def test_search_filter_updates_and_jump(app):
    w = MainWindow()
    w.upsert_segment(dict(id="1", raw="测试A", corrected="引擎", status="corrected"))
    w.upsert_segment(dict(id="2", raw="测试B", status="interrupted"))
    w.open_search()
    w.search.query.setText("引擎")
    assert w._search_ids == {"1"}
    w.search.filters.setCurrentIndex(w.search.filters.findData("interrupted"))
    assert not w._search_ids
    w.search.query.clear()
    assert w._search_ids == {"2"}
    assert w.locate_segment("1") and not w._follow and w.search.isHidden()
    w.follow_live()
    assert w._follow and not w._cards["2"].isHidden()
    w.clear_segments()
    assert not w._search_ids


def test_review_candidate_signal_and_copy_only_adopted_text(app):
    w = MainWindow()
    received = []
    w.review_correction_requested.connect(received.append)
    w.upsert_segment(
        dict(
            id="1",
            raw="不能上线",
            corrected="不能上线",
            correction_candidate="能上线",
            status="correction_review",
        )
    )
    card = w._cards["1"]
    card.review_button.click()
    assert received == ["1"] and not card.review_button.isHidden()
    assert card.corrected.text() == "不能上线"
    with patch("PySide6.QtWidgets.QApplication.clipboard") as clipboard:
        card.copy_button.click()
        clipboard.return_value.setText.assert_called_once_with("不能上线")


def test_confirm_default_speaker_does_not_clear_identity(app):
    from types import SimpleNamespace

    w = MainWindow()
    session = Session(speakers_enabled=True)
    seg = session.apply_audio(
        dict(type="final", session_id=session.id, segment_id=1, start_ms=10, end_ms=900, text="你好")
    )
    session.apply_speaker(
        dict(
            type="speaker",
            session_id=session.id,
            segment_id=1,
            speaker_state="confirmed",
            speaker_id="A",
            audio_revision=seg.audio_revision,
        )
    )
    controller = SimpleNamespace(session=session, window=w)

    def current(*args):
        assert args[4] == 1
        return args[3][args[4]], True

    with patch.object(QInputDialog, "getItem", side_effect=current):
        Controller.assign_speaker(controller, "1")
    assert seg.speaker_id == "A" and not seg.speaker_manual
