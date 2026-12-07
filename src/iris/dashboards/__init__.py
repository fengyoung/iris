"""看板台账：把散落的看板 / 报表链接沉淀为可检索、可引用的结构化台账。"""

from __future__ import annotations

from iris.dashboards.models import (
    OVERVIEW_FILENAME,
    REGISTRY_DIR_NAME,
    REGISTRY_TYPE,
    STATUS_ACTIVE,
    STATUS_DEAD,
    STATUS_DRAFT,
    STATUS_STALE,
    DashboardRecord,
    make_fingerprint,
    make_id,
    normalize_url,
    sanitize_filename,
)

__all__ = [
    "OVERVIEW_FILENAME",
    "REGISTRY_DIR_NAME",
    "REGISTRY_TYPE",
    "STATUS_ACTIVE",
    "STATUS_DEAD",
    "STATUS_DRAFT",
    "STATUS_STALE",
    "DashboardRecord",
    "make_fingerprint",
    "make_id",
    "normalize_url",
    "sanitize_filename",
]
