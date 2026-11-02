"""从一份已排好的 docx 反推出版式原型（模板）。

约定（见 docs/templates.md）：
  * 第一个带图的段落 = 封面原型
  * 第二个带图的段落 = 内页原型（可含 1 或 2 张图）
  * 文本框按文档顺序对应图片，文中 CJK 视为中文词，拉丁字母视为英文词

不需要占位符，几何/字体/裁剪线全部原样保留。
"""

from __future__ import annotations

import copy
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "wps": "http://schemas.microsoft.com/office/word/2010/wordprocessingShape",
    "wpg": "http://schemas.microsoft.com/office/word/2010/wordprocessingGroup",
    "pic": "http://schemas.openxmlformats.org/drawingml/2006/picture",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "w14": "http://schemas.microsoft.com/office/word/2010/wordml",
    "wp14": "http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing",
}

DOCUMENT_PART = "word/document.xml"


class TemplateError(Exception):
    """模板结构不符合约定。"""


def q(prefix: str, tag: str) -> str:
    return f"{{{NS[prefix]}}}{tag}"


def localname(el) -> str:
    return etree.QName(el).localname


def is_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def is_latin(text: str) -> bool:
    return any(("A" <= ch <= "Z") or ("a" <= ch <= "z") for ch in text)


def run_text(run) -> str:
    return "".join(t.text or "" for t in run.findall("w:t", NS))


def has_text(el) -> bool:
    return any(run_text(r).strip() for r in el.findall(".//w:r", NS))


def is_blank_paragraph(paragraph) -> bool:
    """无图、无文字、无图形：纯空行，或只用来放分节符的段落。"""
    if paragraph.findall(".//pic:pic", NS):
        return False
    if has_text(paragraph):
        return False
    if paragraph.findall(".//w:drawing", NS) or paragraph.findall(".//w:pict", NS):
        return False
    return True


def strip_gfxdata(root) -> int:
    """删掉 VML 兜底图形里的 o:gfxdata（每条 1-2MB，Word 会自行重建）。"""
    removed = 0
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        for key in list(el.attrib):
            if etree.QName(key).localname == "gfxdata":
                del el.attrib[key]
                removed += 1
    return removed


def strip_fallback(root) -> int:
    """删掉 mc:Fallback（Word 2007 的 VML 兜底）。

    现代 Word / WPS 都走 mc:Choice，保留兜底只会让文档体积翻倍、
    而且里面的旧文字会跟新文字不一致。
    """
    removed = 0
    for parent in list(root.iter()):
        for child in list(parent):
            if isinstance(child.tag, str) and localname(child) == "Fallback":
                parent.remove(child)
                removed += 1
    return removed


def _unit_from(paras: list, index: int) -> list:
    """取一个原型页：内容段落 + 紧随其后的分节段落（如果有）。"""
    unit = [paras[index]]
    if index + 1 < len(paras):
        nxt = paras[index + 1]
        if not nxt.findall(".//pic:pic", NS) and nxt.find("w:pPr/w:sectPr", NS) is not None:
            unit.append(nxt)
    return unit


def _has_section(unit: list) -> bool:
    return any(el.find("w:pPr/w:sectPr", NS) is not None for el in unit)


def _make_section_terminator(sect_pr) -> etree._Element:
    """合成一个只带分节符的空段落，保证每个原型独占一页。"""
    paragraph = etree.Element(q("w", "p"))
    p_pr = etree.SubElement(paragraph, q("w", "pPr"))
    p_pr.append(copy.deepcopy(sect_pr))
    return paragraph


def _template_notes(paras: list, prototype_count: int) -> list[str]:
    """模板里可忽略的内容，导出时提示给用户。"""
    notes: list[str] = []

    extra = prototype_count - 2
    if extra > 0:
        notes.append(f"模板里还有 {extra} 个带图段落，只使用前两个（封面 / 内页）")

    blanks = sum(1 for paragraph in paras if is_blank_paragraph(paragraph))
    if blanks > 2:
        notes.append(
            f"模板里有 {blanks} 个空段落，已忽略（可用 extract_template.py 清洗）"
        )
    return notes


