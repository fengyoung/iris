"""Bounded, read-only knowledge snapshots from explicitly configured roots."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from fnmatch import fnmatch
from pathlib import Path

from iris.core.exceptions import IrisValueError
from iris.wiki._sensitive import is_sensitive_path, is_sensitive_title
from iris.wiki.searcher import WikiSearcher, parse_frontmatter


@dataclass
class KnowledgeResult:
    evidence: list[dict] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    mode: str = "current"
    snapshot_hash: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class _SnapshotSearcher(WikiSearcher):
    """Reuse WikiSearcher ranking without its unrestricted scanner or global cache."""

    def __init__(self, root: Path, rows: list[dict]):
        self._wiki_root = root
        self.rows = rows

    def _load_pages(self):
        return [(Path(row["path"]), row["title"], row["kind"], "snapshot", "", row["text"])
                for row in self.rows]


class KnowledgeAdapter:
    def __init__(self, source_roots=(), wiki_roots=(), *, max_documents=20,
                 max_chars=24000, max_file_bytes=2000000, max_scan_documents=1000):
        for name, value in (("max_documents", max_documents), ("max_chars", max_chars),
                            ("max_file_bytes", max_file_bytes), ("max_scan_documents", max_scan_documents)):
            if type(value) is not int or value <= 0:
                raise IrisValueError(f"{name} must be a positive integer")
        self.roots = [(Path(p).resolve(), kind) for kind, paths in
                      (("source", source_roots), ("wiki", wiki_roots)) for p in paths]
        self.max_documents = max_documents
        self.max_chars = max_chars
        self.max_file_bytes = max_file_bytes
        self.max_scan_documents = max_scan_documents

    @classmethod
    def from_bundle(cls, bundle, **kwargs):
        def resolve(value):
            path = Path(value)
            return path if path.is_absolute() else bundle.root / path

        sources = [resolve(v["path"]) for v in bundle.data_source.get("sources", {}).values()
                   if v.get("enabled", True) and v.get("path")]
        wiki = bundle.wiki or {}
        wikis = wiki.get("wiki_roots", [])
        if wiki.get("wiki_root"):
            wikis = [*wikis, wiki["wiki_root"]]
        return cls(sources, [resolve(p) for p in wikis], **kwargs)

    def _read(self, root: Path, path: Path, kind: str) -> dict | None:
        resolved = path.resolve()
        if not resolved.is_relative_to(root) or is_sensitive_path(str(path)) or is_sensitive_path(str(resolved)):
            return None
        if not resolved.is_file() or resolved.stat().st_size > self.max_file_bytes:
            return None
        # Bound the actual read too, even if a file grows after stat().
        with resolved.open("rb") as stream:
            raw = stream.read(self.max_file_bytes + 1)
        if len(raw) > self.max_file_bytes:
            return None
        text = raw.decode("utf-8")
        fields, body = parse_frontmatter(text)
        heading = next((line[2:].strip() for line in body.splitlines() if line.startswith("# ")), "")
        title = fields.get("title") or heading or path.stem
        if is_sensitive_title(title) or (heading and is_sensitive_title(heading)):
            return None
        return {"path": str(resolved), "root": str(root), "kind": kind, "title": title,
                "text": body, "snapshot_hash": hashlib.sha256(raw).hexdigest(),
                "date": fields.get("date", ""), "status": fields.get("status", "unknown")}

    @staticmethod
    def _matches(row: dict, patterns) -> bool:
        relative = Path(row["path"]).relative_to(row["root"]).as_posix()
        return any(fnmatch(row["path"], p) or fnmatch(relative, p) or row["title"] == p for p in patterns)

    def _candidates(self, query, include, exclude, result):
        candidates = []
        scanned = 0
        for root, kind in self.roots:
            if not root.is_dir():
                result.warnings.append(f"configured root missing: {root}")
                continue
            rows = []
            for path in sorted(root.rglob("*.md")):
                scanned += 1
                if scanned > self.max_scan_documents:
                    result.warnings.append("scan document budget exhausted; coverage incomplete")
                    break
                try:
                    row = self._read(root, path, kind)
                except (OSError, UnicodeError) as exc:
                    result.warnings.append(f"unreadable document: {path.name} ({type(exc).__name__})")
                    continue
                if row and not self._matches(row, exclude):
                    rows.append(row)
            hits = _SnapshotSearcher(root, rows).search(query, top_k=self.max_scan_documents)
            scores = {str((root / hit.relative_path).resolve()): hit.score for hit in hits}
            for row in rows:
                forced = self._matches(row, include)
                if forced or row["path"] in scores:
                    candidates.append((not forced, -scores.get(row["path"], 0), row))
        return sorted(candidates, key=lambda item: (item[0], item[1], item[2]["path"]))

    def retrieve(self, query: str, *, include=(), exclude=(), as_of: datetime | None = None) -> KnowledgeResult:
        result = KnowledgeResult(mode="retrospective" if as_of is not None else "current")
        if as_of is not None:
            result.warnings.append("retrospective mode: current snapshots cannot prove historical availability")
        result.warnings.append("freshness and factual conflicts require verification; source precedence is not assumed")
        candidates = self._candidates(query, include, exclude, result)
        chars = 0
        seen = set()
        for _, _, old in candidates:
            if old["path"] in seen:
                continue
            seen.add(old["path"])
            # Final assembly independently checks containment, identity, and complete snapshot hash.
            try:
                row = self._read(Path(old["root"]), Path(old["path"]), old["kind"])
            except (OSError, UnicodeError):
                row = None
            if not row or row["snapshot_hash"] != old["snapshot_hash"] or self._matches(row, exclude):
                result.warnings.append("candidate changed or became unavailable during evidence assembly")
                continue
            if len(result.evidence) >= self.max_documents or chars >= self.max_chars:
                result.warnings.append("evidence budget exhausted; coverage incomplete")
                break
            remaining = self.max_chars - chars
            if len(row["text"]) > remaining:
                row["text"] = row["text"][:remaining]
                row["truncated"] = True
                result.warnings.append("evidence text truncated by character budget")
            chars += len(row["text"])
            result.evidence.append(row)
        result.missing = [p for p in include if not any(self._matches(row, [p]) for row in result.evidence)]
        if not result.evidence:
            result.warnings.append("no eligible knowledge evidence found")
        titles: dict[str, set[str]] = {}
        for row in result.evidence:
            titles.setdefault(row["title"], set()).add(row["snapshot_hash"])
        result.conflicts = [f"potential conflict: {title} has different snapshots; verify both sources"
                            for title, hashes in titles.items() if len(hashes) > 1]
        result.snapshot_hash = hashlib.sha256(json.dumps(
            [(r["path"], r["snapshot_hash"]) for r in result.evidence], ensure_ascii=False
        ).encode()).hexdigest()
        return result
