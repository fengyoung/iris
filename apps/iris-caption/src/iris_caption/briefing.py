from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from difflib import SequenceMatcher
from threading import RLock
from time import monotonic
from uuid import uuid4
import re

from .briefing_service import BriefingService as BriefingService


class BriefingError(ValueError):
    """Safe, user-displayable briefing error; never includes transcript or secrets."""


class BriefingMode(str, Enum):
    PLAIN = "plain"
    LISTEN = "listen"
    PRESENT = "present"


class BatchKind(str, Enum):
    LIVE = "live"
    MATERIAL = "material"


@dataclass(frozen=True)
class MaterialExcerpt:
    id: str
    title: str
    text: str
    page: int | None = None
    section: str = ""

    def __post_init__(self):
        if (
            not isinstance(self.id, str)
            or not self.id
            or len(self.id) > 128
            or not isinstance(self.title, str)
            or len(self.title) > 200
        ):
            raise BriefingError("invalid_material_reference")
        if self.page is not None and (type(self.page) is not int or self.page < 1):
            raise BriefingError("invalid_material_location")
        if not isinstance(self.text, str) or not self.text.strip():
            raise BriefingError("empty_material_excerpt")


@dataclass(frozen=True)
class Evidence:
    source: str
    id: str
    text: str
    start_ms: int | None = None
    end_ms: int | None = None
    page: int | None = None
    title: str = ""
    section: str = ""


@dataclass
class BriefQuestion:
    id: str
    text: str
    why: str
    kind: str
    evidence: list[Evidence]
    status: str = "suggested"
    pinned: bool = False
    asked: bool = False
    ignored: bool = False
    answer_status: str = "waiting"
    answer_evidence: list[Evidence] = field(default_factory=list)
    _fingerprint: str = ""
    _batch_key: str = ""
    _manual: bool = False


@dataclass(frozen=True)
class MaterialFact:
    text: str
    evidence: list[Evidence]


@dataclass(frozen=True)
class MaterialBrief:
    claims: tuple[MaterialFact, ...]
    decision_targets: tuple[MaterialFact, ...]
    open_questions: tuple[MaterialFact, ...]
    limitations: tuple[str, ...]


def validate_material_brief(result: object, materials: dict[str, MaterialExcerpt]) -> MaterialBrief:
    if not isinstance(result, dict) or result.get("schema") != 1:
        raise BriefingError("invalid_material_result")

    def facts(key):
        raw_items = result.get(key, [])
        if not isinstance(raw_items, list):
            return ()
        accepted = []
        for raw in raw_items[:12]:
            if not isinstance(raw, dict):
                continue
            text = _compact(raw.get("text", ""), 400)
            refs = raw.get("evidence", [])
            if not text or not isinstance(refs, list):
                continue
            citations = []
            for ref in refs[:3]:
                if isinstance(ref, dict) and ref.get("source") == "material":
                    mid = ref.get("id")
                    material = materials.get(mid) if isinstance(mid, str) else None
                    if material:
                        citations.append(
                            Evidence(
                                "material",
                                material.id,
                                material.text,
                                page=material.page,
                                title=material.title,
                                section=material.section,
                            )
                        )
            if citations:
                accepted.append(MaterialFact(text, citations))
        return tuple(accepted)

    limits = result.get("limitations", [])
    if not isinstance(limits, list):
        limits = []
    return MaterialBrief(
        facts("claims"),
        facts("decision_targets"),
        facts("open_questions"),
        tuple(_compact(x, 200) for x in limits[:8] if isinstance(x, str)),
    )


@dataclass(frozen=True)
class BriefingBatch:
    id: str
    session_id: str
    epoch: int
    kind: BatchKind
    payload: dict
    transcript_ids: tuple[str, ...] = ()


_ALLOWED_KINDS = {
    "evidence_gap",
    "unverified_metric",
    "decision_tradeoff",
    "unresolved_disagreement",
    "missing_condition",
}
_ALLOWED_ANSWER = {"waiting", "possible", "partial", "open", "clear"}
_MAX_TEXT = 4000
_MAX_MATERIALS = 12
_MAX_TRANSCRIPT_SEGMENTS = 80
_MAX_EVIDENCE = 5
_MAX_BATCH_CHARS = 22000
_MAX_MATERIAL_CHARS = 16000
_MAX_MATERIAL_FILE_BYTES = 12 * 1024 * 1024
_REQUEST_TIMEOUT = 40.0


