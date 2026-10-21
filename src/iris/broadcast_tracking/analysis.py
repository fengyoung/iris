"""Pure broadcast validation/analysis. Rates: source percent, computed fraction.

Deltas/contributions use percentage points. Missing never means zero.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, timedelta
import json
import math
from operator import eq, ge, gt, le, lt
from typing import Any, cast

_OPERATORS = {"gt": gt, "gte": ge, "lt": lt, "lte": le, "eq": eq}
_NON_VALUES = {"missing", "unparseable", "not_applicable", "withdrawn"}
_COUNT = {"oneOf": [
    {"type": ["integer", "null"], "minimum": 0},
    {"type": "object", "required": ["state"], "properties": {
        "state": {"enum": ["present", "missing", "unparseable", "not_applicable", "withdrawn"]},
        "value": {"type": ["integer", "null"], "minimum": 0}}}]}
_PAIR = {"type": "object", "required": ["direct", "total"], "properties": {
    "direct": _COUNT, "total": _COUNT,
    "display_rate": {"type": ["number", "null"], "minimum": 0, "maximum": 100}}}
DAILY_REPORT_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object",
    "required": ["window_start", "window_end", "definition_version", "total", "brands"],
    "properties": {"window_start": {"type": "string", "format": "date"},
                   "window_end": {"type": "string", "format": "date"},
                   "definition_version": {"type": "string", "minLength": 1},
                   "total": _PAIR, "brands": {"type": "object", "additionalProperties": _PAIR},
                   "categories": {"type": "object", "additionalProperties": _COUNT},
                   "residual_orders": _COUNT, "evidence_refs": {"type": "array"}}}


def _result(status: str = "ok", **kwargs: Any) -> dict[str, Any]:
    return {"status": status, "errors": [], "warnings": [], "evidence_refs": [], **kwargs}


def _issue(field: str, code: str, refs: Any = None) -> dict[str, Any]:
    return {"field": field, "code": code, "evidence_refs": deepcopy(refs or [])}


def _day(value: Any) -> date | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.isoformat() == value else None


def _number(value: Any) -> bool:
    return ((isinstance(value, int) and not isinstance(value, bool))
            or (isinstance(value, float) and math.isfinite(value)))


def normalize_pilot_report(payload: Any) -> dict[str, Any]:
    """Adapt pilot flat/list shape. Return errors, never fabricate counts."""
    if not isinstance(payload, dict):
        return _result("blocked", data=None, errors=[_issue("$", "expected_object")])
    if "window_start" in payload:
        return _result(data=deepcopy(payload))
    if not isinstance(payload.get("brands"), list):
        return _result("blocked", data=None, errors=[_issue("brands", "expected_list")])
    brands = {}
    for row in payload["brands"]:
        if not isinstance(row, dict) or not isinstance(row.get("brand", row.get("name")), str):
            return _result("blocked", data=None, errors=[_issue("brands", "invalid_brand")])
        name = row.get("brand", row.get("name"))
        if name in brands:
            return _result("blocked", data=None, errors=[_issue("brands", "duplicate_brand")])
        brands[name] = {"direct": row.get("direct"), "total": row.get("orders"),
                        "display_rate": row.get("rate_pct"),
                        "evidence_refs": deepcopy(row.get("evidence_refs", []))}
    data = {"window_start": payload.get("start"), "window_end": payload.get("end"),
            "definition_version": payload.get("definition_version", "pilot-formal-identification-v1"),
            "total": {"direct": payload.get("total_direct"), "total": payload.get("total_orders"),
                      "display_rate": payload.get("total_rate_pct")}, "brands": brands,
            "evidence_refs": deepcopy(payload.get("evidence_refs", []))}
    data["categories"] = {key: payload.get(key) for key in
                          ("covered_non_direct", "uncovered_orders", "other_orders")}
    data["categories"]["direct"] = payload.get("total_direct")
    residual = [payload.get(key) for key in ("uncovered_orders", "other_orders")]
    if all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in residual):
        data["residual_orders"] = sum(residual)
    return _result(data=data)


def _count(value: Any, field: str, fields: dict, errors: list) -> int | None:
    state = "present"
    if isinstance(value, dict):
        state, value = value.get("state", "present"), value.get("value")
    if state in _NON_VALUES or value is None:
        fields[field] = {"state": state if state in _NON_VALUES else "missing", "value": None}
        return None
    if state != "present" or isinstance(value, bool) or not isinstance(value, int) or value < 0:
        fields[field] = {"state": "invalid", "value": None}
        errors.append(_issue(field, "invalid_count"))
        return None
    fields[field] = {"state": "present", "value": value}
    return value


def _pair(raw: Any, path: str, fields: dict, errors: list, warnings: list, tolerance: float) -> dict:
    if not isinstance(raw, dict):
        errors.append(_issue(path, "expected_count_pair"))
        raw = {}
    direct = _count(raw.get("direct"), path + ".direct", fields, errors)
    total = _count(raw.get("total"), path + ".total", fields, errors)
    usable = direct is not None and total is not None
    if direct is not None and total is not None and direct > total:
        errors.append(_issue(path, "numerator_exceeds_denominator", raw.get("evidence_refs")))
        usable = False
    rate = direct / total if usable and direct is not None and total else None
    display = raw.get("display_rate")
    if display is not None:
        if not _number(display) or not 0 <= display <= 100:
            errors.append(_issue(path + ".display_rate", "invalid_display_rate"))
        elif rate is not None and abs(display - rate * 100) > tolerance + 1e-12:
            warnings.append(_issue(path + ".display_rate", "source_rate_mismatch", raw.get("evidence_refs")))
    return {"direct": direct, "total": total, "display_rate": display, "rate": rate,
            "counts_usable": usable, "evidence_refs": deepcopy(raw.get("evidence_refs", []))}


def _closure(data: dict, fields: dict, errors: list) -> bool:
    total, brands = data["total"], data["brands"]
    complete = bool(brands) and all(row["counts_usable"] for row in brands.values())
    closed = complete and total["counts_usable"]
    if closed and sum(row["direct"] for row in brands.values()) != total["direct"]:
        errors.append(_issue("brands.direct", "brand_direct_sum_mismatch"))
        closed = False
    residual = _count(data.get("residual_orders"), "residual_orders", fields, errors)
    if complete and total["counts_usable"]:
        covered = sum(row["total"] for row in brands.values())
        if covered > total["total"] or (residual is not None and covered + residual != total["total"]):
            errors.append(_issue("brands.total", "brand_orders_sum_mismatch"))
            closed = False
    categories = data.get("categories")
    if categories is not None:
        if not isinstance(categories, dict):
            errors.append(_issue("categories", "expected_object"))
            return False
        values = [_count(value, "categories." + str(key), fields, errors) for key, value in categories.items()]
        if any(value is None for value in values):
            return False
        if values and total["counts_usable"] and sum(value for value in values if value is not None) != total["total"]:
            errors.append(_issue("categories", "category_sum_mismatch"))
            closed = False
    return bool(closed)


def validate_daily_report(payload: Any, *, rate_tolerance_pp: float = 0.051) -> dict[str, Any]:
    """Independent pairs remain usable despite failed sibling/dependent fields.

    Categories, when supplied, are a full partition of total orders.
    """
    result = _result(data=None, fields={}, counts_usable=False, decomposition_usable=False)
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            return {**result, "status": "blocked", "errors": [_issue("$", "invalid_json")]}
    if not isinstance(payload, dict):
        return {**result, "status": "blocked", "errors": [_issue("$", "expected_object")]}
    if not _number(rate_tolerance_pp) or rate_tolerance_pp < 0:
        return {**result, "status": "blocked", "errors": [_issue("rate_tolerance_pp", "invalid_tolerance")]}
    data = deepcopy(payload)
    result["data"] = data
    result["evidence_refs"] = deepcopy(data.get("evidence_refs", []))
    errors, warnings, fields = result["errors"], result["warnings"], result["fields"]
    start, end = _day(data.get("window_start")), _day(data.get("window_end"))
    window_ok = start is not None and end is not None and (end - start).days == 6
    if not window_ok:
        errors.append(_issue("window", "expected_seven_day_window"))
    definition_ok = isinstance(data.get("definition_version"), str) and bool(data["definition_version"].strip())
    if not definition_ok:
        errors.append(_issue("definition_version", "missing_definition"))
    data["total"] = _pair(data.get("total"), "total", fields, errors, warnings, rate_tolerance_pp)
    brands = data.get("brands")
    if not isinstance(brands, dict):
        errors.append(_issue("brands", "expected_object"))
        brands = {}
    data["brands"] = {str(name): _pair(row, "brands." + str(name), fields, errors, warnings, rate_tolerance_pp)
                      for name, row in brands.items()}
    closed = _closure(data, fields, errors)
    result["counts_usable"] = data["total"]["counts_usable"] and window_ok and definition_ok
    result["decomposition_usable"] = result["counts_usable"] and closed and bool(data["total"]["total"])
    missing = any(v["state"] != "present" for k, v in fields.items() if k != "residual_orders")
    result["status"] = "partial" if errors or warnings or missing else "ok"
    if not result["counts_usable"]:
        result["status"] = "blocked"
    return result


def _validated(report: Any) -> dict:
    return validate_daily_report(report.get("data", report) if isinstance(report, dict) else report)


def decompose_brand_contributions(previous: dict, current: dict, *,
                                  confirmed_entries: tuple[str, ...] = (),
                                  confirmed_exits: tuple[str, ...] = ()) -> dict:
    """Exact symmetric descriptive decomposition, not causal attribution."""
    old, new = _validated(previous), _validated(current)
    result = _result("blocked", brands=[], causal=False)
    result["warnings"] = old["warnings"] + new["warnings"]
    result["evidence_refs"] = old["evidence_refs"] + new["evidence_refs"]
    if not old["decomposition_usable"] or not new["decomposition_usable"]:
        result["errors"] = [_issue("comparison", "invalid_dependencies")]
        return result
    a, b = old["data"], new["data"]
    if a["definition_version"] != b["definition_version"]:
        result["errors"] = [_issue("definition_version", "definition_changed")]
        result["common_brands"] = sorted(set(a["brands"]) & set(b["brands"]))
        return result
    if a["window_end"] >= b["window_end"]:
        result["errors"] = [_issue("window", "comparison_not_chronological")]
        return result
    rows = []
    for name in sorted(set(a["brands"]) | set(b["brands"])):
        row = _brand_contribution(name, a["brands"].get(name), b["brands"].get(name),
                                  a["total"]["total"], b["total"]["total"], confirmed_entries, confirmed_exits)
        if "error" in row:
            result["errors"].append(_issue("brands." + name, row["error"]))
        rows.append(row)
    result["brands"] = rows
    if result["errors"]:
        return result
    delta = (b["total"]["rate"] - a["total"]["rate"]) * 100
    contribution = sum(row["total_pp"] for row in rows)
    result.update(status="ok", delta_pp=delta, contribution_pp=contribution,
                  closure_error_pp=contribution - delta,
                  previous_window=[a["window_start"], a["window_end"]],
                  current_window=[b["window_start"], b["window_end"]])
    return result


def _brand_contribution(name: str, x: Any, y: Any, n0: int, n1: int,
                        entries: tuple[str, ...], exits: tuple[str, ...]) -> dict:
    row = {"brand": name, "evidence_refs":
           (x or {}).get("evidence_refs", []) + (y or {}).get("evidence_refs", [])}
    active0, active1 = x is not None and x["total"] > 0, y is not None and y["total"] > 0
    if not active0 and active1:
        if name not in entries:
            return {**row, "error": "unconfirmed_entry_or_missing"}
        value = 100 * y["direct"] / n1
        return {**row, "kind": "entry", "performance_pp": None, "structure_pp": None,
                "boundary_pp": value, "total_pp": value}
    if active0 and not active1:
        if name not in exits:
            return {**row, "error": "unconfirmed_exit_or_missing"}
        value = -100 * x["direct"] / n0
        return {**row, "kind": "exit", "performance_pp": None, "structure_pp": None,
                "boundary_pp": value, "total_pp": value}
    if not active0 and not active1:
        return {**row, "kind": "inactive", "performance_pp": None, "structure_pp": None,
                "boundary_pp": 0.0, "total_pp": 0.0}
    w0, w1, r0, r1 = x["total"] / n0, y["total"] / n1, x["rate"], y["rate"]
    performance = (w0 + w1) / 2 * (r1 - r0) * 100
    structure = (r0 + r1) / 2 * (w1 - w0) * 100
    return {**row, "kind": "common", "performance_pp": performance,
            "structure_pp": structure, "boundary_pp": 0.0, "total_pp": performance + structure}


def select_comparison_windows(current: dict, history: list[dict]) -> dict:
    """Prior valid snapshot and EXACT adjacent nonoverlapping seven-day window.

    Duplicate business windows are ambiguous. Never sum snapshots/average rates.
    """
    latest = _validated(current)
    result = _result(previous=None, non_overlapping=None)
    if not latest["counts_usable"]:
        return _result("blocked", previous=None, non_overlapping=None,
                       errors=[_issue("current", "invalid_dependencies")])
    data = latest["data"]
    valid = [_validated(item) for item in history]
    rows = [item["data"] for item in valid if item["counts_usable"]
            and item["data"]["definition_version"] == data["definition_version"]
            and item["data"]["window_end"] < data["window_end"]]
    rows.sort(key=lambda item: item["window_end"])
    previous = rows[-1] if rows else None
    target = (cast(date, _day(data["window_end"])) - timedelta(days=7)).isoformat()
    baseline = [item for item in rows if item["window_end"] == target]
    if previous and sum(item["window_end"] == previous["window_end"] for item in rows) == 1:
        result["previous"] = previous
        gap = (cast(date, _day(data["window_end"])) - cast(date, _day(previous["window_end"]))).days
        result["previous_gap_days"] = gap
        if gap < 7:
            result["warnings"].append(_issue("previous", "overlapping_windows"))
    else:
        result["warnings"].append(_issue("previous", "missing_or_ambiguous_baseline"))
    if len(baseline) == 1:
        result["non_overlapping"] = baseline[0]
    else:
        result["warnings"].append(_issue("non_overlapping", "missing_or_ambiguous_baseline"))
    result["status"] = "partial" if result["warnings"] else "ok"
    return result


def evaluate_numeric_rule(observations: list[dict], rule: dict) -> dict:
    """Rows: date (business ISO), value, sample_size, state/evidence_refs.

    Threshold/change units must match. Trends use periods observations with
    cadence_days (default 1). Numeric baseline overrides prior sample baseline.
    """
    result = _result("blocked", triggered=False, channel="determined", strong_alert=False)
    kind, operator = rule.get("kind", "threshold"), rule.get("operator", "gt")
    if kind not in {"threshold", "change", "trend"} or operator not in _OPERATORS:
        result["errors"] = [_issue("rule", "unsupported_rule")]
        return result
    minimum, periods, cadence = rule.get("min_samples", 1), rule.get("periods", 3), rule.get("cadence_days", 1)
    if any(isinstance(x, bool) or not isinstance(x, int) or x < 1 for x in (minimum, periods, cadence)):
        result["errors"] = [_issue("rule", "invalid_sample_or_period_configuration")]
        return result
    rows = sorted(observations, key=lambda row: str(row.get("date", "")))
    needed = periods if kind == "trend" else (2 if kind == "change" and not _number(rule.get("baseline")) else 1)
    selected = rows[-needed:]
    if len(selected) < needed:
        result["errors"] = [_issue("observations", "insufficient_history")]
        return result
    for row in selected:
        if (_day(row.get("date")) is None or not _number(row.get("value"))
                or row.get("state", "present") != "present"
                or not _number(row.get("sample_size")) or row["sample_size"] < minimum):
            result["errors"].append(_issue("observations", "missing_invalid_or_small_sample"))
    if result["errors"]:
        return result
    dates = [cast(date, _day(row["date"])) for row in selected]
    gaps = [(b - a).days for a, b in zip(dates, dates[1:])]
    if any(gap <= 0 or (kind == "trend" and gap != cadence) for gap in gaps):
        result["errors"] = [_issue("observations", "non_contiguous_periods")]
        return result
    if kind == "change" and gaps and gaps[-1] != cadence:
        result["warnings"].append(_issue("observations", "actual_snapshot_gap"))
        result["gap_days"] = gaps[-1]
    result["evidence_refs"] = [ref for row in selected for ref in row.get("evidence_refs", [])]
    if kind == "trend":
        if periods < 2:
            result["errors"] = [_issue("rule.periods", "trend_requires_two_periods")]
            return result
        values = [row["value"] for row in selected]
        triggered = all(_OPERATORS[operator](b, a) for a, b in zip(values, values[1:]))
        value = values[-1] - values[0]
    else:
        if not _number(rule.get("threshold")):
            result["errors"] = [_issue("rule.threshold", "invalid_threshold")]
            return result
        value = selected[-1]["value"]
        if kind == "change":
            value -= rule["baseline"] if _number(rule.get("baseline")) else selected[0]["value"]
        triggered = _OPERATORS[operator](value, rule["threshold"])
    if _number(rule.get("window_days", 1)) and rule.get("window_days", 1) > cadence and needed > 1:
        result["warnings"].append(_issue("observations", "overlapping_windows"))
    result.update(status="ok", triggered=triggered, strong_alert=triggered, value=value)
    return result


def evaluate_missing_reports(expected_dates: list[str], observed_dates: list[str], *,
                             collection_complete: bool, as_of: str | None = None) -> dict:
    """Expected dates are caller's due schedule AFTER grace/workday filtering.

    Failed collection is a blind spot, not evidence of missing reports.
    """
    if any(_day(day) is None for day in expected_dates + observed_dates) or (as_of is not None and _day(as_of) is None):
        return _result("blocked", triggered=False, missing_dates=[], errors=[_issue("dates", "invalid_date")])
    if not collection_complete:
        return _result("blocked", triggered=False, missing_dates=[], errors=[_issue("collection", "incomplete_collection")])
    missing = sorted(set(day for day in expected_dates if as_of is None or day <= as_of) - set(observed_dates))
    return _result(triggered=bool(missing), missing_dates=missing, channel="determined", strong_alert=bool(missing))


def track_narrative_events(previous: dict, events: list[dict]) -> dict:
    """Fold explicit chronological events by stable id; unmentioned issues persist.

    Plan is not completion. Only explicit resolved/completed/cancelled closes.
    Human handling remains independent from observed status.
    """
    issues = deepcopy(previous)
    result = _result(issues=issues, transitions=[])
    allowed = {"planned", "in_progress", "no_progress", "blocked", "at_risk", "resolved", "completed", "cancelled"}
    for event in events:
        identity, status = event.get("id"), event.get("status")
        if not isinstance(identity, str) or not identity or status not in allowed:
            result["errors"].append(_issue("event", "explicit_id_and_status_required", event.get("evidence_refs")))
            continue
        if not event.get("evidence_refs"):
            result["errors"].append(_issue("event." + identity, "evidence_required"))
            continue
        old = issues.get(identity, {})
        due = event.get("due_date")
        if due is not None and _day(due) is None:
            result["errors"].append(_issue("event." + identity + ".due_date", "invalid_date"))
            continue
        issue = {**old, **deepcopy(event), "explicit_status": True,
                 "closed": status in {"resolved", "completed", "cancelled"}}
        issue["blocked_mentions"] = old.get("blocked_mentions", 0) + (status == "blocked")
        issue["no_progress_mentions"] = old.get("no_progress_mentions", 0) + (status == "no_progress")
        moved = due is not None and old.get("due_date") is not None and due > old["due_date"]
        issue["postponements"] = old.get("postponements", 0) + moved
        issues[identity] = issue
        result["transitions"].append({"id": identity, "from": old.get("status"), "to": status,
                                       "evidence_refs": deepcopy(event["evidence_refs"])})
        result["evidence_refs"].extend(deepcopy(event["evidence_refs"]))
    result["status"] = "partial" if result["errors"] else "ok"
    return result


def partition_findings(findings: list[dict]) -> dict:
    """Unknown provenance is exploratory, never an implicit strong alert."""
    result = _result(determined=[], exploratory=[])
    for raw in findings:
        finding = deepcopy(raw)
        determined = finding.get("channel") == "determined" and bool(finding.get("rule_id"))
        key = "determined" if determined else "exploratory"
        finding["channel"] = key
        finding["strong_alert"] = bool(finding.get("strong_alert")) if determined else False
        finding.setdefault("evidence_refs", [])
        result[key].append(finding)
    return result
