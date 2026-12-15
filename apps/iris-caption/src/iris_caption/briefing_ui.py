"""Private, per-meeting briefing panel. Qt widgets are updated only on the GUI thread."""

from pathlib import Path
import threading
from uuid import uuid4

from PySide6.QtCore import Qt, Signal, QTimer, QSaveFile, QIODevice
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDockWidget,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QScrollArea,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .briefing import BriefingMode, MaterialExcerpt
from .materials import MAX_FILE_BYTES, MAX_PDF_PAGES
from .theme import apply_theme


MODES = {"plain": "普通字幕", "listen": "听汇报 · 评审者", "present": "作汇报 · 汇报者"}
ANSWERS = {
    "waiting": "尚无回答",
    "possible": "疑似回答",
    "partial": "部分回答",
    "open": "仍需追问",
    "clear": "人工确认已答清",
}


def extract_materials(paths):
    """No OCR or upload. Bounded file size, page count, retained text and record count."""
    from .material_import import read_briefing_file

    excerpts, notes = [], []
    for path in paths[:12]:
        try:
            pages = read_briefing_file(path, MAX_FILE_BYTES, MAX_PDF_PAGES)
            read = 0
            for page, text in pages:
                if not text.strip():
                    continue
                if len(excerpts) >= 12:
                    break
                room = min(2000, 12000 - sum(len(e.text) for e in excerpts))
                if room <= 0:
                    break
                excerpts.append(
                    MaterialExcerpt(f"m{len(excerpts) + 1}", path.name[:200], text.strip()[:room], page=page)
                )
                read += 1
            notes.append(
                f"{path.name}：纳入 {read}/{len(pages)} 页或段的文字；不解读图表，每段最多 2000 字。"
            )
        except Exception:
            notes.append(f"{path.name}：读取失败，未采用。")
    return excerpts, notes


