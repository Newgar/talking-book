"""文字宽度估算与自适应。

优先依赖 Word 的 `normAutofit`（文本框溢出时自动缩字），
再用一个保守的字符宽度估算做兜底，避免长单词（Polar Bear / Flamingo）溢出。
"""

from __future__ import annotations

from lxml import etree

from .docx_template import NS, is_cjk, q

EMU_PER_PT = 12700


def ensure_autofit(paragraph) -> int:
    """给段落内每个文本框加 normAutofit，返回处理的文本框数量。"""
    count = 0
    for txbx in paragraph.findall(".//wps:txbx", NS):
        shape = txbx.getparent()
        body_pr = shape.find("wps:bodyPr", NS)
        if body_pr is None:
            body_pr = etree.SubElement(shape, q("wps", "bodyPr"))
        if (
            body_pr.find("a:normAutofit", NS) is None
            and body_pr.find("a:spAutoFit", NS) is None
            and body_pr.find("a:noAutofit", NS) is None
        ):
            etree.SubElement(body_pr, q("a", "normAutofit"))
        count += 1
    return count


def char_em(ch: str) -> float:
    if is_cjk(ch):
        return 1.0
    if ch == " ":
        return 0.28
    if ch.isdigit():
        return 0.56
    if "A" <= ch <= "Z":
        return 0.68
    if "a" <= ch <= "z":
        return 0.52
    return 0.55


def estimate_width_pt(text: str, size_pt: float) -> float:
    return sum(char_em(ch) for ch in text) * size_pt


def box_width_pt(shape) -> float | None:
    """文本框宽度（pt）。形状在组合里时按 grpSpPr 的缩放换算回 EMU。"""
    ext = shape.find("wps:spPr/a:xfrm/a:ext", NS)
    if ext is None or ext.get("cx") is None:
        return None
    try:
        cx = int(ext.get("cx"))
    except ValueError:
        return None

    scale = 1.0
    parent = shape.getparent()
    while parent is not None:
        if etree.QName(parent).localname == "wgp":
            xfrm = parent.find("wpg:grpSpPr/a:xfrm", NS)
            if xfrm is not None:
                outer = xfrm.find("a:ext", NS)
                inner = xfrm.find("a:chExt", NS)
                try:
                    outer_cx = int(outer.get("cx"))
                    inner_cx = int(inner.get("cx"))
                except (AttributeError, TypeError, ValueError):
                    outer_cx = inner_cx = 0
                if inner_cx > 0 and outer_cx > 0:
                    scale = outer_cx / inner_cx
                    break
        parent = parent.getparent()
    return cx * scale / EMU_PER_PT


def run_size_pt(paragraph) -> float | None:
    for sz in paragraph.findall(".//w:r/w:rPr/w:sz", NS):
        try:
            return int(sz.get(q("w", "val"))) / 2
        except (TypeError, ValueError):
            continue
    return None


def set_run_size(paragraph, size_pt: float) -> int:
    """把段落内所有 run 的字号改成 size_pt，返回新的半点值。"""
    half_points = max(int(round(size_pt * 2)), 8)
    for sz in paragraph.findall(".//w:r/w:rPr/w:sz", NS):
        sz.set(q("w", "val"), str(half_points))
    for sz in paragraph.findall(".//w:r/w:rPr/w:szCs", NS):
        sz.set(q("w", "val"), str(half_points))
    return half_points


def shrink_to_fit(paragraph, text: str, width_pt: float | None, margin: float = 1.15) -> int | None:
    """估算宽度，明显溢出时缩字号。返回新的半点值，未改动则为 None。"""
    if not text or width_pt is None or width_pt <= 0:
        return None
    size_pt = run_size_pt(paragraph)
    if not size_pt:
        return None
    estimated = estimate_width_pt(text, size_pt)
    if estimated <= width_pt * margin:
        return None
    ratio = width_pt / estimated
    return set_run_size(paragraph, max(size_pt * max(ratio, 0.6), 4.0))
