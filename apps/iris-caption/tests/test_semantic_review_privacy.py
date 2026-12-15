"""Only synthetic transcripts, fake network services and temporary in-memory meetings."""

from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from iris_caption.correction import semantic_risks
from iris_caption.export import render_markdown, render_srt
from iris_caption.session import Session
from iris_caption.controller import Controller


@pytest.mark.parametrize(
    ("raw", "changed", "code"),
    [
        ("这次发布不批准", "这次发布批准", "negation"),
        ("小林负责复核，小周负责发布", "小周负责复核，小林负责发布", "responsibility"),
        ("我们决定延期发布", "我们决定正常发布", "decision"),
    ],
)
def test_risky_candidates_do_not_export_unless_confirmed(raw, changed, code):
    s = Session()
    x = s.apply_audio(dict(type="final", session_id=s.id, segment_id="1", start_ms=0, end_ms=300, text=raw))
    s.apply_correction(
        dict(type="correction", session_id=s.id, segment_id=x.id, revision=x.revision, corrected_text=changed)
    )
    assert x.status == "correction_review" and code in x.correction_risks
    assert x.correction_candidate == changed and not x.corrected
    assert changed not in render_markdown(s) and changed not in render_srt(s)
    assert s.resolve_candidate(x.id, x.revision - 1, True) is None
    assert s.resolve_candidate(x.id, x.revision, True) is x
    assert x.manual and x.corrected == changed and not x.correction_candidate
    assert changed in render_srt(s)


def test_reject_review_keeps_raw_and_empty_edit_is_non_destructive():
    s = Session()
    x = s.apply_audio(
        dict(type="final", session_id=s.id, segment_id="1", start_ms=0, end_ms=2, text="不批准")
    )
    s.apply_correction(
        dict(type="correction", session_id=s.id, segment_id=x.id, revision=x.revision, corrected_text="批准")
    )
    rev = x.revision
    with pytest.raises(ValueError, match="不能为空"):
        s.edit(x.id, "   ")
    assert x.revision == rev and x.status == "correction_review"
    s.resolve_candidate(x.id, rev, False)
    assert x.corrected == "不批准" and x.status == "manual"
    assert not semantic_risks("本周不批准。", "本周，不批准！")


@pytest.mark.parametrize("allowed", [None, "context", "background", "references"])
def test_payload_is_refiltered_on_submission(allowed):
    s = Session()
    x = s.apply_audio(dict(type="final", session_id=s.id, segment_id="1", start_ms=0, end_ms=2, text="本句"))
    c = SimpleNamespace(
        session=s,
        service=Mock(),
        settings={"correction_include_" + str(allowed): True},
        retry_tasks={},
        _correction_status=Mock(),
    )
    task = dict(segment_id=x.id, context=["上句"], references=["资料"], background="背景")
    Controller._submit_task(c, task)
    sent = c.service.submit.call_args.args[0]
    for field in ("context", "references", "background"):
        assert bool(sent[field]) == (field == allowed)
    assert task["references"] == ["资料"]


def test_saving_unchanged_cloud_configuration_does_not_reset_worker():
    c = SimpleNamespace(
        settings={"deepseek_model": "model"},
        window=Mock(),
        _reload_embeddings=Mock(),
        _init_service=Mock(),
        retry_pending=Mock(),
    )
    dialog = Mock(key_changed=False)
    dialog.exec.return_value = True
    with (
        patch("iris_caption.controller.SettingsDialog", return_value=dialog),
        patch(
            "iris_caption.controller.read_settings",
            return_value={"deepseek_model": "model", "embedding_model_path": "new"},
        ),
    ):
        Controller.show_settings(c)
    c._init_service.assert_not_called()
    c.retry_pending.assert_not_called()
    c._reload_embeddings.assert_called_once()
