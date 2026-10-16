#!/usr/bin/env python3
"""md2docx.py — 把工作日志 Markdown 转成排版好的 Word 文档。

只支持工作日志模板用到的 Markdown 子集，但把每个元素都认真排版：
标题层级、提示框、表格、代码块、图片、目录域、页眉页脚。

约定（Markdown 里看不见，但导出 Word 时生效）：
  <!-- docx-image: images/xxx.png | 图 1　图题 -->
  这一行在 Word 里会变成一张居中的插图，Markdown 阅读器把它当 HTML 注释忽略掉。
  所以图只出现在 Word 里，md 保持纯文字。`|` 后面的图题可以省略。

用法：
  python3 md2docx.py <input.md> [-o output.docx]
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

# ---------------------------------------------------------------- 配色与字体

INK = RGBColor(0x1A, 0x1A, 0x1A)
H1_COLOR = RGBColor(0x1F, 0x4E, 0x79)   # 深蓝，一级标题
H2_COLOR = RGBColor(0x2E, 0x74, 0xB5)   # 中蓝，二级标题
H3_COLOR = RGBColor(0x1F, 0x4E, 0x79)
CODE_COLOR = RGBColor(0xA3, 0x3B, 0x2A)  # 行内代码
MUTED = RGBColor(0x6B, 0x72, 0x80)

FONT_EA_BODY = "宋体"           # 正文中文
FONT_EA_HEAD = "微软雅黑"        # 标题中文
FONT_EA_CODE = "微软雅黑"
FONT_LATIN = "Times New Roman"
FONT_LATIN_HEAD = "Segoe UI"
FONT_CODE = "Consolas"

FILL_HEAD = "1F4E79"      # 表头底纹
FILL_ZEBRA = "F2F6FC"     # 表格隔行底纹
FILL_CALL = "EAF1FB"      # 提示框底纹
FILL_CALL_WARN = "FFF6E5"  # 警示提示框底纹
FILL_CODE = "F6F8FA"      # 代码块底纹
BORDER_GRAY = "D9DEE7"

MAX_IMG_WIDTH_CM = 15.2
MAX_IMG_HEIGHT_CM = 13.5


# ---------------------------------------------------------------- XML 小工具

def _el(tag: str, **attrs) -> OxmlElement:
    node = OxmlElement(tag)
    for key, value in attrs.items():
        node.set(qn(f"w:{key}"), str(value))
    return node


def set_run_font(run, ea: str, latin: str, size: float | None = None,
                 bold: bool | None = None, color: RGBColor | None = None,
                 italic: bool | None = None) -> None:
    run.font.name = latin
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:ascii"), latin)
    rfonts.set(qn("w:hAnsi"), latin)
    rfonts.set(qn("w:eastAsia"), ea)
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if italic is not None:
        run.font.italic = italic
    if color is not None:
        run.font.color.rgb = color


def shade_paragraph(paragraph, fill: str) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    ppr.append(_el("w:shd", val="clear", color="auto", fill=fill))


def border_paragraph(paragraph, *, left: str | None = None, bottom: str | None = None,
                     size: int = 6, color: str = BORDER_GRAY) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    pbdr = OxmlElement("w:pBdr")
    if left:
        pbdr.append(_el("w:left", val="single", sz=size * 4, space=8, color=left))
    if bottom:
        pbdr.append(_el("w:bottom", val="single", sz=size, space=4, color=bottom))
    ppr.append(pbdr)


def shade_cell(cell, fill: str) -> None:
    cell._tc.get_or_add_tcPr().append(_el("w:shd", val="clear", color="auto", fill=fill))


def set_table_borders(table, color: str = BORDER_GRAY) -> None:
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        borders.append(_el(f"w:{edge}", val="single", sz=4, space=0, color=color))
    tbl_pr.append(borders)


def set_cell_margins(table, top=60, bottom=60, left=110, right=110) -> None:
    tbl_pr = table._tbl.tblPr
    mar = OxmlElement("w:tblCellMar")
    for name, value in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        mar.append(_el(f"w:{name}", w=value, type="dxa"))
    tbl_pr.append(mar)


def add_field(paragraph, instr: str, placeholder: str = "") -> None:
    """插入一个 Word 域（目录 / 页码）。"""
    run = paragraph.add_run()
    run._element.append(_el("w:fldChar", fldCharType="begin"))
    run2 = paragraph.add_run()
    instr_el = OxmlElement("w:instrText")
    instr_el.set(qn("xml:space"), "preserve")
    instr_el.text = instr
    run2._element.append(instr_el)
    run3 = paragraph.add_run()
    run3._element.append(_el("w:fldChar", fldCharType="separate"))
    if placeholder:
        set_run_font(paragraph.add_run(placeholder), FONT_EA_BODY, FONT_LATIN, 10, color=MUTED)
    run5 = paragraph.add_run()
    run5._element.append(_el("w:fldChar", fldCharType="end"))


# ---------------------------------------------------------------- 行内解析

INLINE_RE = re.compile(r"(\*\*.+?\*\*|`[^`]+`|\[[^\]]+\]\([^)]*\))")


def add_inline(paragraph, text: str, *, ea: str = FONT_EA_BODY, latin: str = FONT_LATIN,
               size: float = 10.5, bold: bool = False, color: RGBColor = INK) -> None:
    """把 **粗体**、`代码`、[链接](url) 拆成 runs。"""
    for token in INLINE_RE.split(text):
        if not token:
            continue
        if token.startswith("**") and token.endswith("**") and len(token) > 4:
            set_run_font(paragraph.add_run(token[2:-2]), ea, latin, size, bold=True, color=color)
        elif token.startswith("`") and token.endswith("`") and len(token) > 2:
            set_run_font(paragraph.add_run(token[1:-1]), FONT_EA_CODE, FONT_CODE,
                         size - 0.5, color=CODE_COLOR)
        elif token.startswith("[") and "](" in token:
            set_run_font(paragraph.add_run(token[1:token.index("]")]), ea, latin, size, bold=bold, color=color)
        else:
            set_run_font(paragraph.add_run(token), ea, latin, size, bold=bold, color=color)


# ---------------------------------------------------------------- 文档骨架

def new_document() -> Document:
    doc = Document()

    normal = doc.styles["Normal"]
    normal.font.size = Pt(10.5)
    normal.font.name = FONT_LATIN
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), FONT_EA_BODY)
    normal.paragraph_format.line_spacing = 1.4
    normal.paragraph_format.space_after = Pt(6)

    section = doc.sections[0]
    section.top_margin = Cm(2.4)
    section.bottom_margin = Cm(2.2)
    section.left_margin = Cm(2.6)
    section.right_margin = Cm(2.6)

    # 页眉
    header_p = section.header.paragraphs[0]
    header_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    set_run_font(header_p.add_run("Couple AI 项目开发工作日志"), FONT_EA_HEAD,
                 FONT_LATIN_HEAD, 8.5, color=MUTED)

    # 页脚：第 X 页 / 共 Y 页
    footer_p = section.footer.paragraphs[0]
    footer_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_run_font(footer_p.add_run("第 "), FONT_EA_BODY, FONT_LATIN, 8.5, color=MUTED)
    add_field(footer_p, " PAGE ", "1")
    set_run_font(footer_p.add_run(" 页 / 共 "), FONT_EA_BODY, FONT_LATIN, 8.5, color=MUTED)
    add_field(footer_p, " NUMPAGES ", "1")
    set_run_font(footer_p.add_run(" 页"), FONT_EA_BODY, FONT_LATIN, 8.5, color=MUTED)

    # 打开文档时自动更新域（目录页码才是最新的）。
    # 注意：settings.xml 的元素顺序在 OOXML 里是有规定的，w:updateFields 必须
    # 排在 w:compat 之前，否则 Word 会判定文件损坏。
    settings = doc.settings.element
    update_fields = _el("w:updateFields", val="true")
    anchor = settings.find(qn("w:compat"))
    if anchor is not None:
        anchor.addprevious(update_fields)
    else:
        settings.append(update_fields)
    return doc


def add_title(doc: Document, text: str) -> None:
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(10)
    set_run_font(p.add_run(text), FONT_EA_HEAD, FONT_LATIN_HEAD, 20, bold=True,
                 color=H1_COLOR)


def add_heading(doc: Document, text: str, level: int) -> None:
    style = {1: "Heading 1", 2: "Heading 2", 3: "Heading 3"}[level]
    p = doc.add_paragraph(style=style)
    pf = p.paragraph_format
    pf.space_before = Pt({1: 16, 2: 12, 3: 9}[level])
    pf.space_after = Pt({1: 7, 2: 6, 3: 5}[level])
    pf.line_spacing = 1.25
    pf.keep_with_next = True
    if level == 1:
        border_paragraph(p, bottom="9CC3E5", size=6)
    size = {1: 15.5, 2: 12.5, 3: 11}[level]
    color = {1: H1_COLOR, 2: H2_COLOR, 3: H3_COLOR}[level]
    set_run_font(p.add_run(text), FONT_EA_HEAD, FONT_LATIN_HEAD, size, bold=True, color=color)


def add_paragraph(doc: Document, text: str, *, indent: bool = True) -> None:
    p = doc.add_paragraph()
    if indent:
        p.paragraph_format.first_line_indent = Pt(21)  # 首行缩进 2 字符
    add_inline(p, text)


def add_callout(doc: Document, line: str, *, first: bool, last: bool) -> None:
    warn = any(mark in line for mark in ("⚠️", "注意", "局限", "风险"))
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.left_indent = Cm(0.4)
    pf.right_indent = Cm(0.2)
    pf.space_before = Pt(7 if first else 0)
    pf.space_after = Pt(8 if last else 0)
    pf.line_spacing = 1.3
    shade_paragraph(p, FILL_CALL_WARN if warn else FILL_CALL)
    border_paragraph(p, left="E8A33D" if warn else "4A86D8", size=18)
    add_inline(p, line)


def add_list_item(doc: Document, text: str, level: int, ordered: bool, index: int) -> None:
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.left_indent = Cm(0.75 + 0.65 * level)
    pf.first_line_indent = Cm(-0.65)
    pf.space_after = Pt(4)
    pf.line_spacing = 1.35
    bullet = f"{index}. " if ordered else ("● " if level == 0 else "○ ")
    set_run_font(p.add_run(bullet), FONT_EA_BODY, FONT_LATIN, 10.5, color=H2_COLOR, bold=ordered)
    add_inline(p, text)


def add_code_block(doc: Document, code: str) -> None:
    p = doc.add_paragraph()
    pf = p.paragraph_format
    pf.left_indent = Cm(0.3)
    pf.right_indent = Cm(0.2)
    pf.space_before = Pt(5)
    pf.space_after = Pt(9)
    pf.line_spacing = 1.15
    shade_paragraph(p, FILL_CODE)
    border_paragraph(p, left="C7D2E0", size=14)
    lines = code.split("\n")
    for i, line in enumerate(lines):
        if i:
            p.add_run().add_break()
        set_run_font(p.add_run(line.replace("\t", "    ")), FONT_EA_CODE, FONT_CODE, 9,
                     color=RGBColor(0x24, 0x29, 0x2E))


def add_image(doc: Document, path: Path, caption: str = "") -> None:
    if not path.exists():
        print(f"WARN: 图片不存在，已跳过：{path}", file=sys.stderr)
        return
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(4 if caption else 10)
    shape = p.add_run().add_picture(str(path), width=Cm(MAX_IMG_WIDTH_CM))
    if shape.height > Cm(MAX_IMG_HEIGHT_CM):
        ratio = Cm(MAX_IMG_HEIGHT_CM) / shape.height
        shape.height = Cm(MAX_IMG_HEIGHT_CM)
        shape.width = int(shape.width * ratio)
    if caption:
        cap = doc.add_paragraph()
        cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cap.paragraph_format.space_after = Pt(10)
        set_run_font(cap.add_run(caption), FONT_EA_BODY, FONT_LATIN, 9, color=MUTED)


def add_table(doc: Document, rows: list[list[str]], aligns: list[str]) -> None:
    table = doc.add_table(rows=0, cols=len(rows[0]))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    set_table_borders(table)
    set_cell_margins(table)

    align_map = {"left": WD_ALIGN_PARAGRAPH.LEFT, "center": WD_ALIGN_PARAGRAPH.CENTER,
                 "right": WD_ALIGN_PARAGRAPH.RIGHT}

    for r, row in enumerate(rows):
        cells = table.add_row().cells
        for c, raw in enumerate(row):
            cell = cells[c]
            cell.text = ""
            para = cell.paragraphs[0]
            para.paragraph_format.space_before = Pt(2)
            para.paragraph_format.space_after = Pt(2)
            para.paragraph_format.line_spacing = 1.2
            align = aligns[c] if c < len(aligns) else "left"
            para.alignment = align_map.get(align, WD_ALIGN_PARAGRAPH.LEFT)
            if r == 0:
                shade_cell(cell, FILL_HEAD)
                add_inline(para, raw, ea=FONT_EA_HEAD, latin=FONT_LATIN_HEAD, size=10,
                           bold=True, color=RGBColor(0xFF, 0xFF, 0xFF))
            else:
                if r % 2 == 0:
                    shade_cell(cell, FILL_ZEBRA)
                add_inline(para, raw, size=10)

    # 表头行跨页重复
    tr_pr = table.rows[0]._tr.get_or_add_trPr()
    tr_pr.append(_el("w:tblHeader", val="true"))

    tail = doc.add_paragraph()
    tail.paragraph_format.space_after = Pt(2)
    tail.paragraph_format.line_spacing = 1.0


# ---------------------------------------------------------------- Markdown 解析

def parse_table(lines: list[str], start: int) -> tuple[list[list[str]], list[str], int]:
    header = [c.strip() for c in lines[start].strip().strip("|").split("|")]
    sep = [c.strip() for c in lines[start + 1].strip().strip("|").split("|")]
    aligns = []
    for cell in sep:
        if cell.startswith(":") and cell.endswith(":"):
            aligns.append("center")
        elif cell.endswith(":"):
            aligns.append("right")
        else:
            aligns.append("left")
    rows = [header]
    i = start + 2
    while i < len(lines) and lines[i].lstrip().startswith("|"):
        rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
        i += 1
    return rows, aligns, i


def parse_directive(text: str) -> tuple[str, str] | None:
    """解析 <!-- docx-image: images/x.png | 图 1　图题 -->。"""
    m = re.match(r"<!--\s*docx-image:\s*(.+?)\s*-->", text)
    if not m:
        return None
    body = m.group(1)
    if "|" in body:
        path, caption = body.split("|", 1)
        return path.strip(), caption.strip()
    return body.strip(), ""


def convert(md_path: Path, out_path: Path) -> None:
    lines = md_path.read_text(encoding="utf-8").split("\n")
    base = md_path.parent
    doc = new_document()

    i = 0
    last_image: str | None = None
    ordered_counter = 0

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # --- 空行
        if not stripped:
            ordered_counter = 0
            i += 1
            continue

        # --- 水平线：Word 里用标题边框做分隔，直接跳过
        if re.fullmatch(r"-{3,}|\*{3,}", stripped):
            i += 1
            continue

        # --- docx 图片指令：Word 里在这里插图，Markdown 阅读器看不到这一行
        directive = parse_directive(stripped)
        if directive:
            path, caption = directive
            if path != last_image:
                add_image(doc, base / path, caption)
                last_image = path
            i += 1
            continue

        # --- 代码块
        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            body: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                body.append(lines[i])
                i += 1
            i += 1  # 跳过结束的 ```
            if lang == "mermaid":
                # Word 不认识 mermaid：若代码块后面紧跟 docx-image 指令，就换成那张图片
                img = None
                j = i
                while j < len(lines) and not lines[j].strip():
                    j += 1
                if j < len(lines):
                    found = parse_directive(lines[j].strip())
                    if found:
                        img = found
                        j += 1
                if img:
                    add_image(doc, base / img[0], img[1])
                    last_image = img[0]
                    i = j
                else:
                    add_code_block(doc, "\n".join(body).rstrip())
            else:
                add_code_block(doc, "\n".join(body).rstrip())
            continue

        # --- 图片
        m = re.match(r"!\[(.*?)\]\((.+?)\)", stripped)
        if m:
            # docx-image 指令已经插过同一张图时避免重复
            if m.group(2) != last_image:
                add_image(doc, base / m.group(2))
                last_image = m.group(2)
            i += 1
            continue

        # --- 标题
        m = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if m:
            level = len(m.group(1))
            text = m.group(2).strip()
            if level == 1:
                add_title(doc, text)
            elif text == "目录":
                add_heading(doc, "目录", 1)
                p = doc.add_paragraph()
                p.paragraph_format.space_after = Pt(10)
                add_field(p, r' TOC \o "1-3" \h \z \u ',
                          "（打开 Word 后按 F9，或右键此处选择「更新域」，即可生成带页码的目录）")
                # 跳过手写的 Markdown 目录列表
                i += 1
                while i < len(lines) and not re.match(r"^(#{1,6}\s|-{3,})", lines[i].strip()):
                    i += 1
                continue
            else:
                add_heading(doc, text, min(level - 1, 3))
            i += 1
            continue

        # --- 表格
        if stripped.startswith("|") and i + 1 < len(lines) and re.match(
                r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
            rows, aligns, i = parse_table(lines, i)
            add_table(doc, rows, aligns)
            continue

        # --- 引用 / 提示框
        if stripped.startswith(">"):
            block: list[str] = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                block.append(lines[i].strip().lstrip(">").strip())
                i += 1
            for n, item in enumerate(block):
                add_callout(doc, item, first=(n == 0), last=(n == len(block) - 1))
            continue

        # --- 列表
        m = re.match(r"^(\s*)([-*]|\d+\.)\s+(.*)$", line)
        if m:
            indent, marker, text = m.group(1), m.group(2), m.group(3)
            level = len(indent) // 2
            if marker.endswith("."):
                ordered_counter += 1
                add_list_item(doc, text, level, True, ordered_counter)
            else:
                add_list_item(doc, text, level, False, 0)
            i += 1
            continue

        # --- <sub> 小字
        m = re.fullmatch(r"<sub>(.*)</sub>", stripped)
        if m:
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(14)
            add_inline(p, m.group(1), size=8.5, color=MUTED)
            i += 1
            continue

        # --- 普通段落
        add_paragraph(doc, stripped)
        i += 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))
    print(f"wrote {out_path}")


def main() -> None:
    ap = argparse.ArgumentParser(description="工作日志 Markdown → Word")
    ap.add_argument("input", help="输入的 Markdown 文件")
    ap.add_argument("-o", "--output", help="输出的 .docx 路径（默认同名）")
    args = ap.parse_args()

    md_path = Path(args.input).resolve()
    if not md_path.exists():
        sys.exit(f"找不到输入文件：{md_path}")
    out_path = Path(args.output).resolve() if args.output else md_path.with_suffix(".docx")
    convert(md_path, out_path)


if __name__ == "__main__":
    main()