def _compact(text: str, limit: int) -> str:
    if not isinstance(text, str):
        return ""
    return " ".join(text.split())[:limit]


def _key(text: str) -> str:
    return re.sub(r"\W+", "", text.casefold())[:500]


def _evidence_from_ref(
    ref: dict, transcript: dict[str, dict], materials: dict[str, MaterialExcerpt]
) -> Evidence | None:
    if not isinstance(ref, dict):
        return None
    if ref.get("source") == "transcript":
        sid = ref.get("id")
        item = transcript.get(sid) if isinstance(sid, str) else None
        if item is None:
            return None
        return Evidence("transcript", sid, item["text"], item["start_ms"], item["end_ms"])
    if ref.get("source") == "material":
        mid = ref.get("id")
        item = materials.get(mid) if isinstance(mid, str) else None
        if item is None:
            return None
        return Evidence("material", mid, item.text, page=item.page, title=item.title, section=item.section)
    return None


def validate_questions(
    result: object, transcript: dict[str, dict], materials: dict[str, MaterialExcerpt]
) -> list[BriefQuestion]:
    """Treat model output as untrusted; all IDs, times and excerpts come from local registries."""
    if (
        not isinstance(result, dict)
        or result.get("schema") != 1
        or not isinstance(result.get("questions"), list)
    ):
        raise BriefingError("invalid_result")
    output, seen = [], set()
    for raw in result["questions"][:16]:
        if not isinstance(raw, dict):
            continue
        text = _compact(raw.get("text", ""), 240)
        why = _compact(raw.get("why", ""), 360)
        kind = raw.get("kind")
        if (
            len(text) < 8
            or len(text) > 240
            or len(why) < 8
            or not isinstance(kind, str)
            or kind not in _ALLOWED_KINDS
        ):
            continue
        refs = raw.get("evidence")
        if not isinstance(refs, list):
            continue
        evidence, ref_ids = [], set()
        for ref in refs[:_MAX_EVIDENCE]:
            item = _evidence_from_ref(ref, transcript, materials)
            if item:
                fingerprint = (item.source, item.id)
                if fingerprint not in ref_ids:
                    evidence.append(item)
                    ref_ids.add(fingerprint)
        if not any(e.source == "transcript" for e in evidence):
            continue
        if not any(e.source == "material" for e in evidence):
            # Material references are optional only when not included in the prompt.
            if raw.get("material_comparison") is True:
                continue
        fingerprint = _key(text)
        if not fingerprint or fingerprint in seen:
            continue
        seen.add(fingerprint)
        key = raw.get("key")
        output.append(
            BriefQuestion(
                uuid4().hex,
                text,
                why,
                kind,
                evidence,
                _fingerprint=fingerprint,
                _batch_key=key if isinstance(key, str) and len(key) <= 64 else "",
            )
        )
    return output


def _cited_subtitles(row, transcript):
    refs = row.get("evidence", [])
    if not isinstance(refs, list):
        return []
    return [e for ref in refs[:_MAX_EVIDENCE] if (e := _evidence_from_ref(ref, transcript, {}))]


def _explicit_decision(text):
    return (
        not _question_form(text)
        and not re.search(r"尚未|建议|可能|还没|拟定|待定|假如|没决定|如果", text)
        and bool(re.search(r"决定|决议|确认采取|一致同意|决定采用|定下来|下一阶段先", text))
    )


def _question_form(text):
    return bool(re.search(r"[?？]|如何|为什么|怎么|多少|是否|吗|哪些|能否|请问|哪[个些]|谁|什么", text))


