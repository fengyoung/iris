"""Build a printable interview copy of a resume. Never edit the input PDF."""
from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import fitz  # PyMuPDF


@dataclass
class Note:
    qid: str
    question: str
    anchor: str | None
    focus: str
    page: int = 0
    status: str = '简历未披露'
    boxes: tuple = ()


def output_path(plan: Path) -> Path:
    root = Path.cwd() / 'output' / '招聘'
    if root.resolve() != root or plan.resolve().parent != root or plan.is_symlink():
        raise ValueError('方案必须直接位于当前目录的 output/招聘/ 下')
    m = re.fullmatch(r'(\d{8})-([^-\s][^-]*)-([^\s].*)-面试方案\.md', plan.name)
    if not m or (m[2] == 'C' and re.match(r'\d+-', m[3])):
        raise ValueError('方案名必须为 YYYYMMDD-姓名-岗位-面试方案.md')
    datetime.strptime(m[1], '%Y%m%d')
    return root / (plan.name[:-len('面试方案.md')] + '简历批注.pdf')


def questions(text: str) -> dict[str, str]:
    result = {}
    current = None
    seen = set()
    for line in text.splitlines():
        if line.startswith('#'):
            m = re.match(r'^###\s+(Q[1-9]\d*)\b', line)
            current = m[1] if m else None
            if current and current in seen:
                raise ValueError(f'方案题号重复: {current}')
            seen.add(current)
        elif current and (m := re.fullmatch(r'\s*-\s*\*\*问\*\*\s*[:：]\s*(.+?)\s*', line)):
            if current in result:
                raise ValueError(f'题目不唯一: {current}')
            result[current] = m[1]
    return result


def load_notes(value: str, qs: dict[str, str]) -> list[Note]:
    raw = json.loads(value if value.lstrip().startswith('[') else Path(value).read_text('utf8'))
    if not isinstance(raw, list) or not raw:
        raise ValueError('--notes 需要非空 JSON 数组')
    notes = []
    seen = set()
    for obj in raw:
        if not isinstance(obj, dict) or set(obj) != {'qid', 'anchor', 'focus'}:
            raise ValueError('每条批注需要 qid、anchor、focus')
        qid, anchor, focus = (obj[k] for k in ('qid', 'anchor', 'focus'))
        if not isinstance(qid, str) or qid not in qs or qid in seen:
            raise ValueError('批注题号缺失、重复或未在方案中找到对应问题')
        if anchor is not None and (not isinstance(anchor, str) or not anchor.strip()):
            raise ValueError('anchor 应为非空原文或 null')
        if not isinstance(focus, str) or not focus.strip():
            raise ValueError('focus 不能为空')
        notes.append(Note(qid, qs[qid], anchor, focus.strip()))
        seen.add(qid)
    return notes


def text_blocks(page):
    """Per-character geometry, joined across text blocks so a sentence split over
    two lines still yields one continuous, uniquely locatable stream."""
    chars, positions = [], []
    line_no = 0
    for block in page.get_text('rawdict', flags=fitz.TEXTFLAGS_RAWDICT & ~fitz.TEXT_PRESERVE_IMAGES)['blocks']:
        for line in block.get('lines', []):
            for span in line['spans']:
                for char in span['chars']:
                    for c in char['c']:
                        if not c.isspace():
                            chars.append(c)
                            positions.append((line_no, char['bbox']))
            line_no += 1
    if chars:
        yield ''.join(chars), positions


def find_matches(needle, blocks):
    for page_no, page_blocks in enumerate(blocks):
        for text, positions in page_blocks:
            start = text.find(needle)
            while start != -1:
                boxes = {}
                for line, coords in positions[start:start + len(needle)]:
                    box = fitz.Rect(coords)
                    boxes[line] = boxes[line] | box if line in boxes else box
                yield page_no, tuple(boxes.values())
                start = text.find(needle, start + 1)


def locate(src, notes):
    blocks = []
    for page in src:
        if page.rotation:
            page.remove_rotation()  # in-memory only: display and extracted geometry now agree
        blocks.append(list(text_blocks(page)))
    for note in notes:
        if note.anchor is None:
            continue
        matches = find_matches(''.join(note.anchor.split()), blocks)
        first = next(matches, None)
        if first is None:
            note.status = '扫描页待核验' if any(not p for p in blocks) else '未找到原文'
        elif next(matches, None) is not None:
            note.status = '重复匹配'
        else:
            note.page, note.boxes = first
            note.status = '原文定位'


FONT = 'InterviewCJK'
BLUE = (0.06, 0.25, 0.40)
INK = (0.10, 0.13, 0.17)
WIDTH, HEIGHT = 900, 700
SIDE = 592