@dataclass
class Template:
    path: Path
    document: etree._Element
    body: etree._Element
    sect_pr: etree._Element
    cover_unit: list = field(default_factory=list)
    page_unit: list = field(default_factory=list)
    stripped_gfxdata: int = 0
    notes: list = field(default_factory=list)

    @property
    def page_slots(self) -> int:
        return len(self.page_unit[0].findall(".//pic:pic", NS))

    @property
    def cover_slots(self) -> int:
        return len(self.cover_unit[0].findall(".//pic:pic", NS))

    def dumps(self) -> bytes:
        return etree.tostring(
            self.document, xml_declaration=True, encoding="UTF-8", standalone=True
        )


def load_template(path: str | Path) -> Template:
    path = Path(path)
    if not path.is_file():
        raise TemplateError(f"模板文件不存在：{path}")
    if path.suffix.lower() != ".docx":
        raise TemplateError(f"模板必须是 .docx：{path}")

    with zipfile.ZipFile(path) as zf:
        try:
            raw = zf.read(DOCUMENT_PART)
        except KeyError as exc:  # pragma: no cover - 损坏文件
            raise TemplateError(f"{path} 不是有效的 docx（缺少 document.xml）") from exc

    root = etree.fromstring(raw)
    body = root.find("w:body", NS)
    if body is None:
        raise TemplateError("document.xml 里没有 w:body")

    stripped = strip_gfxdata(root)
    strip_fallback(root)

    paras = [c for c in body if isinstance(c.tag, str) and localname(c) == "p"]
    # 显式跳过空段落（手动删页常见的残留），只认带图的原型段
    prototypes = [
        p for p in paras if not is_blank_paragraph(p) and p.findall(".//pic:pic", NS)
    ]
    if len(prototypes) < 2:
        raise TemplateError(
            f"模板至少要有 2 个带图的段落（封面 + 内页），当前只有 {len(prototypes)} 个"
        )

    cover_para, page_para = prototypes[0], prototypes[1]
    cover_unit = _unit_from(paras, paras.index(cover_para))
    page_unit = _unit_from(paras, paras.index(page_para))

    sect_pr = body.find("w:sectPr", NS)
    if sect_pr is None:
        raise TemplateError("document.xml 末尾缺少 w:sectPr（页面尺寸无法确定）")

    # 模板如果是"单节"结构（分节符只在文末），给每个原型补一个分节段，
    # 否则多张纸会挤在同一页里。
    if not _has_section(cover_unit):
        cover_unit.append(_make_section_terminator(sect_pr))
    if not _has_section(page_unit):
        page_unit.append(_make_section_terminator(sect_pr))

    template = Template(
        path=path,
        document=root,
        body=body,
        sect_pr=sect_pr,
        cover_unit=cover_unit,
        page_unit=page_unit,
        stripped_gfxdata=stripped,
        notes=_template_notes(paras, len(prototypes)),
    )
    _validate(template)
    return template


def _validate(template: Template) -> None:
    cover_para = template.cover_unit[0]
    page_para = template.page_unit[0]

    cover_boxes = [
        b for b in cover_para.findall(".//wps:txbx/w:txbxContent", NS) if has_text(b)
    ]
    page_boxes = [
        b for b in page_para.findall(".//wps:txbx/w:txbxContent", NS) if has_text(b)
    ]
    if not cover_boxes:
        raise TemplateError("封面原型里没有找到带文字的文本框")
    if len(page_boxes) != len(page_para.findall(".//pic:pic", NS)):
        raise TemplateError(
            "内页原型里图片数量（{}）和文本框数量（{}）不一致".format(
                len(page_para.findall(".//pic:pic", NS)), len(page_boxes)
            )
        )


def clone_unit(unit: list) -> list:
    return [copy.deepcopy(el) for el in unit]
