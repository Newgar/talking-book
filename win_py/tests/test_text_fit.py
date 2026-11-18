"""文字自适应验收：空 run 不干扰字号、可用宽度扣内边距、长标题缩字与截断。"""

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
    estimate_width_pt,
    run_size_pt,
    shrink_to_fit,
    truncate_to_width,
)

TEMPLATE = (
    Path(__file__).resolve().parents[2] / "templates" / "peppa-zoo" / "template_clean.docx"
)
LONG_TITLE = "NiuNiu Visits the Car Museum"
COVER_STYLE = TemplateStyle(
    cover_en=FontStyle(size_pt=26), cover_cn=FontStyle(size_pt=26)
)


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

    def test_shrink_long_cover_title(self) -> None:
        paragraph = self.cover_paragraph("latin")
        width = available_width_pt(self.shape_of(paragraph))
        self.assertIsNotNone(width)
        half_points = shrink_to_fit(paragraph, LONG_TITLE, width)
        self.assertIsNotNone(half_points)
        self.assertLess(half_points, 52)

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
        self.assertIsNone(shrink_to_fit(paragraph, "Zoo", width))

    def test_truncate_to_width(self) -> None:
        truncated = truncate_to_width(LONG_TITLE, 8.0, 60.0)
        self.assertTrue(truncated.endswith("…"))
        self.assertLessEqual(estimate_width_pt(truncated, 8.0), 60.0)
        # 放得下时原样返回，不加省略号
        self.assertEqual(truncate_to_width("Zoo", 26.0, 200.0), "Zoo")

    def test_truncate_reports_overflow_only(self) -> None:
        """截断结果重新估算后必须真的放得下（含省略号宽度）。"""
        width = 120.0
        truncated = truncate_to_width("NiuNiu Visits the Car Museum", 26.0, width)
        self.assertLess(estimate_width_pt(truncated, 26.0), width)
        self.assertTrue(truncated.startswith("NiuNiu"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
