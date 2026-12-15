"""Conservative, deterministic layout signal for a weekly report BODY (not its wrapper).

No heading or sentence is synthesized. This is a readability heuristic, not a
claim about reporting period, content completeness or factual correctness.
"""

from __future__ import annotations

import re
from typing import TypedDict


class StructureCheck(TypedDict):
    status: str
    reason: str
    long_paragraphs: int
    max_paragraph_chars: int


_MARK = re.compile(
    r"^(?:#{1,6}\s+|[-*+]\s+|\d+[.)、]\s*|[一二三四五六七八九十]+[、．]|[（(][一二三四五六七八九十\d]+[)）]|\|)"
)
_LABEL = re.compile(r"本周工作总结|本周进展|下周计划|下周重点|问题与风险|风险与阻塞")
_TOKEN = re.compile(r"〔WR(?:图x*|附件)-\d+〕|!\[\[Pic/[^\]\n]+\]\]")


def _layout_units(text: str) -> tuple[list[str], int, bool]:
    units: list[str] = []
    prose: list[str] = []
    markers = 0
    pseudo = False

    def flush() -> None:
        if prose:
            units.append("".join(prose))
            prose.clear()

    for raw in _TOKEN.sub("", text).splitlines():
        line = raw.strip()
        if not line or line.startswith("> 图片说明："):
            flush()
            continue
        size = len(re.sub(r"\s", "", line))
        # A 'heading' followed inline by the report is not a standalone heading.
        if size >= 120 and (_LABEL.search(line[:25]) or len(_LABEL.findall(line)) >= 2):
            pseudo = True
        if _MARK.match(line) or (
            size <= 40
            and (line.endswith(("：", ":")) or _LABEL.fullmatch(line.strip("* ：:")))
        ):
            flush()
            markers += 1
            units.append(line)
        else:
            prose.append(line)
        if raw.endswith("  "):  # explicit Markdown line break, not an arbitrary wrap
            flush()
    flush()
    return units, markers, pseudo


def _context_lengths(units: list[str]) -> list[int]:
    """Use longest visible cell for tables; link destinations do not occupy prose."""
    table = False
    sizes = []
    for i, unit in enumerate(units):
        row = unit.startswith("|") and unit.endswith("|")
        if not row:
            table = False
        elif i + 1 < len(units) and re.fullmatch(
            r"\|(?:\s*:?-+:?\s*\|)+", units[i + 1]
        ):
            table = True
        parts = re.split(r"(?<!\\)\|", unit) if table else [unit]
        sizes.append(
            max(
                len(re.sub(r"\s", "", re.sub(r"https?://[^\s|]+", "URL", part)))
                for part in parts
            )
        )
    return sizes


def check_structure(text: str) -> StructureCheck:
    """Return status/reason/long_paragraphs/max_paragraph_chars for visible prose.

    Long = >=400 non-whitespace chars per logical prose block; soft wraps alone
    don't split a block. Pseudo sections in lines of >=120 chars also flag review.
    A compact standalone note needs no artificial template or AI restructuring.
    """
    units, markers, pseudo = _layout_units(text)
    sizes = _context_lengths(units)
    longest = max(sizes, default=0)
    listed = [
        i
        for i, unit in enumerate(units)
        if re.match(r"^(?:[-*+]\s+|\d+[.)、]\s*)", unit)
    ]
    count = sum(s >= 400 for s in sizes)
    needs_split = bool(count)
    if (
        count == 1
        and longest < 600
        and len(listed) >= 4
        and any(sizes[i] == longest for i in listed)
    ):
        needs_split = False  # one slightly longer item within an established list
    if not sizes:
        status, reason = "empty", "无文本正文（图片及其说明不计入）"
    elif needs_split or pseudo:
        status, reason = (
            "needs_structure",
            "存在超长正文块" if count else "章节名与长正文挤在同一行",
        )
    elif markers or len(sizes) > 1:
        status, reason = "structured", "已有独立段落、标题、列表或表格"
    else:
        status, reason = "short", "单段短文，无足够证据要求拆分"
    return StructureCheck(
        status=status, reason=reason, long_paragraphs=count, max_paragraph_chars=longest
    )
