"""文字宽度估算与自适应。

优先依赖 Word 的 `normAutofit`（文本框溢出时自动缩字），
再用一个保守的字符宽度估算做兜底，避免长单词（Polar Bear / Flamingo）溢出。
封面文字框允许换行，按"最多 3 行"估算；内页仍按单行估算。
"""

from __future__ import annotations

from lxml import etree

from .docx_template import NS, is_cjk, q, run_text

EMU_PER_PT = 12700
# DrawingML 文本框默认左右内边距（各 0.1 英寸）
DEFAULT_SIDE_INSET_EMU = 91440
# 估算宽度的安全余量：不超过可用宽度的 95%，避免"看着刚好"却溢出
FIT_MARGIN = 0.95
# 硬下限 4pt，实际不缩到 8pt 以下
MIN_FONT_PT = 4.0
RECOMMENDED_MIN_FONT_PT = 8.0
# 封面标题最多占几行（文字框高度够放 2–3 行）
COVER_MAX_LINES = 3
# 文本框自适应节点：只能保留一个，且顺序会互相覆盖
AUTOFIT_TAGS = ("spAutoFit", "normAutofit", "noAutofit")


def enable_wrap(shape) -> None:
    """让文本框按宽度自动换行，并关闭形状自适应，避免文本框向下长高。"""
    body_pr = shape.find("wps:bodyPr", NS)
    if body_pr is None:
        body_pr = etree.SubElement(shape, q("wps", "bodyPr"))
    body_pr.set("wrap", "square")
    for child in list(body_pr):
        if not isinstance(child.tag, str):
            continue
        if etree.QName(child).localname in AUTOFIT_TAGS:
            body_pr.remove(child)
    etree.SubElement(body_pr, q("a", "noAutofit"))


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
    """段落正文字号（pt）。

    只统计有文字的 run：模板封面段落开头常有一个 2pt 的空 run（占位），
    按它判断会把 26pt 的标题当成 2pt，从而跳过缩字。
    取这些 run 的最大字号（中英混排时按大的算，宁大勿小）；没有可判定的则回退旧行为。
    """
    sizes: list[float] = []
    for run in paragraph.findall(".//w:r", NS):
        if not run_text(run).strip():
            continue
        size = _run_size_of(run)
        if size is not None:
            sizes.append(size)
    if sizes:
        return max(sizes)

    for sz in paragraph.findall(".//w:r/w:rPr/w:sz", NS):
        try:
            return int(sz.get(q("w", "val"))) / 2
        except (TypeError, ValueError):
            continue
    return None


def _run_size_of(run) -> float | None:
    sz = run.find("w:rPr/w:sz", NS)
    if sz is None:
        return None
    try:
        return int(sz.get(q("w", "val"))) / 2
    except (TypeError, ValueError):
        return None


def _inset_emu(raw: str | None) -> int:
    if raw is None:
        return DEFAULT_SIDE_INSET_EMU
    try:
        return max(int(raw), 0)
    except (TypeError, ValueError):
        return DEFAULT_SIDE_INSET_EMU


def available_width_pt(shape) -> float | None:
    """文本框真正能写字的那段宽度（pt）：框宽减去 bodyPr 的左右内边距。"""
    width = box_width_pt(shape)
    if width is None:
        return None
    body_pr = shape.find("wps:bodyPr", NS)
    left = right = DEFAULT_SIDE_INSET_EMU
    if body_pr is not None:
        left = _inset_emu(body_pr.get("lIns"))
        right = _inset_emu(body_pr.get("rIns"))
    return max(width - (left + right) / EMU_PER_PT, 0.0)


def set_run_size(paragraph, size_pt: float) -> int:
    """把段落内所有 run 的字号改成 size_pt，返回新的半点值。"""
    half_points = max(int(round(size_pt * 2)), 8)
    for sz in paragraph.findall(".//w:r/w:rPr/w:sz", NS):
        sz.set(q("w", "val"), str(half_points))
    for sz in paragraph.findall(".//w:r/w:rPr/w:szCs", NS):
        sz.set(q("w", "val"), str(half_points))
    return half_points


def fit_floor_pt(size_pt: float) -> float:
    """收缩下限：原本就很大的字号不缩到 8pt 以下；小字号保留 4pt 硬底。"""
    return RECOMMENDED_MIN_FONT_PT if size_pt > RECOMMENDED_MIN_FONT_PT else MIN_FONT_PT


def shrink_to_fit(
    paragraph,
    text: str,
    width_pt: float | None,
    margin: float = FIT_MARGIN,
    max_lines: int = 1,
) -> int | None:
    """估算宽度，可能溢出时缩字号。返回新的半点值，未改动则为 None。

    max_lines > 1 时按"最多 max_lines 行"给预算，允许文字换行显示。
    """
    if not text or width_pt is None or width_pt <= 0:
        return None
    size_pt = run_size_pt(paragraph)
    if not size_pt:
        return None
    estimated = estimate_width_pt(text, size_pt)
    budget = width_pt * margin * max(max_lines, 1)
    if estimated <= budget:
        return None
    ratio = budget / estimated
    target = max(size_pt * ratio, fit_floor_pt(size_pt))
    return set_run_size(paragraph, min(target, size_pt))


