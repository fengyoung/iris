"""隔离边界回归测试：台账不进同步 / 通用索引 / Wiki / 导出。

全部使用 tmp 目录与内存对象，不触碰真实 SOURCE，不发起网络请求。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

from iris.ingest.scope import (
    is_generated_relpath,
    is_knowledge_chunk_id,
    is_knowledge_path,
    is_ledger_path,
    normalize,
)


# ── scope：fail-closed 与绕过写法 ──────────────────────────────


@pytest.mark.unit
def test_scope_normalizes_and_fails_closed() -> None:
    for variant in (
        "10-看板台账/a.md",
        "./10-看板台账/sub/b.md",
        "10-看板台账\\windows\\c.md",
        "/10-看板台账/d.md",
        "10-看板台账",
    ):
        assert is_ledger_path(variant) is True, variant
        assert is_knowledge_path(variant) is False, variant

    # 空路径无法判定 -> fail closed
    assert is_knowledge_path("") is False
    assert is_knowledge_path(None) is False  # type: ignore[arg-type]

    assert is_knowledge_path("05-会议纪要/202611/x.md") is True
    assert is_generated_relpath("_INDEX.md") is True
    assert is_generated_relpath("10-看板台账/_DASHBOARD_INDEX.md") is True
    assert is_knowledge_path("_INDEX.md") is False
    assert normalize("10-看板台账\\a.md") == "10-看板台账/a.md"

    assert is_knowledge_chunk_id("05-会议纪要/x.md::3") is True
    assert is_knowledge_chunk_id("10-看板台账/x.md::0") is False


# ── 扫描：台账目录整体不进入文档集 ────────────────────────────


@pytest.mark.integration
def test_scanner_skips_ledger_and_generated(tmp_path: Path) -> None:
    from iris.ingest.scanner import MarkdownScanner

    source = tmp_path / "SOURCE"
    (source / "05-会议纪要").mkdir(parents=True)
    (source / "10-看板台账" / "sub").mkdir(parents=True)
    (source / "05-会议纪要" / "ok.md").write_text("# 正常文档\n", encoding="utf-8")
    (source / "10-看板台账" / "ledger.md").write_text("# 台账\n", encoding="utf-8")
    (source / "10-看板台账" / "sub" / "deep.md").write_text("# 子目录\n", encoding="utf-8")
    (source / "10-看板台账" / "_DASHBOARD_INDEX.md").write_text("# 索引\n", encoding="utf-8")
    (source / "_INDEX.md").write_text("# 根索引\n", encoding="utf-8")

    scanner = object.__new__(MarkdownScanner)
    records = scanner._scan_source(
        source_name="src",
        source_root=source,
        include_patterns=["**/*.md"],
        exclude_patterns=[],
        max_file_size_mb=10,
        extract_hash=False,
    )
    paths = {record.relative_path for record in records}
    assert paths == {"05-会议纪要/ok.md"}


# ── chunk 存量：旧摘要里的台账 chunk 必须被丢弃 ───────────────


def _chunk_entry(rel: str, idx: int) -> dict:
    return {
        "chunk_id": f"{rel}::{idx}",
        "source_name": "src",
        "document_path": f"/SOURCE/{rel}",
        "relative_path": rel,
        "document_hash": "h",
        "title": "t",
        "section_path": [],
        "level": 1,
        "segment_index": idx,
        "content": "c",
        "content_preview": "c",
        "line_start": 1,
        "line_end": 2,
        "word_count": 1,
        "token_count": 1,
        "chunk_type": "section",
        "segment_count": 1,
        "structural_tags": [],
        "extracted_fields": {},
        "token_freq": {},
    }


@pytest.mark.integration
def test_previous_chunks_and_iterator_drop_ledger(tmp_path: Path) -> None:
    from iris.ingest.chunker import MarkdownChunker, iter_chunk_items

    metadata = tmp_path / "metadata"
    metadata.mkdir()
    payload = {
        "chunks": [
            _chunk_entry("10-看板台账/old.md", 0),
            _chunk_entry("10-看板台账/_DASHBOARD_INDEX.md", 0),
            _chunk_entry("05-会议纪要/keep.md", 0),
        ]
    }
    (metadata / "src_chunk_summary.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )

    chunker = object.__new__(MarkdownChunker)
    chunker._metadata_dir = metadata
    chunker._source_name = "src"
    grouped = chunker._load_previous_chunks_for_source("src")
    assert set(grouped) == {"05-会议纪要/keep.md"}

    items = list(iter_chunk_items(metadata, {"src": {"enabled": True}}))
    assert [item["relative_path"] for item in items] == ["05-会议纪要/keep.md"]


# ── 检索端：残留的旧向量在查询时被过滤 ────────────────────────


@pytest.mark.integration
def test_vector_search_drops_stale_ledger_vectors(tmp_path: Path) -> None:
    from iris.retrieval.vector_index import VectorIndex

    index = VectorIndex(tmp_path / "idx")
    index._data = {
        "10-看板台账/old.md::0": {"vector": [1.0, 0.0]},
        "05-会议纪要/keep.md::0": {"vector": [0.0, 1.0]},
    }
    index._matrix_ids = list(index._data)
    index._matrix_cache = np.array([[1.0, 0.0], [0.0, 1.0]], dtype=np.float32)
    index._valid_mask = np.array([True, True])

    results = index.search([1.0, 0.0], top_k=5)
    assert [cid for cid, _ in results] == ["05-会议纪要/keep.md::0"]


# ── 同步配置：与台账目录有包含关系即拒绝 ──────────────────────


@pytest.mark.integration
@pytest.mark.parametrize(
    "allowlist",
    [
        ["10-看板台账"],
        ["10-看板台账/2026"],
        ["./10-看板台账"],
    ],
)
def test_sync_config_rejects_ledger_allowlist(tmp_path: Path, allowlist: list[str]) -> None:
    from iris.config.loader import ConfigError
    from iris.source_sync.config import load_sync_config

    config_dir = tmp_path / "config"
    config_dir.mkdir()
    (config_dir / "source_sync.json").write_text(
        json.dumps(
            {
                "enabled": False,
                "space_id": "YOUR_FEISHU_WIKI_SPACE_ID",
                "allowlist": allowlist,
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError):
        load_sync_config(tmp_path)


@pytest.mark.integration
def test_sync_storage_excludes_and_refuses_ledger_paths(tmp_path: Path) -> None:
    from iris.core.exceptions import IrisValueError
    from iris.source_sync.storage import beneath, excluded

    assert excluded("10-看板台账/a.md") is True
    assert excluded("10-看板台账/_DASHBOARD_INDEX.md") is True
    assert excluded("10-看板台账/sub/a.md") is True
    assert excluded("05-会议纪要/a.md") is False
    with pytest.raises(IrisValueError):
        beneath(tmp_path, "10-看板台账/a.md")


# ── 导出防线：来源感知优先，金额只提示 ─────────────────────────


@pytest.mark.unit
def test_export_guard_blocks_by_source_and_ledger_markers() -> None:
    from iris.dashboards.guard import (
        DashboardExportBlocked,
        blocking_reasons,
        ensure_exportable,
        scan_export_risk,
    )

    # 1) 来源命中 -> 拦截（与内容措辞无关），且报错不回显路径
    risks = scan_export_risk("这是一份普通报告", sources=["10-看板台账/x.md"])
    reasons = blocking_reasons(risks)
    assert reasons
    assert "x.md" not in reasons[0] and "10-看板台账" not in reasons[0]

    # 2) 台账专属标记 -> 拦截
    assert blocking_reasons(scan_export_risk("type: 看板台账\n"))
    assert blocking_reasons(scan_export_risk("见 https://x.example.test/app/app1"))

    with pytest.raises(DashboardExportBlocked):
        ensure_exportable("普通内容", sources=["10-看板台账/x.md"])
    assert ensure_exportable("普通内容", sources=["10-看板台账/x.md"], force=True)

    # 3) 普通金额 / 一般内网链接 -> 只提示，不拦截
    risks = scan_export_risk("2026 年贡献利润 1,200 万元，见 https://example.test/doc/1")
    assert blocking_reasons(risks) == []
    assert risks  # 仍返回提示
    assert scan_export_risk("无关文本") == []


# ── 飞书上传：台账目录来源一律拒绝 ────────────────────────────


@pytest.mark.integration
def test_upload_script_refuses_ledger_source(tmp_path: Path, monkeypatch) -> None:
    script = Path(__file__).resolve().parents[1] / "scripts" / "upload_to_feishu.py"
    spec = importlib.util.spec_from_file_location("upload_to_feishu_probe", script)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    source = tmp_path / "SOURCE"
    (source / "10-看板台账").mkdir(parents=True)
    ledger = source / "10-看板台账" / "x.md"
    ledger.write_text("# 台账\n", encoding="utf-8")
    monkeypatch.setenv("IRIS_WORK_DOCS_DIR", str(source))

    with pytest.raises(SystemExit) as excinfo:
        module.assert_upload_allowed(str(ledger), "# 台账\n")
    assert excinfo.value.code == 2

    normal = source / "05-会议纪要" / "ok.md"
    normal.parent.mkdir(parents=True)
    normal.write_text("# 正常\n", encoding="utf-8")
    module.assert_upload_allowed(str(normal), "# 正常\n")  # 不抛异常


@pytest.mark.unit
def test_chunk_filter_passes_legacy_records_without_path() -> None:
    from iris.ingest.scope import filter_chunk_items

    items = [
        {"chunk_id": "c1"},                                   # 无路径：放行（非泄漏面）
        {"chunk_id": "c2", "relative_path": ""},              # 空路径：fail closed
        {"chunk_id": "c3", "relative_path": "10-看板台账/x.md"},  # 台账：丢弃
        {"chunk_id": "c4", "relative_path": "05-会议纪要/y.md"},
    ]
    assert [item["chunk_id"] for item in filter_chunk_items(items)] == ["c1", "c4"]


# ── 合成场景：absolute / symlink / Unicode 绕过 ────────────────


@pytest.mark.unit
def test_scope_catches_absolute_and_unicode_disguises() -> None:
    for disguise in (
        "/Users/x/SOURCE/10-看板台账/a.md",
        "SOURCE/10-看板台账/a.md",
        "１０-看板台账/a.md",           # 全角数字（NFKC）
        "10-\u200b看板台账/a.md",       # 零宽空格
        "x/../10-看板台账/a.md",        # 路径回退
        "10-看板台账/./sub/a.md",
    ):
        assert is_ledger_path(disguise) is True, disguise
        assert is_knowledge_path(disguise) is False, disguise


@pytest.mark.integration
def test_symlink_alias_is_detected_and_skipped(tmp_path: Path) -> None:
    from iris.ingest.scanner import MarkdownScanner
    from iris.ingest.scope import is_ledger_location

    source = tmp_path / "SOURCE"
    (source / "10-看板台账").mkdir(parents=True)
    (source / "10-看板台账" / "real.md").write_text("# 台账\n", encoding="utf-8")
    (source / "05-会议纪要").mkdir(parents=True)
    (source / "05-会议纪要" / "ok.md").write_text("# 正常\n", encoding="utf-8")
    alias = source / "alias"
    alias.symlink_to(source / "10-看板台账", target_is_directory=True)

    # symlink 别名解析后指回台账
    assert is_ledger_location(alias / "real.md", [source]) is True
    assert is_ledger_location(source / "05-会议纪要" / "ok.md", [source]) is False

    scanner = object.__new__(MarkdownScanner)
    records = scanner._scan_source(
        source_name="src",
        source_root=source,
        include_patterns=["**/*.md"],
        exclude_patterns=[],
        max_file_size_mb=10,
        extract_hash=False,
    )
    assert {r.relative_path for r in records} == {"05-会议纪要/ok.md"}


@pytest.mark.unit
def test_home_inventory_publishable_hides_ledger() -> None:
    from iris.source_sync.home_inventory import publishable

    assert publishable("10-看板台账") is False
    assert publishable("10-看板台账/2026") is False
    assert publishable("10-看板台账/_DASHBOARD_INDEX.md") is False
    assert publishable("08-参考资料") is True
    assert publishable("") is False  # fail closed
