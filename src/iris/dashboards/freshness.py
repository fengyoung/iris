"""Business dates and provenance. Never substitute a render/fetch timestamp."""
from __future__ import annotations

import re
from datetime import date

_DAY = r"(20\d{2})[-/.年]\s*(\d{1,2})[-/.月]\s*(\d{1,2})(?:日)?(?!\d)"
_MONTH = r"(20\d{2})\s*[-/年]\s*(\d{1,2})(?:\s*月)?(?![\d/-])"
_DAY_LABELS = ("数据截至", "数据截止", "取数分区", "数据日期", "数据日", "更新日期")
_SEP = r"[：:\s]*"


def _iso(parts: tuple[str, ...]) -> str:
    try:
        values = [int(x) for x in parts]
        d = date(values[0], values[1], values[2] if len(values) == 3 else 1)
        return d.isoformat() if len(values) == 3 else d.isoformat()[:7]
    except ValueError:
        return ""


def _unique(values: set[str]) -> str:
    return next(iter(values)) if len(values) == 1 else ""


def extract_data_stamp(text: str) -> tuple[str, str]:
    """Return a labeled, unambiguous business date (day or reporting month)."""
    found: dict[str, str] = {}
    for label in _DAY_LABELS:
        for match in re.finditer(label + _SEP + _DAY, text):
            day = _iso(match.groups())
            if not day:
                return "", ""
            found.setdefault(day, label)
    if found:
        return next(iter(found.items())) if len(found) == 1 else ("", "")
    ends = {_iso(m.groups()[3:]) for m in re.finditer("数据区间" + _SEP + _DAY + r"\s*[~～至]\s*" + _DAY, text)}
    if ends:
        value = _unique(ends)
        return (value, "数据区间结束日") if value else ("", "")
    months = {_iso(m.groups()) for m in re.finditer(r"(?:统计周期|数据周期|统计月份|数据月份|报告期)" + _SEP + _MONTH, text)}
    value = _unique(months)
    if value:
        return value, "统计期间"
    # 「2026 年 11 月（11-01 ～ 11-30）」：括号内的起止日证明这是报告期，而非同页的参照年份。
    ranged = {
        _iso(m.groups()[:2])
        for m in re.finditer(
            r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*[（(]\s*\d{1,2}[-/]\d{1,2}\s*[~～至-]\s*\d{1,2}[-/]\d{1,2}",
            text,
        )
    }
    value = _unique(ranged)
    return (value, "统计期间") if value else ("", "")


def generated_stamp(text: str) -> str:
    match = re.search("生成于" + _SEP + _DAY + r"(?:[ T](\d{2}:\d{2}))?", text)
    if not match:
        return ""
    day = _iso(match.groups()[:3])
    return (day + " " + (match[4] or "")).strip() if day else ""
