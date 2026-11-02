"""模板样式：把边框线（颜色/线型/线宽）和字体（字族/字号/颜色）变成可配置项。

样式只作用于"属性"，不改变几何（位置/大小/裁切比例仍由模板决定）。
定位规则：
  * 页边框 = prstGeom=rect + 无填充 + 有描边的形状（排掉文本框）
  * 文字   = 文本框里按 run 内容分类：拉丁字母走英文样式，中日韩走中文样式
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from .docx_template import NS, has_text, q, run_text

# OOXML 内置线型（Word / WPS 通用）
DASHES = {
    "solid",
    "dot",
    "sysDot",
    "dash",
    "sysDash",
    "lgDash",
    "dashDot",
    "sysDashDot",
    "lgDashDot",
    "sysDashDotDot",
    "lgDashDotDot",
}

EMU_PER_PT = 12700

RPR_ORDER = [
    "rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps", "strike",
    "dstrike", "outline", "shadow", "emboss", "imprint", "noProof", "snapToGrid",
    "vanish", "webHidden", "color", "spacing", "w", "kern", "position", "sz",
    "szCs", "highlight", "u", "effect", "bdr", "shd", "fitText", "vertAlign",
    "rtl", "cs", "em", "lang", "eastAsianLayout", "specVanish", "oMath",
]


class StyleError(Exception):
    """样式配置不合法。"""


@dataclass
class FontStyle:
    family: str | None = None
    size_pt: float | None = None
    color: str | None = None
    letter_spacing_pt: float | None = None
    line_spacing: float | None = None

    def __post_init__(self) -> None:
        self.color = _normalize_hex(self.color)
        if self.line_spacing is not None and self.line_spacing <= 0:
            raise StyleError(f"行间距必须是正数（1 = 单倍行距），收到：{self.line_spacing}")

    def is_empty(self) -> bool:
        return not (
            self.family
            or self.size_pt
            or self.color
            or self.letter_spacing_pt is not None
            or self.line_spacing is not None
        )

    def to_dict(self) -> dict:
        return {
            "family": self.family,
            "size_pt": self.size_pt,
            "color": self.color,
            "letter_spacing_pt": self.letter_spacing_pt,
            "line_spacing": self.line_spacing,
        }


@dataclass
class BorderStyle:
    color: str | None = None
    dash: str | None = None
    width_pt: float | None = None

    def __post_init__(self) -> None:
        self.color = _normalize_hex(self.color)
        if self.dash and self.dash not in DASHES:
            raise StyleError(f"不支持的线型 {self.dash!r}，可选：{', '.join(sorted(DASHES))}")

    def is_empty(self) -> bool:
        return not self.color and not self.dash and not self.width_pt

    def to_dict(self) -> dict:
        return {"color": self.color, "dash": self.dash, "width_pt": self.width_pt}


@dataclass
class TemplateStyle:
    border: BorderStyle = field(default_factory=BorderStyle)
    page_en: FontStyle = field(default_factory=FontStyle)
    page_cn: FontStyle = field(default_factory=FontStyle)
    cover_en: FontStyle = field(default_factory=FontStyle)
    cover_cn: FontStyle = field(default_factory=FontStyle)

    def is_empty(self) -> bool:
        return (
            self.border.is_empty()
            and self.page_en.is_empty()
            and self.page_cn.is_empty()
            and self.cover_en.is_empty()
            and self.cover_cn.is_empty()
        )

    def to_dict(self) -> dict:
        return {
            "border": self.border.to_dict(),
            "page": {"en": self.page_en.to_dict(), "cn": self.page_cn.to_dict()},
            "cover": {"en": self.cover_en.to_dict(), "cn": self.cover_cn.to_dict()},
        }

    def merge(self, other: "TemplateStyle") -> "TemplateStyle":
        """把 other 里非空字段覆盖到 self 上（0 也是有效值，所以用 is not None 判断）。"""
        for name in ("page_en", "page_cn", "cover_en", "cover_cn"):
            target: FontStyle = getattr(self, name)
            source: FontStyle = getattr(other, name)
            for attr in ("family", "size_pt", "color", "letter_spacing_pt", "line_spacing"):
                value = getattr(source, attr)
                if value is not None:
                    setattr(target, attr, value)
        for attr in ("color", "dash", "width_pt"):
            value = getattr(other.border, attr)
            if value is not None:
                setattr(self.border, attr, value)
        return self


def _font_from(data: dict | None) -> FontStyle:
    data = data or {}
    size = data.get("size_pt")
    letter_spacing = data.get("letter_spacing_pt")
    line_spacing = data.get("line_spacing")
    return FontStyle(
        family=(data.get("family") or None),
        size_pt=float(size) if size else None,
        color=_normalize_hex(data.get("color")),
        letter_spacing_pt=float(letter_spacing) if letter_spacing is not None else None,
        line_spacing=float(line_spacing) if line_spacing is not None else None,
    )


def _normalize_hex(value: str | None) -> str | None:
    if not value:
        return None
    text = str(value).strip().lstrip("#").upper()
    if len(text) == 3:
        text = "".join(char * 2 for char in text)
    if not re.fullmatch(r"[0-9A-F]{6}", text):
        raise StyleError(f"颜色必须是 6 位十六进制，例如 #1F4E79，收到：{value}")
    return text


def style_from_dict(data: dict) -> TemplateStyle:
    border_data = data.get("border") or {}
    dash = border_data.get("dash")
    if dash and dash not in DASHES:
        raise StyleError(f"不支持的线型 {dash!r}，可选：{', '.join(sorted(DASHES))}")
    width = border_data.get("width_pt")
    return TemplateStyle(
        border=BorderStyle(
            color=_normalize_hex(border_data.get("color")),
            dash=dash or None,
            width_pt=float(width) if width else None,
        ),
        page_en=_font_from((data.get("page") or {}).get("en")),
        page_cn=_font_from((data.get("page") or {}).get("cn")),
        cover_en=_font_from((data.get("cover") or {}).get("en")),
        cover_cn=_font_from((data.get("cover") or {}).get("cn")),
    )


def load_style(path: str | Path) -> TemplateStyle:
    path = Path(path)
    if not path.is_file():
        raise StyleError(f"样式文件不存在：{path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise StyleError(f"{path} 不是合法的 JSON：{exc}") from exc
    return style_from_dict(data)


def save_style(style: TemplateStyle, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(style.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return path


# --------------------------------------------------------------------------- 应用


LATIN_LETTER = re.compile(r"[A-Za-z]")


def apply_style(paragraph, style: TemplateStyle, kind: str) -> None:
    """把样式应用到一张纸的原型段落。kind = cover | page"""
    if style.is_empty():
        return

    if not style.border.is_empty():
        _apply_border(paragraph, style.border)

    if kind == "cover":
        en_style, cn_style = style.cover_en, style.cover_cn
    else:
        en_style, cn_style = style.page_en, style.page_cn

    if en_style.is_empty() and cn_style.is_empty():
        return

    _apply_line_spacing(paragraph, en_style, cn_style)

    for run in paragraph.findall(".//w:r", NS):
        text = "".join(node.text or "" for node in run.findall("w:t", NS))
        if not text.strip():
            continue
        if _is_cjk(text):
            target, is_cjk = cn_style, True
        elif LATIN_LETTER.search(text):
            target, is_cjk = en_style, False
        else:
            continue  # 纯标点/数字/空格：保持模板原样，避免把中文里的空格换成英文字体
        if not target.is_empty():
            _apply_run_font(run, target, is_cjk=is_cjk)


def _is_cjk(text: str) -> bool:
    return any("\u4e00" <= char <= "\u9fff" for char in text)


PPR_ORDER = [
    "pStyle", "keepNext", "keepLines", "pageBreakBefore", "framePr", "widowControl",
    "numPr", "suppressLineNumbers", "pBdr", "shd", "tabs", "suppressAutoHyphens",
    "kinsoku", "wordWrap", "overflowPunct", "topLinePunct", "autoSpaceDE",
    "autoSpaceDN", "bidi", "adjustRightInd", "snapToGrid", "spacing", "ind",
    "contextualSpacing", "mirrorIndents", "suppressOverlap", "jc", "textDirection",
    "textAlignment", "textboxTightWrap", "outlineLvl", "divId", "cnfStyle", "rPr",
    "sectPr", "pPrChange",
]


def _apply_line_spacing(sheet_paragraph, en_style: FontStyle, cn_style: FontStyle) -> None:
    """行间距作用在文本框里的段落上（封面中英同段时优先中文设置）。"""
    for box_paragraph in sheet_paragraph.findall(".//wps:txbx/w:txbxContent/w:p", NS):
        text = "".join(run_text(run) for run in box_paragraph.findall(".//w:r", NS))
        if not text.strip():
            continue
        has_cjk = _is_cjk(text)
        has_latin = bool(LATIN_LETTER.search(text))

        style = None
        if has_cjk and cn_style.line_spacing:
            style = cn_style
        elif has_latin and en_style.line_spacing:
            style = en_style
        if style is None:
            continue

        p_pr = box_paragraph.find("w:pPr", NS)
        if p_pr is None:
            p_pr = etree.Element(q("w", "pPr"))
            box_paragraph.insert(0, p_pr)
        spacing = _ensure_ppr_child(p_pr, "spacing")
        spacing.set(q("w", "line"), str(int(round(style.line_spacing * 240))))
        spacing.set(q("w", "lineRule"), "auto")


def _apply_border(paragraph, border: BorderStyle) -> int:
    changed = 0
    for shape in paragraph.findall(".//wps:wsp", NS):
        textbox = shape.find("wps:txbx", NS)
        if textbox is not None and has_text(textbox):
            continue  # 真正装文字的文本框，不是页边框
        geometry = shape.find("wps:spPr/a:prstGeom", NS)
        if geometry is None or geometry.get("prst") != "rect":
            continue
        sp_pr = shape.find("wps:spPr", NS)
        if sp_pr.find("a:noFill", NS) is None:
            continue  # 有填充的是色块/装饰，不是边框
        line = sp_pr.find("a:ln", NS)
        if line is None:
            continue

        if border.width_pt:
            line.set("w", str(int(round(border.width_pt * EMU_PER_PT))))
        if border.dash:
            dash = line.find("a:prstDash", NS)
            if dash is None:
                dash = _insert_line_child(line, q("a", "prstDash"))
            dash.set("val", border.dash)
        if border.color:
            _set_line_fill(line, border.color)
        changed += 1
    return changed


LINE_ORDER = ["noFill", "solidFill", "gradFill", "pattFill", "blipFill", "prstDash",
              "custDash", "round", "bevel", "miter", "headEnd", "tailEnd", "extLst"]


def _insert_line_child(line, new_element):
    rank = LINE_ORDER.index(etree.QName(new_element).localname)
    for index, child in enumerate(line):
        name = etree.QName(child).localname
        if name in LINE_ORDER and LINE_ORDER.index(name) > rank:
            line.insert(index, new_element)
            return new_element
    line.append(new_element)
    return new_element


def _set_line_fill(line, hex_color: str) -> None:
    for child in list(line):
        if etree.QName(child).localname in {"noFill", "solidFill", "gradFill", "pattFill", "blipFill"}:
            line.remove(child)
    fill = etree.Element(q("a", "solidFill"))
    color = etree.SubElement(fill, q("a", "srgbClr"))
    color.set("val", hex_color)
    line.insert(0, fill)


def _apply_run_font(run, font: FontStyle, is_cjk: bool) -> None:
    r_pr = run.find("w:rPr", NS)
    if r_pr is None:
        r_pr = etree.Element(q("w", "rPr"))
        run.insert(0, r_pr)

    if font.family:
        r_fonts = r_pr.find("w:rFonts", NS)
        if r_fonts is None:
            r_fonts = _ensure_rpr_child(r_pr, "rFonts")
        if is_cjk:
            r_fonts.set(q("w", "eastAsia"), font.family)
        else:
            for attr in ("ascii", "hAnsi", "cs"):
                r_fonts.set(q("w", attr), font.family)

    if font.size_pt:
        half_points = max(int(round(font.size_pt * 2)), 2)
        # 只改 w:sz；w:szCs 是复杂文种（阿拉伯/希伯来）字号，动它会让"套用相同样式"也产生差异
        _ensure_rpr_child(r_pr, "sz").set(q("w", "val"), str(half_points))

    if font.letter_spacing_pt is not None:
        # w:spacing 在 run 上表示字间距，单位 twips（1/20 pt）
        twips = int(round(font.letter_spacing_pt * 20))
        _ensure_rpr_child(r_pr, "spacing").set(q("w", "val"), str(twips))

    if font.color:
        _ensure_rpr_child(r_pr, "color").set(q("w", "val"), font.color)


def _ensure_rpr_child(r_pr, tag: str):
    return _ensure_ordered_child(r_pr, tag, RPR_ORDER, "w")


def _ensure_ppr_child(p_pr, tag: str):
    return _ensure_ordered_child(p_pr, tag, PPR_ORDER, "w")


def _ensure_ordered_child(parent, tag: str, order: list, prefix: str):
    existing = parent.find(f"{prefix}:{tag}", NS)
    if existing is not None:
        return existing
    element = etree.Element(q(prefix, tag))
    rank = order.index(tag) if tag in order else len(order)
    for index, child in enumerate(parent):
        name = etree.QName(child).localname
        if name in order and order.index(name) > rank:
            parent.insert(index, element)
            return element
    parent.append(element)
    return element
