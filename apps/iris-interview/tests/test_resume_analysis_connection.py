"""Synthetic service/connection tests; never use real credentials, HTTP or home settings."""

import copy
import json
import httpx
import pytest
from iris_interview.exceptions import InterviewError, ValidationError
from iris_interview.preferences import Preferences
from iris_interview.services import (
    CloudService,
    CloudConfigurationError,
    ConnectionRequiredError,
    CredentialRejectedError,
    TemporaryCloudError,
)


class FakeVault:
    def __init__(self):
        self.entries = {}

    def get(self, name):
        return self.entries.get(name)

    def set(self, name, value):
        self.entries[name] = value

    def remove(self, name):
        self.entries.pop(name)


def response(data):
    return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(data)}}]})


def fixtures():
    return (
        {"blocks": [{"id": "b1", "text": "第一段，成果12%。\n"}, {"id": "b2", "text": "第二段，实验分组。"}]},
        [
            {"id": "j1", "name": "算法工程师", "jd": "实验设计"},
            {"id": "j2", "name": "工程经理", "jd": "团队管理"},
        ],
        {
            "job_id": "j1",
            "match": {
                "degree": "基本匹配",
                "reason": "简历包含实验分组，效果待验证",
                "evidence": ["b2"],
                "gaps": ["本人贡献范围"],
            },
            "questions": [{"block_id": "b1", "text": f"合成问题{i}？"} for i in range(3)],
        },
    )


@pytest.mark.parametrize("selected", [None, "j1"])
def test_single_call_grounded_match_and_plan(selected):
    resume, jobs, payload = fixtures()
    before = copy.deepcopy((resume, jobs))
    requests = []

    def receive(req):
        requests.append(json.loads(json.loads(req.content)["messages"][1]["content"]))
        return response({**payload, "resume": {"text": "污染原文"}, "suggested_level": "错误职级"})

    service = CloudService(
        {"endpoint": "https://mock.invalid", "model": "fake"}, "fake", httpx.MockTransport(receive)
    )
    result = service.analyze_resume(resume, jobs, selected)
    assert len(requests) == 1 and requests[0]["specified_job_id"] == selected
    assert len(requests[0]["jobs"]) == (1 if selected else 2)
    assert result["job_snapshot"] == jobs[0] and result["job_snapshot"] is not jobs[0]
    assert (
        len(result["questions"]) == 3
        and "基本匹配" in result["summary"]
        and result["match"] == payload["match"]
    )
    assert "resume" not in result and "suggested_level" not in result and (resume, jobs) == before


@pytest.mark.parametrize(
    "mutation",
    [
        "few",
        "many",
        "bad_job",
        "unknown_block",
        "bad_evidence",
        "empty_evidence",
        "degree",
        "reason",
        "duplicate",
    ],
)
def test_bad_model_data_rejected(mutation):
    resume, jobs, data = fixtures()
    if mutation == "few":
        data["questions"].pop()
    if mutation == "many":
        data["questions"] *= 2
    if mutation == "bad_job":
        data["job_id"] = "j2"
    if mutation == "unknown_block":
        data["questions"][0]["block_id"] = "invented"
    if mutation == "bad_evidence":
        data["match"]["evidence"] = ["invented"]
    if mutation == "empty_evidence":
        data["match"]["evidence"] = []
    if mutation == "degree":
        data["match"]["degree"] = 0.82
    if mutation == "reason":
        data["match"]["reason"] = " "
    if mutation == "duplicate":
        data["questions"][2]["text"] = data["questions"][0]["text"]
    s = CloudService(
        {"endpoint": "https://mock.invalid", "model": "mock"},
        "fake",
        httpx.MockTransport(lambda req: response(data)),
    )
    with pytest.raises(ValidationError):
        s.analyze_resume(resume, jobs, "j1")


def test_invalid_inputs_never_send():
    def fail(request):
        raise AssertionError("should not send")

    s = CloudService({"endpoint": "https://mock.invalid", "model": "mock"}, "fake", httpx.MockTransport(fail))
    resume, jobs, _ = fixtures()
    for source, targets, selected in [
        ({"blocks": []}, jobs, None),
        (resume, [], None),
        (resume, jobs, "unknown"),
    ]:
        with pytest.raises(ValidationError):
            s.analyze_resume(source, targets, selected)


