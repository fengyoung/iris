"""看板匹配：问题 → 候选台账 + 命中理由 + 置信度。

独立于通用检索：台账页在通用 top-k 里可能排不进去，因此看板模式
由本模块直接对 registry 打分驱动。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

from iris.dashboards.models import DashboardRecord

METRIC_WEIGHT = 3
OBJECT_WEIGHT = 2
ALIAS_WEIGHT = 3  # 别名是用户主动声明的口语名，单独命中即应成立
NAME_WEIGHT = 2
TOKEN_WEIGHT = 1
DIMENSION_WEIGHT = 1

HIGH_SCORE = 5
MEDIUM_SCORE = 3

_NAME_SPLIT = re.compile(r"[·|—\-,，/\s]+")


@dataclass
class MatchHit:
    record: DashboardRecord
    score: int = 0
    reasons: list[str] = field(default_factory=list)
    #: 指标 / 别名 / 业务对象的实词命中数（名称分词不计入，防泛词凑分）
    evidence: int = 0

    @property
    def confidence(self) -> str:
        if self.score >= HIGH_SCORE:
            return "high"
        if self.score >= MEDIUM_SCORE:
            return "medium"
        return "low"


def _contains(text: str, needle: str) -> bool:
    return bool(needle) and needle.casefold() in text


def score_record(question: str, record: DashboardRecord) -> MatchHit:
    """按「指标 > 对象/别名 > 名称 > 分段词/维度」加权打分。"""
    haystack = (question or "").casefold()
    hit = MatchHit(record=record)
    if not haystack:
        return hit

    for metric in record.metrics:
        if _contains(haystack, metric):
            hit.score += METRIC_WEIGHT
            hit.evidence += 1
            hit.reasons.append(f"指标:{metric}")
    for alias in record.aliases:
        if _contains(haystack, alias):
            hit.score += ALIAS_WEIGHT
            hit.evidence += 1
            hit.reasons.append(f"别名:{alias}")
    for obj in record.business_objects:
        if _contains(haystack, obj):
            hit.score += OBJECT_WEIGHT
            hit.evidence += 1
            hit.reasons.append(f"对象:{obj}")
    if _contains(haystack, record.name):
        hit.score += NAME_WEIGHT
        hit.reasons.append("名称全匹配")
    for token in _NAME_SPLIT.split(record.name):
        if len(token) >= 2 and _contains(haystack, token):
            hit.score += TOKEN_WEIGHT
            hit.reasons.append(f"名称:{token}")
    for dim in record.dimensions:
        label = dim.split("-")[-1]
        if len(label) >= 2 and _contains(haystack, label):
            hit.score += DIMENSION_WEIGHT
            hit.reasons.append(f"维度:{dim}")
    return hit


def match(
    question: str,
    records: Iterable[DashboardRecord],
    *,
    limit: int = 3,
    min_score: int = MEDIUM_SCORE,
) -> list[MatchHit]:
    """返回按分数降序的候选，低于 ``min_score`` 的丢弃。"""
    hits = [score_record(question, record) for record in records]
    hits = [
        hit
        for hit in hits
        if hit.score >= min_score
        and hit.evidence > 0
        and hit.record.status != "dead"  # 已停用台账不得参与匹配
    ]
    hits.sort(key=lambda item: (-item.score, item.record.status != "active", item.record.name))
    return hits[:limit]


def is_primary(record: DashboardRecord, question: str) -> bool:
    """问题是否命中该看板声明的权威指标。"""
    haystack = (question or "").casefold()
    return any(_contains(haystack, metric) for metric in record.primary_metrics)
