"""Private offline integration of the two hire helper stages; no candidate data."""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import hire_evaluate as helper  # noqa: E402


CATALOG = """## 1 · 示例岗 `DEMO`
内部身份：组织甲，负责人隐私名。**轻量**
**Gate**
1. 有交付记录。
**维度**
| 维度名 | 100 | 能独立交付 |
"""
FACT = "优化合成样例的离线召回。"


def private(path, value):
    path.write_text(value, encoding="utf8")
    path.chmod(0o600)


@pytest.fixture
def workspace(tmp_path):
    case = tmp_path / "output/招聘/.work/test"
    case.mkdir(parents=True, mode=0o700)
    private(case / "source.txt", "姓名：仅本地。" + FACT)
    private(case / "evidence.json", helper.encode({"evidence": {"E1": FACT}}))
    data = tmp_path / "data/hiring"
    data.mkdir(parents=True)
    private(data / "job-catalog.md", CATALOG)
    methods = tmp_path / helper.METHOD
    methods.mkdir(parents=True)
    private(methods / "scoring.md", "测试评分规则")
    private(methods / "interview-template.md", "测试模板")
    return tmp_path, case


def assessment():
    return {
        "jobs": [
            {
                "job_id": "DEMO",
                "level": None,
                "gates": {
                    "G1": {"status": "unknown", "evidence": [], "reason": "责任待核验"}
                },
                "dimensions": {
                    "D1": {"score": 2, "evidence": ["E1"], "reason": "提及召回"}
                },
            }
        ]
    }


def questions():
    return {
        "hypotheses": [
            {"id": "H1", "claim": "能交付", "impact": "证据待补"},
            {"id": "H2", "claim": "有反馈", "impact": "需核验"},
        ],
        "questions": [
            dict(
                qid=f"Q{i}",
                dimension="D1",
                hypothesis="H1" if i < 3 else "H2",
                question=f"请说明样例{i}？",
                listen="听证据",
                followup="若无则追问",
                red_flag="无结论",
                focus="核实归属",
                anchor_evidence="E1" if i == 1 else None,
                annotate=i < 4,
            )
            for i in range(1, 5)
        ],
    }


def cli(text):
    return helper.parser().parse_args(text.split())


def fake_service(monkeypatch):
    prompts = []

    def invoke(root, phase, prompt):
        prompts.append(prompt)
        result = assessment() if phase == "assessment" else questions()
        return result, dict(
            selected_role="base_model", model="test", matched_rule="adv", fallback=True
        )

    monkeypatch.setattr(helper, "generate", invoke)
    return prompts


def test_auto_compact_requires_explicit_nonoverlapping_ids():
    from hire_contracts import parse_catalog, validate_assessment

    catalog = parse_catalog(CATALOG)
    raw = assessment()
    row = raw["jobs"][0]
    row["gates"] = {}
    row["unknown_gate_ids"] = ["G1"]
    checked = validate_assessment(
        helper.expand_auto(raw, catalog), catalog, {"E1": FACT}
    )
    assert checked["jobs"]["DEMO"]["gates"]["G1"]["status"] == "unknown"
    row["unknown_gate_ids"] = ["G1"]
    with pytest.raises(helper.HireError):
        helper.expand_auto(raw, catalog)
    row.pop("unknown_gate_ids", None)
    row["gates"] = {}
    with pytest.raises(ValueError):
        validate_assessment(helper.expand_auto(raw, catalog), catalog, {"E1": FACT})


def test_two_stage_private_roundtrip(workspace, monkeypatch):
    root, case = workspace
    prompts = fake_service(monkeypatch)
    out = helper.run(cli("assess --case test"), root)
    assert out["needs_confirmation"] and out["ranking"] == []
    assert (case / "assessment.json").stat().st_mode & 0o077 == 0
    assert not list((root / "output/招聘").glob("*.md"))
    with pytest.raises(helper.HireError):
        helper.run(cli("plan --case test --confirm-job BAD --name 只用于文件名"), root)
    helper.run(
        cli("plan --case test --confirm-job DEMO --name 只用于文件名 --date 20261201"),
        root,
    )
    target = root / "output/招聘/20261201-只用于文件名-示例岗-面试方案.md"
    assert target.exists() and not (target.stat().st_mode & 0o077)
    assert len(prompts) == 2 and all(FACT in prompt for prompt in prompts)
    assert "测试评分规则" in prompts[0] and "测试模板" in prompts[1]
    assert all(
        s not in "".join(prompts) for s in ("仅本地", "只用于文件名", "负责人隐私名")
    )
    path = case / "plan-generation"
    assert json.loads((path / "notes.json").read_text())[0]["anchor"] == FACT
    assert (
        json.loads((path / "plan.json").read_text())["audit"]["assessment"]["fallback"]
        is True
    )
    with pytest.raises(helper.HireError):
        helper.run(
            cli(
                "plan --case test --confirm-job DEMO --name 只用于文件名 --date 20261201"
            ),
            root,
        )
    assert len(prompts) == 2


def test_private_path_and_input_fail_closed(workspace, monkeypatch):
    root, case = workspace
    prompts = fake_service(monkeypatch)
    with pytest.raises(helper.HireError):
        helper.run(cli("assess --case ../escape"), root)
    with pytest.raises(helper.HireError):
        helper.run(cli("assess --case test --target INVALID"), root)
    path = case / "evidence.json"
    path.chmod(0o644)
    with pytest.raises(helper.HireError):
        helper.run(cli("assess --case test"), root)
    alternate = case / "backup"
    path.rename(alternate)
    path.symlink_to(alternate)
    with pytest.raises(helper.HireError):
        helper.run(cli("assess --case test"), root)
    assert not prompts


