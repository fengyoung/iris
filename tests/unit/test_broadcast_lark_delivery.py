"""Bot image adapter tests execute only a mocked subprocess runner."""
import json
import subprocess
from pathlib import Path
from unittest.mock import Mock
from uuid import UUID

import pytest

from iris.broadcast_tracking.lark_delivery import LarkImageSender, UncertainDelivery
from iris.broadcast_tracking.notifications import DefiniteDeliveryFailure

SETTINGS = {"feishu_profile": "iris", "feishu_app_id": "cli_iris"}


def completed(data, code=0, *, stderr=""):
    return subprocess.CompletedProcess([], code, stdout=json.dumps(data), stderr=stderr)


def success():
    return [completed({"appId": "cli_iris"}),
            completed({"ok": True, "identity": "bot", "data": {"image_key": "img_mock"}}),
            completed({"ok": True, "identity": "bot", "data": {"message_id": "om_mock"}})]


def test_upload_and_send_exact_parameters_and_temporary_cleanup():
    responses = iter(success())
    paths = []
    def runner(argv, **kwargs):
        paths.append(Path(kwargs["cwd"]))
        assert kwargs["timeout"] == 45 and kwargs["check"] is False
        if "--file" in argv:
            assert argv[argv.index("--file") + 1] == "image=./page.png"
            assert (paths[-1] / "page.png").read_bytes() == b"PNG mock"
        return next(responses)
    mock = Mock(side_effect=runner)
    receipt = LarkImageSender(SETTINGS, runner=mock)("ou_self", b"PNG mock", "page-event")
    assert receipt["message_id"] == "om_mock"
    assert str(UUID(receipt["uuid"])) == receipt["uuid"]
    commands = [call.args[0] for call in mock.call_args_list]
    assert commands[0] == ["lark-cli", "--profile", "iris", "whoami", "--as", "bot"]
    assert commands[1][:9] == ["lark-cli", "--profile", "iris", "im", "images", "create", "--as", "bot", "--format"]
    assert json.loads(commands[1][commands[1].index("--data") + 1]) == {"image_type": "message"}
    assert commands[2] == ["lark-cli", "--profile", "iris", "im", "+messages-send", "--as", "bot",
                           "--format", "json", "--user-id", "ou_self", "--image", "img_mock",
                           "--idempotency-key", receipt["uuid"]]
    assert all(not path.exists() for path in paths)


def test_uuid_stable_and_scoped():
    results = []
    for recipient, key in [("ou_self", "event"), ("ou_self", "event"), ("ou_other", "event"), ("ou_self", "new")]:
        results.append(LarkImageSender(SETTINGS, runner=Mock(side_effect=success()))(recipient, b"image", key)["uuid"])
    assert results[0] == results[1]
    assert len(set(results)) == 3


@pytest.mark.parametrize("settings", [{}, {"feishu_app_id": ""}, {"feishu_app_id": "cli_iris", "feishu_profile": 12}])
def test_missing_trusted_configuration(settings):
    runner = Mock()
    with pytest.raises(DefiniteDeliveryFailure):
        LarkImageSender(settings, runner=runner)
    runner.assert_not_called()


@pytest.mark.parametrize("user,image,key", [("oc_group", b"x", "k"), ("ou_self", b"", "k"),
                                            ("ou_self", "str", "k"), ("ou_self", b"x", "")])
def test_input_validation_before_commands(user, image, key):
    runner = Mock()
    with pytest.raises(DefiniteDeliveryFailure):
        LarkImageSender(SETTINGS, runner=runner)(user, image, key)
    runner.assert_not_called()


def test_wrong_app_blocks_upload():
    runner = Mock(return_value=completed({"appId": "cli_someone_else"}))
    with pytest.raises(DefiniteDeliveryFailure):
        LarkImageSender(SETTINGS, runner=runner)("ou_self", b"x", "k")
    assert runner.call_count == 1


@pytest.mark.parametrize("phase,expected", [(0, DefiniteDeliveryFailure), (1, DefiniteDeliveryFailure), (2, UncertainDelivery)])
def test_timeouts_before_vs_after_message_creation(phase, expected):
    responses = success()
    responses[phase] = subprocess.TimeoutExpired("lark-cli", 45)
    runner = Mock(side_effect=responses)
    with pytest.raises(expected):
        LarkImageSender(SETTINGS, runner=runner)("ou_self", b"x", "k")
    assert runner.call_count == phase + 1


@pytest.mark.parametrize("receipt", [{}, {"message_id": ""}, {"message_id": None}, {"message_id": "wrong"}])
def test_no_explicit_message_receipt_uncertain(receipt):
    responses = success()
    responses[2] = completed({"ok": True, "identity": "bot", "data": receipt})
    with pytest.raises(UncertainDelivery):
        LarkImageSender(SETTINGS, runner=Mock(side_effect=responses))("ou_self", b"x", "k")


@pytest.mark.parametrize("phase", [1, 2])
def test_invalid_json_and_wrong_identity(phase):
    for bad in [subprocess.CompletedProcess([], 0, stdout="not json"),
                completed({"ok": True, "identity": "user", "data": {}})]:
        responses = success()
        responses[phase] = bad
        exception = DefiniteDeliveryFailure if phase == 1 else UncertainDelivery
        with pytest.raises(exception):
            LarkImageSender(SETTINGS, runner=Mock(side_effect=responses))("ou_self", b"x", "k")


@pytest.mark.parametrize("kind,expected", [("authorization", DefiniteDeliveryFailure),
                                         ("validation", DefiniteDeliveryFailure),
                                         ("transport", UncertainDelivery)])
def test_known_rejection_vs_unknown_failure(kind, expected):
    responses = success()
    responses[2] = completed({}, 1, stderr=json.dumps({"ok": False, "error": {"type": kind}}))
    runner = Mock(side_effect=responses)
    with pytest.raises(expected):
        LarkImageSender(SETTINGS, runner=runner)("ou_self", b"x", "k")
    assert runner.call_count == 3
