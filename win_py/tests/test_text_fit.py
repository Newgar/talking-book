"""文字自适应验收：空 run 不干扰字号、可用宽度扣内边距、封面标题单行且不低于 20pt。"""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

WIN_PY = Path(__file__).resolve().parents[1]
for extra in (WIN_PY, WIN_PY / "scripts"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from core.docx_template import NS, load_template, run_text  # noqa: E402
from core.style import FontStyle, TemplateStyle, apply_style  # noqa: E402
from core.text_fit import (  # noqa: E402
    available_width_pt,
    box_width_pt,
    enable_single_line,
    run_size_pt,
    shrink_to_fit,
)

TEMPLATE = (
    Path(__file__).resolve().parents[2] / "templates" / "peppa-zoo" / "template_clean.docx"
)
LONG_TITLE = "NiuNiu Visits the Car Museum"
OVERLONG_TITLE = (
    "NiuNiu Visits the Amazing Car Museum With All Her Best Friends "
    "and Her Little Brother Today"
)
COVER_STYLE = TemplateStyle(
    cover_en=FontStyle(size_pt=26), cover_cn=FontStyle(size_pt=26)
)
# 封面标题最小 20pt → 40 半点
COVER_MIN_HALF_POINTS = 40


def _is_latin(text: str) -> bool:
    return any(("A" <= ch <= "Z") or ("a" <= ch <= "z") for ch in text)


def _is_cjk(text: str) -> bool:
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


@unittest.skipUnless(TEMPLATE.is_file(), f"缺少模板：{TEMPLATE}")
class TextFitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.template = load_template(TEMPLATE)

    def cover_paragraph(self, kind: str = "latin"):
        """取封面里对应文种的段落（已套用封面样式，含模板原有的空 run）。"""
        paragraph = copy.deepcopy(self.template.cover_unit[0])
        apply_style(paragraph, COVER_STYLE, "cover")
        for box_para in paragraph.findall(".//wps:txbx/w:txbxContent/w:p", NS):
            text = "".join(run_text(run) for run in box_para.findall(".//w:r", NS))
            if kind == "latin" and _is_latin(text):
                return box_para
            if kind == "cjk" and _is_cjk(text):
                return box_para
        raise AssertionError(f"封面里没有 {kind} 段落")

    @staticmethod
    def shape_of(paragraph):
        """段落 → wps:wsp（txbxContent → txbx → wsp）。"""
        return paragraph.getparent().getparent().getparent()

    def test_run_size_ignores_empty_run(self) -> None:
        """封面段落首个 run 是空 run（2pt），不能拿它当字号。"""
        paragraph = self.cover_paragraph("latin")
        self.assertEqual(run_size_pt(paragraph), 26.0)
        self.assertEqual(int(round(run_size_pt(paragraph) * 2)), 52)

    def test_enable_single_line_disables_wrap(self) -> None:
        """封面标题框不换行、不自动长高，框高保持模板原值。"""
        shape = self.shape_of(self.cover_paragraph("latin"))
        body_pr = shape.find("wps:bodyPr", NS)
        self.assertIsNotNone(body_pr)
        # 模板原样是 spAutoFit（Word 会随文字自动长高），必须被换掉
        self.assertIsNotNone(body_pr.find("a:spAutoFit", NS))
        ext = shape.find("wps:spPr/a:xfrm/a:ext", NS)
        before = (ext.get("cx"), ext.get("cy"))

        enable_single_line(shape)

        self.assertEqual(body_pr.get("wrap"), "none")
        self.assertIsNotNone(body_pr.find("a:noAutofit", NS))
        self.assertIsNone(body_pr.find("a:spAutoFit", NS))
        self.assertIsNone(body_pr.find("a:normAutofit", NS))
        self.assertEqual((ext.get("cx"), ext.get("cy")), before)

    def test_long_cover_title_shrinks_but_not_below_20pt(self) -> None:
        """长标题按单行缩字，但不会缩到 20pt 以下。"""
        paragraph = self.cover_paragraph("latin")
        width = available_width_pt(self.shape_of(paragraph))
        self.assertIsNotNone(width)
        half_points = shrink_to_fit(
            paragraph, LONG_TITLE, width, max_lines=1, min_size_pt=20
        )
        self.assertIsNotNone(half_points)
        self.assertGreaterEqual(half_points, COVER_MIN_HALF_POINTS)
        self.assertLess(half_points, 52)

    def test_overlong_cover_title_stops_at_20pt(self) -> None:
        """超长标题也只缩到 20pt，不再靠换行兜底。"""
        paragraph = self.cover_paragraph("latin")
        width = available_width_pt(self.shape_of(paragraph))
        self.assertIsNotNone(width)
        half_points = shrink_to_fit(
            paragraph, OVERLONG_TITLE, width, max_lines=1, min_size_pt=20
        )
        self.assertIsNotNone(half_points)
        self.assertEqual(half_points, COVER_MIN_HALF_POINTS)

    def test_default_floor_is_eight_pt(self) -> None:
        """不传 min_size_pt 时下限仍是 fit_floor_pt（8pt）。"""
        paragraph = self.cover_paragraph("latin")
        width = available_width_pt(self.shape_of(paragraph))
        self.assertIsNotNone(width)
        half_points = shrink_to_fit(paragraph, OVERLONG_TITLE, width, max_lines=1)
        self.assertIsNotNone(half_points)
        self.assertGreaterEqual(half_points, 16)
        self.assertLess(half_points, COVER_MIN_HALF_POINTS)

    def test_available_width_excludes_insets(self) -> None:
        paragraph = self.cover_paragraph("latin")
        shape = self.shape_of(paragraph)
        box_width = box_width_pt(shape)
        available = available_width_pt(shape)
        self.assertIsNotNone(box_width)
        self.assertIsNotNone(available)
        self.assertLess(available, box_width)
        # 模板左右内边距各 91440 EMU，合计 14.4pt
        self.assertAlmostEqual(box_width - available, 2 * 91440 / 12700, places=3)

    def test_short_text_keeps_original_size(self) -> None:
        paragraph = self.cover_paragraph("latin")
        width = available_width_pt(self.shape_of(paragraph))
        self.assertIsNone(
            shrink_to_fit(paragraph, "Zoo", width, max_lines=1, min_size_pt=20)
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