def setup(root, vault, status=200, code=None):
    calls = []

    def receive(req):
        calls.append(req)
        if isinstance(status, Exception):
            raise status
        if status != 200:
            return httpx.Response(status, json={"error": {"code": code, "message": "private data"}})
        return response({"ok": True})

    transport = httpx.MockTransport(receive)
    return Preferences(
        root,
        vault=vault,
        service_factory=lambda settings, key, **kw: CloudService(settings, key, transport, **kw),
    ), calls


def test_connection_saved_once_restart_and_shared(tmp_path):
    vault = FakeVault()
    p, calls = setup(tmp_path, vault)
    assert p.connection_status() == "missing"
    with pytest.raises(ConnectionRequiredError):
        p.cloud_service()
    p.connect("https://mock.invalid/v1", "mock", "fake-secret")
    assert p.connection_status() == "ready" and len(calls) == 1
    probe = json.loads(calls[0].content)["messages"][1]["content"]
    assert json.loads(probe) == {"ping": True}
    assert "fake-secret" not in p.path.read_text()
    restarted, more = setup(tmp_path, vault)
    assert restarted.connection_status() == "ready" and restarted.cloud_service().model == "mock" and not more
    assert len(vault.entries) == 1


@pytest.mark.parametrize(
    "status,code,err,state",
    [
        (401, None, CredentialRejectedError, "rejected"),
        (403, "invalid_api_key", CredentialRejectedError, "rejected"),
        (403, "model_permission", CloudConfigurationError, "ready"),
        (429, None, TemporaryCloudError, "ready"),
        (503, None, TemporaryCloudError, "ready"),
        (httpx.ReadTimeout("private data"), None, TemporaryCloudError, "ready"),
        (404, None, CloudConfigurationError, "ready"),
    ],
)
def test_auth_failure_distinct(tmp_path, status, code, err, state):
    vault = FakeVault()
    p, _ = setup(tmp_path, vault)
    p.connect("https://mock.invalid", "fake", "dummy")
    failing, _ = setup(tmp_path, vault, status, code)
    with pytest.raises(err) as exc:
        failing.cloud_service().probe()
    assert "dummy" not in str(exc.value) and "private data" not in str(exc.value)
    assert failing.connection_status() == state
    if state == "rejected":
        with pytest.raises(CredentialRejectedError):
            failing.cloud_service()


def test_endpoint_changes_require_new_credential_and_failed_probe_does_not_persist(tmp_path):
    v = FakeVault()
    p, _ = setup(tmp_path, v)
    p.connect("https://first.invalid", "fake", "one")
    failing, calls = setup(tmp_path, v, 401)
    with pytest.raises(ValidationError):
        failing.connect("https://other.invalid", "other", "")
    assert not calls
    before = p.path.read_bytes()
    with pytest.raises(CredentialRejectedError):
        failing.connect("https://other.invalid", "other", "two")
    assert p.path.read_bytes() == before and p.connection_status() == "ready"
    assert "two" not in v.entries.values()
    p.update(endpoint="https://another.invalid")
    assert p.connection_status() == "missing"
    with pytest.raises(ConnectionRequiredError):
        p.cloud_service()


def test_stale_request_cannot_invalidate_replacement(tmp_path):
    vault = FakeVault()
    p, _ = setup(tmp_path, vault)
    p.connect("https://mock.invalid", "f", "old")
    stale = setup(tmp_path, vault, 401)[0].cloud_service()
    p.connect("https://mock.invalid", "f", "new")
    with pytest.raises(CredentialRejectedError):
        stale.probe()
    assert p.connection_status() == "ready" and list(vault.entries.values()) == ["new"]


def test_atomic_commit_failure_keeps_working_key(tmp_path, monkeypatch):
    vault = FakeVault()
    p, _ = setup(tmp_path, vault)
    p.connect("https://mock.invalid", "f", "old")

    def fail(*args, **kw):
        raise OSError("simulated full disk")

    monkeypatch.setattr(p, "_store_connection", fail)
    with pytest.raises(OSError):
        p.connect("https://mock.invalid", "f", "new")
    assert p.connection_status() == "ready" and list(vault.entries.values()) == ["old"]


def test_legacy_key_available_without_prompt(tmp_path):
    v = FakeVault()
    v.entries["cloud-api"] = "legacy-example"
    p, calls = setup(tmp_path, v)
    assert p.connection_status() == "ready" and p.cloud_service().model == "deepseek-chat" and not calls


def test_keychain_failure_not_treated_as_missing(tmp_path):
    class Locked(FakeVault):
        def get(self, name):
            raise InterviewError("需要解锁")

    p, calls = setup(tmp_path, Locked())
    with pytest.raises(InterviewError, match="解锁"):
        p.connection_status()
    assert not calls
