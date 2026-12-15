"""看板台账的数据契约。

设计要点（与 `docs/dashboard-registry-design.md` §5 对应）：

- frontmatter **必须扁平**：`core.frontmatter.parse_frontmatter` 是逐行
  ``split(":")`` 的朴素解析器，遇到嵌套会把子键提升到顶层、污染命名空间。
- 列表由 :func:`dump_frontmatter` 写成 YAML 块序列（Obsidian 可正常解析），
  读取由本模块自带的 :func:`parse_frontmatter_block` 还原——**不引入 pyyaml**
  （未在 pyproject 声明，且仓库有 SBOM 门禁）。
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

class UnsupportedFrontmatter(ValueError):
    """遇到本解析器无法忠实回写的 frontmatter 形态（拒写，保留原件）。"""


REGISTRY_DIR_NAME = "10-看板台账"
REGISTRY_TYPE = "看板台账"
OVERVIEW_FILENAME = "_DASHBOARD_INDEX.md"

STATUS_DRAFT = "draft"
STATUS_ACTIVE = "active"
STATUS_STALE = "stale"
STATUS_DEAD = "dead"
STATUSES: tuple[str, ...] = (STATUS_DRAFT, STATUS_ACTIVE, STATUS_STALE, STATUS_DEAD)

PLATFORMS: tuple[str, ...] = (
    "miaoda",
    "feishu_base",
    "feishu_sheet",
    "feishu_wiki",
    "zloop",
    "other",
)
FREQUENCIES: tuple[str, ...] = ("daily", "weekly", "monthly", "ad_hoc")
KINDS: tuple[str, ...] = ("dashboard", "report")
ANALYSIS_TYPE_LABELS = {"routine": "常规看板", "thematic": "专题分析"}
ANALYSIS_TYPES = tuple(ANALYSIS_TYPE_LABELS)


def analysis_type_label(value: str) -> str:
    return ANALYSIS_TYPE_LABELS.get(value, "未分类")


def parse_analysis_type(value: str) -> str:
    for key, label in ANALYSIS_TYPE_LABELS.items():
        if value == label:
            return key
    return value

#: 正文必备小节（顺序即渲染顺序）
SECTIONS: tuple[str, ...] = ("这个看板能回答什么", "指标口径", "怎么看", "常见误读")

ALIAS_LINE_PREFIX = "> 别名："
#: 模板占位符——等同于「没写」，不能用来通过 active 校验
PLACEHOLDERS = frozenset({"TODO", "todo", "TBD", "待补", "待补全"})


def section_filled(text: str | None) -> bool:
    """小节是否真的有内容（占位符不算）。"""
    value = (text or "").strip()
    return bool(value) and value not in PLACEHOLDERS
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
_MAX_FILENAME = 50
_FILENAME_FORBIDDEN = set('/\\:*?"<>|')
_QUOTED_RE = re.compile(r'^"(.*)"$', re.DOTALL)
_INLINE_LIST_RE = re.compile(r"^\[(.*)\]$")


# ── frontmatter 读写 ────────────────────────────────────────


def _quote_if_needed(value: str) -> str:
    """需要时给标量加引号（含冒号、井号、首尾空格或 YAML 保留字时）。"""
    reserved = {
        "true", "false", "yes", "no", "on", "off", "null", "~", "",
    }
    needs = (
        value != value.strip()
        or value.lower() in reserved
        or any(ch in value for ch in ':#"')
        or value[0] in "-?!&*@`{["
        or re.fullmatch(r"[-+]?[0-9]+(\.[0-9]+)?", value) is not None
    )
    if not needs:
        return value
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def dump_frontmatter(fields: dict[str, Any]) -> str:
    """把扁平字段渲染成 YAML frontmatter 块（列表用块序列）。"""
    lines: list[str] = ["---"]
    for key, value in fields.items():
        if value is None:
            continue
        if isinstance(value, bool):
            lines.append(f"{key}: {'true' if value else 'false'}")
        elif isinstance(value, list):
            if not value:
                continue
            lines.append(f"{key}:")
            lines.extend(f"  - {_quote_if_needed(str(item))}" for item in value)
        else:
            text = str(value).strip()
            if not text:
                continue
            lines.append(f"{key}: {_quote_if_needed(text)}")
    lines.append("---")
    return "\n".join(lines) + "\n"


def _parse_scalar(raw: str) -> str:
    text = raw.strip()
    quoted = _QUOTED_RE.match(text)
    if quoted:
        return quoted.group(1).replace('\\"', '"').replace("\\\\", "\\")
    return text


def as_list(value: Any) -> list[str]:
    """把 frontmatter 值规整成字符串列表。

    ``list("单个别名")`` 会把字符串拆成单字——手写台账时极易踩到，
    因此标量一律视为单元素列表。
    """
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [str(value).strip()] if str(value).strip() else []


# 只把「真正的 YAML 锚点/别名/标签」判为不支持，避免误伤 **加粗**、&设备 这类正文
_YAML_ANCHOR_RE = re.compile(r"^(?:&[A-Za-z0-9_-]+|\*[A-Za-z0-9_-]+|!!)")
_NESTED_LINE = re.compile(r"^\s+\S")
_BLOCK_SCALAR = re.compile(r"^[^:]+:\s*[|>][-+]?\s*$")


def _assert_supported(block: str) -> None:
    """拒绝无法忠实回写的 YAML 形态，避免把用户原件改坏。"""
    seen: set[str] = set()
    for line in block.splitlines():
        if not line.strip():
            continue
        stripped = line.strip()
        if stripped.startswith("- "):
            continue
        if _NESTED_LINE.match(line):
            raise UnsupportedFrontmatter(f"不支持嵌套结构: {line!r}")
        if _BLOCK_SCALAR.match(line):
            raise UnsupportedFrontmatter(f"不支持块标量: {line!r}")
        if _YAML_ANCHOR_RE.match(stripped):
            raise UnsupportedFrontmatter(f"不支持锚点/标签: {line!r}")
        _, _, raw_value = line.partition(":")
        if _YAML_ANCHOR_RE.match(raw_value.strip()):
            raise UnsupportedFrontmatter(f"不支持锚点/标签: {line!r}")
        if stripped.count("[") != stripped.count("]"):
            raise UnsupportedFrontmatter(f"不支持跨行 flow list: {line!r}")
        key = line.partition(":")[0].strip()
        if key:
            if key in seen:
                raise UnsupportedFrontmatter(f"重复字段: {key}")
            seen.add(key)


def parse_frontmatter_block(text: str) -> tuple[dict[str, Any], str]:
    """解析本模块写出的扁平 frontmatter，返回 (字段, 正文)。

    支持：标量、带引号标量、YAML 块序列（``  - item``）、
    内联列表（``[a, b]``，便于兼容手写台账）。
    """
    normalized = text.replace("\r\n", "\n").lstrip("\ufeff")
    if not normalized.startswith("---"):
        return {}, normalized
    end = normalized.find("\n---", 3)
    if end < 0:
        return {}, normalized
    block = normalized[3:end].strip("\n")
    body = normalized[end + 4 :].lstrip("\n")
    _assert_supported(block)

    fields: dict[str, Any] = {}
    current_key: str | None = None
    for line in block.splitlines():
        if not line.strip():
            continue
        stripped = line.strip()
        if stripped.startswith("- ") and current_key is not None:
            bucket = fields.setdefault(current_key, [])
            if isinstance(bucket, list):
                bucket.append(_parse_scalar(stripped[2:]))
            continue
        if ":" not in line:
            continue
        key, _, raw_value = line.partition(":")
        key = key.strip()
        if not key:
            continue
        raw_value = raw_value.strip()
        if not raw_value:
            fields[key] = []
            current_key = key
            continue
        inline = _INLINE_LIST_RE.match(raw_value)
        if inline:
            parts = [p for p in inline.group(1).split(",") if p.strip()]
            fields[key] = [_parse_scalar(p) for p in parts]
        else:
            fields[key] = _parse_scalar(raw_value)
        current_key = key
    # 没有子项的空 key 还原成空字符串
    for key, value in list(fields.items()):
        if isinstance(value, list) and not value:
            fields[key] = ""
    return fields, body


# ── 正文小节 ────────────────────────────────────────────────


def parse_sections(body: str) -> tuple[dict[str, str], list[str], str]:
    """按 ``## 标题`` 拆分正文，返回 (小节名→内容, 别名列表, 首节前正文)。

    首个 ``##`` 之前的非 H1 正文会作为 preamble 返回，写回时原样保留——
    避免用户手写在顶部的内容在任意一次保存中被丢弃。
    """
    sections: dict[str, str] = {}
    aliases: list[str] = []
    preamble: list[str] = []
    current: str | None = None
    buffer: list[str] = []
    for line in body.replace("\r\n", "\n").splitlines():
        if line.startswith("## "):
            if current is not None:
                sections[current] = "\n".join(buffer).strip()
            current = line[3:].strip()
            buffer = []
            continue
        if line.startswith(ALIAS_LINE_PREFIX):
            raw = line[len(ALIAS_LINE_PREFIX) :].strip()
            aliases = [a.strip() for a in re.split(r"[、,，;；]", raw) if a.strip()]
            continue
        if current is None:
            if line.startswith("# "):
                continue  # H1 由 name 重建
            preamble.append(line)
            continue
        buffer.append(line)
    if current is not None:
        sections[current] = "\n".join(buffer).strip()
    return sections, aliases, "\n".join(preamble).strip()


def render_body(
    name: str,
    sections: dict[str, str],
    aliases: list[str],
    *,
    extra_sections: dict[str, str] | None = None,
    preamble: str = "",
) -> str:
    """渲染台账正文（H1 + 四节 + 额外小节 + 别名兜底行）。

    额外小节与 preamble 为用户手写内容，写回时原样保留。
    """
    parts: list[str] = [f"# {name}", ""]
    if preamble.strip():
        parts += [preamble.strip(), ""]
    for title in SECTIONS:
        parts.append(f"## {title}")
        content = (sections.get(title) or "").strip() or "TODO"
        parts.append(content)
        parts.append("")
    for title, content in (extra_sections or {}).items():
        if title in SECTIONS:
            continue
        parts.append(f"## {title}")
        parts.append((content or "").strip())
        parts.append("")
    if aliases:
        parts.append(ALIAS_LINE_PREFIX + "、".join(aliases))
        parts.append("")
    return "\n".join(parts).strip() + "\n"


# ── 命名与指纹 ──────────────────────────────────────────────


def make_id(platform: str, token: str) -> str:
    """生成 ``<platform>-<token>`` 形式的稳定 id。"""
    slug = re.sub(r"[^a-z0-9._-]+", "-", (token or "").strip().lower()).strip("-")
    return f"{platform or 'other'}-{slug or 'unknown'}"


def sanitize_filename(name: str) -> str:
    """把看板名规整为合法文件名（不含扩展名）。"""
    text = (name or "").strip()
    for sep in ("·", "／", "/"):
        text = text.replace(sep, "-")
    text = re.sub(r"[（）()【】\[\]]", "", text)
    text = "".join(ch for ch in text if ch not in _FILENAME_FORBIDDEN)
    text = re.sub(r"\s+", "-", text)
    text = re.sub(r"-{2,}", "-", text).strip("-._")
    return text[:_MAX_FILENAME] or "未命名看板"


#: 绝不写进台账的 URL 参数：口令、设备码、短期签名、会话令牌
SENSITIVE_QUERY_KEYS = frozenset({
    "password", "passwd", "pwd", "secret", "token", "access_token",
    "id_token", "api_key", "apikey", "session", "sessionid", "sid",
    "signature", "x-amz-signature", "x-amz-credential", "user_code",
    "usercode", "code", "auth", "authorization",
})


def url_problems(url: str) -> list[str]:
    """URL 校验：必须是干净可分享的 https 链接。"""
    from urllib.parse import parse_qsl, urlsplit

    problems: list[str] = []
    raw = (url or "").strip()
    if not raw:
        return ["url 不能为空"]
    if any(ord(ch) < 32 or ch.isspace() for ch in raw):
        problems.append("url 含空白或控制字符")
    try:
        parts = urlsplit(raw)
        _ = parts.port  # malformed ports must be rejected before any probe
    except ValueError:
        return ["url 格式非法"]
    if parts.scheme != "https":
        problems.append("url 必须是 https")
    if not parts.hostname:
        problems.append("url 缺少主机名")
    if parts.username or parts.password:
        problems.append("url 含内嵌凭据（user:pass@），禁止写入台账")
    keys = {key.lower() for key, _ in parse_qsl(parts.query, keep_blank_values=True)}
    fragment = parts.fragment.split("?", 1)[-1]
    keys.update(key.lower() for key, _ in parse_qsl(fragment, keep_blank_values=True))
    risky = sorted(keys & SENSITIVE_QUERY_KEYS)
    if risky:
        problems.append(
            "url 含口令/设备码/短期签名参数（" + "/".join(risky) + "），禁止写入台账"
        )
    return problems


def make_fingerprint(
    name: str, metrics: list[str], business_objects: list[str]
) -> str:
    """内容指纹：同一看板的不同分享链接据此判重。"""
    payload = json.dumps(
        {
            "name": (name or "").strip(),
            "metrics": sorted(m.strip() for m in metrics if m.strip()),
            "objects": sorted(o.strip() for o in business_objects if o.strip()),
        },
        ensure_ascii=False,
        sort_keys=True,
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:16]


def parse_metric_aliases(raw: Any) -> dict[str, str]:
    """Board-local map stored as a quoted JSON scalar in flat frontmatter."""
    try:
        mapping = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise UnsupportedFrontmatter("metric_aliases 必须是 JSON 对象") from exc
    if not isinstance(mapping, dict) or any(
        not isinstance(value, str) or not key.strip() or not value.strip()
        or key != key.strip() or value != value.strip() or any(ord(c) < 32 for c in key + value)
        for key, value in mapping.items()
    ):
        raise UnsupportedFrontmatter("metric_aliases 需要非空字符串到指标名的映射")
    return mapping


def normalize_url(url: str) -> str:
    """URL 归一化：去 fragment、去追踪参数、域名小写。"""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    try:
        parts = urlsplit((url or "").strip())
    except ValueError:
        return ""
    if not parts.scheme:
        return ""
    # Keep functional share ids, filters and fragment routes. Plain anchors are cosmetic.
    kept = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() != "spm"
        and (k.lower(), v.lower()) != ("from", "share")
    ]
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path, urlencode(kept),
         parts.fragment if any(c in parts.fragment for c in "/?=!") else "")
    )


# ── 记录模型 ────────────────────────────────────────────────


@dataclass
class DashboardRecord:
    """一个看板台账文件的内存表示。"""

    id: str
    name: str
    url: str
    platform: str = "other"
    platform_ref: str = ""
    kind: str = "dashboard"
    status: str = STATUS_DRAFT
    aliases: list[str] = field(default_factory=list)
    business_objects: list[str] = field(default_factory=list)
    business_domain: str = ""
    metrics: list[str] = field(default_factory=list)
    primary_metrics: list[str] = field(default_factory=list)
    dimensions: list[str] = field(default_factory=list)
    update_frequency: str = ""
    data_as_of: str = ""
    owner: str = ""
    audience: str = ""
    access_adapter: str = "manual"
    access_credential_ref: str = ""
    access_readable: str = ""
    review_needed: list[str] = field(default_factory=list)
    sensitivity: str = "internal"
    last_verified: str = ""
    updated_at: str = ""
    url_history: list[str] = field(default_factory=list)
    fingerprint: str = ""
    sections: dict[str, str] = field(default_factory=dict)
    #: 用户手写但本模块不认识的 frontmatter 字段（保存时原样写回）
    extra_fields: dict[str, Any] = field(default_factory=dict)
    #: 四节之外的正文小节（保存时原样写回）
    extra_sections: dict[str, str] = field(default_factory=dict)
    #: 首个 ``##`` 之前的正文
    preamble: str = ""
    analysis_type: str = ""
    metric_aliases: dict[str, str] = field(default_factory=dict)

    # ── 序列化 ──────────────────────────────────────────────

    def to_fields(self) -> dict[str, Any]:
        fields: dict[str, Any] = {
            "type": REGISTRY_TYPE,
            "id": self.id,
            "name": self.name,
            "url": self.url,
            "url_history": self.url_history,
            "fingerprint": self.fingerprint,
            "platform": self.platform,
            "platform_ref": self.platform_ref,
            "kind": self.kind,
            "analysis_type": self.analysis_type,
            "aliases": self.aliases,
            "business_objects": self.business_objects,
            "business_domain": self.business_domain,
            "metrics": self.metrics,
            "metric_aliases": json.dumps(self.metric_aliases, ensure_ascii=False) if self.metric_aliases else "",
            "primary_metrics": self.primary_metrics,
            "dimensions": self.dimensions,
            "update_frequency": self.update_frequency,
            "data_as_of": self.data_as_of,
            "owner": self.owner,
            "audience": self.audience,
            "status": self.status,
            "access_adapter": self.access_adapter,
            "access_credential_ref": self.access_credential_ref,
            "access_readable": self.access_readable,
            "review_needed": self.review_needed,
            "sensitivity": self.sensitivity,
            "last_verified": self.last_verified,
            "updated_at": self.updated_at,
        }
        # 未知字段原样保留；与已知字段同名时以已知字段为准
        for key, value in self.extra_fields.items():
            fields.setdefault(key, value)
        return fields

    def render(self, *, updated_at: str | None = None) -> str:
        self.updated_at = updated_at or datetime.now(tz=timezone.utc).strftime(
            "%Y-%m-%d %H:%M UTC"
        )
        return dump_frontmatter(self.to_fields()) + "\n" + render_body(
            self.name,
            self.sections,
            self.aliases,
            extra_sections=self.extra_sections,
            preamble=self.preamble,
        )

    @classmethod
    def from_text(cls, text: str) -> "DashboardRecord":
        fields, body = parse_frontmatter_block(text)
        all_sections, aliases, preamble = parse_sections(body)
        sections = {k: v for k, v in all_sections.items() if k in SECTIONS}
        extra_sections = {k: v for k, v in all_sections.items() if k not in SECTIONS}
        known = set(cls.__dataclass_fields__) - {
            "extra_fields", "extra_sections", "preamble", "sections", "type",
        }
        extra_fields = {k: v for k, v in fields.items() if k not in known}
        return cls(
            id=str(fields.get("id") or ""),
            name=str(fields.get("name") or ""),
            url=str(fields.get("url") or ""),
            platform=str(fields.get("platform") or "other"),
            platform_ref=str(fields.get("platform_ref") or ""),
            kind=str(fields.get("kind") or "dashboard"),
            analysis_type=str(fields.get("analysis_type") or ""),
            status=str(fields.get("status") or STATUS_DRAFT),
            aliases=as_list(fields.get("aliases") or aliases),
            business_objects=as_list(fields.get("business_objects")),
            business_domain=str(fields.get("business_domain") or ""),
            metrics=as_list(fields.get("metrics")),
            metric_aliases=parse_metric_aliases(fields.get("metric_aliases") or "{}"),
            primary_metrics=as_list(fields.get("primary_metrics")),
            dimensions=as_list(fields.get("dimensions")),
            update_frequency=str(fields.get("update_frequency") or ""),
            data_as_of=str(fields.get("data_as_of") or ""),
            owner=str(fields.get("owner") or ""),
            audience=str(fields.get("audience") or ""),
            access_adapter=str(fields.get("access_adapter") or "manual"),
            access_credential_ref=str(fields.get("access_credential_ref") or ""),
            access_readable=str(fields.get("access_readable") or ""),
            review_needed=as_list(fields.get("review_needed")),
            sensitivity=str(fields.get("sensitivity") or "internal"),
            last_verified=str(fields.get("last_verified") or ""),
            updated_at=str(fields.get("updated_at") or ""),
            url_history=as_list(fields.get("url_history")),
            fingerprint=str(fields.get("fingerprint") or ""),
            sections=sections,
            extra_fields=extra_fields,
            extra_sections=extra_sections,
            preamble=preamble,
        )

    # ── 校验与评分 ──────────────────────────────────────────

    def validate(self) -> list[str]:
        """返回问题列表；空列表表示通过。"""
        problems: list[str] = []
        if not self.id or not _ID_RE.match(self.id):
            problems.append(f"id 不合法: {self.id!r}")
        if not self.name.strip():
            problems.append("name 不能为空")
        problems.extend(url_problems(self.url))
        for url in self.url_history:
            problems.extend(f"url_history: {problem}" for problem in url_problems(url))
        if self.update_frequency and self.update_frequency not in FREQUENCIES:
            problems.append(
                f"update_frequency 非法: {self.update_frequency!r}"
                f"（可选 {'/'.join(FREQUENCIES)}）"
            )
        known = {m.casefold(): m for m in self.metrics}
        aliases: dict[str, str] = dict(known)
        for alias, metric in self.metric_aliases.items():
            if metric not in self.metrics or (alias.casefold() in aliases and aliases[alias.casefold()] != metric):
                problems.append("metric_aliases 目标必须是板内指标且别名不能冲突")
                break
            aliases[alias.casefold()] = metric
        stray = [m for m in self.primary_metrics if m not in self.metrics]
        if stray:
            problems.append(f"primary_metrics 必须是 metrics 子集，多出: {stray}")
        if self.platform not in PLATFORMS:
            problems.append(f"platform 非法: {self.platform!r}")
        if self.analysis_type and self.analysis_type not in ANALYSIS_TYPES:
            problems.append("analysis_type 只能是 routine 或 thematic")
        if self.kind not in KINDS:
            problems.append(f"kind 非法: {self.kind!r}")
        if self.status not in STATUSES:
            problems.append(f"status 非法: {self.status!r}")
        if self.status == STATUS_ACTIVE:
            problems.extend(self._active_gaps())
        return problems

    def active_problems(self) -> list[str]:
        """升为 active 还缺什么（与当前 status 无关，供自动激活前判定）。"""
        return self._active_gaps()

    def _active_gaps(self) -> list[str]:
        gaps: list[str] = []
        if not self.business_objects:
            gaps.append("active 需要 business_objects")
        if not self.metrics:
            gaps.append("active 需要至少 1 个指标")
        for title in SECTIONS:
            if not section_filled(self.sections.get(title)):
                gaps.append(f"active 需要小节「{title}」（占位符不算填写）")
        return gaps

    def completeness(self) -> int:
        """完整度 0-100：必填 30 + 指标口径 25 + 小节 25 + 别名与误读 20。"""
        score = 0
        basics = ("id", "name", "url", "platform", "kind")
        filled = sum(1 for key in basics if str(getattr(self, key) or "").strip())
        score += int(30 * filled / len(basics))
        if self.business_objects:
            score += 5
        if self.metrics:
            score += 5
        if self._has_caliber():
            score += 15
        filled_sections = sum(1 for t in SECTIONS if section_filled(self.sections.get(t)))
        score += int(25 * filled_sections / len(SECTIONS))
        if self.aliases:
            score += 10
        if section_filled(self.sections.get("常见误读")):
            score += 10
        return min(score, 100)

    def _has_caliber(self) -> bool:
        return section_filled(self.sections.get("指标口径"))

    def needs_review(self) -> bool:
        return bool(self.review_needed)
