"""Pure broadcast regression tests."""
from copy import deepcopy
from datetime import date, timedelta
import json

import pytest

from iris.broadcast_tracking.analysis import (
    DAILY_REPORT_SCHEMA, decompose_brand_contributions, evaluate_missing_reports,
    evaluate_numeric_rule, normalize_pilot_report, partition_findings,
    select_comparison_windows, track_narrative_events, validate_daily_report,
)


def report(end="2026-10-19", direct=50, orders=100):
    return {"window_start": (date.fromisoformat(end) - timedelta(days=6)).isoformat(),
            "window_end": end, "definition_version": "formal-v1",
            "total": {"direct": direct, "total": orders},
            "brands": {"A": {"direct": direct, "total": orders}},
            "evidence_refs": [{"message_id": "m1", "revision": 2}]}


def codes(result, key="errors"):
    return {issue["code"] for issue in result[key]}


def test_schema_and_json():
    assert "definition_version" in DAILY_REPORT_SCHEMA["required"]
    result = validate_daily_report(json.dumps(report()))
    assert result["decomposition_usable"]
    assert result["data"]["total"]["rate"] == .5
    assert result["evidence_refs"][0]["revision"] == 2


@pytest.mark.parametrize("payload", ["{", "null", [], 1])
def test_bad_root_is_structured(payload):
    assert validate_daily_report(payload)["status"] == "blocked"


@pytest.mark.parametrize("value,state", [(None, "missing"), (0, "present"),
    ({"state": "withdrawn"}, "withdrawn"), ({"state": "unparseable"}, "unparseable"),
    ({"state": "not_applicable"}, "not_applicable"), (False, "invalid"), (-1, "invalid")])
def test_unknown_is_not_zero(value, state):
    raw = report()
    raw["brands"]["A"]["direct"] = value
    result = validate_daily_report(raw)
    assert result["fields"]["brands.A.direct"]["state"] == state
    assert result["counts_usable"]
    assert result["data"]["brands"]["A"]["direct"] == (0 if state == "present" else None)


def test_source_rate_warning_keeps_counts_and_evidence():
    raw = report(direct=165, orders=229)
    raw["brands"]["A"].update(display_rate=72.0, evidence_refs=["image:row4"])
    result = validate_daily_report(raw)
    assert result["decomposition_usable"]
    assert "source_rate_mismatch" in codes(result, "warnings")
    assert result["warnings"][0]["evidence_refs"] == ["image:row4"]
    assert result["data"]["brands"]["A"]["direct"] == 165


def test_bad_brand_isolated_from_total():
    raw = report()
    raw["brands"]["A"]["direct"] = 101
    result = validate_daily_report(raw)
    assert result["counts_usable"] and not result["decomposition_usable"]
    assert "numerator_exceeds_denominator" in codes(result)


@pytest.mark.parametrize("start", ["2026-10-12", "2026-10-14", "20261013", None])
def test_exact_seven_day_business_window(start):
    raw = report()
    raw["window_start"] = start
    assert "expected_seven_day_window" in codes(validate_daily_report(raw))


def test_zero_denominator_has_no_rate_or_decomposition():
    result = validate_daily_report(report(direct=0, orders=0))
    assert result["data"]["total"]["rate"] is None
    assert not result["decomposition_usable"]


def test_category_and_brand_closure_isolated():
    raw = report()
    raw["categories"] = {"direct": 50, "other": 49}
    result = validate_daily_report(raw)
    assert result["counts_usable"] and not result["decomposition_usable"]
    assert "category_sum_mismatch" in codes(result)
    raw.pop("categories")
    raw["residual_orders"] = 1
    assert "brand_orders_sum_mismatch" in codes(validate_daily_report(raw))


def test_symmetric_decomposition_and_not_causal():
    old, new = report("2026-10-12", 40), report(direct=60, orders=120)
    new["brands"] = {"A": {"direct": 60, "total": 100}}
    result = decompose_brand_contributions(old, new)
    row = result["brands"][0]
    assert result["status"] == "ok" and not result["causal"]
    assert row["performance_pp"] > 0 and row["structure_pp"] < 0
    assert result["delta_pp"] == pytest.approx(10)
    assert result["closure_error_pp"] == pytest.approx(0, abs=1e-10)


def test_definition_changes_block_full_decomposition():
    old, new = report("2026-10-12"), report()
    new["definition_version"] = "v2"
    result = decompose_brand_contributions(old, new)
    assert "definition_changed" in codes(result)
    assert result["common_brands"] == ["A"]


def test_entry_and_exit_require_confirmation():
    old, new = report("2026-10-12", 20), report(direct=30)
    new["brands"] = {"B": {"direct": 30, "total": 100}}
    assert decompose_brand_contributions(old, new)["status"] == "blocked"
    result = decompose_brand_contributions(old, new, confirmed_entries=("B",), confirmed_exits=("A",))
    assert result["status"] == "ok"
    assert result["contribution_pp"] == pytest.approx(10)
    assert all(row["performance_pp"] is None for row in result["brands"])


