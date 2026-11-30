"""End-of-interview orchestration. No model call before the durable final transcript.

Optional GUI host contract: project, runtime, pool, tasks, evaluation, save(), cloud().
Construct on the GUI thread. after_capture is called only for a successful native
finalized event, not when stop() returns. sources_changed is safe on every edit.
"""

from __future__ import annotations

import copy
import hashlib
import json
import time

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from .catalog import leadership_standard
from .services import DIMENSIONS, validate_evaluation
from .workers import Job


def _hash(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(data.encode()).hexdigest()


def source_hash(project):
    # Include exactly the effective evidence, not autosave revision, timer or pending-job metadata.
    segments = [
        (
            s["id"],
            s.get("speaker"),
            s.get("manual", s.get("corrected", s.get("raw", ""))),
            s.get("speaker_uncertain"),
            s.get("boundary_uncertain"),
            s.get("start"),
            s.get("end"),
        )
        for s in project.get("transcript", [])
    ]
    return _hash(
        [
            segments,
            project.get("job_snapshot"),
            project.get("leadership_standard"),
            project.get("free_notes"),
            project.get("notes"),
        ]
    )


def _flatten(draft):
    """Only known form fields; the optional manual-only level is never in this mapping."""
    fields = {k: draft[k] for k in ("summary", "result", "conclusion", "follow_up") if k in draft}
    fields.update(
        {
            f"skills/{k}": v
            for k, v in draft.get("skills", {}).items()
            if k in {"match", "reason", "evidence", "motivation", "strengths", "risks", "ai_ability"}
        }
    )
    for row in draft.get("leadership", []):
        if row.get("dimension") in DIMENSIONS:
            i = DIMENSIONS.index(row["dimension"])
            fields.update(
                {f"leadership/{i}/{k}": row[k] for k in ("rating", "reason", "evidence") if k in row}
            )
    return fields


def merge_generated(evaluation, generated, original):
    """Three-way merge using field hashes; unknown existing legacy values are human-owned."""
    current = _flatten(evaluation.get("draft", {}))
    previous = evaluation.get("auto_review", {}).get("fields", {})
    locks = set(evaluation.get("manual_fields", []))
    start = _flatten(original)
    tracked = "manual_fields" in evaluation
    for key, value in current.items():
        if key in previous and previous[key] != _hash(value):
            locks.add(key)
        elif not tracked and (key in start or key not in previous):
            locks.add(key)
    machine = _flatten(generated)
    fields = {**machine, **{k: current[k] for k in locks if k in current}}
    draft = {k: v for k, v in fields.items() if "/" not in k}
    draft["skills"] = {k[7:]: v for k, v in fields.items() if k.startswith("skills/")}
    draft["leadership"] = []
    for i, dimension in enumerate(DIMENSIONS):
        prefix = f"leadership/{i}/"
        draft["leadership"].append(
            {
                "dimension": dimension,
                **{k[len(prefix) :]: v for k, v in fields.items() if k.startswith(prefix)},
            }
        )
    return draft, {k: _hash(v) for k, v in machine.items()}, sorted(locks.intersection(current))


def form_text(project):
    """Company form copy. No transcript appendix or internal IDs on the clipboard."""
    ev = project.get("evaluation", {})
    draft = ev.get("draft", {})
    if not draft:
        return ""
    rows = {r["dimension"]: r for r in draft.get("leadership", [])}
    lines = ["领导力评估"]
    for i, name in enumerate(DIMENSIONS, 1):
        row = rows.get(name, {})
        lines += [f"{i}. {name}：{row.get('rating', '未考察')}", row.get("reason", "")]
    skills = draft.get("skills", {})
    lines += [
        "",
        "专项技能及个人情况评估",
        "专业经验和技能是否匹配岗位要求：" + skills.get("match", "待补充"),
        skills.get("reason", ""),
    ]
    for key, label in [
        ("motivation", "求职动机"),
        ("strengths", "人选优势或短板"),
        ("risks", "风险"),
        ("ai_ability", "AI 能力"),
    ]:
        lines.append(label + "：" + skills.get(key, ""))
    lines += [
        "",
        "面试结论",
        "面试结果：" + draft.get("result", ""),
        "建议职级：" + (ev.get("suggested_level") or ""),
        draft.get("summary", ""),
        draft.get("conclusion", ""),
    ]
    if draft.get("follow_up"):
        lines.append("后续验证：" + draft["follow_up"])
    return "\n".join(lines).strip()


def evidence_hints(project, row):
    segments = {s["id"]: s for s in project.get("transcript", [])}
    hints = []
    if row.get("rating") in {"未考察", "证据不足"} or row.get("match") == "待补充":
        hints.append("本场证据不足，不作负面判断。")
    for ref in row.get("evidence", []):
        segment = segments.get(ref)
        if not segment:
            hints.append("引用片段不存在，请重新核对。")
            continue
        reasons = []
        if (
            segment.get("speaker_uncertain")
            or segment.get("speaker") == "不确定"
            or "归属" in segment.get("status", "")
        ):
            reasons.append("说话人归属待核实")
        if segment.get("boundary_uncertain"):
            reasons.append("语句边界可能不完整")
        if "失败" in segment.get("status", "") or "等待" in segment.get("status", ""):
            reasons.append("校正未完成")
        if reasons:
            hints.append(f"{segment.get('start', 0):.1f}s：" + "、".join(reasons))
    return "；".join(hints)


class AutoReviewController(QObject):
    opened = Signal()
    wait_limit_seconds = 12

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.panel = window.evaluation
        self.panel.set_preview_mode(True)
        self.panel.retry_requested.connect(self.retry)
        self.project_id = None
        self._token = 0
        self._active = False
        self._snapshot = None
        self._jobs = {}
        self._wait = QTimer(self)
        self._wait.setInterval(200)
        self._wait.timeout.connect(self._poll)
        self._refresh = QTimer(self)
        self._refresh.setSingleShot(True)
        self._refresh.timeout.connect(self._check_sources)

    @property
    def is_busy(self):
        """True during correction barrier or evaluation request, including queued completion."""
        return self._active or bool(self._jobs)

    def bind(self, project):
        pid = project.get("id") if project else None
        if self.project_id != pid:
            self._token += 1
            self._active = False
            self._wait.stop()
            self._refresh.stop()
            self.project_id = pid
        if project and not self._active:
            self.panel.bind(project)
            meta = project.get("evaluation", {}).get("auto_review", {})
            status = meta.get("state")
            if status == "ready":
                self._check_sources()
            elif status or (project.get("status") == "review" and project.get("transcript")):
                self.panel.set_review_status(
                    meta.get("message") if status == "error" else "转写已保留，可以重新生成评价。", retry=True
                )
            else:
                self.panel.set_review_status("结束记录后，评价将自动显示。")

    def _current(self):
        p = self.window.project
        return p if p and p.get("id") == self.project_id else None

    def sources_changed(self):
        if not self._active:
            self._refresh.start(300)

    def _check_sources(self):
        p = self._current()
        if not p or self._active:
            return
        meta = p.get("evaluation", {}).get("auto_review", {})
        if meta.get("state") == "ready":
            self.panel.refresh_hints()
            changed = meta.get("source") != source_hash(p)
            self.panel.set_review_status(
                "记录或岗位标准已更新。保留当前评价，可重试以更新未手改字段。"
                if changed
                else "评价已生成。可直接修改或复制。",
                retry=changed,
            )

    def capture_problem(self, pid, message):
        if (self.window.project or {}).get("id") == pid:
            self.bind(self.window.project)
            self.panel.set_review_status(message, retry=bool(self.window.project.get("transcript")))
            self.opened.emit()

    def after_capture(self, pid):
        if (self.window.project or {}).get("id") != pid:
            return
        self.bind(self.window.project)
        self.retry()

    @Slot()
    def retry(self):
        p = self._current()
        if self._active or not p or self.window.runtime:
            return
        self.opened.emit()
        if not p.get("transcript"):
            self.panel.set_review_status("未收到转写，没有可供评价的回答。")
            return
        if not self.window.save():
            self.panel.set_review_status("转写尚未保存，未调用云端。请重试保存并生成。", retry=True)
            return
        self._active = True
        self._deadline = time.monotonic() + self.wait_limit_seconds
        self._poll()

    @Slot()
    def _poll(self):
        p = self._current()
        if not self._active or not p:
            self._wait.stop()
            return
        pending = any(s.get("status") == "等待云端校正" for s in p["transcript"])
        if pending and time.monotonic() < self._deadline:
            self.panel.set_review_status("尾段转写已保存，正在等待文字校正…")
            self._wait.start()
            return
        self._wait.stop()
        self._submit(p)

    def _submit(self, p):
        meta = p["evaluation"].setdefault("auto_review", {})
        meta.update(state="generating", message="正在按公司表生成评价…")
        if not self.window.save():
            self._active = False
            self.panel.set_review_status("保存最新转写失败，未调用云端。请重试。", retry=True)
            return
        self._snapshot = snapshot = copy.deepcopy(p)
        self._token += 1
        token = self._token
        standards = snapshot.get("leadership_standard") or leadership_standard()
        inputs = {key: snapshot.get(key) for key in ("job_snapshot", "notes", "free_notes")}
        inputs["transcript"] = [self._evidence_input(s) for s in snapshot["transcript"]]
        job = Job(lambda: self.window.cloud().evaluate(inputs, standards))
        self._jobs[job.signals] = (token, job)
        job.signals.result.connect(self._result)
        job.signals.error.connect(self._error)
        job.signals.finished.connect(self._finished)
        self.window.tasks.append(job)
        self.panel.set_review_status(meta["message"])
        self.window.pool.start(job)

    @staticmethod
    def _evidence_input(segment):
        copied = {
            key: segment[key]
            for key in (
                "id",
                "start",
                "end",
                "source",
                "speaker",
                "speaker_uncertain",
                "boundary_uncertain",
                "status",
                "revision",
            )
            if key in segment
        }
        field = "manual" if "manual" in segment else ("corrected" if "corrected" in segment else "raw")
        copied[field] = segment.get(field, "")
        return copied

    def _valid_sender(self):
        entry = self._jobs.get(self.sender())
        return self._active and self._current() is not None and entry and entry[0] == self._token

    @Slot(object)
    def _result(self, value):
        if not self._valid_sender():
            return
        p = self._current()
        snapshot = self._snapshot
        if source_hash(p) != source_hash(snapshot):
            self._fail("生成期间转写或岗位标准已更新；未采用旧评价。请按最新记录重试。")
            return
        try:
            valid = validate_evaluation(
                value,
                {s["id"] for s in p["transcript"]},
                p.get("job_snapshot", {}).get("management_required", False),
            )
            ev = p["evaluation"]
            previous = copy.deepcopy(ev)
            old_status = p["status"]
            draft, hashes, locks = merge_generated(ev, valid, snapshot["evaluation"].get("draft", {}))
            ev["draft"] = draft
            ev["manual_fields"] = locks
            ev["auto_review"].update(state="ready", source=source_hash(p), fields=hashes, message="")
            ev["needs_review"] = False
            p["status"] = "completed"
            if not self.window.save():
                ev.clear()
                ev.update(previous)
                p["status"] = old_status
                self._fail("评价未保存。人工内容与转写已保留，请重试。", persist=False)
                return
        except Exception as exc:
            self._fail(str(exc))
            return
        self._active = False
        self.panel.bind(p)
        self._check_sources()

    def _fail(self, message, persist=True):
        self._active = False
        p = self._current()
        if not p:
            return
        p["evaluation"].setdefault("auto_review", {}).update(state="error", message=message)
        if persist:
            self.window.save()
        self.panel.set_review_status(message, retry=True)

    @Slot(str)
    def _error(self, message):
        if self._valid_sender():
            self._fail(message + " 转写已保留；可重试，无需重新记录。")

    @Slot()
    def _finished(self):
        item = self._jobs.pop(self.sender(), None)
        if item and item[1] in self.window.tasks:
            self.window.tasks.remove(item[1])
