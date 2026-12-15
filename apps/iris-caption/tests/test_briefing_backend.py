"""Synthetic conference fixtures; never query a live model or local credentials."""

import json
from threading import Event
from unittest.mock import Mock

import pytest
from iris_caption.briefing import BriefingSession, MaterialExcerpt, BriefingError, BriefingService


def ingest(s, i, text="试点成本降低了三成", status="local"):
    return s.ingest(
        dict(
            id=str(i),
            raw=text,
            corrected="未经确认的文字",
            start_ms=i * 1000,
            end_ms=(i + 1) * 1000,
            status=status,
        )
    )


def q(i="1", text="试点成本的统计口径是否一致？", key="x"):
    return dict(
        key=key,
        text=text,
        why="确认实际成本口径之后才能决定是否推广。",
        kind="unverified_metric",
        evidence=[dict(source="transcript", id=i, text="伪造原话", start_ms=0)],
    )


def test_material_only_no_transcript_required_and_no_live_leak():
    s = BriefingSession("listen", materials=[MaterialExcerpt("m", "试点", "项目实际成本", 6)])
    ingest(s, 1, "绝不能发送到材料预读接口")
    assert not s.begin("material", force=True) and not s.begin(force=True)
    s.set_consent(material=True)
    batch = s.begin("material", force=True)
    assert batch.payload["transcript"] == [] and batch.payload["existing"] == []
    assert "绝不能" not in json.dumps(batch.payload, ensure_ascii=False)
    assert s.complete(
        batch,
        dict(schema=1, claims=[dict(text="项目实际成本", evidence=[{"source": "material", "id": "m"}])]),
    )
    assert s.material_brief.claims[0].evidence[0].page == 6
    assert not s.complete(batch, dict(schema=1))
    s.set_consent(live=True)
    assert not s.begin(force=True)  # retrospective send forbidden
    ingest(s, 2)
    batch = s.begin(force=True)
    assert not batch.payload["materials"] and batch.transcript_ids == ("2",)
    s.set_consent(live=False)
    assert not s.complete(batch, dict(schema=1, questions=[]))


def test_only_relevant_opted_in_excerpts_and_stale_scope():
    materials = [
        MaterialExcerpt("m", "试点", "试点成本" * 500, 6),
        MaterialExcerpt("m2", "隐私", "天文气象", 9),
    ]
    s = BriefingSession("listen", materials=materials)
    s.set_consent(live=True, excerpts=True)
    ingest(s, 1)
    batch = s.begin(force=True)
    assert [r["id"] for r in batch.payload["materials"]] == ["m"]
    assert len(batch.payload["materials"][0]["text"]) <= 500
    s.set_materials([MaterialExcerpt("m", "替换", "其他内容")])
    assert not s.excerpt_consent
    assert not s.complete(batch, dict(schema=1, questions=[q()]))


def test_incremental_single_flight_retry_same_batch_and_stale_reply():
    s = BriefingSession("listen")
    s.set_consent(live=True)
    assert not ingest(s, 0, status="partial") and not ingest(s, 0, status="interrupted")
    ingest(s, 1)
    batch = s.begin(force=True)
    assert not s.begin(force=True)
    s.fail(batch)
    retry = s.begin(force=True)
    assert retry.transcript_ids == ("1",)
    assert s.complete(retry, dict(schema=1, questions=[q(), q("forged", "一个无法定位的问题是什么？")]))
    assert not s.complete(batch, dict(schema=1, questions=[]))
    assert len(s.questions) == 1
    card = next(iter(s.questions.values()))
    assert card.evidence[0].text == "试点成本降低了三成"
    assert not s.begin(force=True) and not ingest(s, 1)
    s.review(card.id, asked=True, answer_status="open", pinned=True)
    ingest(s, 2, "现决定扩大到两个团队。")
    latest = s.begin(force=True)
    assert latest.transcript_ids == ("2",)
    assert s.complete(
        latest,
        dict(
            schema=1,
            questions=[q("2")],
            updates=[
                {
                    "question_id": card.id,
                    "coverage": "partial",
                    "evidence": [{"source": "transcript", "id": "2"}],
                }
            ],
            conclusions=[{"evidence": [{"source": "transcript", "id": "2"}]}],
        ),
    )
    assert len(s.questions) == 1 and card.answer_status == "open" and card.pinned and card.asked
    assert [e.id for e in card.answer_evidence] == ["2"] and s.conclusions[0].id == "2"
    assert "已问 · 未答清" in s.export_markdown() and "00:00:02" in s.export_markdown()


