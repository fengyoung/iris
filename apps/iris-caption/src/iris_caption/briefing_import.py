"""Create bounded, identifiable text snapshots without sharing document links with AI."""

from datetime import datetime
from uuid import uuid4

from .briefing import MaterialExcerpt


def text_snapshot(title, text):
    body = text.strip()
    if not body:
        raise ValueError("未取得可读正文；图片和表格不会被自动解读。")
    selected = body[:12000]
    stamp = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")
    prefix = uuid4().hex
    # Raw-content API has no reliable page or heading metadata: identify real
    # line ranges (not inferred sections), preserving the actual excerpt.
    parts = []
    start = 0
    while start < len(selected):
        end = min(len(selected), start + 2000)
        if end < len(selected):
            split = selected.rfind("\n", start + 1000, end)
            if split >= 0:
                end = split + 1
        chunk = selected[start:end].strip()
        if chunk:
            first = 1 + selected.count("\n", 0, start)
            last = first + selected[start:end].rstrip("\n").count("\n")
            parts.append(
                MaterialExcerpt(
                    f"{prefix}-{len(parts) + 1}",
                    (title or "未命名资料")[:200],
                    chunk,
                    section=f"正文第 {first}–{last} 行 · 片段 {len(parts) + 1}",
                )
            )
        start = end
    return (
        parts,
        f"读取于 {stamp}；已选入 {len(selected)}/{len(body)} 字，{len(parts)} 个片段。仅包含可读文字。",
    )
