"""Collection contracts; subprocess is always mocked, with no live Lark traffic."""
import hashlib
import io
import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image

from iris.broadcast_tracking.collection import (
    CollectionError, LarkCollector, canonical_revision_hash, extract_resource_refs, match_source,
)
from iris.core.exceptions import IrisValueError

START = "2026-10-20T12:34:56+08:00"
END = "2026-10-20T13:45:57+08:00"


def response(data, **extra):
    return subprocess.CompletedProcess([], 0, json.dumps({"ok": True, "data": data, **extra}), "")


def message(mid="om_one", content="hello"):
    return {"message_id": mid, "chat_id": "oc_test", "content": content, "msg_type": "text"}


def collect(collector=None, **kwargs):
    return (collector or LarkCollector()).collect("oc_test", START, END, **kwargs)


def test_original_cursor_time_and_identity():
    with patch("iris.broadcast_tracking.collection.subprocess.run", side_effect=[
        response({"messages": [message()], "has_more": True, "page_token": "opaque/+=="}),
        response({"messages": [message(), message("om_two")], "has_more": False, "page_token": "stale"}),
    ]) as run:
        result = collect()
    assert result["complete"] and len(result["messages"]) == 2
    assert result["coverage"]["count"] == 3
    first, second = [call.args[0] for call in run.call_args_list]
    assert first[first.index("--start") + 1] == START
    assert first[first.index("--end") + 1] == END
    assert first[-4:] == ["--as", "user", "--format", "json"]
    assert "--page-limit" not in first and "--page-all" not in first
    assert second[second.index("--page-token") + 1] == "opaque/+=="
    assert all(call.kwargs["shell"] is False for call in run.call_args_list)


def test_empty_page_does_not_end_pagination():
    with patch("iris.broadcast_tracking.collection.subprocess.run", side_effect=[
        response({"messages": [], "has_more": True, "page_token": "next"}),
        response({"messages": [], "has_more": False}),
    ]) as run:
        result = collect()
    assert result["complete"] and run.call_count == 2


@pytest.mark.parametrize("data,reason", [
    ({"messages": []}, "pagination_status_missing"),
    ({"messages": [], "has_more": True}, "pagination_cursor_missing_or_repeated"),
])
def test_unknown_or_missing_cursor_is_incomplete(data, reason):
    with patch("iris.broadcast_tracking.collection.subprocess.run", return_value=response(data)):
        result = collect()
    assert not result["complete"] and reason in result["errors"]


@pytest.mark.parametrize("kwargs,reason", [
    ({"page_limit": 1}, "page_limit_reached"),
    ({"max_messages": 1}, "max_messages_reached"),
])
def test_limits_do_not_advance_coverage(kwargs, reason):
    with patch("iris.broadcast_tracking.collection.subprocess.run", return_value=response({
        "messages": [message()], "has_more": True, "page_token": "next",
    })):
        result = collect(**kwargs)
    assert not result["complete"] and result["errors"] == [reason]
    assert result["coverage"]["next_cursor"] == "next"


def test_repeated_cursor_detected():
    with patch("iris.broadcast_tracking.collection.subprocess.run", return_value=response({
        "messages": [], "has_more": True, "page_token": "same",
    })) as run:
        result = collect()
    assert run.call_count == 2 and not result["complete"]


@pytest.mark.parametrize("failure,expected", [
    (subprocess.CompletedProcess([], 3, "", "missing_scope: im:message"), "missing_scope"),
    (subprocess.CompletedProcess([], 0, '{"ok":false,"error":{"message":"denied"}}', ""), "denied"),
    (subprocess.CompletedProcess([], 0, "not json", ""), "invalid JSON"),
    (response({"messages": []}, identity="bot"), "non-user"),
    (response({"has_more": False}), "missing messages"),
])
def test_errors_never_become_empty_success(failure, expected):
    with patch("iris.broadcast_tracking.collection.subprocess.run", return_value=failure):
        with pytest.raises(CollectionError, match=expected) as caught:
            collect()
    assert caught.value.partial["complete"] is False


@pytest.mark.parametrize("failure,expected", [
    (FileNotFoundError("missing"), "execution failed"),
    (subprocess.TimeoutExpired("lark-cli", 60), "timed out"),
])
def test_execution_failures(failure, expected):
    with patch("iris.broadcast_tracking.collection.subprocess.run", side_effect=failure):
        with pytest.raises(CollectionError, match=expected):
            collect()


def test_later_failure_retains_partial_evidence():
    with patch("iris.broadcast_tracking.collection.subprocess.run", side_effect=[
        response({"messages": [message()], "has_more": True, "page_token": "resume"}),
        subprocess.CompletedProcess([], 2, "", "permission denied"),
    ]):
        with pytest.raises(CollectionError) as caught:
            collect()
    assert len(caught.value.partial["messages"]) == 1
    assert caught.value.partial["coverage"]["next_cursor"] == "resume"


@pytest.mark.parametrize("start,end", [("2026-10-20", END), (END, START), ("invalid", END)])
def test_rejects_ambiguous_or_invalid_time(start, end):
    with patch("iris.broadcast_tracking.collection.subprocess.run") as run:
        with pytest.raises(IrisValueError):
            LarkCollector().collect("oc_test", start, end)
    run.assert_not_called()


def test_explicit_pagination_contract_and_chat_search():
    with patch("iris.broadcast_tracking.collection.subprocess.run", return_value=response(
        {"chats": [{"chat_id": "oc_test"}]}, meta={"pagination": {"complete": True}},
    )):
        assert LarkCollector().search_chats("日报") == [{"chat_id": "oc_test"}]
    with patch("iris.broadcast_tracking.collection.subprocess.run", return_value=response(
        {"chats": []}, meta={"pagination": {"complete": False, "next_token": "more"}},
    )):
        with pytest.raises(CollectionError, match="incomplete"):
            LarkCollector().search_chats("日报")


