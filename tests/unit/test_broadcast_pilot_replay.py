"""Offline replay regressions use anonymous counts; private pilot is optional."""
from copy import deepcopy
from datetime import date, timedelta
import importlib.util
import json
from pathlib import Path
import sys

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location("broadcast_pilot_replay", _PROJECT_ROOT / "scripts/replay_broadcast_pilot.py")
assert _SPEC and _SPEC.loader
replay = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = replay
_SPEC.loader.exec_module(replay)


def anonymous_records():
    """22 snapshots with realistic weekdays/gaps, five anonymous dimensions."""
    ends = [date(2026, 9, 20) + timedelta(days=i) for i in range(30)
            if (date(2026, 9, 20) + timedelta(days=i)).weekday() not in (4, 5)]
    assert len(ends) == 22
    rows = []
    for index, end in enumerate(ends):
        brands = [{"brand": f"Brand-{n}", "direct": 20 + n + index,
                   "orders": 50 + n * 5 + index,
                   "rate_pct": round(100 * (20 + n + index) / (50 + n * 5 + index), 1)}
                  for n in range(5)]
        direct, covered = sum(x["direct"] for x in brands), sum(x["orders"] for x in brands)
        total = covered + 80
        rows.append({"is_report": True, "start": (end - timedelta(days=6)).isoformat(),
                     "end": end.isoformat(), "total_direct": direct, "total_orders": total,
                     "total_rate_pct": round(direct / total * 100, 1), "brands": brands,
                     "covered_non_direct": covered - direct, "uncovered_orders": 30,
                     "other_orders": 50, "message_id": f"anonymous-{index}", "warnings": []})
    # Preserve three source rate discrepancies while count arithmetic stays valid.
    for index in (0, 7, 14):
        rows[index]["brands"][0]["rate_pct"] += 1
        rows[index]["warnings"] = ["brand_rate_Brand-0"]
    return rows


def test_anonymous_replay_closure_and_source_warnings():
    source = anonymous_records()
    snapshot = deepcopy(source)
    result = replay.replay_records(source)
    assert source == snapshot
    assert result["records"] == result["counts_usable"] == 22
    assert len(result["adjacent"]) == 21
    assert len(result["nonoverlap_weekly"]) == 17
    assert len(result["rate_warnings"]) == len(result["source_warnings"]) == 3
    assert all(warning["code"] == "source_rate_mismatch" for warning in result["rate_warnings"])
    for item in result["adjacent"] + result["nonoverlap_weekly"]:
        assert item["status"] == "ok"
        assert item["closure_error_pp"] == pytest.approx(0, abs=1e-10)
        assert item["performance_pp"] + item["mix_pp"] == pytest.approx(item["delta_pp"], abs=1e-10)
        assert item["causal"] is False
    assert result["external_calls"] == 0


def test_replay_blocks_invalid_counts_and_duplicate_windows():
    rows = anonymous_records()
    rows[0]["total_direct"] += 1
    with pytest.raises(ValueError, match="closure"):
        replay.replay_records(rows)
    rows = anonymous_records()
    with pytest.raises(ValueError, match="Duplicate"):
        replay.replay_records(rows + [deepcopy(rows[0])])


def test_script_preserves_inputs_and_refuses_existing_output(tmp_path):
    records = anonymous_records()
    result = replay.replay_records(records)
    reference = {"records": 22}
    for key in ("adjacent", "nonoverlap_weekly"):
        reference[key] = [{"end_window": item["current_window"], "overall_pp": item["delta_pp"],
                           "brands": [{"brand": b["brand"], "rate_pp": b["performance_pp"],
                                       "mix_pp": b["structure_pp"], "total_pp": b["total_pp"]}
                                      for b in item["brands"]]} for item in result[key]]
    (tmp_path / "count-validated-records.json").write_text(json.dumps(records), encoding="utf-8")
    (tmp_path / "analysis.json").write_text(json.dumps(reference), encoding="utf-8")
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    assert replay.main(["--root", str(tmp_path)]) == 0
    output = json.loads((tmp_path / "replay-v1.json").read_text(encoding="utf-8"))
    assert all(output["reference_checks"].values())
    assert all((tmp_path / name).read_bytes() == data for name, data in before.items())
    with pytest.raises(SystemExit) as exc:
        replay.main(["--root", str(tmp_path)])
    assert exc.value.code == 1
    with pytest.raises(SystemExit) as exc:
        replay.main(["--root", str(tmp_path), "--output", str(tmp_path / "analysis.json")])
    assert exc.value.code == 2


def test_saved_pilot_if_available():
    """Optional local evidence check; CI has no dependency on gitignored data."""
    root = _PROJECT_ROOT / "data/broadcast_tracking_pilot/82fb27e3-8ad6-41b6-a2a7-f4ccac1349d8"
    if not (root / "count-validated-records.json").exists() or not (root / "analysis.json").exists():
        pytest.skip("Private pilot counts/analysis are unavailable; anonymous replay covers production API")
    result = replay.replay_records(json.loads((root / "count-validated-records.json").read_text(encoding="utf-8")),
                                   json.loads((root / "analysis.json").read_text(encoding="utf-8")))
    assert result["records"] == result["counts_usable"] == 22
    assert len(result["adjacent"]) == 21
    assert len(result["nonoverlap_weekly"]) == 17
    assert len(result["rate_warnings"]) == 3
    # Source accumulated duplicate warning strings across experiment passes.
    assert len(result["source_warnings"]) == 6
    assert len({(item["window_end"], item["source_code"]) for item in result["source_warnings"]}) == 3
    latest = result["latest_week"]
    assert latest["delta_pp"] == pytest.approx(0.4267904035621495, abs=1e-10)
    assert latest["performance_pp"] == pytest.approx(1.5388855819892407, abs=1e-10)
    assert latest["mix_pp"] == pytest.approx(-1.1120951784270875, abs=1e-10)
    assert all(item["closure_error_pp"] == pytest.approx(0, abs=1e-10)
               for item in result["adjacent"] + result["nonoverlap_weekly"])