def test_private_source_drift_or_bad_plan_cannot_publish(workspace, monkeypatch):
    root, case = workspace
    fake_service(monkeypatch)
    helper.run(cli("assess --case test --target DEMO"), root)
    args = cli("plan --case test --confirm-job DEMO --name 样例 --date 20261201")
    private(case / "evidence.json", helper.encode({"evidence": {}}))
    with pytest.raises(helper.HireError):
        helper.run(args, root)
    private(case / "evidence.json", helper.encode({"evidence": {"E1": FACT}}))
    monkeypatch.setattr(helper, "generate", lambda *a: ({"questions": []}, {}))
    with pytest.raises(ValueError):
        helper.run(args, root)
    assert not (case / "plan-generation").exists() and not list(
        case.parents[1].glob("*.md")
    )


@pytest.mark.parametrize(
    "role,model,expected",
    [
        ("adv_model", "first", False),
        ("adv_model", "second", True),
        ("base_model", "base", True),
    ],
)
def test_generate_routes_no_cache_metadata_and_body_logging(
    monkeypatch, caplog, tmp_path, role, model, expected
):
    import iris.config.loader as loader
    import iris.llm.router as router
    import iris.llm.service as svc

    chain = {
        "adv_model": [
            ("a", {"model": "first", "provider": "openai"}),
            ("b", {"model": "second", "provider": "openai"}),
        ],
        "base_model": [("c", {"model": "base", "provider": "openai"})],
    }
    manager = NS(
        get_models_by_priority=lambda r: chain[r],
        list_models=lambda r: [dict(model_id=i, **m) for i, m in chain[r]],
    )

    def generate(prompt, **kwargs):
        assert kwargs["temperature"] is None and kwargs["use_cache"] is False
        assert (
            kwargs["route_context"]["user_selected_role"] == "adv_model"
            and "force_model" not in kwargs
        )
        logging.getLogger("iris.llm.provider").error("secret: %s", prompt)
        return NS(
            text='{"ok":true}',
            model=model,
            provider="openai",
            selected_role=role,
            matched_rule="r",
            prompt_tokens=4,
            completion_tokens=2,
        )

    monkeypatch.setattr(loader, "load_config_bundle", lambda root: object())
    monkeypatch.setattr(
        router,
        "ModelRouter",
        lambda bundle: NS(
            route=lambda ctx: NS(selected_role="adv_model", allow_auto_upgrade=True)
        ),
    )
    monkeypatch.setattr(
        svc,
        "LLMService",
        lambda bundle: NS(
            get_provider=lambda: NS(get_model_manager=lambda: manager),
            generate=generate,
        ),
    )
    raw, audit = helper.generate(tmp_path, "assessment", "PRIVATE_BODY")
    assert (
        raw == {"ok": True}
        and audit["model"] == model
        and audit["selected_role"] == role
    )
    assert audit["fallback"] is expected and audit["role_fallback"] == (
        role == "base_model"
    )
    assert "PRIVATE_BODY" not in caplog.text and "PRIVATE_BODY" not in str(audit)


def test_trusted_title_slashes_become_fullwidth_but_name_cannot_escape(
    workspace, monkeypatch
):
    root, case = workspace
    fake_service(monkeypatch)
    private(
        root / "data/hiring/job-catalog.md", CATALOG.replace("示例岗", "硬件 / 机械岗")
    )
    helper.run(cli("assess --case test --target DEMO"), root)
    with pytest.raises(helper.HireError):
        helper.run(cli("plan --case test --confirm-job DEMO --name ../escape"), root)
    helper.run(
        cli("plan --case test --confirm-job DEMO --name 测试 --date 20261201"), root
    )
    assert (case.parents[1] / "20261201-测试-硬件 ／ 机械岗-面试方案.md").exists()


def test_standard_short_interview_uses_explicit_contract(workspace, monkeypatch):
    root, case = workspace
    private(root / "data/hiring/job-catalog.md", CATALOG.replace("轻量", "标准"))
    fake_service(monkeypatch)
    helper.run(cli("assess --case test --target DEMO"), root)
    seen = []

    def invoke(_root, phase, prompt):
        seen.append(prompt)
        p = questions()
        p["hypotheses"].append({"id": "H3", "claim": "掌握方法", "impact": "需验证"})
        p["questions"].extend(
            dict(q, qid=f"Q{i + 5}", hypothesis="H3", annotate=False)
            for i, q in enumerate(list(p["questions"]))
        )
        return p, dict(
            selected_role="adv_model", model="test", fallback=False, matched_rule="r"
        )

    monkeypatch.setattr(helper, "generate", invoke)
    with pytest.raises(helper.HireError):
        helper.run(
            cli("plan --case test --confirm-job DEMO --name 样例 --minutes 25"), root
        )
    assert not seen
    helper.run(
        cli(
            "plan --case test --confirm-job DEMO --name 样例 --date 20261201 --minutes 45"
        ),
        root,
    )
    assert "3 个假设、8–9 题" in seen[0]
    result = json.loads((case / "plan-generation/plan.json").read_text())
    assert result["minutes"] == 45 and len(result["plan"]["questions"]) == 8


def test_errors_do_not_echo_model_or_resume(monkeypatch, capsys):
    def fail(*args):
        raise ValueError("untrusted confidential body")

    monkeypatch.setattr(helper, "run", fail)
    assert helper.main(["assess", "--case", "case"]) == 2
    output = capsys.readouterr()
    assert not output.out and "untrusted confidential body" not in output.err