def test_present_introduction_excluded_compound_has_independent_answers():
    s = BriefingSession("present")
    s.set_consent(live=True)
    ingest(s, 1, "介绍阶段我自问：什么是问题？")
    assert not s.begin(force=True)
    s.enter_qa()
    ingest(s, 2, "试点统计口径是什么？是否包含新用户？")
    ingest(s, 3, "未纳入新用户。")
    batch = s.begin(force=True)
    assert batch.transcript_ids == ("2", "3")
    result = dict(
        schema=1,
        questions=[
            q("2", "请说明试点成本统计口径？", "c"),
            q("2", "样本中是否包括新用户？", "n"),
            q("3", "这个事实是不是提问？", "bad"),
        ],
        updates=[dict(question_id="n", coverage="partial", evidence=[dict(source="transcript", id="3")])],
    )
    assert s.complete(batch, result)
    first, second = s.questions.values()
    assert first.asked and not first.answer_evidence
    assert second.asked and second.answer_evidence[0].id == "3" and second.answer_status == "partial"
    assert "00:00:03" in s.export_markdown()


def test_manual_and_ignored_items_not_resurrected_or_exported():
    s = BriefingSession("listen")
    s.set_consent(live=True)
    ingest(s, 1)
    b = s.begin(force=True)
    s.complete(b, dict(schema=1, questions=[q()]))
    card = next(iter(s.questions.values()))
    s.review(card.id, text="人工私有想法", ignored=True)
    ingest(s, 2)
    b = s.begin(force=True)
    assert "人工私有想法" not in json.dumps(b.payload, ensure_ascii=False)
    s.complete(b, dict(schema=1, questions=[q("2")]))
    assert len(s.questions) == 1 and card.ignored and "人工私有想法" not in s.export_markdown()
    local = s.manual_question("人工补充问题", "2")
    assert local.text in s.export_markdown()


def test_malformed_service_reply_and_untrusted_host():
    with pytest.raises(ValueError):
        BriefingService("k", Mock(), endpoint="https://untrusted.test")
    s = BriefingSession("listen")
    s.set_consent(live=True)
    ingest(s, 1)
    b = s.begin(force=True)
    with pytest.raises(BriefingError):
        s.complete(b, dict(schema=1, questions="伪造"))
    s.fail(b)
    b = s.begin(force=True)
    closed = Event()
    seen = []

    def cb(batch, result, error):
        seen.append((batch, result, error))
        closed.set()

    def transport(payload, timeout):
        assert payload["model"] == "fake-model" and timeout > 0
        return "sensitive-invalid-output"

    service = BriefingService("fake", cb, transport=transport, model="fake-model")
    assert service.submit(b) and closed.wait(2)
    assert seen[0][2] == "invalid_result"


def test_service_singleflight_cancel_does_not_release_running_native_request():
    s = BriefingSession("listen")
    s.set_consent(live=True)
    ingest(s, 1)
    b = s.begin(force=True)
    entered = Event()
    finish = Event()
    cb = Mock()

    def transport(payload, timeout):
        entered.set()
        assert finish.wait(2)
        return '{"schema":1,"questions":[]}'

    service = BriefingService("fake", cb, transport=transport)
    assert service.submit(b) and entered.wait(2)
    thread = service._thread
    service.cancel()
    assert not service.submit(b)
    finish.set()
    thread.join(2)
    assert not thread.is_alive() and not service.busy
    cb.assert_not_called()


def test_goal_updates_and_excerpt_only_consent_survive_material_revoke():
    s = BriefingSession("listen", materials=[MaterialExcerpt("m", "测试", "试点成本样本")])
    s.set_goal("判断扩大范围的依据")
    s.set_consent(live=True, excerpts=True)
    s.set_consent(material=False)
    ingest(s, 1)
    b = s.begin(force=True)
    assert b.payload["goal"] == "判断扩大范围的依据"
    assert b.payload["materials"] and not s.material_consent
    question = q()
    question["evidence"].append(dict(source="material", id="m"))
    assert s.complete(b, dict(schema=1, questions=[question]))
    assert len(next(iter(s.questions.values())).evidence) == 2