def test_hash_canonicalizes_json_and_ignores_enrichments():
    first = message(content='{"text":"日报", "a":1}')
    other = {**first, "content": '{"a": 1,"text":"日报"}', "fetched_at": "later", "reactions": [1]}
    assert canonical_revision_hash(first) == canonical_revision_hash(other)
    assert canonical_revision_hash(first) != canonical_revision_hash({**first, "deleted": True})
    assert canonical_revision_hash(first) != canonical_revision_hash({**first, "content": "changed"})


def test_source_filter_preview_uses_identity_and_title():
    msg = {**message(), "sender": {"id": "ou_a", "name": "ou_b"},
           "content": {"title": "每日播报", "content": [[{"text": "wrong title"}]]}}
    assert match_source(msg, {"sender_ids": ["ou_a"], "title_keywords": ["播报"], "types": ["text"]})["matched"]
    preview = match_source(msg, {"sender_ids": ["ou_b"], "title_keywords": ["wrong"], "types": ["post"]})
    assert set(preview["reasons"]) == {"sender_id_mismatch", "title_mismatch", "message_type_mismatch"}


def test_post_embedded_resources_preserve_original_message():
    msg = {**message(), "msg_type": "post", "content": json.dumps({"zh_cn": {
        "title": "report", "content": [[{"tag": "img", "image_key": "img_one"},
                                          {"tag": "img", "image_key": "img_two"}]],
    }})}
    assert extract_resource_refs(msg) == [
        {"message_id": "om_one", "key": "img_one", "type": "image"},
        {"message_id": "om_one", "key": "img_two", "type": "image"},
    ]
    assert extract_resource_refs(message("om_two", "![Image](img_one)"))[0]["message_id"] == "om_two"


def jpeg_bytes():
    stream = io.BytesIO()
    Image.new("RGB", (2, 2)).save(stream, format="JPEG")
    return stream.getvalue()


def download_mock(payload, wrong_path=False):
    def run(args, **kwargs):
        relative = args[args.index("--output") + 1]
        assert not Path(relative).is_absolute()
        (Path(kwargs["cwd"]) / relative).write_bytes(payload)
        return response({"saved_path": "../escape" if wrong_path else relative, "size_bytes": len(payload)})
    return run


def test_download_actual_mime_hash_and_provenance(tmp_path):
    payload = jpeg_bytes()
    with patch("iris.broadcast_tracking.collection.subprocess.run", side_effect=download_mock(payload)) as run:
        result = LarkCollector(cwd=tmp_path).download_resource("om_original", "img_original")
    assert result["mime_type"] == "image/jpeg"
    assert result["sha256"] == hashlib.sha256(payload).hexdigest()
    assert result["size_bytes"] == len(payload)
    assert (tmp_path / result["path"]).read_bytes() == payload
    args = run.call_args.args[0]
    assert args[args.index("--message-id") + 1] == "om_original"
    assert args[args.index("--file-key") + 1] == "img_original"


@pytest.mark.parametrize("payload,limit,wrong_path,expected", [
    (b"not an image", 100, False, "invalid resource image"),
    (b"too large", 2, False, "byte limit"),
    (b"hello", 100, True, "saved_path"),
])
def test_rejected_downloads_clean_artifacts(tmp_path, payload, limit, wrong_path, expected):
    collector = LarkCollector(cwd=tmp_path, max_resource_bytes=limit)
    with patch("iris.broadcast_tracking.collection.subprocess.run", side_effect=download_mock(payload, wrong_path)):
        with pytest.raises(CollectionError, match=expected):
            collector.download_resource("om_original", "img_original")
    assert not list(collector.artifacts_root.iterdir())


def test_artifact_root_cannot_escape_cwd(tmp_path):
    with pytest.raises(IrisValueError, match="inside cwd"):
        LarkCollector(cwd=tmp_path, artifacts_root="../outside")
    (tmp_path / "linked").symlink_to(tmp_path.parent, target_is_directory=True)
    with pytest.raises(IrisValueError, match="inside cwd"):
        LarkCollector(cwd=tmp_path, artifacts_root="linked")


def test_overfull_final_page_is_not_complete():
    with patch("iris.broadcast_tracking.collection.subprocess.run", return_value=response({
        "messages": [message(), message("om_two")], "has_more": False,
    })):
        result = collect(max_messages=1)
    assert not result["complete"]
    assert result["errors"] == ["max_messages_exceeded"]
    assert len(result["messages"]) == 1


@pytest.mark.parametrize("meta", [
    {"pagination": {"complete": False}}, {"pagination": "invalid"}, "invalid",
])
def test_invalid_pagination_metadata_raises(meta):
    with patch("iris.broadcast_tracking.collection.subprocess.run", return_value=response(
        {"messages": [], "has_more": False}, meta=meta,
    )):
        with pytest.raises(CollectionError):
            collect()


def test_final_page_exactly_at_limit_is_complete():
    with patch("iris.broadcast_tracking.collection.subprocess.run", return_value=response({
        "messages": [message()], "has_more": False,
    })):
        result = collect(page_limit=1, max_messages=1)
    assert result["complete"] and not result["errors"]


def test_resource_key_type_mismatch_rejected(tmp_path):
    with patch("iris.broadcast_tracking.collection.subprocess.run") as run:
        with pytest.raises(IrisValueError, match="key/type"):
            LarkCollector(cwd=tmp_path).download_resource("om_original", "file_wrong", "image")
    run.assert_not_called()
