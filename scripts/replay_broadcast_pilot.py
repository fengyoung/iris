"""Replay saved pilot counts through production validation, without external I/O.

Usage: python scripts/replay_broadcast_pilot.py --root <pilot-run-directory>
The immutable experiment inputs are read only; output defaults to replay-v1.json.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
import math
from pathlib import Path
import sys
from typing import Any

# Support direct execution without requiring an editable installation.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from iris.broadcast_tracking.analysis import (  # noqa: E402
    decompose_brand_contributions,
    normalize_pilot_report,
    select_comparison_windows,
    validate_daily_report,
)


def _comparison(previous: dict, current: dict) -> dict:
    result = decompose_brand_contributions(previous, current)
    if result["status"] != "ok":
        raise ValueError(f"Blocked comparison: {result['errors']}")
    result["performance_pp"] = sum(row["performance_pp"] or 0 for row in result["brands"])
    result["mix_pp"] = sum(row["structure_pp"] or 0 for row in result["brands"])
    if not math.isclose(result["closure_error_pp"], 0, abs_tol=1e-10):
        raise ValueError("Contribution decomposition does not close")
    return result


def replay_records(records: list[dict[str, Any]], reference: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate flat pilot reports and compare snapshots, never sum rolling counts."""
    if not records:
        raise ValueError("No pilot records")
    ordered = sorted(deepcopy(records), key=lambda row: (row["end"], row["start"]))
    if len({(row["start"], row["end"]) for row in ordered}) != len(ordered):
        raise ValueError("Duplicate business windows are ambiguous")
    validated: list[dict[str, Any]] = []
    source_warnings: list[dict[str, Any]] = []
    for row in ordered:
        # Message ids are evidence identities; no credentials or source text is copied.
        row["evidence_refs"] = [{"message_id": row.get("message_id"), "window_end": row["end"]}]
        normalized = normalize_pilot_report(row)
        if normalized["status"] != "ok":
            raise ValueError(f"Cannot normalize pilot record: {normalized['errors']}")
        checked = validate_daily_report(normalized["data"])
        if not checked["decomposition_usable"]:
            raise ValueError(f"Pilot counts fail closure: {checked['errors']}")
        validated.append(checked)
        source_warnings.extend({"window_end": row["end"], "message_id": row.get("message_id"), "source_code": code}
                               for code in row.get("warnings", []))
    adjacent = [_comparison(a, b) for a, b in zip(validated, validated[1:])]
    weekly = []
    for index, current in enumerate(validated):
        windows = select_comparison_windows(current, validated[:index])
        if windows["non_overlapping"] is not None:
            weekly.append(_comparison(windows["non_overlapping"], current))
    rate_warnings = [{"window_end": item["data"]["window_end"], **warning}
                     for item in validated for warning in item["warnings"]]
    result = {"replay_version": 1, "records": len(validated), "external_calls": 0,
              "counts_usable": sum(item["counts_usable"] for item in validated),
              "source_warnings": source_warnings, "rate_warnings": rate_warnings,
              "validation": validated, "adjacent": adjacent, "nonoverlap_weekly": weekly,
              "first_last": _comparison(validated[0], validated[-1]) if len(validated) > 1 else None,
              "latest_week": weekly[-1] if weekly else None}
    if reference is not None:
        checks = _check_reference(result, reference)
        result["reference_checks"] = checks
        if not all(checks.values()):
            raise ValueError(f"Replay differs from saved analysis: {checks}")
    return result


def _check_reference(result: dict, reference: dict) -> dict[str, bool]:
    checks = {"record_count": result["records"] == reference.get("records")}
    for key in ("adjacent", "nonoverlap_weekly"):
        actual, expected = result[key], reference.get(key, [])
        checks[key + "_count"] = len(actual) == len(expected)
        expected_by_window = {tuple(item["end_window"]): item for item in expected}
        matches = []
        for item in actual:
            old = expected_by_window.get(tuple(item["current_window"]))
            match = old is not None and math.isclose(item["delta_pp"], old["overall_pp"], abs_tol=1e-10)
            expected_brands = {brand["brand"]: brand for brand in (old or {}).get("brands", [])}
            for brand in item["brands"]:
                saved = expected_brands.get(brand["brand"])
                match = match and saved is not None and all(math.isclose(brand[new], saved[old_key], abs_tol=1e-10)
                                                     for new, old_key in (("performance_pp", "rate_pp"),
                                                                          ("structure_pp", "mix_pp"),
                                                                          ("total_pp", "total_pp")))
            matches.append(match)
        checks[key + "_values"] = all(matches)
    return checks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="Directory containing saved pilot JSON inputs")
    parser.add_argument("--output", type=Path, help="New JSON destination (default: ROOT/replay-v1.json)")
    args = parser.parse_args(argv)
    root = args.root.resolve()
    destination = (args.output or root / "replay-v1.json").resolve()
    protected = {root / "count-validated-records.json", root / "analysis.json"}
    if destination in protected:
        parser.error("Output must not overwrite experiment inputs")
    try:
        records = json.loads((root / "count-validated-records.json").read_text(encoding="utf-8"))
        reference = json.loads((root / "analysis.json").read_text(encoding="utf-8"))
        result = replay_records(records, reference)
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive creation prevents silently replacing any prior replay evidence.
        with destination.open("x", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(1, f"Replay failed: {exc}\n")
    print(json.dumps({"records": result["records"], "adjacent": len(result["adjacent"]),
                      "nonoverlap_weekly": len(result["nonoverlap_weekly"]),
                      "rate_warnings": len(result["rate_warnings"]), "output": str(destination)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