class BriefingDock(QDockWidget):
    completed = Signal(object, object, object)
    extracted = Signal(object, object, object)

    def __init__(self, window, factory):
        super().__init__("本场汇报工作台", window)
        self.window, self.factory = window, factory
        self.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea)
        self.setMinimumWidth(310)
        self.state = self.service = self.pending = self.load_token = None
        self.is_prep = False
        self.failed = False
        self.completed.connect(self._complete, Qt.ConnectionType.QueuedConnection)
        self.extracted.connect(self._extracted, Qt.ConnectionType.QueuedConnection)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        root = QWidget()
        self.layout_ = QVBoxLayout(root)
        self.title = QLabel()
        self.title.setObjectName("sectionTitle")
        self.layout_.addWidget(self.title)
        (self.setup_toggle,) = self._buttons(("材料与授权…", self.toggle_setup))
        self.main_layout = self.layout_
        self.setup_area = QWidget()
        self.layout_ = QVBoxLayout(self.setup_area)
        self.main_layout.addWidget(self.setup_area)
        self.goal = QLineEdit()
        self.goal.setMaxLength(500)
        self.goal.setPlaceholderText("本场目标（可选）")
        self.goal.editingFinished.connect(self._goal)
        self.layout_.addWidget(self.goal)
        self.material_source = lambda: (None, None)
        self._buttons(("从飞书链接导入…", self.choose_feishu), ("选用会议资料…", self.choose_existing))
        self._buttons(
            ("本地文件…", self.choose_materials), ("粘贴文字…", self.paste), ("移除材料", self.clear_material)
        )
        self.material_status = self._label()
        self._buttons(("预览本地文字（不联网）", self.preview_material))
        self.pref_summary = self._label()
        self.apply_pref, self.save_pref, self.forget_pref = self._buttons(
            ("本场沿用", self.apply_preference),
            ("记住当前范围", self.save_preference),
            ("忘记偏好", self.forget_preference),
        )
        self.material_consent = self._check("允许云端理解选定的材料文字")
        self.live_consent = self._check("允许云端处理本场新增字幕定稿")
        self.excerpt_consent = self._check("允许会中另附相关材料摘录")
        self._label("三项许可独立，仅本场生效。不会发送音频；关闭不撤回已经发送的文字。")
        (self.material_button,) = self._buttons(("理解材料", self.analyze_materials))
        self.layout_ = self.main_layout
        (self.update_button,) = self._buttons(("立即更新问题", lambda: self.analyze_live(force=True)))
        (self.qa_button,) = self._buttons(("进入问答阶段", self.enter_qa))
        self.summary = QTextBrowser()
        self.summary.setMaximumHeight(110)
        self.layout_.addWidget(self.summary)
        self.status = self._label()
        self.filter = QComboBox()
        self.filter.addItems(["优先问题（最多五条）", "我保留的", "已忽略", "全部问题"])
        self.filter.currentIndexChanged.connect(self.refresh)
        self.layout_.addWidget(self.filter)
        self.questions = QListWidget()
        self.questions.setMinimumHeight(98)
        self.questions.currentRowChanged.connect(self.details)
        self.layout_.addWidget(self.questions)
        self.detail = QTextBrowser()
        self.detail.setMinimumHeight(90)
        self.layout_.addWidget(self.detail)
        self.refs = QComboBox()
        self.layout_.addWidget(self.refs)
        self._buttons(("查看依据", self.jump), ("手动添加问题…", self.manual))
        (self.source_button,) = self._buttons(("打开飞书原文", self.open_source))
        self.source_button.hide()
        self.refs.currentIndexChanged.connect(self._source_changed)
        self._buttons(
            ("置顶 / 取消", lambda: self.toggle("pinned")),
            ("已问 / 撤销", lambda: self.toggle("asked")),
            ("忽略 / 恢复", lambda: self.toggle("ignored")),
        )
        self._buttons(
            ("仍需追问", lambda: self.answer("open")),
            ("确认答清…", lambda: self.answer("clear")),
            ("改写问题…", self.edit_question),
        )
        self._buttons(
            ("会后整理", self.show_handoff),
            ("复制交接", self.copy_handoff),
            ("导出交接…", self.export_handoff),
        )
        self.wrap = QTextBrowser()
        self.wrap.hide()
        self.layout_.addWidget(self.wrap)
        scroll.setWidget(root)
        self.setWidget(scroll)
        apply_theme(self)
        self.timer = QTimer(self)
        self.timer.setInterval(2500)
        self.timer.timeout.connect(self.analyze_live)

    def toggle_setup(self):
        self.setup_area.setVisible(self.setup_area.isHidden())

    def preview_material(self):
        from PySide6.QtWidgets import QMessageBox

        modal = QMessageBox(self)
        modal.setWindowTitle("本场材料 · 选定文字")
        modal.setTextFormat(Qt.TextFormat.PlainText)
        modal.setText("以下为本地选定片段，点击详情查看；只有授权后才可发送。")
        modal.setDetailedText(
            "\n\n".join(f"{e.title} · {e.page or e.id}\n{e.text}" for e in self.state.materials.values())
            or "无选定材料"
        )
        modal.exec()

    def _buttons(self, *spec):
        row = QHBoxLayout()
        result = []
        for text, callback in spec:
            b = QPushButton(text)
            b.clicked.connect(lambda checked=False, cb=callback: cb())
            row.addWidget(b)
            result.append(b)
        self.layout_.addLayout(row)
        return result

    def _label(self, text=""):
        label = QLabel(text)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        self.layout_.addWidget(label)
        return label

    def _check(self, text):
        box = QCheckBox(text)
        box.toggled.connect(self._consent_changed)
        self.layout_.addWidget(box)
        return box

    def _preference(self, **action):
        from .briefing_preferences import template

        self._saved_scope = None
        supported = self.state is not None and self.state.mode != BriefingMode.PLAIN
        try:
            if supported:
                self._saved_scope = template(self.state.mode.value, **action)
            self.pref_summary.setText(
                ("本模式记忆范围：" + self._saved_scope.summary() + "。记忆不等于授权，以本场勾选为准。")
                if self._saved_scope
                else "本模式尚无记忆范围；可先勾选，再点「记住当前范围」。"
            )
            self.save_pref.setEnabled(supported)
        except (ValueError, OSError):
            self.pref_summary.setText("偏好无法读取或保存；仍可手动设置本场范围。")
            self.save_pref.setEnabled(False)
        self.apply_pref.setEnabled(self._saved_scope is not None)
        self.forget_pref.setEnabled(self._saved_scope is not None)

    def apply_preference(self):
        scope = self._saved_scope
        if scope is None:
            return
        for box, value in (
            (self.material_consent, scope.material),
            (self.live_consent, scope.live),
            (self.excerpt_consent, scope.excerpts),
        ):
            box.blockSignals(True)
            box.setChecked(value)
            box.blockSignals(False)
        self._consent_changed()
        self.status.setText("已为本场确认：" + scope.summary() + "。下场仍需确认。")

    def save_preference(self):
        from .briefing_preferences import Scope

        self._preference(
            save=Scope(
                self.material_consent.isChecked(),
                self.live_consent.isChecked(),
                self.excerpt_consent.isChecked(),
            )
        )

    def forget_preference(self):
        self._preference(forget=True)
        if self.save_pref.isEnabled():
            self.status.setText("已忘记本模式偏好。本场授权未变；取消勾选即可撤回。")

    def bind(self, state, prep=False):
        self.cancel()
        self.state = state
        self.is_prep = prep
        self.failed = False
        self.setup_area.setVisible(prep)
        self.setup_toggle.setVisible(not prep)
        self.goal.setText(state.goal)
        self.goal.setReadOnly(not prep)
        self._preference()
        for box, value in [
            (self.material_consent, state.material_consent),
            (self.live_consent, state.live_consent),
            (self.excerpt_consent, state.excerpt_consent),
        ]:
            box.blockSignals(True)
            box.setChecked(value)
            box.blockSignals(False)
        self.title.setText(("会前准备 · " if prep else "") + MODES[state.mode.value])
        self.wrap.hide()
        self.qa_button.setVisible(not prep and state.mode == BriefingMode.PRESENT)
        self.qa_button.setEnabled(not state.qa_started)
        self.status.setText(
            "仅本地；只有明确授权后才会请求云端。" if not state.live_consent else "将按批次处理获准的定稿。"
        )
        self.refresh()
        if not prep and state.mode != BriefingMode.PLAIN:
            self.timer.start()

    def cancel(self):
        self.timer.stop()
        self.load_token = None
        if self.service:
            self.service.cancel()
        if self.pending and self.state:
            self.state.fail(self.pending)
        self.pending = None
        self.service = None

    def _goal(self):
        if self.state and self.goal.text() != self.state.goal:
            self.state.set_goal(self.goal.text())

    def _consent_changed(self, *args):
        if not self.state:
            return
        if self.service:
            self.service.cancel()
        self.pending = None
        self.failed = False
        self.state.set_consent(
            material=self.material_consent.isChecked(),
            live=self.live_consent.isChecked(),
            excerpts=self.excerpt_consent.isChecked(),
        )
        self.refresh()

    def choose_feishu(self, initial_url=''):
        from .feishu_import_dialog import FeishuImportDialog

        state, epoch = self.state, self.state.epoch
        dialog = FeishuImportDialog(self, initial_url=initial_url)
        dialog.import_button.setText("替换本场材料" if state.materials else "导入本场材料")
        if dialog.exec() and dialog.document and self.state is state and state.epoch == epoch:
            self.adopt_snapshot(dialog.document.title, dialog.document.text, dialog.document.url)

    def choose_existing(self):
        from .briefing_existing import select_existing

        state, epoch = self.state, self.state.epoch
        source = self.material_source()
        if source[1] is None:
            self.status.setText("会议资料尚未就绪，请稍后重试。")
            return
        selection = select_existing(self, source[1])
        if selection and self.material_source() == source and self.state is state and state.epoch == epoch:
            if selection[2]:
                self.choose_feishu(initial_url=selection[2])
            else:
                self.adopt_snapshot(*selection)

    def adopt_snapshot(self, title, text, link=None):
        from .briefing_import import text_snapshot
        from .feishu import FeishuClient
        from urllib.parse import urlsplit, urlunsplit

        try:
            values, note = text_snapshot(title, text)
            if link:
                FeishuClient.parse_document_url(link)
                u = urlsplit(link)
                link = urlunsplit(("https", u.hostname, u.path, "", ""))
        except ValueError:
            self.status.setText("未导入：没有可读正文或来源链接不受支持。原材料未变。")
            return False
        self.set_materials(values)
        if link:
            for e in values:
                self.state.local_source_links[e.id] = link
        self.status.setText(note + " 材料理解及摘录许可已关闭。")
        return True

    def open_source(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        e = self.refs.currentData()
        url = self.state.local_source_links.get(e.id) if e and e.source == "material" else None
        if not url or not QDesktopServices.openUrl(QUrl(url)):
            self.status.setText("该依据没有可打开的飞书来源，或浏览器未能打开。")

    def choose_materials(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选定汇报材料（替换当前选择）", "", "本地资料 (*.pdf *.txt *.md *.markdown *.docx)"
        )
        if not paths:
            return
        token = self.load_token = uuid4().hex
        self.status.setText("正在本地读取材料，不联网…")

        def load():
            values, notes = extract_materials([Path(p) for p in paths])
            self.extracted.emit(token, values, notes)

        threading.Thread(target=load, daemon=True).start()

    def _extracted(self, token, values, notes):
        if token == self.load_token:
            if values:
                self.set_materials(values)
            self.status.setText("\n".join(notes))

    def paste(self):
        state = self.state
        text, ok = QInputDialog.getMultiLineText(self, "粘贴材料", "仅本地替换所选材料；最多 3000 字")
        if ok and state is self.state and text.strip():
            self.set_materials([MaterialExcerpt("paste", "粘贴的材料", text.strip()[:3000])])

    def clear_material(self):
        self.set_materials([])

    def set_materials(self, excerpts):
        self.load_token = None
        if self.service:
            self.service.cancel()
        self.pending = None
        self.state.set_materials(excerpts)
        self.bind(self.state, self.is_prep)

    def enter_qa(self):
        self.state.enter_qa()
        self.qa_button.setEnabled(False)
        self.refresh()
        self.status.setText("问答阶段：仅整理此后实际说出口的问题。")

    def _send(self, kind, force):
        if not self.state or self.pending or (self.failed and not force):
            return False
        batch = self.state.begin(kind, force=force)
        if not batch:
            return False
        if self.service is None:
            try:
                self.service = self.factory(self.completed.emit)
            except Exception:
                self.service = None
        if self.service is None or not self.service.submit(batch):
            self.state.fail(batch)
            self.failed = True
            self.status.setText("未配置云端服务或服务忙；可手动重试，字幕继续。")
            return False
        self.pending = batch
        self.failed = False
        self.status.setText("正在处理已授权内容，字幕继续。")
        return True

    def analyze_live(self, *, force=False):
        return False if self.is_prep else self._send("live", force)

    def analyze_materials(self):
        return self._send("material", True)

    def _complete(self, batch, result, error):
        if batch is not self.pending or not self.state:
            return
        self.pending = None
        try:
            if error or not self.state.complete(batch, result):
                raise ValueError("unused")
        except (ValueError, TypeError, KeyError):
            self.state.fail(batch)
            self.failed = True
            self.status.setText("未采用本轮结果（网络、证据或授权问题），保留上次内容；可手动重试。")
            return
        self.status.setText(
            "已更新材料背景。"
            if batch.kind.value == "material"
            else f"辅助已更新至 {(self.state.last_updated_ms or 0) / 1000:.1f} 秒"
        )
        self.refresh()

    def selected(self):
        item = self.questions.currentItem()
        return self.state.questions.get(item.data(Qt.ItemDataRole.UserRole)) if item and self.state else None

    def refresh(self, *args):
        if not self.state:
            return
        s = self.state
        self.material_status.setText(
            "选定材料：" + ("、".join(dict.fromkeys(m.title for m in s.materials.values())) or "无")
        )
        self.material_button.setEnabled(bool(s.materials and s.material_consent))
        self.update_button.setEnabled(
            not self.is_prep and s.live_consent and (s.mode != BriefingMode.PRESENT or s.qa_started)
        )
        brief = s.material_brief
        if brief:
            lines = []
            for name, facts in [
                ("材料主张", brief.claims),
                ("明确决策目标", brief.decision_targets),
                ("尚待核实", brief.open_questions),
            ]:
                for fact in facts:
                    lines.append(
                        name + "：" + fact.text + " · " + "、".join(self.citation(e) for e in fact.evidence)
                    )
            self.summary.setPlainText("\n".join(lines + list(brief.limitations)) or "没有可验证的材料主张。")
        else:
            self.summary.setPlainText("未生成云端背景卡。可继续收音或本地整理。")
        prior = self.selected()
        self.questions.blockSignals(True)
        self.questions.clear()
        from PySide6.QtWidgets import QListWidgetItem

        mode = self.filter.currentIndex()
        count = 0
        for q in sorted(s.questions.values(), key=lambda q: not q.pinned):
            if mode == 2 and not q.ignored or mode != 2 and q.ignored:
                continue
            if mode == 1 and not (q.asked or q.pinned or q.status in {"kept", "edited"}):
                continue
            if mode == 0 and s.mode == BriefingMode.LISTEN and q.asked:
                continue
            if mode == 0 and count >= 5:
                continue
            item = QListWidgetItem(("★ " if q.pinned else "") + q.text)
            item.setData(Qt.ItemDataRole.UserRole, q.id)
            self.questions.addItem(item)
            count += 1
            if prior and prior.id == q.id:
                self.questions.setCurrentItem(item)
        self.questions.blockSignals(False)
        if self.questions.currentRow() < 0 and count:
            self.questions.setCurrentRow(0)
        self.details()
        if not self.wrap.isHidden():
            self.show_handoff()

    @staticmethod
    def citation(e):
        return (
            f"字幕 {e.start_ms / 1000:.1f}s"
            if e.source == "transcript"
            else e.title + (f" · 第{e.page}页" if e.page else f" · {e.section}" if e.section else "")
        )

    def details(self, *args):
        q = self.selected()
        self.refs.clear()
        if not q:
            self.detail.setPlainText("尚无问题。可手动添加，或等待有依据的新定稿。")
            return
        self.detail.setPlainText(
            ("现场提问 · 提问者待核实" if self.state.mode == BriefingMode.PRESENT else "建议追问")
            + "\n"
            + q.why
            + "\n"
            + ("已问" if q.asked else "尚未标记已问")
            + " · "
            + ANSWERS.get(q.answer_status, "待核对")
        )
        for prefix, refs in [("依据", q.evidence), ("回答", q.answer_evidence)]:
            for e in refs:
                self.refs.addItem(prefix + " · " + self.citation(e), e)

    def _source_changed(self, *_):
        e = self.refs.currentData()
        self.source_button.setVisible(
            bool(self.state and e and e.source == "material" and e.id in self.state.local_source_links)
        )

    def jump(self):
        e = self.refs.currentData()
        if not e:
            return
        if e.source == "transcript":
            self.window.locate_segment(e.id)
        self.detail.setPlainText(self.citation(e) + "\n" + e.text)

    def manual(self):
        s = self.state
        text, ok = QInputDialog.getText(self, "手动添加问题", "本场问题：")
        if ok and text.strip() and self.state is s:
            try:
                s.manual_question(text)
                self.filter.setCurrentIndex(1)
                self.refresh()
            except ValueError:
                self.status.setText("请输入至少两个字符的问题。")

    def toggle(self, field):
        q = self.selected()
        if q:
            self.review_selected(**{field: not getattr(q, field)})

    def review_selected(self, **fields):
        q = self.selected()
        if q:
            self.state.review(q.id, **fields)
            self.refresh()

    def answer(self, status):
        q = self.selected()
        s = self.state
        if not q or not q.asked:
            self.status.setText("请先选择已问的问题，再核对回答。")
            return
        evidence = list(s.transcript)
        if status == "clear" and evidence:
            labels = [
                f"{s.transcript[k]['start_ms'] / 1000:.1f}s · {s.transcript[k]['text'][:60]}"
                for k in evidence
            ]
            label, ok = QInputDialog.getItem(
                self, "人工确认答清", "选择依据（只记录所选定稿）：", labels, len(labels) - 1, False
            )
            if not ok or self.state is not s:
                return
            ids = [evidence[labels.index(label)]]
        else:
            ids = []
        try:
            s.manual_answer(q.id, ids, status=status)
            self.refresh()
        except ValueError:
            self.status.setText("确认答清需要可定位的回答原话。")

    def edit_question(self):
        q = self.selected()
        s = self.state
        if q:
            value, ok = QInputDialog.getText(self, "人工修订", "问题", text=q.text)
            if ok and self.state is s and value.strip():
                self.review_selected(text=value)

    def show_handoff(self):
        self.wrap.setPlainText(self.state.export_markdown())
        self.wrap.show()

    def copy_handoff(self):
        QApplication.clipboard().setText(self.state.export_markdown())
        self.status.setText("已复制交接清单。")

    def export_handoff(self):
        text = self.state.export_markdown()
        path, _ = QFileDialog.getSaveFileName(self, "导出当前交接快照", "本场汇报交接.md", "Markdown (*.md)")
        if not path:
            return
        dest = QSaveFile(path)
        b = text.encode("utf-8")
        if not dest.open(QIODevice.OpenModeFlag.WriteOnly) or dest.write(b) != len(b) or not dest.commit():
            self.status.setText("保存失败，请检查权限或磁盘空间。")
            return
        self.status.setText("已导出所选本场交接快照。")
