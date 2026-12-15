"""Black-box tests of the interview PDF annotator; inputs never leave tmp_path."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import fitz
import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "hire_annotate.py"
PREFIX = "20990102-合成甲-示例岗"
QUESTIONS = ["你如何验证模型收益？", "如何区分两个项目？", "谁确定回滚阈值？", "你使用哪个基线？"]
ANCHOR = "唯一召回实验"
DUPLICATE = "模拟项目标题"


@pytest.fixture
def plan(tmp_path: Path) -> Path:
    directory = tmp_path / "output" / "招聘"
    directory.mkdir(parents=True)
    path = directory / f"{PREFIX}-面试方案.md"
    path.write_text("# 面试方案 · 示例岗\n\n## 四、提问清单\n\n" + "\n".join(
        f"### Q{i} ｜ 验证 H1（D1 专业技能）\n- **问**：{q}\n- **听**：项目例证\n"
        for i, q in enumerate(QUESTIONS, 1)), encoding="utf-8")
    return path


def _resume(root: Path, *, scanned: bool = False) -> Path:
    path = root / "原始输入.pdf"  # deliberately not the prefix used by the plan
    with fitz.open() as pdf:
        for lines in ([DUPLICATE], [DUPLICATE, ANCHOR]):
            page = pdf.new_page()
            for i, line in enumerate(lines):
                page.insert_text((90, 130 + 100 * i), line, fontsize=16, fontname="china-s")
        if scanned:
            with fitz.open() as scan:
                for page in pdf:
                    image = page.get_pixmap()
                    copy = scan.new_page(width=page.rect.width, height=page.rect.height)
                    copy.insert_image(copy.rect, stream=image.tobytes("png"))
                scan.save(path)
        else:
            pdf.save(path)
    return path


def _call(root, resume, plan, notes):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--resume", str(resume), "--plan", str(plan),
         "--notes", json.dumps(notes, ensure_ascii=False)],
        cwd=root, text=True, capture_output=True, timeout=30, check=False,
    )


def _output(plan):
    return plan.parent / f"{PREFIX}-简历批注.pdf"


def _text(page):
    return "".join(page.get_text().split())


def _has_local_highlight(page, rect):
    # Require a filled, anchored overlay, not merely a heading/label in the sidebar.
    area = rect.width * rect.height
    for d in page.get_drawings():
        mark = d["rect"]
        if d.get("fill") and area * 0.2 < mark.width * mark.height < area * 4:
            overlap = mark & rect
            if overlap.width * overlap.height >= area * 0.3:
                return True
    return False


def test_named_pdf_preserves_inputs_and_marks_only_unique_evidence(tmp_path, plan):
    resume = _resume(tmp_path)
    before = [p.read_bytes() for p in (resume, plan)]
    notes = [
        {"qid": "Q1", "anchor": ANCHOR, "focus": "核对收益分母"},
        {"qid": "Q2", "anchor": DUPLICATE, "focus": "确认项目归属"},
        {"qid": "Q3", "anchor": None, "focus": "核对回滚边界"},
        {"qid": "Q4", "anchor": "完全不存在的原句", "focus": "区分基线"},
    ]
    result = _call(tmp_path, resume, plan, notes)
    assert result.returncode == 0, result.stderr
    assert [p.read_bytes() for p in (resume, plan)] == before
    assert list(plan.parent.glob("*.pdf")) == [_output(plan)]
    with fitz.open(_output(plan)) as annotated:
        pages = [_text(p) for p in annotated]
        text = "".join(pages)
        for note, question in zip(notes, QUESTIONS):
            assert note["qid"] in text and question in text and note["focus"] in text
        for label in ("简历未披露", "重复匹配", "未找到原文"):
            assert label in text
        assert "待核验" in pages[0]
        targets = [(p.number, r) for p in annotated for r in p.search_for(ANCHOR)]
        assert len(targets) == 1
        number, r = targets[0]
        assert number > 0 and _has_local_highlight(annotated[number], r)
        duplicate_rects = [(p.number, r) for p in annotated for r in p.search_for(DUPLICATE)]
        assert len(duplicate_rects) == 2
        assert not any(_has_local_highlight(annotated[n], r) for n, r in duplicate_rects)


def test_anchor_split_across_two_text_blocks_still_locates_once(tmp_path, plan):
    resume = tmp_path / "跨块.pdf"
    with fitz.open() as pdf:
        page = pdf.new_page()
        page.insert_text((90, 130), "语义路由与分区检索", fontsize=16, fontname="china-s")
        page.insert_text((90, 160), "共同决定了目标物料能否被召回", fontsize=16, fontname="china-s")
        pdf.save(resume)
    anchor = "分区检索共同决定了目标物料"
    result = _call(tmp_path, resume, plan, [{"qid": "Q1", "anchor": anchor, "focus": "核对链路"}])
    assert result.returncode == 0, result.stderr
    with fitz.open(_output(plan)) as annotated:
        text = "".join(_text(p) for p in annotated)
        assert "原文定位" in text and "未找到原文" not in text
        # The anchor spans a line break, so look for the highlight overlay instead of a text hit.
        marks = [
            d for p in annotated for d in p.get_drawings()
            if d.get("fill") and d["rect"].x1 < 580 and d["rect"].width * d["rect"].height > 20
        ]
        assert marks


def test_image_only_resume_falls_back_without_losing_question(tmp_path, plan):
    resume = _resume(tmp_path, scanned=True)
    before = resume.read_bytes()
    with fitz.open(resume) as scan:
        assert all(p.get_images() and not p.get_text().strip() for p in scan)
    result = _call(tmp_path, resume, plan, [{"qid": "Q1", "anchor": ANCHOR, "focus": "核对实验"}])
    assert result.returncode == 0, result.stderr
    assert resume.read_bytes() == before
    with fitz.open(_output(plan)) as annotated:
        text = "".join(_text(p) for p in annotated)
        assert "扫描页待核验" in text and QUESTIONS[0] in text and "核对实验" in text
        assert sum(bool(p.get_image_info()) for p in annotated) >= 2


def test_existing_named_pdf_is_not_overwritten(tmp_path, plan):
    resume = _resume(tmp_path)
    output = _output(plan)
    # This represents a previous, manually reviewed artifact, not a cached input.
    original = b"previous reviewed content\n"
    output.write_bytes(original)
    result = _call(tmp_path, resume, plan, [{"qid": "Q1", "anchor": ANCHOR, "focus": "检查"}])
    assert result.returncode != 0
    assert output.read_bytes() == original
    assert list(plan.parent.glob("*.pdf")) == [output]