def test_window_selection_gap_and_exact_nonoverlap():
    current = report()
    history = [report("2026-10-16"), report("2026-10-12"), report("2026-10-11")]
    result = select_comparison_windows(current, history)
    assert result["previous_gap_days"] == 3
    assert result["non_overlapping"]["window_end"] == "2026-10-12"
    assert "overlapping_windows" in codes(result, "warnings")
    result = select_comparison_windows(current, [history[0], history[2]])
    assert result["non_overlapping"] is None


def test_ambiguous_window_not_silently_chosen():
    result = select_comparison_windows(report(), [report("2026-10-12"), report("2026-10-12")])
    assert result["previous"] is None and result["non_overlapping"] is None


def observation(day, value, sample=100):
    return {"date": f"2026-10-{day:02}", "value": value, "sample_size": sample, "evidence_refs": [str(day)]}


@pytest.mark.parametrize("op,threshold,expected", [("gt", 10, False), ("gte", 10, True),
    ("lt", 11, True), ("lte", 10, True), ("eq", 10, True)])
def test_numeric_thresholds(op, threshold, expected):
    result = evaluate_numeric_rule([observation(19, 10)], {"kind": "threshold", "operator": op, "threshold": threshold})
    assert result["triggered"] is expected


def test_small_sample_and_invalid_latest_not_skipped():
    rows = [observation(18, 10), observation(19, 20, 2)]
    result = evaluate_numeric_rule(rows, {"threshold": 5, "min_samples": 10})
    assert result["status"] == "blocked" and not result["triggered"]


def test_change_and_trend_with_gaps():
    rows = [observation(17, 1), observation(18, 2), observation(19, 3)]
    result = evaluate_numeric_rule(rows, {"kind": "trend", "periods": 3, "operator": "gt", "window_days": 7})
    assert result["triggered"] and "overlapping_windows" in codes(result, "warnings")
    assert evaluate_numeric_rule([rows[0], rows[2]], {"kind": "trend", "periods": 2})["status"] == "blocked"
    assert evaluate_numeric_rule(rows, {"kind": "change", "threshold": .5})["triggered"]
    assert evaluate_numeric_rule(rows, {"kind": "change", "baseline": 2, "threshold": 1, "operator": "eq"})["triggered"]


def test_missing_schedule_requires_collection_completeness():
    dates = ["2026-10-16", "2026-10-19"]
    assert not evaluate_missing_reports(dates, [], collection_complete=False)["triggered"]
    result = evaluate_missing_reports(dates, [dates[0]], collection_complete=True)
    assert result["missing_dates"] == [dates[1]]
    assert not evaluate_missing_reports(dates, [], collection_complete=True, as_of="2026-10-15")["triggered"]


def test_narrative_unmentioned_not_recovery_and_explicit_resolution():
    first = track_narrative_events({}, [{"id": "x", "status": "blocked", "evidence_refs": ["m1"], "due_date": "2026-10-19"}])
    untouched = track_narrative_events(first["issues"], [])
    assert untouched["issues"]["x"]["status"] == "blocked"
    next_result = track_narrative_events(untouched["issues"], [{"id": "x", "status": "blocked", "due_date": "2026-10-20", "evidence_refs": ["m2"]}])
    assert next_result["issues"]["x"]["postponements"] == 1
    assert next_result["issues"]["x"]["blocked_mentions"] == 2
    resolved = track_narrative_events(next_result["issues"], [{"id": "x", "status": "resolved", "evidence_refs": ["m3"]}])
    assert resolved["issues"]["x"]["closed"]
    assert not first["issues"]["x"]["closed"]


def test_narrative_cannot_invent_status_or_evidence():
    result = track_narrative_events({}, [{"id": "x", "status": "resolved"}, {"id": "y", "text": "no mention"}])
    assert not result["issues"] and result["status"] == "partial"


def test_exploration_cannot_strong_alert():
    raw = [{"channel": "exploratory", "strong_alert": True},
           {"channel": "determined", "rule_id": "r1", "strong_alert": True}]
    original = deepcopy(raw)
    result = partition_findings(raw)
    assert not result["exploratory"][0]["strong_alert"]
    assert result["determined"][0]["strong_alert"]
    assert raw == original


def test_pilot_adapter_and_input_immutability():
    raw = {"start": "2026-10-13", "end": "2026-10-19", "total_direct": 50,
           "total_orders": 100, "total_rate_pct": 50,
           "brands": [{"brand": "A", "direct": 50, "orders": 80, "rate_pct": 62.5}],
           "covered_non_direct": 30, "uncovered_orders": 15, "other_orders": 5}
    original = deepcopy(raw)
    result = normalize_pilot_report(raw)
    assert validate_daily_report(result["data"])["decomposition_usable"]
    assert raw == original
    assert normalize_pilot_report({"brands": [{"name": "A"}, {"name": "A"}]})["status"] == "blocked"