class BriefingSession:
    """Ephemeral per-meeting review/presentation aid. No file persistence."""

    def __init__(self, mode: str = "plain", goal: str = "", materials=(), *, session_id: str | None = None):
        try:
            self.mode = BriefingMode(mode)
        except ValueError as exc:
            raise BriefingError("invalid_mode") from exc
        self.session_id = session_id or uuid4().hex
        self.goal = _compact(goal, 500)
        self.materials: dict[str, MaterialExcerpt] = {}
        self.local_source_links: dict[str, str] = {}  # session only; never included in model payloads
        self.material_brief: MaterialBrief | None = None
        self.material_consent = False
        self.live_consent = False
        self.excerpt_consent = False
        self.qa_started = False
        self.qa_stage = "introduction"
        self.closed = False
        self.epoch = 0
        self.transcript: dict[str, dict] = {}
        self.questions: dict[str, BriefQuestion] = {}
        self.conclusions: list[Evidence] = []
        self.background: list[Evidence] = []
        self._last_batch_end_ms = -1
        self._last_batch_ids: tuple[str, ...] = ()
        self._active_batch: BriefingBatch | None = None
        self._material_batch: BriefingBatch | None = None
        self._verified_materials: dict[str, MaterialExcerpt] = {}
        self._material_epoch = 0
        self._lock = RLock()
        self._pending_batch = None
        self._sequence = 0
        self._cursor = 0
        self._floor = 0
        self._sequences = {}
        self._next_due = monotonic() + 25
        self.last_updated_ms = None
        self.set_materials(materials)

    def set_materials(self, materials):
        values = list(materials)
        if len(values) > _MAX_MATERIALS or any(not isinstance(x, MaterialExcerpt) for x in values):
            raise BriefingError("invalid_material_set")
        if sum(len(x.text) for x in values) > _MAX_BATCH_CHARS:
            raise BriefingError("material_budget_exceeded")
        if len({x.id for x in values}) != len(values):
            raise BriefingError("duplicate_material_id")
        with self._lock:
            self.materials = {x.id: x for x in values}
            self.material_brief = None
            self._verified_materials.clear()
            self.background.clear()
            self._material_epoch += 1
            self.material_consent = self.excerpt_consent = False
            self._invalidate()

    def _invalidate(self):
        self.epoch += 1
        self._pending_batch = None

    def set_consent(
        self, *, material: bool | None = None, live: bool | None = None, excerpts: bool | None = None
    ):
        with self._lock:
            if self.closed:
                return
            old = self.material_consent, self.live_consent, self.excerpt_consent
            if material is not None:
                self.material_consent = material is True
            if live is not None:
                self.live_consent = live is True
            if excerpts is not None:
                self.excerpt_consent = excerpts is True
            if old != (self.material_consent, self.live_consent, self.excerpt_consent):
                self._invalidate()
                if self.live_consent and not old[1]:
                    self._floor = self._sequence
                    self._next_due = monotonic() + 25

    def set_goal(self, value: str):
        if not isinstance(value, str):
            raise BriefingError("invalid_goal")
        with self._lock:
            self.goal = _compact(value, 500)
            self._verified_materials.clear()
            self.material_brief = None
            self.background.clear()
            self._invalidate()

    def enter_qa(self):
        with self._lock:
            if self.mode == BriefingMode.PRESENT and not self.qa_started:
                self.qa_started = True
                self._floor = self._sequence
                self.qa_stage = "qa"
                self._invalidate()

    def close(self):
        with self._lock:
            self.closed = True
            self.live_consent = self.material_consent = self.excerpt_consent = False
            self._invalidate()
            self._sequences.clear()
            self.material_brief = None
            self.transcript.clear()
            self.local_source_links.clear()
            self.materials.clear()
            self.questions.clear()
            self.conclusions.clear()
            self.background.clear()

    def ingest(self, segment):
        """Accept only finalized, bounded, explicit transcript snapshots."""
        with self._lock:
            if self.closed or self.mode == BriefingMode.PLAIN or not isinstance(segment, dict):
                return False
            if segment.get("status") not in {
                "pending",
                "local",
                "corrected",
                "manual",
                "queued",
                "correcting",
                "correction_review",
                "retry_exhausted",
                "retry_required",
                "error",
                "retry",
            }:
                return False
            sid = segment.get("id")
            text = _compact(segment.get("raw", ""), 1500)
            start, end = segment.get("start_ms"), segment.get("end_ms")
            if (
                not isinstance(sid, str)
                or not sid
                or not text
                or type(start) is not int
                or type(end) is not int
                or not 0 <= start < end
            ):
                return False
            if sid in self.transcript:
                return False
            self._sequence += 1
            self._sequences[sid] = self._sequence
            self.transcript[sid] = {
                "text": text,
                "start_ms": start,
                "end_ms": end,
                "speaker_state": segment.get("speaker_state", "off"),
            }
            # Bound memory: keep the newest 160 finalized excerpts.
            if len(self.transcript) > 160:
                oldest = sorted(self.transcript, key=lambda k: self.transcript[k]["end_ms"])[:-160]
                for key in oldest:
                    self.transcript.pop(key, None)
                    self._sequences.pop(key, None)
            return True

    def _sources(self, kind):
        if kind == BatchKind.MATERIAL:
            return [], [
                dict(id=m.id, title=m.title, text=m.text[:5000], page=m.page, section=m.section)
                for m in self.materials.values()
            ]
        materials = []
        budget = 14000
        records = []
        for sid, item in self.transcript.items():
            if self._sequences[sid] <= max(self._cursor, self._floor):
                continue
            if len(records) >= _MAX_TRANSCRIPT_SEGMENTS or len(item["text"]) > budget:
                break
            records.append(dict(id=sid, **item))
            budget -= len(item["text"])
        if self.excerpt_consent and records:
            query = "".join(_key(r["text"]) for r in records)
            terms = {query[i : i + 2] for i in range(len(query) - 1)}
            ranked = []
            for m in self.materials.values():
                line = _key(m.text)
                count = len(terms & {line[i : i + 2] for i in range(len(line) - 1)})
                if count:
                    ranked.append((count, m))
            for _, m in sorted(ranked, key=lambda t: -t[0])[:3]:
                materials.append(
                    dict(id=m.id, title=m.title, text=m.text[:500], page=m.page, section=m.section)
                )
        return records, materials

    def begin(self, kind="live", *, force=False, now=None):
        try:
            kind = BatchKind(kind)
        except ValueError as exc:
            raise BriefingError("invalid_batch_kind") from exc
        with self._lock:
            if self.closed or self.mode == BriefingMode.PLAIN or self._pending_batch:
                return None
            clock = monotonic() if now is None else now
            if kind == BatchKind.MATERIAL and not self.material_consent:
                return None
            if kind == BatchKind.LIVE and (
                not self.live_consent
                or (self.mode == BriefingMode.PRESENT and not self.qa_started)
                or (not force and clock < self._next_due)
            ):
                return None
            records, materials = self._sources(kind)
            if not (records if kind == BatchKind.LIVE else materials):
                return None
            batch = BriefingBatch(
                uuid4().hex,
                self.session_id,
                self.epoch,
                kind,
                dict(
                    mode=self.mode.value,
                    goal=self.goal,
                    transcript=records,
                    materials=materials,
                    # Existing questions can themselves reveal old material; omit such summaries
                    # unless permission for excerpts is still active. Never include notes/answers.
                    existing=(
                        [
                            dict(id=q.id, text=q.text)
                            for q in self.questions.values()
                            if not q._manual
                            and (self.excerpt_consent or not any(e.source == "material" for e in q.evidence))
                        ][:32]
                        if kind == BatchKind.LIVE
                        else []
                    ),
                ),
                tuple(r["id"] for r in records),
            )
            self._pending_batch = batch
            if kind == BatchKind.MATERIAL:
                self._material_batch = batch
                self._material_epoch += 1
            if kind == BatchKind.LIVE:
                self._next_due = clock + 25
            return batch

    def fail(self, batch, reason=""):
        with self._lock:
            if self._pending_batch is batch:
                self._pending_batch = None

    def _apply_followups(self, result, transcript, new_ids):
        updates = result.get("updates", [])
        if isinstance(updates, list):
            for row in updates[:32]:
                if not isinstance(row, dict) or not isinstance(row.get("question_id"), str):
                    continue
                key = row["question_id"]
                allowed = {q["id"] for q in self._pending_batch.payload["existing"]}
                question = self.questions.get(key if key in allowed else new_ids.get(key))
                if not question or question.ignored:
                    continue
                refs = _cited_subtitles(row, transcript)
                if not refs:
                    continue
                prior = {e.id for e in question.answer_evidence}
                question.answer_evidence.extend(e for e in refs if e.id not in prior)
                question.answer_evidence = question.answer_evidence[-12:]
                if question.answer_status not in {"clear", "open"}:
                    question.answer_status = "partial" if row.get("coverage") == "partial" else "possible"
        conclusions = result.get("conclusions", [])
        if isinstance(conclusions, list):
            seen = {e.id for e in self.conclusions}
            for row in conclusions[:4]:
                if not isinstance(row, dict):
                    continue
                for evidence in _cited_subtitles(row, transcript):
                    # Only quote an explicit decision, never render generated conclusion prose.
                    if evidence.id not in seen and _explicit_decision(evidence.text):
                        self.conclusions.append(evidence)
                        seen.add(evidence.id)

    def complete(self, batch, result):
        with self._lock:
            if self.closed or self._pending_batch is not batch or batch.epoch != self.epoch:
                return False
            if batch.kind == BatchKind.MATERIAL:
                current_ids = set(self.materials)
                valid_materials = {
                    m["id"]: MaterialExcerpt(**m)
                    for m in batch.payload["materials"]
                    if m["id"] in current_ids
                }
                if (
                    self._material_batch is not batch
                    or not self.material_consent
                    or len(valid_materials) != len(batch.payload["materials"])
                ):
                    self._pending_batch = None
                    return False
                brief = validate_material_brief(result, valid_materials)
                if not any((brief.claims, brief.decision_targets, brief.open_questions)):
                    self._pending_batch = None
                    return False
                self.material_brief = brief
                self._verified_materials = valid_materials
                self.background = [
                    e
                    for fact in (*brief.claims, *brief.decision_targets, *brief.open_questions)
                    for e in fact.evidence
                ]
                self._pending_batch = None
                return True
            transcript = {r["id"]: r for r in batch.payload["transcript"]}
            # Excerpt permission is independent of prior cloud material analysis.
            materials = {m["id"]: MaterialExcerpt(**m) for m in batch.payload["materials"]}
            questions = validate_questions(result, transcript, materials)
            if self.mode == BriefingMode.PRESENT:
                questions = [
                    q
                    for q in questions
                    if any(_question_form(e.text) for e in q.evidence if e.source == "transcript")
                ]
                for q in questions:
                    q.status, q.asked = "actual", True
            new_ids = self.merge(questions)
            self._apply_followups(result, transcript, new_ids)
            self._cursor = max([self._cursor] + [self._sequences.get(i, 0) for i in batch.transcript_ids])
            self.last_updated_ms = max(r["end_ms"] for r in transcript.values())
            self._pending_batch = None
            return True

    def merge(self, incoming: list[BriefQuestion]):
        """Stable conservative dedupe; never reset user review/answer state."""
        fingerprints = {q._fingerprint: q for q in self.questions.values()}
        new_ids = {}
        for candidate in incoming:
            existing = fingerprints.get(candidate._fingerprint)
            if not existing and self.mode == BriefingMode.LISTEN:
                existing = next(
                    (
                        q
                        for q in self.questions.values()
                        if q.kind == candidate.kind
                        and SequenceMatcher(None, q._fingerprint, candidate._fingerprint).ratio() >= 0.9
                    ),
                    None,
                )
            if candidate._batch_key:
                new_ids[candidate._batch_key] = (
                    None if candidate._batch_key in new_ids else existing.id if existing else candidate.id
                )
            if existing:
                refs = {(e.source, e.id) for e in existing.evidence}
                existing.evidence.extend(e for e in candidate.evidence if (e.source, e.id) not in refs)
                existing.evidence = existing.evidence[:12]
                if existing.status == "suggested" and not existing.ignored:
                    existing.why = candidate.why
                continue
            self.questions[candidate.id] = candidate
            fingerprints[candidate._fingerprint] = candidate
        return new_ids

    def manual_question(self, text: str, segment_id: str | None = None) -> BriefQuestion:
        value = _compact(text, 240)
        if len(value) < 2:
            raise BriefingError("question_too_short")
        evidence = []
        if segment_id is not None:
            item = self.transcript.get(segment_id)
            if item is None:
                raise BriefingError("transcript_reference_missing")
            evidence.append(
                Evidence("transcript", segment_id, item["text"], item["start_ms"], item["end_ms"])
            )
        question = BriefQuestion(
            uuid4().hex,
            value,
            "人工标记的待讨论问题。",
            "evidence_gap",
            evidence,
            status="kept",
            _fingerprint=_key(value),
            _manual=True,
        )
        self.questions[question.id] = question
        return question

    def review(
        self,
        question_id: str,
        *,
        pinned: bool | None = None,
        asked: bool | None = None,
        ignored: bool | None = None,
        answer_status: str | None = None,
        text: str | None = None,
    ) -> BriefQuestion:
        question = self.questions[question_id]
        if pinned is not None:
            question.pinned = bool(pinned)
        if asked is not None:
            question.asked = bool(asked)
            question.status = "asked" if asked else "kept"
            if not asked:
                question.answer_status = "waiting"
        if ignored is not None:
            question.ignored = bool(ignored)
        if answer_status is not None:
            if answer_status not in _ALLOWED_ANSWER:
                raise BriefingError("invalid_answer_status")
            question.answer_status = answer_status
        if text is not None:
            value = _compact(text, 240)
            if len(value) < 2:
                raise BriefingError("question_too_short")
            question.text = value
            question.status = "edited"
            question._manual = True
        return question

    def manual_answer(self, question_id: str, transcript_ids, *, status: str):
        """Human confirms answer completeness using locally stored transcript evidence."""
        if status not in {"open", "clear"}:
            raise BriefingError("invalid_answer_status")
        with self._lock:
            question = self.questions.get(question_id)
            if self.closed or question is None or not question.asked:
                raise BriefingError("question_not_asked")
            evidence = []
            for sid in list(transcript_ids)[:12]:
                item = self.transcript.get(sid)
                if item is None:
                    raise BriefingError("transcript_reference_missing")
                evidence.append(Evidence("transcript", sid, item["text"], item["start_ms"], item["end_ms"]))
            if status == "clear" and not evidence:
                raise BriefingError("answer_evidence_required")
            question.answer_evidence = evidence
            question.answer_status = status
            return question

    def export_markdown(self) -> str:
        kept = [q for q in self.questions.values() if not q.ignored]
        groups = [
            ("已问 · 未答清", [q for q in kept if q.asked and q.answer_status != "clear"]),
            (
                "保留 · 尚未提问",
                [q for q in kept if not q.asked and (q.pinned or q.status in {"kept", "edited"})],
            ),
            ("已答清 · 人工确认", [q for q in kept if q.asked and q.answer_status == "clear"]),
        ]
        lines = [
            "# 汇报交接",
            "",
            "模式：" + {"plain": "普通字幕", "present": "作汇报", "listen": "听汇报"}[self.mode],
            "",
        ]
        for title, questions in groups:
            lines.append("## " + title)
            for q in questions:
                lines.append("- " + _md(q.text))
                for e in q.evidence + q.answer_evidence:
                    lines.append("  - " + _citation(e))
            if not questions:
                lines.append("暂无")
            lines.append("")
        lines += ["## 结论依据（现场原话，供人工核对）"] + (
            [_citation(e) for e in self.conclusions] or ["尚未明确"]
        )
        return "\n".join(lines)


def _md(text):
    return re.sub(r"([\\`*_#<>\[\]])", r"\\\1", " ".join(text.split()))


def _citation(e):
    if e.source == "material":
        return f"{_md(e.title)} · {_md('第' + str(e.page) + '页' if e.page else e.section)}：{_md(e.text)}"
    seconds = e.start_ms // 1000
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02} · {_md(e.text)}"