def new_sheet(doc, font, page_no, continued=False):
    page = doc.new_page(width=WIDTH, height=HEIGHT)
    page.insert_font(fontname=FONT, fontbuffer=font.buffer)
    page.draw_rect((0, 0, WIDTH, 38), color=None, fill=BLUE)
    title = f'面试用简历   /   原简历第 {page_no + 1} 页' + ('   /   批注续页' if continued else '')
    page.insert_text((22, 25), title, fontsize=14, fontname=FONT, color=(1, 1, 1))
    page.insert_text((22, HEIGHT-12), '仅供面试使用  ·  含原简历信息', fontsize=9, fontname=FONT, color=BLUE)
    page.draw_line((SIDE-13, 50), (SIDE-13, HEIGHT-30), color=(.75, .79, .82))
    return page


def paste_page(page, src, index):
    rect = src[index].rect
    scale = min(530 / rect.width, 610 / rect.height)
    target = fitz.Rect(0, 0, rect.width*scale, rect.height*scale) + (42, 50, 42, 50)
    if src[index].get_contents():
        page.show_pdf_page(target, src, index)
    return rect.torect(target)


def paint_marks(page, notes, matrix):
    occupied = set()
    for note in notes:
        boxes = [box * matrix for box in note.boxes]
        if not boxes:
            continue
        for box in boxes:
            page.draw_rect(box, color=None, fill=(1, .78, .06), fill_opacity=.27)
        row = max(0, min(48, int((boxes[0].y0 - 50) / 12)))
        free = [i for i in range(49) if i not in occupied]
        if not free:
            continue
        slot = min(free, key=lambda i: abs(i-row))
        occupied.add(slot)
        y = 58 + slot*12
        page.insert_text((5, y), note.qid, fontname=FONT, fontsize=9, color=BLUE)
        page.draw_line((28, y-3), (40, boxes[0].y0+2), color=BLUE, width=.6)


def wrap(text, font, size, width):
    line, used = '', 0.
    for c in ' '.join(text.split()):
        advance = font.glyph_advance(ord(c))*size
        if line and used+advance > width:
            yield line
            line, used = '', 0.
        line += c
        used += advance
    if line:
        yield line


def draw_notes(doc, page, font, index, notes):
    y = 66
    for n in notes:
        heading = n.qid + '  /  ' + ('待核验 · ' if not n.boxes else '') + n.status
        title_lines = [(heading, 11, BLUE)]
        lines = [(t, 11, INK) for t in wrap('问：' + n.question, font, 11, WIDTH-SIDE-18)]
        lines += [(t, 10, BLUE) for t in wrap('判断要点：' + n.focus, font, 10, WIDTH-SIDE-18)]
        if y+min(len(lines)+1, 4)*17 > HEIGHT-30:
            page = new_sheet(doc, font, index, True)
            y = 66
        for text, size, color in title_lines + lines:
            if y > HEIGHT-32:
                page = new_sheet(doc, font, index, True)
                y = 66
                page.insert_text((SIDE, y), n.qid+'  /  接上页', fontname=FONT, fontsize=11, color=BLUE)
                y += 20
            page.insert_text((SIDE, y), text, fontname=FONT, fontsize=size, color=color)
            y += 17
        y += 10


def annotate(resume, plan, notes_arg):
    target = output_path(plan)
    if target.exists() or target.is_symlink():
        raise FileExistsError('目标已存在，拒绝覆盖')
    notes = load_notes(notes_arg, questions(plan.read_text('utf8')))
    with fitz.open(resume) as src, fitz.open() as doc:
        if not src.is_pdf or src.needs_pass or not len(src):
            raise ValueError('需要可读取的未加密 PDF')
        locate(src, notes)
        font = fitz.Font(fontname='cjk')
        for index in range(len(src)):
            selected = sorted((n for n in notes if n.page == index), key=lambda n: (bool(n.boxes), n.boxes[0].y0 if n.boxes else 0))
            page = new_sheet(doc, font, index)
            paint_marks(page, selected, paste_page(page, src, index))
            draw_notes(doc, page, font, index, selected)
        # Publish a fully written file without ever replacing an existing destination.
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.hire-', suffix='.pdf') as tmp:
            doc.save(tmp.name, garbage=4, deflate=True)
            os.link(tmp.name, target)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--resume', required=True, type=Path, help='原始 PDF（只读）')
    parser.add_argument('--plan', required=True, type=Path, help='具名 Markdown 面试方案')
    parser.add_argument('--notes', required=True, help='JSON 数组字符串或其 UTF-8 文件路径')
    args = parser.parse_args()
    try:
        print(annotate(args.resume, args.plan, args.notes))
    except (ValueError, OSError, RuntimeError) as exc:
        parser.exit(2, f'生成失败：{exc}\n')


if __name__ == '__main__':
    main()
